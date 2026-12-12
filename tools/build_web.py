"""Assemble the public RynUI site from a Release build and a fixed set of repository files."""
from __future__ import annotations

import argparse
import gzip
from html import escape
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt

from package_desktop import cache
from update_ant_design_gallery_catalog import UPSTREAM_VERSION
from web_showcase.fonts import build_fonts

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
BUILD = ROOT / "out/build/web-emscripten"
SITE = ROOT / "out/web-pages"
REPO = "https://github.com/helywin/RynUI"
GUIDES = {
    "web": ("浏览器接入", "Browser guide"),
    "desktop": ("第一个 C++ 程序", "First C++ app"),
    "design-tokens": ("主题与设计变量", "Design tokens"),
    "i18n": ("国际化", "Internationalization"),
    "ui-dispatch": ("跨线程更新", "UI dispatcher"),
    "resources": ("应用资源", "App resources"),
    "renderer-contract": ("渲染后端约定", "Renderer contract"),
    "architecture": ("架构设计", "Architecture"),
}
SHARED_DOCS = {
    "badge": "tag-and-badge", "tag": "tag-and-badge", "space": "flex-space", "flex": "flex-space",
    "dropdown": "menu-dropdown", "menu": "menu-dropdown", "notification": "message-notification",
    "message": "message-notification", "result": "empty-result", "empty": "empty-result",
    "alert": "feedback", "spin": "feedback", "progress": "feedback", "list": "list-migration", "qr-code": "qrcode",
}


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def read_catalog() -> list[dict]:
    source = ROOT / "gallery/ant-design" / UPSTREAM_VERSION / "source-manifest.json"
    catalog = json.loads(read(source))
    entries = [dict(id=k, title=title, name=name, category="开发指南", group="Guides", path=f"docs/{k}.md")
               for k, (title, name) in GUIDES.items()]
    for category in catalog["categories"]:
        for item in category["components"]:
            key = item["identity"].split(".")[-1]
            doc = SHARED_DOCS.get(key, key) + ".md"
            path = ROOT / "docs" / doc
            if not path.is_file():
                path = ROOT / "docs/components" / doc
            entries.append(dict(id=key, title=item["chinese_name"], name=item["english_name"],
                                category=category["chinese_name"], group=category["name"],
                                path=path.relative_to(ROOT).as_posix()))
    if len({entry["id"] for entry in entries}) != len(GUIDES) + 73:
        raise ValueError("Unexpected component catalog")
    return entries


def resolve_url(url: str, source: Path, index: dict[str, str], revision: str) -> str:
    parts = urlsplit(url)
    if parts.scheme:
        if parts.scheme not in ("http", "https", "mailto"):
            raise ValueError(f"Unsupported link in {source.name}")
        return url
    if parts.netloc:
        raise ValueError("No protocol-relative links in the site")
    target = (source.parent / unquote(parts.path)).resolve() if parts.path else source
    relative = target.relative_to(ROOT).as_posix()
    # Keep source line references and deep Markdown anchors on the canonical blob.
    if relative in index and not parts.fragment:
        return "#docs/" + index[relative]
    if not target.exists():
        raise ValueError(f"Missing local link from {source.name}: {relative}")
    kind = "tree" if target.is_dir() else "blob"
    fragment = "#" + parts.fragment if parts.fragment else ""
    return f"{REPO}/{kind}/{revision}/{relative}{fragment}"


def documents(assets: Path, entries: list[dict], revision: str) -> None:
    directory = assets / "docs"
    directory.mkdir()
    index = {entry["path"]: Path(entry["path"]).stem for entry in entries}
    for entry in reversed(entries):
        index[entry["path"]] = entry["id"]
    renderer = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
    for path in index:
        source = ROOT / path
        tokens = renderer.parse(read(source))
        for token in tokens:
            for child in token.children or []:
                if child.type == "link_open":
                    url = resolve_url(child.attrGet("href"), source, index, revision)
                    child.attrSet("href", url)
                    if not url.startswith("#"):
                        child.attrSet("target", "_blank")
                        child.attrSet("rel", "noopener noreferrer")
                elif child.type == "image":
                    # Keep documentation local and free of external image requests.
                    child.type = "text"
                    child.tag = ""
                    child.content = child.content or "Image"
        html = renderer.renderer.render(tokens, renderer.options, {})
        (directory / (source.stem + ".html")).write_text(html, encoding="utf-8")
    for entry in entries:
        entry["doc"] = Path(entry["path"]).stem


def examples(assets: Path, entries: list[dict]) -> list[dict]:
    catalog = {entry["id"] for entry in entries}
    apps = json.loads(read(WEB / "examples.json"))
    sources = assets / "source"
    sources.mkdir()
    for app in apps:
        if not re.fullmatch("[a-z]+", app["id"]) or f'"{app["id"]}"' not in read(WEB / "showcase.cpp"):
            raise ValueError("Unknown showcase export")
        first = app["files"][0]
        if first.startswith("web/") and app["id"] != "counter":
            app["files"].append("web/examples.hpp")
        for name in app["files"]:
            path = (ROOT / name).resolve()
            if path.parent not in (WEB, ROOT / "examples/desktop") or path.suffix not in (".hpp", ".cpp"):
                raise ValueError(f"Invalid source file {path}")
            (sources / (path.name + ".txt")).write_text(read(path), encoding="utf-8", newline="\n")
        code = read(ROOT / first).splitlines()
        for row in app["components"]:
            key, _, marker = row
            if key not in catalog:
                raise ValueError(f"Unknown component {key}")
            row[2] = next((number for number, line in enumerate(code, 1) if marker in line), 0)
            if not row[2]:
                raise ValueError(f"Unresolved source marker {marker} in {first}")
    return apps


def notices(assets: Path, settings: dict) -> None:
    licenses = assets / "licenses"
    licenses.mkdir()
    for name in ("ant-design-icons", "ant-design-empty", "ant-design-result"):
        shutil.copyfile(ROOT / "third_party" / name / "LICENSE", licenses / (name + ".txt"))
    qr, = (ROOT / "third_party/licenses").glob("qrcodegen-*.txt")
    shutil.copyfile(qr, licenses / qr.name)
    for name, relative in (("freetype", "docs/FTL.TXT"), ("harfbuzz", "COPYING"), ("stb", "LICENSE"),
                           ("utf8proc", "LICENSE.md"), ("sheenbidi", "LICENSE")):
        source = settings.get("FETCHCONTENT_SOURCE_DIR_RYNUI_" + name.upper()) or BUILD / "_deps" / f"rynui_{name}-src"
        shutil.copyfile(Path(source) / relative, licenses / f"{name}.txt")
    for item in (assets / "fonts").glob("*-OFL.txt"):
        item.rename(licenses / item.name)
    shutil.copyfile(Path(os.environ["EMSDK"]) / "upstream/emscripten/LICENSE", licenses / "emscripten.txt")
    links = "".join(f'<li><a href="{path.name}">{escape(path.stem)}</a></li>' for path in sorted(licenses.glob("*.txt")))
    (licenses / "index.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>RynUI · Third-party notices</title>'
        '<meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="../site.css">'
        '<main class="article"><h1>RynUI · Third-party notices</h1>'
        '<p>Portions of this software are copyright © The FreeType Project (www.freetype.org). All rights reserved.</p>'
        '<p>This site embeds subsets of Noto Sans and Noto Sans CJK SC, in regular and semibold weights.</p>'
        f'<ul>{links}</ul><a href="../../../">RynUI</a></main></html>', encoding="utf-8")

def assemble(destination: Path, revision: str) -> None:
    settings = cache(BUILD)
    if (settings.get("RYNUI_PLATFORM_BACKEND") != "BROWSER" or settings.get("RYNUI_RENDER_BACKENDS") != "WEBGPU;CANVAS"
            or settings.get("RYNUI_DEPENDENCY_MODE") != "BUNDLED"):
        raise ValueError("Use the bundled web-emscripten preset for the site")
    assets = destination / "assets" / revision
    assets.mkdir(parents=True)
    release = BUILD / "web/Release"
    wasm = (release / "rynui_showcase.wasm").read_bytes()
    if not wasm.startswith(b"\0asm"):
        raise ValueError("Invalid Wasm module")
    # Pages cannot set custom Content-Encoding. Serve a compressed module
    # explicitly and decompress it once inside the browser.
    compressed = gzip.compress(wasm, compresslevel=9, mtime=0)
    (assets / "app.wasm.gz").write_bytes(compressed)
    shutil.copyfile(release / "rynui_showcase.mjs", assets / "app.js")
    shutil.copyfile(ROOT / "src/platform/browser/host.mjs", assets / "host.js")
    renderer = ROOT / "src/renderer/webgpu"
    shutil.copyfile(renderer / "webgpu.mjs", assets / "webgpu.js")
    shutil.copyfile(renderer / "scene.wgsl", assets / "scene.wgsl")
    shutil.copyfile(WEB / "player.mjs", assets / "player.js")
    for name in ("site.css", "site.js", "logo.svg"):
        shutil.copyfile(WEB / name, assets / name)
    entries = read_catalog()
    apps = examples(assets, entries)
    documents(assets, entries, revision)
    fonts, supplements = build_fonts(assets / "fonts")
    notices(assets, settings)
    index = dict(apps=apps, documents=entries, revision=revision, version=settings["CMAKE_PROJECT_VERSION"],
                 fonts=fonts, inputFonts=supplements, repository=REPO, moduleBytes=len(compressed))
    write_json(assets / "catalog.json", index)
    subprocess.run([os.environ["EMSDK_NODE"], ROOT / "tools/web_showcase/first_frames.mjs", release, assets],
                   check=True)
    (destination / "index.html").write_text(
        read(WEB / "index.html").replace("@assets@", f"./assets/{revision}").replace("@version@", index["version"]),
        encoding="utf-8")
    (destination / ".nojekyll").touch()
    size = sum((assets / "fonts" / name).stat().st_size for name in fonts)
    extra = sum((assets / "fonts" / name).stat().st_size for name in supplements)
    print(f"{len(apps)} examples | {len(entries)} entries | {len(compressed):,} Wasm bytes | "
          f"{size:,} initial and {extra:,} deferred font bytes")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", help="Full Git commit of a source archive")
    args = parser.parse_args()
    revision = args.revision or subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Expected a full source revision")
    if SITE.is_symlink() or SITE.resolve().parent != ROOT / "out" or (SITE.exists() and not (SITE / ".nojekyll").is_file()):
        raise ValueError("Refusing to replace a directory not generated by the site builder")
    with tempfile.TemporaryDirectory(dir=ROOT / "out") as temp:
        output = Path(temp) / "site"
        assemble(output, revision)
        if SITE.exists():
            shutil.rmtree(SITE)
        output.rename(SITE)
    print(SITE)


if __name__ == "__main__":
    main()
