"""Exercise configuration guards and inspect the actual headless build graph."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile


def configure(project, expected=None):
    result = subprocess.run(["cmake", "-S", str(project), "-B", str(project / "build"),
                             "-G", "Ninja Multi-Config"], capture_output=True, text=True)
    if expected is None:
        if result.returncode != 0:
            raise AssertionError(f"legal dependency was rejected: {result.stdout}{result.stderr}")
    elif result.returncode == 0 or expected not in result.stdout + result.stderr:
        raise AssertionError(f"guard did not reject {expected}: {result.stdout}{result.stderr}")


args = argparse.ArgumentParser()
args.add_argument("--source", type=Path, required=True)
args.add_argument("--build", type=Path, required=True)
options = args.parse_args()
commands = json.loads((options.build / "compile_commands.json").read_text(encoding="utf-8"))
for command in commands:
    text = json.dumps(command).replace("\\\\", "/").lower()
    assert not any(name in text for name in ("sdl3", "shadercross", "default_font_chain", "fontconfig", "libdecor")), text
assert any("component/" in entry["file"].replace("\\", "/") for entry in commands)
sheen_commands = [entry for entry in commands
                  if entry["file"].replace("\\", "/").endswith("/Source/SheenBidi.c")]
assert sheen_commands, "Portable build did not compile the locked Unicode analysis source"
for entry in sheen_commands:
    command = entry["command"]
    if "/std:c17" in command or "-std:c17" in command:
        assert "/experimental:c11atomics" in command, "MSVC must avoid SheenBidi's Windows SDK atomic fallback"
    else:
        # CMake may omit -std when a newer compiler default already meets c_std_17.
        # Probe that actual invocation rather than assuming the flag must exist.
        import shlex
        arguments = shlex.split(command)
        compiler = arguments[0]
        language_flags = [item for item in arguments[1:] if item.startswith("-std=")]
        macros = subprocess.run([compiler, *language_flags, "-dM", "-E", "-x", "c", "-"],
                                input="", capture_output=True, text=True, check=True).stdout
        standard = next(line.split()[-1].rstrip("Ll") for line in macros.splitlines()
                        if line.startswith("#define __STDC_VERSION__ "))
        assert int(standard) >= 201710, "SheenBidi requires at least C17"
        assert "#define __STDC_NO_ATOMICS__ 1" not in macros, "SheenBidi requires standard atomics"
effect_packing = [entry for entry in commands
                  if entry["file"].replace("\\", "/").endswith("/rounded_effect_packing.cpp")]
assert effect_packing and all("rynui_renderer_common.dir" in entry["command"] for entry in effect_packing)
for entry in commands:
    if "rynui_graphics.dir" in entry["command"]:
        assert "/renderer/" not in entry["file"].replace("\\", "/"), entry
assert not (options.source / "src/graphics/rounded_effect_gpu.hpp").exists()
assert not (options.source / "src/graphics/rounded_effect_gpu.cpp").exists()
for ninja in options.build.rglob("*.ninja"):
    for line in ninja.read_text(encoding="utf-8").lower().splitlines():
        # The Gallery fingerprint reads the entire source tree, including platform
        # patches. Only its source list is metadata. Check commands and all build edges.
        if line.startswith("build ") and "generated_gallery_demo_build.inc: custom_command " in line:
            continue
        assert not any(name in line for name in ("sdl3", "shadercross", "libdecor", "default_font_chain",
                                                 "rynui_browser", "renderer_webgpu", "emscripten/")), (ninja, line[:250])

with tempfile.TemporaryDirectory(prefix="rynui-boundary-") as temporary:
    root = Path(temporary)
    module = (options.source / "cmake").as_posix()
    for index, (settings, expected) in enumerate([
        ('set(RYNUI_PLATFORM_BACKEND HEADLESS)\nset(RYNUI_RENDER_BACKENDS SDL_GPU)', "SDL_GPU requires"),
        ('set(RYNUI_PLATFORM_BACKEND HEADLESS)\nset(RYNUI_RENDER_BACKENDS CANVAS)', "CANVAS requires"),
        ('set(RYNUI_PLATFORM_BACKEND HEADLESS)\nset(RYNUI_RENDER_BACKENDS WEBGPU)', "WEBGPU requires"),
        ('set(EMSCRIPTEN ON)\nset(RYNUI_PLATFORM_BACKEND BROWSER)\nset(RYNUI_RENDER_BACKENDS WEBGPU)', "BROWSER requires"),
        ('set(RYNUI_PLATFORM_BACKEND BROWSER)\nset(RYNUI_RENDER_BACKENDS CANVAS)', "BROWSER requires"),
        ('set(EMSCRIPTEN ON)\nset(RYNUI_PLATFORM_BACKEND BROWSER)\nset(RYNUI_RENDER_BACKENDS RECORDING)', "BROWSER requires"),
        ('set(RYNUI_PLATFORM_BACKEND UNKNOWN)', "Unsupported RYNUI_PLATFORM_BACKEND"),
        ('set(RYNUI_RENDER_BACKENDS UNKNOWN)', "Unsupported renderer backend"),
        ('set(RYNUI_RENDER_BACKENDS "")', "must select at least one"),
    ]):
        project = root / str(index)
        project.mkdir()
        (project / "CMakeLists.txt").write_text(
            f'cmake_minimum_required(VERSION 3.25)\nproject(Guard NONE)\n{settings}\ninclude("{module}/RynUIBackends.cmake")\n', encoding="utf-8")
        configure(project, expected)
    for index, (area, header) in enumerate([
        ("component", "SDL3/SDL.h"), ("input", "windows.h"),
        ("runtime", "emscripten.h"), ("renderer/common", "emscripten/html5.h"),
        ("component", "ryn/browser.hpp"), ("runtime", "../platform/browser/browser_host.hpp"),
        ("component", "renderer/canvas/canvas_renderer.hpp"),
        ("renderer/common", "renderer/webgpu/present.hpp"),
        ("renderer/common", "renderer/future_backend/device.hpp"),
        ("component", "renderer/common/scene_metrics.hpp"),
        ("graphics", "../renderer/common/scene_packing.hpp"),
        ("renderer/common", "renderer/common/../sdl/device.hpp"),
    ]):
        project = root / f"includes-{index}"
        (project / "src" / area).mkdir(parents=True)
        (project / "src" / area / "leak.hpp").write_text(f'#include <{header}>\n', encoding="utf-8")
        (project / "CMakeLists.txt").write_text(
            f'cmake_minimum_required(VERSION 3.25)\nproject(Guard NONE)\ninclude("{module}/RynUIArchitecture.cmake")\nrynui_verify_core_includes("${{CMAKE_CURRENT_SOURCE_DIR}}/src")\n', encoding="utf-8")
        configure(project, "Portable Core include violation")
    project = root / "links"
    project.mkdir()
    (project / "CMakeLists.txt").write_text(
        f'cmake_minimum_required(VERSION 3.25)\nproject(Guard NONE)\ninclude("{module}/RynUIArchitecture.cmake")\n'
        'add_library(core INTERFACE)\nadd_library(middle INTERFACE)\nadd_library(rynui_platform_sdl INTERFACE)\n'
        'target_link_libraries(core INTERFACE "$<$<CONFIG:Debug>:middle>")\ntarget_link_libraries(middle INTERFACE rynui_platform_sdl)\n'
        'rynui_assert_portable_link_closure(core)\n', encoding="utf-8")
    configure(project, "forbidden dependency")
    project = root / "webgpu-link"
    project.mkdir()
    (project / "CMakeLists.txt").write_text(
        f'cmake_minimum_required(VERSION 3.25)\nproject(Guard NONE)\ninclude("{module}/RynUIArchitecture.cmake")\n'
        'add_library(rynui_renderer_common INTERFACE)\nadd_library(rynui_renderer_webgpu INTERFACE)\n'
        'target_link_libraries(rynui_renderer_common INTERFACE rynui_renderer_webgpu)\n'
        'rynui_assert_portable_link_closure(rynui_renderer_common)\n', encoding="utf-8")
    configure(project, "forbidden dependency")
    for name, links in [
        ("direct", "target_link_libraries(core INTERFACE rynui_renderer_common)"),
        ("browser", "target_link_libraries(core INTERFACE rynui_browser)"),
        ("conditional-alias", 'target_link_libraries(core INTERFACE "$<LINK_ONLY:$<$<CONFIG:Debug>:middle>>")\n'
         'target_link_libraries(middle INTERFACE common_alias)'),
    ]:
        project = root / f"core-links-{name}"
        project.mkdir()
        (project / "CMakeLists.txt").write_text(
            f'cmake_minimum_required(VERSION 3.25)\nproject(Guard NONE)\ninclude("{module}/RynUIArchitecture.cmake")\n'
            'add_library(core INTERFACE)\nadd_library(middle INTERFACE)\nadd_library(rynui_renderer_common INTERFACE)\n'
            'add_library(rynui_browser INTERFACE)\n'
            'add_library(common_alias ALIAS rynui_renderer_common)\n'
            f'{links}\nrynui_assert_core_link_closure(core)\n', encoding="utf-8")
        configure(project, "forbidden dependency")
    project = root / "legal-common"
    (project / "src/graphics").mkdir(parents=True)
    (project / "src/renderer/common").mkdir(parents=True)
    (project / "src/graphics/logical.hpp").write_text('#include <runtime/geometry.hpp>\n', encoding="utf-8")
    (project / "src/renderer/common/packing.hpp").write_text(
        '#include "../../graphics/logical.hpp"\n#include "renderer/common/scene_metrics.hpp"\n', encoding="utf-8")
    (project / "CMakeLists.txt").write_text(
        f'cmake_minimum_required(VERSION 3.25)\nproject(Guard NONE)\ninclude("{module}/RynUIArchitecture.cmake")\n'
        'rynui_verify_core_includes("${CMAKE_CURRENT_SOURCE_DIR}/src")\n'
        'add_library(rynui_graphics INTERFACE)\nadd_library(rynui_renderer_common INTERFACE)\n'
        'add_library(rynui_renderer_recording INTERFACE)\n'
        'target_link_libraries(rynui_renderer_common INTERFACE rynui_graphics)\n'
        'target_link_libraries(rynui_renderer_recording INTERFACE rynui_renderer_common)\n'
        'rynui_assert_core_link_closure(rynui_graphics)\n'
        'rynui_assert_portable_link_closure(rynui_renderer_common)\n'
        'rynui_assert_portable_link_closure(rynui_renderer_recording)\n', encoding="utf-8")
    configure(project)
print("Actual headless/Core build graph, negative renderer dependency guards and legal common dependencies passed")
