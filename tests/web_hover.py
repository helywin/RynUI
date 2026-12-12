"""Measure pointer-to-submit latency in the compiled Pages application without pixel readback."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
from math import ceil
from pathlib import Path
from statistics import median
import subprocess

from playwright.sync_api import sync_playwright

from web_showcase import ROOT, Showcase, serve

# Keep copies, screenshots and GPU fences off the critical path. Completion
# timestamps are asynchronous upper bounds, not physical display latency.
PROBE = """
(() => {
    let actions, frames;
    window.resetTrace = () => {
        actions = [];
        frames = [];
        window.trace = {actions, frames, textureUploads: 0};
        window.framesPresented = 0;
    };
    resetTrace();
    document.addEventListener("pointermove", () => actions.push(performance.now()), true);
    const raf = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = callback => raf(timestamp => {
        const start = performance.now();
        const before = frames.length;
        callback(timestamp);
        if (frames.length > before) frames.at(-1).duration = performance.now() - start;
    });
    const put = CanvasRenderingContext2D.prototype.putImageData;
    CanvasRenderingContext2D.prototype.putImageData = function(...args) {
        const result = put.apply(this, args);
        if (this.canvas.id === "canvas") {
            ++window.framesPresented;
            const area = args.length === 7 ? args[5] * args[6] / (this.canvas.width * this.canvas.height) : 1;
            frames.push({time: performance.now(), area});
        }
        return result;
    };
    if (window.GPUQueue) {
        const upload = GPUQueue.prototype.writeTexture;
        GPUQueue.prototype.writeTexture = function(...args) {
            ++window.trace.textureUploads;
            return upload.apply(this, args);
        };
        const submit = GPUQueue.prototype.submit;
        GPUQueue.prototype.submit = function(...args) {
            const result = submit.apply(this, args);
            ++window.framesPresented;
            const frame = {time: performance.now()};
            frames.push(frame);
            this.onSubmittedWorkDone().then(() => { frame.done = performance.now(); });
            return result;
        };
    }
})();
"""


def distribution(values):
    ordered = sorted(values)
    return f"p50 {median(ordered):.2f}, p95 {ordered[ceil(len(ordered) * 0.95) - 1]:.2f}"


def measure(browser, url, revision, scale, software, require_webgpu):
    probe = PROBE
    if software:
        probe += "Object.defineProperty(navigator, 'gpu', {value: undefined});"
    s = Showcase(browser, url, revision, None, scale=scale, probe=probe)
    p = s.page
    p.emulate_media(reduced_motion="no-preference")
    s.start("#orders")
    s.ready("orders")
    p.locator("#font-progress").wait_for(state="hidden", timeout=180000)
    mode = s.canvas.get_attribute("data-renderer")
    if software or require_webgpu:
        assert mode == ("Canvas 2D" if software else "WebGPU"), mode
    points = [s.point(230, 338 + 46 * i) for i in (0, 1, 2, 3, 4, 5, 4, 3, 2, 1)]
    for point in points[:4]:
        p.mouse.move(*point)
    s.idle()
    p.evaluate("resetTrace()")
    for point in points * 4:
        p.mouse.move(*point)
    s.idle()
    trace = p.evaluate("window.trace")
    actions, frames = trace["actions"], trace["frames"]
    assert len(actions) >= len(points) and frames, "Pointer sweep produced no useful trace"
    # A browser can coalesce multiple moves into a single displayed frame.
    response = [next(frame for frame in frames if frame["time"] >= t) for t in actions]
    print(f"{mode} DPR {scale:g}, {len(actions)} moves, {len(frames)} frames",
          "frame CPU (ms)", distribution([f["duration"] for f in frames]),
          "pointer to submit (ms)", distribution([f["time"] - t for t, f in zip(actions, response)]))
    if mode == "WebGPU":
        assert all("done" in f and "area" not in f for f in frames)
        assert not trace["textureUploads"], "Row hover uploaded a new texture or software surface"
        print("  pointer to queue completion callback (ms)",
              distribution([f["done"] - t for t, f in zip(actions, response)]))
    else:
        assert mode == "Canvas 2D" and all(0 < frame["area"] < 1 for frame in frames)
        print("  submitted dirty area (%)", distribution([f["area"] * 100 for f in frames]))
    assert s.canvas.get_attribute("data-renderer") == mode, "Renderer changed during the pointer sweep"
    s.finish()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--url", help="Published Pages root")
    target.add_argument("--site", type=Path, default=ROOT / "out/web-pages")
    parser.add_argument("--revision", help="Full SHA of the site build, defaults to HEAD")
    parser.add_argument("--executable", help="Chromium binary")
    parser.add_argument("--require-webgpu", action="store_true", help="Fail if the preferred renderer is not WebGPU")
    options = parser.parse_args()
    revision = options.revision or subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    target = nullcontext(options.url.rstrip("/") + "/") if options.url else serve(options.site)
    with target as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=options.executable)
        try:
            for scale in (1, 2):
                for software in (False, True):
                    measure(browser, url, revision, scale, software, options.require_webgpu)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
