#pragma once

#include "devices.hpp"
#include "monitor.hpp"

#include <ryn/card.hpp>
#include <ryn/desktop.hpp>
#include <ryn/layout_style.hpp>
#include <ryn/theme.hpp>

#include <functional>
#include <memory>

namespace rynui::desktop {

enum class DesktopPage { Monitor, Devices };

// Shared by the native and browser applications. Switch at the page boundary,
// keeping typography and control heights unchanged on narrow screens.
struct Spacing final {
    static constexpr float fullWidth = 760;
    static constexpr float minWidth = 352;
    static constexpr std::size_t initialLogRows = 5;
    bool narrow;
    ryn::CardSize cardSize;
    float cardPadding;
    float margin;
    float gap;
    float inlineGap;
    float unit;
    float row;
    float summaryHeight;
    float tableFrameHeight;
    float monitorFixedHeight;
    float devicesHeight;

    explicit Spacing(const ryn::ThemeSnapshot& theme, bool narrow = false);
    [[nodiscard]] float cardContentWidth(float viewportWidth) const;
    [[nodiscard]] ryn::Binding<float> modalWidth(ryn::Binding<ryn::WindowSize> view, float preferred) const;
    [[nodiscard]] float logHeight(float windowHeight) const;
};

ryn::LayoutStyle fill();
void page(const ryn::ThemeConfig& theme, ryn::Binding<ryn::WindowSize> viewport, Spacing spacing, ryn::String title,
          std::function<void()> subtitle, std::function<void()> action, std::function<void()> body);

ryn::ThemeConfig pageTheme(bool dark, bool compact);
ryn::WindowOptions pageWindow(DesktopPage kind, const ryn::ThemeConfig& config);
void monitorPage(const ryn::ThemeConfig& config, ryn::Binding<ryn::WindowSize> viewport,
                 const std::shared_ptr<Monitor>& model, std::function<void()> toggle);
void devicesPage(const ryn::ThemeConfig& config, ryn::Binding<ryn::WindowSize> viewport,
                 const std::shared_ptr<Devices>& model);

} // namespace rynui::desktop
