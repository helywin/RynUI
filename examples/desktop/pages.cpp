#include "pages.hpp"

#include <ryn/flex.hpp>
#include <ryn/typography.hpp>

#include <algorithm>
#include <cmath>
#include <utility>

namespace rynui::desktop {

using namespace ryn;

Spacing::Spacing(const ThemeSnapshot& theme)
    : margin(theme.map().size_large), gap(theme.map().size), inlineGap(theme.map().size_xs),
      unit(theme.map().control_height),
      row(theme.table().metrics.line_height + 2 * theme.table().metrics.padding_block_middle) {
    // Both windows contain a heading, a table card and its column headers.
    const auto& card = theme.card().metrics;
    const auto heading = std::max(theme.typography().heading(TypographyLevel::H3).line_height, unit);
    const auto shared = 2 * margin + heading + gap + 2 * card.body_padding + row;
    const auto& metric = theme.statistic().metrics;
    const auto reading = metric.title_line_height + metric.title_gap + metric.content_line_height;
    const auto caption = theme.map().font_size * theme.map().line_height;
    const auto summary = 2 * card.body_padding + reading + inlineGap + caption;
    monitorFixedHeight = shared + summary + gap + std::max(card.header_height, unit);
    devicesHeight = shared + unit + 2 * gap + Devices::pageSize * row + theme.pagination().metrics.item_size;
}

float Spacing::logHeight(float windowHeight) const {
    const auto rows = std::floor((windowHeight - monitorFixedHeight) / row);
    return std::clamp(rows, float(initialLogRows), float(Monitor::logLimit)) * row;
}

LayoutStyle fill() {
    return LayoutStyle{}.flex_basis(dp(0)).flex_grow(1.0F).min_width(dp(0));
}

void page(const ThemeConfig& theme, Binding<WindowSize> viewport, Spacing spacing, String title,
          std::function<void()> subtitle, std::function<void()> action, std::function<void()> body) {
    Theme(ThemeProps{}.config(theme), [=] {
        const auto width = ryn::bind([=] { return dp(std::max(0.0F, viewport.get().width - 2 * spacing.margin)); });
        Flex(FlexProps{}
                 .vertical(true)
                 .gap(dp(spacing.gap))
                 .layout(LayoutStyle{}
                             .width(width)
                             .margin_left(dp(spacing.margin))
                             .margin_right(dp(spacing.margin))
                             .margin_top(dp(spacing.margin))
                             .margin_bottom(dp(spacing.margin))),
             [=] {
                 Flex(FlexProps{}.align(FlexAlign::Center).justify(FlexJustify::SpaceBetween), [=] {
                     Flex(FlexProps{}.align(FlexAlign::Center).gap(dp(spacing.gap)), [=] {
                         Title(TypographyLevel::H3, title);
                         subtitle();
                     });
                     action();
                 });
                 body();
             });
    });
}

ryn::ThemeConfig pageTheme(bool dark, bool compact) {
    ryn::ThemeConfig config;
    // The shared header owns its spacing. Paragraph margins would shift the heading off the action axis.
    config.typography.tokens.title_margin_top_em = 0.0F;
    config.typography.tokens.title_margin_bottom_em = 0.0F;
    if (dark) {
        config.algorithms.push_back(ryn::ThemeAlgorithm::Dark);
    }
    if (compact) {
        config.algorithms.push_back(ryn::ThemeAlgorithm::Compact);
    }
    return config;
}

ryn::WindowOptions pageWindow(DesktopPage kind, const ryn::ThemeConfig& config) {
    const auto theme = ryn::resolve_theme(config);
    const Spacing spacing{theme};
    const auto height = kind == DesktopPage::Monitor
                            ? spacing.monitorFixedHeight + Spacing::initialLogRows * spacing.row
                            : spacing.devicesHeight;
    ryn::WindowOptions options;
    options.title = kind == DesktopPage::Monitor ? u8"设备监控 · RynUI" : u8"设备管理 · RynUI";
    options.width = 1000;
    options.minimumWidth = 760;
    options.height = static_cast<int>(std::ceil(height));
    options.minimumHeight = options.height;
    const auto base = theme.map().color_background_base;
    const auto tint = theme.alias().color_background_container_disabled;
    const auto mix = [tint](float a, float b) {
        return std::lerp(a, b, tint.alpha());
    };
    options.background =
        ryn::Color{mix(base.red(), tint.red()), mix(base.green(), tint.green()), mix(base.blue(), tint.blue())};
    return options;
}

} // namespace rynui::desktop
