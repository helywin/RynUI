#pragma once

#include "pages.hpp"

#include <ryn/form.hpp>
#include <ryn/flex.hpp>
#include <ryn/typography.hpp>

#include <algorithm>
#include <functional>
#include <string>
#include <string_view>
#include <utility>

namespace rynui::web {

struct Example final {
    std::function<void(const ryn::ThemeConfig&, ryn::Binding<ryn::WindowSize>)> render;
    float width{};
    float height{};
    std::function<void(bool)> visibility{};
    float narrowWidth{};
    float narrowHeight{};

    bool narrow(float available) const {
        return narrowWidth > 0 && available < width;
    }
};

Example orders();
Example board();
Example onboarding();

inline ryn::String text(std::string_view value) {
    return ryn::String::from_utf8(value).value();
}

inline std::string folded(const ryn::String& value) {
    std::string result(value.bytes());
    for (auto& c : result) {
        if (c >= 'A' && c <= 'Z') {
            c = static_cast<char>(c - 'A' + 'a');
        }
    }
    return result;
}

inline void required(ryn::FormField<ryn::String>& field, ryn::String message) {
    ryn::FormRule nonblank;
    nonblank.whitespace = true;
    nonblank.message = message;
    field.required(message).rules({nonblank});
}

inline void secondary(ryn::Prop<ryn::String> value) {
    ryn::Text(ryn::TypographyProps{}.type(ryn::TypographyType::Secondary).content(std::move(value)));
}

inline void pairRow(ryn::String name, ryn::Binding<ryn::String> value) {
    using namespace ryn;
    Flex(FlexProps{}.align(FlexAlign::Center).justify(FlexJustify::SpaceBetween).gap(SpaceSize::Middle), [=] {
        secondary(name);
        Text(TypographyProps{}.content(value).ellipsis(TypographyEllipsis{}));
    });
}

inline std::vector<ryn::SelectOption> choices(const std::vector<ryn::String>& labels) {
    std::vector<ryn::SelectOption> options;
    for (const auto& label : labels) {
        ryn::SelectOption item;
        item.value = ryn::SelectValue{label};
        item.label = label;
        options.push_back(std::move(item));
    }
    return options;
}

inline ryn::String choice(const ryn::SelectSelection& selected) {
    if (selected) {
        if (const auto* label = std::get_if<ryn::String>(&selected->storage())) {
            return *label;
        }
    }
    return {};
}

} // namespace rynui::web
