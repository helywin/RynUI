#pragma once

#include "renderer/canvas/canvas_renderer.hpp"

#include <algorithm>
#include <cmath>

namespace ryn::detail::canvas {

using RGBA = std::array<float, 4>;

inline std::uint8_t channel(float v) {
    return static_cast<std::uint8_t>(std::clamp(v, 0.F, 255.F) + .5F);
}

inline Pixel color(const RGBA& c, float alpha = 1) {
    return {channel(c[0] * 255), channel(c[1] * 255), channel(c[2] * 255), channel(c[3] * alpha * 255)};
}

inline unsigned multiply(unsigned x, unsigned y) {
    return (x * y + 127U) / 255U;
}

// Draw sources are straight RGBA. Offscreen targets store premultiplied
// channels, and the final opaque surface can be displayed without conversion.
inline void over(Pixel& dst, Pixel src, bool premultiplied = false) {
    const auto a = src.a;
    if (!a) {
        return;
    }
    if (a == 255) {
        dst = src;
        return;
    }
    const unsigned s = premultiplied ? 255 : a;
    const auto blend = [&](unsigned d, unsigned v) {
        return static_cast<std::uint8_t>(std::min(255U, (v * s + d * (255 - a) + 127) / 255));
    };
    dst = {blend(dst.r, src.r), blend(dst.g, src.g), blend(dst.b, src.b),
           static_cast<std::uint8_t>(a + multiply(dst.a, 255 - a))};
}

struct Box final {
    int x0;
    int y0;
    int x1;
    int y1;
};

inline Box bounds(CompositionCrop crop, float left, float top, float right, float bottom) {
    const auto bound = [](float value, std::uint32_t start, std::uint32_t extent) {
        if (!std::isfinite(value)) {
            throw std::invalid_argument("Non-finite canvas coordinate");
        }
        return static_cast<int>(std::clamp(std::ceil(value - .5F), float(start), float(start + extent)));
    };
    return {bound(left, crop.x, crop.width), bound(top, crop.y, crop.height), bound(right, crop.x, crop.width),
            bound(bottom, crop.y, crop.height)};
}

inline bool inside(const RGBA& clip, runtime::Point p) {
    return p.x >= clip[0] && p.y >= clip[1] && p.x < clip[2] && p.y < clip[3];
}

inline float px(float x, SceneDeviceMetrics m) {
    return (x + 1) * (.5F * m.pixel_width);
}

inline float py(float y, SceneDeviceMetrics m) {
    return (1 - y) * (.5F * m.pixel_height);
}
} // namespace ryn::detail::canvas
