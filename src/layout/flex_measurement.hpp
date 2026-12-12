#pragma once

#include "layout/layout_engine.hpp"

namespace ryn::layout {

// Direction and free-space placement leave the line measurements intact.
// Stretch can reflow children, and baseline alignment changes the line extent.
[[nodiscard]] inline bool can_reuse_flex_measurement(FlexLayout previous, const FlexLayout& next) {
    const auto positions_only = [](FlexAlign align) {
        return align != FlexAlign::baseline && align != FlexAlign::stretch;
    };
    if (positions_only(previous.align) && positions_only(next.align)) {
        previous.align = next.align;
    }
    previous.justify = next.justify;
    previous.right_to_left = next.right_to_left;
    return previous == next;
}

} // namespace ryn::layout
