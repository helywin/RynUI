#pragma once

#include "pages.hpp"

#include <iostream>
#include <string_view>

namespace rynui::desktop {

struct Launch final {
    bool dark{};
    bool compact{};
    bool smoke{};

    bool parse(int argc, char** argv) {
        for (int i = 1; i < argc; ++i) {
            const std::string_view option(argv[i]);
            if (option == "--dark") {
                dark = true;
            } else if (option == "--compact") {
                compact = true;
            } else if (option == "--smoke") {
                smoke = true;
            } else {
                std::cerr << "Usage: " << argv[0] << " [--dark] [--compact] [--smoke]\n";
                return false;
            }
        }
        return true;
    }
};

inline void finishSmoke(const ryn::WindowStats& frame) {
    std::cout << "backend=" << frame.backend.bytes() << " shader=" << frame.shader.bytes()
              << " system_fonts=" << frame.systemFonts << " frames=" << frame.frames
              << " signals=" << frame.signalUpdates << " dirty_nodes=" << frame.dirtyNodes
              << " layouts=" << frame.layoutPasses << " primitives=" << frame.primitiveUpdates
              << " uploaded_bytes=" << frame.uploadedBytes << " draw_calls=" << frame.drawCalls << '\n';
    ryn::currentWindow().close();
}

} // namespace rynui::desktop
