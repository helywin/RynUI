#include "renderer/canvas/raster.hpp"

namespace ryn::detail {
namespace {
using namespace canvas;

struct Axis final {
    int a;
    int b;
    float weight;

    Axis(float uv, std::uint32_t length) {
        const auto sample = std::clamp(uv * length - .5F, 0.F, static_cast<float>(length - 1));
        a = static_cast<int>(sample);
        b = std::min(a + 1, static_cast<int>(length) - 1);
        weight = sample - a;
    }
};

template <int channels> float texel(const Storage& data, Axis x, Axis y, int channel) {
    const auto fetch = [&](int row, int col) {
        const auto i = (std::size_t(row) * data.width + col) * channels + channel;
        return float(std::to_integer<unsigned char>(data.bytes[i]));
    };
    const float a = fetch(y.a, x.a);
    const float b = fetch(y.b, x.a);
    const float top = a + (fetch(y.a, x.b) - a) * x.weight;
    const float bottom = b + (fetch(y.b, x.b) - b) * x.weight;
    return top + (bottom - top) * y.weight;
}

template <class Instance, class Sample>
void textured(const Instance& item, const Storage& data, SceneDeviceMetrics m, CompositionCrop crop, Sample sample) {
    const auto& b = item.position_size;
    const auto& translation = item.translation_opacity;
    const auto& axis = item.rotation_basis;
    const auto& clip = item.clip_bounds;
    if (b[2] <= 0 || b[3] >= 0 || translation[2] <= 0) {
        return;
    }
    const float x0 = px(b[0] + translation[0], m);
    const float y0 = py(b[1] + translation[1], m);
    const float xx = b[2] * axis[0] * m.pixel_width * .5F;
    const float xy = -b[2] * axis[2] * m.pixel_height * .5F;
    const float yx = b[3] * axis[1] * m.pixel_width * .5F;
    const float yy = -b[3] * axis[3] * m.pixel_height * .5F;
    const float det = xx * yy - xy * yx;
    if (!(det > 0) || !std::isfinite(det)) {
        return;
    }
    const auto box = bounds(crop, std::max(px(clip[0], m), x0 + std::min(xx, 0.F) + std::min(yx, 0.F)),
                            std::max(py(clip[1], m), y0 + std::min(xy, 0.F) + std::min(yy, 0.F)),
                            std::min(px(clip[2], m), x0 + std::max(xx, 0.F) + std::max(yx, 0.F)),
                            std::min(py(clip[3], m), y0 + std::max(xy, 0.F) + std::max(yy, 0.F)));
    const auto& uv = item.uv_rect;
    for (int y = box.y0; y < box.y1; ++y) {
        for (int x = box.x0; x < box.x1; ++x) {
            const float dx = x + .5F - x0;
            const float dy = y + .5F - y0;
            const float u = (dx * yy - dy * yx) / det;
            const float v = (dy * xx - dx * xy) / det;
            if (u >= 0 && u < 1 && v >= 0 && v < 1) {
                sample(x, y, Axis(uv[0] + u * (uv[2] - uv[0]), data.width),
                       Axis(uv[1] + v * (uv[3] - uv[1]), data.height));
            }
        }
    }
}
} // namespace

void CanvasRenderer::draw_glyph(std::uint32_t page, std::uint32_t first, std::uint32_t count) {
    if (!drawing_) {
        throw std::logic_error("Canvas draw outside frame");
    }
    using namespace canvas;
    const auto& glyphs = *attachment().glyphs();
    const auto& instances = pool_.get(Kind::glyph, glyphs.instance_buffer());
    const auto& atlas = pool_.get(Kind::glyphTexture, glyphs.texture(page));
    for (std::size_t i = first; i < std::size_t(first) + count; ++i) {
        const auto glyph = instances.read<GlyphGpuInstance>(i);
        auto ink = color(glyph.color, glyph.translation_opacity[2]);
        const float alpha = glyph.color[3] * glyph.translation_opacity[2];
        textured(glyph, atlas, attachment().metrics(), target_.crop, [&](int x, int y, Axis u, Axis v) {
            ink.a = channel(texel<1>(atlas, u, v, 0) * alpha);
            over(target_.at(x, y), ink);
        });
    }
}

void CanvasRenderer::draw_image(std::uint32_t index, std::uint32_t generation) {
    if (!drawing_) {
        throw std::logic_error("Canvas draw outside frame");
    }
    using namespace canvas;
    const auto& images = *attachment().images();
    if (!images.drawable(index, generation)) {
        throw std::logic_error("Retired canvas image");
    }
    const auto image = pool_.get(Kind::image, images.buffer()).read<ImageGpuInstance>(index);
    const auto& data = pool_.get(Kind::imageTexture, images.texture(index));
    const auto m = attachment().metrics();
    const auto& circle = image.circle_clip;
    const float left = px(circle[0], m);
    const float top = py(circle[1], m);
    const float w = px(circle[2], m) - left;
    const float h = py(circle[3], m) - top;
    textured(image, data, m, target_.crop, [&](int x, int y, Axis u, Axis v) {
        float coverage = 1;
        if (w > 0 && h > 0) {
            const float dx = (x + .5F - left) / w - .5F;
            const float dy = (y + .5F - top) / h - .5F;
            const auto length = std::sqrt(dx * dx + dy * dy);
            const auto slope = (std::abs(dx) / w + std::abs(dy) / h) / std::max(length, .00001F);
            coverage = std::clamp((.5F - length) / std::max(slope, .00001F) + .5F, 0.F, 1.F);
        }
        const auto get = [&](int c, float mul = 1) {
            return channel(texel<4>(data, u, v, c) * image.tint[c] * mul);
        };
        over(target_.at(x, y), {get(0), get(1), get(2), get(3, coverage * image.translation_opacity[2])});
    });
}

} // namespace ryn::detail
