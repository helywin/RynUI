"""Stage, archive and smoke-test a relocated Release build. All output lives in out/."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = sys.platform == "win32"
PRESET = "windows-msvc" if WINDOWS else "linux-gcc"
DRIVER = "direct3d12" if WINDOWS else "vulkan"
SHADER = "dxil" if WINDOWS else "spirv"
APPS = ("desk", "rynui_device_monitor", "rynui_device_manager", "rynui_token_gallery")


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def cache(build):
    entries = {}
    for line in (build / "CMakeCache.txt").read_text(encoding="utf-8").splitlines():
        key, equal, value = line.partition("=")
        if equal and ":" in key and not key.startswith(("//", "#")):
            entries[key.split(":")[0]] = value
    return entries


def install(build, dest):
    subprocess.run(["cmake", "--install", str(build), "--config", "Release",
                    "--prefix", str(dest), "--component", "RynUIDesktop"], check=True)


def copy_docs(build, settings, dest):
    for relative in ("docs/desktop.md", "docs/ui-dispatch.md", "docs/resources.md",
                     "docs/development/building.md", "docs/development/third-party.md",
                     "examples/desktop_app/CMakeLists.txt", "examples/desktop_app/CMakePresets.json",
                     "examples/desktop_app/main.cpp"):
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    shutil.copyfile(ROOT / "docs/desktop-package.md", dest / "README.md")
    licenses = dest / "licenses"
    licenses.mkdir()
    for name in ("ant-design-icons", "ant-design-result", "ant-design-empty"):
        shutil.copyfile(ROOT / "third_party" / name / "LICENSE", licenses / f"{name}.txt")
    for name in ("qrcodegen", "libdecor"):
        if WINDOWS and name == "libdecor":
            continue
        notice, = (ROOT / "third_party/licenses").glob(f"{name}-*.txt")
        shutil.copyfile(notice, licenses / notice.name)
    for name, path in (("sdl3", "LICENSE.txt"), ("rynui_freetype", "docs/FTL.TXT"),
                       ("rynui_harfbuzz", "COPYING"), ("rynui_stb", "LICENSE"),
                       ("rynui_utf8proc", "LICENSE.md"), ("rynui_sheenbidi", "LICENSE")):
        source = settings.get(f"FETCHCONTENT_SOURCE_DIR_{name.upper()}") or build / "_deps" / f"{name}-src"
        shutil.copyfile(Path(source) / path, licenses / f"{name.removeprefix('rynui_')}.txt")


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def checksums(folder):
    return "".join(f"{digest(path)}  {path.relative_to(folder).as_posix()}\n"
                   for path in sorted(folder.rglob("*")) if path.is_file() and path.name != "SHA256SUMS")


def verify(folder, logs):
    logs.mkdir(parents=True)
    env = dict(os.environ, SDL_GPU_DRIVER=DRIVER)
    if WINDOWS:
        system = Path(os.environ["SystemRoot"])
        env["PATH"] = os.pathsep.join((str(system / "System32"), str(system)))
    else:
        for key in ("LD_LIBRARY_PATH", "LD_PRELOAD", "LIBDECOR_PLUGIN_DIR"):
            env.pop(key, None)
    for app in APPS:
        binary = folder / "bin" / (app + (".exe" if WINDOWS else ""))
        check(binary.is_file(), f"Missing {binary}")
        if not WINDOWS:
            local = folder / "lib/libdecor-0.so.0"
            libs = subprocess.check_output(["ldd", str(binary)], env=env, text=True)
            resolved = re.search(r"libdecor-0\.so\.0 => (.+?) \(", libs)
            check("not found" not in libs and resolved and Path(resolved[1]).samefile(local),
                  f"{app} did not resolve package-local libdecor\n{libs}")
            check((folder / "lib/libdecor/plugins-1/libdecor-cairo.so").is_file(), "missing decoration plugin")
        cmd = [str(binary if WINDOWS else folder / app)]
        report = logs / "gallery.json"
        if app == "rynui_token_gallery":
            cmd += ["--page-acceptance", "--page-visual", "--page=button", f"--page-output={report}"]
        else:
            cmd.append("--smoke")
        if not WINDOWS:
            cmd = [sys.executable, str(ROOT / "tools/run_background_wayland.py"),
                   "--log-dir", str(logs / app), "--timeout", "100", "--", *cmd]
        proc = subprocess.run(cmd, cwd=folder, env=env, timeout=125, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        (logs / f"{app}.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
        check(proc.returncode == 0, f"{app} failed ({proc.returncode})\n{proc.stdout[-600:]}\n{proc.stderr[-800:]}")
        if app == "rynui_token_gallery":
            data = json.loads(report.read_text(encoding="utf-8"))
            check(data["passed"] and data["system_fonts"] and data["backend"] == DRIVER and
                  data["shader"].lower().replace("-", "") == SHADER and data["submitted_frames"] > 0,
                  f"unexpected Gallery result {data}")
        else:
            values = dict(re.findall(r"(\w+)=([^\s]+)", proc.stdout))
            check(values.get("backend") == DRIVER and values.get("system_fonts") == "1" and
                  values.get("shader", "").lower().replace("-", "") == SHADER and int(values["frames"]) >= 2,
                  f"unexpected {app} result {values}")
        print(f"Relocated {app} passed ({DRIVER}, {SHADER}, system fonts)", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=ROOT / "out/build" / PRESET)
    parser.add_argument("--consumer-build", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "out/desktop-release")
    args = parser.parse_args()
    build = args.build.resolve()
    consumer = args.consumer_build.resolve()
    output = args.output.resolve()
    check(output.is_relative_to(ROOT / "out"), "package output must stay under out/")
    check(sys.platform in ("win32", "linux") and platform.machine().lower() in ("amd64", "x86_64"),
          "the first desktop runtime package targets Windows and Linux x64")
    settings = cache(build)
    external = cache(consumer)
    for config in (settings, external):
        check(Path(config["RynUI_SOURCE_DIR"]).samefile(ROOT) and config["RYNUI_DEPENDENCY_MODE"] == "BUNDLED",
              "use the same RynUI source and bundled dependencies in both builds")
        check(config.get("RYNUI_ENABLE_PINNED_SVG_ICON_RASTER", "OFF") == "OFF" and
              config.get("RYNUI_ENABLE_PINNED_LINUX_FONT_RASTER", "OFF") == "OFF", "use ordinary release options")
    check(external["BUILD_TESTING"] == external["RYNUI_BUILD_EXAMPLES"] == "OFF" and
          not (consumer / "_deps/rynui-validation-fonts").exists(), "consumer pulled in validation resources")
    version = settings["CMAKE_PROJECT_VERSION"]
    name = f"RynUI-{version}-{'windows' if WINDOWS else 'linux'}-x64"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as work:
        stage = Path(work) / name
        install(consumer, stage)
        install(build, stage)
        copy_docs(build, settings, stage)
        (stage / "VERSION").write_text(f"{version}\n", encoding="utf-8")
        manifest = checksums(stage)
        (stage / "SHA256SUMS").write_text(manifest, encoding="utf-8", newline="\n")
        archive = Path(shutil.make_archive(str(stage), "zip" if WINDOWS else "gztar", work, name))
        unpacked = Path(work) / "relocated app"
        shutil.unpack_archive(archive, unpacked)
        relocated = unpacked / name
        check(checksums(relocated) == (relocated / "SHA256SUMS").read_text(encoding="utf-8") == manifest,
              "archive contents do not match staged runtime")
        log = Path(tempfile.mkdtemp(prefix="smoke-", dir=output))
        print(f"Smoke logs: {log}", flush=True)
        verify(relocated, log / "runs")
        check(checksums(relocated) == manifest, "running the examples changed the package")
        target = output / archive.name
        archive.replace(target)
        checksum = f"{digest(target)}  {target.name}\n"
        target.with_name(target.name + ".sha256").write_text(checksum, encoding="utf-8", newline="\n")
        print(checksum, end="")


if __name__ == "__main__":
    main()
