#pragma once

#include <ryn/desktop.hpp>

namespace ryn::detail {
class ButtonComponentHost;
class InputComponentHost;
class PlatformState;
struct SceneRgbaReadback;

// Internal native integration observer. Never part of the consumer's include path.
struct DesktopFrame final {
    ButtonComponentHost& app;
    InputComponentHost& inputs;
    PlatformState& platform;
    const SceneRgbaReadback& pixels;
};

int run_desktop(const WindowOptions& options, const Content& content,
                const std::function<void(const DesktopFrame&)>& observe = {});
} // namespace ryn::detail
