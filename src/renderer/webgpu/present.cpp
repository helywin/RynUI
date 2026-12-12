#include "renderer/webgpu/present.hpp"

#include <emscripten.h>

#include <bit>

namespace ryn::detail::webgpu {
namespace {

static_assert(sizeof(canvas::Texture) == 24 && offsetof(canvas::Texture, pixels) == 20);

// clang-format off
EM_JS(int, submit_gpu, (int width, int height, unsigned color, unsigned ownerLow, unsigned ownerHigh,
    const void* items, unsigned count, const void* batches, unsigned batchCount,
    const void* textures, unsigned textureCount), {
    const host = Module['rynHost'];
    if (!host.gpu) return 0;
    return host.submitGpu(HEAPU8.buffer, width, height, color, ownerLow, ownerHigh,
                          items, count, batches, batchCount, textures, textureCount) ? 1 : 0;
});
// clang-format on

} // namespace

bool present(const canvas::Frame& frame, SceneDeviceMetrics metrics, canvas::Pixel clear, std::uint64_t owner) {
    return submit_gpu(metrics.pixel_width, metrics.pixel_height, std::bit_cast<std::uint32_t>(clear),
                      static_cast<std::uint32_t>(owner), static_cast<std::uint32_t>(owner >> 32), frame.items.data(),
                      frame.items.size(), frame.batches.data(), frame.batches.size(), frame.textures.data(),
                      frame.textures.size()) != 0;
}

} // namespace ryn::detail::webgpu
