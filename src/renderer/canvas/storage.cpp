#include "renderer/canvas/canvas_renderer.hpp"

#include <algorithm>

namespace ryn::detail {
namespace {
using canvas::Kind;
constexpr std::size_t buffer_limit = 64U * 1024U * 1024U;
constexpr std::uint32_t texture_limit = 4096;
constexpr std::uint32_t surface_limit = 8192;

Kind paint_kind(EffectPaintBufferKind kind) noexcept {
    switch (kind) {
    case EffectPaintBufferKind::link:
        return Kind::link;
    case EffectPaintBufferKind::field:
        return Kind::field;
    case EffectPaintBufferKind::stop:
        return Kind::stop;
    }
    std::terminate();
}

void* texture(canvas::Pool& pool, Kind kind, std::uint32_t w, std::uint32_t h, std::size_t channels) {
    const auto limit = kind == Kind::target ? surface_limit : texture_limit;
    if (!w || !h || w > limit || h > limit || std::uint64_t(w) * h * channels > buffer_limit) {
        return nullptr;
    }
    return pool.create(kind, w * h * channels, w, h);
}
} // namespace

namespace canvas {
void* Pool::create(Kind kind, std::size_t size, std::uint32_t width, std::uint32_t height) {
    if (!size || size > buffer_limit) {
        return nullptr;
    }
    auto value = std::make_unique<Storage>(kind, size, width, height);
    value->revision = ++revision_;
    auto* handle = value.get();
    owned_.emplace(handle, std::move(value));
    return handle;
}

Storage* Pool::find(Kind kind, void* handle) const noexcept {
    const auto it = owned_.find(handle);
    return it == owned_.end() || it->second->kind != kind ? nullptr : it->second.get();
}

Storage& Pool::get(Kind kind, void* handle) const {
    auto* resource = find(kind, handle);
    if (!resource) {
        throw std::logic_error("Missing or incompatible canvas binding");
    }
    return *resource;
}

void Pool::release(Kind kind, void* handle) noexcept {
    if (auto* destination = find(kind, handle)) {
        for (auto& upload : pending_) {
            if (upload.target == destination) {
                upload.target = nullptr;
            }
        }
        owned_.erase(handle);
    }
}

bool Pool::begin() noexcept {
    if (active_) {
        return false;
    }
    active_ = true;
    return true;
}

bool Pool::write(Kind kind, void* handle, std::size_t offset, std::span<const std::byte> bytes) {
    auto* destination = find(kind, handle);
    if (!active_ || !destination || offset > destination->bytes.size() ||
        bytes.size() > destination->bytes.size() - offset) {
        return false;
    }
    if (!bytes.empty()) {
        rows(*destination, offset, bytes.size(), bytes.data(), bytes.size(), bytes.size(), 1);
    }
    return true;
}

void Pool::rows(Storage& target, std::size_t offset, std::size_t pitch, const std::byte* source,
                std::size_t sourcePitch, std::size_t rowBytes, std::size_t height) {
    Pending next{&target, offset, pitch, rowBytes, std::vector<std::byte>(rowBytes * height)};
    for (std::size_t y = 0; y < height; ++y) {
        std::memcpy(next.data.data() + y * rowBytes, source + y * sourcePitch, rowBytes);
    }
    pending_.push_back(std::move(next));
}

bool Pool::commit() noexcept {
    if (!active_ || std::ranges::any_of(pending_, [](const auto& item) { return !item.target; })) {
        return false;
    }
    for (const auto& item : pending_) {
        item.target->revision = ++revision_;
        auto* dest = item.target->bytes.data() + item.offset;
        for (std::size_t i = 0; i < item.data.size() / item.rowBytes; ++i) {
            std::memcpy(dest + i * item.pitch, item.data.data() + i * item.rowBytes, item.rowBytes);
        }
    }
    cancel();
    return true;
}

void Pool::cancel() noexcept {
    pending_.clear();
    active_ = false;
}
} // namespace canvas

SceneBackendCapabilities CanvasRenderer::capabilities() const noexcept {
    auto caps = baseline_scene_capabilities();
    caps.maximum_buffer_bytes = buffer_limit;
    caps.maximum_texture_width = texture_limit;
    caps.maximum_texture_height = texture_limit;
    caps.exterior_shadows = true;
    caps.device_box_shadows = true;
    caps.bottom_borders = true;
    caps.effect_paints = true;
    caps.effect_arc_caps = true;
    caps.effect_paint_abi_version = effect_paint_abi_version;
    caps.effect_linear_fields = true;
    caps.effect_conic_fields = true;
    caps.effect_underlays = true;
    caps.cap_geometry_abi_version = cap_geometry_abi_version;
    caps.scene_composition_version = graphics::scene_composition_version;
    caps.rounded_clip_abi_version = rounded_clip_abi_version;
    caps.backdrop_filter_abi_version = backdrop_filter_abi_version;
    caps.masked_groups = true;
    caps.opacity_groups = true;
    caps.rounded_clip = true;
    caps.cropped_target_coordinates = true;
    caps.premultiplied_targets = true;
    caps.target_sampling = true;
    caps.gaussian_backdrop = true;
    caps.maximum_composition_target_width = surface_limit;
    caps.maximum_composition_target_height = surface_limit;
    caps.maximum_composition_bytes = buffer_limit;
    caps.maximum_composition_frames = 1;
    caps.maximum_composition_depth = 32;
    caps.maximum_composition_groups = 2048;
    caps.maximum_composition_ops = 262144;
    caps.maximum_gaussian_radius = 128;
    caps.maximum_gaussian_weight_bytes = 1024U * 1024U;
    return caps;
}

bool CanvasRenderer::begin_upload_batch() {
    return !drawing_ && pool_.begin();
}

bool CanvasRenderer::finish_upload_batch() {
    return pool_.commit();
}

void CanvasRenderer::cancel_upload_batch() noexcept {
    pool_.cancel();
}

void* CanvasRenderer::create_glyph_sampler() {
    return this;
}

void CanvasRenderer::release_glyph_sampler(void*) noexcept {}

void* CanvasRenderer::create_glyph_texture(std::uint32_t w, std::uint32_t h) {
    return texture(pool_, Kind::glyphTexture, w, h, 1);
}

void* CanvasRenderer::create_image_texture(std::uint32_t w, std::uint32_t h) {
    return texture(pool_, Kind::imageTexture, w, h, 4);
}

void CanvasRenderer::release_glyph_texture(void* h) noexcept {
    pool_.release(Kind::glyphTexture, h);
}

void CanvasRenderer::release_image_texture(void* h) noexcept {
    pool_.release(Kind::imageTexture, h);
}

bool CanvasRenderer::upload_glyph_texture(void* handle, const GlyphTextureUpload& src) {
    auto* dst = pool_.find(Kind::glyphTexture, handle);
    if (!pool_.uploading() || !dst) {
        return false;
    }
    try {
        validate_glyph_texture_upload(src, dst->width, dst->height);
    } catch (const std::out_of_range&) {
        return false;
    }
    const auto r = src.rectangle;
    pool_.rows(*dst, std::size_t(r.y) * dst->width + r.x, dst->width, src.bytes.data() + src.source_offset,
               src.source_row_pitch, r.width, r.height);
    return true;
}

bool CanvasRenderer::upload_image_texture(void* handle, const ImageTextureUpload& src) {
    auto* dst = pool_.find(Kind::imageTexture, handle);
    if (!pool_.uploading() || !dst) {
        return false;
    }
    try {
        validate_image_texture_upload(src, dst->width, dst->height);
    } catch (const std::invalid_argument&) {
        return false;
    }
    pool_.rows(*dst, 0, src.width * 4, src.bytes.data() + src.source_offset, src.source_row_pitch, src.width * 4,
               src.height);
    return true;
}

void* CanvasRenderer::create_vertex_buffer(std::size_t size) {
    return pool_.create(Kind::quad, size);
}

bool CanvasRenderer::upload(void* handle, std::size_t offset, std::span<const std::byte> bytes) {
    return pool_.write(Kind::quad, handle, offset, bytes);
}

void CanvasRenderer::release_buffer(void* handle) noexcept {
    pool_.release(Kind::quad, handle);
}

void* CanvasRenderer::create_glyph_buffer(std::size_t size) {
    return pool_.create(Kind::glyph, size);
}

bool CanvasRenderer::upload_glyph_buffer(void* handle, std::size_t offset, std::span<const std::byte> bytes) {
    return pool_.write(Kind::glyph, handle, offset, bytes);
}

void CanvasRenderer::release_glyph_buffer(void* handle) noexcept {
    pool_.release(Kind::glyph, handle);
}

void* CanvasRenderer::create_image_buffer(std::size_t size) {
    return pool_.create(Kind::image, size);
}

bool CanvasRenderer::upload_image_buffer(void* handle, std::size_t offset, std::span<const std::byte> bytes) {
    return pool_.write(Kind::image, handle, offset, bytes);
}

void CanvasRenderer::release_image_buffer(void* handle) noexcept {
    pool_.release(Kind::image, handle);
}

void* CanvasRenderer::create_effect_buffer(std::size_t size) {
    return pool_.create(Kind::effect, size);
}

bool CanvasRenderer::upload_effect_buffer(void* handle, std::size_t offset, std::span<const std::byte> bytes) {
    return pool_.write(Kind::effect, handle, offset, bytes);
}

void CanvasRenderer::release_effect_buffer(void* handle) noexcept {
    pool_.release(Kind::effect, handle);
}

void* CanvasRenderer::create_effect_paint_buffer(EffectPaintBufferKind kind, std::size_t size) {
    return pool_.create(paint_kind(kind), size);
}

bool CanvasRenderer::upload_effect_paint_buffer(EffectPaintBufferKind kind, void* handle, std::size_t offset,
                                                std::span<const std::byte> bytes) {
    return pool_.write(paint_kind(kind), handle, offset, bytes);
}

void CanvasRenderer::release_effect_paint_buffer(EffectPaintBufferKind kind, void* handle) noexcept {
    pool_.release(paint_kind(kind), handle);
}

void* CanvasRenderer::create_cap_geometry_buffer(std::size_t size) {
    return pool_.create(Kind::cap, size);
}

bool CanvasRenderer::upload_cap_geometry_buffer(void* handle, std::size_t offset, std::span<const std::byte> bytes) {
    return pool_.write(Kind::cap, handle, offset, bytes);
}

void CanvasRenderer::release_cap_geometry_buffer(void* handle) noexcept {
    pool_.release(Kind::cap, handle);
}

void* CanvasRenderer::create_composition_weights(std::size_t size) {
    return pool_.create(Kind::weights, size);
}

bool CanvasRenderer::upload_composition_weights(void* handle, std::span<const std::byte> bytes) {
    return pool_.write(Kind::weights, handle, 0, bytes);
}

void CanvasRenderer::release_composition_weights(void* handle) noexcept {
    pool_.release(Kind::weights, handle);
}

void* CanvasRenderer::create_composition_target(CompositionTargetSpec spec) {
    return texture(pool_, Kind::target, spec.width, spec.height, sizeof(Pixel));
}

void CanvasRenderer::release_composition_target(void* handle) noexcept {
    pool_.release(Kind::target, handle);
}

} // namespace ryn::detail
