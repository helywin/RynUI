#pragma once

#include "renderer/canvas/frame.hpp"

namespace ryn::detail::webgpu {

// Returns false before handing a frame back to the shared software renderer.
bool present(const canvas::Frame& frame, SceneDeviceMetrics metrics, canvas::Pixel clear, std::uint64_t owner);

} // namespace ryn::detail::webgpu
