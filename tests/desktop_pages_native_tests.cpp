#include "component/button_component.hpp"
#include "component/modal_component.hpp"
#include "component/statistic_component.hpp"
#include "desktop/desktop_host.hpp"
#include "pages.hpp"
#include "renderer/sdl/scene_renderer.hpp"

#include <SDL3/SDL.h>

#include <algorithm>
#include <filesystem>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>

namespace {

using namespace ryn;
using namespace rynui::desktop;

void check(bool condition, const char* message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

void verify_readings(const detail::DesktopFrame& frame) {
    auto& services = frame.app.services();
    const auto& scene = frame.app.text().scene_service();
    const auto scale = currentWindow().size().scale;
    const auto guard = (graphics::glyph_atlas_padding + 1.0F) / scale;
    for (const auto id : services.statistic().mounted()) {
        const auto value = services.statistic().snapshot(id).value;
        std::size_t drawn{};
        for (const auto& text : frame.app.text().mounted_texts()) {
            if (services.components().parent(text.component) != value) {
                continue;
            }
            const auto range = scene.primitive(text.scene).instances;
            for (std::uint32_t i = 0; i < range.count; ++i) {
                const auto& glyph = scene.glyph_scene().instances().at(range.first + i);
                const auto first = graphics::glyph_vertex(glyph, {0, 0});
                const auto last = graphics::glyph_vertex(glyph, {1, 1});
                const auto& clip = glyph.clip_bounds;
                check(glyph.translation_opacity[2] > 0 && first.x >= clip[0] - guard && first.y >= clip[1] - guard &&
                          last.x <= clip[2] + guard && last.y <= clip[3] + guard,
                      "statistic glyph clipped by an ancestor");
                ++drawn;
            }
        }
        check(drawn != 0, "statistic has no visible glyphs");
    }
}

void capture(const detail::DesktopFrame& frame, const std::filesystem::path& output) {
    const auto& rgba = frame.pixels;
    check(rgba.evidence.fence_completed && rgba.evidence.raw_opaque_pixels > 0 && !rgba.pixels.empty(),
          "GPU readback is incomplete");
    auto pixels = rgba.pixels;
    const std::unique_ptr<SDL_Surface, decltype(&SDL_DestroySurface)> surface(
        SDL_CreateSurfaceFrom(static_cast<int>(rgba.width), static_cast<int>(rgba.height), SDL_PIXELFORMAT_RGBA32,
                              pixels.data(), static_cast<int>(rgba.row_pitch)),
        SDL_DestroySurface);
    const auto path = output.u8string();
    if (!surface || !SDL_SavePNG(surface.get(), reinterpret_cast<const char*>(path.c_str()))) {
        throw std::runtime_error(SDL_GetError());
    }
    const auto& scene = frame.app.text().scene_service();
    std::size_t glyphs{};
    for (const auto& item : frame.app.text().mounted_texts()) {
        if (!scene.contains(item.scene)) {
            continue;
        }
        const auto& text = scene.text_state(item.scene);
        const auto& shaped = text.shaped();
        glyphs += shaped.glyphs.size();
        if (shaped.replacement_count ||
            std::ranges::any_of(shaped.glyphs, [](auto& glyph) { return !glyph.glyph_id; })) {
            throw std::runtime_error("Missing system glyph in " + std::string(text.content().bytes()));
        }
    }
    check(glyphs > 0, "no shaped text on screen");
    std::cout << output.filename() << " pixels=" << rgba.width << "x" << rgba.height << " glyphs=" << glyphs
              << " hash=" << rgba.evidence.raw_rgba_fnv1a64 << std::endl;
}

void render(std::string_view driver, const std::filesystem::path& directory, bool monitoring, bool dark, bool compact) {
    auto theme = pageTheme(dark, compact);
    theme.seed.motion = false;
    auto options = pageWindow(monitoring ? DesktopPage::Monitor : DesktopPage::Devices, theme);
    options.hidden = true;
    if (compact) {
        options.width = options.minimumWidth;
        options.height = options.minimumHeight;
    }
    const std::string name =
        std::string(monitoring ? "monitor" : "manager") + (dark ? "-dark" : "-light") + (compact ? "-compact" : "");
    const auto monitor = std::make_shared<Monitor>();
    const auto devices = std::make_shared<Devices>();
    if (monitoring) {
        const auto session = monitor->begin();
        for (int n = 0; n < 6; ++n) {
            const auto time = String::from_utf8("09:24:1" + std::to_string(n)).value();
            monitor->receive(session, Reading{18.0 + n, 34.5 + 0.1 * n, std::nullopt, 32.0, time});
        }
    }
    const auto mount = [&] {
        const auto window = currentWindow();
        const auto viewport = ryn::bind([window] { return window.size(); });
        if (monitoring) {
            monitorPage(theme, viewport, monitor, [monitor] { monitor->stop(); });
        } else {
            devicesPage(theme, viewport, devices);
        }
    };
    int phase{};
    std::uint64_t previous{};
    const auto observe = [&](const detail::DesktopFrame& frame) {
        frame.app.set_motion_preference(animation::MotionPreference::reduced);
        if (phase == 1 && !monitoring) {
            auto& modal = frame.app.services().modal();
            check(modal.snapshot(modal.mounted().front()).visible, "missing editor");
        }
        const auto suffix = phase == 0 ? "" : monitoring ? "-paused" : phase == 1 ? "-edit" : "-invalid";
        capture(frame, directory / (name + suffix + ".png"));
        if (monitoring) {
            verify_readings(frame);
        }
        const auto hash = frame.pixels.evidence.raw_rgba_fnv1a64;
        check(hash != previous, "state update left pixels unchanged");
        previous = hash;
    };
    options.onFrame = [&](const WindowStats& stats) {
        check(stats.backend.bytes() == driver && stats.systemFonts && stats.drawCalls && stats.uploadedBytes,
              "unexpected desktop driver, fonts or counters");
        if (phase == 0 && monitoring) {
            monitor->stop();
        } else if (phase == 0) {
            devices->edit(devices->rows.get().front());
        } else if (!monitoring && phase == 1) {
            devices->name.set({});
            check(devices->form.submit() && devices->editing.get(), "invalid data was accepted");
        } else {
            currentWindow().close();
        }
        ++phase;
    };
    check(detail::run_desktop(options, mount, observe) == 0 && phase == (monitoring ? 2 : 3),
          "native workflow did not complete");
}

} // namespace

int main(int argc, char** argv) {
    try {
        check(argc == 3, "expected driver and image directory");
        const std::filesystem::path output(argv[2]);
        std::filesystem::create_directories(output);
        for (const bool dark : {false, true}) {
            for (const bool compact : {false, true}) {
                render(argv[1], output, true, dark, compact);
                render(argv[1], output, false, dark, compact);
            }
        }
    } catch (const std::exception& failure) {
        std::cerr << failure.what() << '\n';
        return 1;
    }
    return 0;
}
