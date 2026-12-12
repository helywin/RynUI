#pragma once

#include "renderer/canvas/storage.hpp"
#include "renderer/common/scene_backend.hpp"

#include <array>
#include <cstdint>
#include <span>
#include <vector>

namespace ryn::detail::canvas {

// The same ordered, device-space instances drive GPU submission and software
// damage. No retained components, DOM objects or platform pointers cross here.
enum class Primitive : std::uint32_t { quad, glyph, image, effect, group };

struct alignas(16) Item final {
    // Prefix copied verbatim from the common packed instance (or group clip).
    std::array<std::array<float, 4>, 7> data{};
    std::array<float, 4> target{};
    std::array<float, 2> extent{};
    Primitive primitive{};
    std::uint32_t parameter{}; // Texture slot, or group-owned edge coverage.
    friend bool operator==(const Item&, const Item&) = default;
};

enum class Operation : std::uint32_t { draw, begin, end };

struct Batch final {
    Operation operation{};
    std::uint32_t first{};
    std::uint32_t count{};
    std::uint32_t resource{};
};

struct Texture final {
    std::uint64_t revision{};
    std::uint32_t width{};
    std::uint32_t height{};
    std::uint32_t channels{};
    const std::byte* pixels{};
};

static_assert(sizeof(Item) == 144 && offsetof(Item, target) == 112 && offsetof(Item, primitive) == 136);
static_assert(sizeof(Batch) == 16);

struct Frame final {
    std::vector<Item> items;
    std::vector<Batch> batches;
    std::vector<Texture> textures;

    // Unsupported effects use the complete reference path for this frame.
    bool prepare(const SceneAttachment& scene, const Pool& pool);
};

using Present = bool (*)(const Frame&, SceneDeviceMetrics, Pixel, std::uint64_t);

// Only independent, unfiltered draws can be clipped to a changed subregion.
// The previous snapshot owns values, never a borrowed scene or texture.
class Damage final {
public:
    void discard() noexcept {
        valid_ = false;
    }

    std::span<const CompositionCrop> compare(Frame& frame, SceneDeviceMetrics metrics, Pixel background);

private:
    bool valid_{};
    Pixel background_{};
    SceneDeviceMetrics metrics_{};
    std::vector<Item> previous_;
    std::vector<std::uint64_t> textures_;
    std::vector<CompositionCrop> regions_;
};

} // namespace ryn::detail::canvas
