#include <ryn/theme.hpp>
#include "theme/input_tokens.hpp"
#include "theme/semantic_background.hpp"
#include "theme/theme_algorithms.hpp"
#include "theme/segmented_theme.hpp"
#include "theme/date_picker_theme.hpp"
#include "theme/calendar_theme.hpp"
#include "theme/carousel_theme.hpp"
#include "theme/qrcode_theme.hpp"
#include "theme/form_theme.hpp"
#include "theme/breadcrumb_theme.hpp"
#include "theme/anchor_theme.hpp"
#include "theme/cascader_theme.hpp"
#include "theme/transfer_theme.hpp"
#include "theme/media_theme.hpp"
#include "theme/steps_theme.hpp"
#include "theme/skeleton_theme.hpp"
#include "theme/notice_theme.hpp"
#include "theme/time_picker_theme.hpp"
#include "theme/descriptions_theme.hpp"
#include "theme/popover_theme.hpp"
#include "theme/timeline_theme.hpp"
#include "theme/avatar_theme.hpp"
#include "theme/rate_theme.hpp"
#include "theme/statistic_theme.hpp"
#include "theme/tree_theme.hpp"

#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <iomanip>
#include <limits>
#include <locale>
#include <sstream>
#include <stdexcept>
#include <type_traits>
#include <utility>

namespace ryn {
namespace {

constexpr std::string_view ant_design_version = "6.6.5";
constexpr std::string_view ant_design_commit = "4a39f54842eade4e565ab336ef6097cd7e723cdd";

[[nodiscard]] float fixed_length(const std::optional<LogicalLength>& value, float fallback, std::string_view name,
                                 bool strictly_positive = false) {
    if (!value.has_value()) {
        return fallback;
    }
    if (value->is_auto() || !detail::finite(value->value()) ||
        (strictly_positive ? value->value() <= 0.0F : value->value() < 0.0F)) {
        throw std::invalid_argument(std::string(name));
    }
    return value->value();
}

void apply_seed_override(AntDesignDefaultSeed& seed, const SeedTokenOverride& override) {
    if (override.color_primary) {
        seed.color_primary = *override.color_primary;
    }
    if (override.color_success) {
        seed.color_success = *override.color_success;
    }
    if (override.color_warning) {
        seed.color_warning = *override.color_warning;
    }
    if (override.color_error) {
        seed.color_error = *override.color_error;
    }
    if (override.color_info) {
        seed.color_info = *override.color_info;
    }
    if (override.color_link) {
        seed.color_link = *override.color_link;
    }
    seed.font_size = static_cast<std::uint32_t>(
        std::lround(fixed_length(override.font_size, static_cast<float>(seed.font_size),
                                 "font size must be a positive fixed logical length", true)));
    seed.line_width =
        fixed_length(override.line_width, seed.line_width, "line width must be a non-negative fixed logical length");
    seed.border_radius = fixed_length(override.border_radius, seed.border_radius,
                                      "border radius must be a non-negative fixed logical length");
    seed.size_unit =
        fixed_length(override.size_unit, seed.size_unit, "size unit must be a positive fixed logical length", true);
    seed.size_step =
        fixed_length(override.size_step, seed.size_step, "size step must be at least two logical units", true);
    if (seed.size_step < 2.0F) {
        throw std::invalid_argument("size step must be at least two logical units");
    }
    seed.control_height = fixed_length(override.control_height, seed.control_height,
                                       "control height must be a positive fixed logical length", true);
    if (override.z_index_base) {
        seed.z_index_base = *override.z_index_base;
    }
    if (override.z_index_popup_base) {
        seed.z_index_popup_base = *override.z_index_popup_base;
    }
    if (override.opacity_image) {
        if (!detail::finite(*override.opacity_image) || *override.opacity_image < 0.0F ||
            *override.opacity_image > 1.0F) {
            throw std::invalid_argument("image opacity must be finite and in [0, 1]");
        }
        seed.opacity_image = *override.opacity_image;
    }
    if (override.motion_unit) {
        seed.motion_unit = *override.motion_unit;
    }
    if (override.motion_base) {
        seed.motion_base = *override.motion_base;
    }
    if (override.focus_outline) {
        seed.focus_outline = *override.focus_outline;
    }
    if (override.motion) {
        seed.motion = *override.motion;
    }
    if (override.wireframe) {
        seed.wireframe = *override.wireframe;
    }
}

[[nodiscard]] constexpr float rounded_channel(float value) noexcept {
    return static_cast<float>(static_cast<int>(value * 255.0F + 0.5F)) / 255.0F;
}

// Ant Design palette adaptations are evaluated in sRGB and quantized to 8-bit
// channels after each mix so C++ and both GPU backends receive identical values.
[[nodiscard]] constexpr Color mix(Color from, Color to, float amount) {
    return Color(rounded_channel(from.red() + (to.red() - from.red()) * amount),
                 rounded_channel(from.green() + (to.green() - from.green()) * amount),
                 rounded_channel(from.blue() + (to.blue() - from.blue()) * amount),
                 from.alpha() + (to.alpha() - from.alpha()) * amount);
}

struct HsvColor final {
    float hue{};
    float saturation{};
    float value{};
};

[[nodiscard]] HsvColor to_hsv(Color color) noexcept {
    const float maximum = std::max({color.red(), color.green(), color.blue()});
    const float minimum = std::min({color.red(), color.green(), color.blue()});
    const float delta = maximum - minimum;
    float hue = 0.0F;
    if (delta != 0.0F) {
        if (maximum == color.red()) {
            hue = 60.0F * std::fmod((color.green() - color.blue()) / delta, 6.0F);
        } else if (maximum == color.green()) {
            hue = 60.0F * ((color.blue() - color.red()) / delta + 2.0F);
        } else {
            hue = 60.0F * ((color.red() - color.green()) / delta + 4.0F);
        }
    }
    if (hue < 0.0F) {
        hue += 360.0F;
    }
    return {
        hue,
        maximum == 0.0F ? 0.0F : delta / maximum,
        maximum,
    };
}

[[nodiscard]] Color from_hsv(HsvColor color) {
    const float chroma = color.value * color.saturation;
    const float sector = color.hue / 60.0F;
    const float secondary = chroma * (1.0F - std::fabs(std::fmod(sector, 2.0F) - 1.0F));
    float red = 0.0F;
    float green = 0.0F;
    float blue = 0.0F;
    if (sector < 1.0F) {
        red = chroma;
        green = secondary;
    } else if (sector < 2.0F) {
        red = secondary;
        green = chroma;
    } else if (sector < 3.0F) {
        green = chroma;
        blue = secondary;
    } else if (sector < 4.0F) {
        green = secondary;
        blue = chroma;
    } else if (sector < 5.0F) {
        red = secondary;
        blue = chroma;
    } else {
        red = chroma;
        blue = secondary;
    }
    const float match = color.value - chroma;
    return Color(rounded_channel(red + match), rounded_channel(green + match), rounded_channel(blue + match));
}

[[nodiscard]] float round_hundredth(float value) noexcept {
    return std::round(value * 100.0F) / 100.0F;
}

// @ant-design/colors 8.0.1 generate.ts: palette key 5 is the semantic hover
// color and key 7 is the semantic active color around the seed at key 6.
[[nodiscard]] Color palette_variant(Color seed, int step, bool light) {
    auto hsv = to_hsv(seed);
    const bool grayscale = hsv.hue == 0.0F && hsv.saturation == 0.0F;
    const float rounded_hue = std::round(hsv.hue);
    const bool reverse_hue = rounded_hue >= 60.0F && rounded_hue <= 240.0F;
    hsv.hue = light == reverse_hue ? rounded_hue - 2.0F * static_cast<float>(step)
                                   : rounded_hue + 2.0F * static_cast<float>(step);
    if (hsv.hue < 0.0F) {
        hsv.hue += 360.0F;
    } else if (hsv.hue >= 360.0F) {
        hsv.hue -= 360.0F;
    }

    if (!grayscale) {
        hsv.saturation = light ? hsv.saturation - 0.16F * static_cast<float>(step)
                               : hsv.saturation + (step == 4 ? 0.16F : 0.05F * static_cast<float>(step));
        hsv.saturation = std::min(hsv.saturation, 1.0F);
        if (light && step == 5 && hsv.saturation > 0.1F) {
            hsv.saturation = 0.1F;
        }
        hsv.saturation = round_hundredth(std::max(hsv.saturation, 0.06F));
    }
    hsv.value =
        round_hundredth(std::clamp(hsv.value + (light ? 0.05F : -0.15F) * static_cast<float>(step), 0.0F, 1.0F));
    return from_hsv(hsv);
}

struct SemanticPalette final {
    Color hover;
    Color active;
};

[[nodiscard]] SemanticPalette semantic_palette(Color seed) {
    return {
        palette_variant(seed, 1, true),
        palette_variant(seed, 1, false),
    };
}

[[nodiscard]] constexpr bool is_default_primary(Color color) noexcept {
    return color == Color::rgba8(22, 119, 255);
}

// Upstream `getAlphaColor(color, background)`: find the smallest 1% alpha whose
// integer channel solve stays inside [0, 255]. Preserve the double loop and
// Math.round semantics; inputs are 8-bit palette values.
[[nodiscard]] Color get_alpha_color(Color foreground, Color background) {
    if (foreground.alpha() < 1.0F) {
        return foreground;
    }
    const std::array front{foreground.red(), foreground.green(), foreground.blue()};
    const std::array back{background.red(), background.green(), background.blue()};
    for (double alpha = 0.01; alpha <= 1.0; alpha += 0.01) {
        std::array<int, 3> channels{};
        bool stable = true;
        for (std::size_t i = 0; i < channels.size(); ++i) {
            const auto f = std::round(static_cast<double>(front[i]) * 255.0);
            const auto b = std::round(static_cast<double>(back[i]) * 255.0);
            channels[i] = static_cast<int>(std::floor((f - b * (1.0 - alpha)) / alpha + 0.5));
            stable = stable && channels[i] >= 0 && channels[i] <= 255;
        }
        if (stable) {
            return Color(static_cast<float>(channels[0]) / 255.0F, static_cast<float>(channels[1]) / 255.0F,
                         static_cast<float>(channels[2]) / 255.0F,
                         static_cast<float>(std::round(alpha * 100.0) / 100.0));
        }
    }
    return foreground;
}

// Upstream `genColorMapToken` reads `generateColorPalettes(base)` by palette
// KEY: key 9 is the semantic text color, key 8 its hover and key 10 its active.
// `palette_variant` takes a step RELATIVE to the seed, which is key 6, so keys
// 8/9/10 map to the dark-side relative steps 2/3/4. The light side brightens as
// the step grows and therefore cannot reach keys 8/9/10 at all.
// The palette is a pure function of the seed and does not depend on the theme
// algorithm, so the surface mix stays fixed: identity for the light container
// and the established 0.85 mix for the dark container.
[[nodiscard]] constexpr int palette_key_step(int key) noexcept {
    return key - 6;
}

[[nodiscard]] Color semantic_text_color(Color seed, int key, bool dark) {
    const Color palette = palette_variant(seed, palette_key_step(key), false);
    if (!dark) {
        return palette;
    }
    return mix(Color::rgba8(20, 20, 20), palette, 0.85F);
}

void apply_semantic_text_colors(ThemeMapToken& map, const AntDesignDefaultSeed& seed, bool dark) {
    map.color_success_text = semantic_text_color(seed.color_success, 9, dark);
    map.color_warning_text = semantic_text_color(seed.color_warning, 9, dark);
    map.color_error_text = semantic_text_color(seed.color_error, 9, dark);
    const Color link = seed.color_link.value_or(seed.color_info);
    map.color_link = semantic_text_color(link, 6, dark);
    map.color_link_hover = semantic_text_color(link, 8, dark);
    map.color_link_active = semantic_text_color(link, 10, dark);
}

[[nodiscard]] ThemeMapToken derive_default_map(const AntDesignDefaultSeed& seed) {
    const Color white = Color::rgba8(255, 255, 255);
    const Color black = Color::rgba8(0, 0, 0);
    const bool default_primary = is_default_primary(seed.color_primary);
    const float base_font = static_cast<float>(seed.font_size);
    const float small_font = std::floor(std::ceil(base_font / std::exp(0.2F)) / 2.0F) * 2.0F;
    const float large_font = std::floor((base_font * std::exp(0.2F)) / 2.0F) * 2.0F;
    const auto line_height = [](float font_size) {
        return (font_size + 8.0F) / font_size;
    };
    const float radius = seed.border_radius;
    const float radius_small = radius >= 5.0F && radius < 7.0F ? 4.0F : radius;
    const float radius_large = radius >= 6.0F && radius < 16.0F ? radius + 2.0F : (radius >= 16.0F ? 16.0F : radius);
    const auto error_palette = semantic_palette(seed.color_error);
    return {
        .color_primary = seed.color_primary,
        .color_primary_hover = default_primary ? Color::rgba8(64, 150, 255) : mix(seed.color_primary, white, 0.18F),
        .color_primary_active = default_primary ? Color::rgba8(9, 88, 217) : mix(seed.color_primary, black, 0.15F),
        .color_primary_border = default_primary ? Color::rgba8(145, 202, 255) : mix(seed.color_primary, white, 0.55F),
        .color_success = seed.color_success,
        .color_warning = seed.color_warning,
        .color_error = seed.color_error,
        .color_error_hover = error_palette.hover,
        .color_error_active = error_palette.active,
        .color_info = seed.color_info,
        .color_success_text = semantic_text_color(seed.color_success, 9, false),
        .color_warning_text = semantic_text_color(seed.color_warning, 9, false),
        .color_error_text = semantic_text_color(seed.color_error, 9, false),
        .color_link = semantic_text_color(seed.color_link.value_or(seed.color_info), 6, false),
        .color_link_hover = semantic_text_color(seed.color_link.value_or(seed.color_info), 8, false),
        .color_link_active = semantic_text_color(seed.color_link.value_or(seed.color_info), 10, false),
        .color_text_base = seed.color_text_base.value_or(black),
        .color_background_base = seed.color_background_base.value_or(white),
        .font_size_small = small_font,
        .font_size = base_font,
        .font_size_large = large_font,
        .line_height_small = line_height(small_font),
        .line_height = line_height(base_font),
        .line_height_large = line_height(large_font),
        .size_xs = seed.size_unit * (seed.size_step - 2.0F),
        .size_small = seed.size_unit * (seed.size_step - 1.0F),
        .size = seed.size_unit * seed.size_step,
        .size_large = seed.size_unit * (seed.size_step + 2.0F),
        .control_height_small = seed.control_height * 0.75F,
        .control_height = seed.control_height,
        .control_height_large = seed.control_height * 1.25F,
        .border_radius_small = radius_small,
        .border_radius = radius,
        .border_radius_large = radius_large,
        .motion_unit = seed.motion_unit,
        .motion_base = seed.motion_base,
        .motion = seed.motion,
    };
}

void apply_dark(ThemeMapToken& map, const AntDesignDefaultSeed& seed) {
    const bool default_primary = is_default_primary(map.color_primary);
    const Color black = Color::rgba8(0, 0, 0);
    const Color white = Color::rgba8(255, 255, 255);
    const Color dark_surface = Color::rgba8(20, 20, 20);
    const Color error_seed = map.color_error;
    const Color error_light_hover = map.color_error_hover;
    map.color_primary = default_primary ? Color::rgba8(22, 104, 220) : mix(map.color_primary, black, 0.12F);
    map.color_primary_hover = default_primary ? Color::rgba8(60, 137, 232) : mix(map.color_primary, white, 0.18F);
    map.color_primary_active = default_primary ? Color::rgba8(21, 84, 173) : mix(map.color_primary, black, 0.2F);
    map.color_primary_border = default_primary ? Color::rgba8(21, 50, 91) : mix(map.color_primary, black, 0.55F);
    map.color_error_hover = mix(dark_surface, error_seed, 0.65F);
    map.color_error = mix(dark_surface, error_seed, 0.85F);
    map.color_error_active = mix(dark_surface, error_light_hover, 0.90F);
    apply_semantic_text_colors(map, seed, true);
    map.color_text_base = white;
    map.color_background_base = black;
}

void apply_compact(ThemeMapToken& map, const AntDesignDefaultSeed& seed) {
    const float compact_font = map.font_size_small;
    map.font_size = compact_font;
    map.font_size_small = std::floor(std::ceil(compact_font / std::exp(0.2F)) / 2.0F) * 2.0F;
    map.font_size_large = std::floor((compact_font * std::exp(0.2F)) / 2.0F) * 2.0F;
    map.line_height_small = (map.font_size_small + 8.0F) / map.font_size_small;
    map.line_height = (map.font_size + 8.0F) / map.font_size;
    map.line_height_large = (map.font_size_large + 8.0F) / map.font_size_large;
    const float compact_step = seed.size_step - 2.0F;
    map.size_xs = seed.size_unit * (compact_step - 1.0F);
    map.size_small = seed.size_unit * compact_step;
    map.size = seed.size_unit * compact_step;
    map.size_large = seed.size_unit * (compact_step + 2.0F);
    map.control_height -= 4.0F;
    map.control_height_small = map.control_height * 0.75F;
    map.control_height_large = map.control_height * 1.25F;
}

[[nodiscard]] ThemeMapToken derive_map(const AntDesignDefaultSeed& seed, std::span<const ThemeAlgorithm> algorithms) {
    ThemeMapToken map = derive_default_map(seed);
    for (const ThemeAlgorithm algorithm : algorithms) {
        switch (algorithm) {
        case ThemeAlgorithm::Default:
            map = derive_default_map(seed);
            break;
        case ThemeAlgorithm::Dark:
            apply_dark(map, seed);
            break;
        case ThemeAlgorithm::Compact:
            apply_compact(map, seed);
            break;
        default:
            throw std::invalid_argument("theme algorithm chain contains an invalid value");
        }
    }
    return map;
}

[[nodiscard]] ThemeAliasToken derive_alias(const AntDesignDefaultSeed& seed, const ThemeMapToken& map,
                                           std::span<const ThemeAlgorithm> algorithms) {
    const bool dark = detail::uses_dark_palette(algorithms);
    const auto& shadows = ant_design_default_shadows();
    ThemeAliasToken alias{
        .color_text = dark ? Color(1.0F, 1.0F, 1.0F, 0.85F) : Color(0.0F, 0.0F, 0.0F, 0.88F),
        .color_text_secondary = dark ? Color(1.0F, 1.0F, 1.0F, 0.65F) : Color(0.0F, 0.0F, 0.0F, 0.65F),
        .color_text_disabled = dark ? Color(1.0F, 1.0F, 1.0F, 0.25F) : Color(0.0F, 0.0F, 0.0F, 0.25F),
        .color_background_container = dark ? Color::rgba8(20, 20, 20) : Color::rgba8(255, 255, 255),
        .color_background_elevated = dark ? Color::rgba8(31, 31, 31) : Color::rgba8(255, 255, 255),
        .color_background_container_disabled = dark ? Color(1.0F, 1.0F, 1.0F, 0.08F) : Color(0.0F, 0.0F, 0.0F, 0.04F),
        .color_border = dark ? Color::rgba8(66, 66, 66) : Color::rgba8(217, 217, 217),
        .color_border_secondary = dark ? Color::rgba8(48, 48, 48) : Color::rgba8(240, 240, 240),
        .color_split = get_alpha_color(dark ? Color::rgba8(48, 48, 48) : Color::rgba8(240, 240, 240),
                                       dark ? Color::rgba8(20, 20, 20) : Color::rgba8(255, 255, 255)),
        .color_focus_outline = map.color_primary_border,
        .line_width_focus = seed.focus_outline ? seed.line_width * 3.0F : 0.0F,
        .box_shadow = shadows.box_shadow,
        .box_shadow_secondary = shadows.box_shadow_secondary,
        .box_shadow_tertiary = shadows.box_shadow_tertiary,
    };
    return alias;
}

void apply_alias_override(ThemeAliasToken& alias, const AliasTokenOverride& override) {
    alias.line_width_focus = fixed_length(override.line_width_focus, alias.line_width_focus, "focus width is invalid");
    alias.focus_outline_offset =
        fixed_length(override.focus_outline_offset, alias.focus_outline_offset, "focus offset is invalid");

    if (override.opacity_loading) {
        if (!detail::finite(*override.opacity_loading) || *override.opacity_loading < 0 ||
            *override.opacity_loading > 1) {
            throw std::invalid_argument("opacityLoading must be finite and in [0, 1]");
        }
        alias.opacity_loading = *override.opacity_loading;
    }
    if (override.color_text) {
        alias.color_text = *override.color_text;
    }
    if (override.color_text_secondary) {
        alias.color_text_secondary = *override.color_text_secondary;
    }
    if (override.color_text_disabled) {
        alias.color_text_disabled = *override.color_text_disabled;
    }
    if (override.color_background_container) {
        alias.color_background_container = *override.color_background_container;
    }
    if (override.color_border) {
        alias.color_border = *override.color_border;
    }
    if (override.color_split) {
        alias.color_split = *override.color_split;
    }
    if (override.color_focus_outline) {
        alias.color_focus_outline = *override.color_focus_outline;
    }
    if (override.box_shadow) {
        alias.box_shadow = *override.box_shadow;
    }
    if (override.box_shadow_secondary) {
        alias.box_shadow_secondary = *override.box_shadow_secondary;
    }
    if (override.box_shadow_tertiary) {
        alias.box_shadow_tertiary = *override.box_shadow_tertiary;
    }
}

[[nodiscard]] detail::InputTokenSet derive_input_theme(const AntDesignDefaultSeed& seed, const ThemeMapToken& map,
                                                       const ThemeAliasToken& alias,
                                                       std::span<const ThemeAlgorithm> algorithms) {
    auto input = detail::derive_input_tokens(seed, map);
    const bool dark = detail::uses_dark_palette(algorithms);
    const auto fills = detail::neutral_fills(map.color_text_base, dark);
    const Color surface = Color::rgba8(20, 20, 20);

    struct Palette {
        Color active;
        Color hover;
        Color border_hover;
        Color background;
    };

    const auto palette = [&](Color base) {
        // @ant-design/colors 8.0.1: normal keys 6/5/4/1; dark keys remap to
        // 85% seed / 90% light step 1 / 45% seed / 15% dark step 2.
        return dark ? Palette{mix(surface, base, 0.85F), mix(surface, palette_variant(base, 1, true), 0.90F),
                              mix(surface, base, 0.45F), mix(surface, palette_variant(base, 2, false), 0.15F)}
                    : Palette{base, palette_variant(base, 1, true), palette_variant(base, 2, true),
                              palette_variant(base, 5, true)};
    };
    const auto primary = palette(seed.color_primary);
    const auto error = palette(seed.color_error);
    const auto warning = palette(seed.color_warning);
    const auto outline_color = [&](Color foreground) {
        return get_alpha_color(foreground, alias.color_background_container);
    };
    const auto shadow = [&](Color background) {
        return ShadowList{{ShadowKind::outer, {}, 0, 2 * seed.line_width, outline_color(background)}};
    };
    input.colors = {
        alias.color_text,
        Color(map.color_text_base.red(), map.color_text_base.green(), map.color_text_base.blue(), 0.25F),
        alias.color_background_container,
        alias.color_border,
        alias.color_text_disabled,
        alias.color_background_container_disabled,
        alias.color_border,
        primary.hover,
        primary.active,
        alias.color_background_container,
        alias.color_background_container,
        error.active,
        error.border_hover,
        warning.active,
        warning.border_hover,
        // Desktop selection/caret are explicit RynUI tokens, not browser-native
        // selection CSS. Status caret follows the approved Input contract.
        Color(primary.active.red(), primary.active.green(), primary.active.blue(), 0.25F),
        alias.color_text,
        alias.color_text,
        error.active,
        warning.active,
        fills.tertiary,
        fills.secondary,
        error.background,
        dark ? mix(surface, palette_variant(seed.color_error, 1, false), 0.25F)
             : palette_variant(seed.color_error, 4, true),
        warning.background,
        dark ? mix(surface, palette_variant(seed.color_warning, 1, false), 0.25F)
             : palette_variant(seed.color_warning, 4, true),
        map.color_error_text,
        map.color_warning_text,
    };
    input.focus_width = alias.line_width_focus;
    input.active_shadow = shadow(primary.background);
    input.error_active_shadow = shadow(error.background);
    input.warning_active_shadow = shadow(warning.background);
    return input;
}

// InputTokenOverride covers the public editor recipe. These five resolved
// defaults cover the native Input fields without public override setters.
// Motion and unrelated seed/alias values continue to inherit normally.
SeedTokenOverride mentions_input_seed(const AntDesignDefaultSeed& value) {
    SeedTokenOverride result;
    result.color_error = value.color_error;
    result.color_warning = value.color_warning;
    result.line_width = dp(value.line_width);
    return result;
}

AliasTokenOverride mentions_input_alias(const ThemeAliasToken& value) {
    AliasTokenOverride result;
    result.color_text_disabled = value.color_text_disabled;
    result.color_border = value.color_border;
    return result;
}

InputTokenOverride mentions_input_override(const detail::InputTokenSet& input) {
    InputTokenOverride result;
    result.input_line_height_small = dp(input.sizes[0].line_height);
    result.input_line_height = dp(input.sizes[1].line_height);
    result.input_line_height_large = dp(input.sizes[2].line_height);
    result.disabled_background = input.colors.disabled_background;
    result.control_height_small = dp(input.sizes[0].control_height);
    result.control_height = dp(input.sizes[1].control_height);
    result.control_height_large = dp(input.sizes[2].control_height);
    result.color = input.colors.foreground;
    result.placeholder_color = input.colors.placeholder;
    result.background = input.colors.background;
    result.border_color = input.colors.border;
    result.hover_border_color = input.colors.hover_border;
    result.active_border_color = input.colors.active_border;
    result.hover_background = input.colors.hover_background;
    result.active_background = input.colors.active_background;
    result.filled_background = input.colors.filled_background;
    result.filled_hover_background = input.colors.filled_hover_background;
    result.error_background = input.colors.error_background;
    result.error_hover_background = input.colors.error_hover_background;
    result.warning_background = input.colors.warning_background;
    result.warning_hover_background = input.colors.warning_hover_background;
    result.error_color = input.colors.error_foreground;
    result.warning_color = input.colors.warning_foreground;
    result.focus_width = dp(input.focus_width);
    result.selection_background = input.colors.selection_background;
    result.selection_color = input.colors.selection_foreground;
    result.caret_color = input.colors.caret;
    result.active_shadow = input.active_shadow;
    result.error_active_shadow = input.error_active_shadow;
    result.warning_active_shadow = input.warning_active_shadow;
    result.input_font_size = dp(input.sizes[1].font_size);
    result.input_font_size_small = dp(input.sizes[0].font_size);
    result.input_font_size_large = dp(input.sizes[2].font_size);
    result.padding_inline = dp(input.sizes[1].padding_inline);
    result.padding_inline_small = dp(input.sizes[0].padding_inline);
    result.padding_inline_large = dp(input.sizes[2].padding_inline);
    result.padding_block = dp(input.sizes[1].padding_block);
    result.padding_block_small = dp(input.sizes[0].padding_block);
    result.padding_block_large = dp(input.sizes[2].padding_block);
    result.border_radius = dp(input.sizes[1].border_radius);
    result.affix_padding = dp(input.affix_padding);
    return result;
}

InputNumberThemeToken derive_input_number(const AntDesignDefaultSeed& seed, const ThemeMapToken& map,
                                          const ThemeAliasToken& alias, std::span<const ThemeAlgorithm> algorithms) {
    // Ant Design 6.6.5 components/input-number/style/token.ts.
    const bool dark = detail::uses_dark_palette(algorithms);
    return {90,
            map.control_height_small - 2 * seed.line_width,
            map.font_size / 2,
            alias.color_background_container,
            mix(alias.color_background_container, map.color_text_base, dark ? .04F : .02F),
            map.color_primary,
            alias.color_border,
            mix(alias.color_background_container, map.color_text_base, dark ? .12F : .06F),
            Color(map.color_text_base.red(), map.color_text_base.green(), map.color_text_base.blue(), .45F),
            alias.color_text_disabled};
}

void apply_input_number_override(InputNumberThemeToken& token, const InputNumberTokenOverride& o) {
    const auto length = [](float& target, const std::optional<LogicalLength>& value) {
        if (value) {
            if (value->is_auto() || !std::isfinite(value->value()) || value->value() <= 0 || value->value() > 10000) {
                throw std::invalid_argument("Invalid InputNumber token metric");
            }
            target = value->value();
        }
    };
    length(token.control_width, o.control_width);
    length(token.handle_width, o.handle_width);
    length(token.handle_font_size, o.handle_font_size);
    const auto color = [](Color& target, const std::optional<Color>& value) {
        if (value) {
            target = *value;
        }
    };
    color(token.handle_background, o.handle_background);
    color(token.handle_active_background, o.handle_active_background);
    color(token.handle_hover_color, o.handle_hover_color);
    color(token.handle_border_color, o.handle_border_color);
    color(token.filled_handle_background, o.filled_handle_background);
    color(token.handle_color, o.handle_color);
    color(token.disabled_color, o.disabled_color);
    for (const auto metric : token.metrics()) {
        if (!std::isfinite(metric) || metric <= 0 || metric > 10000) {
            throw std::invalid_argument("Invalid InputNumber token metric");
        }
    }
}

[[nodiscard]] TypographyThemeToken derive_typography(const AntDesignDefaultSeed& seed, const ThemeMapToken& map,
                                                     const ThemeAliasToken& alias) {
    // Heading sizes are the locked reference chain 38/30/24/20/16 at the default
    // 14 base size. Keep them as ratios of the base size so a `base_font_size`
    // override or the Compact algorithm (base 12) stays proportional instead of
    // freezing the reference pixels. Note that level 5 is `fontSizeLG`, which is
    // one step ABOVE the base size.
    constexpr std::array<float, typography_level_count> reference_sizes{38.0F, 30.0F, 24.0F, 20.0F, 16.0F};
    constexpr float reference_base_size = 14.0F;
    std::array<float, typography_level_count> computed_sizes{};
    for (std::size_t index = 0; index < typography_level_count; ++index) {
        computed_sizes[index] = std::round(map.font_size * reference_sizes[index] / reference_base_size);
    }
    const std::array<float, typography_level_count> computed_line_heights{1.4F, 1.35F, 1.3F, 1.25F, 1.2F};
    TypographyThemeToken token;
    for (std::size_t index = 0; index < typography_level_count; ++index) {
        token.headings[index].font_size = computed_sizes[index];
        token.headings[index].line_height = computed_sizes[index] * computed_line_heights[index];
    }
    token.font_family = seed.font_family;
    token.font_family_code = seed.font_family_code;
    token.font_weight = 400;
    token.font_weight_strong = 600;
    token.base_font_size = map.font_size;
    token.base_line_height = map.font_size + 8.0F;
    // Upstream `titleMarginTop: '1.2em'` / `titleMarginBottom: '0.5em'` relative
    // to the heading's own font size. Keep the ratios so a per-level heading size
    // override scales the margins the way the em units do.
    token.title_margin_top_em = 1.2F;
    token.title_margin_bottom_em = 0.5F;
    token.colors = {
        .text = alias.color_text,
        .description = alias.color_text_secondary,
        .success = map.color_success_text,
        .warning = map.color_warning_text,
        .error = map.color_error_text,
        .error_text_hover = map.color_error_hover,
        .error_text_active = map.color_error_active,
        .disabled = alias.color_text_disabled,
        .link = map.color_link,
        // The upstream highlight is a fixed reference colour (`gold[2]`), not a
        // seed derivation, so it stays a constant rather than tracking the seed.
        .mark_background = Color::rgba8(255, 229, 143),
    };
    token.code = {
        .background = Color(0.588F, 0.588F, 0.588F, 0.1F),
        .border_color = Color(0.392F, 0.392F, 0.392F, 0.2F),
        .font_scale = 0.85F,
        .padding_inline_em = 0.4F,
        .padding_block_start_em = 0.2F,
        .padding_block_end_em = 0.1F,
        .border_width = seed.line_width,
        .border_radius = 3.0F,
        .border_bottom_width = seed.line_width,
    };
    token.keyboard = {
        .background = Color(0.588F, 0.588F, 0.588F, 0.06F),
        .border_color = Color(0.392F, 0.392F, 0.392F, 0.2F),
        .font_scale = 0.9F,
        .padding_inline_em = 0.4F,
        .padding_block_start_em = 0.15F,
        .padding_block_end_em = 0.1F,
        .border_width = seed.line_width,
        .border_radius = 3.0F,
        .border_bottom_width = seed.line_width * 2.0F,
    };
    return token;
}

void apply_typography_override(TypographyThemeToken& token, const TypographyTokenOverride& override_) {
    const auto weight = [](const std::optional<std::uint32_t>& value, std::uint32_t fallback, std::string_view name) {
        if (!value) {
            return fallback;
        }
        if (*value < 100 || *value > 1000) {
            throw std::invalid_argument(std::string(name));
        }
        return *value;
    };
    const auto ratio = [](const std::optional<float>& value, float fallback, std::string_view name,
                          bool positive = false) {
        if (!value) {
            return fallback;
        }
        if (!detail::finite(*value) || (positive ? *value <= 0.0F : *value < 0.0F)) {
            throw std::invalid_argument(std::string(name));
        }
        return *value;
    };
    if (override_.text) {
        token.colors.text = *override_.text;
    }
    if (override_.description) {
        token.colors.description = *override_.description;
    }
    if (override_.success) {
        token.colors.success = *override_.success;
    }
    if (override_.warning) {
        token.colors.warning = *override_.warning;
    }
    if (override_.error) {
        token.colors.error = *override_.error;
    }
    if (override_.error_text_hover) {
        token.colors.error_text_hover = *override_.error_text_hover;
    }
    if (override_.error_text_active) {
        token.colors.error_text_active = *override_.error_text_active;
    }
    if (override_.disabled) {
        token.colors.disabled = *override_.disabled;
    }
    if (override_.link) {
        token.colors.link = *override_.link;
    }
    if (override_.mark_background) {
        token.colors.mark_background = *override_.mark_background;
    }
    if (override_.font_family) {
        token.font_family = *override_.font_family;
    }
    if (override_.font_family_code) {
        token.font_family_code = *override_.font_family_code;
    }
    token.font_weight =
        weight(override_.font_weight, token.font_weight, "Typography font weight must be in [100, 1000]");
    token.font_weight_strong = weight(override_.font_weight_strong, token.font_weight_strong,
                                      "Typography strong font weight must be in [100, 1000]");
    token.base_font_size = fixed_length(override_.base_font_size, token.base_font_size,
                                        "Typography base font size must be a positive fixed logical length", true);
    token.base_line_height = fixed_length(override_.base_line_height, token.base_line_height,
                                          "Typography base line height must be positive", true);
    token.title_margin_top_em = ratio(override_.title_margin_top_em, token.title_margin_top_em,
                                      "Typography title margin top must be non-negative");
    token.title_margin_bottom_em = ratio(override_.title_margin_bottom_em, token.title_margin_bottom_em,
                                         "Typography title margin bottom must be non-negative");
    for (std::size_t index = 0; index < typography_level_count; ++index) {
        auto& heading = token.headings[index];
        heading.font_size = fixed_length(override_.heading_font_sizes[index], heading.font_size,
                                         "Typography heading font size must be a positive fixed logical length", true);
        heading.line_height = ratio(override_.heading_line_heights[index], heading.line_height,
                                    "Typography heading line height must be positive", true);
    }
    const auto inline_code = [&](InlineCodeThemeToken& target, const std::optional<Color>& background,
                                 const std::optional<Color>& border_color, const std::optional<float>& font_scale,
                                 const std::optional<float>& padding_inline,
                                 const std::optional<float>& padding_block_start,
                                 const std::optional<float>& padding_block_end,
                                 const std::optional<LogicalLength>& border_width,
                                 const std::optional<LogicalLength>& border_radius,
                                 const std::optional<LogicalLength>& border_bottom_width, std::string_view prefix) {
        const auto message = [prefix](std::string_view detail) {
            return std::string(prefix) + " " + std::string(detail);
        };
        if (background) {
            target.background = *background;
        }
        if (border_color) {
            target.border_color = *border_color;
        }
        target.font_scale = ratio(font_scale, target.font_scale, message("font scale must be positive"), true);
        target.padding_inline_em =
            ratio(padding_inline, target.padding_inline_em, message("padding inline must be non-negative"));
        target.padding_block_start_em = ratio(padding_block_start, target.padding_block_start_em,
                                              message("padding block start must be non-negative"));
        target.padding_block_end_em =
            ratio(padding_block_end, target.padding_block_end_em, message("padding block end must be non-negative"));
        target.border_width =
            fixed_length(border_width, target.border_width, message("border width must be non-negative"));
        target.border_radius =
            fixed_length(border_radius, target.border_radius, message("border radius must be non-negative"));
        if (border_bottom_width) {
            if (border_bottom_width->is_auto() || !detail::finite(border_bottom_width->value()) ||
                border_bottom_width->value() < 0.0F) {
                throw std::invalid_argument(message("border bottom width must be non-negative"));
            }
            target.border_bottom_width = border_bottom_width->value();
        }
        if (target.border_bottom_width < target.border_width) {
            throw std::invalid_argument(message("border bottom width must not be smaller than its border width"));
        }
    };
    inline_code(token.code, override_.code.background, override_.code.border_color, override_.code.font_scale,
                override_.code.padding_inline_em, override_.code.padding_block_start_em,
                override_.code.padding_block_end_em, override_.code.border_width, override_.code.border_radius,
                std::nullopt, "Typography code");
    inline_code(token.keyboard, override_.keyboard.background, override_.keyboard.border_color,
                override_.keyboard.font_scale, override_.keyboard.padding_inline_em,
                override_.keyboard.padding_block_start_em, override_.keyboard.padding_block_end_em,
                override_.keyboard.border_width, override_.keyboard.border_radius,
                override_.keyboard.border_bottom_width, "Typography keyboard");
}

[[nodiscard]] DividerThemeToken derive_divider(const AntDesignDefaultSeed& seed, const ThemeMapToken& map,
                                               const ThemeAliasToken& alias) {
    DividerThemeToken token;
    token.colors = {
        .line = alias.color_split,
        .text = alias.color_text,
        .plain_text = alias.color_text,
    };
    token.metrics = {
        .line_width = seed.line_width,
        .orientation_margin = 0.05F,
        .text_padding_inline = map.font_size_large,
        .vertical_margin_inline = map.size_xs,
        .horizontal_margin = map.size_large,
        .horizontal_with_text_margin = map.size,
        .small_horizontal_margin = map.size_xs,
        .middle_horizontal_margin = map.size,
    };
    token.typography = {
        .text_font_size = map.font_size_large,
        .text_font_weight = 500,
        .plain_font_size = map.font_size,
        .plain_font_weight = 400,
    };
    return token;
}

void apply_divider_override(DividerThemeToken& token, const DividerTokenOverride& override_) {
    if (override_.line) {
        token.colors.line = *override_.line;
    }
    if (override_.text) {
        token.colors.text = *override_.text;
    }
    if (override_.plain_text) {
        token.colors.plain_text = *override_.plain_text;
    }
    token.metrics.line_width =
        fixed_length(override_.line_width, token.metrics.line_width, "Divider line width must be non-negative");
    if (override_.orientation_margin) {
        if (!detail::finite(*override_.orientation_margin) || *override_.orientation_margin < 0.0F ||
            *override_.orientation_margin > 1.0F) {
            throw std::invalid_argument("Divider orientation margin must be in [0, 1]");
        }
        token.metrics.orientation_margin = *override_.orientation_margin;
    }
    token.metrics.text_padding_inline = fixed_length(override_.text_padding_inline, token.metrics.text_padding_inline,
                                                     "Divider text padding must be non-negative");
    token.metrics.vertical_margin_inline =
        fixed_length(override_.vertical_margin_inline, token.metrics.vertical_margin_inline,
                     "Divider vertical margin must be non-negative");
    token.metrics.horizontal_margin = fixed_length(override_.horizontal_margin, token.metrics.horizontal_margin,
                                                   "Divider horizontal margin must be non-negative");
    token.metrics.horizontal_with_text_margin =
        fixed_length(override_.horizontal_with_text_margin, token.metrics.horizontal_with_text_margin,
                     "Divider horizontal margin with text must be non-negative");
    token.metrics.small_horizontal_margin =
        fixed_length(override_.small_horizontal_margin, token.metrics.small_horizontal_margin,
                     "Divider small horizontal margin must be non-negative");
    token.metrics.middle_horizontal_margin =
        fixed_length(override_.middle_horizontal_margin, token.metrics.middle_horizontal_margin,
                     "Divider middle horizontal margin must be non-negative");
    token.typography.text_font_size = fixed_length(override_.text_font_size, token.typography.text_font_size,
                                                   "Divider text font size must be positive", true);
    token.typography.plain_font_size = fixed_length(override_.plain_font_size, token.typography.plain_font_size,
                                                    "Divider plain font size must be positive", true);
    const auto weight = [](const std::optional<std::uint32_t>& value, std::uint32_t fallback, std::string_view name) {
        if (!value) {
            return fallback;
        }
        if (*value < 100 || *value > 1000) {
            throw std::invalid_argument(std::string(name));
        }
        return *value;
    };
    token.typography.text_font_weight = weight(override_.text_font_weight, token.typography.text_font_weight,
                                               "Divider text font weight must be in [100, 1000]");
    token.typography.plain_font_weight = weight(override_.plain_font_weight, token.typography.plain_font_weight,
                                                "Divider plain font weight must be in [100, 1000]");
}

[[nodiscard]] ButtonColorThemeToken button_palette(Color base, bool dark, Color background) {
    const auto normal = [base](int key) {
        return key == 6 ? base : palette_variant(base, std::abs(key - 6), key < 6);
    };
    const auto palette = [&](int key) {
        if (!dark) {
            return normal(key);
        }
        constexpr std::array keys{8, 7, 6, 6, 5, 6, 6};
        constexpr std::array opacity{0.15F, 0.25F, 0.30F, 0.45F, 0.90F, 0.85F, 0.65F};
        return mix(Color::rgba8(20, 20, 20), normal(keys.at(key - 1)), opacity.at(key - 1));
    };
    ButtonColorThemeToken result{
        palette(6), palette(5), palette(7), palette(1), palette(2), palette(3), Color::rgba8(255, 255, 255), {}};
    result.shadow = {{ShadowKind::outer, {0, 2}, 0, 0, get_alpha_color(result.light, background)}};
    return result;
}

[[nodiscard]] ButtonThemeToken derive_button(const AntDesignDefaultSeed& seed, const ThemeMapToken& map,
                                             const ThemeAliasToken& alias, std::span<const ThemeAlgorithm> algorithms) {
    const auto& shadows = ant_design_default_shadows();
    ButtonThemeToken result{
        .default_color = alias.color_text,
        .default_background = alias.color_background_container,
        .default_border_color = alias.color_border,
        .default_hover_color = map.color_primary_hover,
        .default_active_color = map.color_primary_active,
        .text_color = alias.color_text,
        .text_background = Color::rgba8(0, 0, 0, 0),
        .text_hover_color = map.color_primary_hover,
        .text_active_color = map.color_primary_active,
        .text_hover_background =
            Color(map.color_primary.red(), map.color_primary.green(), map.color_primary.blue(), 0.08F),
        .text_active_background =
            Color(map.color_primary.red(), map.color_primary.green(), map.color_primary.blue(), 0.15F),
        .primary_color = Color::rgba8(255, 255, 255),
        .primary_background = map.color_primary,
        .primary_hover_background = map.color_primary_hover,
        .primary_active_background = map.color_primary_active,
        .danger_color = Color::rgba8(255, 255, 255),
        .danger_background = map.color_error,
        .danger_hover_background = map.color_error_hover,
        .danger_active_background = map.color_error_active,
        .disabled_color = alias.color_text_disabled,
        .disabled_background = alias.color_background_container_disabled,
        .disabled_border_color = alias.color_border,
        .control_height_small = map.control_height_small,
        .control_height = map.control_height,
        .control_height_large = map.control_height_large,
        .padding_inline_small = 7.0F,
        .padding_inline = map.size < 16.0F ? 11.0F : 15.0F,
        .padding_inline_large = 15.0F,
        .content_font_size_small = map.font_size,
        .content_font_size = map.font_size,
        .content_font_size_large = map.font_size_large,
        .content_line_height_small = map.font_size + 8.0F,
        .content_line_height = map.font_size + 8.0F,
        .content_line_height_large = map.font_size_large + 8.0F,
        .border_radius_small = map.border_radius_small,
        .border_radius = map.border_radius,
        .border_radius_large = map.border_radius_large,
        .border_width = seed.line_width,
        .icon_gap = map.size_xs,
        .loading_indicator_size = map.font_size,
        .loading_opacity = 0.65F,
        .default_shadow = shadows.button_default,
        .primary_shadow = shadows.button_primary,
        .danger_shadow = shadows.button_danger,
    };
    const bool dark = detail::uses_dark_palette(algorithms);
    auto& variant = result.variants;
    const Color neutral = map.color_text_base;
    const auto alpha = [neutral](float value) {
        return Color(neutral.red(), neutral.green(), neutral.blue(), value);
    };
    variant.colors[0] = {result.default_border_color,
                         result.default_hover_color,
                         result.default_active_color,
                         alpha(dark ? 0.08F : 0.04F),
                         alpha(dark ? 0.12F : 0.06F),
                         alpha(dark ? 0.18F : 0.15F),
                         dark ? Color::rgba8(0, 0, 0) : Color::rgba8(255, 255, 255),
                         result.default_shadow};
    variant.colors[1] = button_palette(seed.color_primary, dark, alias.color_background_container);
    variant.colors[2] = button_palette(seed.color_error, dark, alias.color_background_container);
    variant.colors[1].base = result.primary_background;
    variant.colors[1].hover = result.primary_hover_background;
    variant.colors[1].active = result.primary_active_background;
    variant.colors[1].solid_text = result.primary_color;
    variant.colors[1].shadow = result.primary_shadow;
    variant.colors[2].base = result.danger_background;
    variant.colors[2].hover = result.danger_hover_background;
    variant.colors[2].active = result.danger_active_background;
    variant.colors[2].solid_text = result.danger_color;
    variant.colors[2].shadow = result.danger_shadow;
    constexpr std::array presets{Color::rgba8(22, 119, 255), Color::rgba8(114, 46, 209), Color::rgba8(19, 194, 194),
                                 Color::rgba8(82, 196, 26),  Color::rgba8(235, 47, 150), Color::rgba8(235, 47, 150),
                                 Color::rgba8(245, 34, 45),  Color::rgba8(250, 140, 22), Color::rgba8(250, 219, 20),
                                 Color::rgba8(250, 84, 28),  Color::rgba8(47, 84, 235),  Color::rgba8(160, 217, 17),
                                 Color::rgba8(250, 173, 20)};
    for (std::size_t index = 0; index < presets.size(); ++index) {
        variant.colors[index + 3] = button_palette(presets[index], dark, alias.color_background_container);
    }
    variant.ghost_background = Color::rgba8(0, 0, 0, 0);
    variant.default_ghost_color = alias.color_background_container;
    variant.default_ghost_border_color = alias.color_background_container;
    variant.link_color = map.color_link;
    variant.link_hover_color = map.color_link_hover;
    variant.link_active_color = map.color_link_active;
    variant.link_hover_background = Color::rgba8(0, 0, 0, 0);
    variant.default_solid_background = alpha(dark ? 0.95F : 1.0F);
    variant.default_solid_hover_background = alpha(dark ? 1.0F : 0.75F);
    variant.default_solid_active_background = alpha(dark ? 0.90F : 0.95F);
    result.dash_length = 3.0F * std::max(1.0F, result.border_width);
    result.dash_gap = result.dash_length;
    return result;
}

[[nodiscard]] SwitchThemeToken derive_switch(const ThemeMapToken& map, const ThemeAliasToken& alias) {
    constexpr float padding = 2.0F;
    const float height = map.font_size * map.line_height;
    const float small_height = map.control_height / 2.0F;
    const float handle = height - 2.0F * padding;
    const float small_handle = small_height - 2.0F * padding;
    return {height,
            small_height,
            handle * 2.0F + padding * 4.0F,
            small_handle * 2.0F + padding * 2.0F,
            padding,
            Color::rgba8(255, 255, 255),
            handle,
            small_handle,
            handle / 2,
            handle + 3 * padding,
            small_handle / 2,
            small_handle + 3 * padding,
            ShadowList{{ShadowKind::outer, {0, 2}, 4, 0, Color::rgba8(0, 35, 11, 51)}},
            map.font_size_small,
            alias.opacity_loading,
            6,
            2,
            0.2F,
            map.color_primary,
            map.color_primary_hover,
            Color(map.color_text_base.red(), map.color_text_base.green(), map.color_text_base.blue(), 0.25F),
            Color(map.color_text_base.red(), map.color_text_base.green(), map.color_text_base.blue(), 0.45F),
            alias.color_focus_outline,
            alias.line_width_focus,
            alias.focus_outline_offset};
}

CheckboxThemeToken derive_checkbox(const AntDesignDefaultSeed& seed, const ThemeMapToken& map,
                                   const ThemeAliasToken& alias) {
    return {map.control_height / 2,
            map.font_size_large / 2,
            seed.line_width,
            2 * seed.line_width,
            map.border_radius_small,
            map.size_xs,
            map.font_size,
            map.font_size * map.line_height,
            alias.line_width_focus,
            alias.focus_outline_offset,
            6,
            2,
            0.2F,
            map.color_primary,
            map.color_primary_hover,
            map.color_primary_active,
            alias.color_background_container,
            alias.color_border,
            alias.color_background_container_disabled,
            alias.color_text_disabled,
            Color::rgba8(255, 255, 255),
            alias.color_text,
            alias.color_focus_outline};
}

void apply_checkbox_override(CheckboxThemeToken& token, const CheckboxTokenOverride& override) {
    token.size = fixed_length(override.size, token.size, "Checkbox size must be positive", true);
    token.indeterminate_size = fixed_length(override.indeterminate_size, token.indeterminate_size,
                                            "Checkbox indeterminate size must be non-negative");
    token.line_width = fixed_length(override.line_width, token.line_width, "Checkbox line width must be non-negative");
    token.check_width =
        fixed_length(override.check_width, token.check_width, "Checkbox check width must be non-negative");
    token.border_radius =
        fixed_length(override.border_radius, token.border_radius, "Checkbox radius must be non-negative");
    token.label_gap = fixed_length(override.label_gap, token.label_gap, "Checkbox label gap must be non-negative");
    token.font_size = fixed_length(override.font_size, token.font_size, "Checkbox font size must be positive", true);
    token.line_height =
        fixed_length(override.line_height, token.line_height, "Checkbox line height must be positive", true);
    token.focus_width =
        fixed_length(override.focus_width, token.focus_width, "Checkbox focus width must be non-negative");
    token.focus_offset =
        fixed_length(override.focus_offset, token.focus_offset, "Checkbox focus offset must be non-negative");
    token.wave_spread =
        fixed_length(override.wave_spread, token.wave_spread, "Checkbox wave spread must be non-negative");
    token.wave_width = fixed_length(override.wave_width, token.wave_width, "Checkbox wave width must be non-negative");
    if (override.wave_opacity) {
        if (!detail::finite(*override.wave_opacity) || *override.wave_opacity < 0 || *override.wave_opacity > 1) {
            throw std::invalid_argument("Checkbox wave opacity must be finite and in [0, 1]");
        }
        token.wave_opacity = *override.wave_opacity;
    }
    if (token.indeterminate_size > token.size || 2 * token.line_width > token.size || token.check_width > token.size ||
        !detail::finite(token.wave_spread + token.wave_width) ||
        !detail::finite(token.size + token.label_gap + token.line_height + token.focus_width + token.focus_offset)) {
        throw std::invalid_argument("Checkbox visual geometry exceeds its indicator or finite extents");
    }
    if (override.primary) {
        token.primary = *override.primary;
    }
    if (override.primary_hover) {
        token.primary_hover = *override.primary_hover;
    }
    if (override.primary_active) {
        token.primary_active = *override.primary_active;
    }
    if (override.background) {
        token.background = *override.background;
    }
    if (override.border) {
        token.border = *override.border;
    }
    if (override.disabled_background) {
        token.disabled_background = *override.disabled_background;
    }
    if (override.disabled_foreground) {
        token.disabled_foreground = *override.disabled_foreground;
    }
    if (override.checkmark) {
        token.checkmark = *override.checkmark;
    }
    if (override.label) {
        token.label = *override.label;
    }
    if (override.focus) {
        token.focus = *override.focus;
    }
}

RadioThemeToken derive_radio(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias,
                             std::span<const ThemeAlgorithm> algorithms) {
    RadioThemeToken token;
    token.size = map.font_size_large;
    token.dot_size = std::max(0.0F, map.font_size_large - 2 * ((seed.wireframe ? 4 : 4 + seed.line_width)));
    token.line_width = seed.line_width;
    token.label_gap = map.size_xs;
    token.wrapper_margin_inline_end = map.size_xs;
    token.font_size = map.font_size;
    token.line_height = map.font_size * map.line_height;
    token.button_height = map.control_height;
    token.button_height_small = map.control_height_small;
    token.button_height_large = map.control_height_large;
    token.button_padding_inline = std::max(0.0F, map.size - seed.line_width);
    token.button_padding_inline_small = std::max(0.0F, map.size_xs - seed.line_width);
    token.button_font_size_large = map.font_size_large;
    token.button_radius = map.border_radius;
    token.button_radius_small = map.border_radius_small;
    token.button_radius_large = map.border_radius_large;
    token.focus_width = alias.line_width_focus;
    token.focus_offset = alias.focus_outline_offset;
    token.wave_spread = 6;
    token.wave_width = 2;
    token.wave_opacity = 0.2F;
    token.primary = map.color_primary;
    token.primary_hover = map.color_primary_hover;
    token.primary_active = map.color_primary_active;
    token.background = alias.color_background_container;
    token.border = alias.color_border;
    token.disabled_background = alias.color_background_container_disabled;
    token.disabled_foreground = alias.color_text_disabled;
    token.dot = seed.wireframe ? map.color_primary : Color::rgba8(255, 255, 255);
    token.dot_disabled = alias.color_text_disabled;
    token.checked_background = seed.wireframe ? alias.color_background_container : map.color_primary;
    token.label = alias.color_text;
    token.focus = alias.color_focus_outline;
    token.button_background = alias.color_background_container;
    token.button_checked_background = alias.color_background_container;
    token.button_color = alias.color_text;
    const bool dark = detail::uses_dark_palette(algorithms);
    token.button_checked_background_disabled =
        Color(map.color_text_base.red(), map.color_text_base.green(), map.color_text_base.blue(), dark ? 0.18F : 0.15F);
    token.button_checked_color_disabled = alias.color_text_disabled;
    token.button_solid_checked_color = Color::rgba8(255, 255, 255);
    token.button_solid_checked_background = map.color_primary;
    token.button_solid_checked_hover_background = map.color_primary_hover;
    token.button_solid_checked_active_background = map.color_primary_active;
    return token;
}

void apply_radio_override(RadioThemeToken& token, const RadioTokenOverride& override) {
    token.size = fixed_length(override.size, token.size, "Radio size is invalid", true);
    token.dot_size = fixed_length(override.dot_size, token.dot_size, "Radio dot_size is invalid");
    token.line_width = fixed_length(override.line_width, token.line_width, "Radio line_width is invalid");
    token.label_gap = fixed_length(override.label_gap, token.label_gap, "Radio label_gap is invalid");
    token.wrapper_margin_inline_end = fixed_length(override.wrapper_margin_inline_end, token.wrapper_margin_inline_end,
                                                   "Radio wrapper_margin_inline_end is invalid");
    token.font_size = fixed_length(override.font_size, token.font_size, "Radio font_size is invalid", true);
    token.line_height = fixed_length(override.line_height, token.line_height, "Radio line_height is invalid", true);
    token.button_height =
        fixed_length(override.button_height, token.button_height, "Radio button_height is invalid", true);
    token.button_height_small = fixed_length(override.button_height_small, token.button_height_small,
                                             "Radio button_height_small is invalid", true);
    token.button_height_large = fixed_length(override.button_height_large, token.button_height_large,
                                             "Radio button_height_large is invalid", true);
    token.button_padding_inline = fixed_length(override.button_padding_inline, token.button_padding_inline,
                                               "Radio button_padding_inline is invalid");
    token.button_padding_inline_small =
        fixed_length(override.button_padding_inline_small, token.button_padding_inline_small,
                     "Radio button_padding_inline_small is invalid");
    token.button_font_size_large = fixed_length(override.button_font_size_large, token.button_font_size_large,
                                                "Radio button_font_size_large is invalid", true);
    token.button_radius = fixed_length(override.button_radius, token.button_radius, "Radio button_radius is invalid");
    token.button_radius_small =
        fixed_length(override.button_radius_small, token.button_radius_small, "Radio button_radius_small is invalid");
    token.button_radius_large =
        fixed_length(override.button_radius_large, token.button_radius_large, "Radio button_radius_large is invalid");
    token.focus_width = fixed_length(override.focus_width, token.focus_width, "Radio focus_width is invalid");
    token.focus_offset = fixed_length(override.focus_offset, token.focus_offset, "Radio focus_offset is invalid");
    token.wave_spread = fixed_length(override.wave_spread, token.wave_spread, "Radio wave_spread is invalid");
    token.wave_width = fixed_length(override.wave_width, token.wave_width, "Radio wave_width is invalid");
    if (override.wave_opacity) {
        if (!detail::finite(*override.wave_opacity) || *override.wave_opacity < 0 || *override.wave_opacity > 1) {
            throw std::invalid_argument("Radio wave opacity must be finite and in [0, 1]");
        }
        token.wave_opacity = *override.wave_opacity;
    }
    if (token.dot_size > token.size || 2 * token.line_width > token.size ||
        2 * token.line_width > std::min({token.button_height, token.button_height_small, token.button_height_large}) ||
        !detail::finite(token.wave_spread + token.wave_width + token.focus_width + token.focus_offset) ||
        !detail::finite(token.size + token.label_gap + token.line_height + token.button_height_large +
                        2 * token.button_padding_inline)) {
        throw std::invalid_argument("Radio geometry exceeds its indicator or finite extents");
    }
    if (override.primary) {
        token.primary = *override.primary;
    }
    if (override.primary_hover) {
        token.primary_hover = *override.primary_hover;
    }
    if (override.primary_active) {
        token.primary_active = *override.primary_active;
    }
    if (override.background) {
        token.background = *override.background;
    }
    if (override.border) {
        token.border = *override.border;
    }
    if (override.disabled_background) {
        token.disabled_background = *override.disabled_background;
    }
    if (override.disabled_foreground) {
        token.disabled_foreground = *override.disabled_foreground;
    }
    if (override.dot) {
        token.dot = *override.dot;
    }
    if (override.dot_disabled) {
        token.dot_disabled = *override.dot_disabled;
    }
    if (override.checked_background) {
        token.checked_background = *override.checked_background;
    }
    if (override.label) {
        token.label = *override.label;
    }
    if (override.focus) {
        token.focus = *override.focus;
    }
    if (override.button_background) {
        token.button_background = *override.button_background;
    }
    if (override.button_checked_background) {
        token.button_checked_background = *override.button_checked_background;
    }
    if (override.button_color) {
        token.button_color = *override.button_color;
    }
    if (override.button_checked_background_disabled) {
        token.button_checked_background_disabled = *override.button_checked_background_disabled;
    }
    if (override.button_checked_color_disabled) {
        token.button_checked_color_disabled = *override.button_checked_color_disabled;
    }
    if (override.button_solid_checked_color) {
        token.button_solid_checked_color = *override.button_solid_checked_color;
    }
    if (override.button_solid_checked_background) {
        token.button_solid_checked_background = *override.button_solid_checked_background;
    }
    if (override.button_solid_checked_hover_background) {
        token.button_solid_checked_hover_background = *override.button_solid_checked_hover_background;
    }
    if (override.button_solid_checked_active_background) {
        token.button_solid_checked_active_background = *override.button_solid_checked_active_background;
    }
}

SliderThemeToken derive_slider(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias,
                               std::span<const ThemeAlgorithm> algorithms) {
    const bool dark = detail::uses_dark_palette(algorithms);
    const auto with_alpha = [](Color value, float alpha) {
        return Color(value.red(), value.green(), value.blue(), alpha);
    };
    const auto border_hover = is_default_primary(seed.color_primary)
                                  ? (dark ? Color::rgba8(21, 65, 126) : Color::rgba8(105, 177, 255))
                                  : (dark ? mix(map.color_primary_border, map.color_primary, 0.25F)
                                          : palette_variant(seed.color_primary, 2, true));
    const auto disabled =
        mix(alias.color_background_container, alias.color_text_disabled, alias.color_text_disabled.alpha());
    return {{4, map.control_height_large / 4, map.control_height_small / 2, seed.line_width + 1, seed.line_width + 1.5F,
             8, seed.line_width + 1, map.size_xs, map.font_size, map.font_size * map.line_height},
            {with_alpha(map.color_text_base, dark ? 0.08F : 0.04F),
             with_alpha(map.color_text_base, dark ? 0.12F : 0.06F), map.color_primary_border, border_hover,
             alias.color_background_container_disabled, map.color_primary_border, map.color_primary,
             with_alpha(map.color_primary, 0.2F), Color(disabled.red(), disabled.green(), disabled.blue(), 1),
             alias.color_background_elevated, alias.color_border_secondary, map.color_primary_border,
             alias.color_background_elevated, alias.color_text_secondary, alias.color_text, alias.color_text_disabled}};
}

TooltipThemeToken derive_tooltip(const AntDesignDefaultSeed& seed, const ThemeMapToken& map,
                                 const ThemeAliasToken& alias, std::span<const ThemeAlgorithm> algorithms) {
    const bool dark = detail::uses_dark_palette(algorithms);
    if (seed.z_index_popup_base > std::numeric_limits<std::int32_t>::max() - 70) {
        throw std::invalid_argument("Tooltip z-index exceeds the supported integer range");
    }
    TooltipThemeToken result;
    result.background = dark ? Color::rgba8(66, 66, 66) : Color(0, 0, 0, 0.85F);
    result.text = Color::rgba8(255, 255, 255);
    result.padding_inline = map.size_xs;
    result.padding_block = map.size_small / 2;
    result.min_height = map.control_height;
    result.border_radius = map.border_radius;
    result.arrow_size = seed.size_popup_arrow / 2;
    result.gap = seed.size_unit;
    result.font_size = map.font_size;
    result.line_height = map.font_size * map.line_height;
    result.shadow = alias.box_shadow_secondary;
    result.z_index_popup = seed.z_index_popup_base + 70;
    return result;
}

ModalThemeToken derive_modal(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias,
                             std::span<const ThemeAlgorithm> algorithms) {
    const bool dark = detail::uses_dark_palette(algorithms);
    ModalThemeToken token;
    token.colors = {
        alias.color_background_elevated,
        Color(0, 0, 0, 0),
        Color(0, 0, 0, 0),
        alias.color_text,
        alias.color_text,
        Color(map.color_text_base.red(), map.color_text_base.green(), map.color_text_base.blue(), 0.45F),
        alias.color_text,
        Color(map.color_text_base.red(), map.color_text_base.green(), map.color_text_base.blue(), dark ? 0.12F : 0.06F),
        Color(0, 0, 0, 0.45F),
        alias.color_focus_outline};
    token.metrics = {map.size_large,
                     (map.size + map.size_large) / 2,
                     map.size_xs,
                     map.size_small,
                     map.size_xs,
                     map.border_radius_large,
                     map.control_height,
                     map.font_size_large,
                     map.size_small,
                     map.size,
                     100};
    token.typography = {seed.font_family,
                        map.font_size,
                        map.font_size * map.line_height,
                        map.font_size_large,
                        map.font_size_large * map.line_height_large,
                        400,
                        600};
    token.effects = {alias.line_width_focus, alias.focus_outline_offset, map.border_radius_large, alias.box_shadow};
    token.z_index_popup = seed.z_index_popup_base;
    return token;
}

void apply_modal_override(ModalThemeToken& token, const ModalTokenOverride& o) {
    if (o.background) {
        token.colors.background = *o.background;
    }
    if (o.header_background) {
        token.colors.header_background = *o.header_background;
    }
    if (o.footer_background) {
        token.colors.footer_background = *o.footer_background;
    }
    if (o.title) {
        token.colors.title = *o.title;
    }
    if (o.text) {
        token.colors.text = *o.text;
    }
    if (o.close) {
        token.colors.close = *o.close;
    }
    if (o.close_hover) {
        token.colors.close_hover = *o.close_hover;
    }
    if (o.close_hover_background) {
        token.colors.close_hover_background = *o.close_hover_background;
    }
    if (o.mask) {
        token.colors.mask = *o.mask;
    }
    if (o.focus_outline) {
        token.colors.focus_outline = *o.focus_outline;
    }
    token.metrics.padding_inline =
        fixed_length(o.padding_inline, token.metrics.padding_inline, "Modal padding_inline must be non-negative");
    token.metrics.padding_block =
        fixed_length(o.padding_block, token.metrics.padding_block, "Modal padding_block must be non-negative");
    token.metrics.header_gap =
        fixed_length(o.header_gap, token.metrics.header_gap, "Modal header_gap must be non-negative");
    token.metrics.footer_gap =
        fixed_length(o.footer_gap, token.metrics.footer_gap, "Modal footer_gap must be non-negative");
    token.metrics.button_gap =
        fixed_length(o.button_gap, token.metrics.button_gap, "Modal button_gap must be non-negative");
    token.metrics.border_radius =
        fixed_length(o.border_radius, token.metrics.border_radius, "Modal border_radius must be non-negative");
    token.metrics.close_size =
        fixed_length(o.close_size, token.metrics.close_size, "Modal close_size must be positive", true);
    token.metrics.close_icon_size =
        fixed_length(o.close_icon_size, token.metrics.close_icon_size, "Modal close_icon_size must be positive", true);
    token.metrics.close_inset =
        fixed_length(o.close_inset, token.metrics.close_inset, "Modal close_inset must be non-negative");
    token.metrics.viewport_margin =
        fixed_length(o.viewport_margin, token.metrics.viewport_margin, "Modal viewport_margin must be non-negative");
    token.metrics.top_offset =
        fixed_length(o.top_offset, token.metrics.top_offset, "Modal top_offset must be non-negative");
    token.typography.font_size =
        fixed_length(o.font_size, token.typography.font_size, "Modal font_size must be positive", true);
    token.typography.line_height =
        fixed_length(o.line_height, token.typography.line_height, "Modal line_height must be positive", true);
    token.typography.title_font_size = fixed_length(o.title_font_size, token.typography.title_font_size,
                                                    "Modal title_font_size must be positive", true);
    token.typography.title_line_height = fixed_length(o.title_line_height, token.typography.title_line_height,
                                                      "Modal title_line_height must be positive", true);
    token.effects.focus_width =
        fixed_length(o.focus_width, token.effects.focus_width, "Modal focus_width must be non-negative");
    token.effects.focus_offset =
        fixed_length(o.focus_offset, token.effects.focus_offset, "Modal focus_offset must be non-negative");
    token.effects.focus_radius =
        fixed_length(o.focus_radius, token.effects.focus_radius, "Modal focus_radius must be non-negative");
    token.effects.mask_blur_sigma = fixed_length(o.mask_blur_sigma, token.effects.mask_blur_sigma,
                                                 "Modal mask_blur_sigma must be finite and non-negative");
    if (o.font_family) {
        token.typography.font_family = *o.font_family;
    }
    for (const auto& [value, target] : {std::pair{o.font_weight, &token.typography.font_weight},
                                        std::pair{o.title_font_weight, &token.typography.title_font_weight}}) {
        if (value) {
            if (*value < 100 || *value > 1000) {
                throw std::invalid_argument("Modal font weight must be in [100, 1000]");
            }
            *target = *value;
        }
    }
    if (o.shadow) {
        token.effects.shadow = *o.shadow;
    }
    if (o.z_index_popup) {
        if (*o.z_index_popup < 0) {
            throw std::invalid_argument("Modal z-index must be non-negative");
        }
        token.z_index_popup = *o.z_index_popup;
    }
    float combined{};
    for (float value : token.metrics.values()) {
        combined += value * 2;
    }
    for (float value : token.typography.values()) {
        combined += value * 2;
    }
    for (float value : token.effects.values()) {
        combined += value * 2;
    }
    if (!std::isfinite(combined)) {
        throw std::invalid_argument("Modal combined extents must be finite");
    }
}

DrawerThemeToken derive_drawer(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias,
                               std::span<const ThemeAlgorithm> algorithms) {
    const auto panel = derive_modal(seed, map, alias, algorithms);
    DrawerThemeToken token;
    token.colors = panel.colors;
    token.border = alias.color_split;
    token.metrics = {map.size_large,
                     map.size_large,
                     map.size_large,
                     map.size,
                     map.size,
                     map.size_xs,
                     map.font_size_large + map.size_xs,
                     map.font_size_large,
                     map.size_xs,
                     seed.line_width};
    token.typography = panel.typography;
    token.effects = panel.effects;
    token.effects.focus_radius = 0;
    token.z_index_popup = seed.z_index_popup_base;
    return token;
}

void apply_drawer_override(DrawerThemeToken& token, const DrawerTokenOverride& o) {
    ModalThemeToken panel;
    panel.colors = token.colors;
    panel.typography = token.typography;
    panel.effects = token.effects;
    panel.z_index_popup = token.z_index_popup;
    ModalTokenOverride common;
    common.background = o.background;
    common.header_background = o.header_background;
    common.footer_background = o.footer_background;
    common.title = o.title;
    common.text = o.text;
    common.close = o.close;
    common.close_hover = o.close_hover;
    common.close_hover_background = o.close_hover_background;
    common.mask = o.mask;
    common.focus_outline = o.focus_outline;
    common.font_size = o.font_size;
    common.line_height = o.line_height;
    common.title_font_size = o.title_font_size;
    common.title_line_height = o.title_line_height;
    common.focus_width = o.focus_width;
    common.focus_offset = o.focus_offset;
    common.font_family = o.font_family;
    common.font_weight = o.font_weight;
    common.title_font_weight = o.title_font_weight;
    common.shadow = o.shadow;
    common.z_index_popup = o.z_index_popup;
    apply_modal_override(panel, common);
    token.colors = panel.colors;
    token.typography = panel.typography;
    token.effects = panel.effects;
    token.z_index_popup = panel.z_index_popup;
    if (o.border) {
        token.border = *o.border;
    }
    token.metrics.padding_inline =
        fixed_length(o.padding_inline, token.metrics.padding_inline, "Drawer padding_inline must be non-negative");
    token.metrics.padding_block =
        fixed_length(o.padding_block, token.metrics.padding_block, "Drawer padding_block must be non-negative");
    token.metrics.header_padding_inline = fixed_length(o.header_padding_inline, token.metrics.header_padding_inline,
                                                       "Drawer header_padding_inline must be non-negative");
    token.metrics.header_padding_block = fixed_length(o.header_padding_block, token.metrics.header_padding_block,
                                                      "Drawer header_padding_block must be non-negative");
    token.metrics.footer_padding_inline = fixed_length(o.footer_padding_inline, token.metrics.footer_padding_inline,
                                                       "Drawer footer_padding_inline must be non-negative");
    token.metrics.footer_padding_block = fixed_length(o.footer_padding_block, token.metrics.footer_padding_block,
                                                      "Drawer footer_padding_block must be non-negative");
    token.metrics.close_size =
        fixed_length(o.close_size, token.metrics.close_size, "Drawer close_size must be positive", true);
    token.metrics.close_icon_size =
        fixed_length(o.close_icon_size, token.metrics.close_icon_size, "Drawer close_icon_size must be positive", true);
    token.metrics.close_gap =
        fixed_length(o.close_gap, token.metrics.close_gap, "Drawer close_gap must be non-negative");
    token.metrics.border_width =
        fixed_length(o.border_width, token.metrics.border_width, "Drawer border_width must be non-negative");
    float combined{};
    for (float value : token.metrics.values()) {
        combined += value * 2;
    }
    for (float value : token.typography.values()) {
        combined += value * 2;
    }
    if (!std::isfinite(combined)) {
        throw std::invalid_argument("Drawer combined extents must be finite");
    }
}

TabsThemeToken derive_tabs(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias,
                           std::span<const ThemeAlgorithm> algorithms) {
    TabsThemeToken token;
    const bool dark = detail::uses_dark_palette(algorithms);
    token.colors = {
        alias.color_text,
        map.color_primary,
        map.color_primary_hover,
        map.color_primary_active,
        alias.color_text_disabled,
        alias.color_border_secondary,
        map.color_primary,
        Color(map.color_text_base.red(), map.color_text_base.green(), map.color_text_base.blue(), dark ? 0.04F : 0.02F),
        alias.color_background_container,
        alias.color_border_secondary,
        alias.color_focus_outline};
    token.metrics = {map.size_xs,
                     map.size_small,
                     map.size,
                     map.control_height,
                     map.control_height_large,
                     map.control_height_large + map.size_xs,
                     map.size_xs,
                     map.size,
                     map.size,
                     32,
                     seed.size_unit / 2,
                     map.size,
                     seed.line_width * 2,
                     seed.line_width,
                     map.border_radius_large,
                     map.size_large,
                     seed.size_unit};
    token.typography = {seed.font_family,
                        map.font_size,
                        map.font_size,
                        map.font_size_large,
                        map.font_size * map.line_height,
                        map.font_size * map.line_height,
                        map.font_size_large * map.line_height_large,
                        400};
    token.effects = {alias.line_width_focus, alias.focus_outline_offset, map.border_radius_small};
    return token;
}

void apply_tabs_override(TabsThemeToken& token, const TabsTokenOverride& o) {
    if (o.item) {
        token.colors.item = *o.item;
    }
    if (o.item_selected) {
        token.colors.item_selected = *o.item_selected;
    }
    if (o.item_hover) {
        token.colors.item_hover = *o.item_hover;
    }
    if (o.item_active) {
        token.colors.item_active = *o.item_active;
    }
    if (o.item_disabled) {
        token.colors.item_disabled = *o.item_disabled;
    }
    if (o.rail) {
        token.colors.rail = *o.rail;
    }
    if (o.indicator) {
        token.colors.indicator = *o.indicator;
    }
    if (o.card_background) {
        token.colors.card_background = *o.card_background;
    }
    if (o.card_selected_background) {
        token.colors.card_selected_background = *o.card_selected_background;
    }
    if (o.card_border) {
        token.colors.card_border = *o.card_border;
    }
    if (o.focus_outline) {
        token.colors.focus_outline = *o.focus_outline;
    }
    token.metrics.line_padding_small = fixed_length(o.line_padding_small, token.metrics.line_padding_small,
                                                    "Tabs line_padding_small must be non-negative");
    token.metrics.line_padding =
        fixed_length(o.line_padding, token.metrics.line_padding, "Tabs line_padding must be non-negative");
    token.metrics.line_padding_large = fixed_length(o.line_padding_large, token.metrics.line_padding_large,
                                                    "Tabs line_padding_large must be non-negative");
    token.metrics.card_height_small = fixed_length(o.card_height_small, token.metrics.card_height_small,
                                                   "Tabs card_height_small must be positive", true);
    token.metrics.card_height =
        fixed_length(o.card_height, token.metrics.card_height, "Tabs card_height must be positive", true);
    token.metrics.card_height_large = fixed_length(o.card_height_large, token.metrics.card_height_large,
                                                   "Tabs card_height_large must be positive", true);
    token.metrics.card_padding_small = fixed_length(o.card_padding_small, token.metrics.card_padding_small,
                                                    "Tabs card_padding_small must be non-negative");
    token.metrics.card_padding =
        fixed_length(o.card_padding, token.metrics.card_padding, "Tabs card_padding must be non-negative");
    token.metrics.card_padding_large = fixed_length(o.card_padding_large, token.metrics.card_padding_large,
                                                    "Tabs card_padding_large must be non-negative");
    token.metrics.horizontal_gutter = fixed_length(o.horizontal_gutter, token.metrics.horizontal_gutter,
                                                   "Tabs horizontal_gutter must be non-negative");
    token.metrics.card_gutter =
        fixed_length(o.card_gutter, token.metrics.card_gutter, "Tabs card_gutter must be non-negative");
    token.metrics.body_gap = fixed_length(o.body_gap, token.metrics.body_gap, "Tabs body_gap must be non-negative");
    token.metrics.indicator_width =
        fixed_length(o.indicator_width, token.metrics.indicator_width, "Tabs indicator_width must be non-negative");
    token.metrics.border_width =
        fixed_length(o.border_width, token.metrics.border_width, "Tabs border_width must be non-negative");
    token.metrics.border_radius =
        fixed_length(o.border_radius, token.metrics.border_radius, "Tabs border_radius must be non-negative");
    token.metrics.scroll_button_width = fixed_length(o.scroll_button_width, token.metrics.scroll_button_width,
                                                     "Tabs scroll_button_width must be positive", true);
    token.metrics.focus_inset =
        fixed_length(o.focus_inset, token.metrics.focus_inset, "Tabs focus_inset must be non-negative");
    token.typography.font_size_small = fixed_length(o.font_size_small, token.typography.font_size_small,
                                                    "Tabs font_size_small must be positive", true);
    token.typography.font_size =
        fixed_length(o.font_size, token.typography.font_size, "Tabs font_size must be positive", true);
    token.typography.font_size_large = fixed_length(o.font_size_large, token.typography.font_size_large,
                                                    "Tabs font_size_large must be positive", true);
    token.typography.line_height_small = fixed_length(o.line_height_small, token.typography.line_height_small,
                                                      "Tabs line_height_small must be positive", true);
    token.typography.line_height =
        fixed_length(o.line_height, token.typography.line_height, "Tabs line_height must be positive", true);
    token.typography.line_height_large = fixed_length(o.line_height_large, token.typography.line_height_large,
                                                      "Tabs line_height_large must be positive", true);
    token.effects.focus_width =
        fixed_length(o.focus_width, token.effects.focus_width, "Tabs focus_width must be non-negative");
    token.effects.focus_offset =
        fixed_length(o.focus_offset, token.effects.focus_offset, "Tabs focus_offset must be non-negative");
    token.effects.focus_radius =
        fixed_length(o.focus_radius, token.effects.focus_radius, "Tabs focus_radius must be non-negative");
    if (o.font_family) {
        token.typography.font_family = *o.font_family;
    }
    if (o.font_weight) {
        if (*o.font_weight < 100 || *o.font_weight > 1000) {
            throw std::invalid_argument("Tabs font weight must be in [100, 1000]");
        }
        token.typography.font_weight = *o.font_weight;
    }
    float combined = 0;
    for (const auto value : token.metrics.values()) {
        combined += value * 2;
    }
    for (const auto value : token.typography.values()) {
        combined += value * 2;
    }
    for (const auto value : token.effects.values()) {
        combined += value * 2;
    }
    if (!std::isfinite(combined)) {
        throw std::invalid_argument("Tabs combined extents must be finite");
    }
}

EmptyThemeToken derive_empty(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias) {
    EmptyThemeToken token;
    token.colors = {alias.color_text_secondary,
                    Color{alias.color_text_disabled.red(), alias.color_text_disabled.green(),
                          alias.color_text_disabled.blue(), alias.color_text_disabled.alpha() * seed.opacity_image},
                    alias.color_text};
    token.colors.illustration_shadow = mix(alias.color_background_container, map.color_text_base, .06F);
    token.colors.illustration_border = mix(alias.color_background_container, map.color_text_base, .25F);
    token.colors.illustration_panel = mix(alias.color_background_container, map.color_text_base, .04F);
    token.colors.illustration_detail = mix(alias.color_background_container, map.color_text_base, .15F);
    token.colors.illustration_icon = alias.color_background_container;
    token.colors.illustration_content = mix(alias.color_background_container, map.color_text_base, .02F);
    token.metrics.padding_inline = map.size_xs;
    token.metrics.compact_padding_block = map.size_xs;
    token.metrics.image_size = map.control_height_large * 2.5F;
    token.metrics.compact_image_size = map.control_height_large;
    token.metrics.image_gap = map.size_xs;
    token.metrics.extra_gap = map.size;
    token.metrics.action_gap = map.size_xs;
    token.metrics.font_size = map.font_size;
    token.metrics.line_height = map.font_size + 8;
    token.metrics.font_family = seed.font_family;
    return token;
}

ResultThemeToken derive_result(const AntDesignDefaultSeed& seed, const ThemeMapToken& map,
                               const ThemeAliasToken& alias) {
    ResultThemeToken token;
    token.colors = {alias.color_text,  alias.color_text_secondary,
                    alias.color_text,  mix(alias.color_background_container, map.color_text_base, 0.02F),
                    alias.color_text,  map.color_info,
                    map.color_success, map.color_warning,
                    map.color_error};
    auto& m = token.metrics;
    m.padding_inline = map.size * 2;
    m.padding_block = map.size * 3;
    m.title_font_size = std::round(map.font_size * 24 / 14);
    m.title_line_height = m.title_font_size + 8;
    m.icon_size = m.title_font_size * 3;
    m.icon_gap = map.size * 1.5F;
    m.title_gap = map.size_xs;
    m.extra_gap = map.size * 1.5F;
    m.content_gap = map.size * 1.5F;
    m.content_padding_inline = map.size * 2.5F;
    m.content_padding_block = map.size * 1.5F;
    m.action_gap = map.size_xs;
    m.font_size = map.font_size;
    m.line_height = map.font_size + 8;
    m.font_family = seed.font_family;
    return token;
}

void apply_empty_override(EmptyThemeToken& token, const EmptyTokenOverride& o) {
    if (o.illustration_shadow) {
        token.colors.illustration_shadow = *o.illustration_shadow;
    }
    if (o.illustration_border) {
        token.colors.illustration_border = *o.illustration_border;
    }
    if (o.illustration_panel) {
        token.colors.illustration_panel = *o.illustration_panel;
    }
    if (o.illustration_detail) {
        token.colors.illustration_detail = *o.illustration_detail;
    }
    if (o.illustration_icon) {
        token.colors.illustration_icon = *o.illustration_icon;
    }
    if (o.illustration_content) {
        token.colors.illustration_content = *o.illustration_content;
    }
    if (o.description) {
        token.colors.description = *o.description;
    }
    if (o.image) {
        token.colors.image = *o.image;
    }
    if (o.extra) {
        token.colors.extra = *o.extra;
    }
    token.metrics.padding_inline =
        fixed_length(o.padding_inline, token.metrics.padding_inline, "Empty padding_inline must be non-negative");
    token.metrics.padding_block =
        fixed_length(o.padding_block, token.metrics.padding_block, "Empty padding_block must be non-negative");
    token.metrics.compact_padding_block = fixed_length(o.compact_padding_block, token.metrics.compact_padding_block,
                                                       "Empty compact_padding_block must be non-negative");
    token.metrics.image_size =
        fixed_length(o.image_size, token.metrics.image_size, "Empty image_size must be non-negative");
    token.metrics.compact_image_size = fixed_length(o.compact_image_size, token.metrics.compact_image_size,
                                                    "Empty compact_image_size must be non-negative");
    token.metrics.image_gap =
        fixed_length(o.image_gap, token.metrics.image_gap, "Empty image_gap must be non-negative");
    token.metrics.extra_gap =
        fixed_length(o.extra_gap, token.metrics.extra_gap, "Empty extra_gap must be non-negative");
    token.metrics.action_gap =
        fixed_length(o.action_gap, token.metrics.action_gap, "Empty action_gap must be non-negative");
    token.metrics.decoration_padding = fixed_length(o.decoration_padding, token.metrics.decoration_padding,
                                                    "Empty decoration_padding must be non-negative");
    token.metrics.font_size =
        fixed_length(o.font_size, token.metrics.font_size, "Empty font_size must be positive", true);
    if (token.metrics.font_size < 0.5F) {
        throw std::invalid_argument("Empty font_size must round to at least one logical pixel (>= 0.5)");
    }
    token.metrics.line_height =
        fixed_length(o.line_height, token.metrics.line_height, "Empty line_height must be positive", true);
    float extent = 0;
    for (float value : token.metrics.values()) {
        extent += value * 4;
    }
    if (!std::isfinite(extent)) {
        throw std::invalid_argument("Empty combined extents must be finite");
    }
}

void apply_result_override(ResultThemeToken& token, const ResultTokenOverride& o) {
    if (o.title) {
        token.colors.title = *o.title;
    }
    if (o.subtitle) {
        token.colors.subtitle = *o.subtitle;
    }
    if (o.content) {
        token.colors.content = *o.content;
    }
    if (o.content_background) {
        token.colors.content_background = *o.content_background;
    }
    if (o.extra) {
        token.colors.extra = *o.extra;
    }
    if (o.info) {
        token.colors.info = *o.info;
    }
    if (o.success) {
        token.colors.success = *o.success;
    }
    if (o.warning) {
        token.colors.warning = *o.warning;
    }
    if (o.error) {
        token.colors.error = *o.error;
    }
    token.metrics.padding_inline =
        fixed_length(o.padding_inline, token.metrics.padding_inline, "Result padding_inline must be non-negative");
    token.metrics.padding_block =
        fixed_length(o.padding_block, token.metrics.padding_block, "Result padding_block must be non-negative");
    token.metrics.icon_size =
        fixed_length(o.icon_size, token.metrics.icon_size, "Result icon_size must be non-negative");
    token.metrics.icon_gap = fixed_length(o.icon_gap, token.metrics.icon_gap, "Result icon_gap must be non-negative");
    token.metrics.title_gap =
        fixed_length(o.title_gap, token.metrics.title_gap, "Result title_gap must be non-negative");
    token.metrics.extra_gap =
        fixed_length(o.extra_gap, token.metrics.extra_gap, "Result extra_gap must be non-negative");
    token.metrics.content_gap =
        fixed_length(o.content_gap, token.metrics.content_gap, "Result content_gap must be non-negative");
    token.metrics.content_padding_inline = fixed_length(o.content_padding_inline, token.metrics.content_padding_inline,
                                                        "Result content_padding_inline must be non-negative");
    token.metrics.content_padding_block = fixed_length(o.content_padding_block, token.metrics.content_padding_block,
                                                       "Result content_padding_block must be non-negative");
    token.metrics.action_gap =
        fixed_length(o.action_gap, token.metrics.action_gap, "Result action_gap must be non-negative");
    token.metrics.decoration_padding = fixed_length(o.decoration_padding, token.metrics.decoration_padding,
                                                    "Result decoration_padding must be non-negative");
    token.metrics.title_font_size =
        fixed_length(o.title_font_size, token.metrics.title_font_size, "Result title_font_size must be positive", true);
    token.metrics.title_line_height = fixed_length(o.title_line_height, token.metrics.title_line_height,
                                                   "Result title_line_height must be positive", true);
    token.metrics.font_size =
        fixed_length(o.font_size, token.metrics.font_size, "Result font_size must be positive", true);
    if (token.metrics.title_font_size < 0.5F || token.metrics.font_size < 0.5F) {
        throw std::invalid_argument("Result font sizes must round to at least one logical pixel (>= 0.5)");
    }
    token.metrics.line_height =
        fixed_length(o.line_height, token.metrics.line_height, "Result line_height must be positive", true);
    float extent = 0;
    for (float value : token.metrics.values()) {
        extent += value * 4;
    }
    if (!std::isfinite(extent)) {
        throw std::invalid_argument("Result combined extents must be finite");
    }
}

CollapseThemeToken derive_collapse(const AntDesignDefaultSeed& seed, const ThemeMapToken& map,
                                   const ThemeAliasToken& alias, std::span<const ThemeAlgorithm> algorithms) {
    CollapseThemeToken t;
    t.colors = {Color(map.color_text_base.red(), map.color_text_base.green(), map.color_text_base.blue(),
                      detail::uses_dark_palette(algorithms) ? 0.04F : 0.02F),
                alias.color_background_container,
                alias.color_text,
                alias.color_text,
                alias.color_text_disabled,
                alias.color_border,
                alias.color_focus_outline};
    t.metrics = {map.size_xs,
                 map.size_small,
                 map.size,
                 map.size_xs,
                 map.size,
                 map.size,
                 map.size_small,
                 map.size,
                 map.size_large,
                 map.size_small,
                 16,
                 map.size_large,
                 map.font_size_small,
                 map.size_small,
                 seed.line_width,
                 map.border_radius_large};
    t.typography = {seed.font_family,    400,
                    map.font_size,       map.font_size * map.line_height,
                    map.font_size_large, map.font_size_large * map.line_height_large};
    t.effects = {seed.focus_outline ? alias.line_width_focus : 0, alias.focus_outline_offset};
    return t;
}

void apply_collapse_override(CollapseThemeToken& t, const CollapseTokenOverride& o) {
    if (o.header_background) {
        t.colors.header_background = *o.header_background;
    }
    if (o.body_background) {
        t.colors.body_background = *o.body_background;
    }
    if (o.header_text) {
        t.colors.header_text = *o.header_text;
    }
    if (o.body_text) {
        t.colors.body_text = *o.body_text;
    }
    if (o.disabled_text) {
        t.colors.disabled_text = *o.disabled_text;
    }
    if (o.border) {
        t.colors.border = *o.border;
    }
    if (o.focus_outline) {
        t.colors.focus_outline = *o.focus_outline;
    }
    t.metrics.header_block_small = fixed_length(o.header_block_small, t.metrics.header_block_small,
                                                "Collapse header_block_small must be non-negative");
    t.metrics.header_block =
        fixed_length(o.header_block, t.metrics.header_block, "Collapse header_block must be non-negative");
    t.metrics.header_block_large = fixed_length(o.header_block_large, t.metrics.header_block_large,
                                                "Collapse header_block_large must be non-negative");
    t.metrics.header_start_small = fixed_length(o.header_start_small, t.metrics.header_start_small,
                                                "Collapse header_start_small must be non-negative");
    t.metrics.header_start =
        fixed_length(o.header_start, t.metrics.header_start, "Collapse header_start must be non-negative");
    t.metrics.header_start_large = fixed_length(o.header_start_large, t.metrics.header_start_large,
                                                "Collapse header_start_large must be non-negative");
    t.metrics.header_end_small =
        fixed_length(o.header_end_small, t.metrics.header_end_small, "Collapse header_end_small must be non-negative");
    t.metrics.header_end = fixed_length(o.header_end, t.metrics.header_end, "Collapse header_end must be non-negative");
    t.metrics.header_end_large =
        fixed_length(o.header_end_large, t.metrics.header_end_large, "Collapse header_end_large must be non-negative");
    t.metrics.body_padding_small = fixed_length(o.body_padding_small, t.metrics.body_padding_small,
                                                "Collapse body_padding_small must be non-negative");
    t.metrics.body_padding =
        fixed_length(o.body_padding, t.metrics.body_padding, "Collapse body_padding must be non-negative");
    t.metrics.body_padding_large = fixed_length(o.body_padding_large, t.metrics.body_padding_large,
                                                "Collapse body_padding_large must be non-negative");
    t.metrics.arrow_size =
        fixed_length(o.arrow_size, t.metrics.arrow_size, "Collapse arrow_size must be positive", true);
    t.metrics.header_gap = fixed_length(o.header_gap, t.metrics.header_gap, "Collapse header_gap must be non-negative");
    t.metrics.border_width =
        fixed_length(o.border_width, t.metrics.border_width, "Collapse border_width must be non-negative");
    t.metrics.border_radius =
        fixed_length(o.border_radius, t.metrics.border_radius, "Collapse border_radius must be non-negative");
    t.typography.font_size =
        fixed_length(o.font_size, t.typography.font_size, "Collapse font_size must be positive", true);
    t.typography.line_height =
        fixed_length(o.line_height, t.typography.line_height, "Collapse line_height must be positive", true);
    t.typography.header_font_size_large = fixed_length(o.header_font_size_large, t.typography.header_font_size_large,
                                                       "Collapse header_font_size_large must be positive", true);
    t.typography.header_line_height_large =
        fixed_length(o.header_line_height_large, t.typography.header_line_height_large,
                     "Collapse header_line_height_large must be positive", true);
    if (o.font_family) {
        if (*o.font_family != SystemFontFamily::ui_sans && *o.font_family != SystemFontFamily::ui_monospace) {
            throw std::invalid_argument("Collapse font_family is invalid");
        }
        t.typography.font_family = *o.font_family;
    }
    if (o.font_weight) {
        if (*o.font_weight < 100 || *o.font_weight > 1000) {
            throw std::invalid_argument("Collapse font_weight must be in [100, 1000]");
        }
        t.typography.font_weight = *o.font_weight;
    }
    t.effects.focus_width =
        fixed_length(o.focus_width, t.effects.focus_width, "Collapse focus_width must be non-negative");
    t.effects.focus_offset =
        fixed_length(o.focus_offset, t.effects.focus_offset, "Collapse focus_offset must be non-negative");
    float combined = 0;
    for (auto value : t.metrics.values()) {
        combined += value * 2;
    }
    for (auto value : t.typography.values()) {
        combined += value;
    }
    for (auto value : t.effects.values()) {
        combined += value * 2;
    }
    if (!std::isfinite(combined)) {
        throw std::invalid_argument("Collapse combined extents must be finite");
    }
}

CardThemeToken derive_card(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias) {
    CardThemeToken token;
    token.colors = {alias.color_background_container,
                    Color(0, 0, 0, 0),
                    alias.color_background_container,
                    alias.color_text,
                    alias.color_text,
                    alias.color_text,
                    alias.color_border_secondary,
                    alias.color_border_secondary,
                    Color(map.color_text_base.red(), map.color_text_base.green(), map.color_text_base.blue(), 0.06F)};
    token.colors.meta_description = alias.color_text_secondary;
    token.typography = {seed.font_family,
                        map.font_size,
                        map.font_size * map.line_height,
                        map.font_size_large,
                        map.font_size_large * map.line_height_large,
                        map.font_size,
                        map.font_size * map.line_height,
                        400,
                        600};
    token.metrics = {token.typography.header_line_height + map.size * 2,
                     token.typography.header_line_height_small + map.size_xs * 2,
                     map.size_large,
                     12,
                     map.size_large,
                     12,
                     map.size_small,
                     seed.line_width,
                     map.border_radius_large,
                     map.size,
                     map.size_small,
                     map.size};
    token.metrics.meta_gap = map.size_xs;
    token.metrics.meta_margin_block = seed.size_unit;
    token.effects = {alias.box_shadow_tertiary, ant_design_default_shadows().card};
    return token;
}

void apply_card_override(CardThemeToken& token, const CardTokenOverride& o) {
    if (o.background) {
        token.colors.background = *o.background;
    }
    if (o.header_background) {
        token.colors.header_background = *o.header_background;
    }
    if (o.actions_background) {
        token.colors.actions_background = *o.actions_background;
    }
    if (o.text) {
        token.colors.text = *o.text;
    }
    if (o.header_text) {
        token.colors.header_text = *o.header_text;
    }
    if (o.extra) {
        token.colors.extra = *o.extra;
    }
    if (o.border) {
        token.colors.border = *o.border;
    }
    if (o.separator) {
        token.colors.separator = *o.separator;
    }
    if (o.placeholder) {
        token.colors.placeholder = *o.placeholder;
    }
    token.metrics.header_height =
        fixed_length(o.header_height, token.metrics.header_height, "Card header_height must be non-negative");
    token.metrics.header_height_small = fixed_length(o.header_height_small, token.metrics.header_height_small,
                                                     "Card header_height_small must be non-negative");
    token.metrics.body_padding =
        fixed_length(o.body_padding, token.metrics.body_padding, "Card body_padding must be non-negative");
    token.metrics.body_padding_small = fixed_length(o.body_padding_small, token.metrics.body_padding_small,
                                                    "Card body_padding_small must be non-negative");
    token.metrics.header_padding =
        fixed_length(o.header_padding, token.metrics.header_padding, "Card header_padding must be non-negative");
    token.metrics.header_padding_small = fixed_length(o.header_padding_small, token.metrics.header_padding_small,
                                                      "Card header_padding_small must be non-negative");
    token.metrics.actions_padding =
        fixed_length(o.actions_padding, token.metrics.actions_padding, "Card actions_padding must be non-negative");
    token.metrics.border_width =
        fixed_length(o.border_width, token.metrics.border_width, "Card border_width must be non-negative");
    token.metrics.border_radius =
        fixed_length(o.border_radius, token.metrics.border_radius, "Card border_radius must be non-negative");
    token.metrics.loading_line_height = fixed_length(o.loading_line_height, token.metrics.loading_line_height,
                                                     "Card loading_line_height must be non-negative");
    token.metrics.loading_gap =
        fixed_length(o.loading_gap, token.metrics.loading_gap, "Card loading_gap must be non-negative");
    token.metrics.header_gap =
        fixed_length(o.header_gap, token.metrics.header_gap, "Card header_gap must be non-negative");
    token.metrics.meta_gap = fixed_length(o.meta_gap, token.metrics.meta_gap, "Card meta_gap must be non-negative");
    token.metrics.meta_margin_block =
        fixed_length(o.meta_margin_block, token.metrics.meta_margin_block, "Card meta margin must be non-negative");
    if (o.meta_description) {
        token.colors.meta_description = *o.meta_description;
    }
    if (o.font_family) {
        token.typography.font_family = *o.font_family;
    }
    token.typography.font_size =
        fixed_length(o.font_size, token.typography.font_size, "Card font_size must be positive", true);
    token.typography.line_height =
        fixed_length(o.line_height, token.typography.line_height, "Card line_height must be positive", true);
    token.typography.header_font_size = fixed_length(o.header_font_size, token.typography.header_font_size,
                                                     "Card header_font_size must be positive", true);
    token.typography.header_line_height = fixed_length(o.header_line_height, token.typography.header_line_height,
                                                       "Card header_line_height must be positive", true);
    token.typography.header_font_size_small =
        fixed_length(o.header_font_size_small, token.typography.header_font_size_small,
                     "Card header_font_size_small must be positive", true);
    token.typography.header_line_height_small =
        fixed_length(o.header_line_height_small, token.typography.header_line_height_small,
                     "Card header_line_height_small must be positive", true);
    if (o.font_weight) {
        if (*o.font_weight < 100 || *o.font_weight > 1000) {
            throw std::invalid_argument("Card font_weight must be in [100, 1000]");
        }
        token.typography.font_weight = *o.font_weight;
    }
    if (o.header_font_weight) {
        if (*o.header_font_weight < 100 || *o.header_font_weight > 1000) {
            throw std::invalid_argument("Card header_font_weight must be in [100, 1000]");
        }
        token.typography.header_font_weight = *o.header_font_weight;
    }
    if (o.shadow) {
        token.effects.shadow = *o.shadow;
    }
    if (o.hover_shadow) {
        token.effects.hover_shadow = *o.hover_shadow;
    }
    float combined = 0;
    for (const auto value : token.metrics.values()) {
        combined += value * 2;
    }
    if (!std::isfinite(combined)) {
        throw std::invalid_argument("Card combined visual extents must be finite");
    }
}

SelectThemeToken derive_select(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias,
                               std::span<const ThemeAlgorithm> algorithms) {
    const bool dark = detail::uses_dark_palette(algorithms);
    const auto fills = detail::neutral_fills(map.color_text_base, dark);
    if (seed.z_index_popup_base > std::numeric_limits<std::int32_t>::max() - 50) {
        throw std::invalid_argument("Select z-index exceeds the supported integer range");
    }
    const auto primary_palette = button_palette(seed.color_primary, dark, alias.color_background_container);
    SelectThemeToken token;
    token.colors = {alias.color_background_elevated,
                    alias.color_text,
                    alias.color_text_disabled,
                    alias.color_text,
                    primary_palette.light,
                    fills.tertiary,
                    alias.color_background_container,
                    Color::rgba8(0, 0, 0, 0),
                    map.color_primary_hover,
                    map.color_primary,
                    get_alpha_color(primary_palette.light, alias.color_background_container),
                    primary_palette.light_hover,
                    alias.color_background_container_disabled};
    token.typography = {seed.font_family, map.font_size, map.font_size * map.line_height, 400, 600};
    token.metrics = {map.control_height,
                     map.size_small,
                     std::max(0.0F, (map.control_height - token.typography.line_height) / 2),
                     std::max(0.0F, detail::size_xxs(seed)),
                     map.border_radius_large,
                     seed.size_unit,
                     map.border_radius_small};
    token.shadow = alias.box_shadow_secondary;
    token.z_index_popup = seed.z_index_popup_base + 50;
    return token;
}

MenuThemeToken derive_menu(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias,
                           std::span<const ThemeAlgorithm> algorithms) {
    const auto base = derive_select(seed, map, alias, algorithms);
    MenuThemeToken token;
    token.colors = {alias.color_background_container,
                    alias.color_text,
                    alias.color_text_disabled,
                    map.color_primary,
                    base.colors.option_selected_background,
                    base.colors.option_active_background,
                    map.color_error,
                    alias.color_border_secondary,
                    alias.color_text_secondary,
                    alias.color_focus_outline};
    token.metrics = {map.control_height_large,
                     map.size_xs / 2,
                     map.size,
                     map.size_large,
                     map.border_radius_large,
                     map.control_height,
                     map.size_xs + seed.line_width};
    token.typography = {seed.font_family, map.font_size, map.font_size * map.line_height, 400};
    return token;
}

void apply_menu_override(MenuThemeToken& token, const MenuTokenOverride& o) {
    const auto apply_colors = [&](MenuColorToken& colors) {
        if (o.background) {
            colors.background = *o.background;
        }
        if (o.text) {
            colors.text = *o.text;
        }
        if (o.disabled) {
            colors.disabled = *o.disabled;
        }
        if (o.selected) {
            colors.selected = *o.selected;
        }
        if (o.selected_background) {
            colors.selected_background = *o.selected_background;
        }
        if (o.hover_background) {
            colors.hover_background = *o.hover_background;
        }
        if (o.danger) {
            colors.danger = *o.danger;
        }
        if (o.divider) {
            colors.divider = *o.divider;
        }
        if (o.group) {
            colors.group = *o.group;
        }
        if (o.focus) {
            colors.focus = *o.focus;
        }
    };
    apply_colors(token.colors);
    apply_colors(token.light_colors);
    apply_colors(token.dark_colors);
    token.metrics.item_height =
        fixed_length(o.item_height, token.metrics.item_height, "Menu item_height is invalid", true);
    token.metrics.item_margin =
        fixed_length(o.item_margin, token.metrics.item_margin, "Menu item_margin is invalid", false);
    token.metrics.padding_inline =
        fixed_length(o.padding_inline, token.metrics.padding_inline, "Menu padding_inline is invalid", false);
    token.metrics.inline_indent =
        fixed_length(o.inline_indent, token.metrics.inline_indent, "Menu inline_indent is invalid", false);
    token.metrics.border_radius =
        fixed_length(o.border_radius, token.metrics.border_radius, "Menu border_radius is invalid", false);
    token.metrics.group_height =
        fixed_length(o.group_height, token.metrics.group_height, "Menu group_height is invalid", true);
    token.metrics.divider_height =
        fixed_length(o.divider_height, token.metrics.divider_height, "Menu divider_height is invalid", true);
    token.metrics.collapsed_width =
        fixed_length(o.collapsed_width, token.metrics.collapsed_width, "Menu collapsed width is invalid", true);
    token.metrics.collapsed_icon_size = fixed_length(o.collapsed_icon_size, token.metrics.collapsed_icon_size,
                                                     "Menu collapsed icon size is invalid", true);
    if (o.font_family) {
        token.typography.font_family = *o.font_family;
    }
    token.typography.font_size =
        fixed_length(o.font_size, token.typography.font_size, "Menu font size is invalid", true);
    token.typography.line_height =
        fixed_length(o.line_height, token.typography.line_height, "Menu line height is invalid", true);
    if (o.font_weight) {
        if (*o.font_weight < 100 || *o.font_weight > 1000) {
            throw std::invalid_argument("Menu font weight is invalid");
        }
        token.typography.font_weight = *o.font_weight;
    }
}

void apply_dropdown_override(DropdownThemeToken& token, const DropdownTokenOverride& o) {
    if (o.background) {
        token.background = *o.background;
    }
    token.metrics.padding = fixed_length(o.padding, token.metrics.padding, "Dropdown padding is invalid", false);
    token.metrics.item_height =
        fixed_length(o.item_height, token.metrics.item_height, "Dropdown item_height is invalid", true);
    token.metrics.min_width = fixed_length(o.min_width, token.metrics.min_width, "Dropdown min_width is invalid", true);
    token.metrics.max_height =
        fixed_length(o.max_height, token.metrics.max_height, "Dropdown max_height is invalid", true);
    token.metrics.gap = fixed_length(o.gap, token.metrics.gap, "Dropdown gap is invalid", false);
    token.metrics.border_radius =
        fixed_length(o.border_radius, token.metrics.border_radius, "Dropdown border_radius is invalid", false);
    token.metrics.arrow_size =
        fixed_length(o.arrow_size, token.metrics.arrow_size, "Dropdown arrow_size is invalid", false);
    if (o.shadow) {
        token.shadow = *o.shadow;
    }
    if (o.z_index_popup) {
        token.z_index_popup = *o.z_index_popup;
    }
}

void apply_select_override(SelectThemeToken& token, const SelectTokenOverride& o) {
    if (o.popup_background) {
        token.colors.popup_background = *o.popup_background;
    }
    if (o.option_color) {
        token.colors.option_color = *o.option_color;
    }
    if (o.option_disabled_color) {
        token.colors.option_disabled_color = *o.option_disabled_color;
    }
    if (o.option_selected_color) {
        token.colors.option_selected_color = *o.option_selected_color;
    }
    if (o.option_selected_background) {
        token.colors.option_selected_background = *o.option_selected_background;
        token.colors.option_active_selected_background = *o.option_selected_background;
    }
    if (o.option_active_selected_background) {
        token.colors.option_active_selected_background = *o.option_active_selected_background;
    }
    if (o.option_active_background) {
        token.colors.option_active_background = *o.option_active_background;
    }
    if (o.selector_background) {
        token.colors.selector_background = *o.selector_background;
    }
    if (o.clear_background) {
        token.colors.clear_background = *o.clear_background;
    }
    if (o.hover_border_color) {
        token.colors.hover_border_color = *o.hover_border_color;
    }
    if (o.active_border_color) {
        token.colors.active_border_color = *o.active_border_color;
    }
    if (o.active_outline_color) {
        token.colors.active_outline_color = *o.active_outline_color;
    }
    token.metrics.option_height =
        fixed_length(o.option_height, token.metrics.option_height, "Select option_height must be positive", true);
    token.metrics.option_padding_inline = fixed_length(o.option_padding_inline, token.metrics.option_padding_inline,
                                                       "Select option_padding_inline must be non-negative");
    token.metrics.option_padding_block = fixed_length(o.option_padding_block, token.metrics.option_padding_block,
                                                      "Select option_padding_block must be non-negative");
    token.metrics.popup_padding =
        fixed_length(o.popup_padding, token.metrics.popup_padding, "Select popup_padding must be non-negative");
    token.metrics.border_radius =
        fixed_length(o.border_radius, token.metrics.border_radius, "Select border_radius must be non-negative");
    const auto option_radius = o.border_radius ? token.metrics.border_radius : token.metrics.option_border_radius;
    token.metrics.option_border_radius =
        fixed_length(o.option_border_radius, option_radius, "Select option_border_radius must be non-negative");
    token.metrics.gap = fixed_length(o.gap, token.metrics.gap, "Select gap must be non-negative");
    if (o.selected_open_opacity) {
        const auto opacity = *o.selected_open_opacity;
        if (!std::isfinite(opacity) || opacity < 0 || opacity > 1) {
            throw std::invalid_argument("Select selected_open_opacity must be in [0, 1]");
        }
        token.metrics.selected_open_opacity = opacity;
    }
    if (o.font_family) {
        token.typography.font_family = *o.font_family;
    }
    token.typography.font_size =
        fixed_length(o.font_size, token.typography.font_size, "Select font size must be positive", true);
    token.typography.line_height =
        fixed_length(o.line_height, token.typography.line_height, "Select line height must be positive", true);
    const auto weight = [](std::optional<std::uint32_t> value, std::uint32_t fallback) {
        if (value && (*value < 100 || *value > 1000)) {
            throw std::invalid_argument("Select font weight must be in [100, 1000]");
        }
        return value.value_or(fallback);
    };
    token.typography.font_weight = weight(o.font_weight, token.typography.font_weight);
    token.typography.selected_font_weight = weight(o.selected_font_weight, token.typography.selected_font_weight);
    if (o.shadow) {
        token.shadow = *o.shadow;
    }
    if (o.z_index_popup) {
        token.z_index_popup = *o.z_index_popup;
    }
    if (!std::isfinite(token.metrics.option_height + token.metrics.option_padding_block * 2 +
                       token.metrics.popup_padding * 2 + token.typography.line_height + token.metrics.gap +
                       token.metrics.option_padding_inline * 2 + token.metrics.border_radius +
                       token.metrics.option_border_radius)) {
        throw std::invalid_argument("Select visual extents must be finite");
    }
}

PopconfirmThemeToken derive_popconfirm(const AntDesignDefaultSeed& seed, const ThemeMapToken& map,
                                       const ThemeAliasToken& alias) {
    if (seed.z_index_popup_base > std::numeric_limits<std::int32_t>::max() - 60) {
        throw std::invalid_argument("Popconfirm z-index exceeds the supported integer range");
    }
    PopconfirmThemeToken token;
    token.background = alias.color_background_elevated;
    token.title = alias.color_text;
    token.text = alias.color_text;
    token.warning = map.color_warning;
    token.border_radius = map.border_radius_large;
    token.message_gap = map.size_xs;
    token.description_gap = map.size_xs / 2;
    token.button_gap = map.size_xs;
    token.font_family = seed.font_family;
    token.font_size = map.font_size;
    token.line_height = map.font_size * map.line_height;
    token.shadow = alias.box_shadow_secondary;
    token.z_index_popup = seed.z_index_popup_base + 60;
    return token;
}

void apply_popconfirm_override(PopconfirmThemeToken& token, const PopconfirmTokenOverride& o) {
    if (o.background) {
        token.background = *o.background;
    }
    if (o.title) {
        token.title = *o.title;
    }
    if (o.text) {
        token.text = *o.text;
    }
    if (o.warning) {
        token.warning = *o.warning;
    }
    if (o.shadow) {
        token.shadow = *o.shadow;
    }
    if (o.font_family) {
        token.font_family = *o.font_family;
    }
    token.max_width = fixed_length(o.max_width, token.max_width, "Popconfirm max_width is invalid", true);
    token.padding = fixed_length(o.padding, token.padding, "Popconfirm padding is invalid");
    token.message_gap = fixed_length(o.message_gap, token.message_gap, "Popconfirm message_gap is invalid");
    token.description_gap =
        fixed_length(o.description_gap, token.description_gap, "Popconfirm description_gap is invalid");
    token.button_gap = fixed_length(o.button_gap, token.button_gap, "Popconfirm button_gap is invalid");
    token.border_radius = fixed_length(o.border_radius, token.border_radius, "Popconfirm border_radius is invalid");
    token.arrow_size = fixed_length(o.arrow_size, token.arrow_size, "Popconfirm arrow_size is invalid");
    token.gap = fixed_length(o.gap, token.gap, "Popconfirm gap is invalid");
    token.font_size = fixed_length(o.font_size, token.font_size, "Popconfirm font_size is invalid", true);
    token.line_height = fixed_length(o.line_height, token.line_height, "Popconfirm line_height is invalid", true);
    for (auto weight : {o.font_weight, o.title_font_weight}) {
        if (weight && (*weight < 100 || *weight > 1000)) {
            throw std::invalid_argument("Popconfirm font weight must be in [100, 1000]");
        }
    }
    token.font_weight = o.font_weight.value_or(token.font_weight);
    token.title_font_weight = o.title_font_weight.value_or(token.title_font_weight);
    if (o.z_index_popup) {
        if (*o.z_index_popup < 0) {
            throw std::invalid_argument("Popconfirm z-index must be non-negative");
        }
        token.z_index_popup = *o.z_index_popup;
    }
    float extent{};
    for (float value : token.metrics()) {
        extent += value * 2;
    }
    if (!std::isfinite(extent + token.font_size + token.line_height)) {
        throw std::invalid_argument("Popconfirm combined extents must be finite");
    }
}

void apply_tooltip_override(TooltipThemeToken& token, const TooltipTokenOverride& o) {
    if (o.background) {
        token.background = *o.background;
    }
    if (o.text) {
        token.text = *o.text;
    }
    token.max_width = fixed_length(o.max_width, token.max_width, "Tooltip max width must be positive", true);
    token.padding_inline = fixed_length(o.padding_inline, token.padding_inline, "Tooltip padding must be non-negative");
    token.padding_block = fixed_length(o.padding_block, token.padding_block, "Tooltip padding must be non-negative");
    token.min_height = fixed_length(o.min_height, token.min_height, "Tooltip min height must be non-negative");
    token.border_radius = fixed_length(o.border_radius, token.border_radius, "Tooltip radius must be non-negative");
    token.arrow_size = fixed_length(o.arrow_size, token.arrow_size, "Tooltip arrow size must be non-negative");
    token.gap = fixed_length(o.gap, token.gap, "Tooltip gap must be non-negative");
    if (o.shadow) {
        token.shadow = *o.shadow;
    }
    if (o.z_index_popup) {
        token.z_index_popup = *o.z_index_popup;
    }
    if (!std::isfinite(token.padding_inline * 2 + token.padding_block * 2 + token.arrow_size * 2 + token.gap)) {
        throw std::invalid_argument("Tooltip geometry must have a finite combined extent");
    }
}

void apply_slider_override(SliderThemeToken& token, const SliderTokenOverride& o) {
    auto& m = token.metrics;
    auto& c = token.colors;
    m.dot_size = fixed_length(o.dot_size, m.dot_size, "Slider dot size must be positive", true);
    m.dot_border_width = fixed_length(o.dot_border_width, m.dot_border_width, "Slider dot border must be non-negative");
    m.mark_gap = fixed_length(o.mark_gap, m.mark_gap, "Slider mark gap must be non-negative");
    m.mark_font_size = fixed_length(o.mark_font_size, m.mark_font_size, "Slider mark font size must be positive", true);
    m.mark_line_height =
        fixed_length(o.mark_line_height, m.mark_line_height, "Slider mark line height must be positive", true);
    if (o.dot_border) {
        c.dot_border = *o.dot_border;
    }
    if (o.dot_active_border) {
        c.dot_active_border = *o.dot_active_border;
    }
    if (o.dot_background) {
        c.dot_background = *o.dot_background;
    }
    if (o.mark_text) {
        c.mark_text = *o.mark_text;
    }
    if (o.mark_active_text) {
        c.mark_active_text = *o.mark_active_text;
    }
    if (o.mark_disabled_text) {
        c.mark_disabled_text = *o.mark_disabled_text;
    }
    m.rail_size = fixed_length(o.rail_size, m.rail_size, "Slider rail size must be positive", true);
    m.handle_size = fixed_length(o.handle_size, m.handle_size, "Slider handle size must be positive", true);
    m.handle_size_hover =
        fixed_length(o.handle_size_hover, m.handle_size_hover, "Slider hover handle size must be positive", true);
    m.handle_line_width =
        fixed_length(o.handle_line_width, m.handle_line_width, "Slider handle line width must be non-negative");
    m.handle_line_width_hover = fixed_length(o.handle_line_width_hover, m.handle_line_width_hover,
                                             "Slider hover line width must be non-negative");
    if (o.rail) {
        c.rail = *o.rail;
    }
    if (o.rail_hover) {
        c.rail_hover = *o.rail_hover;
    }
    if (o.track) {
        c.track = *o.track;
    }
    if (o.track_hover) {
        c.track_hover = *o.track_hover;
    }
    if (o.track_disabled) {
        c.track_disabled = *o.track_disabled;
    }
    if (o.handle) {
        c.handle = *o.handle;
    }
    if (o.handle_active) {
        c.handle_active = *o.handle_active;
    }
    if (o.handle_outline) {
        c.handle_outline = *o.handle_outline;
    }
    if (o.handle_disabled) {
        c.handle_disabled = *o.handle_disabled;
    }
    if (o.handle_background) {
        c.handle_background = *o.handle_background;
    }
    if (!std::isfinite(m.handle_size + 2 * m.handle_line_width) ||
        !std::isfinite(m.handle_size_hover + 2 * m.handle_line_width_hover) ||
        !std::isfinite(m.mark_gap + m.mark_line_height + std::max(32.0F, m.handle_size + 2 * m.handle_line_width)) ||
        !std::isfinite(m.mark_gap + m.mark_line_height + m.handle_size_hover + 2 * m.handle_line_width_hover)) {
        throw std::invalid_argument("Slider visual extents must be finite");
    }
}

void apply_switch_override(SwitchThemeToken& token, const SwitchTokenOverride& override) {
    token.inner_min_margin =
        fixed_length(override.inner_min_margin, token.inner_min_margin, "Switch innerMinMargin must be non-negative");
    token.inner_max_margin =
        fixed_length(override.inner_max_margin, token.inner_max_margin, "Switch innerMaxMargin must be non-negative");
    token.inner_min_margin_small = fixed_length(override.inner_min_margin_small, token.inner_min_margin_small,
                                                "Switch innerMinMarginSM must be non-negative");
    token.inner_max_margin_small = fixed_length(override.inner_max_margin_small, token.inner_max_margin_small,
                                                "Switch innerMaxMarginSM must be non-negative");
    token.wave_spread =
        fixed_length(override.wave_spread, token.wave_spread, "Switch wave spread must be non-negative");
    token.wave_width = fixed_length(override.wave_width, token.wave_width, "Switch wave width must be non-negative");
    if (!detail::finite(token.inner_min_margin + token.inner_max_margin) ||
        !detail::finite(token.inner_min_margin_small + token.inner_max_margin_small) ||
        !detail::finite(token.wave_spread + token.wave_width)) {
        throw std::invalid_argument("Switch visual extents must be finite");
    }
    if (override.handle_shadow) {
        token.handle_shadow = *override.handle_shadow;
    }
    if (override.wave_opacity) {
        if (!detail::finite(*override.wave_opacity) || *override.wave_opacity < 0 || *override.wave_opacity > 1) {
            throw std::invalid_argument("Switch wave opacity must be finite and in [0, 1]");
        }
        token.wave_opacity = *override.wave_opacity;
    }
    token.track_height =
        fixed_length(override.track_height, token.track_height, "Switch trackHeight must be positive", true);
    token.track_height_small = fixed_length(override.track_height_small, token.track_height_small,
                                            "Switch trackHeightSM must be positive", true);
    token.track_min_width =
        fixed_length(override.track_min_width, token.track_min_width, "Switch trackMinWidth must be positive", true);
    token.track_min_width_small = fixed_length(override.track_min_width_small, token.track_min_width_small,
                                               "Switch trackMinWidthSM must be positive", true);
    token.track_padding =
        fixed_length(override.track_padding, token.track_padding, "Switch trackPadding must be non-negative");
    token.handle_size =
        fixed_length(override.handle_size, token.handle_size, "Switch handleSize must be positive", true);
    token.handle_size_small =
        fixed_length(override.handle_size_small, token.handle_size_small, "Switch handleSizeSM must be positive", true);
    if (override.handle_background) {
        token.handle_background = *override.handle_background;
    }
    if (token.track_height < token.handle_size + token.track_padding * 2.0F ||
        token.track_height_small < token.handle_size_small + token.track_padding * 2.0F ||
        token.track_min_width < token.handle_size + token.track_padding * 2.0F ||
        token.track_min_width_small < token.handle_size_small + token.track_padding * 2.0F) {
        throw std::invalid_argument("Switch Component Token geometry does not fit its track");
    }
}

void apply_button_override(ButtonThemeToken& button, const ButtonTokenOverride& override) {
    button.content_line_height_small =
        fixed_length(override.content_line_height_small, button.content_line_height_small,
                     "Button small line height must be positive", true);
    button.content_line_height = fixed_length(override.content_line_height, button.content_line_height,
                                              "Button line height must be positive", true);
    button.content_line_height_large =
        fixed_length(override.content_line_height_large, button.content_line_height_large,
                     "Button large line height must be positive", true);
    if (override.disabled_background) {
        button.disabled_background = *override.disabled_background;
    }
    if (override.text_hover_background) {
        button.text_hover_background = *override.text_hover_background;
    }
    if (override.text_active_background) {
        button.text_active_background = *override.text_active_background;
    }
    if (override.text_hover_color) {
        button.text_hover_color = *override.text_hover_color;
    }
    if (override.text_active_color) {
        button.text_active_color = *override.text_active_color;
    }
    if (override.default_color) {
        button.default_color = *override.default_color;
    }
    if (override.default_background) {
        button.default_background = *override.default_background;
    }
    if (override.default_border_color) {
        button.default_border_color = *override.default_border_color;
    }
    if (override.text_color) {
        button.text_color = *override.text_color;
    }
    if (override.text_background) {
        button.text_background = *override.text_background;
    }
    if (override.primary_color) {
        button.primary_color = *override.primary_color;
    }
    if (override.primary_background) {
        button.primary_background = *override.primary_background;
    }
    if (override.danger_background) {
        button.danger_background = *override.danger_background;
    }
    button.padding_inline = fixed_length(override.padding_inline, button.padding_inline,
                                         "Button padding must be a non-negative fixed logical length");
    button.padding_inline_small = fixed_length(override.padding_inline_small, button.padding_inline_small,
                                               "Button small padding must be a non-negative fixed logical length");
    button.padding_inline_large = fixed_length(override.padding_inline_large, button.padding_inline_large,
                                               "Button large padding must be a non-negative fixed logical length");
    button.icon_gap =
        fixed_length(override.icon_gap, button.icon_gap, "Button icon gap must be a non-negative fixed logical length");
    button.border_radius = fixed_length(override.border_radius, button.border_radius,
                                        "Button radius must be a non-negative fixed logical length");
    if (override.default_shadow) {
        button.default_shadow = *override.default_shadow;
    }
    if (override.primary_shadow) {
        button.primary_shadow = *override.primary_shadow;
    }
    if (override.danger_shadow) {
        button.danger_shadow = *override.danger_shadow;
    }
    auto& variant = button.variants;
    if (override.default_border_color) {
        variant.colors[0].base = button.default_border_color;
    }
    if (override.default_shadow) {
        variant.colors[0].shadow = button.default_shadow;
    }
    if (override.primary_background) {
        variant.colors[1].base = button.primary_background;
    }
    if (override.primary_color) {
        variant.colors[1].solid_text = button.primary_color;
    }
    if (override.primary_shadow) {
        variant.colors[1].shadow = button.primary_shadow;
    }
    if (override.danger_background) {
        variant.colors[2].base = button.danger_background;
    }
    if (override.danger_shadow) {
        variant.colors[2].shadow = button.danger_shadow;
    }
    for (std::size_t index = 0; index < button_color_count; ++index) {
        auto& target = variant.colors[index];
        const auto& source = override.colors[index];
        if (source.base) {
            target.base = *source.base;
        }
        if (source.hover) {
            target.hover = *source.hover;
        }
        if (source.active) {
            target.active = *source.active;
        }
        if (source.light) {
            target.light = *source.light;
        }
        if (source.light_hover) {
            target.light_hover = *source.light_hover;
        }
        if (source.light_active) {
            target.light_active = *source.light_active;
        }
        if (source.solid_text) {
            target.solid_text = *source.solid_text;
        }
        if (source.shadow) {
            target.shadow = *source.shadow;
        }
    }
    if (override.ghost_background) {
        variant.ghost_background = *override.ghost_background;
    }
    if (override.default_ghost_color) {
        variant.default_ghost_color = *override.default_ghost_color;
    }
    if (override.default_ghost_border_color) {
        variant.default_ghost_border_color = *override.default_ghost_border_color;
    }
    if (override.link_color) {
        variant.link_color = *override.link_color;
    }
    if (override.link_hover_color) {
        variant.link_hover_color = *override.link_hover_color;
    }
    if (override.link_active_color) {
        variant.link_active_color = *override.link_active_color;
    }
    if (override.link_hover_background) {
        variant.link_hover_background = *override.link_hover_background;
    }
    if (override.default_solid_background) {
        variant.default_solid_background = *override.default_solid_background;
    }
    if (override.default_solid_hover_background) {
        variant.default_solid_hover_background = *override.default_solid_hover_background;
    }
    if (override.default_solid_active_background) {
        variant.default_solid_active_background = *override.default_solid_active_background;
    }
    button.border_width =
        fixed_length(override.border_width, button.border_width, "Button border width must be non-negative");
    button.dash_length =
        fixed_length(override.dash_length, button.dash_length, "Button dash length must be positive", true);
    button.dash_gap = fixed_length(override.dash_gap, button.dash_gap, "Button dash gap must be positive", true);
    button.wave_spread =
        fixed_length(override.wave_spread, button.wave_spread, "Button wave spread must be non-negative");
    button.wave_width = fixed_length(override.wave_width, button.wave_width, "Button wave width must be non-negative");
    if (override.wave_opacity) {
        if (!detail::finite(*override.wave_opacity) || *override.wave_opacity < 0 || *override.wave_opacity > 1) {
            throw std::invalid_argument("Button wave opacity must be finite and in [0, 1]");
        }
        button.wave_opacity = *override.wave_opacity;
    }
}

TagThemeToken derive_tag(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias,
                         std::span<const ThemeAlgorithm> algorithms) {
    TagThemeToken token;
    const bool dark = detail::uses_dark_palette(algorithms);
    auto& c = token.colors;
    c.normal = {mix(alias.color_background_container, map.color_text_base, dark ? 0.08F : 0.04F), alias.color_border,
                alias.color_text};
    const auto palette = [&](Color base) {
        return TagPalette{dark ? mix(Color::rgba8(20, 20, 20), palette_variant(base, 2, false), 0.15F)
                               : palette_variant(base, 5, true),
                          dark ? mix(Color::rgba8(20, 20, 20), palette_variant(base, 1, false), 0.65F)
                               : palette_variant(base, 3, true),
                          dark ? semantic_text_color(base, 6, true) : palette_variant(base, 1, false)};
    };
    constexpr std::array seeds{Color{},
                               Color::rgba8(235, 47, 150),
                               Color::rgba8(245, 34, 45),
                               Color::rgba8(250, 84, 28),
                               Color::rgba8(250, 140, 22),
                               Color::rgba8(250, 173, 20),
                               Color::rgba8(160, 217, 17),
                               Color::rgba8(82, 196, 26),
                               Color::rgba8(19, 194, 194),
                               Color::rgba8(22, 119, 255),
                               Color::rgba8(47, 84, 235),
                               Color::rgba8(114, 46, 209),
                               Color::rgba8(235, 47, 150)};
    c.presets[0] = c.normal;
    for (std::size_t i = 1; i < seeds.size(); ++i) {
        c.presets[i] = palette(seeds[i]);
    }
    c.statuses = {c.normal,
                  c.normal,
                  palette(seed.color_success),
                  palette(seed.color_info),
                  palette(seed.color_error),
                  palette(seed.color_warning)};
    c.statuses[2].text = map.color_success;
    c.statuses[3].text = map.color_info;
    c.statuses[4].text = map.color_error;
    c.statuses[5].text = map.color_warning;
    c.primary = map.color_primary;
    c.primary_hover = map.color_primary_hover;
    c.primary_active = map.color_primary_active;
    c.checked_text = Color::rgba8(255, 255, 255);
    c.hover_background =
        Color(map.color_text_base.red(), map.color_text_base.green(), map.color_text_base.blue(), 0.06F);
    c.disabled_background = alias.color_background_container_disabled;
    c.disabled_text = alias.color_text_disabled;
    c.close = alias.color_text_secondary;
    c.close_hover = alias.color_text;
    c.focus = alias.color_focus_outline;
    token.metrics.font_family = seed.font_family;
    token.metrics.font_size = map.font_size_small;
    token.metrics.line_height = map.line_height_small * map.font_size_small;
    token.metrics.border_width = seed.line_width;
    token.metrics.border_radius = map.border_radius_small;
    token.metrics.padding_inline = std::max(0.0F, 8 - seed.line_width);
    token.metrics.icon_gap = token.metrics.padding_inline;
    token.metrics.close_gap = std::max(0.0F, 4 - seed.line_width);
    token.metrics.close_size = std::max(0.0F, map.font_size_small - 2 * seed.line_width);
    token.metrics.focus_width = alias.line_width_focus;
    token.metrics.focus_offset = alias.focus_outline_offset;
    return token;
}

AlertThemeToken derive_alert(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias,
                             std::span<const ThemeAlgorithm> algorithms) {
    AlertThemeToken t;
    const auto palette = [&](Color base, Color icon) {
        const bool dark = detail::uses_dark_palette(algorithms);
        return AlertPalette{dark ? mix(Color::rgba8(20, 20, 20), palette_variant(base, 2, false), .15F)
                                 : palette_variant(base, 5, true),
                            dark ? mix(Color::rgba8(20, 20, 20), palette_variant(base, 1, false), .65F)
                                 : palette_variant(base, 3, true),
                            icon};
    };
    const auto info = palette(seed.color_info, map.color_info);
    t.colors = {{info, info, palette(seed.color_success, map.color_success), info,
                 palette(seed.color_error, map.color_error), palette(seed.color_warning, map.color_warning)},
                alias.color_text,
                alias.color_text,
                alias.color_text_secondary,
                alias.color_text,
                alias.color_focus_outline};
    auto& m = t.metrics;
    m.padding_block = map.size_xs;
    m.description_padding_inline = map.size_large;
    m.description_padding_block = (map.size + map.size_large) / 2;
    m.gap = map.size_xs;
    m.description_gap = map.size_xs;
    m.icon_size = map.font_size;
    m.description_icon_size = derive_typography(seed, map, alias).headings[2].font_size;
    m.border_width = seed.line_width;
    m.border_radius = map.border_radius_large;
    m.font_size = map.font_size;
    m.line_height = map.font_size * map.line_height;
    m.message_font_size = map.font_size_large;
    m.message_line_height = map.font_size_large * map.line_height_large;
    m.focus_width = alias.line_width_focus;
    m.focus_offset = alias.focus_outline_offset;
    m.font_family = seed.font_family;
    return t;
}

void apply_alert_override(AlertThemeToken& t, const AlertTokenOverride& o) {
    if (o.message_color) {
        t.colors.message = *o.message_color;
    }
    if (o.description_color) {
        t.colors.description = *o.description_color;
    }
    if (o.close_color) {
        t.colors.close = *o.close_color;
    }
    auto& m = t.metrics;
    m.padding_inline = fixed_length(o.padding_inline, m.padding_inline, "Alert padding invalid");
    m.padding_block = fixed_length(o.padding_block, m.padding_block, "Alert padding invalid");
    m.description_padding_inline =
        fixed_length(o.description_padding_inline, m.description_padding_inline, "Alert padding invalid");
    m.description_padding_block =
        fixed_length(o.description_padding_block, m.description_padding_block, "Alert padding invalid");
    m.icon_size = fixed_length(o.icon_size, m.icon_size, "Alert icon size invalid", true);
    m.description_icon_size =
        fixed_length(o.description_icon_size, m.description_icon_size, "Alert icon size invalid", true);
    m.border_radius = fixed_length(o.border_radius, m.border_radius, "Alert radius invalid");
    m.font_size = fixed_length(o.font_size, m.font_size, "Alert font invalid", true);
}

SpinThemeToken derive_spin(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias) {
    SpinThemeToken t;
    const auto bg = alias.color_background_container;
    t.colors = {map.color_primary, Color(bg.red(), bg.green(), bg.blue(), .55F)};
    auto& m = t.metrics;
    m.dot_size = map.control_height_large / 2;
    m.dot_size_small = map.control_height_large * .35F;
    m.dot_size_large = map.control_height;
    m.description_gap = map.size_xs;
    m.font_size = map.font_size;
    m.line_height = map.font_size * map.line_height;
    m.font_family = seed.font_family;
    return t;
}

void apply_spin_override(SpinThemeToken& t, const SpinTokenOverride& o) {
    if (o.indicator_color) {
        t.colors.indicator = *o.indicator_color;
    }
    if (o.mask_color) {
        t.colors.mask = *o.mask_color;
    }
    auto& m = t.metrics;
    m.dot_size = fixed_length(o.dot_size, m.dot_size, "Spin dot size invalid", true);
    m.dot_size_small = fixed_length(o.dot_size_small, m.dot_size_small, "Spin dot size invalid", true);
    m.dot_size_large = fixed_length(o.dot_size_large, m.dot_size_large, "Spin dot size invalid", true);
}

ProgressThemeToken derive_progress(const AntDesignDefaultSeed& seed, const ThemeMapToken& map,
                                   const ThemeAliasToken& alias, std::span<const ThemeAlgorithm> algorithms) {
    ProgressThemeToken t;
    const auto base = map.color_text_base;
    t.colors = {map.color_info, map.color_success, map.color_error,
                Color(base.red(), base.green(), base.blue(), detail::uses_dark_palette(algorithms) ? .12F : .06F),
                alias.color_text};
    t.metrics.font_family = seed.font_family;
    t.metrics.font_size = map.font_size;
    t.metrics.line_height = map.font_size * map.line_height;
    t.metrics.info_gap = map.size_xs;
    return t;
}

void apply_progress_override(ProgressThemeToken& t, const ProgressTokenOverride& o) {
    if (o.default_color) {
        t.colors.normal = *o.default_color;
    }
    if (o.remaining_color) {
        t.colors.remaining = *o.remaining_color;
    }
    if (o.text_color) {
        t.colors.text = *o.text_color;
    }
    auto& m = t.metrics;
    m.line_width = fixed_length(o.line_width, m.line_width, "Progress line width invalid", true);
    m.line_width_small = fixed_length(o.line_width_small, m.line_width_small, "Progress line width invalid", true);
    m.line_width_large = fixed_length(o.line_width_large, m.line_width_large, "Progress line width invalid", true);
    m.circle_size = fixed_length(o.circle_size, m.circle_size, "Progress circle size invalid", true);
    m.circle_size_small = fixed_length(o.circle_size_small, m.circle_size_small, "Progress circle size invalid", true);
    m.circle_size_large = fixed_length(o.circle_size_large, m.circle_size_large, "Progress circle size invalid", true);
    m.line_radius = fixed_length(o.line_border_radius, m.line_radius, "Progress radius invalid");
    if (o.circle_stroke_ratio) {
        const auto v = *o.circle_stroke_ratio;
        if (!std::isfinite(v) || v <= 0 || v > 1) {
            throw std::invalid_argument("Progress circle stroke ratio invalid");
        }
        m.circle_stroke_ratio = v;
    }
}

void apply_tag_override(TagThemeToken& t, const TagTokenOverride& o) {
    if (o.default_background) {
        t.colors.normal.background = *o.default_background;
    }
    if (o.default_color) {
        t.colors.normal.text = *o.default_color;
    }
    if (o.default_border) {
        t.colors.normal.border = *o.default_border;
    }
    if (o.checked_background) {
        t.colors.primary = *o.checked_background;
    }
    if (o.checked_color) {
        t.colors.checked_text = *o.checked_color;
    }
    if (o.close_color) {
        t.colors.close = *o.close_color;
    }
    t.colors.presets[0] = t.colors.normal;
    t.colors.statuses[0] = t.colors.statuses[1] = t.colors.normal;
    auto& m = t.metrics;
    m.padding_inline = fixed_length(o.padding_inline, m.padding_inline, "Tag padding must be non-negative");
    m.icon_gap = fixed_length(o.icon_gap, m.icon_gap, "Tag gap must be non-negative");
    m.close_size = fixed_length(o.close_size, m.close_size, "Tag close size must be non-negative");
    m.border_width = fixed_length(o.border_width, m.border_width, "Tag border must be non-negative");
    m.border_radius = fixed_length(o.border_radius, m.border_radius, "Tag radius must be non-negative");
    m.font_size = fixed_length(o.font_size, m.font_size, "Tag font size must be positive", true);
    m.line_height = fixed_length(o.line_height, m.line_height, "Tag line height must be positive", true);
    float total = 0;
    for (float v : m.values()) {
        total += v;
    }
    if (!std::isfinite(total)) {
        throw std::invalid_argument("Tag combined metrics overflow");
    }
}

BadgeThemeToken derive_badge(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias) {
    BadgeThemeToken t;
    t.colors = {map.color_error,
                Color::rgba8(255, 255, 255),
                alias.color_text,
                alias.color_background_container,
                {map.color_error, alias.color_text_disabled, map.color_success, map.color_info, map.color_error,
                 map.color_warning}};
    auto& m = t.metrics;
    m.indicator_height = std::round(map.font_size * map.line_height) - 2 * seed.line_width;
    m.indicator_height_small = map.font_size;
    m.dot_size = m.status_size = map.font_size_small / 2;
    m.padding_inline = map.size_xs;
    m.text_gap = map.size_xs;
    m.font_size = map.font_size_small;
    m.text_font_size = map.font_size;
    m.text_line_height = map.line_height * map.font_size;
    m.outline_width = seed.line_width;
    m.font_family = seed.font_family;
    return t;
}

void apply_badge_override(BadgeThemeToken& t, const BadgeTokenOverride& o) {
    if (o.background) {
        t.colors.background = *o.background;
    }
    if (o.count_color) {
        t.colors.count_text = *o.count_color;
    }
    if (o.text_color) {
        t.colors.text = *o.text_color;
    }
    if (o.outline_color) {
        t.colors.outline = *o.outline_color;
    }
    auto& m = t.metrics;
    m.indicator_height = fixed_length(o.indicator_height, m.indicator_height, "Badge height must be positive", true);
    m.indicator_height_small =
        fixed_length(o.indicator_height_small, m.indicator_height_small, "Badge small height must be positive", true);
    m.dot_size = fixed_length(o.dot_size, m.dot_size, "Badge dot must be non-negative");
    m.status_size = fixed_length(o.status_size, m.status_size, "Badge status size must be non-negative");
    m.padding_inline = fixed_length(o.padding_inline, m.padding_inline, "Badge padding must be non-negative");
    m.font_size = fixed_length(o.font_size, m.font_size, "Badge font must be positive", true);
    if (o.font_weight) {
        if (*o.font_weight < 100 || *o.font_weight > 1000) {
            throw std::invalid_argument("Badge font weight invalid");
        }
        m.font_weight = *o.font_weight;
    }
    float total = 0;
    for (float v : m.values()) {
        total += v;
    }
    if (!std::isfinite(total)) {
        throw std::invalid_argument("Badge combined metrics overflow");
    }
}

[[nodiscard]] TextThemeToken derive_text(const AntDesignDefaultSeed& seed, const ThemeMapToken& map,
                                         const ThemeAliasToken& alias) {
    return {
        .color = alias.color_text,
        .font_family = seed.font_family,
        .font_weight = 400,
        .font_size = map.font_size,
        .line_height = map.font_size + 8.0F,
    };
}

void apply_text_override(TextThemeToken& text, const TextTokenOverride& override) {
    if (override.color) {
        text.color = *override.color;
    }
    if (override.font_family) {
        text.font_family = *override.font_family;
    }
    if (override.font_weight) {
        if (*override.font_weight < 100 || *override.font_weight > 1000) {
            throw std::invalid_argument("Text font weight must be in [100, 1000]");
        }
        text.font_weight = *override.font_weight;
    }
    text.font_size = fixed_length(override.font_size, text.font_size,
                                  "Text font size must be a positive fixed logical length", true);
    text.line_height = fixed_length(override.line_height, text.line_height,
                                    "Text line height must be a positive fixed logical length", true);
}

[[nodiscard]] const char* algorithm_name(ThemeAlgorithm algorithm) noexcept {
    switch (algorithm) {
    case ThemeAlgorithm::Default:
        return "Default";
    case ThemeAlgorithm::Dark:
        return "Dark";
    case ThemeAlgorithm::Compact:
        return "Compact";
    }
    return "Unknown";
}

void append_color(std::ostringstream& stream, Color color) {
    stream << '[' << color.red() << ',' << color.green() << ',' << color.blue() << ',' << color.alpha() << ']';
}

[[nodiscard]] std::string
serialize_snapshot(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias,
                   const ButtonThemeToken& button, const TextThemeToken& text, const SwitchThemeToken& switch_token,
                   const CheckboxThemeToken& checkbox, const RadioThemeToken& radio,
                   const TypographyThemeToken& typography, const DividerThemeToken& divider,
                   const SliderThemeToken& slider, const TooltipThemeToken& tooltip, const SelectThemeToken& select,
                   const CardThemeToken& card, const TabsThemeToken& tabs, const ModalThemeToken& modal,
                   const DrawerThemeToken& drawer, const PopconfirmThemeToken& popconfirm, const MenuThemeToken& menu,
                   const DropdownThemeToken& dropdown, const detail::InputTokenSet& input,
                   std::span<const ThemeAlgorithm> algorithms, std::uint64_t identity) {
    std::ostringstream stream;
    stream.imbue(std::locale::classic());
    stream << std::fixed << std::setprecision(6);
    stream << "{\"source\":{\"version\":\"" << ant_design_version << "\",\"commit\":\"" << ant_design_commit
           << "\"},\"impactMetadata\":\"catalog-invalidation-domain-v1\",\"algorithms\":[";
    for (std::size_t index = 0; index < algorithms.size(); ++index) {
        if (index != 0) {
            stream << ',';
        }
        stream << '\"' << algorithm_name(algorithms[index]) << '\"';
    }
    stream << "],\"identity\":\"" << std::hex << std::setw(16) << std::setfill('0') << identity << std::dec
           << std::setfill(' ') << "\",\"seed\":{\"colorPrimary\":";
    append_color(stream, seed.color_primary);
    stream << ",\"focusOutline\":" << (seed.focus_outline ? "true" : "false") << ",\"fontSize\":" << seed.font_size
           << ",\"sizeUnit\":" << seed.size_unit << ",\"sizeStep\":" << seed.size_step
           << ",\"controlHeight\":" << seed.control_height << "},\"map\":{\"colorPrimary\":";
    append_color(stream, map.color_primary);
    stream << ",\"colorPrimaryHover\":";
    append_color(stream, map.color_primary_hover);
    stream << ",\"colorPrimaryActive\":";
    append_color(stream, map.color_primary_active);
    stream << ",\"colorError\":";
    append_color(stream, map.color_error);
    stream << ",\"colorErrorHover\":";
    append_color(stream, map.color_error_hover);
    stream << ",\"colorErrorActive\":";
    append_color(stream, map.color_error_active);
    stream << ",\"colorSuccessText\":";
    append_color(stream, map.color_success_text);
    stream << ",\"colorWarningText\":";
    append_color(stream, map.color_warning_text);
    stream << ",\"colorErrorText\":";
    append_color(stream, map.color_error_text);
    stream << ",\"colorLink\":";
    append_color(stream, map.color_link);
    stream << ",\"colorLinkHover\":";
    append_color(stream, map.color_link_hover);
    stream << ",\"colorLinkActive\":";
    append_color(stream, map.color_link_active);
    stream << ",\"fontSizeSM\":" << map.font_size_small << ",\"fontSize\":" << map.font_size
           << ",\"fontSizeLG\":" << map.font_size_large << ",\"sizeXS\":" << map.size_xs
           << ",\"sizeSM\":" << map.size_small << ",\"size\":" << map.size << ",\"sizeLG\":" << map.size_large
           << ",\"controlHeightSM\":" << map.control_height_small << ",\"controlHeight\":" << map.control_height
           << ",\"controlHeightLG\":" << map.control_height_large
           << ",\"motionUnitMs\":" << map.motion_unit.count_milliseconds()
           << ",\"motionBaseMs\":" << map.motion_base.count_milliseconds()
           << ",\"motion\":" << (map.motion ? "true" : "false") << "},\"alias\":{\"colorText\":";
    append_color(stream, alias.color_text);
    stream << ",\"colorBgContainer\":";
    append_color(stream, alias.color_background_container);
    stream << ",\"colorBorder\":";
    append_color(stream, alias.color_border);
    stream << ",\"colorSplit\":";
    append_color(stream, alias.color_split);
    stream << ",\"lineWidthFocus\":" << alias.line_width_focus
           << ",\"focusOutlineOffset\":" << alias.focus_outline_offset
           << ",\"boxShadowLayers\":" << alias.box_shadow.size() << ",\"opacityLoading\":" << alias.opacity_loading
           << "},\"button\":{\"primaryBg\":";
    append_color(stream, button.primary_background);
    stream << ",\"controlHeight\":" << button.control_height << ",\"paddingInline\":" << button.padding_inline
           << ",\"borderRadius\":" << button.border_radius << ",\"shadowLayers\":" << button.primary_shadow.size()
           << ",\"borderWidth\":" << button.border_width << ",\"dashLength\":" << button.dash_length
           << ",\"dashGap\":" << button.dash_gap << ",\"waveSpread\":" << button.wave_spread
           << ",\"waveWidth\":" << button.wave_width << ",\"waveOpacity\":" << button.wave_opacity
           << ",\"variantColors\":[";
    for (std::size_t index = 0; index < button_color_count; ++index) {
        if (index) {
            stream << ',';
        }
        const auto& palette = button.variants.colors[index];
        stream << "{\"colors\":[";
        const auto colors = palette.values();
        for (std::size_t channel = 0; channel < colors.size(); ++channel) {
            if (channel) {
                stream << ',';
            }
            append_color(stream, colors[channel]);
        }
        stream << "],\"shadow\":[";
        for (std::size_t layer = 0; layer < palette.shadow.size(); ++layer) {
            if (layer) {
                stream << ',';
            }
            const auto& shadow = palette.shadow[layer];
            stream << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
                   << shadow.blur << ',' << shadow.spread << ',';
            append_color(stream, shadow.color);
            stream << ']';
        }
        stream << "]}";
    }
    stream << "],\"variantAppearance\":[";
    const auto variant_colors = button.variants.values();
    for (std::size_t index = 0; index < variant_colors.size(); ++index) {
        if (index) {
            stream << ',';
        }
        append_color(stream, variant_colors[index]);
    }
    stream << "]},\"switch\":{\"trackHeight\":" << switch_token.track_height
           << ",\"trackHeightSM\":" << switch_token.track_height_small
           << ",\"trackMinWidth\":" << switch_token.track_min_width
           << ",\"trackMinWidthSM\":" << switch_token.track_min_width_small
           << ",\"trackPadding\":" << switch_token.track_padding << ",\"handleBg\":";
    append_color(stream, switch_token.handle_background);
    stream << ",\"handleSize\":" << switch_token.handle_size << ",\"handleSizeSM\":" << switch_token.handle_size_small
           << ",\"innerMinMargin\":" << switch_token.inner_min_margin
           << ",\"innerMaxMargin\":" << switch_token.inner_max_margin
           << ",\"innerMinMarginSM\":" << switch_token.inner_min_margin_small
           << ",\"innerMaxMarginSM\":" << switch_token.inner_max_margin_small
           << ",\"contentFontSize\":" << switch_token.content_font_size
           << ",\"loadingOpacity\":" << switch_token.loading_opacity << ",\"waveSpread\":" << switch_token.wave_spread
           << ",\"waveWidth\":" << switch_token.wave_width << ",\"waveOpacity\":" << switch_token.wave_opacity
           << ",\"handleShadow\":[";
    for (std::size_t index = 0; index < switch_token.handle_shadow.size(); ++index) {
        if (index) {
            stream << ',';
        }
        const auto& shadow = switch_token.handle_shadow[index];
        stream << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
               << shadow.blur << ',' << shadow.spread << ',';
        append_color(stream, shadow.color);
        stream << ']';
    }
    stream << "],\"colors\":[";
    const auto switch_colors = switch_token.colors();
    for (std::size_t index = 0; index < switch_colors.size(); ++index) {
        if (index) {
            stream << ',';
        }
        append_color(stream, switch_colors[index]);
    }
    stream << "],\"focusWidth\":" << switch_token.focus_width << ",\"focusOffset\":" << switch_token.focus_offset
           << "},\"checkbox\":{\"metrics\":[";
    const auto checkbox_metrics = checkbox.metrics();
    for (std::size_t i = 0; i < checkbox_metrics.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << checkbox_metrics[i];
    }
    stream << "],\"effects\":[";
    const auto checkbox_effects = checkbox.effects();
    for (std::size_t i = 0; i < checkbox_effects.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << checkbox_effects[i];
    }
    stream << "],\"colors\":[";
    const auto checkbox_colors = checkbox.colors();
    for (std::size_t i = 0; i < checkbox_colors.size(); ++i) {
        if (i) {
            stream << ',';
        }
        append_color(stream, checkbox_colors[i]);
    }
    stream << "]},\"radio\":{\"metrics\":[";
    const auto radio_metrics = radio.metrics();
    for (std::size_t i = 0; i < radio_metrics.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << radio_metrics[i];
    }
    stream << "],\"effects\":[";
    const auto radio_effects = radio.effects();
    for (std::size_t i = 0; i < radio_effects.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << radio_effects[i];
    }
    stream << "],\"colors\":[";
    const auto radio_colors = radio.colors();
    for (std::size_t i = 0; i < radio_colors.size(); ++i) {
        if (i) {
            stream << ',';
        }
        append_color(stream, radio_colors[i]);
    }
    stream << "]},\"slider\":{\"metrics\":[";
    const auto slider_metrics = slider.metrics.values();
    for (std::size_t i = 0; i < slider_metrics.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << slider_metrics[i];
    }
    stream << "],\"colors\":[";
    const auto slider_colors = slider.colors.values();
    for (std::size_t i = 0; i < slider_colors.size(); ++i) {
        if (i) {
            stream << ',';
        }
        append_color(stream, slider_colors[i]);
    }
    stream << "]},\"tooltip\":{\"background\":";
    append_color(stream, tooltip.background);
    stream << ",\"color\":";
    append_color(stream, tooltip.text);
    stream << ",\"metrics\":[";
    const auto metrics = tooltip.metrics();
    for (std::size_t index = 0; index < metrics.size(); ++index) {
        if (index) {
            stream << ',';
        }
        stream << metrics[index];
    }
    stream << "],\"fontSize\":" << tooltip.font_size << ",\"lineHeight\":" << tooltip.line_height
           << ",\"zIndexPopup\":" << tooltip.z_index_popup << ",\"shadowLayers\":" << tooltip.shadow.size()
           << "},\"select\":{\"colors\":[";
    const auto select_colors = select.colors.values();
    for (std::size_t i = 0; i < select_colors.size(); ++i) {
        if (i) {
            stream << ',';
        }
        append_color(stream, select_colors[i]);
    }
    stream << "],\"metrics\":[";
    const auto select_metrics = select.metrics.values();
    for (std::size_t i = 0; i < select_metrics.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << select_metrics[i];
    }
    stream << "],\"fontFamily\":" << static_cast<int>(select.typography.font_family)
           << ",\"fontSize\":" << select.typography.font_size << ",\"lineHeight\":" << select.typography.line_height
           << ",\"fontWeight\":" << select.typography.font_weight
           << ",\"selectedFontWeight\":" << select.typography.selected_font_weight
           << ",\"zIndexPopup\":" << select.z_index_popup << ",\"shadow\":[";
    for (std::size_t i = 0; i < select.shadow.size(); ++i) {
        if (i) {
            stream << ',';
        }
        const auto& shadow = select.shadow[i];
        stream << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
               << shadow.blur << ',' << shadow.spread << ',';
        append_color(stream, shadow.color);
        stream << ']';
    }
    stream << "]},\"card\":{\"colors\":[";
    const auto card_colors = card.colors.values();
    for (std::size_t i = 0; i < card_colors.size(); ++i) {
        if (i) {
            stream << ',';
        }
        append_color(stream, card_colors[i]);
    }
    stream << "],\"metrics\":[";
    const auto card_metrics = card.metrics.values();
    for (std::size_t i = 0; i < card_metrics.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << card_metrics[i];
    }
    const auto& card_fonts = card.typography;
    stream << "],\"fontFamily\":" << static_cast<int>(card_fonts.font_family)
           << ",\"fontSize\":" << card_fonts.font_size << ",\"lineHeight\":" << card_fonts.line_height
           << ",\"headerFontSize\":" << card_fonts.header_font_size
           << ",\"headerLineHeight\":" << card_fonts.header_line_height
           << ",\"headerFontSizeSmall\":" << card_fonts.header_font_size_small
           << ",\"headerLineHeightSmall\":" << card_fonts.header_line_height_small
           << ",\"fontWeight\":" << card_fonts.font_weight << ",\"headerFontWeight\":" << card_fonts.header_font_weight;
    for (const auto& [name, shadows] :
         {std::pair{"shadow", &card.effects.shadow}, std::pair{"hoverShadow", &card.effects.hover_shadow}}) {
        stream << ",\"" << name << "\":[";
        for (std::size_t i = 0; i < shadows->size(); ++i) {
            if (i) {
                stream << ',';
            }
            const auto& shadow = (*shadows)[i];
            stream << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
                   << shadow.blur << ',' << shadow.spread << ',';
            append_color(stream, shadow.color);
            stream << ']';
        }
        stream << ']';
    }
    stream << "},\"tabs\":{\"colors\":[";
    const auto tabs_colors = tabs.colors.values();
    for (std::size_t i = 0; i < tabs_colors.size(); ++i) {
        if (i) {
            stream << ',';
        }
        append_color(stream, tabs_colors[i]);
    }
    stream << "],\"metrics\":[";
    const auto tabs_metrics = tabs.metrics.values();
    for (std::size_t i = 0; i < tabs_metrics.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << tabs_metrics[i];
    }
    stream << "],\"typography\":[";
    const auto tabs_fonts = tabs.typography.values();
    for (std::size_t i = 0; i < tabs_fonts.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << tabs_fonts[i];
    }
    stream << "],\"fontFamily\":" << static_cast<int>(tabs.typography.font_family)
           << ",\"fontWeight\":" << tabs.typography.font_weight << ",\"effects\":[";
    const auto tabs_effects = tabs.effects.values();
    for (std::size_t i = 0; i < tabs_effects.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << tabs_effects[i];
    }
    stream << "]},\"modal\":{\"colors\":[";
    const auto modal_colors = modal.colors.values();
    for (std::size_t i = 0; i < modal_colors.size(); ++i) {
        if (i) {
            stream << ',';
        }
        append_color(stream, modal_colors[i]);
    }
    stream << "],\"metrics\":[";
    const auto modal_metrics = modal.metrics.values();
    for (std::size_t i = 0; i < modal_metrics.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << modal_metrics[i];
    }
    stream << "],\"typography\":[";
    const auto modal_fonts = modal.typography.values();
    for (std::size_t i = 0; i < modal_fonts.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << modal_fonts[i];
    }
    stream << "],\"fontFamily\":" << static_cast<int>(modal.typography.font_family)
           << ",\"fontWeight\":" << modal.typography.font_weight
           << ",\"titleFontWeight\":" << modal.typography.title_font_weight << ",\"effects\":[";
    const auto modal_effects = modal.effects.values();
    for (std::size_t i = 0; i < modal_effects.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << modal_effects[i];
    }
    stream << "],\"maskBlurSigma\":" << modal.effects.mask_blur_sigma << ",\"shadow\":[";
    for (std::size_t i = 0; i < modal.effects.shadow.size(); ++i) {
        if (i) {
            stream << ',';
        }
        const auto& shadow = modal.effects.shadow[i];
        stream << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
               << shadow.blur << ',' << shadow.spread << ',';
        append_color(stream, shadow.color);
        stream << ']';
    }
    stream << "],\"zIndexPopup\":" << modal.z_index_popup << "},\"drawer\":{\"colors\":[";
    bool separator{};
    for (const auto color : drawer.colors.values()) {
        if (separator) {
            stream << ',';
        }
        separator = true;
        append_color(stream, color);
    }
    stream << "],\"border\":";
    append_color(stream, drawer.border);
    stream << ",\"metrics\":[";
    separator = false;
    for (float value : drawer.metrics.values()) {
        if (separator) {
            stream << ',';
        }
        separator = true;
        stream << value;
    }
    stream << "],\"typography\":[";
    separator = false;
    for (float value : drawer.typography.values()) {
        if (separator) {
            stream << ',';
        }
        separator = true;
        stream << value;
    }
    stream << "],\"fontFamily\":" << static_cast<int>(drawer.typography.font_family)
           << ",\"fontWeight\":" << drawer.typography.font_weight
           << ",\"titleFontWeight\":" << drawer.typography.title_font_weight << ",\"effects\":[";
    separator = false;
    for (float value : drawer.effects.values()) {
        if (separator) {
            stream << ',';
        }
        separator = true;
        stream << value;
    }
    stream << "],\"shadow\":[";
    separator = false;
    for (const auto& shadow : drawer.effects.shadow.layers()) {
        if (separator) {
            stream << ',';
        }
        separator = true;
        stream << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
               << shadow.blur << ',' << shadow.spread << ',';
        append_color(stream, shadow.color);
        stream << ']';
    }
    stream << "],\"zIndexPopup\":" << drawer.z_index_popup << "},\"popconfirm\":{\"colors\":[";
    bool first_popconfirm = true;
    for (auto color : popconfirm.colors()) {
        if (!first_popconfirm) {
            stream << ',';
        }
        first_popconfirm = false;
        append_color(stream, color);
    }
    stream << "],\"metrics\":[";
    first_popconfirm = true;
    for (auto value : popconfirm.metrics()) {
        if (!first_popconfirm) {
            stream << ',';
        }
        first_popconfirm = false;
        stream << value;
    }
    stream << "],\"fontFamily\":" << static_cast<int>(popconfirm.font_family)
           << ",\"fontSize\":" << popconfirm.font_size << ",\"lineHeight\":" << popconfirm.line_height
           << ",\"fontWeight\":" << popconfirm.font_weight << ",\"titleFontWeight\":" << popconfirm.title_font_weight
           << ",\"zIndexPopup\":" << popconfirm.z_index_popup << ",\"shadow\":[";
    first_popconfirm = true;
    for (std::size_t i = 0; i < popconfirm.shadow.size(); ++i) {
        const auto& shadow = popconfirm.shadow[i];
        if (!first_popconfirm) {
            stream << ',';
        }
        first_popconfirm = false;
        stream << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
               << shadow.blur << ',' << shadow.spread << ',';
        append_color(stream, shadow.color);
        stream << ']';
    }
    stream << "]},\"text\":{\"color\":";
    append_color(stream, text.color);
    stream << ",\"fontFamily\":" << static_cast<int>(text.font_family) << ",\"fontWeight\":" << text.font_weight
           << ",\"fontSize\":" << text.font_size << ",\"lineHeight\":" << text.line_height;
    stream << "},\"menu\":{\"colors\":[";
    const auto colors = menu.colors.values();
    for (std::size_t i = 0; i < colors.size(); ++i) {
        if (i) {
            stream << ',';
        }
        append_color(stream, colors[i]);
    }
    stream << "],\"lightColors\":[";
    const auto light_colors = menu.light_colors.values();
    for (std::size_t i = 0; i < light_colors.size(); ++i) {
        if (i) {
            stream << ',';
        }
        append_color(stream, light_colors[i]);
    }
    stream << "],\"darkColors\":[";
    const auto dark_colors = menu.dark_colors.values();
    for (std::size_t i = 0; i < dark_colors.size(); ++i) {
        if (i) {
            stream << ',';
        }
        append_color(stream, dark_colors[i]);
    }
    stream << "],\"metrics\":[";
    const auto menu_metrics = menu.metrics.values();
    for (std::size_t i = 0; i < menu_metrics.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << menu_metrics[i];
    }
    stream << "],\"typography\":[" << static_cast<int>(menu.typography.font_family) << ',' << menu.typography.font_size
           << ',' << menu.typography.line_height << ',' << menu.typography.font_weight
           << "]},\"dropdown\":{\"background\":";
    append_color(stream, dropdown.background);
    stream << ",\"metrics\":[";
    const auto dropdown_metrics = dropdown.metrics.values();
    for (std::size_t i = 0; i < dropdown_metrics.size(); ++i) {
        if (i) {
            stream << ',';
        }
        stream << dropdown_metrics[i];
    }
    stream << "],\"zIndexPopup\":" << dropdown.z_index_popup << ",\"shadow\":";
    stream << '[';
    for (std::size_t i = 0; i < dropdown.shadow.size(); ++i) {
        if (i) {
            stream << ',';
        }
        const auto& shadow = dropdown.shadow[i];
        stream << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
               << shadow.blur << ',' << shadow.spread << ',';
        append_color(stream, shadow.color);
        stream << ']';
    }
    stream << ']';
    stream << "},\"input\":{\"sizes\":[";
    for (std::size_t i = 0; i < input.sizes.size(); ++i) {
        if (i) {
            stream << ',';
        }
        const auto& size = input.sizes[i];
        stream << "{\"controlHeight\":" << size.control_height << ",\"fontSize\":" << size.font_size
               << ",\"lineHeight\":" << size.line_height << ",\"paddingInline\":" << size.padding_inline
               << ",\"paddingBlock\":" << size.padding_block << ",\"borderRadius\":" << size.border_radius << '}';
    }
    stream << "],\"borderWidth\":" << input.border_width << ",\"affixPadding\":" << input.affix_padding
           << ",\"focusWidth\":" << input.focus_width << ",\"colors\":[";
    const auto input_colors = input.colors.values();
    for (std::size_t i = 0; i < input_colors.size(); ++i) {
        if (i) {
            stream << ',';
        }
        append_color(stream, input_colors[i]);
    }
    stream << "],\"activeShadowLayers\":" << input.active_shadow.size()
           << ",\"errorActiveShadowLayers\":" << input.error_active_shadow.size()
           << ",\"warningActiveShadowLayers\":" << input.warning_active_shadow.size()
           << "},\"typography\":{\"headings\":[";
    for (std::size_t index = 0; index < typography_level_count; ++index) {
        if (index) {
            stream << ',';
        }
        stream << "{\"fontSize\":" << typography.headings[index].font_size
               << ",\"lineHeight\":" << typography.headings[index].line_height << '}';
    }
    stream << "],\"fontFamily\":" << static_cast<int>(typography.font_family)
           << ",\"fontFamilyCode\":" << static_cast<int>(typography.font_family_code)
           << ",\"fontWeight\":" << typography.font_weight << ",\"fontWeightStrong\":" << typography.font_weight_strong
           << ",\"baseFontSize\":" << typography.base_font_size << ",\"baseLineHeight\":" << typography.base_line_height
           << ",\"titleMarginTopEm\":" << typography.title_margin_top_em
           << ",\"titleMarginBottomEm\":" << typography.title_margin_bottom_em << ",\"colors\":{\"text\":";
    append_color(stream, typography.colors.text);
    stream << ",\"description\":";
    append_color(stream, typography.colors.description);
    stream << ",\"success\":";
    append_color(stream, typography.colors.success);
    stream << ",\"warning\":";
    append_color(stream, typography.colors.warning);
    stream << ",\"error\":";
    append_color(stream, typography.colors.error);
    stream << ",\"errorTextHover\":";
    append_color(stream, typography.colors.error_text_hover);
    stream << ",\"errorTextActive\":";
    append_color(stream, typography.colors.error_text_active);
    stream << ",\"disabled\":";
    append_color(stream, typography.colors.disabled);
    stream << ",\"link\":";
    append_color(stream, typography.colors.link);
    stream << ",\"markBackground\":";
    append_color(stream, typography.colors.mark_background);
    stream << "},\"code\":{\"background\":";
    append_color(stream, typography.code.background);
    stream << ",\"borderColor\":";
    append_color(stream, typography.code.border_color);
    stream << ",\"fontScale\":" << typography.code.font_scale
           << ",\"paddingInlineEm\":" << typography.code.padding_inline_em
           << ",\"paddingBlockStartEm\":" << typography.code.padding_block_start_em
           << ",\"paddingBlockEndEm\":" << typography.code.padding_block_end_em
           << ",\"borderWidth\":" << typography.code.border_width
           << ",\"borderRadius\":" << typography.code.border_radius << "},\"keyboard\":{\"background\":";
    append_color(stream, typography.keyboard.background);
    stream << ",\"borderColor\":";
    append_color(stream, typography.keyboard.border_color);
    stream << ",\"fontScale\":" << typography.keyboard.font_scale
           << ",\"paddingInlineEm\":" << typography.keyboard.padding_inline_em
           << ",\"paddingBlockStartEm\":" << typography.keyboard.padding_block_start_em
           << ",\"paddingBlockEndEm\":" << typography.keyboard.padding_block_end_em
           << ",\"borderWidth\":" << typography.keyboard.border_width
           << ",\"borderRadius\":" << typography.keyboard.border_radius
           << ",\"borderBottomWidth\":" << typography.keyboard.border_bottom_width
           << "}},\"divider\":{\"colors\":{\"line\":";
    append_color(stream, divider.colors.line);
    stream << ",\"text\":";
    append_color(stream, divider.colors.text);
    stream << ",\"plainText\":";
    append_color(stream, divider.colors.plain_text);
    stream << "},\"metrics\":{\"lineWidth\":" << divider.metrics.line_width
           << ",\"orientationMargin\":" << divider.metrics.orientation_margin
           << ",\"textPaddingInline\":" << divider.metrics.text_padding_inline
           << ",\"verticalMarginInline\":" << divider.metrics.vertical_margin_inline
           << ",\"horizontalMargin\":" << divider.metrics.horizontal_margin
           << ",\"horizontalWithTextMargin\":" << divider.metrics.horizontal_with_text_margin
           << ",\"smallHorizontalMargin\":" << divider.metrics.small_horizontal_margin
           << ",\"middleHorizontalMargin\":" << divider.metrics.middle_horizontal_margin
           << "},\"typography\":{\"textFontSize\":" << divider.typography.text_font_size
           << ",\"textFontWeight\":" << divider.typography.text_font_weight
           << ",\"plainFontSize\":" << divider.typography.plain_font_size
           << ",\"plainFontWeight\":" << divider.typography.plain_font_weight << "}}}\n";
    return stream.str();
}

void hash_byte(std::uint64_t& hash, std::uint8_t byte) noexcept {
    hash ^= byte;
    hash *= 1099511628211ULL;
}

template <typename Integer> void hash_integer(std::uint64_t& hash, Integer value) noexcept {
    if constexpr (std::is_same_v<std::remove_cv_t<Integer>, bool>) {
        hash_byte(hash, value ? 1U : 0U);
    } else if constexpr (std::is_enum_v<Integer>) {
        using Unsigned = std::make_unsigned_t<std::underlying_type_t<Integer>>;
        Unsigned bits = static_cast<Unsigned>(value);
        for (std::size_t index = 0; index < sizeof(Unsigned); ++index) {
            hash_byte(hash, static_cast<std::uint8_t>(bits & 0xffU));
            bits >>= 8U;
        }
    } else {
        using Unsigned = std::make_unsigned_t<Integer>;
        Unsigned bits = static_cast<Unsigned>(value);
        for (std::size_t index = 0; index < sizeof(Unsigned); ++index) {
            hash_byte(hash, static_cast<std::uint8_t>(bits & 0xffU));
            bits >>= 8U;
        }
    }
}

void hash_float(std::uint64_t& hash, float value) noexcept {
    static_assert(std::numeric_limits<float>::is_iec559);
    hash_integer(hash, std::bit_cast<std::uint32_t>(value));
}

void hash_color(std::uint64_t& hash, Color color) noexcept {
    hash_float(hash, color.red());
    hash_float(hash, color.green());
    hash_float(hash, color.blue());
    hash_float(hash, color.alpha());
}

void hash_optional_color(std::uint64_t& hash, const std::optional<Color>& color) noexcept {
    hash_integer(hash, color.has_value());
    if (color) {
        hash_color(hash, *color);
    }
}

void hash_inline_code(std::uint64_t& hash, const InlineCodeThemeToken& token) noexcept {
    hash_color(hash, token.background);
    hash_color(hash, token.border_color);
    for (const float value :
         {token.font_scale, token.padding_inline_em, token.padding_block_start_em, token.padding_block_end_em,
          token.border_width, token.border_radius, token.border_bottom_width}) {
        hash_float(hash, value);
    }
}

void hash_typography(std::uint64_t& hash, const TypographyThemeToken& token) noexcept {
    for (const auto& heading : token.headings) {
        hash_float(hash, heading.font_size);
        hash_float(hash, heading.line_height);
    }
    hash_integer(hash, token.font_family);
    hash_integer(hash, token.font_family_code);
    hash_integer(hash, token.font_weight);
    hash_integer(hash, token.font_weight_strong);
    hash_float(hash, token.base_font_size);
    hash_float(hash, token.base_line_height);
    hash_float(hash, token.title_margin_top_em);
    hash_float(hash, token.title_margin_bottom_em);
    const auto& colors = token.colors;
    for (const Color color :
         {colors.text, colors.description, colors.success, colors.warning, colors.error, colors.error_text_hover,
          colors.error_text_active, colors.disabled, colors.link, colors.mark_background}) {
        hash_color(hash, color);
    }
    hash_inline_code(hash, token.code);
    hash_inline_code(hash, token.keyboard);
}

void hash_divider(std::uint64_t& hash, const DividerThemeToken& token) noexcept {
    hash_color(hash, token.colors.line);
    hash_color(hash, token.colors.text);
    hash_color(hash, token.colors.plain_text);
    for (const float value :
         {token.metrics.line_width, token.metrics.orientation_margin, token.metrics.text_padding_inline,
          token.metrics.vertical_margin_inline, token.metrics.horizontal_margin,
          token.metrics.horizontal_with_text_margin, token.metrics.small_horizontal_margin,
          token.metrics.middle_horizontal_margin, token.typography.text_font_size, token.typography.plain_font_size}) {
        hash_float(hash, value);
    }
    hash_integer(hash, token.typography.text_font_weight);
    hash_integer(hash, token.typography.plain_font_weight);
}

void hash_shadow(std::uint64_t& hash, const ShadowList& shadows) noexcept {
    hash_integer(hash, shadows.size());
    for (const ShadowLayer& layer : shadows.layers()) {
        hash_integer(hash, layer.kind);
        hash_float(hash, layer.offset.x);
        hash_float(hash, layer.offset.y);
        hash_float(hash, layer.blur);
        hash_float(hash, layer.spread);
        hash_color(hash, layer.color);
    }
}

[[nodiscard]] std::uint64_t
snapshot_identity(const AntDesignDefaultSeed& seed, const ThemeMapToken& map, const ThemeAliasToken& alias,
                  const ButtonThemeToken& button, const TextThemeToken& text, const SwitchThemeToken& switch_token,
                  const CheckboxThemeToken& checkbox, const RadioThemeToken& radio,
                  const TypographyThemeToken& typography, const DividerThemeToken& divider,
                  const SliderThemeToken& slider, const TooltipThemeToken& tooltip, const SelectThemeToken& select,
                  const CardThemeToken& card, const TabsThemeToken& tabs, const ModalThemeToken& modal,
                  const DrawerThemeToken& drawer, const PopconfirmThemeToken& popconfirm, const MenuThemeToken& menu,
                  const DropdownThemeToken& dropdown, const detail::InputTokenSet& input,
                  std::span<const ThemeAlgorithm> algorithms) noexcept {
    std::uint64_t hash = 14695981039346656037ULL;
    for (const char character : ant_design_commit) {
        hash_byte(hash, static_cast<std::uint8_t>(character));
    }
    hash_color(hash, seed.color_primary);
    hash_color(hash, seed.color_success);
    hash_color(hash, seed.color_warning);
    hash_color(hash, seed.color_error);
    hash_color(hash, seed.color_info);
    hash_optional_color(hash, seed.color_link);
    hash_integer(hash, seed.font_family);
    hash_integer(hash, seed.font_family_code);
    hash_integer(hash, seed.font_size);
    hash_float(hash, seed.line_width);
    hash_float(hash, seed.border_radius);
    hash_float(hash, seed.size_unit);
    hash_float(hash, seed.size_step);
    hash_float(hash, seed.size_popup_arrow);
    hash_float(hash, seed.control_height);
    hash_integer(hash, seed.z_index_base);
    hash_integer(hash, seed.z_index_popup_base);
    hash_float(hash, seed.opacity_image);
    hash_float(hash, seed.motion_unit.count_milliseconds());
    hash_float(hash, seed.motion_base.count_milliseconds());
    hash_integer(hash, seed.wireframe);
    hash_integer(hash, seed.focus_outline);
    hash_integer(hash, seed.motion);

    const std::array map_colors{
        map.color_primary,        map.color_primary_hover, map.color_primary_active,
        map.color_primary_border, map.color_success,       map.color_warning,
        map.color_error,          map.color_error_hover,   map.color_error_active,
        map.color_info,           map.color_success_text,  map.color_warning_text,
        map.color_error_text,     map.color_link,          map.color_link_hover,
        map.color_link_active,    map.color_text_base,     map.color_background_base,
    };
    for (const Color color : map_colors) {
        hash_color(hash, color);
    }
    const std::array map_values{
        map.font_size_small,
        map.font_size,
        map.font_size_large,
        map.line_height_small,
        map.line_height,
        map.line_height_large,
        map.size_xs,
        map.size_small,
        map.size,
        map.size_large,
        map.control_height_small,
        map.control_height,
        map.control_height_large,
        map.border_radius_small,
        map.border_radius,
        map.border_radius_large,
    };
    for (const float value : map_values) {
        hash_float(hash, value);
    }
    hash_float(hash, map.motion_unit.count_milliseconds());
    hash_float(hash, map.motion_base.count_milliseconds());
    hash_integer(hash, map.motion);

    const std::array alias_colors{
        alias.color_text,
        alias.color_text_secondary,
        alias.color_text_disabled,
        alias.color_background_container,
        alias.color_background_elevated,
        alias.color_background_container_disabled,
        alias.color_border,
        alias.color_border_secondary,
        alias.color_split,
        alias.color_focus_outline,
    };
    for (const Color color : alias_colors) {
        hash_color(hash, color);
    }
    hash_float(hash, alias.line_width_focus);
    hash_float(hash, alias.focus_outline_offset);
    hash_float(hash, alias.opacity_loading);
    hash_shadow(hash, alias.box_shadow);
    hash_shadow(hash, alias.box_shadow_secondary);
    hash_shadow(hash, alias.box_shadow_tertiary);

    const std::array button_colors{
        button.default_color,
        button.default_background,
        button.default_border_color,
        button.default_hover_color,
        button.default_active_color,
        button.text_color,
        button.text_background,
        button.text_hover_color,
        button.text_active_color,
        button.text_hover_background,
        button.text_active_background,
        button.primary_color,
        button.primary_background,
        button.primary_hover_background,
        button.primary_active_background,
        button.danger_color,
        button.danger_background,
        button.danger_hover_background,
        button.danger_active_background,
        button.disabled_color,
        button.disabled_background,
        button.disabled_border_color,
    };
    for (const Color color : button_colors) {
        hash_color(hash, color);
    }
    const std::array button_values{
        button.control_height_small,
        button.control_height,
        button.control_height_large,
        button.padding_inline_small,
        button.padding_inline,
        button.padding_inline_large,
        button.content_font_size_small,
        button.content_font_size,
        button.content_font_size_large,
        button.content_line_height_small,
        button.content_line_height,
        button.content_line_height_large,
        button.border_radius_small,
        button.border_radius,
        button.border_radius_large,
        button.border_width,
        button.icon_gap,
        button.loading_indicator_size,
        button.loading_opacity,
    };
    for (const float value : button_values) {
        hash_float(hash, value);
    }
    hash_shadow(hash, button.default_shadow);
    hash_shadow(hash, button.primary_shadow);
    hash_shadow(hash, button.danger_shadow);
    hash_float(hash, button.dash_length);
    hash_float(hash, button.dash_gap);
    hash_float(hash, button.wave_spread);
    hash_float(hash, button.wave_width);
    hash_float(hash, button.wave_opacity);
    for (const auto& palette : button.variants.colors) {
        for (const auto color : palette.values()) {
            hash_color(hash, color);
        }
        hash_shadow(hash, palette.shadow);
    }
    for (const auto color : button.variants.values()) {
        hash_color(hash, color);
    }
    hash_color(hash, text.color);
    hash_integer(hash, text.font_family);
    hash_integer(hash, text.font_weight);
    hash_float(hash, text.font_size);
    hash_float(hash, text.line_height);
    hash_color(hash, switch_token.handle_background);
    for (const float value :
         {switch_token.track_height, switch_token.track_height_small, switch_token.track_min_width,
          switch_token.track_min_width_small, switch_token.track_padding, switch_token.handle_size,
          switch_token.handle_size_small, switch_token.inner_min_margin, switch_token.inner_max_margin,
          switch_token.inner_min_margin_small, switch_token.inner_max_margin_small, switch_token.content_font_size,
          switch_token.loading_opacity, switch_token.wave_spread, switch_token.wave_width, switch_token.wave_opacity,
          switch_token.focus_width, switch_token.focus_offset}) {
        hash_float(hash, value);
    }
    hash_shadow(hash, switch_token.handle_shadow);
    for (const auto color : switch_token.colors()) {
        hash_color(hash, color);
    }
    for (const auto value : checkbox.metrics()) {
        hash_float(hash, value);
    }
    for (const auto value : checkbox.effects()) {
        hash_float(hash, value);
    }
    for (const auto value : checkbox.colors()) {
        hash_color(hash, value);
    }
    for (const auto value : radio.metrics()) {
        hash_float(hash, value);
    }
    for (const auto value : radio.effects()) {
        hash_float(hash, value);
    }
    for (const auto value : radio.colors()) {
        hash_color(hash, value);
    }
    hash_typography(hash, typography);
    hash_divider(hash, divider);
    for (auto value : slider.metrics.values()) {
        hash_float(hash, value);
    }
    for (auto value : slider.colors.values()) {
        hash_color(hash, value);
    }
    hash_color(hash, tooltip.background);
    hash_color(hash, tooltip.text);
    for (auto value : tooltip.metrics()) {
        hash_float(hash, value);
    }
    hash_float(hash, tooltip.font_size);
    hash_float(hash, tooltip.line_height);
    hash_integer(hash, tooltip.z_index_popup);
    hash_shadow(hash, tooltip.shadow);
    for (const auto color : select.colors.values()) {
        hash_color(hash, color);
    }
    for (const auto value : select.metrics.values()) {
        hash_float(hash, value);
    }
    hash_integer(hash, select.typography.font_family);
    hash_float(hash, select.typography.font_size);
    hash_float(hash, select.typography.line_height);
    hash_integer(hash, select.typography.font_weight);
    hash_integer(hash, select.typography.selected_font_weight);
    hash_integer(hash, select.z_index_popup);
    hash_shadow(hash, select.shadow);
    for (const auto color : card.colors.values()) {
        hash_color(hash, color);
    }
    for (const auto value : card.metrics.values()) {
        hash_float(hash, value);
    }
    const auto& card_fonts = card.typography;
    hash_integer(hash, card_fonts.font_family);
    for (const auto value :
         {card_fonts.font_size, card_fonts.line_height, card_fonts.header_font_size, card_fonts.header_line_height,
          card_fonts.header_font_size_small, card_fonts.header_line_height_small}) {
        hash_float(hash, value);
    }
    hash_integer(hash, card_fonts.font_weight);
    hash_integer(hash, card_fonts.header_font_weight);
    hash_shadow(hash, card.effects.shadow);
    hash_shadow(hash, card.effects.hover_shadow);
    for (const auto color : tabs.colors.values()) {
        hash_color(hash, color);
    }
    for (const auto value : tabs.metrics.values()) {
        hash_float(hash, value);
    }
    for (const auto value : tabs.typography.values()) {
        hash_float(hash, value);
    }
    hash_integer(hash, tabs.typography.font_family);
    hash_integer(hash, tabs.typography.font_weight);
    for (const auto value : tabs.effects.values()) {
        hash_float(hash, value);
    }
    for (const auto color : modal.colors.values()) {
        hash_color(hash, color);
    }
    for (float value : modal.metrics.values()) {
        hash_float(hash, value);
    }
    for (float value : modal.typography.values()) {
        hash_float(hash, value);
    }
    hash_integer(hash, modal.typography.font_family);
    hash_integer(hash, modal.typography.font_weight);
    hash_integer(hash, modal.typography.title_font_weight);
    for (float value : modal.effects.values()) {
        hash_float(hash, value);
    }
    hash_float(hash, modal.effects.mask_blur_sigma);
    hash_shadow(hash, modal.effects.shadow);
    hash_integer(hash, modal.z_index_popup);
    for (const auto color : drawer.colors.values()) {
        hash_color(hash, color);
    }
    hash_color(hash, drawer.border);
    for (float value : drawer.metrics.values()) {
        hash_float(hash, value);
    }
    for (float value : drawer.typography.values()) {
        hash_float(hash, value);
    }
    hash_integer(hash, drawer.typography.font_family);
    hash_integer(hash, drawer.typography.font_weight);
    hash_integer(hash, drawer.typography.title_font_weight);
    for (float value : drawer.effects.values()) {
        hash_float(hash, value);
    }
    hash_shadow(hash, drawer.effects.shadow);
    hash_integer(hash, drawer.z_index_popup);
    for (const auto color : menu.colors.values()) {
        hash_color(hash, color);
    }
    for (const auto color : menu.light_colors.values()) {
        hash_color(hash, color);
    }
    for (const auto color : menu.dark_colors.values()) {
        hash_color(hash, color);
    }
    for (float value : menu.metrics.values()) {
        hash_float(hash, value);
    }
    hash_integer(hash, menu.typography.font_family);
    hash_integer(hash, menu.typography.font_weight);
    hash_float(hash, menu.typography.font_size);
    hash_float(hash, menu.typography.line_height);
    hash_color(hash, dropdown.background);
    for (float value : dropdown.metrics.values()) {
        hash_float(hash, value);
    }
    hash_shadow(hash, dropdown.shadow);
    hash_integer(hash, dropdown.z_index_popup);
    for (const auto& size : input.sizes) {
        hash_float(hash, size.control_height);
        hash_float(hash, size.font_size);
        hash_float(hash, size.line_height);
        hash_float(hash, size.padding_inline);
        hash_float(hash, size.padding_block);
        hash_float(hash, size.border_radius);
    }
    hash_float(hash, input.border_width);
    hash_float(hash, input.affix_padding);
    hash_float(hash, input.focus_width);
    for (const bool explicit_padding : input.padding_block_explicit) {
        hash_integer(hash, explicit_padding);
    }
    hash_integer(hash, input.small_font_explicit);
    for (const auto color : input.colors.values()) {
        hash_color(hash, color);
    }
    hash_shadow(hash, input.active_shadow);
    hash_shadow(hash, input.error_active_shadow);
    hash_shadow(hash, input.warning_active_shadow);
    for (auto color : popconfirm.colors()) {
        hash_color(hash, color);
    }
    for (auto value : popconfirm.metrics()) {
        hash_float(hash, value);
    }
    hash_integer(hash, popconfirm.font_family);
    hash_float(hash, popconfirm.font_size);
    hash_float(hash, popconfirm.line_height);
    hash_integer(hash, popconfirm.font_weight);
    hash_integer(hash, popconfirm.title_font_weight);
    hash_integer(hash, popconfirm.z_index_popup);
    hash_shadow(hash, popconfirm.shadow);
    for (const ThemeAlgorithm algorithm : algorithms) {
        hash_integer(hash, algorithm);
    }
    return hash;
}

} // namespace

Color detail::palette_lightest(Color primary) {
    const auto color = palette_variant(primary, 5, true);
    return Color(color.red(), color.green(), color.blue(), primary.alpha());
}

Color detail::semantic_status_background(const ThemeSnapshot& theme, InputStatus status) {
    const auto base = status == InputStatus::Error ? theme.seed().color_error : theme.seed().color_warning;
    const bool dark = detail::uses_dark_palette(theme.algorithms());
    return dark ? mix(Color::rgba8(20, 20, 20), palette_variant(base, 2, false), 0.15F)
                : palette_variant(base, 5, true);
}

ThemeSnapshot::ThemeSnapshot(
    FloatButtonThemeToken&& float_button, AntDesignDefaultSeed&& seed, ThemeMapToken&& map, ThemeAliasToken&& alias,
    ButtonThemeToken&& button, TextThemeToken&& text, SwitchThemeToken&& switch_token, CheckboxThemeToken&& checkbox,
    RadioThemeToken&& radio, TypographyThemeToken&& typography, DividerThemeToken&& divider, SliderThemeToken&& slider,
    TooltipThemeToken&& tooltip, SelectThemeToken&& select, CardThemeToken&& card, TabsThemeToken&& tabs,
    ModalThemeToken&& modal, DrawerThemeToken&& drawer, PopconfirmThemeToken&& popconfirm, MenuThemeToken&& menu,
    DropdownThemeToken&& dropdown, std::shared_ptr<const detail::InputTokenSet> input,
    std::vector<ThemeAlgorithm> algorithms, TagThemeToken&& tag, BadgeThemeToken&& badge, AlertThemeToken&& alert,
    SpinThemeToken&& spin, ProgressThemeToken&& progress, InputNumberThemeToken&& input_number,
    PaginationThemeToken&& pagination, TableThemeToken&& table, CollapseThemeToken&& collapse,
    SegmentedThemeToken&& segmented, EmptyThemeToken&& empty, ResultThemeToken&& result,
    DatePickerThemeToken&& date_picker, FormThemeToken&& form, BreadcrumbThemeToken&& breadcrumb,
    AnchorThemeToken&& anchor, TransferThemeToken&& transfer, ColorPickerThemeToken&& color_picker,
    CascaderThemeToken&& cascader, StepsThemeToken&& steps, std::shared_ptr<const TimePickerThemeToken> time_picker,
    std::shared_ptr<const SkeletonThemeToken> skeleton, DescriptionsThemeToken&& descriptions,
    std::shared_ptr<const PopoverThemeToken> popover, std::shared_ptr<const NoticeThemeToken> message,
    std::shared_ptr<const NoticeThemeToken> notification, std::shared_ptr<const TimelineThemeToken> timeline,
    std::shared_ptr<const AvatarThemeToken> avatar, std::shared_ptr<const RateThemeToken> rate,
    std::shared_ptr<const StatisticThemeToken> statistic, std::shared_ptr<const TreeThemeToken> tree,
    std::shared_ptr<const AutoCompleteThemeToken> auto_complete,
    std::shared_ptr<const TreeSelectThemeToken> tree_select, std::shared_ptr<const LayoutThemeToken> layout,
    std::shared_ptr<const SplitterThemeToken> splitter, std::shared_ptr<const MentionsThemeToken> mentions,
    ImageThemeToken&& image, UploadThemeToken&& upload, CalendarThemeToken&& calendar, CarouselThemeToken&& carousel,
    QRCodeThemeToken&& qrcode, WatermarkThemeToken&& watermark, BorderBeamThemeToken&& border_beam,
    AffixThemeToken&& affix, TourThemeToken&& tour)
    : seed_(std::move(seed)), map_(std::move(map)), alias_(std::move(alias)), button_(std::move(button)),
      text_(std::move(text)), switch_token_(std::move(switch_token)), checkbox_(std::move(checkbox)),
      radio_(std::move(radio)), typography_(std::move(typography)), float_button_(std::move(float_button)),
      divider_(std::move(divider)), slider_(std::move(slider)), tooltip_(std::move(tooltip)),
      select_(std::move(select)), card_(std::move(card)), tabs_(std::move(tabs)), segmented_(std::move(segmented)),
      date_picker_(std::move(date_picker)), calendar_(std::move(calendar)), carousel_(std::move(carousel)),
      qrcode_(std::move(qrcode)), watermark_(std::move(watermark)), border_beam_(std::move(border_beam)),
      affix_(std::move(affix)), form_(std::move(form)), breadcrumb_(std::move(breadcrumb)), anchor_(std::move(anchor)),
      transfer_(std::move(transfer)), image_(std::move(image)), upload_(std::move(upload)),
      color_picker_(std::move(color_picker)), cascader_(std::move(cascader)), steps_(std::move(steps)),
      time_picker_(std::move(time_picker)), skeleton_(std::move(skeleton)), timeline_(std::move(timeline)),
      avatar_(std::move(avatar)), rate_(std::move(rate)), statistic_(std::move(statistic)), tree_(std::move(tree)),
      auto_complete_(std::move(auto_complete)), tree_select_(std::move(tree_select)), layout_(std::move(layout)),
      splitter_(std::move(splitter)), mentions_(std::move(mentions)),
      tour_(std::make_shared<const TourThemeToken>(std::move(tour))), descriptions_(std::move(descriptions)),
      popover_(std::move(popover)), message_(std::move(message)), notification_(std::move(notification)),
      modal_(std::move(modal)), tag_(std::move(tag)), badge_(std::move(badge)), drawer_(std::move(drawer)),
      popconfirm_(std::move(popconfirm)), alert_(std::move(alert)), spin_(std::move(spin)),
      progress_(std::move(progress)), menu_(std::move(menu)), dropdown_(std::move(dropdown)),
      input_number_(std::move(input_number)), pagination_(std::move(pagination)), table_(std::move(table)),
      collapse_(std::move(collapse)), empty_(std::move(empty)), result_(std::move(result)), input_(std::move(input)),
      algorithms_(std::move(algorithms)) {
    identity_ = snapshot_identity(seed_, map_, alias_, button_, text_, switch_token_, checkbox_, radio_, typography_,
                                  divider_, slider_, tooltip_, select_, card_, tabs_, modal_, drawer_, popconfirm_,
                                  menu_, dropdown_, *input_, algorithms_);
    std::ostringstream status_json;
    status_json.imbue(std::locale::classic());
    status_json << std::fixed << std::setprecision(6);
    status_json << ",\"tag\":{\"colors\":[";
    bool first = true;
    const auto color = [&](Color c) {
        if (!first) {
            status_json << ',';
        }
        first = false;
        append_color(status_json, c);
        hash_color(identity_, c);
    };
    const auto palette = [&](const TagPalette& p) {
        color(p.background);
        color(p.border);
        color(p.text);
    };
    palette(tag_.colors.normal);
    for (const auto& p : tag_.colors.presets) {
        palette(p);
    }
    for (const auto& p : tag_.colors.statuses) {
        palette(p);
    }
    const auto& c = tag_.colors;
    for (Color v : {c.primary, c.primary_hover, c.primary_active, c.checked_text, c.hover_background,
                    c.disabled_background, c.disabled_text, c.close, c.close_hover, c.focus}) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    const auto metric = [&](float v) {
        if (!first) {
            status_json << ',';
        }
        first = false;
        status_json << v;
        hash_float(identity_, v);
    };
    for (float v : tag_.metrics.values()) {
        metric(v);
    }
    hash_integer(identity_, tag_.metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(tag_.metrics.font_family) << "},\"badge\":{\"colors\":[";
    first = true;
    for (Color v : {badge_.colors.background, badge_.colors.count_text, badge_.colors.text, badge_.colors.outline}) {
        color(v);
    }
    for (Color v : badge_.colors.statuses) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (float v : badge_.metrics.values()) {
        metric(v);
    }
    hash_integer(identity_, badge_.metrics.font_family);
    hash_integer(identity_, badge_.metrics.font_weight);
    status_json << "],\"fontFamily\":" << static_cast<int>(badge_.metrics.font_family)
                << ",\"fontWeight\":" << badge_.metrics.font_weight << '}';
    status_json << ",\"alert\":{\"colors\":[";
    first = true;
    for (const auto& p : alert_.colors.statuses) {
        color(p.background);
        color(p.border);
        color(p.icon);
    }
    for (auto entry : {alert_.colors.message, alert_.colors.description, alert_.colors.close, alert_.colors.close_hover,
                       alert_.colors.focus}) {
        color(entry);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (float v : alert_.metrics.values()) {
        metric(v);
    }
    hash_integer(identity_, alert_.metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(alert_.metrics.font_family) << "},\"spin\":{\"colors\":[";
    first = true;
    color(spin_.colors.indicator);
    color(spin_.colors.mask);
    status_json << "],\"metrics\":[";
    first = true;
    for (float v : spin_.metrics.values()) {
        metric(v);
    }
    hash_integer(identity_, spin_.metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(spin_.metrics.font_family) << "},\"progress\":{\"colors\":[";
    first = true;
    for (auto entry : {progress_.colors.normal, progress_.colors.success, progress_.colors.exception,
                       progress_.colors.remaining, progress_.colors.text}) {
        color(entry);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (float v : progress_.metrics.values()) {
        metric(v);
    }
    hash_integer(identity_, progress_.metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(progress_.metrics.font_family) << '}';
    status_json << ",\"inputNumber\":{\"colors\":[";
    first = true;
    for (const auto v : input_number_.colors()) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (const auto v : input_number_.metrics()) {
        metric(v);
    }
    status_json << "]}";
    status_json << ",\"pagination\":{\"colors\":[";
    first = true;
    for (auto value : pagination_.colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (float value : pagination_.metrics.values()) {
        metric(value);
    }
    status_json << "]},\"table\":{\"colors\":[";
    first = true;
    for (auto value : table_.colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (float value : table_.metrics.values()) {
        metric(value);
    }
    status_json << "]}";
    status_json << ",\"empty\":{\"colors\":[";
    first = true;
    for (auto value : empty_.colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (float value : empty_.metrics.values()) {
        metric(value);
    }
    hash_integer(identity_, empty_.metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(empty_.metrics.font_family) << '}';
    status_json << ",\"result\":{\"colors\":[";
    first = true;
    for (auto value : result_.colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (float value : result_.metrics.values()) {
        metric(value);
    }
    hash_integer(identity_, result_.metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(result_.metrics.font_family) << '}';
    status_json << ",\"collapse\":{\"colors\":[";
    first = true;
    for (auto entry : collapse_.colors.values()) {
        color(entry);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto value : collapse_.metrics.values()) {
        metric(value);
    }
    status_json << "],\"typography\":[";
    first = true;
    for (auto value : collapse_.typography.values()) {
        metric(value);
    }
    hash_integer(identity_, collapse_.typography.font_family);
    hash_integer(identity_, collapse_.typography.font_weight);
    status_json << "],\"fontFamily\":" << static_cast<int>(collapse_.typography.font_family)
                << ",\"fontWeight\":" << collapse_.typography.font_weight << ",\"effects\":[";
    first = true;
    for (auto value : collapse_.effects.values()) {
        metric(value);
    }
    status_json << "]}";
    status_json << ",\"segmented\":{\"colors\":[";
    first = true;
    for (auto v : segmented_.colors.values()) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto v : segmented_.metrics.values()) {
        metric(v);
    }
    hash_integer(identity_, segmented_.metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(segmented_.metrics.font_family) << ",\"effects\":[";
    first = true;
    metric(segmented_.effects.focus_width);
    metric(segmented_.effects.focus_offset);
    status_json << "],\"shadow\":[";
    for (std::size_t i = 0; i < segmented_.effects.selected_shadow.size(); ++i) {
        if (i) {
            status_json << ',';
        }
        const auto& shadow = segmented_.effects.selected_shadow[i];
        status_json << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
                    << shadow.blur << ',' << shadow.spread << ',';
        append_color(status_json, shadow.color);
        status_json << ']';
    }
    status_json << "]}";
    hash_shadow(identity_, segmented_.effects.selected_shadow);
    status_json << ",\"datePicker\":{\"colors\":[";
    first = true;
    for (auto v : date_picker_.colors.values()) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto v : date_picker_.metrics.values()) {
        metric(v);
    }
    hash_integer(identity_, date_picker_.metrics.font_family);
    hash_integer(identity_, date_picker_.z_index_popup);
    hash_shadow(identity_, date_picker_.shadow);
    status_json << "],\"fontFamily\":" << static_cast<int>(date_picker_.metrics.font_family)
                << ",\"zIndexPopup\":" << date_picker_.z_index_popup << ",\"shadow\":[";
    for (std::size_t i = 0; i < date_picker_.shadow.size(); ++i) {
        if (i) {
            status_json << ',';
        }
        const auto& shadow = date_picker_.shadow[i];
        status_json << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
                    << shadow.blur << ',' << shadow.spread << ',';
        first = true;
        color(shadow.color);
        status_json << ']';
    }
    status_json << "]}";
    status_json << ",\"form\":{\"colors\":[";
    first = true;
    for (auto value : form_.colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto value : form_.metrics.values()) {
        metric(value);
    }
    hash_integer(identity_, form_.metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(form_.metrics.font_family) << '}';
    status_json << ",\"breadcrumb\":{\"colors\":[";
    first = true;
    for (auto v : breadcrumb_.colors.values()) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto v : breadcrumb_.metrics.values()) {
        metric(v);
    }
    hash_integer(identity_, breadcrumb_.metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(breadcrumb_.metrics.font_family) << ",\"effects\":[";
    first = true;
    metric(breadcrumb_.effects.focus_width);
    metric(breadcrumb_.effects.focus_offset);
    status_json << "]}";
    status_json << ",\"colorPicker\":{\"colors\":[";
    first = true;
    for (auto v : color_picker_.colors()) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto v : color_picker_.metrics()) {
        metric(v);
    }
    status_json << "]}";
    status_json << ",\"transfer\":{\"colors\":[";
    first = true;
    for (auto v : transfer_.colors.values()) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto v : transfer_.metrics.values()) {
        metric(v);
    }
    status_json << "],\"typography\":[";
    first = true;
    metric(transfer_.typography.font_size);
    metric(transfer_.typography.line_height);
    hash_integer(identity_, transfer_.typography.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(transfer_.typography.font_family) << ",\"effects\":[";
    first = true;
    metric(transfer_.effects.focus_width);
    metric(transfer_.effects.focus_offset);
    hash_integer(identity_, transfer_.order);
    status_json << "],\"order\":" << transfer_.order << '}';
    status_json << ",\"image\":{\"colors\":[";
    first = true;
    for (auto v : image_.colors.values()) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto v : image_.metrics.values()) {
        metric(v);
    }
    status_json << "],\"typography\":[";
    first = true;
    metric(image_.typography.font_size);
    metric(image_.typography.line_height);
    hash_integer(identity_, image_.typography.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(image_.typography.font_family) << ",\"effects\":[";
    first = true;
    metric(image_.effects.focus_width);
    metric(image_.effects.focus_offset);
    hash_integer(identity_, image_.order);
    status_json << "],\"order\":" << image_.order << '}';
    status_json << ",\"upload\":{\"colors\":[";
    first = true;
    for (auto v : upload_.colors.values()) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto v : upload_.metrics.values()) {
        metric(v);
    }
    status_json << "],\"typography\":[";
    first = true;
    metric(upload_.typography.font_size);
    metric(upload_.typography.line_height);
    hash_integer(identity_, upload_.typography.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(upload_.typography.font_family) << ",\"effects\":[";
    first = true;
    metric(upload_.effects.focus_width);
    metric(upload_.effects.focus_offset);
    hash_integer(identity_, upload_.order);
    status_json << "],\"order\":" << upload_.order << '}';
    status_json << ",\"anchor\":{\"colors\":[";
    first = true;
    for (auto v : anchor_.colors.values()) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto v : anchor_.metrics.values()) {
        metric(v);
    }
    hash_integer(identity_, anchor_.metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(anchor_.metrics.font_family) << ",\"effects\":[";
    first = true;
    metric(anchor_.effects.focus_width);
    metric(anchor_.effects.focus_offset);
    status_json << "]}";
    status_json << ",\"cascader\":{\"colors\":[";
    first = true;
    for (auto v : cascader_.colors.values()) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto v : cascader_.metrics.values()) {
        metric(v);
    }
    status_json << "],\"typography\":[";
    first = true;
    for (auto v : cascader_.typography.values()) {
        metric(v);
    }
    status_json << "],\"effects\":[";
    first = true;
    for (auto v : cascader_.effects.values()) {
        metric(v);
    }
    hash_integer(identity_, cascader_.typography.font_family);
    hash_integer(identity_, cascader_.typography.font_weight);
    hash_integer(identity_, cascader_.typography.selected_font_weight);
    hash_integer(identity_, cascader_.z_index_popup);
    hash_shadow(identity_, cascader_.shadow);
    status_json << "],\"fontFamily\":" << static_cast<int>(cascader_.typography.font_family)
                << ",\"fontWeight\":" << cascader_.typography.font_weight
                << ",\"selectedFontWeight\":" << cascader_.typography.selected_font_weight
                << ",\"zIndexPopup\":" << cascader_.z_index_popup << ",\"shadow\":[";
    for (std::size_t i = 0; i < cascader_.shadow.size(); ++i) {
        if (i) {
            status_json << ',';
        }
        const auto& v = cascader_.shadow[i];
        status_json << '[' << static_cast<int>(v.kind) << ',' << v.offset.x << ',' << v.offset.y << ',' << v.blur << ','
                    << v.spread << ',';
        append_color(status_json, v.color);
        status_json << ']';
    }
    status_json << "]}";
    status_json << ",\"steps\":{\"colors\":[";
    first = true;
    for (auto v : steps_.colors.values()) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto v : steps_.metrics.values()) {
        metric(v);
    }
    hash_integer(identity_, steps_.metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(steps_.metrics.font_family) << ",\"effects\":[";
    first = true;
    metric(steps_.effects.focus_width);
    metric(steps_.effects.focus_offset);
    status_json << "]}";
    status_json << ",\"timePicker\":{\"colors\":[";
    first = true;
    for (const auto value : time_picker_->colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (const auto value : time_picker_->metrics.values()) {
        metric(value);
    }
    hash_integer(identity_, time_picker_->metrics.font_family);
    hash_integer(identity_, time_picker_->z_index_popup);
    hash_shadow(identity_, time_picker_->effects.shadow);
    status_json << "],\"fontFamily\":" << static_cast<int>(time_picker_->metrics.font_family)
                << ",\"zIndexPopup\":" << time_picker_->z_index_popup << ",\"shadow\":[";
    for (std::size_t i = 0; i < time_picker_->effects.shadow.size(); ++i) {
        if (i) {
            status_json << ',';
        }
        const auto& shadow = time_picker_->effects.shadow[i];
        status_json << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
                    << shadow.blur << ',' << shadow.spread << ',';
        append_color(status_json, shadow.color);
        status_json << ']';
    }
    status_json << "]}";
    status_json << ",\"skeleton\":{\"colors\":[";
    first = true;
    color(skeleton_->colors.background);
    color(skeleton_->colors.gradient_to);
    color(skeleton_->colors.image);
    status_json << "],\"metrics\":[";
    first = true;
    for (const auto value : skeleton_->metrics.values()) {
        metric(value);
    }
    status_json << "]}";
    status_json << ",\"descriptions\":{\"colors\":[";
    first = true;
    for (auto value : descriptions_.colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto value : descriptions_.metrics.values()) {
        metric(value);
    }
    hash_integer(identity_, descriptions_.metrics.font_family);
    hash_integer(identity_, descriptions_.metrics.title_font_weight);
    status_json << "],\"fontFamily\":" << static_cast<int>(descriptions_.metrics.font_family)
                << ",\"titleFontWeight\":" << descriptions_.metrics.title_font_weight << '}';
    status_json << ",\"popover\":{\"colors\":[";
    first = true;
    for (auto value : popover_->colors()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    const auto popover_metrics = popover_->metrics();
    // Preserve the established seven metrics plus typography prefix in JSON.
    constexpr std::size_t established_popover_metrics = 7;
    for (std::size_t i = 0; i < established_popover_metrics; ++i) {
        metric(popover_metrics[i]);
    }
    metric(popover_->font_size);
    metric(popover_->line_height);
    for (std::size_t i = established_popover_metrics; i < popover_metrics.size(); ++i) {
        metric(popover_metrics[i]);
    }
    hash_integer(identity_, popover_->font_family);
    hash_integer(identity_, popover_->font_weight);
    hash_integer(identity_, popover_->title_font_weight);
    hash_integer(identity_, popover_->z_index_popup);
    hash_shadow(identity_, popover_->shadow);
    status_json << "],\"fontFamily\":" << static_cast<int>(popover_->font_family)
                << ",\"fontWeight\":" << popover_->font_weight << ",\"titleFontWeight\":" << popover_->title_font_weight
                << ",\"zIndexPopup\":" << popover_->z_index_popup << ",\"shadow\":[";
    for (std::size_t i = 0; i < popover_->shadow.size(); ++i) {
        if (i) {
            status_json << ',';
        }
        const auto& shadow = popover_->shadow[i];
        status_json << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
                    << shadow.blur << ',' << shadow.spread << ',';
        append_color(status_json, shadow.color);
        status_json << ']';
    }
    status_json << "]}";
    for (const auto pair : {std::pair{"message", message_.get()}, std::pair{"notification", notification_.get()}}) {
        const auto& t = *pair.second;
        status_json << ",\"" << pair.first << "\":{\"colors\":[";
        first = true;
        for (Color v : t.colors.values()) {
            color(v);
        }
        status_json << "],\"metrics\":[";
        first = true;
        for (float v : t.metrics.values()) {
            metric(v);
        }
        hash_integer(identity_, t.metrics.font_family);
        hash_integer(identity_, t.metrics.title_font_weight);
        hash_integer(identity_, t.z_index);
        hash_shadow(identity_, t.shadow);
        status_json << "],\"fontFamily\":" << static_cast<int>(t.metrics.font_family)
                    << ",\"titleFontWeight\":" << t.metrics.title_font_weight << ",\"zIndex\":" << t.z_index
                    << ",\"shadow\":[";
        first = true;
        for (std::size_t index = 0; index < t.shadow.size(); ++index) {
            const auto& shadow = t.shadow[index];
            if (!first) {
                status_json << ',';
            }
            first = false;
            status_json << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y
                        << ',' << shadow.blur << ',' << shadow.spread << ',';
            append_color(status_json, shadow.color);
            status_json << ']';
        }
        status_json << "]}";
    }
    status_json << ",\"splitter\":{\"colors\":[";
    first = true;
    for (auto value : splitter_->colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto value : splitter_->metrics.values()) {
        metric(value);
    }
    status_json << "]}";
    status_json << ",\"layout\":{\"colors\":[";
    first = true;
    for (auto value : layout_->colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto value : layout_->metrics.values()) {
        metric(value);
    }
    status_json << "]}";
    status_json << ",\"timeline\":{\"colors\":[";
    first = true;
    for (const auto value : timeline_->colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (const auto value : timeline_->metrics.values()) {
        metric(value);
    }
    hash_integer(identity_, timeline_->metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(timeline_->metrics.font_family) << '}';
    status_json << ",\"avatar\":{\"colors\":[";
    first = true;
    for (const auto value : avatar_->colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (const auto value : avatar_->metrics.values()) {
        metric(value);
    }
    hash_integer(identity_, avatar_->metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(avatar_->metrics.font_family) << '}';
    status_json << ",\"rate\":{\"colors\":[";
    first = true;
    for (const auto value : rate_->colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (const auto value : rate_->metrics.values()) {
        metric(value);
    }
    hash_integer(identity_, rate_->metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(rate_->metrics.font_family) << '}';
    status_json << ",\"statistic\":{\"colors\":[";
    first = true;
    for (const auto value : statistic_->colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (const auto value : statistic_->metrics.values()) {
        metric(value);
    }
    hash_integer(identity_, statistic_->metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(statistic_->metrics.font_family) << '}';
    status_json << ",\"tree\":{\"colors\":[";
    first = true;
    for (const auto value : tree_->colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (const auto value : tree_->metrics.values()) {
        metric(value);
    }
    hash_integer(identity_, tree_->metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(tree_->metrics.font_family) << '}';
    status_json << ",\"autoComplete\":{\"colors\":[";
    first = true;
    for (const auto value : auto_complete_->colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (const auto value : auto_complete_->metrics.values()) {
        metric(value);
    }
    metric(auto_complete_->typography.font_size);
    metric(auto_complete_->typography.line_height);
    hash_integer(identity_, auto_complete_->typography.font_family);
    hash_integer(identity_, auto_complete_->typography.font_weight);
    hash_integer(identity_, auto_complete_->typography.selected_font_weight);
    hash_integer(identity_, auto_complete_->z_index_popup);
    hash_shadow(identity_, auto_complete_->shadow);
    status_json << "],\"fontFamily\":" << static_cast<int>(auto_complete_->typography.font_family)
                << ",\"fontWeight\":" << auto_complete_->typography.font_weight
                << ",\"selectedFontWeight\":" << auto_complete_->typography.selected_font_weight
                << ",\"zIndexPopup\":" << auto_complete_->z_index_popup << ",\"shadow\":[";
    for (std::size_t i = 0; i < auto_complete_->shadow.size(); ++i) {
        if (i) {
            status_json << ',';
        }
        const auto& shadow = auto_complete_->shadow[i];
        status_json << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
                    << shadow.blur << ',' << shadow.spread << ',';
        append_color(status_json, shadow.color);
        status_json << ']';
    }
    status_json << "]}";
    status_json << ",\"mentions\":{\"colors\":[";
    first = true;
    for (const auto value : mentions_->colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (const auto value : mentions_->metrics.values()) {
        metric(value);
    }
    metric(mentions_->typography.font_size);
    metric(mentions_->typography.line_height);
    hash_integer(identity_, mentions_->typography.font_family);
    hash_integer(identity_, mentions_->typography.font_weight);
    hash_integer(identity_, mentions_->typography.selected_font_weight);
    hash_integer(identity_, mentions_->z_index_popup);
    hash_shadow(identity_, mentions_->shadow);
    status_json << "],\"fontFamily\":" << static_cast<int>(mentions_->typography.font_family)
                << ",\"fontWeight\":" << mentions_->typography.font_weight
                << ",\"selectedFontWeight\":" << mentions_->typography.selected_font_weight
                << ",\"zIndexPopup\":" << mentions_->z_index_popup << ",\"shadow\":[";
    for (std::size_t i = 0; i < mentions_->shadow.size(); ++i) {
        if (i) {
            status_json << ',';
        }
        const auto& shadow = mentions_->shadow[i];
        status_json << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
                    << shadow.blur << ',' << shadow.spread << ',';
        append_color(status_json, shadow.color);
        status_json << ']';
    }
    status_json << "],\"input\":[";
    first = true;
    metric(mentions_->input.input_line_height_small->value());
    metric(mentions_->input.input_line_height->value());
    metric(mentions_->input.input_line_height_large->value());
    color(*mentions_->input.disabled_background);
    metric(mentions_->input.control_height_small->value());
    metric(mentions_->input.control_height->value());
    metric(mentions_->input.control_height_large->value());
    color(*mentions_->input.color);
    color(*mentions_->input.placeholder_color);
    color(*mentions_->input.background);
    color(*mentions_->input.border_color);
    color(*mentions_->input.hover_border_color);
    color(*mentions_->input.active_border_color);
    color(*mentions_->input.hover_background);
    color(*mentions_->input.active_background);
    color(*mentions_->input.filled_background);
    color(*mentions_->input.filled_hover_background);
    color(*mentions_->input.error_background);
    color(*mentions_->input.error_hover_background);
    color(*mentions_->input.warning_background);
    color(*mentions_->input.warning_hover_background);
    color(*mentions_->input.error_color);
    color(*mentions_->input.warning_color);
    metric(mentions_->input.focus_width->value());
    color(*mentions_->input.selection_background);
    color(*mentions_->input.selection_color);
    color(*mentions_->input.caret_color);
    if (!first) {
        status_json << ',';
    }
    first = false;
    hash_shadow(identity_, *mentions_->input.active_shadow);
    status_json << '[';
    for (std::size_t i = 0; i < mentions_->input.active_shadow->size(); ++i) {
        if (i) {
            status_json << ',';
        }
        const auto& layer = (*mentions_->input.active_shadow)[i];
        status_json << '[' << static_cast<int>(layer.kind) << ',' << layer.offset.x << ',' << layer.offset.y << ','
                    << layer.blur << ',' << layer.spread << ',';
        append_color(status_json, layer.color);
        status_json << ']';
    }
    status_json << ']';
    if (!first) {
        status_json << ',';
    }
    first = false;
    hash_shadow(identity_, *mentions_->input.error_active_shadow);
    status_json << '[';
    for (std::size_t i = 0; i < mentions_->input.error_active_shadow->size(); ++i) {
        if (i) {
            status_json << ',';
        }
        const auto& layer = (*mentions_->input.error_active_shadow)[i];
        status_json << '[' << static_cast<int>(layer.kind) << ',' << layer.offset.x << ',' << layer.offset.y << ','
                    << layer.blur << ',' << layer.spread << ',';
        append_color(status_json, layer.color);
        status_json << ']';
    }
    status_json << ']';
    if (!first) {
        status_json << ',';
    }
    first = false;
    hash_shadow(identity_, *mentions_->input.warning_active_shadow);
    status_json << '[';
    for (std::size_t i = 0; i < mentions_->input.warning_active_shadow->size(); ++i) {
        if (i) {
            status_json << ',';
        }
        const auto& layer = (*mentions_->input.warning_active_shadow)[i];
        status_json << '[' << static_cast<int>(layer.kind) << ',' << layer.offset.x << ',' << layer.offset.y << ','
                    << layer.blur << ',' << layer.spread << ',';
        append_color(status_json, layer.color);
        status_json << ']';
    }
    status_json << ']';
    metric(mentions_->input.input_font_size->value());
    metric(mentions_->input.input_font_size_small->value());
    metric(mentions_->input.input_font_size_large->value());
    metric(mentions_->input.padding_inline->value());
    metric(mentions_->input.padding_inline_small->value());
    metric(mentions_->input.padding_inline_large->value());
    metric(mentions_->input.padding_block->value());
    metric(mentions_->input.padding_block_small->value());
    metric(mentions_->input.padding_block_large->value());
    metric(mentions_->input.border_radius->value());
    metric(mentions_->input.affix_padding->value());
    status_json << "]";
    status_json << ",\"input_seed\":[";
    first = true;
    color(*mentions_->input_seed.color_error);
    color(*mentions_->input_seed.color_warning);
    metric(mentions_->input_seed.line_width->value());
    status_json << "],\"input_alias\":[";
    first = true;
    color(*mentions_->input_alias.color_text_disabled);
    color(*mentions_->input_alias.color_border);
    status_json << "]}";
    status_json << ",\"treeSelect\":{\"colors\":[";
    first = true;
    for (const auto value : tree_select_->selector.colors()) {
        color(value);
    }
    for (const auto value : tree_select_->tree.colors.values()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (const auto value : tree_select_->selector.metrics()) {
        metric(value);
    }
    for (const auto value : tree_select_->tree.metrics.values()) {
        metric(value);
    }
    hash_integer(identity_, tree_select_->tree.metrics.font_family);
    hash_integer(identity_, tree_select_->selector.z_index_popup);
    hash_shadow(identity_, tree_select_->selector.shadow);
    status_json << "],\"fontFamily\":" << static_cast<int>(tree_select_->tree.metrics.font_family)
                << ",\"zIndexPopup\":" << tree_select_->selector.z_index_popup << ",\"shadow\":[";
    for (std::size_t i = 0; i < tree_select_->selector.shadow.size(); ++i) {
        if (i) {
            status_json << ',';
        }
        const auto& shadow = tree_select_->selector.shadow[i];
        status_json << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
                    << shadow.blur << ',' << shadow.spread << ',';
        append_color(status_json, shadow.color);
        status_json << ']';
    }
    status_json << "]}";
    status_json << ",\"floatButton\":{\"metrics\":[";
    first = true;
    for (const float value :
         {float_button_.size, float_button_.icon_size, float_button_.content_font_size, float_button_.border_radius,
          float_button_.gap, float_button_.inset_inline, float_button_.inset_block}) {
        metric(value);
    }
    status_json << "],\"colors\":[";
    first = true;
    for (const auto value : {float_button_.background, float_button_.primary_background, float_button_.color,
                             float_button_.primary_color}) {
        color(value);
    }
    hash_shadow(identity_, float_button_.shadow);
    status_json << "],\"shadow\":[";
    for (std::size_t index = 0; index < float_button_.shadow.size(); ++index) {
        if (index) {
            status_json << ',';
        }
        const auto& shadow = float_button_.shadow[index];
        status_json << '[' << static_cast<int>(shadow.kind) << ',' << shadow.offset.x << ',' << shadow.offset.y << ','
                    << shadow.blur << ',' << shadow.spread << ',';
        append_color(status_json, shadow.color);
        status_json << ']';
    }
    status_json << "]}";
    status_json << ",\"calendar\":{\"colors\":[";
    first = true;
    for (auto v : calendar_.colors.values()) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto v : calendar_.metrics.values()) {
        metric(v);
    }
    hash_integer(identity_, calendar_.metrics.font_family);
    hash_shadow(identity_, calendar_.shadow);
    status_json << "],\"fontFamily\":" << static_cast<int>(calendar_.metrics.font_family) << ",\"shadow\":[";
    for (std::size_t i = 0; i < calendar_.shadow.size(); ++i) {
        if (i) {
            status_json << ',';
        }
        const auto& layer = calendar_.shadow[i];
        status_json << '[' << static_cast<int>(layer.kind) << ',' << layer.offset.x << ',' << layer.offset.y << ','
                    << layer.blur << ',' << layer.spread << ',';
        append_color(status_json, layer.color);
        status_json << ']';
    }
    status_json << "]}";
    status_json << ",\"carousel\":{\"colors\":[";
    first = true;
    for (auto v : carousel_.colors.values()) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto v : carousel_.metrics.values()) {
        metric(v);
    }
    hash_integer(identity_, carousel_.metrics.font_family);
    hash_shadow(identity_, carousel_.shadow);
    status_json << "],\"fontFamily\":" << static_cast<int>(carousel_.metrics.font_family) << ",\"disabledOpacity\":";
    first = true;
    metric(carousel_.disabled_opacity);
    status_json << ",\"shadow\":[";
    for (std::size_t i = 0; i < carousel_.shadow.size(); ++i) {
        if (i) {
            status_json << ',';
        }
        const auto& layer = carousel_.shadow[i];
        status_json << '[' << static_cast<int>(layer.kind) << ',' << layer.offset.x << ',' << layer.offset.y << ','
                    << layer.blur << ',' << layer.spread << ',';
        append_color(status_json, layer.color);
        status_json << ']';
    }
    status_json << "]}";
    status_json << ",\"qrcode\":{\"colors\":[";
    first = true;
    for (auto v : qrcode_.colors.values()) {
        color(v);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto v : qrcode_.metrics.values()) {
        metric(v);
    }
    hash_integer(identity_, qrcode_.metrics.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(qrcode_.metrics.font_family) << '}';
    status_json << ",\"watermark\":{\"color\":[";
    first = true;
    color(watermark_.color);
    status_json << "],\"metrics\":[";
    first = true;
    metric(watermark_.font_size);
    metric(watermark_.line_height);
    metric(watermark_.image_opacity);
    hash_integer(identity_, watermark_.font_family);
    status_json << "],\"fontFamily\":" << static_cast<int>(watermark_.font_family) << '}';
    status_json << ",\"borderBeam\":{\"color\":[";
    first = true;
    color(border_beam_.color);
    status_json << "],\"metrics\":[";
    first = true;
    metric(border_beam_.width);
    metric(border_beam_.radius);
    metric(border_beam_.length);
    status_json << "]},\"affix\":{\"zIndex\":" << affix_.z_index << '}';
    hash_integer(identity_, affix_.z_index);
    status_json << ",\"tour\":{\"colors\":[";
    first = true;
    for (auto value : tour_->colors()) {
        color(value);
    }
    status_json << "],\"metrics\":[";
    first = true;
    for (auto value : tour_->metrics()) {
        metric(value);
    }
    hash_integer(identity_, tour_->z_index);
    status_json << "],\"zIndex\":" << tour_->z_index << '}';
    diagnostic_json_ = serialize_snapshot(seed_, map_, alias_, button_, text_, switch_token_, checkbox_, radio_,
                                          typography_, divider_, slider_, tooltip_, select_, card_, tabs_, modal_,
                                          drawer_, popconfirm_, menu_, dropdown_, *input_, algorithms_, identity_);
    diagnostic_json_.insert(diagnostic_json_.rfind('}'), status_json.str());
}

const PaginationThemeToken& ThemeSnapshot::pagination() const noexcept {
    return pagination_;
}

const TableThemeToken& ThemeSnapshot::table() const noexcept {
    return table_;
}

const AntDesignDefaultSeed& ThemeSnapshot::seed() const noexcept {
    return seed_;
}

const ThemeMapToken& ThemeSnapshot::map() const noexcept {
    return map_;
}

const ThemeAliasToken& ThemeSnapshot::alias() const noexcept {
    return alias_;
}

const ButtonThemeToken& ThemeSnapshot::button() const noexcept {
    return button_;
}

const TextThemeToken& ThemeSnapshot::text() const noexcept {
    return text_;
}

const SwitchThemeToken& ThemeSnapshot::switch_token() const noexcept {
    return switch_token_;
}

const CheckboxThemeToken& ThemeSnapshot::checkbox() const noexcept {
    return checkbox_;
}

const RadioThemeToken& ThemeSnapshot::radio() const noexcept {
    return radio_;
}

const TypographyThemeToken& ThemeSnapshot::typography() const noexcept {
    return typography_;
}

const DividerThemeToken& ThemeSnapshot::divider() const noexcept {
    return divider_;
}

const SliderThemeToken& ThemeSnapshot::slider() const noexcept {
    return slider_;
}

const TooltipThemeToken& ThemeSnapshot::tooltip() const noexcept {
    return tooltip_;
}

const SelectThemeToken& ThemeSnapshot::select() const noexcept {
    return select_;
}

const CardThemeToken& ThemeSnapshot::card() const noexcept {
    return card_;
}

const TabsThemeToken& ThemeSnapshot::tabs() const noexcept {
    return tabs_;
}

const MenuThemeToken& ThemeSnapshot::menu() const noexcept {
    return menu_;
}

const DropdownThemeToken& ThemeSnapshot::dropdown() const noexcept {
    return dropdown_;
}

const ModalThemeToken& ThemeSnapshot::modal() const noexcept {
    return modal_;
}

const DrawerThemeToken& ThemeSnapshot::drawer() const noexcept {
    return drawer_;
}

const PopconfirmThemeToken& ThemeSnapshot::popconfirm() const noexcept {
    return popconfirm_;
}

const PopoverThemeToken& ThemeSnapshot::popover() const noexcept {
    return *popover_;
}

std::span<const ThemeAlgorithm> ThemeSnapshot::algorithms() const noexcept {
    return algorithms_;
}

std::string_view ThemeSnapshot::source_version() const noexcept {
    return ant_design_version;
}

std::string_view ThemeSnapshot::source_commit() const noexcept {
    return ant_design_commit;
}

std::uint64_t ThemeSnapshot::identity() const noexcept {
    return identity_;
}

const std::string& ThemeSnapshot::diagnostic_json() const noexcept {
    return diagnostic_json_;
}

bool operator==(const ThemeSnapshot& left, const ThemeSnapshot& right) {
    return left.float_button_ == right.float_button_ && left.seed_ == right.seed_ && left.map_ == right.map_ &&
           left.alias_ == right.alias_ && left.button_ == right.button_ && left.text_ == right.text_ &&
           left.switch_token_ == right.switch_token_ && left.checkbox_ == right.checkbox_ &&
           left.radio_ == right.radio_ && left.typography_ == right.typography_ && left.divider_ == right.divider_ &&
           left.slider_ == right.slider_ && left.tooltip_ == right.tooltip_ && left.select_ == right.select_ &&
           left.card_ == right.card_ && left.tabs_ == right.tabs_ && left.modal_ == right.modal_ &&
           left.tag_ == right.tag_ && left.badge_ == right.badge_ && left.drawer_ == right.drawer_ &&
           left.popconfirm_ == right.popconfirm_ && left.alert_ == right.alert_ && left.spin_ == right.spin_ &&
           left.progress_ == right.progress_ && left.menu_ == right.menu_ && left.dropdown_ == right.dropdown_ &&
           *left.input_ == *right.input_ && left.algorithms_ == right.algorithms_ &&
           left.input_number_ == right.input_number_ && left.pagination_ == right.pagination_ &&
           left.table_ == right.table_ && left.empty_ == right.empty_ && left.result_ == right.result_ &&
           left.collapse_ == right.collapse_ && left.segmented_ == right.segmented_ &&
           left.date_picker_ == right.date_picker_ && left.form_ == right.form_ && left.anchor_ == right.anchor_ &&
           left.image_ == right.image_ && left.upload_ == right.upload_ && left.cascader_ == right.cascader_ &&
           left.transfer_ == right.transfer_ && left.color_picker_ == right.color_picker_ &&
           left.breadcrumb_ == right.breadcrumb_ && left.steps_ == right.steps_ &&
           *left.time_picker_ == *right.time_picker_ && *left.skeleton_ == *right.skeleton_ &&
           left.descriptions_ == right.descriptions_ && *left.popover_ == *right.popover_ &&
           *left.message_ == *right.message_ && *left.notification_ == *right.notification_ &&
           *left.timeline_ == *right.timeline_ && *left.avatar_ == *right.avatar_ && *left.rate_ == *right.rate_ &&
           *left.statistic_ == *right.statistic_ && *left.tree_ == *right.tree_ &&
           *left.auto_complete_ == *right.auto_complete_ && *left.tree_select_ == *right.tree_select_ &&
           *left.layout_ == *right.layout_ && *left.splitter_ == *right.splitter_ &&
           *left.mentions_ == *right.mentions_ && left.calendar_ == right.calendar_ &&
           left.carousel_ == right.carousel_ && left.qrcode_ == right.qrcode_ && left.watermark_ == right.watermark_ &&
           left.border_beam_ == right.border_beam_ && left.affix_ == right.affix_ && *left.tour_ == *right.tour_;
}

const ThemeConfig& detail::default_theme_config() {
    // Keep the root-mount fix independent; public no-argument calls also need
    // to avoid a full config for every Debug caller expression.
    static const ThemeConfig config;
    return config;
}

namespace {

struct ResolveState final {
    AntDesignDefaultSeed seed;
    ThemeMapToken map;
    ThemeAliasToken alias;
    std::vector<ThemeAlgorithm> algorithms;
    FloatButtonThemeToken float_button;
    ButtonThemeToken button;
    TextThemeToken text;
    detail::InputTokenSet input;
    SwitchThemeToken switch_token;
    CheckboxThemeToken checkbox;
    RadioThemeToken radio;
    TypographyThemeToken typography;
    DividerThemeToken divider;
    SliderThemeToken slider;
    TooltipThemeToken tooltip;
    SelectThemeToken select;
    CardThemeToken card;
    TabsThemeToken tabs;
    CollapseThemeToken collapse;
    ModalThemeToken modal;
    TagThemeToken tag;
    BadgeThemeToken badge;
    DrawerThemeToken drawer;
    PopconfirmThemeToken popconfirm;
    AlertThemeToken alert;
    SpinThemeToken spin;
    ProgressThemeToken progress;
    MenuThemeToken menu;
    DropdownThemeToken dropdown;
    InputNumberThemeToken input_number;
    PaginationThemeToken pagination;
    TableThemeToken table;
    EmptyThemeToken empty;
    ResultThemeToken result;
    SegmentedThemeToken segmented;
    DatePickerThemeToken date_picker;
    FormThemeToken form;
    BreadcrumbThemeToken breadcrumb;
    AnchorThemeToken anchor;
    TransferThemeToken transfer;
    ImageThemeToken image;
    UploadThemeToken upload;
    ColorPickerThemeToken color_picker;
    CascaderThemeToken cascader;
    StepsThemeToken steps;
    std::shared_ptr<TimePickerThemeToken> time_picker;
    std::shared_ptr<SkeletonThemeToken> skeleton;
    DescriptionsThemeToken descriptions;
    std::shared_ptr<PopoverThemeToken> popover;
    std::shared_ptr<NoticeThemeToken> message;
    std::shared_ptr<NoticeThemeToken> notification;
    std::shared_ptr<TimelineThemeToken> timeline;
    std::shared_ptr<AvatarThemeToken> avatar;
    std::shared_ptr<RateThemeToken> rate;
    std::shared_ptr<StatisticThemeToken> statistic;
    std::shared_ptr<TreeThemeToken> tree;
    std::shared_ptr<AutoCompleteThemeToken> auto_complete;
    std::shared_ptr<TreeSelectThemeToken> tree_select;
    std::shared_ptr<LayoutThemeToken> layout;
    std::shared_ptr<SplitterThemeToken> splitter;
    std::shared_ptr<MentionsThemeToken> mentions;
    CalendarThemeToken calendar;
    CarouselThemeToken carousel;
    QRCodeThemeToken qrcode;
    WatermarkThemeToken watermark;
    BorderBeamThemeToken border_beam;
    AffixThemeToken affix;
    TourThemeToken tour;
};

} // namespace

ThemeSnapshot resolve_theme(const ThemeConfig& config, const ThemeSnapshot* parent) {
    const auto workspace = std::make_unique<ResolveState>();
    auto& seed = workspace->seed;
    seed = parent != nullptr && config.inherit ? parent->seed() : ant_design_default_seed();
    apply_seed_override(seed, config.seed);

    auto& algorithms = workspace->algorithms;
    algorithms = config.algorithms;
    if (algorithms.empty()) {
        if (parent != nullptr && config.inherit) {
            algorithms.assign(parent->algorithms().begin(), parent->algorithms().end());
        } else {
            algorithms.push_back(ThemeAlgorithm::Default);
        }
    }
    if (algorithms.size() > 8) {
        throw std::invalid_argument("theme algorithm chain exceeds eight entries");
    }

    auto& map = workspace->map;
    map = derive_map(seed, algorithms);
    auto& alias = workspace->alias;
    alias = derive_alias(seed, map, algorithms);
    if (parent != nullptr && config.inherit && config.seed == SeedTokenOverride{} && config.algorithms.empty()) {
        alias = parent->alias();
    }
    apply_alias_override(alias, config.alias);

    // Keep resolved values in one per-call workspace. Void calls isolate each
    // component's derivation temporaries without reserving return slots here.
    [&]() -> void {
        auto& button = workspace->button;
        const bool inherit_parent_button = parent != nullptr && config.inherit && config.seed == SeedTokenOverride{} &&
                                           config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                           !config.button.algorithm && config.button.seed == SeedTokenOverride{};
        if (inherit_parent_button) {
            button = parent->button();
        } else if (config.button.algorithm) {
            AntDesignDefaultSeed component_seed = seed;
            apply_seed_override(component_seed, config.button.seed);
            const ThemeMapToken component_map = derive_map(component_seed, algorithms);
            const ThemeAliasToken component_alias = derive_alias(component_seed, component_map, algorithms);
            button = derive_button(component_seed, component_map, component_alias, algorithms);
        } else {
            button = derive_button(seed, map, alias, algorithms);
        }
        apply_button_override(button, config.button.tokens);
    }();

    [&]() -> void {
        auto& text = workspace->text;
        const bool inherit_parent_text = parent != nullptr && config.inherit && config.seed == SeedTokenOverride{} &&
                                         config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                         !config.text.algorithm && config.text.seed == SeedTokenOverride{};
        if (inherit_parent_text) {
            text = parent->text();
        } else if (config.text.algorithm) {
            AntDesignDefaultSeed component_seed = seed;
            apply_seed_override(component_seed, config.text.seed);
            const ThemeMapToken component_map = derive_map(component_seed, algorithms);
            const ThemeAliasToken component_alias = derive_alias(component_seed, component_map, algorithms);
            text = derive_text(component_seed, component_map, component_alias);
        } else {
            text = derive_text(seed, map, alias);
        }
        apply_text_override(text, config.text.tokens);
    }();
    [&]() -> void {
        auto& input = workspace->input;
        const bool inherit_parent_input = parent != nullptr && config.inherit && config.seed == SeedTokenOverride{} &&
                                          config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                          !config.input.algorithm && config.input.seed == SeedTokenOverride{};
        if (inherit_parent_input) {
            input = detail::InputTokenAccess::get(*parent);
        } else if (config.input.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.input.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            input = derive_input_theme(component_seed, component_map,
                                       derive_alias(component_seed, component_map, algorithms), algorithms);
        } else {
            input = derive_input_theme(seed, map, alias, algorithms);
        }
        detail::apply_input_override(input, config.input.tokens);
    }();
    [&]() -> void {
        auto& switch_token = workspace->switch_token;
        const bool inherit_parent_switch = parent != nullptr && config.inherit && config.seed == SeedTokenOverride{} &&
                                           config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                           !config.switch_.algorithm && config.switch_.seed == SeedTokenOverride{};
        if (inherit_parent_switch) {
            switch_token = parent->switch_token();
        } else if (config.switch_.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.switch_.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            auto component_alias = derive_alias(component_seed, component_map, algorithms);
            component_alias.opacity_loading = alias.opacity_loading;
            switch_token = derive_switch(component_map, component_alias);
        } else {
            switch_token = derive_switch(map, alias);
        }
        apply_switch_override(switch_token, config.switch_.tokens);
    }();
    [&]() -> void {
        auto& checkbox = workspace->checkbox;
        const bool inherit_checkbox = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                      config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                      !config.checkbox.algorithm && config.checkbox.seed == SeedTokenOverride{};
        if (inherit_checkbox) {
            checkbox = parent->checkbox();
        } else if (config.checkbox.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.checkbox.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            checkbox =
                derive_checkbox(component_seed, component_map, derive_alias(component_seed, component_map, algorithms));
        } else {
            checkbox = derive_checkbox(seed, map, alias);
        }
        apply_checkbox_override(checkbox, config.checkbox.tokens);
    }();
    [&]() -> void {
        auto& radio = workspace->radio;
        const bool inherit_radio = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                   config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                   !config.radio.algorithm && config.radio.seed == SeedTokenOverride{};
        if (inherit_radio) {
            radio = parent->radio();
        } else if (config.radio.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.radio.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            radio = derive_radio(component_seed, component_map, derive_alias(component_seed, component_map, algorithms),
                                 algorithms);
        } else {
            radio = derive_radio(seed, map, alias, algorithms);
        }
        apply_radio_override(radio, config.radio.tokens);
    }();
    const bool inherit_parent_typography = parent != nullptr && config.inherit && config.seed == SeedTokenOverride{} &&
                                           config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                           !config.typography.algorithm &&
                                           config.typography.seed == SeedTokenOverride{};
    [&]() -> void {
        auto& typography = workspace->typography;
        if (inherit_parent_typography) {
            typography = parent->typography();
        } else if (config.typography.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.typography.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            typography = derive_typography(component_seed, component_map,
                                           derive_alias(component_seed, component_map, algorithms));
        } else {
            typography = derive_typography(seed, map, alias);
        }
        apply_typography_override(typography, config.typography.tokens);
    }();
    const bool inherit_parent_divider = parent != nullptr && config.inherit && config.seed == SeedTokenOverride{} &&
                                        config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                        !config.divider.algorithm && config.divider.seed == SeedTokenOverride{};
    [&]() -> void {
        auto& divider = workspace->divider;
        if (inherit_parent_divider) {
            divider = parent->divider();
        } else if (config.divider.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.divider.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            divider =
                derive_divider(component_seed, component_map, derive_alias(component_seed, component_map, algorithms));
        } else {
            divider = derive_divider(seed, map, alias);
        }
        apply_divider_override(divider, config.divider.tokens);
    }();
    [&]() -> void {
        auto& slider = workspace->slider;
        const bool inherit_slider = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                    config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                    !config.slider.algorithm && config.slider.seed == SeedTokenOverride{};
        if (inherit_slider) {
            slider = parent->slider();
        } else if (config.slider.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.slider.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            slider = derive_slider(component_seed, component_map,
                                   derive_alias(component_seed, component_map, algorithms), algorithms);
        } else {
            slider = derive_slider(seed, map, alias, algorithms);
        }
        apply_slider_override(slider, config.slider.tokens);
    }();
    [&]() -> void {
        auto& tooltip = workspace->tooltip;
        const bool inherit_tooltip = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                     config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                     !config.tooltip.algorithm && config.tooltip.seed == SeedTokenOverride{};
        if (inherit_tooltip) {
            tooltip = parent->tooltip();
        } else if (config.tooltip.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.tooltip.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            tooltip = derive_tooltip(component_seed, component_map,
                                     derive_alias(component_seed, component_map, algorithms), algorithms);
        } else {
            tooltip = derive_tooltip(seed, map, alias, algorithms);
        }
        apply_tooltip_override(tooltip, config.tooltip.tokens);
    }();
    [&]() -> void {
        auto& select = workspace->select;
        const bool inherit_select = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                    config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                    !config.select.algorithm && config.select.seed == SeedTokenOverride{};
        if (inherit_select) {
            select = parent->select();
        } else if (config.select.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.select.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            select = derive_select(component_seed, component_map,
                                   derive_alias(component_seed, component_map, algorithms), algorithms);
        } else {
            select = derive_select(seed, map, alias, algorithms);
        }
        apply_select_override(select, config.select.tokens);
    }();
    [&]() -> void {
        auto& card = workspace->card;
        const bool inherit_card = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                  config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                  !config.card.algorithm && config.card.seed == SeedTokenOverride{};
        if (inherit_card) {
            card = parent->card();
        } else if (config.card.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.card.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            card = derive_card(component_seed, component_map, derive_alias(component_seed, component_map, algorithms));
        } else {
            card = derive_card(seed, map, alias);
        }
        apply_card_override(card, config.card.tokens);
    }();
    [&]() -> void {
        auto& tabs = workspace->tabs;
        const bool inherit_tabs = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                  config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                  !config.tabs.algorithm && config.tabs.seed == SeedTokenOverride{};
        if (inherit_tabs) {
            tabs = parent->tabs();
        } else if (config.tabs.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.tabs.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            tabs = derive_tabs(component_seed, component_map, derive_alias(component_seed, component_map, algorithms),
                               algorithms);
        } else {
            tabs = derive_tabs(seed, map, alias, algorithms);
        }
        apply_tabs_override(tabs, config.tabs.tokens);
    }();
    [&]() -> void {
        auto& collapse = workspace->collapse;
        const bool inherit_collapse = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                      config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                      !config.collapse.algorithm && config.collapse.seed == SeedTokenOverride{};
        if (inherit_collapse) {
            collapse = parent->collapse();
        } else if (config.collapse.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.collapse.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            collapse = derive_collapse(component_seed, component_map,
                                       derive_alias(component_seed, component_map, algorithms), algorithms);
        } else {
            collapse = derive_collapse(seed, map, alias, algorithms);
        }
        apply_collapse_override(collapse, config.collapse.tokens);
    }();
    [&]() -> void {
        auto& modal = workspace->modal;
        const bool inherit_modal = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                   config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                   !config.modal.algorithm && config.modal.seed == SeedTokenOverride{};
        if (inherit_modal) {
            modal = parent->modal();
        } else if (config.modal.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.modal.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            modal = derive_modal(component_seed, component_map, derive_alias(component_seed, component_map, algorithms),
                                 algorithms);
        } else {
            modal = derive_modal(seed, map, alias, algorithms);
        }
        apply_modal_override(modal, config.modal.tokens);
    }();
    [&]() -> void {
        auto& tag = workspace->tag;
        const bool inherit_tag = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                 config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                 !config.tag.algorithm && config.tag.seed == SeedTokenOverride{};
        if (inherit_tag) {
            tag = parent->tag();
        } else if (config.tag.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.tag.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            tag = derive_tag(component_seed, component_map, derive_alias(component_seed, component_map, algorithms),
                             algorithms);
        } else {
            tag = derive_tag(seed, map, alias, algorithms);
        }
        apply_tag_override(tag, config.tag.tokens);
    }();
    [&]() -> void {
        auto& badge = workspace->badge;
        const bool inherit_badge = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                   config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                   !config.badge.algorithm && config.badge.seed == SeedTokenOverride{};
        if (inherit_badge) {
            badge = parent->badge();
        } else if (config.badge.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.badge.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            badge =
                derive_badge(component_seed, component_map, derive_alias(component_seed, component_map, algorithms));
        } else {
            badge = derive_badge(seed, map, alias);
        }
        apply_badge_override(badge, config.badge.tokens);
    }();
    [&]() -> void {
        auto& drawer = workspace->drawer;
        const bool inherit_drawer = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                    config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                    !config.drawer.algorithm && config.drawer.seed == SeedTokenOverride{};
        if (inherit_drawer) {
            drawer = parent->drawer();
        } else if (config.drawer.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.drawer.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            drawer = derive_drawer(component_seed, component_map,
                                   derive_alias(component_seed, component_map, algorithms), algorithms);
        } else {
            drawer = derive_drawer(seed, map, alias, algorithms);
        }
        apply_drawer_override(drawer, config.drawer.tokens);
    }();
    [&]() -> void {
        auto& popconfirm = workspace->popconfirm;
        const bool inherit_popconfirm = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                        config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                        !config.popconfirm.algorithm && config.popconfirm.seed == SeedTokenOverride{};
        if (inherit_popconfirm) {
            popconfirm = parent->popconfirm();
        } else if (config.popconfirm.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.popconfirm.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            popconfirm = derive_popconfirm(component_seed, component_map,
                                           derive_alias(component_seed, component_map, algorithms));
        } else {
            popconfirm = derive_popconfirm(seed, map, alias);
        }
        apply_popconfirm_override(popconfirm, config.popconfirm.tokens);
    }();
    [&]() -> void {
        auto& alert = workspace->alert;
        const bool inherit_alert = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                   config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                   !config.alert.algorithm && config.alert.seed == SeedTokenOverride{};
        if (inherit_alert) {
            alert = parent->alert();
        } else if (config.alert.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.alert.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            alert = derive_alert(component_seed, component_map, derive_alias(component_seed, component_map, algorithms),
                                 algorithms);
        } else {
            alert = derive_alert(seed, map, alias, algorithms);
        }
        apply_alert_override(alert, config.alert.tokens);
    }();
    [&]() -> void {
        auto& spin = workspace->spin;
        const bool inherit_spin = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                  config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                  !config.spin.algorithm && config.spin.seed == SeedTokenOverride{};
        if (inherit_spin) {
            spin = parent->spin();
        } else if (config.spin.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.spin.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            spin = derive_spin(component_seed, component_map, derive_alias(component_seed, component_map, algorithms));
        } else {
            spin = derive_spin(seed, map, alias);
        }
        apply_spin_override(spin, config.spin.tokens);
    }();
    [&]() -> void {
        auto& progress = workspace->progress;
        const bool inherit_progress = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                      config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                      !config.progress.algorithm && config.progress.seed == SeedTokenOverride{};
        if (inherit_progress) {
            progress = parent->progress();
        } else if (config.progress.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.progress.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            progress = derive_progress(component_seed, component_map,
                                       derive_alias(component_seed, component_map, algorithms), algorithms);
        } else {
            progress = derive_progress(seed, map, alias, algorithms);
        }
        apply_progress_override(progress, config.progress.tokens);
    }();
    const bool inherit_navigation = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                    config.alias == AliasTokenOverride{} && config.algorithms.empty();
    auto& menu = workspace->menu;
    menu = inherit_navigation ? parent->menu() : derive_menu(seed, map, alias, algorithms);
    if (!inherit_navigation) {
        const auto palette = [&](ThemeAlgorithm algorithm) {
            const std::array variant{algorithm};
            const auto variant_map = derive_map(seed, variant);
            auto variant_alias = derive_alias(seed, variant_map, variant);
            apply_alias_override(variant_alias, config.alias);
            return derive_menu(seed, variant_map, variant_alias, variant).colors;
        };
        menu.light_colors = palette(ThemeAlgorithm::Default);
        menu.dark_colors = palette(ThemeAlgorithm::Dark);
    }
    apply_menu_override(menu, config.menu.tokens);
    auto& dropdown = workspace->dropdown;
    if (inherit_navigation) {
        dropdown = parent->dropdown();
    } else {
        if (seed.z_index_popup_base > std::numeric_limits<std::int32_t>::max() - 50) {
            throw std::invalid_argument("Dropdown z-index exceeds supported range");
        }
        dropdown.background = alias.color_background_elevated;
        dropdown.metrics = {std::max(0.0F, detail::size_xxs(seed)),
                            map.control_height,
                            160,
                            320,
                            seed.size_unit,
                            map.border_radius_large};
        dropdown.shadow = alias.box_shadow_secondary;
        dropdown.z_index_popup = seed.z_index_popup_base + 50;
    }
    apply_dropdown_override(dropdown, config.dropdown.tokens);
    [&]() -> void {
        auto& input_number = workspace->input_number;
        const bool inherit_number = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                    config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                    !config.input_number.algorithm && config.input_number.seed == SeedTokenOverride{};
        if (inherit_number) {
            input_number = parent->input_number();
        } else if (config.input_number.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.input_number.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            input_number = derive_input_number(component_seed, component_map,
                                               derive_alias(component_seed, component_map, algorithms), algorithms);
        } else {
            input_number = derive_input_number(seed, map, alias, algorithms);
        }
        apply_input_number_override(input_number, config.input_number.tokens);
    }();
    auto& pagination = workspace->pagination;
    if (parent && config.inherit && config.seed == SeedTokenOverride{} && config.alias == AliasTokenOverride{} &&
        config.algorithms.empty()) {
        pagination = parent->pagination();
    } else {
        pagination.colors = {alias.color_background_container,
                             alias.color_background_container,
                             alias.color_text,
                             map.color_primary,
                             alias.color_text_disabled,
                             map.color_primary};
        pagination.metrics = {map.control_height, map.control_height_small, map.control_height_large, map.size_xs,
                              map.border_radius};
    }
    const auto& p = config.pagination.tokens;
    if (p.item_background) {
        pagination.colors.item_background = *p.item_background;
    }
    if (p.active_background) {
        pagination.colors.active_background = *p.active_background;
    }
    if (p.item) {
        pagination.colors.item = *p.item;
    }
    if (p.active) {
        pagination.colors.active = *p.active;
    }
    if (p.disabled) {
        pagination.colors.disabled = *p.disabled;
    }
    if (p.border) {
        pagination.colors.border = *p.border;
    }
    pagination.metrics.item_size =
        fixed_length(p.item_size, pagination.metrics.item_size, "Pagination item_size must be positive", true);
    pagination.metrics.item_size_small = fixed_length(p.item_size_small, pagination.metrics.item_size_small,
                                                      "Pagination item_size_small must be positive", true);
    pagination.metrics.item_size_large = fixed_length(p.item_size_large, pagination.metrics.item_size_large,
                                                      "Pagination item_size_large must be positive", true);
    pagination.metrics.gap = fixed_length(p.gap, pagination.metrics.gap, "Pagination gap must be non-negative");
    pagination.metrics.border_radius = fixed_length(p.border_radius, pagination.metrics.border_radius,
                                                    "Pagination border_radius must be non-negative");
    if (!std::isfinite(std::max({pagination.metrics.item_size, pagination.metrics.item_size_small,
                                 pagination.metrics.item_size_large}) *
                           11 +
                       pagination.metrics.gap * 10)) {
        throw std::invalid_argument("Pagination combined extents must be finite");
    }
    auto& table = workspace->table;
    if (parent && config.inherit && config.seed == SeedTokenOverride{} && config.alias == AliasTokenOverride{} &&
        config.algorithms.empty()) {
        table = parent->table();
    } else {
        const bool dark = detail::uses_dark_palette(algorithms);
        const auto alter =
            mix(alias.color_background_container,
                Color(map.color_text_base.red(), map.color_text_base.green(), map.color_text_base.blue(), 1),
                dark ? 0.04F : 0.02F);
        const auto palette = button_palette(seed.color_primary, dark, alias.color_background_container);
        table.colors = {alias.color_background_container, alter, alias.color_text, alias.color_text,
                        alias.color_border_secondary,     alter, palette.light,    palette.light_hover};
        table.metrics = {map.size,
                         map.size_small,
                         map.size_xs,
                         map.size,
                         map.size_xs,
                         map.font_size,
                         map.font_size * map.line_height,
                         80,
                         map.control_height,
                         map.control_height * 3,
                         seed.line_width};
    }
    const auto& t = config.table.tokens;
    if (t.background) {
        table.colors.background = *t.background;
    }
    if (t.header_background) {
        table.colors.header_background = *t.header_background;
    }
    if (t.text) {
        table.colors.text = *t.text;
    }
    if (t.header_text) {
        table.colors.header_text = *t.header_text;
    }
    if (t.border) {
        table.colors.border = *t.border;
    }
    if (t.hover) {
        table.colors.hover = *t.hover;
    }
    if (t.selected) {
        table.colors.selected = *t.selected;
    }
    if (t.selected_hover) {
        table.colors.selected_hover = *t.selected_hover;
    }
    table.metrics.padding_block =
        fixed_length(t.padding_block, table.metrics.padding_block, "Table padding_block must be non-negative");
    table.metrics.padding_block_middle = fixed_length(t.padding_block_middle, table.metrics.padding_block_middle,
                                                      "Table padding_block_middle must be non-negative");
    table.metrics.padding_block_small = fixed_length(t.padding_block_small, table.metrics.padding_block_small,
                                                     "Table padding_block_small must be non-negative");
    table.metrics.padding_inline =
        fixed_length(t.padding_inline, table.metrics.padding_inline, "Table padding_inline must be non-negative");
    table.metrics.padding_inline_small = fixed_length(t.padding_inline_small, table.metrics.padding_inline_small,
                                                      "Table padding_inline_small must be non-negative");
    table.metrics.font_size =
        fixed_length(t.font_size, table.metrics.font_size, "Table font_size must be positive", true);
    table.metrics.line_height =
        fixed_length(t.line_height, table.metrics.line_height, "Table line_height must be positive", true);
    table.metrics.min_column_width = fixed_length(t.min_column_width, table.metrics.min_column_width,
                                                  "Table min_column_width must be positive", true);
    table.metrics.selection_width =
        fixed_length(t.selection_width, table.metrics.selection_width, "Table selection_width must be positive", true);
    table.metrics.empty_height =
        fixed_length(t.empty_height, table.metrics.empty_height, "Table empty_height must be positive", true);
    table.metrics.border_width =
        fixed_length(t.border_width, table.metrics.border_width, "Table border_width must be non-negative");
    if (!std::isfinite(table.metrics.line_height +
                       std::max({table.metrics.padding_block, table.metrics.padding_block_middle,
                                 table.metrics.padding_block_small}) *
                           2 +
                       table.metrics.padding_inline * 2)) {
        throw std::invalid_argument("Table combined extents must be finite");
    }
    auto& empty = workspace->empty;
    const bool inherit_empty = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                               config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                               !config.empty.algorithm && config.empty.seed == SeedTokenOverride{};
    if (inherit_empty) {
        empty = parent->empty();
    } else if (config.empty.algorithm) {
        [&]() -> void {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.empty.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            empty =
                derive_empty(component_seed, component_map, derive_alias(component_seed, component_map, algorithms));
        }();
    } else {
        empty = derive_empty(seed, map, alias);
    }
    apply_empty_override(empty, config.empty.tokens);
    auto& result = workspace->result;
    const bool inherit_result = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                !config.result.algorithm && config.result.seed == SeedTokenOverride{};
    if (inherit_result) {
        result = parent->result();
    } else if (config.result.algorithm) {
        [&]() -> void {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.result.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            result =
                derive_result(component_seed, component_map, derive_alias(component_seed, component_map, algorithms));
        }();
    } else {
        result = derive_result(seed, map, alias);
    }
    apply_result_override(result, config.result.tokens);
    [&]() -> void {
        auto& segmented = workspace->segmented;
        const bool inherit_segmented = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                       config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                       !config.segmented.algorithm && config.segmented.seed == SeedTokenOverride{};
        if (inherit_segmented) {
            segmented = parent->segmented();
        } else if (config.segmented.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.segmented.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            segmented = detail::derive_segmented(component_seed, component_map,
                                                 derive_alias(component_seed, component_map, algorithms), algorithms);
        } else {
            segmented = detail::derive_segmented(seed, map, alias, algorithms);
        }
        detail::apply_segmented_override(segmented, config.segmented.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->date_picker;
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.date_picker.algorithm;
        if (inherit) {
            token = parent->date_picker();
        } else if (config.date_picker.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.date_picker.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            token = detail::derive_date_picker(component_seed, component_map,
                                               derive_alias(component_seed, component_map, algorithms));
        } else {
            token = detail::derive_date_picker(seed, map, alias);
        }
        detail::apply_date_picker_override(token, config.date_picker.tokens);
    }();
    [&]() -> void {
        auto& form = workspace->form;
        const bool inherit_form = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                  config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                  !config.form.algorithm;
        if (inherit_form) {
            form = parent->form();
        } else if (config.form.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.form.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            form = detail::derive_form(component_seed, component_map,
                                       derive_alias(component_seed, component_map, algorithms));
        } else {
            form = detail::derive_form(seed, map, alias);
        }
        detail::apply_form_override(form, config.form.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->breadcrumb;
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.breadcrumb.algorithm;
        if (inherit) {
            token = parent->breadcrumb();
        } else if (config.breadcrumb.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.breadcrumb.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            token = detail::derive_breadcrumb(component_seed, component_map,
                                              derive_alias(component_seed, component_map, algorithms));
        } else {
            token = detail::derive_breadcrumb(seed, map, alias);
        }
        detail::apply_breadcrumb_override(token, config.breadcrumb.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->anchor;
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.anchor.algorithm;
        if (inherit) {
            token = parent->anchor();
        } else if (config.anchor.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.anchor.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            token = detail::derive_anchor(component_seed, component_map,
                                          derive_alias(component_seed, component_map, algorithms));
        } else {
            token = detail::derive_anchor(seed, map, alias);
        }
        detail::apply_anchor_override(token, config.anchor.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->transfer;
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.transfer.algorithm;
        if (inherit) {
            token = parent->transfer();
        } else if (config.transfer.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.transfer.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            token = detail::derive_transfer(component_seed, component_map,
                                            derive_alias(component_seed, component_map, algorithms));
        } else {
            token = detail::derive_transfer(seed, map, alias);
        }
        detail::apply_transfer_override(token, config.transfer.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->image;
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.image.algorithm;
        if (inherit) {
            token = parent->image();
        } else if (config.image.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.image.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            token = detail::derive_image(component_seed, component_map,
                                         derive_alias(component_seed, component_map, algorithms));
        } else {
            token = detail::derive_image(seed, map, alias);
        }
        detail::apply_image_override(token, config.image.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->upload;
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.upload.algorithm;
        if (inherit) {
            token = parent->upload();
        } else if (config.upload.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.upload.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            token = detail::derive_upload(component_seed, component_map,
                                          derive_alias(component_seed, component_map, algorithms));
        } else {
            token = detail::derive_upload(seed, map, alias);
        }
        detail::apply_upload_override(token, config.upload.tokens);
    }();
    [&]() -> void {
        auto component_seed = seed;
        if (config.color_picker.algorithm) {
            apply_seed_override(component_seed, config.color_picker.seed);
        }
        const auto component_map = config.color_picker.algorithm ? derive_map(component_seed, algorithms) : map;
        const auto component_alias =
            config.color_picker.algorithm ? derive_alias(component_seed, component_map, algorithms) : alias;
        auto& token = workspace->color_picker;
        if (parent && config.inherit && config.seed == SeedTokenOverride{} && config.alias == AliasTokenOverride{} &&
            config.algorithms.empty() && !config.color_picker.algorithm) {
            token = parent->color_picker();
        } else {
            token.panel_width = 234;
            token.saturation_height = component_map.control_height * 5;
            token.rail_height = component_map.size_xs * 2;
            token.gap = component_map.size_small;
            token.thumb_size = component_map.size_xs * 2;
            token.focus = component_map.color_primary;
            token.checker_light = component_alias.color_background_container;
            token.checker_dark = component_alias.color_border_secondary;
        }
        const auto& o = config.color_picker.tokens;
        const auto length = [](float& target, const std::optional<LogicalLength>& v, bool positive) {
            if (!v) {
                return;
            }
            if (v->is_auto() || !std::isfinite(v->value()) || v->value() < (positive ? 1.0F : 0.0F) ||
                v->value() > 16384) {
                throw std::invalid_argument("ColorPicker token extent is invalid");
            }
            target = v->value();
        };
        length(token.panel_width, o.panel_width, true);
        length(token.saturation_height, o.saturation_height, true);
        length(token.rail_height, o.rail_height, true);
        length(token.gap, o.gap, false);
        length(token.thumb_size, o.thumb_size, true);
        if (o.checker_light) {
            token.checker_light = *o.checker_light;
        }
        if (o.checker_dark) {
            token.checker_dark = *o.checker_dark;
        }
        if (o.thumb) {
            token.thumb = *o.thumb;
        }
        if (o.focus) {
            token.focus = *o.focus;
        }
    }();
    [&]() -> void {
        const auto derive = [&](const auto& local_seed, const auto& local_map, const auto& local_alias) {
            auto result = detail::derive_cascader(local_seed, local_map, local_alias);
            const auto recipe = derive_select(local_seed, local_map, local_alias, algorithms);
            result.colors.option_selected_background = recipe.colors.option_selected_background;
            result.colors.option_hover_background = recipe.colors.option_active_background;
            return result;
        };
        auto& token = workspace->cascader;
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.cascader.algorithm;
        if (inherit) {
            token = parent->cascader();
        } else if (config.cascader.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.cascader.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            token = derive(component_seed, component_map, derive_alias(component_seed, component_map, algorithms));
        } else {
            token = derive(seed, map, alias);
        }
        detail::apply_cascader_override(token, config.cascader.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->steps;
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.steps.algorithm;
        if (inherit) {
            token = parent->steps();
        } else if (config.steps.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.steps.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            token = detail::derive_steps(component_seed, component_map,
                                         derive_alias(component_seed, component_map, algorithms));
        } else {
            token = detail::derive_steps(seed, map, alias);
        }
        detail::apply_steps_override(token, config.steps.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->time_picker;
        token = std::make_shared<TimePickerThemeToken>();
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.time_picker.algorithm;
        if (inherit) {
            *token = parent->time_picker();
        } else if (config.time_picker.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.time_picker.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            *token = detail::derive_time_picker(component_seed, component_map,
                                                derive_alias(component_seed, component_map, algorithms));
        } else {
            *token = detail::derive_time_picker(seed, map, alias);
        }
        detail::apply_time_picker_override(*token, config.time_picker.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->skeleton;
        token = std::make_shared<SkeletonThemeToken>();
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.skeleton.algorithm;
        if (inherit) {
            *token = parent->skeleton();
        } else if (config.skeleton.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.skeleton.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            *token = detail::derive_skeleton(component_seed, component_map, detail::uses_dark_palette(algorithms));
        } else {
            *token = detail::derive_skeleton(seed, map, detail::uses_dark_palette(algorithms));
        }
        detail::apply_skeleton_override(*token, config.skeleton.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->descriptions;
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.descriptions.algorithm;
        if (inherit) {
            token = parent->descriptions();
        } else if (config.descriptions.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.descriptions.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            token = detail::derive_descriptions(component_seed, component_map,
                                                derive_alias(component_seed, component_map, algorithms), algorithms);
        } else {
            token = detail::derive_descriptions(seed, map, alias, algorithms);
        }
        detail::apply_descriptions_override(token, config.descriptions.tokens);
    }();
    auto& popover = workspace->popover;
    popover = std::make_shared<PopoverThemeToken>();
    const bool inherit_popover = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                 config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                                 !config.popover.algorithm;
    if (inherit_popover) {
        *popover = parent->popover();
    } else if (config.popover.algorithm) {
        auto component_seed = seed;
        apply_seed_override(component_seed, config.popover.seed);
        const auto component_map = derive_map(component_seed, algorithms);
        *popover = detail::derive_popover(component_seed, component_map,
                                          derive_alias(component_seed, component_map, algorithms));
    } else {
        *popover = detail::derive_popover(seed, map, alias);
    }
    detail::apply_popover_override(*popover, config.popover.tokens);
    [&]() -> void {
        auto& token = workspace->message;
        token = std::make_shared<NoticeThemeToken>();
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.message.algorithm;
        if (inherit) {
            *token = parent->message();
        } else if (config.message.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.message.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            *token = detail::derive_notice(component_seed, component_map,
                                           derive_alias(component_seed, component_map, algorithms), true);
        } else {
            *token = detail::derive_notice(seed, map, alias, true);
        }
        detail::apply_notice_override(*token, config.message.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->notification;
        token = std::make_shared<NoticeThemeToken>();
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.notification.algorithm;
        if (inherit) {
            *token = parent->notification();
        } else if (config.notification.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.notification.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            *token = detail::derive_notice(component_seed, component_map,
                                           derive_alias(component_seed, component_map, algorithms), false);
        } else {
            *token = detail::derive_notice(seed, map, alias, false);
        }
        detail::apply_notice_override(*token, config.notification.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->timeline;
        token = std::make_shared<TimelineThemeToken>();
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.timeline.algorithm;
        if (inherit) {
            *token = parent->timeline();
        } else if (config.timeline.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.timeline.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            *token = detail::derive_timeline(component_seed, component_map,
                                             derive_alias(component_seed, component_map, algorithms));
        } else {
            *token = detail::derive_timeline(seed, map, alias);
        }
        detail::apply_timeline_override(*token, config.timeline.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->avatar;
        token = std::make_shared<AvatarThemeToken>();
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.avatar.algorithm;
        if (inherit) {
            *token = parent->avatar();
        } else if (config.avatar.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.avatar.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            *token = detail::derive_avatar(component_seed, component_map,
                                           derive_alias(component_seed, component_map, algorithms));
        } else {
            *token = detail::derive_avatar(seed, map, alias);
        }
        detail::apply_avatar_override(*token, config.avatar.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->rate;
        token = std::make_shared<RateThemeToken>();
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.rate.algorithm;
        const bool dark = detail::uses_dark_palette(algorithms);
        if (inherit) {
            *token = parent->rate();
        } else if (config.rate.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.rate.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            *token = detail::derive_rate(component_seed, component_map,
                                         derive_alias(component_seed, component_map, algorithms), dark);
        } else {
            *token = detail::derive_rate(seed, map, alias, dark);
        }
        detail::apply_rate_override(*token, config.rate.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->statistic;
        token = std::make_shared<StatisticThemeToken>();
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.statistic.algorithm;
        if (inherit) {
            *token = parent->statistic();
        } else if (config.statistic.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.statistic.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            *token = detail::derive_statistic(component_seed, component_map,
                                              derive_alias(component_seed, component_map, algorithms));
        } else {
            *token = detail::derive_statistic(seed, map, alias);
        }
        detail::apply_statistic_override(*token, config.statistic.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->tree;
        token = std::make_shared<TreeThemeToken>();
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.tree.algorithm;
        if (inherit) {
            *token = parent->tree();
        } else if (config.tree.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.tree.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            const auto component_alias = derive_alias(component_seed, component_map, algorithms);
            *token = detail::derive_tree(component_seed, component_map, component_alias,
                                         derive_select(component_seed, component_map, component_alias, algorithms));
        } else {
            *token = detail::derive_tree(seed, map, alias, derive_select(seed, map, alias, algorithms));
        }
        detail::apply_tree_override(*token, config.tree.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->auto_complete;
        token = std::make_shared<AutoCompleteThemeToken>();
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.auto_complete.algorithm;
        if (inherit) {
            *token = parent->auto_complete();
        } else if (config.auto_complete.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.auto_complete.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            *token = derive_select(component_seed, component_map,
                                   derive_alias(component_seed, component_map, algorithms), algorithms);
        } else {
            *token = derive_select(seed, map, alias, algorithms);
        }
        apply_select_override(*token, config.auto_complete.tokens);
        const auto& font = token->typography;
        const double pixels = std::round(static_cast<double>(font.font_size));
        double extents = font.line_height;
        for (const float metric : token->metrics.values()) {
            extents += static_cast<double>(metric) * 4096;
        }
        if (!std::isfinite(pixels) || pixels < 1 || pixels > std::numeric_limits<int>::max() / 64 ||
            (font.font_family != SystemFontFamily::ui_sans && font.font_family != SystemFontFamily::ui_monospace) ||
            !std::isfinite(extents) || extents > std::numeric_limits<float>::max()) {
            throw std::invalid_argument("AutoComplete final font or combined extent is not renderable");
        }
    }();
    [&]() -> void {
        auto& token = workspace->tree_select;
        token = std::make_shared<TreeSelectThemeToken>();
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.tree_select.algorithm;
        if (inherit) {
            *token = parent->tree_select();
        } else {
            auto component_seed = seed;
            auto component_map = map;
            auto component_alias = alias;
            if (config.tree_select.algorithm) {
                apply_seed_override(component_seed, config.tree_select.seed);
                component_map = derive_map(component_seed, algorithms);
                component_alias = derive_alias(component_seed, component_map, algorithms);
            }
            const auto recipe = derive_select(component_seed, component_map, component_alias, algorithms);
            token->selector = {recipe.colors.selector_background,
                               recipe.colors.hover_border_color,
                               recipe.colors.active_border_color,
                               recipe.colors.active_outline_color,
                               recipe.colors.popup_background,
                               recipe.metrics.popup_padding,
                               recipe.metrics.border_radius,
                               recipe.metrics.gap,
                               recipe.shadow,
                               recipe.z_index_popup};
            token->tree = detail::derive_tree(component_seed, component_map, component_alias, recipe);
        }
        auto& selector = token->selector;
        const auto& o = config.tree_select.tokens.selector;
        if (o.selector_background) {
            selector.selector_background = *o.selector_background;
        }
        if (o.hover_border_color) {
            selector.hover_border_color = *o.hover_border_color;
        }
        if (o.active_border_color) {
            selector.active_border_color = *o.active_border_color;
        }
        if (o.active_outline_color) {
            selector.active_outline_color = *o.active_outline_color;
        }
        if (o.popup_background) {
            selector.popup_background = *o.popup_background;
        }
        const auto length = [](float& target, const std::optional<LogicalLength>& value) {
            if (value) {
                if (value->is_auto()) {
                    throw std::invalid_argument("TreeSelect token cannot be auto");
                }
                target = value->value();
            }
        };
        length(selector.popup_padding, o.popup_padding);
        length(selector.border_radius, o.border_radius);
        length(selector.gap, o.gap);
        if (o.shadow) {
            selector.shadow = *o.shadow;
        }
        if (o.z_index_popup) {
            selector.z_index_popup = *o.z_index_popup;
        }
        double extents = 0;
        for (const float value : selector.metrics()) {
            if (!std::isfinite(value) || value < 0) {
                throw std::invalid_argument("TreeSelect metrics must be finite and nonnegative");
            }
            extents += static_cast<double>(value) * 65536;
        }
        if (!std::isfinite(extents) || extents > std::numeric_limits<float>::max() || selector.z_index_popup < 0) {
            throw std::invalid_argument("TreeSelect combined extents or popup order are invalid");
        }
        detail::apply_tree_override(token->tree, config.tree_select.tokens.tree);
    }();
    auto& float_button = workspace->float_button;
    float_button = parent && config.inherit ? parent->float_button() : FloatButtonThemeToken{};
    if (!parent || !config.inherit || config.seed != SeedTokenOverride{} || config.alias != AliasTokenOverride{} ||
        !config.algorithms.empty()) {
        float_button.size = map.control_height_large;
        float_button.icon_size = map.font_size_small * 1.5F;
        float_button.content_font_size = map.font_size_small;
        float_button.border_radius = map.border_radius_large;
        float_button.gap = map.size;
        float_button.inset_inline = map.size_large;
        float_button.inset_block = map.size_large * 2;
        float_button.background = alias.color_background_elevated;
        float_button.primary_background = map.color_primary;
        float_button.color = alias.color_text;
        float_button.primary_color = workspace->button.primary_color;
        float_button.shadow = alias.box_shadow_secondary;
    }
    const auto& fo = config.float_button.tokens;
    float_button.size = fixed_length(fo.size, float_button.size, "FloatButton size must be positive", true);
    float_button.icon_size =
        fixed_length(fo.icon_size, float_button.icon_size, "FloatButton icon size must be positive", true);
    float_button.content_font_size = fixed_length(fo.content_font_size, float_button.content_font_size,
                                                  "FloatButton content font size must be positive", true);
    float_button.border_radius =
        fixed_length(fo.border_radius, float_button.border_radius, "FloatButton radius must be nonnegative");
    float_button.gap = fixed_length(fo.gap, float_button.gap, "FloatButton gap must be nonnegative");
    float_button.inset_inline =
        fixed_length(fo.inset_inline, float_button.inset_inline, "FloatButton inline inset must be nonnegative");
    float_button.inset_block =
        fixed_length(fo.inset_block, float_button.inset_block, "FloatButton block inset must be nonnegative");
    if (fo.background) {
        float_button.background = *fo.background;
    }
    if (fo.primary_background) {
        float_button.primary_background = *fo.primary_background;
    }
    if (fo.color) {
        float_button.color = *fo.color;
    }
    if (fo.primary_color) {
        float_button.primary_color = *fo.primary_color;
    }
    if (fo.shadow) {
        float_button.shadow = *fo.shadow;
    }
    [&]() -> void {
        auto& token = workspace->layout;
        token = std::make_shared<LayoutThemeToken>();
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.layout.algorithm;
        if (inherit) {
            *token = parent->layout();
        } else {
            auto component_seed = seed;
            if (config.layout.algorithm) {
                apply_seed_override(component_seed, config.layout.seed);
            }
            const auto component_map = derive_map(component_seed, algorithms);
            const auto a = derive_alias(component_seed, component_map, algorithms);
            const auto body_background = detail::uses_dark_palette(algorithms) ? component_map.color_background_base
                                                                               : Color::rgba8(245, 245, 245);
            token->colors = {body_background,
                             Color::rgba8(0, 21, 41),
                             a.color_text,
                             body_background,
                             a.color_text,
                             Color::rgba8(0, 21, 41),
                             Color::rgba8(255, 255, 255, 166),
                             Color::rgba8(0, 33, 64),
                             Color::rgba8(255, 255, 255),
                             a.color_background_container,
                             a.color_text,
                             a.color_background_container,
                             a.color_text,
                             a.color_focus_outline};
            token->metrics.header_height = component_map.control_height * 2;
            token->metrics.header_padding_inline = component_map.control_height_large * 1.25F;
            token->metrics.footer_padding_block = component_map.control_height_small;
            token->metrics.footer_padding_inline = token->metrics.header_padding_inline;
            token->metrics.trigger_height = component_map.control_height_large + component_map.size_xs;
            token->metrics.zero_trigger_width = component_map.control_height_large;
            token->metrics.zero_trigger_height = component_map.control_height_large;
            token->metrics.zero_trigger_top = token->metrics.header_height;
            token->metrics.font_size = component_map.font_size;
            token->metrics.line_height = component_map.line_height * component_map.font_size;
        }
        const auto& o = config.layout.tokens;
        if (o.body_background) {
            token->colors.body_background = *o.body_background;
        }
        if (o.header_background) {
            token->colors.header_background = *o.header_background;
        }
        if (o.header_text) {
            token->colors.header_text = *o.header_text;
        }
        if (o.footer_background) {
            token->colors.footer_background = *o.footer_background;
        }
        if (o.footer_text) {
            token->colors.footer_text = *o.footer_text;
        }
        if (o.sider_background) {
            token->colors.sider_background = *o.sider_background;
        }
        if (o.sider_text) {
            token->colors.sider_text = *o.sider_text;
        }
        if (o.trigger_background) {
            token->colors.trigger_background = *o.trigger_background;
        }
        if (o.trigger_text) {
            token->colors.trigger_text = *o.trigger_text;
        }
        if (o.light_sider_background) {
            token->colors.light_sider_background = *o.light_sider_background;
        }
        if (o.light_sider_text) {
            token->colors.light_sider_text = *o.light_sider_text;
        }
        if (o.light_trigger_background) {
            token->colors.light_trigger_background = *o.light_trigger_background;
        }
        if (o.light_trigger_text) {
            token->colors.light_trigger_text = *o.light_trigger_text;
        }
        if (o.focus) {
            token->colors.focus = *o.focus;
        }
        token->metrics.header_height = fixed_length(o.header_height, token->metrics.header_height,
                                                    "Layout header_height must be finite and non-negative");
        token->metrics.header_padding_inline =
            fixed_length(o.header_padding_inline, token->metrics.header_padding_inline,
                         "Layout header_padding_inline must be finite and non-negative");
        token->metrics.footer_padding_block =
            fixed_length(o.footer_padding_block, token->metrics.footer_padding_block,
                         "Layout footer_padding_block must be finite and non-negative");
        token->metrics.footer_padding_inline =
            fixed_length(o.footer_padding_inline, token->metrics.footer_padding_inline,
                         "Layout footer_padding_inline must be finite and non-negative");
        token->metrics.trigger_height = fixed_length(o.trigger_height, token->metrics.trigger_height,
                                                     "Layout trigger_height must be finite and non-negative");
        token->metrics.zero_trigger_width = fixed_length(o.zero_trigger_width, token->metrics.zero_trigger_width,
                                                         "Layout zero_trigger_width must be finite and non-negative");
        token->metrics.zero_trigger_height = fixed_length(o.zero_trigger_height, token->metrics.zero_trigger_height,
                                                          "Layout zero_trigger_height must be finite and non-negative");
        token->metrics.zero_trigger_top = fixed_length(o.zero_trigger_top, token->metrics.zero_trigger_top,
                                                       "Layout zero_trigger_top must be finite and non-negative");
        token->metrics.trigger_icon_size =
            fixed_length(o.trigger_icon_size, token->metrics.trigger_icon_size,
                         "Layout trigger_icon_size must be finite and non-negative", true);
        token->metrics.focus_width = fixed_length(o.focus_width, token->metrics.focus_width,
                                                  "Layout focus_width must be finite and non-negative");
        token->metrics.font_size = fixed_length(o.font_size, token->metrics.font_size,
                                                "Layout font_size must be finite and non-negative", true);
        token->metrics.line_height = fixed_length(o.line_height, token->metrics.line_height,
                                                  "Layout line_height must be finite and non-negative", true);
        double extent{};
        for (auto value : token->metrics.values()) {
            extent += static_cast<double>(value) * 4;
        }
        if (!std::isfinite(extent) || extent > std::numeric_limits<float>::max()) {
            throw std::invalid_argument("Layout combined extents overflow");
        }
    }();
    [&]() -> void {
        auto& token = workspace->splitter;
        token = std::make_shared<SplitterThemeToken>();
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.splitter.algorithm;
        if (inherit) {
            *token = parent->splitter();
        } else {
            auto component_seed = seed;
            if (config.splitter.algorithm) {
                apply_seed_override(component_seed, config.splitter.seed);
            }
            const auto m = derive_map(component_seed, algorithms);
            const auto a = derive_alias(component_seed, m, algorithms);
            token->colors = {a.color_background_container,
                             a.color_border_secondary,
                             m.color_primary_border,
                             m.color_primary,
                             a.color_text_secondary,
                             a.color_background_container_disabled,
                             a.color_focus_outline,
                             Color{m.color_primary.red(), m.color_primary.green(), m.color_primary.blue(), 0.2F}};
            token->metrics.collapse_width = m.font_size_small;
            token->metrics.collapse_height = m.control_height_small;
            token->metrics.icon_size = m.font_size_small;
            token->metrics.focus_width = a.line_width_focus;
        }
        const auto& o = config.splitter.tokens;
        if (o.panel_background) {
            token->colors.panel_background = *o.panel_background;
        }
        if (o.bar) {
            token->colors.bar = *o.bar;
        }
        if (o.hover_bar) {
            token->colors.hover_bar = *o.hover_bar;
        }
        if (o.active_bar) {
            token->colors.active_bar = *o.active_bar;
        }
        if (o.icon) {
            token->colors.icon = *o.icon;
        }
        if (o.collapse_background) {
            token->colors.collapse_background = *o.collapse_background;
        }
        if (o.focus) {
            token->colors.focus = *o.focus;
        }
        if (o.preview) {
            token->colors.preview = *o.preview;
        }
        token->metrics.split_bar_size = fixed_length(o.split_bar_size, token->metrics.split_bar_size,
                                                     "Splitter split_bar_size must be finite and non-negative");
        token->metrics.split_trigger_size =
            fixed_length(o.split_trigger_size, token->metrics.split_trigger_size,
                         "Splitter split_trigger_size must be finite and non-negative", true);
        token->metrics.split_bar_draggable_size =
            fixed_length(o.split_bar_draggable_size, token->metrics.split_bar_draggable_size,
                         "Splitter split_bar_draggable_size must be finite and non-negative");
        token->metrics.collapse_width = fixed_length(o.collapse_width, token->metrics.collapse_width,
                                                     "Splitter collapse_width must be finite and non-negative", true);
        token->metrics.collapse_height = fixed_length(o.collapse_height, token->metrics.collapse_height,
                                                      "Splitter collapse_height must be finite and non-negative", true);
        token->metrics.icon_size = fixed_length(o.icon_size, token->metrics.icon_size,
                                                "Splitter icon_size must be finite and non-negative", true);
        token->metrics.focus_width = fixed_length(o.focus_width, token->metrics.focus_width,
                                                  "Splitter focus_width must be finite and non-negative");
        token->metrics.keyboard_step = fixed_length(o.keyboard_step, token->metrics.keyboard_step,
                                                    "Splitter keyboard_step must be finite and non-negative", true);
        double extent{};
        for (auto value : token->metrics.values()) {
            extent += static_cast<double>(value) * 65536;
        }
        if (!std::isfinite(extent) || extent > std::numeric_limits<float>::max()) {
            throw std::invalid_argument("Splitter combined extents overflow");
        }
    }();
    [&]() -> void {
        auto& token = workspace->mentions;
        token = std::make_shared<MentionsThemeToken>();
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.mentions.algorithm;
        SelectThemeToken suggestions;
        detail::InputTokenSet editor;
        if (inherit) {
            *token = parent->mentions();
            suggestions = {token->colors, token->metrics, token->typography, token->shadow, token->z_index_popup};
            auto component_seed = seed;
            apply_seed_override(component_seed, token->input_seed);
            const auto component_map = derive_map(component_seed, algorithms);
            auto component_alias = derive_alias(component_seed, component_map, algorithms);
            apply_alias_override(component_alias, token->input_alias);
            editor = derive_input_theme(component_seed, component_map, component_alias, algorithms);
            detail::apply_input_override(editor, token->input);
        } else {
            auto component_seed = seed;
            if (config.mentions.algorithm) {
                apply_seed_override(component_seed, config.mentions.seed);
            }
            const auto component_map = config.mentions.algorithm ? derive_map(component_seed, algorithms) : map;
            const auto component_alias =
                config.mentions.algorithm ? derive_alias(component_seed, component_map, algorithms) : alias;
            suggestions = derive_select(component_seed, component_map, component_alias, algorithms);
            // Locked Mentions uses ordinary text/hover, never Select's selected palette or bold weight.
            suggestions.colors.option_selected_color = suggestions.colors.option_color;
            suggestions.colors.option_selected_background = suggestions.colors.option_active_background;
            suggestions.colors.option_active_selected_background = suggestions.colors.option_active_background;
            suggestions.typography.selected_font_weight = suggestions.typography.font_weight;
            editor = derive_input_theme(component_seed, component_map, component_alias, algorithms);
            token->input_seed = mentions_input_seed(component_seed);
            token->input_alias = mentions_input_alias(component_alias);
        }
        apply_select_override(suggestions, config.mentions.tokens.suggestions);
        detail::apply_input_override(editor, config.mentions.tokens.input);
        token->colors = suggestions.colors;
        token->metrics = suggestions.metrics;
        token->typography = suggestions.typography;
        token->shadow = suggestions.shadow;
        token->z_index_popup = suggestions.z_index_popup;
        token->input = mentions_input_override(editor);
        double extent = suggestions.typography.line_height;
        for (const auto metric : suggestions.metrics.values()) {
            extent += static_cast<double>(metric) * 4096;
        }
        const auto renderable_font = [](float size) {
            const double pixels = std::round(static_cast<double>(size));
            return std::isfinite(pixels) && pixels >= 1 && pixels <= std::numeric_limits<int>::max() / 64;
        };
        for (const auto& size : editor.sizes) {
            if (!renderable_font(size.font_size) || !std::isfinite(size.line_height)) {
                throw std::invalid_argument("Mentions editor font is not renderable");
            }
            extent +=
                static_cast<double>(size.line_height + size.padding_inline + size.padding_block + size.control_height) *
                4096;
        }
        if (!renderable_font(suggestions.typography.font_size) || !std::isfinite(extent) ||
            extent > std::numeric_limits<float>::max() ||
            (suggestions.typography.font_family != SystemFontFamily::ui_sans &&
             suggestions.typography.font_family != SystemFontFamily::ui_monospace)) {
            throw std::invalid_argument("Mentions final font or combined extent is not renderable");
        }
    }();
    [&]() -> void {
        auto& token = workspace->calendar;
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.calendar.algorithm && config.calendar.seed == SeedTokenOverride{};
        if (inherit) {
            token = parent->calendar();
        } else if (config.calendar.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.calendar.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            token = detail::derive_calendar(component_seed, component_map,
                                            derive_alias(component_seed, component_map, algorithms));
        } else {
            token = detail::derive_calendar(seed, map, alias);
        }
        detail::apply_calendar_override(token, config.calendar.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->carousel;
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.carousel.algorithm && config.carousel.seed == SeedTokenOverride{};
        if (inherit) {
            token = parent->carousel();
        } else if (config.carousel.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.carousel.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            token = detail::derive_carousel(component_seed, component_map,
                                            derive_alias(component_seed, component_map, algorithms));
        } else {
            token = detail::derive_carousel(seed, map, alias);
        }
        detail::apply_carousel_override(token, config.carousel.tokens);
    }();
    [&]() -> void {
        auto& token = workspace->qrcode;
        const bool inherit = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                             config.alias == AliasTokenOverride{} && config.algorithms.empty() &&
                             !config.qrcode.algorithm && config.qrcode.seed == SeedTokenOverride{};
        if (inherit) {
            token = parent->qrcode();
        } else if (config.qrcode.algorithm) {
            auto component_seed = seed;
            apply_seed_override(component_seed, config.qrcode.seed);
            const auto component_map = derive_map(component_seed, algorithms);
            token = detail::derive_qrcode(component_seed, component_map,
                                          derive_alias(component_seed, component_map, algorithms));
        } else {
            token = detail::derive_qrcode(seed, map, alias);
        }
        detail::apply_qrcode_override(token, config.qrcode.tokens);
    }();
    const bool inherit_decorations = parent && config.inherit && config.seed == SeedTokenOverride{} &&
                                     config.alias == AliasTokenOverride{} && config.algorithms.empty();
    auto& watermark = workspace->watermark;
    watermark.color = Color(alias.color_text.red(), alias.color_text.green(), alias.color_text.blue(), .15F);
    watermark.font_family = seed.font_family;
    auto& border_beam = workspace->border_beam;
    border_beam.color = map.color_primary;
    border_beam.radius = map.border_radius;
    auto& affix = workspace->affix;
    affix.z_index = seed.z_index_base + 10;
    if (inherit_decorations) {
        watermark = parent->watermark();
        border_beam = parent->border_beam();
        affix = parent->affix();
    }
    const auto positive = [](const std::optional<float>& value, float fallback, bool zero = false) {
        if (!value) {
            return fallback;
        }
        if (!std::isfinite(*value) || (zero ? *value < 0 : *value <= 0)) {
            throw std::invalid_argument("Decoration token dimension is invalid");
        }
        return *value;
    };
    const auto& w = config.watermark.tokens;
    watermark.color = w.color.value_or(watermark.color);
    watermark.font_size = positive(w.font_size, watermark.font_size);
    watermark.line_height = positive(w.line_height, watermark.line_height);
    if (watermark.font_size > 4096) {
        throw std::invalid_argument("Watermark font size exceeds font limits");
    }
    watermark.font_family = w.font_family.value_or(watermark.font_family);
    if (watermark.font_family != SystemFontFamily::ui_sans && watermark.font_family != SystemFontFamily::ui_monospace) {
        throw std::invalid_argument("Invalid Watermark font family");
    }
    watermark.image_opacity = positive(w.image_opacity, watermark.image_opacity, true);
    if (watermark.image_opacity > 1) {
        throw std::invalid_argument("Watermark image opacity must be in [0,1]");
    }
    const auto& b = config.border_beam.tokens;
    border_beam.color = b.color.value_or(border_beam.color);
    border_beam.width = positive(b.width, border_beam.width);
    border_beam.radius = positive(b.radius, border_beam.radius, true);
    border_beam.length = positive(b.length, border_beam.length);
    affix.z_index = config.affix.tokens.z_index.value_or(affix.z_index);
    {
        auto& token = workspace->tour;
        token.background = alias.color_background_elevated;
        token.text = alias.color_text;
        token.mask = Color{0, 0, 0, .45F};
        token.highlight = map.color_primary;
        token.padding = map.size;
        token.radius = map.border_radius_large;
        if (parent && config.inherit && config.seed == SeedTokenOverride{} && config.alias == AliasTokenOverride{} &&
            config.algorithms.empty()) {
            token = parent->tour();
        }
        const auto& o = config.tour.tokens;
        if (o.background) {
            token.background = *o.background;
        }
        if (o.text) {
            token.text = *o.text;
        }
        if (o.mask) {
            token.mask = *o.mask;
        }
        if (o.highlight) {
            token.highlight = *o.highlight;
        }
        const auto length = [](float& target, const std::optional<LogicalLength>& value) {
            if (value) {
                if (value->is_auto() || !std::isfinite(value->value()) || value->value() < 0 ||
                    value->value() > 16384) {
                    throw std::invalid_argument("Tour metric must be a finite nonnegative logical length");
                }
                target = value->value();
            }
        };
        length(token.width, o.width);
        length(token.padding, o.padding);
        length(token.gap, o.gap);
        length(token.radius, o.radius);
        length(token.target_gap, o.target_gap);
        length(token.highlight_width, o.highlight_width);
        length(token.viewport_margin, o.viewport_margin);
        if (o.z_index) {
            token.z_index = *o.z_index;
        }
        if (token.width <= 0) {
            throw std::invalid_argument("Tour width must be positive");
        }
    }
    return ThemeSnapshot(
        std::move(workspace->float_button), std::move(seed), std::move(map), std::move(alias),
        std::move(workspace->button), std::move(workspace->text), std::move(workspace->switch_token),
        std::move(workspace->checkbox), std::move(workspace->radio), std::move(workspace->typography),
        std::move(workspace->divider), std::move(workspace->slider), std::move(workspace->tooltip),
        std::move(workspace->select), std::move(workspace->card), std::move(workspace->tabs),
        std::move(workspace->modal), std::move(workspace->drawer), std::move(workspace->popconfirm), std::move(menu),
        std::move(dropdown), std::make_shared<const detail::InputTokenSet>(std::move(workspace->input)),
        std::move(algorithms), std::move(workspace->tag), std::move(workspace->badge), std::move(workspace->alert),
        std::move(workspace->spin), std::move(workspace->progress), std::move(workspace->input_number),
        std::move(pagination), std::move(table), std::move(workspace->collapse), std::move(workspace->segmented),
        std::move(empty), std::move(result), std::move(workspace->date_picker), std::move(workspace->form),
        std::move(workspace->breadcrumb), std::move(workspace->anchor), std::move(workspace->transfer),
        std::move(workspace->color_picker), std::move(workspace->cascader), std::move(workspace->steps),
        std::move(workspace->time_picker), std::move(workspace->skeleton), std::move(workspace->descriptions),
        std::move(popover), std::move(workspace->message), std::move(workspace->notification),
        std::move(workspace->timeline), std::move(workspace->avatar), std::move(workspace->rate),
        std::move(workspace->statistic), std::move(workspace->tree), std::move(workspace->auto_complete),
        std::move(workspace->tree_select), std::move(workspace->layout), std::move(workspace->splitter),
        std::move(workspace->mentions), std::move(workspace->image), std::move(workspace->upload),
        std::move(workspace->calendar), std::move(workspace->carousel), std::move(workspace->qrcode),
        std::move(workspace->watermark), std::move(workspace->border_beam), std::move(workspace->affix),
        std::move(workspace->tour));
}

} // namespace ryn
