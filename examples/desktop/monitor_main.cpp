#include "launch.hpp"

#include <memory>

int main(int argc, char** argv) {
    using namespace rynui::desktop;
    Launch launch;
    if (!launch.parse(argc, argv)) {
        return 2;
    }
    const auto theme = pageTheme(launch.dark, launch.compact);
    auto options = pageWindow(DesktopPage::Monitor, theme);
    const auto model = std::make_shared<Monitor>();
    if (launch.smoke) {
        options.hidden = true;
        options.onFrame = [model](const ryn::WindowStats& stats) {
            if (!model->running.get()) {
                finishSmoke(stats);
            } else if (model->log.get().size() >= 3) {
                model->stop();
            }
        };
    }
    const auto result = ryn::run(options, [&] {
        const auto window = ryn::currentWindow();
        const auto ui = window.dispatcher();
        model->start(ui);
        monitorPage(theme, ryn::bind([window] { return window.size(); }), model, [model, ui] {
            if (model->running.get()) {
                model->stop();
            } else {
                model->start(ui);
            }
        });
    });
    model->stop();
    return result;
}
