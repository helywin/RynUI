#pragma once

namespace ryn {

struct WindowSize final {
    float width{};
    float height{};
    float scale{1};

    friend bool operator==(const WindowSize&, const WindowSize&) = default;
};

} // namespace ryn
