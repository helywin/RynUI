#pragma once

#include <ryn/theme.hpp>

#include <span>

namespace ryn::detail {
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
