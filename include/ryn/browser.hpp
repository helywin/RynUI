#pragma once

#include <ryn/design_token.hpp>
#include <ryn/reactive.hpp>
#include <ryn/window_size.hpp>

#include <functional>

namespace ryn {

struct BrowserOptions final {
    WindowSize size;
    Color background{Color::rgba8(255, 255, 255)};
    bool reducedMotion{};
};

// One canvas per Wasm module. Install the browser host and its fonts before mounting.
// Keep the binding in layout properties to respond to resizes without losing state.
void mountBrowser(const BrowserOptions& options, std::function<void(Binding<WindowSize>)> content);
void unmountBrowser() noexcept;

} // namespace ryn
