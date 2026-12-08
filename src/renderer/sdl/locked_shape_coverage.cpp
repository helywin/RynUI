#include "renderer/sdl/locked_shape_coverage.hpp"

#include "include/core/SkBitmap.h"
#include "include/core/SkBlurTypes.h"
#include "include/core/SkCanvas.h"
#include "include/core/SkColorFilter.h"
#include "include/core/SkColorSpace.h"
#include "include/core/SkMaskFilter.h"
#include "include/core/SkPaint.h"
#include "include/core/SkRRect.h"

#include <algorithm>
#include <cmath>
#include <new>

namespace ryn::detail {
namespace {

[[nodiscard]] SkRRect rounded_rect(SkRect rect, float radius) {
    return SkRRect::MakeRectXY(rect, std::max(0.0F, radius), std::max(0.0F, radius));
}

} // namespace

std::optional<LockedShapeCoverage> rasterize_locked_shape(const LockedShapeGeometry& shape,
                                                          std::uint32_t viewport_width, std::uint32_t viewport_height) {
    return rasterize_locked_shape(shape, viewport_width, viewport_height,
                                  {0, 0, float(viewport_width), float(viewport_height)});
}

std::optional<LockedShapeCoverage> rasterize_locked_shape(const LockedShapeGeometry& shape,
                                                          std::uint32_t viewport_width, std::uint32_t viewport_height,
                                                          const std::array<float, 4>& clip) {
    const auto box = shape.bounds;
    if (box.width <= 0 || box.height <= 0 || !viewport_width || !viewport_height) {
        return {};
    }
    const auto rect = SkRect::MakeXYWH(box.x, box.y, box.width, box.height);
    auto draw_bounds = rect;
    if (shape.kind == LockedShapeKind::outline || shape.kind == LockedShapeKind::double_rounded_border) {
        const auto outset = shape.outline_offset + shape.outline_width;
        draw_bounds.outset(outset, outset);
    } else if (shape.kind == LockedShapeKind::exterior_shadow) {
        draw_bounds.offset(shape.shadow_offset.x, shape.shadow_offset.y);
        const auto outset = shape.shadow_spread + shape.shadow_blur * 2;
        draw_bounds.outset(outset, outset);
    }
    const auto draw_left = std::max(std::floor(draw_bounds.left() - 1), 0.0F);
    const auto draw_top = std::max(std::floor(draw_bounds.top() - 1), 0.0F);
    const auto draw_right = std::min(std::ceil(draw_bounds.right() + 1), float(viewport_width));
    const auto draw_bottom = std::min(std::ceil(draw_bounds.bottom() + 1), float(viewport_height));
    // The half-open clip tests the center of each stored pixel.
    const auto left = std::max(draw_left, std::ceil(clip[0] - .5F));
    const auto top = std::max(draw_top, std::ceil(clip[1] - .5F));
    const auto right = std::min(draw_right, std::ceil(clip[2] - .5F));
    const auto bottom = std::min(draw_bottom, std::ceil(clip[3] - .5F));
    if (!(right > left && bottom > top)) {
        return {};
    }
    const auto width = static_cast<std::uint32_t>(right - left);
    const auto height = static_cast<std::uint32_t>(bottom - top);
    const bool shadow = shape.kind == LockedShapeKind::exterior_shadow || shape.kind == LockedShapeKind::hard_shadow;
    const bool dark = shadow || shape.dark_ink;
    // Rasterize the filter neighborhood before cropping the uploaded mask.
    // Clipping the Skia destination at the paint edge can change its blur.
    const auto filter_guard = std::ceil(2 * shape.shadow_blur) + 1;
    const auto raster_left = std::max(draw_left, left - filter_guard);
    const auto raster_top = std::max(draw_top, top - filter_guard);
    const auto raster_right = std::min(draw_right, right + filter_guard);
    const auto raster_bottom = std::min(draw_bottom, bottom + filter_guard);
    const auto offset_x = static_cast<int>(left - raster_left);
    const auto offset_y = static_cast<int>(top - raster_top);
    SkBitmap bitmap;
    if (!bitmap.tryAllocPixels(SkImageInfo::MakeN32Premul(static_cast<int>(raster_right - raster_left),
                                                          static_cast<int>(raster_bottom - raster_top)))) {
        throw std::bad_alloc();
    }
    SkCanvas canvas(bitmap);
    canvas.clear(dark ? SK_ColorWHITE : SK_ColorBLACK);
    canvas.translate(-raster_left, -raster_top);
    SkPaint paint;
    paint.setAntiAlias(true);
    paint.setColor(dark ? SK_ColorBLACK : SK_ColorWHITE);
    if (shadow) {
        paint.setColorFilter(
            SkColorFilters::Blend({0, 0, 0, shape.shadow_alpha}, SkColorSpace::MakeSRGB(), SkBlendMode::kSrcIn));
    }
    if (shape.kind == LockedShapeKind::fill || shape.kind == LockedShapeKind::hard_shadow) {
        canvas.drawRRect(rounded_rect(rect, shape.radius), paint);
    } else if (shape.kind == LockedShapeKind::outline) {
        auto center = rect;
        const auto outset = shape.outline_offset + shape.outline_width * 0.5F;
        center.outset(outset, outset);
        paint.setStyle(SkPaint::kStroke_Style);
        paint.setStrokeWidth(shape.outline_width);
        canvas.drawRRect(rounded_rect(center, shape.radius > 0 ? shape.radius + outset : 0), paint);
    } else if (shape.kind == LockedShapeKind::double_rounded_border) {
        auto outer = rect;
        outer.outset(shape.outline_width, shape.outline_width);
        canvas.drawDRRect(rounded_rect(outer, shape.radius + shape.outline_width), rounded_rect(rect, shape.radius),
                          paint);
    } else {
        auto caster_clip = rounded_rect(rect, shape.radius);
        caster_clip.inset(shape.shadow_caster_inset, shape.shadow_caster_inset);
        canvas.clipRRect(caster_clip, SkClipOp::kDifference, true);
        canvas.translate(shape.shadow_offset.x, shape.shadow_offset.y);
        auto caster = rect;
        caster.outset(shape.shadow_spread, shape.shadow_spread);
        paint.setMaskFilter(SkMaskFilter::MakeBlur(kNormal_SkBlurStyle, shape.shadow_blur * 0.5F));
        canvas.drawRRect(rounded_rect(caster, shape.radius + shape.shadow_spread), paint);
    }
    LockedShapeCoverage result{static_cast<std::uint32_t>(left), static_cast<std::uint32_t>(top), width, height, {}};
    result.pixels.resize(static_cast<std::size_t>(width) * height);
    for (std::uint32_t y = 0; y < height; ++y) {
        for (std::uint32_t x = 0; x < width; ++x) {
            const auto color =
                SkColorGetR(bitmap.getColor(offset_x + static_cast<int>(x), offset_y + static_cast<int>(y)));
            result.pixels[static_cast<std::size_t>(y) * width + x] =
                static_cast<std::uint8_t>(dark ? 255 - color : color);
        }
    }
    return result;
}

} // namespace ryn::detail
