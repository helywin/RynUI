"""Run the compiled examples in a real browser. No app or rendering hooks in the release."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, nullcontext
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


class Handler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".css": "text/css",
                      ".svg": "image/svg+xml", ".gz": "application/gzip"}

    def do_GET(self):
        if not self.path.startswith("/RynUI/"):
            self.send_error(404)
            return
        self.path = self.path[len("/RynUI"):]
        try:
            super().do_GET()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # The recovery test intentionally cancels the rest of a failed download.
            pass

    def log_message(self, *args):
        pass


@contextmanager
def serve(site):
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(site))) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/RynUI/"
        finally:
            server.shutdown()
            thread.join()


# Count actual presentations and inspect small regions independently of the C++ model.
PROBE = """
window.framesPresented = 0;
window.gpuFrames = 0;
window.gpuUploads = 0;
// The browser expires a swap texture at the end of a frame. Sample the
// canvas in the submitting task, without enabling readback in production.
if (window.GPUCanvasContext && window.GPUQueue && window.GPUAdapter) {
    const request = GPUAdapter.prototype.requestDevice;
    GPUAdapter.prototype.requestDevice = async function(...args) {
        window.testDevice = await request.apply(this, args);
        return window.testDevice;
    };
    const acquire = GPUCanvasContext.prototype.getCurrentTexture;
    let surface;
    GPUCanvasContext.prototype.getCurrentTexture = function() {
        const texture = acquire.call(this);
        if (this.canvas.id === 'canvas') surface = {canvas: this.canvas, texture};
        return texture;
    };
    const copy = window.gpuPixels = document.createElement('canvas');
    const context = copy.getContext('2d', {willReadFrequently: true});
    const capture = () => {
        const {canvas} = surface;
        if (copy.width !== canvas.width) copy.width = canvas.width;
        if (copy.height !== canvas.height) copy.height = canvas.height;
        context.drawImage(canvas, 0, 0);
        surface = null;
        ++window.framesPresented;
    };
    const draw = GPUQueue.prototype.submit;
    GPUQueue.prototype.submit = function(...args) {
        const result = draw.apply(this, args);
        if (surface) {
            ++window.gpuFrames;
            capture();
        }
        return result;
    };
    const upload = GPUQueue.prototype.writeTexture;
    GPUQueue.prototype.writeTexture = function(...args) {
        const result = upload.apply(this, args);
        if (surface && args[0].texture === surface.texture) {
            ++window.gpuUploads;
            capture();
        }
        return result;
    };
}
window.framePixels = canvas => canvas.dataset.renderer?.startsWith('WebGPU') ? window.gpuPixels : canvas;
const submit = CanvasRenderingContext2D.prototype.putImageData;
CanvasRenderingContext2D.prototype.putImageData = function(...args) {
    const result = submit.apply(this, args);
    if (this.canvas.id === 'canvas') ++window.framesPresented;
    return result;
};
window.region = ([x, y, w, h]) => {
    const canvas = document.querySelector('#canvas');
    const sx = canvas.width / canvas.clientWidth, sy = canvas.height / canvas.clientHeight;
    const rgba = framePixels(canvas).getContext('2d').getImageData(x*sx,y*sy,w*sx,h*sy).data;
    let hash = 0, ink = 0, blue = 0, red = 0, green = 0;
    for (let i = 0; i < rgba.length; i += 4) {
        const r = rgba[i], g = rgba[i+1], b = rgba[i+2];
        hash = Math.imul(hash ^ (r << 16 | g << 8 | b), 16777619);
        if (r + g + b < 420) ++ink;
        if (b - r > 85 && b - g > 32) ++blue;
        if (r - g > 94 && r - b > 45) ++red;
        if (g - r > 35 && g - b > 30) ++green;
    }
    return {hash, ink, blue, red, green};
};
"""


class Showcase:
    def __init__(self, browser, url, revision, output, *, width=1440, scale=1, touch=False,
                 require_webgpu=False, probe=PROBE):
        self.url = url
        self.output = output
        self.revision = revision
        self.require_webgpu = require_webgpu
        self.errors = []
        self.requests = []
        self.page = page = browser.new_page(viewport={"width": width, "height": 1024}, device_scale_factor=scale,
                                            locale="zh-CN", reduced_motion="reduce", has_touch=touch)
        page.set_default_timeout(45000 if url.startswith("https://") else 15000)
        page.add_init_script(probe)
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.on("response", lambda response: self.errors.append(f"{response.status}: {response.url}")
                if response.status >= 400 else None)
        page.on("request", lambda req: self.requests.append(req.url))
        self.canvas = page.locator("#canvas")
        self.key = page.keyboard.press
        self.wait = page.wait_for_timeout

    def start(self, path=""):
        self.page.goto(self.url + path, timeout=60000)
        self.page.locator("#revision[href]").wait_for(state="attached", timeout=60000)
        actual = self.page.locator("#revision").get_attribute("href")
        assert actual.endswith("/commit/" + self.revision), f"Stale deployment: {actual}"
        assert self.page.locator("#apps > a").count() == 6

    def ready(self, name):
        timeout = 180000 if self.url.startswith("https://") else 30000
        self.page.locator(f'canvas[data-example="{name}"][aria-busy="false"]').wait_for(timeout=timeout)
        self.wait(150)
        assert not self.errors, self.errors
        assert self.page.evaluate("window.framesPresented") > 0
        if self.require_webgpu:
            assert self.canvas.get_attribute("data-renderer") == "WebGPU", name
            assert self.page.evaluate("window.gpuFrames") > 0, "WebGPU did not submit a draw"
        assert self.canvas.evaluate("c => c.width > 0 && c.height > 0")
        self.layout()

    def open(self, name):
        self.page.locator(f'#apps a[href="#{name}"]').click()
        self.ready(name)
        self.capture(name)
        print("Loaded", name, flush=True)

    def layout(self):
        sizes = self.page.evaluate("""() => {
            const box = id => document.getElementById(id).getBoundingClientRect();
            const s = document.querySelector('#scroller');
            return [document.documentElement.scrollWidth - innerWidth, s.scrollHeight - s.clientHeight,
                    s.scrollWidth - s.clientWidth, innerWidth >= 1140 && box('inspector').width
                    ? Math.abs(box('stage').bottom - box('inspector').bottom) : 0];
        }""")
        assert max(sizes) <= 1, f"Page overflow or misaligned columns: {sizes}"

    def capture(self, name):
        if self.output:
            self.page.screenshot(path=self.output / (name + ".png"), full_page=True)

    def region(self, x, y, width, height, metric="hash"):
        return self.page.evaluate("box => region(box)", [x, y, width, height])[metric]

    def point(self, x, y):
        rect = self.canvas.bounding_box()
        w, h = self.canvas.evaluate("c => [c.clientWidth, c.clientHeight]")
        return rect["x"] + x * rect["width"] / w, rect["y"] + y * rect["height"] / h

    def click(self, x, y):
        self.page.mouse.click(*self.point(x, y))
        self.wait(170)

    def insert(self, data):
        self.page.wait_for_function("document.activeElement.id === 'editor'")
        self.page.keyboard.insert_text(data)
        self.wait(180)

    def idle(self, period=550):
        self.wait(350)
        before = self.page.evaluate("framesPresented")
        self.wait(period)
        assert before == self.page.evaluate("framesPresented"), "Unexpected frame submissions while idle"

    def finish(self):
        assert not self.errors, self.errors
        assert not self.page.locator("#retry").is_visible(), "The browser runtime stopped"
        assert all(url.startswith(self.url) for url in self.requests), set(self.requests)
        self.page.close()


def first_frame(s):
    # Hold the real download to expose the cold path even on a local connection.
    p = s.page
    downloads = []
    p.route("**/app.wasm.gz", lambda route: downloads.append(route), times=1)
    s.start()

    def preview(name):
        p.wait_for_function("""name => {
            const img = document.querySelector("#preview");
            return img?.src.endsWith("/preview/" + name + ".png") && !img.hidden && img.complete && img.naturalWidth;
        }""", arg=name)
        assert not s.canvas.is_visible() and s.canvas.get_attribute("aria-busy") == "true"
        assert p.locator("#download").is_visible() and p.evaluate("framesPresented") == 0

    preview("orders-wide-light")
    p.locator(".part.open .sample").wait_for()
    s.capture("loading")
    p.locator('#apps a[href="#board"]').click()
    preview("board-wide-light")
    p.locator("#theme").click()
    p.set_viewport_size({"width": 390, "height": 844})
    preview("board-compact-dark")
    s.capture("loading-phone")
    p.locator("#choose-app").select_option("orders")
    p.locator("#theme").click()
    p.set_viewport_size({"width": 1440, "height": 1024})
    preview("orders-wide-light")
    # Compare the same title region without relying on a captured pixel fixture.
    crop = """image => {
        const sample = document.createElement("canvas");
        sample.width = 216;
        sample.height = 72;
        const context = sample.getContext("2d");
        context.drawImage(framePixels(image), 0, 0);
        const data = context.getImageData(0, 0, sample.width, sample.height).data;
        if (image.id === "preview") {
            window.titlePixels = data;
            return;
        }
        // Allow minor differences in texture filtering and UNORM rounding.
        return data.reduce((n, v, i) => n + (Math.abs(v - titlePixels[i]) > 4), 0) / data.length;
    }"""
    p.locator("#preview").evaluate(crop)
    assert len(downloads) == 1
    downloads[0].continue_()
    s.ready("orders")
    difference = s.canvas.evaluate(crop)
    assert difference < 0.01, f"Preview disagrees with the compiled application ({difference:.2%})"
    assert not p.locator("#loading").is_visible() and not p.locator("#preview").count()
    print("First frame, route, theme and size before interactive startup passed", flush=True)


def hover(s):
    def rows():
        return [s.region(253, y, 60, 9) for y in (335, 382, 428)]

    p = s.page
    p.mouse.move(10, 5)
    s.wait(180)
    initial = rows()
    for index in (0, 1, 2, 0):
        p.mouse.move(*s.point(230, 338 + index * 46))
        s.wait(180)
        current = rows()
        assert [i for i in range(3) if current[i] != initial[i]] == [index], (initial, current)
    p.mouse.move(10, 5)
    s.wait(180)
    assert rows() == initial, "Hover background persisted after pointerleave"
    print("Row backgrounds follow the pointer and clear on exit", flush=True)


def orders(s):
    s.ready("orders")
    s.capture("orders")
    s.idle()
    pending = s.region(474, 123, 42, 36)
    transit = s.region(619, 123, 42, 36)
    totals = s.region(47, 123, 128, 36)
    original = s.region(52, 326, 92, 27)
    assert s.region(47, 123, 128, 36, "ink") > 100
    s.click(880, 340)
    assert s.region(629, 437, 98, 40, "blue") > 800
    s.capture("order-detail")
    s.key("Enter")
    s.wait(240)
    assert s.region(474, 123, 42, 36) != pending and s.region(619, 123, 42, 36) != transit
    assert s.region(47, 123, 128, 36) == totals
    # Only two unshipped orders remain. The sixth row must be empty.
    s.click(196, 240)
    assert s.region(52, 326, 92, 27) != original and s.region(52, 548, 92, 36, "ink") == 0
    s.click(862, 40)
    s.click(628, 508)
    assert s.region(242, 170, 468, 260, "red") > 50
    s.insert("Atelier")
    s.click(628, 508)
    assert s.region(47, 123, 128, 36) != totals and s.region(52, 326, 92, 27) != original
    s.capture("order-created")
    s.click(487, 240)
    s.insert("so-1048")
    assert s.region(52, 326, 92, 27) == original and s.region(52, 372, 92, 27, "ink") == 0
    s.key("Control+a")
    s.page.evaluate("""() => {
        const target = document.activeElement;
        for (const [type,data] of [['compositionstart',''],['compositionupdate','qing'],['compositionend','青屿']]) {
            target.dispatchEvent(new CompositionEvent(type, {bubbles:true, data}));
        }
    }""")
    s.wait(240)
    assert s.region(52, 372, 92, 27, "ink") > 5 and s.region(52, 418, 92, 27, "ink") == 0
    s.key("Control+a")
    s.page.evaluate("""() => {
        const event = new ClipboardEvent('paste', {clipboardData:new DataTransfer(), cancelable:true});
        event.clipboardData.setData('text/plain', 'Atelier');
        document.activeElement.dispatchEvent(event);
    }""")
    s.wait(200)
    assert s.region(52, 326, 92, 27) != original and s.region(52, 326, 92, 27, "ink") > 5
    assert s.region(52, 372, 92, 27, "ink") == 0
    s.key("Escape")
    s.key("Tab")
    s.page.wait_for_function("!['editor','canvas'].includes(document.activeElement.id)")
    s.page.locator("#reset").click()
    s.wait(380)
    assert s.region(47, 123, 128, 36) == totals and s.region(474, 123, 42, 36) == pending
    print("Order, validation, search, composition, paste, keyboard exit and reset passed", flush=True)


def board(s):
    s.open("board")
    first = s.region(44, 199, 211, 30)
    initial = s.region(276, 76, 635, 25)
    s.click(130, 86)
    assert s.region(44, 199, 211, 30) != first
    s.click(64, 86)
    assert s.region(44, 199, 211, 30) == first
    s.click(269, 246)
    assert s.region(44, 199, 211, 30) != first
    s.click(575, 246)
    assert s.region(276, 76, 635, 25) != initial
    s.capture("board-completed")
    s.click(881, 246)
    assert s.region(276, 76, 635, 25) == initial and s.region(44, 199, 211, 30) == first
    s.click(861, 40)
    s.insert("Backlog")
    s.click(641, 464)
    added = s.region(44, 199, 211, 30)
    assert added != first and s.region(242, 165, 55, 34, "red") == 0
    s.page.mouse.move(*s.point(132, 439))
    s.page.mouse.wheel(0, 420)
    s.wait(320)
    # Lists clamp to the last full viewport, which can include part of the preceding gutter.
    assert s.region(44, 199, 211, 30) != added and s.region(242, 165, 55, 42, "red") > 5
    assert s.region(45, 477, 201, 42, "ink") > 40
    s.capture("board-scroll")
    s.page.mouse.wheel(0, -420)
    s.wait(320)
    assert s.region(44, 199, 211, 30) == added
    print("Board filters, moves, reopen, create and wheel scrolling passed", flush=True)


def onboarding(s):
    s.open("onboarding")
    form = s.region(48, 151, 855, 220)
    # Try to skip a required step.
    s.click(290, 116)
    assert s.region(48, 151, 855, 220) == form
    s.click(865, 418)
    assert s.region(45, 235, 862, 170, "red") > 200
    s.insert("Windsor")
    s.click(876, 346)
    s.key("ArrowDown")
    s.key("Enter")
    s.wait(230)
    s.click(863, 418)
    free = s.region(797, 364, 108, 31)
    s.click(680, 211)
    paid = s.region(797, 364, 108, 31)
    s.click(480, 297)
    ten = s.region(797, 364, 108, 31)
    assert len({free, paid, ten}) == 3
    s.click(882, 341)
    s.click(862, 422)
    assert s.region(810, 383, 94, 38, "blue") > 900
    first_review = s.region(785, 345, 118, 29)
    s.capture("review")
    s.click(760, 401)
    assert s.region(797, 364, 108, 31) == ten
    s.click(741, 298)
    s.click(862, 422)
    assert s.region(785, 345, 118, 29) != first_review
    s.click(856, 401)
    assert s.region(430, 202, 90, 85, "green") > 1000
    s.capture("success")
    s.click(474, 409)
    assert s.region(48, 151, 855, 220) == form
    print("Team validation, editing, recalculation, submission and reset passed", flush=True)


def devices(s):
    s.open("devices")
    name = s.region(178, 198, 225, 31)
    s.click(133, 111)
    s.insert("DV-003")
    assert s.region(178, 198, 225, 31) != name and s.region(54, 243, 100, 34, "ink") == 0
    s.click(863, 110)
    s.click(877, 211)
    s.key("Control+a")
    s.key("Backspace")
    s.click(641, 432)
    assert s.region(260, 125, 432, 150, "red") > 50
    s.insert("Panel")
    s.click(641, 432)
    assert s.region(178, 198, 225, 31) != name and s.region(27, 22, 170, 34, "ink") > 30
    s.capture("devices-saved")
    s.click(843, 498)
    assert s.region(178, 198, 225, 31) != name


def monitor(s):
    s.open("monitor")
    assert "模拟" in s.page.locator("#stage-info strong").inner_text()
    sample = s.region(48, 126, 178, 37)
    s.wait(1400)
    assert sample != s.region(48, 126, 178, 37)
    s.click(864, 41)
    s.idle(1200)
    sample = s.region(48, 126, 178, 37)
    s.click(864, 41)
    assert sample != s.region(48, 126, 178, 37)
    s.page.locator("#manual").click()
    s.page.locator("#article .prose h1").wait_for()
    s.idle(1200)
    s.page.locator("#home").click()
    s.ready("monitor")
    s.capture("monitor-resumed")


def counter(s):
    s.open("counter")
    number = s.region(414, 184, 126, 42)
    s.click(509, 254)
    one = s.region(414, 184, 126, 42)
    assert one != number
    s.page.locator("#source").click()
    s.page.locator("#panel.code pre").wait_for()
    assert one == s.region(414, 184, 126, 42)
    s.page.set_viewport_size({"width": 900, "height": 1024})
    s.wait(360)
    assert s.canvas.bounding_box()["width"] < 900
    s.layout()
    s.page.set_viewport_size({"width": 1440, "height": 1024})
    s.wait(360)
    assert one == s.region(414, 184, 126, 42)
    s.click(437, 253)
    assert number == s.region(414, 184, 126, 42)
    s.idle(1300)
    print("Native data management, simulated monitor, resize, counter and idle frames passed", flush=True)


def inspector(s):
    p = s.page
    s.open("orders")
    s.click(879, 340)
    s.click(674, 455)
    pending = s.region(476, 123, 42, 36)
    p.locator(".part.open .utility a").first.click()
    marker = p.locator("pre.source-code .marker")
    marker.wait_for()
    assert "TableProps<Order>" in marker.text_content()
    assert marker.locator(".ln").text_content() == urlsplit(p.url).fragment.split("/")[-1]
    s.capture("source")
    p.locator("#panel select").select_option("1")
    p.wait_for_function("document.querySelector('pre.source-code')?.textContent.includes('struct Example')")
    p.go_back()
    marker.wait_for()
    p.locator("#components").click()
    p.locator(".part.open .utility a").last.click()
    p.locator("#panel .prose h1").wait_for()
    assert "#orders/docs/table" in p.url and "Table" in p.locator("#panel .prose").inner_text()
    assert s.region(476, 123, 42, 36) == pending
    p.locator("#expand").click()
    s.wait(320)
    assert s.canvas.bounding_box()["width"] > 1080 and not p.locator("#inspector").is_visible()
    p.keyboard.press("Escape")
    if not p.locator("#inspector").is_visible():
        p.locator("#expand").click()
    s.wait(300)
    s.layout()
    p.locator("#theme").click()
    p.wait_for_function("region([5,5,5,5]).ink > 10")
    s.capture("dark")
    p.locator("#theme").click()
    p.wait_for_function("region([5,5,5,5]).ink === 0")
    assert s.region(476, 123, 42, 36) == pending
    p.keyboard.press("Control+k")
    search = p.locator("#finder input")
    search.fill("不存在abcdef")
    p.locator("#results .empty").wait_for()
    search.fill("Button")
    search.press("ArrowDown")
    p.keyboard.press("Enter")
    p.locator("#article .prose h1").wait_for()
    assert p.url.endswith("#docs/button") and "Button" in p.locator("#article .prose").inner_text()
    assert p.locator("#directory .index a").count() == 81
    s.capture("docs")
    p.go_back()
    s.ready("orders")
    assert s.region(476, 123, 42, 36) == pending
    assert len([url for url in s.requests if url.endswith("app.wasm.gz")]) == 1
    print("Source, line selection, documentation, keyboard search, history, theme and state passed", flush=True)


def density(s):
    p = s.page
    p.emulate_media(reduced_motion="no-preference")
    s.wait(380)
    session = p.context.new_cdp_session(p)
    try:
        s.click(493, 240)
        s.insert("so-1048")
        session.send("Emulation.setDeviceMetricsOverride",
                     {"width": 1440, "height": 1024, "deviceScaleFactor": 1.5, "mobile": False})
        s.key("Control+a")
        s.insert("so-1042")
        p.wait_for_function("() => {const c = document.querySelector('#canvas'); return c.width === Math.ceil(c.clientWidth * 1.5)}")
        assert s.region(52, 326, 92, 27, "ink") > 10 and s.region(52, 372, 92, 27, "ink") == 0
        s.capture("fractional-dpr")
        # Switch apps while a modal is opening with the normal motion setting.
        p.mouse.click(*s.point(879, 340))
        p.locator('#apps a[href="#counter"]').click()
        s.ready("counter")
    finally:
        session.send("Emulation.clearDeviceMetricsOverride")
        session.detach()
    s.click(511, 255)
    p.wait_for_function("() => {const c = document.querySelector('#canvas'); return c.width === c.clientWidth}")
    # The button ripple can last longer than the transition of the background.
    s.wait(2300)
    s.idle()
    print("Live DPR change, input during resize, normal motion and teardown passed", flush=True)


def mobile(s):
    p = s.page
    s.start()
    s.ready("orders")
    assert s.canvas.evaluate("c => c.width === 2*c.clientWidth && c.height === 2*c.clientHeight")
    assert p.locator("#choose-app").is_visible()
    s.capture("phone")
    before = s.region(181, 87, 142, 43)
    p.touchscreen.tap(*s.point(322, 312))
    s.wait(290)
    assert s.region(228, 389, 109, 46, "blue") > 1600
    s.capture("phone-detail")
    p.touchscreen.tap(*s.point(278, 418))
    s.wait(300)
    after = s.region(181, 87, 142, 43)
    assert after != before
    for width in (320, 768, 1280, 390):
        p.set_viewport_size({"width": width, "height": 940})
        s.wait(400)
        s.layout()
        s.capture("width-" + str(width))
    assert s.region(181, 87, 142, 43) == after

    def choose(name):
        p.locator("#choose-app").select_option(name)
        s.ready(name)
        assert not p.locator("#stage-info button").is_visible()
        assert s.canvas.evaluate("c => Math.abs(c.clientWidth - c.getBoundingClientRect().width) < 1")

    def tap(x, y):
        p.touchscreen.tap(*s.point(x, y))
        s.wait(230)

    choose("board")
    initial = s.region(30, 102, 318, 19)
    first = s.region(34, 232, 214, 23)
    tap(310, 273)
    tap(310, 273)
    assert s.region(30, 102, 318, 19) != initial and s.region(34, 232, 214, 23) == first
    s.capture("phone-board")
    tap(310, 273)
    assert s.region(30, 102, 318, 19) == initial
    tap(305, 28)
    s.insert("Backlog")
    tap(300, 493)
    assert s.region(34, 232, 214, 23) != first
    tap(108, 625)
    assert s.region(34, 366, 194, 24, "ink") == 0
    tap(182, 149)
    assert s.region(34, 366, 194, 24, "ink") > 40

    choose("onboarding")
    tap(311, 380)
    assert s.region(23, 200, 322, 165, "red") > 400
    s.insert("Studio")
    tap(307, 315)
    s.key("ArrowDown")
    s.key("Enter")
    s.wait(200)
    tap(311, 379)
    free = s.region(238, 318, 108, 24)
    tap(262, 179)
    paid = s.region(238, 318, 108, 24)
    tap(181, 254)
    assert len({free, paid, s.region(238, 318, 108, 24)}) == 3
    s.capture("phone-plan")

    choose("devices")
    original = s.region(28, 204, 137, 28)
    tap(319, 221)
    s.key("Control+a")
    s.insert("Studio")
    tap(298, 422)
    assert s.region(28, 204, 137, 28) != original
    s.capture("phone-devices")

    p.set_viewport_size({"width": 375, "height": 940})
    choose("monitor")
    assert s.region(24, 95, 80, 32, "ink") > 100
    sample = s.region(24, 95, 80, 32)
    s.wait(1300)
    assert s.region(24, 95, 80, 32) != sample
    tap(306, 28)
    s.idle(1150)
    s.capture("phone-monitor")
    p.set_viewport_size({"width": 320, "height": 940})
    s.wait(300)
    assert p.locator("#stage-info button").is_visible()
    p.locator("#stage-info button").click()
    assert p.locator("#scroller").evaluate("e => e.scrollWidth > e.clientWidth")
    p.locator("#stage-info button").click()
    s.layout()
    print("Touch, DPR 2, compact workflows, pagination, responsive layouts and fit passed", flush=True)


def recovery(s):
    s.start("?lang=en#docs/web")
    p = s.page
    p.locator("#article .prose h1").wait_for()
    assert p.locator("html").get_attribute("lang") == "en" and not p.locator("#examples").is_visible()
    assert not any("/preview/" in url or url.endswith((".wasm.gz", ".ttf", ".otf", "/app.js", "/webgpu.js", ".wgsl"))
                   for url in s.requests)
    p.route("**/preview/*.png", lambda route: route.abort())
    p.route("**/app.wasm.gz", lambda route: route.abort(), times=1)
    pending = []

    def fail_source(route):
        pending.append(p.locator('#panel.code [role="status"]').is_visible() and
                       p.locator('[aria-label="Copy file"]').is_disabled())
        route.abort()

    p.route("**/source/orders.cpp.txt", fail_source)
    p.evaluate("location.hash = 'orders/code'")
    p.locator("#retry").wait_for(timeout=30000)
    p.locator("#panel .primary-button").wait_for()
    p.unroute("**/source/orders.cpp.txt", fail_source)
    p.locator("#panel .primary-button").click()
    assert pending == [True]
    p.locator("pre.source-code").wait_for()
    assert p.locator('[aria-label="Copy file"]').is_enabled()
    p.locator("#guide").click()
    p.locator('#panel a[href="#orders/docs/form"]').click()
    p.locator("#panel .prose h1").wait_for()
    s.capture("failed-download")
    p.route("**/fonts/input-*", lambda route: route.abort())
    p.locator("#retry").click()
    s.ready("orders")
    p.locator("#retry-fonts").wait_for()
    p.unroute("**/fonts/input-*")
    p.locator("#components").click()
    p.locator(".part.open .sample").wait_for()
    # Hold both supplemental fonts until an edit is in progress. Completing
    # the requests must replace missing glyphs without resetting the editor.
    held = []
    p.route("**/fonts/input-*", lambda route: held.append(route))
    p.locator("#retry-fonts").click()
    s.click(465, 240)
    s.insert("鸽蝶")
    s.key("ArrowLeft")
    s.wait(170)
    assert len(held) == 2 and p.locator("#font-progress").is_visible()
    unresolved = s.region(404, 230, 26, 19)
    for request in held:
        request.continue_()
    p.locator("#font-progress").wait_for(state="hidden", timeout=125000)
    assert not p.locator("#retry-fonts").is_visible()
    s.wait(250)
    assert p.evaluate("document.activeElement.id") == "editor"
    assert s.region(404, 230, 26, 19) != unresolved
    s.insert("A")
    s.key("End")
    s.wait(160)
    edited = s.region(404, 230, 34, 19)
    s.key("Control+a")
    s.insert("鸽A蝶")
    assert s.region(404, 230, 34, 19) == edited
    s.insert("𪛖")
    assert p.evaluate("document.activeElement.id") == "editor" and not p.locator("#retry").is_visible()
    p.locator("#reset").click()
    s.wait(320)
    s.capture("english")
    print("Docs-only route, English UI, failed downloads and late fonts during editing passed", flush=True)


def device_loss(s):
    p = s.page
    s.open("orders")
    p.locator("#reset").click()
    s.wait(300)
    s.click(880, 340)
    s.key("Enter")
    s.wait(300)
    s.click(487, 240)
    s.insert("so-1048")
    assert s.region(52, 326, 92, 27, "ink") > 10 and s.region(52, 372, 92, 27, "ink") == 0
    draws = p.evaluate("gpuFrames")
    p.evaluate("testDevice.destroy()")
    p.locator('canvas[data-renderer="Canvas 2D"][aria-busy="false"]').wait_for()
    assert p.evaluate("document.activeElement.id") == "editor"
    assert s.region(52, 326, 92, 27, "ink") > 10 and s.region(52, 372, 92, 27, "ink") == 0
    s.key("Control+a")
    s.insert("so-1042")
    assert s.region(52, 326, 92, 27, "ink") > 10 and s.region(52, 372, 92, 27, "ink") == 0
    s.key("Control+a")
    s.key("Backspace")
    s.wait(260)
    pending = s.region(474, 123, 42, 36)
    s.capture("device-lost")
    p.locator("#reset").click()
    s.wait(350)
    assert s.region(474, 123, 42, 36) != pending, "Shipment was lost during renderer switch"
    assert p.evaluate("gpuFrames") == draws and sum(u.endswith("/app.wasm.gz") for u in s.requests) == 1
    hover(s)
    print("Device loss preserves the order, active edit and event handling without reloading Wasm", flush=True)


def unavailable(s):
    s.page.add_init_script("""GPU.prototype.requestAdapter = async () => {
        window.adapterRejected = true;
        throw new Error("Test adapter rejection");
    };""")
    s.start("#counter")
    s.ready("counter")
    assert s.page.evaluate("window.adapterRejected && !window.gpuFrames")
    assert s.canvas.get_attribute("data-renderer") == "Canvas 2D"
    number = s.region(414, 184, 126, 42)
    s.click(509, 254)
    assert s.region(414, 184, 126, 42) != number
    print("Rejected adapter falls back to an interactive Canvas 2D surface", flush=True)


def run(browser, url, revision, output, require_webgpu=False):
    desktop = [first_frame, hover, orders, board, onboarding, devices, monitor, counter, inspector, density]
    cases = [
        ({}, desktop),
        ({"width": 390, "scale": 2, "touch": True}, [mobile]),
        ({}, [recovery]),
    ]
    if require_webgpu:
        desktop.append(device_loss)
        cases.append(({}, [unavailable]))
    for options, checks in cases:
        sample = Showcase(browser, url, revision, output, require_webgpu=require_webgpu and unavailable not in checks,
                          **options)
        try:
            for check in checks:
                check(sample)
        except Exception:
            sample.capture("failure")
            if sample.errors:
                print(sample.errors)
            raise
        sample.finish()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--url", help="Published Pages root, including the project directory")
    target.add_argument("--site", type=Path, default=ROOT / "out/web-pages")
    parser.add_argument("--revision", help="Full SHA deployed by the Pages build (defaults to HEAD)")
    parser.add_argument("--executable", help="Optional Chromium binary to use instead of the Playwright installation")
    parser.add_argument("--require-webgpu", action="store_true", help="Require GPU draws and exercise renderer loss")
    parser.add_argument("--screenshots", type=Path, help="Capture interaction states below out/")
    options = parser.parse_args()
    revision = options.revision or subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if options.screenshots:
        if (ROOT / "out").resolve() not in options.screenshots.resolve().parents:
            parser.error("Keep screenshots under out/")
        options.screenshots.mkdir(parents=True, exist_ok=True)
    if not options.url and not (options.site / "index.html").is_file():
        parser.error("Generate out/web-pages with tools/build_web.py first")
    target = nullcontext(options.url.rstrip("/") + "/") if options.url else serve(options.site)
    with target as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=options.executable)
        try:
            run(browser, url, revision, options.screenshots, options.require_webgpu)
            print(f"Chromium {browser.version} checked {url} at {revision}")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
