#pragma once

#include <ryn/theme.hpp>

#include <span>

namespace ryn::detail {
// Ant Design neutral text tiers used by placeholder text, icon actions and tracks.
[[nodiscard]] constexpr Color color_text_tertiary(const ThemeMapToken& map) {
    const auto base = map.color_text_base;
    return {base.red(), base.green(), base.blue(), 0.45F};
}

[[nodiscard]] constexpr Color color_text_quaternary(const ThemeMapToken& map) {
    const auto base = map.color_text_base;
    return {base.red(), base.green(), base.blue(), 0.25F};
}

[[nodiscard]] constexpr float size_xxs(const AntDesignDefaultSeed& seed) {
    // Locked Ant Design 6.6.5 derives paddingXXS and marginXXS from sizeXXS.
    // Compact reduces sizeStep by two and computes sizeXXS one step below it.
    return seed.size_unit * (seed.size_step - 3.0F);
}

[[nodiscard]] constexpr bool uses_dark_palette(std::span<const ThemeAlgorithm> algorithms) {
    // Default starts a new palette. Compact changes metrics without selecting colors.
    for (auto algorithm = algorithms.rbegin(); algorithm != algorithms.rend(); ++algorithm) {
        if (*algorithm != ThemeAlgorithm::Compact) {
            return *algorithm == ThemeAlgorithm::Dark;
        }
    }
    return false;
}

struct NeutralFills final {
    Color fill;
    Color secondary;
    Color tertiary;
};

[[nodiscard]] constexpr NeutralFills neutral_fills(Color text_base, bool dark) {
    // Ant Design 6.6.5 neutral map tokens colorFill, colorFillSecondary and colorFillTertiary.
    const auto with_alpha = [text_base](float alpha) {
        return Color(text_base.red(), text_base.green(), text_base.blue(), alpha);
    };
    return {with_alpha(dark ? .18F : .15F), with_alpha(dark ? .12F : .06F), with_alpha(dark ? .08F : .04F)};
}
} // namespace ryn::detail
