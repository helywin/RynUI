"""Check a Pages build from the same checkout before deployment (standard library only)."""
from __future__ import annotations

import argparse
import gzip
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise AssertionError(message)


class Links(HTMLParser):
    def __init__(self, source: Path, entries: set[str]):
        super().__init__()
        self.source = source
        self.entries = entries
        self.feed(source.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        require(tag not in {"script", "iframe", "object", "embed", "form"},
                f"Unexpected {tag} in {self.source}")
        if tag != "a":
            return
        url = attrs["href"]
        if url.startswith("#docs/"):
            require(url[6:] in self.entries, f"Missing document {url} in {self.source}")
        else:
            require(url.startswith(("https://", "http://", "mailto:")) and "noopener" in attrs.get("rel", ""),
                    f"Unresolved external link {url} in {self.source}")


def check(site: Path, revision: str) -> None:
    require(re.fullmatch(r"[0-9a-f]{40}", revision), "Use a full revision")
    assets = site / "assets" / revision
    catalog = json.loads((assets / "catalog.json").read_text(encoding="utf-8"))
    index = (site / "index.html").read_text(encoding="utf-8")
    require(catalog["revision"] == revision and f'v{catalog["version"]}<' in index, "Version mismatch")
    require("./assets/" + revision + "/site.js" in index and "@assets@" not in index, "Unversioned shell")
    required = {"app.js", "app.wasm.gz", "host.js", "player.js", "site.js", "site.css", "logo.svg", "catalog.json"}
    required.update({"webgpu.js", "scene.wgsl"})
    glue = (assets / "app.js").read_text(encoding="utf-8")
    for script in ("player.js", "host.js"):
        calls = re.findall(r"\.(_(?:ryn|showcase)_[a-z_]+)\(", (assets / script).read_text(encoding="utf-8"))
        missing = sorted(set(calls) - set(re.findall(r"_(?:ryn|showcase)_[a-z_]+", glue)))
        require(not missing, f"Stale compiled module for {script}: {missing}")
    module = (assets / "app.wasm.gz").read_bytes()
    require(len(module) == catalog["moduleBytes"] and gzip.decompress(module)[:8] == b"\x00asm\x01\x00\x00\x00",
            "Invalid compressed WebAssembly module")
    require(len(set(catalog["fonts"])) == 4, "Missing font weight or fallback")
    fonts = catalog["fonts"] + catalog["inputFonts"]
    require(len(set(fonts)) == len(fonts) == 6, "Expected two separate input fallback fonts")
    required.update("fonts/" + name for name in fonts)
    initial = sum((assets / "fonts" / name).stat().st_size for name in catalog["fonts"])
    extra = sum((assets / "fonts" / name).stat().st_size for name in catalog["inputFonts"])
    require(initial < extra, "The common input set should stay off the first-frame path")
    license_index = (assets / "licenses/index.html").read_text(encoding="utf-8")
    notices = set(re.findall(r'href="([^"/]+\.txt)"', license_index))
    for name in ("noto-sans-OFL", "noto-sans-cjk-sc-OFL", "freetype", "harfbuzz", "stb", "utf8proc", "sheenbidi",
                 "ant-design-icons", "ant-design-empty", "ant-design-result", "emscripten"):
        require(name + ".txt" in notices, f"Missing license for {name}")
    require(any(x.startswith("qrcodegen-") for x in notices), "Missing qrcodegen license")
    required.add("licenses/index.html")
    required.update("licenses/" + name for name in notices)

    docs = {d["id"]: d for d in catalog["documents"]}
    require(len(docs) == len(catalog["documents"]) and "web" in docs, "Duplicate or missing guide")
    require(len([d for d in docs.values() if d["group"] != "Guides"]) == 73, "Component directory incomplete")
    for doc in docs.values():
        path = "docs/" + doc["doc"] + ".html"
        require((ROOT / doc["path"]).is_file(), doc["path"])
        if path not in required:
            Links(assets / path, set(docs))
            required.add(path)
    metadata = json.loads((ROOT / "web/examples.json").read_text(encoding="utf-8"))
    expected = {app["id"]: app for app in metadata}
    require([a["id"] for a in catalog["apps"]] ==
            ["orders", "board", "onboarding", "devices", "monitor", "counter"], "Missing example or wrong landing")
    markers = 0
    for app in catalog["apps"]:
        frames = set()
        for layout in ("wide", "compact"):
            for theme in ("light", "dark"):
                path = f"preview/{app['id']}-{layout}-{theme}.png"
                frame = (assets / path).read_bytes()
                require(frame.startswith(b"\x89PNG\r\n\x1a\n") and frame.endswith(bytes.fromhex("49454e44ae426082")),
                        f"Invalid first frame {path}")
                frames.add(frame)
                required.add(path)
        require(len(frames) == 4, f"Missing layout or theme variant for {app['id']}")
        for path in app["files"]:
            name = "source/" + Path(path).name + ".txt"
            required.add(name)
            require((ROOT / path).read_text(encoding="utf-8") == (assets / name).read_text(encoding="utf-8"),
                    f"Source drift in {path}")
        lines = (ROOT / app["files"][0]).read_text(encoding="utf-8").splitlines()
        for (key, _, marker), (actual, _, number) in zip(expected[app["id"]]["components"], app["components"], strict=True):
            require(key == actual and key in docs and 0 < number <= len(lines) and marker in lines[number - 1],
                    f"Incorrect {app['id']} source link for {key}")
            markers += 1
    actual = set()
    for path in site.rglob("*"):
        require(not path.is_symlink(), f"Symlink in deployment: {path}")
        if path.is_file():
            require(path.stat().st_size or path.name == ".nojekyll", f"Empty asset: {path}")
            actual.add(path.relative_to(site).as_posix())
    complete = {"index.html", ".nojekyll"} | {f"assets/{revision}/{name}" for name in required}
    require(actual == complete, f"Unexpected or missing artifacts: {sorted(actual ^ complete)}")
    print(f"{len(actual)} files, {len(docs)} directory entries, {markers} source links, {len(notices)} notices verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=ROOT / "out/web-pages")
    parser.add_argument("--revision")
    args = parser.parse_args()
    check(args.site, args.revision or subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip())
