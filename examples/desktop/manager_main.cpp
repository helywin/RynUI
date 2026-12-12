#include "launch.hpp"

#include <memory>

int main(int argc, char** argv) {
    using namespace rynui::desktop;
    Launch launch;
    if (!launch.parse(argc, argv)) {
        return 2;
    }
    const auto theme = pageTheme(launch.dark, launch.compact);
    auto options = pageWindow(DesktopPage::Devices, theme);
    const auto model = std::make_shared<Devices>();
    if (launch.smoke) {
        options.hidden = true;
        options.onFrame = [model](const ryn::WindowStats& stats) {
            if (model->query.get().empty()) {
                model->search(u8"车间");
            } else {
                finishSmoke(stats);
            }
        };
    }
    return ryn::run(options, [&] {
        const auto window = ryn::currentWindow();
        devicesPage(theme, ryn::bind([window] { return window.size(); }), model);
    });
}
