#include "component/button_component.hpp"
#include "desktop/desktop_host.hpp"
#include "platform/sdl/platform_state.hpp"
#include "renderer/sdl/scene_renderer.hpp"

#include <ryn/rynui.hpp>

#include <SDL3/SDL.h>

#include <chrono>
#include <cmath>
#include <iostream>
#include <stdexcept>
#include <string_view>
#include <thread>

namespace {

void require(bool condition, const char* message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

void send_click(const ryn::detail::DesktopFrame& frame) {
    const auto mounted = frame.app.mounted_buttons();
    require(mounted.size() == 1, "expected one retained button");
    const auto& node = frame.app.nodes().require(mounted.front().node);
    const auto divisor = frame.platform.window_metrics().coordinate_to_logical_scale();
    SDL_Event focus{};
    focus.type = SDL_EVENT_WINDOW_FOCUS_GAINED;
    require(SDL_PushEvent(&focus), "send focus");
    for (const auto type : {SDL_EVENT_MOUSE_BUTTON_DOWN, SDL_EVENT_MOUSE_BUTTON_UP}) {
        SDL_Event e{};
        e.type = type;
        e.button.button = SDL_BUTTON_LEFT;
        e.button.down = type == SDL_EVENT_MOUSE_BUTTON_DOWN;
        e.button.clicks = 1;
        e.button.x = (node.bounds.x + node.translation.x + node.bounds.width / 2) / divisor;
        e.button.y = (node.bounds.y + node.translation.y + node.bounds.height / 2) / divisor;
        require(SDL_PushEvent(&e), "send click");
    }
}

void exercise(std::string_view driver, bool present_on_reopen) {
    ryn::WindowOptions options;
    options.width = 430;
    options.height = 220;
    options.hidden = true;
    ryn::UiDispatcher ui;
    ryn::WindowRef saved;
    std::jthread worker;
    ryn::Signal<int> value{0};
    int mounts{};
    int clicks{};
    int reads{};
    std::uint64_t first_hash{};
    bool resized{};
    bool awakened{};
    std::uint64_t idle_frames{};
    const auto content = [&] {
        ++mounts;
        saved = ryn::currentWindow();
        ui = saved.dispatcher();
        ryn::ThemeConfig theme;
        theme.seed.motion = false;
        ryn::Theme(ryn::ThemeProps{}.config(theme), [&] {
            ryn::Button(ryn::ButtonProps{}.onClick([&] {
                ++clicks;
                value.set(1);
            }),
                        [] { ryn::Text(u8"开始采集"); });
            ryn::Text(ryn::TextProps{}.content(ryn::bind([&] {
                return ryn::String(value.get() == 0   ? ryn::String{u8"待机"}
                                   : value.get() == 1 ? ryn::String{u8"采集中"}
                                                      : ryn::String{u8"已更新"});
            })));
        });
    };
    const auto observer = [&](const ryn::detail::DesktopFrame& frame) {
        ++reads;
        auto* window = static_cast<SDL_Window*>(frame.platform.window());
        require((SDL_GetWindowFlags(window) & SDL_WINDOW_HIDDEN) != 0, "desktop fallback");
        const auto& pixels = frame.pixels;
        require(!pixels.pixels.empty() && pixels.evidence.fence_completed && pixels.evidence.raw_opaque_pixels > 0,
                "missing native GPU pixels");
        if (reads == 1) {
            require(std::abs(saved.size().width - options.width) <= 1, "initial logical width");
            first_hash = pixels.evidence.raw_rgba_fnv1a64;
            send_click(frame);
        } else if (clicks == 1 && !resized) {
            require(first_hash != pixels.evidence.raw_rgba_fnv1a64, "click did not change visible pixels");
            const auto metrics = frame.platform.window_metrics();
            require(SDL_SetWindowSize(window, metrics.coordinate_width + 80, metrics.coordinate_height + 40) &&
                        SDL_SyncWindow(window),
                    "resize request failed");
            resized = true;
        }
    };
    options.onFrame = [&](const ryn::WindowStats& stats) {
        require(stats.systemFonts && stats.backend.bytes() == driver && stats.drawCalls && stats.uploadedBytes &&
                    stats.layoutPasses && stats.primitiveUpdates,
                "missing GPU or runtime counters");
        if (resized && !worker.joinable() && saved.size().width > options.width + 1) {
            worker = std::jthread([&, target = ui] {
                using namespace std::chrono_literals;
                std::this_thread::sleep_for(120ms);
                target.ownerPost()([&] { idle_frames = saved.stats().frames; });
                std::this_thread::sleep_for(150ms);
                target.ownerPost()([&] {
                    require(idle_frames && idle_frames == saved.stats().frames, "idle window kept submitting frames");
                    ui.ownerPost()([&] {
                        require(saved.stats().frames == idle_frames, "empty delivery forced a frame");
                        awakened = true;
                        value.set(2);
                    });
                });
            });
        }
        if (awakened) {
            require(stats.signalUpdates >= 2 && stats.frames >= 3, "missing reactive updates");
            std::cout << "desktop backend=" << stats.backend.bytes() << " shader=" << stats.shader.bytes()
                      << " device=" << stats.device.bytes() << " scale=" << saved.size().scale
                      << " frames=" << stats.frames << " uploaded=" << stats.uploadedBytes
                      << " draws=" << stats.drawCalls << '\n';
            saved.close();
        }
        require(stats.frames < 48, "unexpected continuous rendering");
    };
    require(ryn::detail::run_desktop(options, content, observer) == 0, "desktop run failed");
    require(awakened && mounts == 1 && clicks == 1 && value.get() == 2, "interaction or update failed");
    require(ui.post([] {}) == ryn::PostResult::Closed, "old dispatcher survived");
    // The private compositor can exercise a real swapchain without using the user's desktop.
    options.hidden = !present_on_reopen;
    bool reopened{};
    options.onFrame = [&](const auto& stats) {
        require(stats.frames && stats.drawCalls && stats.backend.bytes() == driver, "reopened window did not draw");
        reopened = true;
        bool refused{};
        try {
            saved.close();
        } catch (const std::logic_error&) {
            refused = true;
        }
        require(refused, "stale handle affected the new window");
        SDL_Event quit{};
        quit.type = SDL_EVENT_QUIT;
        require(SDL_PushEvent(&quit), "send quit");
    };
    require(ryn::run(options, [] { ryn::Text(u8"重新打开"); }) == 0, "window reopen failed");
    require(reopened, "reopened window closed before the first frame");
    std::cout << "reopened=" << (present_on_reopen ? "presented" : "readback") << '\n';
}

} // namespace

int main(int argc, char** argv) {
    try {
        const bool present = argc == 3 && std::string_view(argv[2]) == "--present-on-reopen";
        require(argc == 2 || present, "expected driver name and optional --present-on-reopen");
        ryn::WindowOptions invalid;
        invalid.width = 0;
        require(ryn::run(invalid, [] {}) != 0, "invalid width accepted");
        exercise(argv[1], present);
    } catch (const std::exception& failure) {
        std::cerr << failure.what() << '\n';
        return 1;
    }
    return 0;
}
