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
    chars = {code for code in range(32, 0x250)}
    chars.update(range(0x2000, 0x2070))
    chars.update(range(0x3000, 0x3040))
    chars.update(range(0xFF01, 0xFF60))
    # The shared text engine uses the replacement glyph when none of the
    # installed faces cover a scalar, including while extra faces are in flight.
    chars.add(0xFFFD)
    for folder in ["web", "examples/desktop", "include/ryn", "src/component", "src/i18n"]:
        for source in (ROOT / folder).rglob("*"):
            if source.suffix in (".cpp", ".hpp", ".inc"):
                chars.update(map(ord, source.read_text(encoding="utf-8")))
    return chars


def input_characters() -> set[int]:
    return {ord(ch) for high in range(0xB0, 0xD8) for low in range(0xA1, 0xFF)
            for ch in bytes([high, low]).decode("gb2312", "ignore")}


def build_fonts(output: Path) -> tuple[list[str], list[str]]:
    cache = ROOT / "out/demo-differential/archives"
    sys.path.insert(0, str(fonttools_library(cache, "BUNDLED")))
    from fontTools import subset
    from fontTools.ttLib import TTFont

    # Load all application copy in both weights up front. Two independent
    # fallback files cover the rest of the common set without duplicating it.
    chars = repertoire()
    common = input_characters()
    extra = common - chars
    records = [row for row in central_fonts() if row["weight"] in (400, 600) and row["identity"] != "noto-emoji"]
    stamp = hashlib.sha256(Path(__file__).read_bytes() + json.dumps([records, sorted(chars)]).encode()).hexdigest()
    directory = ROOT / "out/web-fonts" / stamp
    directory.mkdir(parents=True, exist_ok=True)
    names = [row["filename"] for row in records]
    fallbacks = [row["filename"] for row in records if row["identity"] == "noto-sans-cjk-sc"]
    supplements = ["input-" + name for name in fallbacks]
    licenses = ["noto-sans-OFL.txt", "noto-sans-cjk-sc-OFL.txt"]
    manifest = directory / "checksums.json"
    if not manifest.is_file():
        with TemporaryDirectory(dir=directory) as temp:
            full = Path(temp) / "sources"
            prepare_fonts(full, weights=(400, 600), emoji=False)
            parts = [(name, name, chars) for name in names]
            parts.extend((name, "input-" + name, extra) for name in fallbacks)
            for source, name, points in parts:
                with TTFont(full / source, recalcTimestamp=False) as font:
                    options = subset.Options()
                    options.name_IDs = ["*"]
                    cutter = subset.Subsetter(options)
                    cutter.populate(unicodes=points)
                    cutter.subset(font)
                    required = points & common if source in fallbacks else {0xFFFD}
                    if not required.issubset(font.getBestCmap()):
                        raise ValueError(f"Missing required glyphs in {name}")
                    font.save(directory / name)
            for name in licenses:
                shutil.copyfile(full / name, directory / name)
        manifest.write_text(json.dumps({n: sha(directory / n) for n in names + supplements + licenses}), encoding="utf-8")
    expected = json.loads(manifest.read_text(encoding="utf-8"))
    output.mkdir(exist_ok=True, parents=True)
    for name in names + supplements + licenses:
        if sha(directory / name) != expected[name]:
            raise RuntimeError(f"Invalid cached font asset: {name}")
        shutil.copyfile(directory / name, output / name)
    return names, supplements
