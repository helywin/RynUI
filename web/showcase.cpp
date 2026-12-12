#include "pages.hpp"
#include "counter.hpp"
#include "examples.hpp"

#include <ryn/browser.hpp>
#include <emscripten.h>
#include <emscripten/eventloop.h>

#include <algorithm>
#include <cmath>
#include <memory>
#include <stdexcept>
#include <string_view>

namespace {
using namespace ryn;
using namespace rynui::desktop;
using namespace rynui::web;

// Simulated source for the existing monitor. Only this page owns a timer.
struct Simulation final {
    std::shared_ptr<Monitor> model{std::make_shared<Monitor>()};
    std::uint64_t generation{};
    int timer{};
    unsigned sample{};

    ~Simulation() {
        cancel();
    }

    void cancel() {
        if (timer) {
            emscripten_clear_interval(timer);
            timer = 0;
        }
    }

    void tick() {
        const auto t = static_cast<double>(sample++);
        const auto cpu = 42 + 20 * std::sin(t * .6) + 11 * std::sin(t * .27);
        model->receive(generation, {cpu, 61 + 6 * std::cos(t * .16), 40 + cpu * .36, 32, localTime()});
    }

    void visibility(bool visible) {
        if (!visible) {
            cancel();
        } else if (!timer && model->running.get()) {
            timer = emscripten_set_interval([](void* data) { static_cast<Simulation*>(data)->tick(); }, 1000, this);
        }
    }

    void toggle() {
        if (model->running.get()) {
            cancel();
            model->stop();
            return;
        }
        generation = model->begin();
        tick();
        visibility(true);
    }
};

Example makeExample(std::string_view name) {
    if (name == "orders") {
        return orders();
    }
    if (name == "board") {
        return board();
    }
    if (name == "onboarding") {
        return onboarding();
    }
    const auto kind = name == "monitor" ? DesktopPage::Monitor : DesktopPage::Devices;
    const auto config = pageTheme(false, false);
    const auto metrics = pageWindow(kind, config);
    const Spacing narrow{resolve_theme(config), true};
    Example result{{}, float(metrics.minimumWidth), float(metrics.minimumHeight)};
    result.narrowWidth = Spacing::minWidth;
    result.narrowHeight =
        std::ceil(kind == DesktopPage::Monitor ? narrow.monitorFixedHeight + Spacing::initialLogRows * narrow.row
                                               : narrow.devicesHeight);
    if (name == "devices") {
        result.render = [model = std::make_shared<Devices>()](const ThemeConfig& theme, Binding<WindowSize> viewport) {
            devicesPage(theme, viewport, model);
        };
    } else if (name == "monitor") {
        auto simulation = std::make_shared<Simulation>();
        simulation->toggle();
        result.visibility = [simulation](bool visible) {
            simulation->visibility(visible);
        };
        result.render = [simulation](const ThemeConfig& theme, Binding<WindowSize> viewport) {
            monitorPage(theme, viewport, simulation->model, [simulation] { simulation->toggle(); });
        };
    } else if (name == "counter") {
        result = {[count = std::make_shared<Signal<int>>(0)](const ThemeConfig& theme, Binding<WindowSize> viewport) {
                      Theme(ThemeProps{}.config(theme), [=] { counter(viewport, count); });
                  },
                  288, 460};
    } else {
        throw std::invalid_argument("Unknown example");
    }
    return result;
}

Example current;
} // namespace

extern "C" {

EMSCRIPTEN_KEEPALIVE void showcase_select(const char* name) {
    unmountBrowser();
    current = name && *name ? makeExample(name) : Example{};
}

EMSCRIPTEN_KEEPALIVE float showcase_width(float available) {
    return current.narrow(available) ? current.narrowWidth : current.width;
}

EMSCRIPTEN_KEEPALIVE void showcase_visible(bool visible) {
    if (current.visibility) {
        current.visibility(visible);
    }
}

EMSCRIPTEN_KEEPALIVE float showcase_height(float width) {
    return current.narrow(width) ? current.narrowHeight : current.height;
}

EMSCRIPTEN_KEEPALIVE void showcase_mount(float width, float height, float scale, bool dark, bool reduced) {
    const auto theme = pageTheme(dark, false);
    const auto options = pageWindow(DesktopPage::Devices, theme);
    mountBrowser({{width, height, scale}, *options.background, reduced},
                 [=](Binding<WindowSize> viewport) { current.render(theme, viewport); });
}

} // extern "C"
