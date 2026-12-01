#include "renderer/common/rounded_effect_packing.hpp"
#include "graphics/rect_coverage.hpp"
#include "graphics/rounded_shadow.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>

namespace ryn::detail {
using graphics::LogicalRoundedRect;
using graphics::RoundedEffectInstance;
using graphics::RoundedEffectKind;
using graphics::intersect_effect_bounds;
using graphics::rounded_effect_bounds;
using graphics::rounded_rect_signed_distance;
using graphics::rounded_rect_fill_coverage;
using graphics::validate_rounded_effect;

namespace {

[[nodiscard]] runtime::Rect scale_rect(runtime::Rect rect, float scale) noexcept {
    return {
        rect.x * scale,
        rect.y * scale,
        rect.width * scale,
        rect.height * scale,
    };
}

[[nodiscard]] float smoothstep(float edge0, float edge1, float value) noexcept {
    if (edge0 == edge1) {
        return value < edge0 ? 0.0F : 1.0F;
    }
    const float t = std::clamp((value - edge0) / (edge1 - edge0), 0.0F, 1.0F);
    return t * t * (3.0F - 2.0F * t);
}

[[nodiscard]] float gaussian_edge(float distance, float sigma, float antialias_width) noexcept {
    if (sigma <= 0.0F) {
        const float half_aa = 0.5F * antialias_width;
        return 1.0F - smoothstep(-half_aa, half_aa, distance);
    }
    constexpr float inverse_sqrt_two = 0.7071067811865475F;
    const float value = distance * inverse_sqrt_two / sigma;
    const float sign = value < 0.0F ? -1.0F : 1.0F;
    const float absolute = std::abs(value);
    const float t = 1.0F / (1.0F + 0.3275911F * absolute);
    const float polynomial =
        (((((1.061405429F * t - 1.453152027F) * t) + 1.421413741F) * t - 0.284496736F) * t + 0.254829592F) * t;
    const float approximate_erf = sign * (1.0F - polynomial * std::exp(-absolute * absolute));
    return std::clamp(0.5F * (1.0F - approximate_erf), 0.0F, 1.0F);
}

[[nodiscard]] RoundedEffectKind decode_kind(float encoded) {
    if (encoded == 0.0F) {
        return RoundedEffectKind::outer_shadow;
    }
    if (encoded == 1.0F) {
        return RoundedEffectKind::inset_shadow;
    }
    if (encoded == 2.0F) {
        return RoundedEffectKind::outline;
    }
    if (encoded == 3.0F) {
        return RoundedEffectKind::arc;
    }
    if (encoded == 4.0F) {
        return RoundedEffectKind::dashed_outline;
    }
    if (encoded == 5.0F) {
        return RoundedEffectKind::tooltip_fill;
    }
    if (encoded == 6.0F) {
        return RoundedEffectKind::exterior_shadow;
    }
    if (encoded == 7.0F) {
        return RoundedEffectKind::bottom_border;
    }
    throw std::invalid_argument("Rounded effect GPU kind is invalid");
}

[[nodiscard]] float encode_kind(RoundedEffectKind kind) {
    switch (kind) {
    case RoundedEffectKind::outer_shadow:
        return 0.0F;
    case RoundedEffectKind::inset_shadow:
        return 1.0F;
    case RoundedEffectKind::outline:
        return 2.0F;
    case RoundedEffectKind::arc:
        return 3.0F;
    case RoundedEffectKind::dashed_outline:
        return 4.0F;
    case RoundedEffectKind::tooltip_fill:
        return 5.0F;
    case RoundedEffectKind::exterior_shadow:
        return 6.0F;
    case RoundedEffectKind::bottom_border:
        return 7.0F;
    }
    throw std::invalid_argument("Rounded effect kind is invalid");
}

[[nodiscard]] bool contains(runtime::Rect rect, runtime::Point point) noexcept {
    return point.x >= rect.x && point.y >= rect.y && point.x < rect.x + rect.width && point.y < rect.y + rect.height;
}

} // namespace

RoundedEffectGpuInstance pack_rounded_effect_instance(const RoundedEffectInstance& instance,
                                                      SceneDeviceMetrics metrics) {
    validate_rounded_effect(instance);
    if (instance.material.paint) {
        throw std::invalid_argument("Legacy 112-byte Effect pack cannot encode paint");
    }
    if (const auto* arc = std::get_if<graphics::RoundedArcPath>(&instance.geometry.path);
        arc && arc->cap != graphics::ArcCap::Round) {
        throw std::invalid_argument("Legacy 112-byte Effect pack cannot encode non-round arc caps");
    }
    return pack_effect_paint_base_instance(instance, metrics);
}

RoundedEffectGpuInstance pack_effect_paint_base_instance(const RoundedEffectInstance& instance,
                                                         SceneDeviceMetrics metrics) {
    validate_rounded_effect(instance);
    const auto viewport = scene_logical_viewport(metrics);
    const float scale = metrics.display_scale;
    const auto* arc_path = std::get_if<graphics::RoundedArcPath>(&instance.geometry.path);
    const bool nonround = arc_path && arc_path->cap != graphics::ArcCap::Round;
    const auto logical_bounds =
        nonround ? runtime::Rect{} : intersect_effect_bounds(rounded_effect_bounds(instance, 1.0F / scale), viewport);
    const auto endpoints = nonround ? graphics::nonround_arc_draw_bounds(instance, viewport, 1.0 / double(scale))
                                    : graphics::EffectBounds64{};
    if (nonround ? endpoints.empty() : logical_bounds.width <= 0.0F || logical_bounds.height <= 0.0F) {
        // The retained store culls with a conservative logical AA guard. At
        // fractional DPI its bound may overlap the clip while the one-pixel
        // device bound does not. Keep the slot so composed draw indices stay
        // valid; a transparent, zero-area quad submits no fragments.
        return {};
    }
    // The rasterizer quantizes vertices to a subpixel grid. Keep its domain
    // conservative at hard clip edges; the pixel shader owns the exact clip.
    const auto down_pixel = [scale](double value) {
        return std::floor(std::nextafter(value * scale, -std::numeric_limits<double>::infinity()));
    };
    const auto up_pixel = [scale](double value) {
        return std::ceil(std::nextafter(value * scale, std::numeric_limits<double>::infinity()));
    };
    const float pixel_left = nonround ? static_cast<float>(std::max(0.0, down_pixel(endpoints.left)))
                                      : std::max(0.0F, std::floor(logical_bounds.x * scale));
    const float pixel_top = nonround ? static_cast<float>(std::max(0.0, down_pixel(endpoints.top)))
                                     : std::max(0.0F, std::floor(logical_bounds.y * scale));
    const float pixel_right = nonround
                                  ? static_cast<float>(std::min(double(metrics.pixel_width), up_pixel(endpoints.right)))
                                  : std::min(static_cast<float>(metrics.pixel_width),
                                             std::ceil((logical_bounds.x + logical_bounds.width) * scale));
    const float pixel_bottom =
        nonround ? static_cast<float>(std::min(double(metrics.pixel_height), up_pixel(endpoints.bottom)))
                 : std::min(static_cast<float>(metrics.pixel_height),
                            std::ceil((logical_bounds.y + logical_bounds.height) * scale));
    const runtime::Rect pixel_bounds{pixel_left, pixel_top, pixel_right - pixel_left, pixel_bottom - pixel_top};

    auto logical_shape = instance.geometry.shape.rect;
    logical_shape.x += instance.geometry.translation.x;
    logical_shape.y += instance.geometry.translation.y;
    const auto pixel_shape = scale_rect(logical_shape, scale);
    auto logical_clip = viewport;
    if (instance.geometry.ancestor_clip.has_value()) {
        logical_clip = intersect_effect_bounds(logical_clip, instance.geometry.ancestor_clip->bounds);
    }
    // Scale shared endpoints once, rather than separately scaling an origin
    // and extent and adding them again at the partition boundary.
    const std::array pixel_clip{logical_clip.x * scale, logical_clip.y * scale,
                                (logical_clip.x + logical_clip.width) * scale,
                                (logical_clip.y + logical_clip.height) * scale};

    const auto& color = instance.material.color;
    RoundedEffectGpuInstance packed{
        {
            -1.0F + 2.0F * pixel_bounds.x / metrics.pixel_width,
            1.0F - 2.0F * pixel_bounds.y / metrics.pixel_height,
            2.0F * pixel_bounds.width / metrics.pixel_width,
            -2.0F * pixel_bounds.height / metrics.pixel_height,
        },
        {pixel_shape.x, pixel_shape.y, pixel_shape.width, pixel_shape.height},
        pixel_clip,
        {color.red(), color.green(), color.blue(), color.alpha()},
        {
            instance.geometry.shape.radius * scale,
            instance.geometry.offset.x * scale,
            instance.geometry.offset.y * scale,
            instance.geometry.blur * scale,
        },
        {
            instance.geometry.spread * scale,
            instance.geometry.outline_width * scale,
            ((instance.geometry.kind == graphics::RoundedEffectKind::exterior_shadow)
                 ? instance.geometry.shadow_caster_inset
                 : instance.geometry.outline_offset) *
                scale,
            encode_kind(instance.geometry.kind),
        },
        {instance.material.opacity, 1.0F, static_cast<float>(instance.geometry.shadow_filter), 0.0F},
    };
    const auto& geometry = instance.geometry;
    if (const auto* arc = std::get_if<graphics::RoundedArcPath>(&geometry.path)) {
        packed.shadow_params = {geometry.shape.radius * scale, arc->start_radians, arc->sweep_radians, 0};
    } else if (const auto* dash = std::get_if<graphics::RoundedDashPath>(&geometry.path)) {
        auto centerline = geometry.shape;
        const auto width = geometry.outline_width;
        centerline.rect = {centerline.rect.x + width / 2, centerline.rect.y + width / 2, centerline.rect.width - width,
                           centerline.rect.height - width};
        centerline.radius = std::max(0.0F, centerline.radius - width / 2);
        const auto length = graphics::rounded_rect_path_sample({centerline.rect.x, centerline.rect.y}, centerline,
                                                               dash->rounded_corners)
                                .length;
        const auto requested = dash->length + dash->gap;
        const auto count = std::max(1.0F, std::floor(length / requested + 0.5F));
        const auto period = length / count;
        const auto ratio = dash->length / requested;
        packed.shadow_params = {geometry.shape.radius * scale, period * ratio * scale, period * (1 - ratio) * scale,
                                std::remainder(dash->phase, period) * scale};
        unsigned mask{};
        for (unsigned corner = 0; corner < 4; ++corner) {
            if (dash->rounded_corners[corner]) {
                mask |= 1U << corner;
            }
        }
        packed.material_params[2] = static_cast<float>(mask);
    } else if (const auto* arrow = std::get_if<graphics::TooltipArrowPath>(&geometry.path)) {
        packed.shadow_params = {geometry.shape.radius * scale, arrow->center * scale, arrow->half_width * scale,
                                arrow->length * scale};
        packed.material_params[2] = static_cast<float>(arrow->side);
    }
    return packed;
}

float rounded_effect_gpu_coverage_reference(runtime::Point point_pixels, const RoundedEffectGpuInstance& instance) {
    const runtime::Rect clip{
        instance.clip_bounds[0],
        instance.clip_bounds[1],
        instance.clip_bounds[2] - instance.clip_bounds[0],
        instance.clip_bounds[3] - instance.clip_bounds[1],
    };
    if (!contains(clip, point_pixels)) {
        return 0.0F;
    }
    LogicalRoundedRect shape{
        {instance.shape_rect[0], instance.shape_rect[1], instance.shape_rect[2], instance.shape_rect[3]},
        instance.shadow_params[0],
    };
    const float offset_x = instance.shadow_params[1];
    const float offset_y = instance.shadow_params[2];
    const float blur = instance.shadow_params[3];
    const float spread = instance.effect_params[0];
    const float outline_width = instance.effect_params[1];
    const float outline_offset = instance.effect_params[2];
    const float antialias_width = instance.material_params[1];

    const auto kind = decode_kind(instance.effect_params[3]);
    switch (kind) {
    case RoundedEffectKind::outer_shadow:
    case RoundedEffectKind::exterior_shadow: {
        auto caster = shape;
        shape.rect.x -= spread;
        shape.rect.y -= spread;
        shape.rect.width = std::max(0.0F, shape.rect.width + 2.0F * spread);
        shape.rect.height = std::max(0.0F, shape.rect.height + 2.0F * spread);
        if (shape.rect.width <= 0.0F || shape.rect.height <= 0.0F) {
            return 0.0F;
        }
        shape.radius = std::clamp(shape.radius + spread, 0.0F, 0.5F * std::min(shape.rect.width, shape.rect.height));
        shape.rect.x += offset_x;
        shape.rect.y += offset_y;
        if (kind == RoundedEffectKind::exterior_shadow) {
            const float inset = instance.effect_params[2];
            caster.rect.x += inset;
            caster.rect.y += inset;
            caster.rect.width = std::max(0.0F, caster.rect.width - 2.0F * inset);
            caster.rect.height = std::max(0.0F, caster.rect.height - 2.0F * inset);
            caster.radius = std::max(0.0F, caster.radius - inset);
            const bool box_filter = instance.material_params[2] == 1.0F;
            const float outside =
                1 - (box_filter ? graphics::rounded_rect_pixel_coverage(point_pixels, caster, antialias_width)
                                : rounded_rect_fill_coverage(point_pixels, caster, antialias_width));
            if (outside <= 0) {
                return 0;
            }
            const auto sigma = blur * .5F;
            const auto blurred = box_filter
                                     ? graphics::rounded_shadow_device_box(point_pixels, shape, sigma, antialias_width)
                                     : graphics::rounded_shadow_gaussian(point_pixels, shape, sigma, antialias_width);
            return outside * blurred;
        }
        return blur > 0 ? gaussian_edge(rounded_rect_signed_distance(point_pixels, shape), blur * 0.5F, antialias_width)
                        : rounded_rect_fill_coverage(point_pixels, shape, antialias_width);
    }
    case RoundedEffectKind::inset_shadow: {
        const float surface_coverage = rounded_rect_fill_coverage(point_pixels, shape, antialias_width);
        shape.rect.x += offset_x;
        shape.rect.y += offset_y;
        return surface_coverage *
               gaussian_edge(-rounded_rect_signed_distance(point_pixels, shape) - spread, blur * 0.5F, antialias_width);
    }
    case RoundedEffectKind::outline: {
        if (shape.radius == 0) {
            const auto rect = shape.rect;
            const runtime::Point offset{point_pixels.x - (rect.x + rect.width * .5F),
                                        point_pixels.y - (rect.y + rect.height * .5F)};
            return graphics::rect_outline_sample_coverage(offset, {rect.width, rect.height}, outline_width,
                                                          outline_offset, antialias_width);
        }
        const float distance = rounded_rect_signed_distance(point_pixels, shape);
        const float half_aa = antialias_width * 0.5F;
        const float inner = smoothstep(outline_offset - half_aa, outline_offset + half_aa, distance);
        const float outer = 1.0F - smoothstep(outline_offset + outline_width - half_aa,
                                              outline_offset + outline_width + half_aa, distance);
        return std::clamp(inner * outer, 0.0F, 1.0F);
    }
    case RoundedEffectKind::arc:
        return gaussian_edge(graphics::arc_signed_distance(point_pixels, shape, outline_width, {offset_x, offset_y}), 0,
                             antialias_width);
    case RoundedEffectKind::dashed_outline: {
        const auto mask = static_cast<unsigned>(instance.material_params[2]);
        graphics::RoundedDashPath dash{offset_x, offset_y, blur};
        for (unsigned corner = 0; corner < 4; ++corner) {
            dash.rounded_corners[corner] = (mask & (1U << corner)) != 0;
        }
        return graphics::dashed_outline_coverage(point_pixels, shape, outline_width, dash, antialias_width);
    }
    case RoundedEffectKind::tooltip_fill:
        return gaussian_edge(
            graphics::tooltip_signed_distance(
                point_pixels, shape,
                {static_cast<graphics::TooltipArrowSide>(instance.material_params[2]), offset_x, offset_y, blur}),
            0, antialias_width);
    case RoundedEffectKind::bottom_border:
        return graphics::bottom_border_pixel_coverage(point_pixels, shape.rect, outline_width, antialias_width);
    }
    return 0.0F;
}

std::array<float, 4> rounded_effect_gpu_fragment_reference(runtime::Point point_pixels,
                                                           const RoundedEffectGpuInstance& instance) {
    const float coverage = rounded_effect_gpu_coverage_reference(point_pixels, instance);
    float alpha = instance.color[3] * instance.material_params[0] * coverage;
    if (instance.effect_params[3] == 6.0F && instance.material_params[2] == 1.0F) {
        alpha = std::floor(alpha * 255) / 255;
    }
    return {
        instance.color[0],
        instance.color[1],
        instance.color[2],
        alpha,
    };
}

} // namespace ryn::detail
