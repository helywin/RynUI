#pragma once

#include "devices.hpp"
#include "monitor.hpp"

#include <ryn/desktop.hpp>
#include <ryn/layout_style.hpp>
#include <ryn/theme.hpp>

#include <functional>
#include <memory>

namespace rynui::desktop {

enum class DesktopPage { Monitor, Devices };

// Both pages use the same content edges, row rhythm and action alignment.
struct Spacing final {
    static constexpr std::size_t initialLogRows = 5;
    float margin;
    float gap;
    float inlineGap;
    float unit;
    float row;
    float monitorFixedHeight;
    float devicesHeight;

    explicit Spacing(const ryn::ThemeSnapshot& theme);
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
