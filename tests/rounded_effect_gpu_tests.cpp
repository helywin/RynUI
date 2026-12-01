#include "renderer/common/rounded_effect_packing.hpp"
#include "renderer/common/scene_capabilities.hpp"

#include <array>
#include <cmath>
#include <cstdint>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <vector>

namespace {

void require(bool condition, const char* message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

bool near(float left, float right, float tolerance = 0.0001F) {
    return std::abs(left - right) <= tolerance;
}

template <typename Function> void require_invalid(Function&& function, const char* message) {
    try {
        function();
    } catch (const std::invalid_argument&) {
        return;
    }
    throw std::runtime_error(message);
}

ryn::graphics::RoundedEffectInstance outer() {
    return ryn::graphics::make_shadow_effect(
        {{10.0F, 20.0F, 100.0F, 40.0F}, 8.0F},
        {ryn::ShadowKind::outer, {4.0F, -2.0F}, 8.0F, 3.0F, ryn::Color::rgba8(10, 20, 30, 64)});
}

void test_instance_layout_and_device_packing() {
    static_assert(sizeof(ryn::detail::RoundedEffectGpuInstance) == 112);
    const auto packed = ryn::detail::pack_rounded_effect_instance(outer(), {200, 100, 1.0F});
    require(near(packed.clip_rect[0], -1.0F) && near(packed.clip_rect[1], 0.96F) && near(packed.clip_rect[2], 1.3F) &&
                near(packed.clip_rect[3], -1.44F),
            "rounded-effect bounds did not convert to the expected NDC quad");
    require(packed.shape_rect == std::array{10.0F, 20.0F, 100.0F, 40.0F} &&
                packed.clip_bounds == std::array{0.0F, 0.0F, 200.0F, 100.0F} &&
                packed.color == std::array{10.0F / 255.0F, 20.0F / 255.0F, 30.0F / 255.0F, 64.0F / 255.0F} &&
                packed.shadow_params == std::array{8.0F, 4.0F, -2.0F, 8.0F} &&
                packed.effect_params == std::array{3.0F, 0.0F, 0.0F, 0.0F} &&
                packed.material_params == std::array{1.0F, 1.0F, 0.0F, 0.0F},
            "rounded-effect GPU instance field layout or value packing changed");
}

void test_100_150_200_percent_scale_contract() {
    const auto source = outer();
    const auto at_100 = ryn::detail::pack_rounded_effect_instance(source, {200, 100, 1.0F});
    const auto at_150 = ryn::detail::pack_rounded_effect_instance(source, {300, 150, 1.5F});
    const auto at_200 = ryn::detail::pack_rounded_effect_instance(source, {400, 200, 2.0F});
    require(source == outer(), "renderer packing modified the CPU logical effect");
    for (std::size_t index = 0; index < 4; ++index) {
        require(near(at_100.clip_rect[index], at_150.clip_rect[index], 0.021F) &&
                    near(at_100.clip_rect[index], at_200.clip_rect[index], 0.021F),
                "effect NDC envelope drift exceeds its fixed one-pixel AA guard");
    }
    for (std::size_t index = 0; index < 4; ++index) {
        require(near(at_150.shape_rect[index], at_100.shape_rect[index] * 1.5F) &&
                    near(at_200.shape_rect[index], at_100.shape_rect[index] * 2.0F),
                "shape geometry did not scale uniformly to device pixels");
    }
    require(near(at_150.shadow_params[0], 12.0F) && near(at_150.shadow_params[1], 6.0F) &&
                near(at_150.shadow_params[2], -3.0F) && near(at_150.shadow_params[3], 12.0F) &&
                near(at_200.effect_params[0], 6.0F) && at_150.material_params[1] == 1.0F &&
                at_200.material_params[1] == 1.0F,
            "effect parameters or physical AA width scaled incorrectly");
}

void test_shader_reference_matches_logical_reference() {
    const auto shadow = outer();
    for (const float scale : {1.0F, 1.5F, 2.0F}) {
        const auto packed = ryn::detail::pack_rounded_effect_instance(
            shadow, {static_cast<std::uint32_t>(200.0F * scale), static_cast<std::uint32_t>(100.0F * scale), scale});
        for (const auto logical_point :
             std::array{ryn::runtime::Point{20.0F, 30.0F}, ryn::runtime::Point{114.0F, 40.0F},
                        ryn::runtime::Point{124.0F, 40.0F}}) {
            const float logical = ryn::graphics::rounded_effect_coverage(logical_point, shadow, 1.0F / scale);
            const float gpu = ryn::detail::rounded_effect_gpu_coverage_reference(
                {logical_point.x * scale, logical_point.y * scale}, packed);
            require(near(logical, gpu, 0.00001F), "GPU shadow reference drifted from logical SDF coverage");
        }
    }

    auto outline = ryn::graphics::make_outline_effect({{20.0F, 20.0F, 80.0F, 32.0F}, 6.0F}, 3.0F, 1.0F,
                                                      ryn::Color::rgba8(22, 119, 255), 0.8F, {},
                                                      ryn::graphics::EffectClip{5, {0.0F, 0.0F, 110.0F, 80.0F}});
    const auto packed_outline = ryn::detail::pack_rounded_effect_instance(outline, {200, 100, 1.0F});
    require(near(ryn::detail::rounded_effect_gpu_coverage_reference({100.5F, 36.0F}, packed_outline), 0.0F) &&
                ryn::detail::rounded_effect_gpu_coverage_reference({102.5F, 36.0F}, packed_outline) > 0.99F &&
                near(ryn::detail::rounded_effect_gpu_coverage_reference({102.5F, 90.0F}, packed_outline), 0.0F),
            "GPU outline gap, ring, or ancestor clip reference is incorrect");
}

void test_inset_translation_and_density_reference() {
    const auto inset = ryn::graphics::make_shadow_effect(
        {{20, 20, 80, 32}, 6}, {ryn::ShadowKind::inset, {4, -2}, 8, 3, ryn::Color::rgba8(10, 20, 30, 64)}, {3, -4},
        ryn::graphics::EffectClip{7, {0, 0, 110, 80}});
    for (const float scale : {1.0F, 1.25F, 1.5F, 2.0F}) {
        const auto packed = ryn::detail::pack_rounded_effect_instance(
            inset, {static_cast<std::uint32_t>(200 * scale), static_cast<std::uint32_t>(100 * scale), scale});
        require(packed.effect_params[3] == 1 && near(packed.shape_rect[0], 23 * scale) &&
                    near(packed.shape_rect[1], 16 * scale) && near(packed.shadow_params[0], 6 * scale),
                "inset kind, translation or pixel radius changed");
        for (const auto point :
             std::array{ryn::runtime::Point{30, 24}, ryn::runtime::Point{102, 32}, ryn::runtime::Point{105.5F, 32}}) {
            require(near(ryn::graphics::rounded_effect_coverage(point, inset, 1 / scale),
                         ryn::detail::rounded_effect_gpu_coverage_reference({point.x * scale, point.y * scale}, packed),
                         0.00001F),
                    "inset GPU reference drifted from logical coverage");
        }
    }
}

void test_exterior_shadow_masks_the_unshifted_caster() {
    using namespace ryn;
    const ShadowLayer layer{ShadowKind::outer, {7, 4}, 6, 0, Color::rgba8(10, 20, 30, 128)};
    const graphics::LogicalRoundedRect caster{{20, 20, 50, 34}, 0};
    const auto shadow = graphics::make_exterior_shadow_effect(caster, layer, {2, 3});
    const auto opaque = graphics::make_exterior_shadow_effect(caster, layer, {2, 3}, std::nullopt, true);
    const auto full = graphics::make_shadow_effect(caster, layer, {2, 3});
    graphics::RoundedEffectStore store;
    static_cast<void>(store.add(shadow));
    auto capabilities = detail::baseline_scene_capabilities();
    require_invalid([&] { detail::validate_scene_effect_requirements(capabilities, store.live_requirements()); },
                    "a backend without the knockout capability accepted the scene");
    capabilities.exterior_shadows = true;
    detail::validate_scene_effect_requirements(capabilities, store.live_requirements());

    const auto expected = [](float x) {
        const auto interval = [](float a, float b) {
            return .5F * (std::erf(b / (3.0F * std::sqrt(2.0F))) - std::erf(a / (3.0F * std::sqrt(2.0F))));
        };
        return interval(29 - x, 79 - x) * interval(27 - 45, 61 - 45);
    };
    for (const float scale : {1.0F, 1.25F, 1.5F, 2.0F}) {
        const detail::SceneDeviceMetrics metrics{256, 192, scale};
        const auto packed = detail::pack_rounded_effect_instance(shadow, metrics);
        const auto packed_opaque = detail::pack_rounded_effect_instance(opaque, metrics);
        const auto packed_full = detail::pack_rounded_effect_instance(full, metrics);
        const auto coverage = [&](runtime::Point p, const auto& instance) {
            return detail::rounded_effect_gpu_coverage_reference({p.x * scale, p.y * scale}, instance);
        };
        require(packed.effect_params[3] == 6 && packed_full.effect_params[3] == 0, "shadow kinds shared one encoding");
        require(coverage({65, 45}, packed) == 0 && coverage({65, 45}, packed_full) > .9F,
                "a translucent caster still received shadow underneath its fill");
        require(near(coverage({72, 45}, packed), .5F * expected(72)),
                "caster boundary failed physical-pixel antialiasing");
        require(near(packed_opaque.effect_params[2], scale) &&
                    near(coverage({71, 45}, packed_opaque), .5F * expected(71)) &&
                    near(coverage({72, 45}, packed_opaque), expected(72)) && coverage({68, 45}, packed_opaque) == 0,
                "opaque caster removed coverage needed beneath its own anti-aliased edge");
        require(near(coverage({74, 45}, packed), expected(74)) && coverage({74, 45}, packed) > 0,
                "knockout was translated with the shifted shadow");
        for (const auto p : {runtime::Point{65, 45}, runtime::Point{72, 45}, runtime::Point{74, 45}}) {
            require(near(coverage(p, packed), graphics::rounded_effect_coverage(p, shadow, 1 / scale)),
                    "packed knockout disagreed with logical coverage");
            require(near(coverage(p, packed_opaque), graphics::rounded_effect_coverage(p, opaque, 1 / scale)),
                    "packed opaque knockout disagreed with logical coverage");
        }
    }

    const auto circle = graphics::make_exterior_shadow_effect(
        {{20, 20, 30, 30}, 15}, {ShadowKind::outer, {42, 0}, 15, 0, Color::rgba8(0, 0, 0, 128)});
    // The Gaussian mass within a radius of two sigmas has a closed form.
    const float circle_mass = 1 - std::exp(-2.0F);
    require(near(graphics::rounded_effect_coverage({77, 35}, circle, 1), circle_mass, .002F),
            "rounded shadow corners did not contribute the finite two-dimensional blur");
}

void test_sharp_exterior_shadow_samples_the_physical_square() {
    using namespace ryn;
    const graphics::LogicalRoundedRect caster{{0, 132, 260, 32}, 6};
    const ShadowLayer layer{ShadowKind::outer, {}, 0, 2, Color::rgba8(255, 215, 5, 26)};
    require_invalid([&] { static_cast<void>(graphics::make_exterior_shadow_effect(caster, layer)); },
                    "an unblurred exterior shadow accepted a Gaussian filter");
    const auto effect = graphics::make_exterior_shadow_effect(caster, layer, {}, std::nullopt, false,
                                                              graphics::RoundedShadowFilter::device_box);
    for (const float scale : {1.0F, 1.25F, 1.5F, 2.0F}) {
        const detail::SceneDeviceMetrics metrics{800, 600, scale};
        const auto packed = detail::pack_rounded_effect_instance(effect, metrics);
        const auto sample = [&](runtime::Point point) {
            const auto logical = graphics::rounded_effect_coverage(point, effect, 1 / scale);
            require(near(logical,
                         detail::rounded_effect_gpu_coverage_reference({point.x * scale, point.y * scale}, packed),
                         0.004F),
                    "sharp exterior shadow CPU and packed coverage differ");
            return logical;
        };
        require(near(sample({130, 148}), 0) && near(sample({130, 131}), 1) && near(sample({263, 148}), 0),
                "sharp shadow lost its caster knockout, straight edge or guard");
    }

    const float corner = graphics::rounded_effect_coverage({261.0F, 133.666666F}, effect, 1 / 1.5F);
    require(near(corner, 0.127F, 0.015F), "sharp corner lost visible coverage within the physical pixel square");
}

std::array<float, 4> source_over(std::array<float, 4> source, std::array<float, 4> destination) {
    return {
        source[0] * source[3] + destination[0] * (1.0F - source[3]),
        source[1] * source[3] + destination[1] * (1.0F - source[3]),
        source[2] * source[3] + destination[2] * (1.0F - source[3]),
        source[3] + destination[3] * (1.0F - source[3]),
    };
}

void test_device_box_shadow_uses_the_physical_lattice() {
    using namespace ryn;
    const graphics::LogicalRoundedRect caster{{0, 0, 10, 6}, 0};
    require(near(graphics::rounded_rect_pixel_coverage({.25F, 3}, caster, 1), .75F) &&
                near(graphics::rounded_rect_pixel_coverage({.25F, .25F}, caster, 1), .5625F),
            "box shadow knockout did not preserve the straight-edge pixel area");
    const auto effect = graphics::make_exterior_shadow_effect(
        {{20, 20, 1, 1}, 0}, {ShadowKind::outer, {48, 0}, 6, 0, Color{0, 0, 0, .5F}}, {}, std::nullopt, false,
        graphics::RoundedShadowFilter::device_box);
    graphics::RoundedEffectStore store;
    static_cast<void>(store.add(effect));
    auto capabilities = detail::baseline_scene_capabilities();
    capabilities.exterior_shadows = true;
    require_invalid([&] { detail::validate_scene_effect_requirements(capabilities, store.live_requirements()); },
                    "exterior Gaussian support silently admitted device box coverage");
    capabilities.device_box_shadows = true;
    detail::validate_scene_effect_requirements(capabilities, store.live_requirements());

    const runtime::Point center{68.5F, 20.5F};
    const auto native = detail::pack_rounded_effect_instance(effect, {120, 80, 1});
    // The centered weight of three box passes of widths 6, 6, and 7 is
    // 30/252. Applied to one solid sample, the two axes round to 30 then 4.
    require(native.material_params[2] == 1 &&
                near(detail::rounded_effect_gpu_coverage_reference(center, native), 4.0F / 255) &&
                near(detail::rounded_effect_gpu_fragment_reference(center, native)[3], 2.0F / 255),
            "device box kernel or encoded source alpha differs at the impulse");
    for (const float scale : {1.0F, 1.25F, 1.5F, 2.0F}) {
        const auto packed = detail::pack_rounded_effect_instance(
            effect, {static_cast<std::uint32_t>(120 * scale), static_cast<std::uint32_t>(80 * scale), scale});
        for (const float x : {64.25F, 68.5F, 69.75F, 80.5F}) {
            const runtime::Point sample{x, 20.5F};
            require(near(graphics::rounded_effect_coverage(sample, effect, 1.0F / scale),
                         detail::rounded_effect_gpu_coverage_reference({sample.x * scale, sample.y * scale}, packed)),
                    "device box logical and packed sample disagree at fractional scale");
        }
    }
}

void test_bottom_border_integrates_miters_in_one_pixel() {
    using namespace ryn;
    const auto effect = graphics::make_bottom_border_effect({10, 8, 12, 8.5F}, 1.5F, Color{.85F, .85F, .85F, 1}, {});
    auto check = [&](runtime::Point sample, float expected) {
        require(near(graphics::rounded_effect_coverage(sample, effect, 1), expected),
                "logical bottom border failed to integrate a miter or straight edge");
        const auto packed = detail::pack_rounded_effect_instance(effect, {32, 24, 1});
        require(near(detail::rounded_effect_gpu_coverage_reference(sample, packed), expected),
                "packed bottom border failed to preserve a miter or straight edge");
    };
    check({10.5F, 15}, 0);
    check({11.5F, 15}, .375F);
    check({12.5F, 15}, .5F);
    check({10.5F, 16}, .5F);
    check({21.5F, 16}, .5F);
    check({20.5F, 15}, .375F);
    check({14.5F, 16}, 1);
    check({14.5F, 17}, 0);

    const auto clipped = graphics::make_bottom_border_effect({10, 8, 12, 8.5F}, 1.5F, Color{0, 0, 0, 1},
                                                             graphics::EffectClip{1, {11.5F, 15, 8, 4}});
    const float scale = 1.5F;
    const auto packed = detail::pack_rounded_effect_instance(clipped, {60, 48, scale});
    require(near(detail::rounded_effect_gpu_coverage_reference({16.5F, 24.5F}, packed), 0),
            "bottom border ignored its hard clip");
    const runtime::Point surviving{17.5F, 24.5F};
    require(near(detail::rounded_effect_gpu_coverage_reference(surviving, packed),
                 graphics::rounded_effect_coverage({surviving.x / scale, surviving.y / scale}, clipped, 1 / scale)),
            "bottom border logical and packed coverage disagree at fractional DPI");
    graphics::RoundedEffectStore store;
    static_cast<void>(store.add(effect));
    auto capabilities = detail::baseline_scene_capabilities();
    require_invalid([&] { detail::validate_scene_effect_requirements(capabilities, store.live_requirements()); },
                    "baseline renderer silently admitted unsupported miter geometry");
    capabilities.bottom_borders = true;
    detail::validate_scene_effect_requirements(capabilities, store.live_requirements());
}

void test_straight_alpha_and_overlapping_layer_contract() {
    auto shadow = outer();
    shadow.material.color = ryn::Color(0.2F, 0.4F, 0.8F, 0.5F);
    shadow.material.opacity = 0.5F;
    const auto packed = ryn::detail::pack_rounded_effect_instance(shadow, {200, 100, 1.0F});
    const auto fragment = ryn::detail::rounded_effect_gpu_fragment_reference({30.0F, 30.0F}, packed);
    const float coverage = ryn::detail::rounded_effect_gpu_coverage_reference({30.0F, 30.0F}, packed);
    require(near(fragment[0], 0.2F) && near(fragment[1], 0.4F) && near(fragment[2], 0.8F) &&
                near(fragment[3], 0.25F * coverage),
            "effect fragment reference premultiplied RGB or lost alpha coverage");

    const auto transparent = source_over(fragment, {0.0F, 0.0F, 0.0F, 0.0F});
    require(near(transparent[0], fragment[0] * fragment[3]) && near(transparent[3], fragment[3]),
            "straight-alpha effect blend over transparency is inconsistent");

    const std::array<float, 4> black_layer{0.0F, 0.0F, 0.0F, 0.25F};
    const std::array<float, 4> white{1.0F, 1.0F, 1.0F, 1.0F};
    const auto once = source_over(black_layer, white);
    const auto twice = source_over(black_layer, once);
    require(near(once[0], 0.75F) && near(twice[0], 0.5625F) && near(twice[3], 1.0F),
            "overlapping shadow layers used additive or double-premultiplied alpha");
}

void test_invalid_metrics_rejected_and_clipped_pack_is_degenerate() {
    require_invalid([] { ryn::detail::validate_scene_device_metrics({0, 100, 1.0F}); },
                    "zero-width effect metrics were accepted");
    require_invalid(
        [] { ryn::detail::validate_scene_device_metrics({100, 100, std::numeric_limits<float>::quiet_NaN()}); },
        "NaN effect display scale was accepted");
    auto clipped = outer();
    clipped.geometry.ancestor_clip = ryn::graphics::EffectClip{8, {500.0F, 500.0F, 20.0F, 20.0F}};
    const auto packed = ryn::detail::pack_rounded_effect_instance(clipped, {200, 100, 1.0F});
    require(packed == ryn::detail::RoundedEffectGpuInstance{},
            "fully clipped rounded effect did not preserve its slot as a degenerate quad");
}

void test_zero_blur_pixel_coverage_and_quadrant_seams() {
    using namespace ryn;
    const graphics::LogicalRoundedRect shape{{20.25F, 20.5F, 40, 24}, 6};
    const auto fill = graphics::make_shadow_effect(shape, {ShadowKind::outer, {}, 0, 0, Color::rgba8(0, 0, 0)});
    const auto inset = graphics::make_shadow_effect(shape, {ShadowKind::inset, {2, -1}, 4, 2, Color::rgba8(0, 0, 0)});
    const auto corners = graphics::make_corner_fill_effects(shape, {true, true, true, true}, Color::rgba8(0, 0, 0));
    for (const float scale : {1.0F, 1.25F, 1.5F, 2.0F}) {
        const detail::SceneDeviceMetrics metrics{160, 120, scale};
        const auto packed = detail::pack_rounded_effect_instance(fill, metrics);
        const auto packed_inset = detail::pack_rounded_effect_instance(inset, metrics);
        std::size_t partial{};
        for (int y = static_cast<int>(19 * scale); y < static_cast<int>(46 * scale); ++y) {
            for (int x = static_cast<int>(19 * scale); x < static_cast<int>(62 * scale); ++x) {
                const runtime::Point pixel{x + 0.5F, y + 0.5F};
                const runtime::Point logical{pixel.x / scale, pixel.y / scale};
                const float coverage = detail::rounded_effect_gpu_coverage_reference(pixel, packed);
                partial += coverage > 0 && coverage < 1 ? 1U : 0U;
                require(near(coverage, graphics::rounded_effect_coverage(logical, fill, 1 / scale), 0.00003F) &&
                            near(detail::rounded_effect_gpu_coverage_reference(pixel, packed_inset),
                                 graphics::rounded_effect_coverage(logical, inset, 1 / scale), 0.00003F),
                        "fractional DPI rounded AA differs between logical and packed references");
                // Exactly one quadrant owns a pixel, including half-pixel split lines.
                const float center_x = (shape.rect.x + shape.rect.width / 2) * scale;
                const float center_y = (shape.rect.y + shape.rect.height / 2) * scale;
                const auto quadrant =
                    pixel.y >= center_y ? (pixel.x >= center_x ? 2U : 3U) : (pixel.x >= center_x ? 1U : 0U);
                const auto piece = detail::pack_rounded_effect_instance(corners[quadrant], metrics);
                require(near(coverage, detail::rounded_effect_gpu_coverage_reference(pixel, piece)),
                        "independent corner fill introduced a split-line seam or lost curve coverage");
            }
        }
        require(partial > 4, "zero-blur GPU fill still has binary pixel coverage");
        require(near(detail::rounded_effect_gpu_coverage_reference({40 * scale, 30 * scale}, packed), 1) &&
                    near(detail::rounded_effect_gpu_coverage_reference({10 * scale, 10 * scale}, packed), 0),
                "rounded AA softened the interior or leaked outside its envelope");
    }
}

void test_path_packing_coverage_bounds_and_transparency() {
    using namespace ryn;
    std::vector<graphics::RoundedEffectInstance> paths;
    paths.push_back(graphics::make_arc_effect({80.25F, 80.5F}, 32, 6, 127.5F, 285, Color{0, 0, 0, 0.3F}));
    paths.push_back(graphics::make_dashed_outline_effect({{20.25F, 30.5F, 100, 40}, 8}, 2, {3, 3, 0.75F},
                                                         Color{0.1F, 0.4F, 0.9F, 0.85F}));
    paths.push_back(graphics::make_dashed_outline_effect(
        {{20.25F, 30.5F, 100, 40}, 8}, 2, {3, 3, -2.25F, {true, false, true, false}}, Color{0.1F, 0.4F, 0.9F, 0.85F}));
    for (unsigned side = 0; side < 4; ++side) {
        const auto horizontal = side < 2;
        paths.push_back(graphics::make_tooltip_fill_effect(
            {{20.25F, 30.5F, horizontal ? 80.0F : 40.0F, horizontal ? 40.0F : 80.0F}, 6},
            {static_cast<graphics::TooltipArrowSide>(side), 40, 8, 8}, Color{0, 0, 0, 0.85F}));
    }
    for (auto& path : paths) {
        path.geometry.translation = {0.125F, 0.375F};
        path.geometry.ancestor_clip = graphics::EffectClip{7, {0, 0, 115, 105}};
        path.material.opacity = 0.7F;
        for (const auto scale : {1.0F, 1.25F, 1.5F, 2.0F}) {
            const detail::SceneDeviceMetrics metrics{320, 280, scale};
            const auto packed = detail::pack_rounded_effect_instance(path, metrics);
            const auto bounds = graphics::rounded_effect_bounds(path, 1 / scale);
            const auto left = (packed.clip_rect[0] + 1) * metrics.pixel_width / 2;
            const auto top = (1 - packed.clip_rect[1]) * metrics.pixel_height / 2;
            const auto right = left + packed.clip_rect[2] * metrics.pixel_width / 2;
            const auto bottom = top - packed.clip_rect[3] * metrics.pixel_height / 2;
            require(near(packed.effect_params[1], path.geometry.outline_width * scale) &&
                        packed.material_params[1] == 1,
                    "path stroke or AA width lost its physical-unit packing");
            for (auto y = static_cast<int>(bounds.y * scale) - 1;
                 y <= static_cast<int>((bounds.y + bounds.height) * scale) + 1; ++y) {
                for (auto x = static_cast<int>(bounds.x * scale) - 1;
                     x <= static_cast<int>((bounds.x + bounds.width) * scale) + 1; ++x) {
                    const runtime::Point pixel{x + 0.5F, y + 0.5F};
                    const runtime::Point logical{pixel.x / scale, pixel.y / scale};
                    const auto clipped = logical.x < 0 || logical.y < 0 || logical.x >= 115 || logical.y >= 105;
                    const auto expected = clipped ? 0 : graphics::rounded_effect_coverage(logical, path, 1 / scale);
                    const auto actual = detail::rounded_effect_gpu_coverage_reference(pixel, packed);
                    require(near(actual, expected, 0.0008F),
                            "packed finite path differs from logical geometry or hard clip");
                    if (actual > 0.001F) {
                        require(pixel.x >= left - 0.001F && pixel.x <= right + 0.001F && pixel.y >= top - 0.001F &&
                                    pixel.y <= bottom + 0.001F,
                                "path has nonzero coverage outside submitted raster bounds");
                    }
                    const auto fragment = detail::rounded_effect_gpu_fragment_reference(pixel, packed);
                    require(near(fragment[3], path.material.color.alpha() * 0.7F * actual) &&
                                fragment[3] <= path.material.color.alpha() * 0.7F + 0.0001F,
                            "path accumulated alpha through overlapping sub-shapes");
                }
            }
        }
    }
    const auto empty = graphics::make_arc_effect({80, 80}, 32, 6, 127.5F, 0, Color{0, 0, 0});
    require(detail::pack_rounded_effect_instance(empty, {320, 280, 1}) == detail::RoundedEffectGpuInstance{},
            "zero-sweep path still submitted a raster footprint");
}

bool raster_contains(ryn::runtime::Point pixel, const ryn::detail::RoundedEffectGpuInstance& packed,
                     ryn::detail::SceneDeviceMetrics metrics) {
    const auto quantize = [](float value) {
        return std::round(value * 256) / 256;
    };
    const auto left = quantize((packed.clip_rect[0] + 1) * metrics.pixel_width / 2);
    const auto top = quantize((1 - packed.clip_rect[1]) * metrics.pixel_height / 2);
    const auto right = quantize((packed.clip_rect[0] + packed.clip_rect[2] + 1) * metrics.pixel_width / 2);
    const auto bottom = quantize((1 - packed.clip_rect[1] - packed.clip_rect[3]) * metrics.pixel_height / 2);
    return pixel.x >= left && pixel.x < right && pixel.y >= top && pixel.y < bottom;
}

void test_partition_raster_ownership_after_translation() {
    using namespace ryn;
    for (const float scale : {1.0F, 1.25F, 1.5F, 2.0F}) {
        const detail::SceneDeviceMetrics metrics{512, 512, scale};
        for (const float origin : {0.0F, 2048.0F, 8192.0F, 32768.0F}) {
            for (const float delta : {-0.000122F, -0.0000305F, -0.0000076F, 0.0F, 0.0000076F, 0.0000305F, 0.000122F}) {
                const runtime::Point translation{80.5F / scale - 40 + delta, 100.5F / scale - origin - 16 + delta};
                const graphics::LogicalRoundedRect shape{{20, origin, 40, 32}, 6};
                for (const float alpha : {0.47F, 1.0F}) {
                    const auto effects = graphics::make_corner_fill_effects(
                        shape, {false, true, true, false}, Color{0.1F, 0.4F, 0.9F, alpha}, 1, translation,
                        graphics::EffectClip{1, {0, 0, 512 / scale, 512 / scale}});
                    std::array<detail::RoundedEffectGpuInstance, 4> packed;
                    for (std::size_t i = 0; i < effects.size(); ++i) {
                        packed[i] = detail::pack_rounded_effect_instance(effects[i], metrics);
                    }
                    const int center_x =
                        static_cast<int>((shape.rect.x + translation.x + shape.rect.width / 2) * scale);
                    const int center_y =
                        static_cast<int>((shape.rect.y + translation.y + shape.rect.height / 2) * scale);
                    for (int y = center_y - 1; y <= center_y + 1; ++y) {
                        for (int x = center_x - 1; x <= center_x + 1; ++x) {
                            const runtime::Point pixel{x + .5F, y + .5F};
                            float result{};
                            for (const auto& item : packed) {
                                if (raster_contains(pixel, item, metrics)) {
                                    const auto source = detail::rounded_effect_gpu_fragment_reference(pixel, item)[3];
                                    result = source + result * (1 - source);
                                }
                            }
                            if (!near(result, alpha, .0001F)) {
                                std::cerr << "partition raster mismatch scale=" << scale << " origin=" << origin
                                          << " delta=" << delta << " pixel=" << pixel.x << ',' << pixel.y
                                          << " expected=" << alpha << " actual=" << result << '\n';
                                throw std::runtime_error(
                                    "partition fill has a raster gap or duplicate alpha after translation");
                            }
                        }
                    }
                }
            }
        }
    }
}

} // namespace

int main() {
    try {
        test_instance_layout_and_device_packing();
        test_100_150_200_percent_scale_contract();
        test_shader_reference_matches_logical_reference();
        test_inset_translation_and_density_reference();
        test_exterior_shadow_masks_the_unshifted_caster();
        test_sharp_exterior_shadow_samples_the_physical_square();
        test_device_box_shadow_uses_the_physical_lattice();
        test_bottom_border_integrates_miters_in_one_pixel();
        test_straight_alpha_and_overlapping_layer_contract();
        test_invalid_metrics_rejected_and_clipped_pack_is_degenerate();
        test_zero_blur_pixel_coverage_and_quadrant_seams();
        test_path_packing_coverage_bounds_and_transparency();
        test_partition_raster_ownership_after_translation();
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
    return 0;
}
