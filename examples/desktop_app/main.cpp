#include <ryn/rynui.hpp>

#include <iostream>
#include <string>
#include <string_view>

int main(int argc, char** argv) {
    ryn::Signal<int> count{0};
    ryn::WindowOptions options;
    options.title = u8"RynUI · 计数器";
    options.width = 480;
    options.height = 320;
    if (argc == 2 && std::string_view(argv[1]) == "--smoke") {
        options.hidden = true;
        options.onFrame = [&](const ryn::WindowStats& frame) {
            if (!count.get()) {
                ryn::currentWindow().dispatcher().ownerPost()([&] { count.set(1); });
            } else {
                std::cout << "desktop_app frames=" << frame.frames << " backend=" << frame.backend.bytes()
                          << " shader=" << frame.shader.bytes() << " system_fonts=" << frame.systemFonts << '\n';
                ryn::currentWindow().close();
            }
        };
    }
    return ryn::run(options, [&] {
        const auto window = ryn::currentWindow();
        ryn::LayoutStyle viewport;
        viewport.width(ryn::bind([window] { return ryn::dp(window.size().width); }));
        viewport.height(ryn::bind([window] { return ryn::dp(window.size().height); }));
        ryn::Flex(ryn::FlexProps{}
                      .vertical(true)
                      .align(ryn::FlexAlign::Center)
                      .justify(ryn::FlexJustify::Center)
                      .gap(ryn::SpaceSize::Middle)
                      .layout(viewport),
                  [&] {
                      ryn::Title(ryn::TitleProps{}.level(ryn::TypographyLevel::H3).content(ryn::bind([&] {
                          return ryn::String::from_utf8("Count · " + std::to_string(count.get())).value();
                      })));
                      ryn::Button(ryn::ButtonProps{}.type(ryn::ButtonType::Primary).onClick([&] {
                          count.set(count.get() + 1);
                      }),
                                  [] { ryn::Text(u8"增加"); });
                  });
    });
}
