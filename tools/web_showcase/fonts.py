"""Build two real, locally served weights from the native resource lock."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

from demo_reference_web.font_resources import ROOT, central_fonts, fonttools_library, prepare_fonts, sha


def repertoire() -> set[int]:
    # Include editable Chinese, not just the text already visible in the examples.
    chars = {code for code in range(32, 0x250)}
    chars.update(range(0x2000, 0x2070))
    chars.update(range(0x3000, 0x3040))
    chars.update(range(0xFF01, 0xFF60))
    for high in range(0xB0, 0xD8):
        for low in range(0xA1, 0xFF):
            chars.update(map(ord, bytes([high, low]).decode("gb2312", "ignore")))
    for folder in ["web", "examples/desktop", "src/i18n"]:
        for source in (ROOT / folder).rglob("*"):
            if source.suffix in (".cpp", ".hpp", ".inc"):
                chars.update(map(ord, source.read_text(encoding="utf-8")))
    return chars


def build_fonts(output: Path) -> list[str]:
    cache = ROOT / "out/demo-differential/archives"
    sys.path.insert(0, str(fonttools_library(cache, "BUNDLED")))
    from fontTools import subset
    from fontTools.ttLib import TTFont

    chars = repertoire()
    records = [row for row in central_fonts() if row["weight"] in (400, 600) and row["identity"] != "noto-emoji"]
    stamp = hashlib.sha256(Path(__file__).read_bytes() + json.dumps([records, sorted(chars)]).encode()).hexdigest()
    directory = ROOT / "out/web-fonts" / stamp
    directory.mkdir(parents=True, exist_ok=True)
    names = [row["filename"] for row in records]
    licenses = ["noto-sans-OFL.txt", "noto-sans-cjk-sc-OFL.txt"]
    manifest = directory / "checksums.json"
    if not manifest.is_file():
        with TemporaryDirectory(dir=directory) as temp:
            full = Path(temp) / "sources"
            prepare_fonts(full, weights=(400, 600), emoji=False)
            for name in names:
                with TTFont(full / name, recalcTimestamp=False) as font:
                    options = subset.Options()
                    options.name_IDs = ["*"]
                    cutter = subset.Subsetter(options)
                    cutter.populate(unicodes=chars)
                    cutter.subset(font)
                    font.save(directory / name)
            for name in licenses:
                shutil.copyfile(full / name, directory / name)
        manifest.write_text(json.dumps({n: sha(directory / n) for n in names + licenses}), encoding="utf-8")
    expected = json.loads(manifest.read_text(encoding="utf-8"))
    output.mkdir(exist_ok=True, parents=True)
    for name in names + licenses:
        if sha(directory / name) != expected[name]:
            raise RuntimeError(f"Invalid cached font asset: {name}")
        shutil.copyfile(directory / name, output / name)
    return names
