#pragma once

#include <ryn/component.hpp>
#include <ryn/design_token.hpp>
#include <ryn/string.hpp>
#include <ryn/ui_dispatcher.hpp>

#include <cstddef>
#include <cstdint>
#include <functional>
#include <memory>
#include <optional>

namespace ryn {

namespace detail {
struct DesktopWindow;
} // namespace detail

struct WindowSize final {
    float width{};
    float height{};
    float scale{1};

    friend bool operator==(const WindowSize&, const WindowSize&) = default;
};

// Cumulative counts for this window. A primitive may have both material and geometry changes.
struct WindowStats final {
    std::uint64_t frames{};
    std::uint64_t signalUpdates{};
    std::uint64_t dirtyNodes{};
    std::uint64_t layoutPasses{};
    std::uint64_t primitiveUpdates{};
    std::uint64_t uploadedBytes{};
    std::uint64_t drawCalls{};
    bool systemFonts{};
    String backend;
    String shader;
    String device;
};

struct WindowOptions final {
    String title{u8"RynUI"};
    int width{960};
    int height{640};
    int minimumWidth{};
    int minimumHeight{};
    std::optional<Color> background;
    std::size_t queueCapacity{1024};
    std::size_t dispatchBudget{64};
    bool hidden{};
    std::function<void(const WindowStats&)> onFrame;
};

class WindowRef final {
public:
    WindowRef() = default;
    [[nodiscard]] UiDispatcher dispatcher() const;
    [[nodiscard]] WindowSize size() const;
    [[nodiscard]] WindowStats stats() const;
    void close() const;

private:
    friend WindowRef currentWindow();
    [[nodiscard]] std::shared_ptr<detail::DesktopWindow> window() const;
    std::weak_ptr<detail::DesktopWindow> window_;
};

// Window operations are owner-thread only. Capture dispatcher() before starting a worker.
[[nodiscard]] WindowRef currentWindow();
[[nodiscard]] int run(const WindowOptions& options, Content content);

} // namespace ryn
