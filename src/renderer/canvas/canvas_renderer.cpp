#include "renderer/canvas/raster.hpp"

namespace ryn::detail {
namespace {
using namespace canvas;

void fill(Pixel* row, int count, Pixel ink) {
    if (ink.a == 255) {
        std::fill_n(row, count, ink);
    } else {
        for (int x = 0; x < count; ++x) {
            over(row[x], ink);
        }
    }
}

// Only the boundary needs the full coverage equation. The inner scanline
// for a rounded rect is opaque, even at fractional device scales.
template <class Row, class Edge>
void scan(Box box, float left, float top, float width, float height, float inset, Row row, Edge edge) {
    if (box.x1 <= box.x0 || box.y1 <= box.y0) {
        return;
    }
    inset = std::min(inset, std::min(width, height) * .5F);
    const auto low = static_cast<int>(std::clamp(std::ceil(left + inset), float(box.x0), float(box.x1)));
    const auto high = static_cast<int>(std::clamp(std::floor(left + width - inset), float(low), float(box.x1)));
    for (int y = box.y0; y < box.y1; ++y) {
        const bool middle = y >= top + inset && y + 1 <= top + height - inset;
        const auto start = middle ? low : box.x1;
        const auto end = middle ? high : box.x1;
        for (int x = box.x0; x < start; ++x) {
            edge(x, y);
        }
        if (end > start) {
            row(start, y, end - start);
        }
        for (int x = end; x < box.x1; ++x) {
            edge(x, y);
        }
    }
}

std::array<float, 4> owned_fragment(runtime::Point p, const RoundedEffectGpuInstance& e,
                                    const RoundedClipUniformV1* owner) {
    if (owner && e.shape_rect == owner->shape && e.shadow_params[0] == owner->radius_aa[0] &&
        inside(e.clip_bounds, p)) {
        const auto kind = e.effect_params[3];
        auto c = e.color;
        c[3] *= e.material_params[0];
        if (kind == 0 && e.shadow_params[3] == 0 && e.effect_params[0] == 0 && e.shadow_params[1] == 0 &&
            e.shadow_params[2] == 0) {
            return c;
        }
        if (kind == 1 || (kind == 2 && e.effect_params[2] + e.effect_params[1] == 0)) {
            const auto& s = e.shape_rect;
            const graphics::LogicalRoundedRect rect{{s[0], s[1], s[2], s[3]}, e.shadow_params[0]};
            if (kind == 1) {
                const auto outer = graphics::rounded_rect_fill_coverage(p, rect, 1);
                const auto sample = rounded_effect_gpu_fragment_reference(p, e);
                c[3] = outer > 0 ? sample[3] / outer : 0;
            } else {
                const auto t =
                    std::clamp(graphics::rounded_rect_signed_distance(p, rect) - e.effect_params[2] + .5F, 0.F, 1.F);
                c[3] *= t * t * (3 - 2 * t);
            }
            return c;
        }
    }
    return rounded_effect_gpu_fragment_reference(p, e);
}
} // namespace

void CanvasRenderer::draw_quad(std::uint32_t first, std::uint32_t count) {
    if (!drawing_) {
        throw std::logic_error("Canvas draw outside frame");
    }
    using namespace canvas;
    const auto m = attachment().metrics();
    const auto viewport = quad_viewport_uniform(m.pixel_width, m.pixel_height);
    const auto& buffer = pool_.get(Kind::quad, attachment().quads());
    for (std::size_t i = first; i < std::size_t(first) + count; ++i) {
        const auto q = buffer.read<QuadGpuInstance>(i);
        const auto ink = color(q.color, q.opacity);
        if (!ink.a) {
            continue;
        }
        const float left = px(q.clip_rect[0] + q.translation[0], m);
        const float top = py(q.clip_rect[1] + q.translation[1], m);
        const float w = q.clip_rect[2] * m.pixel_width * .5F;
        const float h = -q.clip_rect[3] * m.pixel_height * .5F;
        if (w <= 0 || h <= 0) {
            continue;
        }
        const auto box = bounds(target_.crop, left - 1, top - 1, left + w + 1, top + h + 1);
        const auto radius = q.corner_radius * std::min(w, h);
        scan(
            box, left, top, w, h, radius + 1, [&](int x, int y, int n) { fill(&target_.at(x, y), n, ink); },
            [&](int x, int y) {
                over(target_.at(x, y), color(quad_gpu_fragment_reference({x + .5F, y + .5F}, q, viewport)));
            });
    }
}

void CanvasRenderer::draw_rounded_effect(std::uint32_t first, std::uint32_t count) {
    if (!drawing_) {
        throw std::logic_error("Canvas draw outside frame");
    }
    using namespace canvas;
    const auto m = attachment().metrics();
    const auto& resources = *attachment().effects();
    if (std::uint64_t(first) + count > resources.instances().size()) {
        throw std::out_of_range("Canvas effect range");
    }
    const auto& paint = resources.paint_tables();
    const auto caps = resources.cap_geometry();
    for (std::size_t i = first; i < std::size_t(first) + count; ++i) {
        const auto& e = resources.instances()[i];
        const auto& clip = e.clip_rect;
        if (clip[2] <= 0 || clip[3] >= 0 || e.material_params[0] <= 0) {
            continue;
        }
        const auto box =
            bounds(target_.crop, px(clip[0], m), py(clip[1], m), px(clip[0] + clip[2], m), py(clip[1] + clip[3], m));
        const auto* link = i < paint.links.size() ? &paint.links[i] : nullptr;
        const auto painted = link && (link->foreground_field != effect_paint_no_field || link->arc_cap != 0);
        const auto edge = [&](int x, int y) {
            const runtime::Point p{x + .5F, y + .5F};
            const auto sample = painted ? effect_paint_gpu_fragment_reference(p, e, *link, paint.fields, paint.stops,
                                                                              i < caps.size() ? &caps[i] : nullptr)
                                        : owned_fragment(p, e, owner_);
            over(target_.at(x, y), color(sample));
        };
        const auto& r = e.shape_rect;
        const auto kind = e.effect_params[3];
        const auto radius = e.shadow_params[0];
        // Skip provably empty interiors of outlines and exterior-only shadows.
        if (!painted && (kind == 2 || kind == 6)) {
            const float inset = radius + std::abs(e.effect_params[2]) + e.effect_params[1] + 2;
            if (inset * 2 < std::min(r[2], r[3])) {
                scan(box, r[0], r[1], r[2], r[3], inset, [](int, int, int) {}, edge);
                continue;
            }
        }
        if (!painted && kind == 0 && e.shadow_params[3] == 0 && e.shadow_params[1] == 0 && e.shadow_params[2] == 0 &&
            e.effect_params[0] == 0 && e.clip_bounds[0] <= r[0] && e.clip_bounds[1] <= r[1] &&
            e.clip_bounds[2] >= r[0] + r[2] && e.clip_bounds[3] >= r[1] + r[3]) {
            scan(
                box, r[0], r[1], r[2], r[3], radius + 1,
                [&](int x, int y, int n) { fill(&target_.at(x, y), n, color(e.color, e.material_params[0])); }, edge);
            continue;
        }
        for (int y = box.y0; y < box.y1; ++y) {
            for (int x = box.x0; x < box.x1; ++x) {
                edge(x, y);
            }
        }
    }
}

runtime::FrameSubmissionResult CanvasRenderer::submit_frame(animation::AnimationTime) {
    using Result = runtime::FrameSubmissionResult;
    if (drawing_ || pool_.uploading() || !attached_scene_ready()) {
        return Result::failed;
    }
    const auto m = attachment().metrics();
    if (std::uint64_t(m.pixel_width) * m.pixel_height > 16U * 1024U * 1024U ||
        m.pixel_width > capabilities().maximum_composition_target_width ||
        m.pixel_height > capabilities().maximum_composition_target_height) {
        throw std::length_error("Canvas extent exceeds browser limit");
    }

    struct Reset final {
        CanvasRenderer& canvas;

        ~Reset() {
            canvas.drawing_ = false;
            canvas.target_ = {};
            canvas.owner_ = nullptr;
        }
    } reset{*this};

    drawing_ = true;
    output_.assign(std::size_t(m.pixel_width) * m.pixel_height, background_);
    target_ = {{0, 0, m.pixel_width, m.pixel_height}, output_};
    if (const auto& frame = attachment().composition()) {
        composite(*frame);
    } else {
        draw_ordered_scene(*attachment().scene(), *this);
    }
    return Result::submitted;
}

} // namespace ryn::detail
