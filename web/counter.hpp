#pragma once

#include <ryn/button.hpp>
#include <ryn/flex.hpp>
#include <ryn/typography.hpp>
#include <ryn/window_size.hpp>

#include <memory>
#include <string>

namespace rynui::web {

inline void counter(ryn::Binding<ryn::WindowSize> viewport, std::shared_ptr<ryn::Signal<int>> count) {
    using namespace ryn;
    LayoutStyle bounds;
    bounds.width(ryn::bind([=] { return dp(viewport.get().width); }));
    bounds.height(ryn::bind([=] { return dp(viewport.get().height); }));
    Flex(FlexProps{}
             .vertical(true)
             .align(FlexAlign::Center)
             .justify(FlexJustify::Center)
             .gap(SpaceSize::Middle)
             .layout(bounds),
         [=] {
             Title(TitleProps{}.level(TypographyLevel::H3).content(ryn::bind([=] {
                 return String::from_utf8("Count · " + std::to_string(count->get())).value();
             })));
             Flex(FlexProps{}.gap(SpaceSize::Small), [=] {
                 Button(ButtonProps{}.disabled(ryn::bind([=] { return count->get() == 0; })).onClick([=] {
                     count->set(0);
                 }),
                        [] { Text(u8"归零"); });
                 Button(ButtonProps{}.type(ButtonType::Primary).onClick([=] { count->set(count->get() + 1); }),
                        [] { Text(u8"增加"); });
             });
         });
}

} // namespace rynui::web
