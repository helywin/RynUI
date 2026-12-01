#pragma once

#include "renderer/common/scene_backend.hpp"

#include <memory>
#include <string>
#include <thread>
#include <vector>

namespace ryn::detail {

enum class RecordingFailure { none, begin, create, upload, commit, upload_exception, create_exception };

[[nodiscard]] constexpr SceneBackendCapabilities recording_scene_capabilities() noexcept {
    auto value = baseline_scene_capabilities();
    value.exterior_shadows = true;
    value.device_box_shadows = true;
    value.bottom_borders = true;
    value.glyph_coverage_transfer = true;
    value.effect_paints = true;
    value.effect_arc_caps = true;
    value.effect_paint_abi_version = effect_paint_abi_version;
    value.effect_linear_fields = true;
    value.effect_conic_fields = true;
    value.effect_underlays = true;
    value.cap_geometry_abi_version = cap_geometry_abi_version;
    value.scene_composition_version = graphics::scene_composition_version;
    value.rounded_clip_abi_version = rounded_clip_abi_version;
    value.backdrop_filter_abi_version = backdrop_filter_abi_version;
    value.masked_groups = true;
    value.opacity_groups = true;
    value.rounded_clip = true;
    value.cropped_target_coordinates = true;
    value.premultiplied_targets = true;
    value.target_sampling = true;
    value.gaussian_backdrop = true;
    value.maximum_composition_target_width = 16384;
    value.maximum_composition_target_height = 16384;
    value.maximum_composition_bytes = 512ULL * 1024 * 1024;
    value.maximum_composition_frames = 2;
    value.maximum_composition_depth = 32;
    value.maximum_composition_groups = 4096;
    value.maximum_composition_ops = 1048576;
    value.maximum_gaussian_radius = 256;
    value.maximum_gaussian_weight_bytes = 16ULL * 1024 * 1024;
    return value;
}

struct RecordedDraw final {
    graphics::SceneDrawCommand command;
    std::vector<std::byte> instance_bytes;
    GlyphGpuTextureHandle texture{};
    std::uint64_t epoch{};
    RoundedEffectDrawBinding effect_binding;
    std::vector<std::byte> effect_link_bytes;
    // Unique referenced records in first-use order, paired with their global table indices.
    std::vector<std::uint32_t> effect_field_indices;
    std::vector<std::byte> effect_field_bytes;
    std::vector<std::uint32_t> effect_stop_indices;
    std::vector<std::byte> effect_stop_bytes;
    std::vector<std::byte> cap_geometry_bytes;
};

struct RecordingCounters final {
    std::uint64_t uploads{};
    std::uint64_t uploaded_bytes{};
    std::uint64_t commits{};
    std::uint64_t cancels{};
    std::uint64_t frames{};
    std::uint64_t deferred{};
    std::uint64_t rejected_releases{};
};

// This is a data/ordering backend, not a rasterizer or a GPU performance model.
class RecordingRenderer final : public SceneBackend {
public:
    explicit RecordingRenderer(SceneBackendCapabilities capabilities = recording_scene_capabilities())
        : capabilities_(capabilities) {}

    ~RecordingRenderer() override;

    [[nodiscard]] std::uint64_t device_epoch() const noexcept override {
        return epoch_;
    }

    [[nodiscard]] SceneBackendCapabilities capabilities() const noexcept override {
        return capabilities_;
    }

    void fail_next(RecordingFailure failure, std::size_t after = 0) noexcept;
    void reset_device();
    void reset_device(SceneBackendCapabilities capabilities);

    void set_surface_available(bool value) noexcept {
        surface_available_ = value;
    }

    [[nodiscard]] const RecordingCounters& counters() const noexcept {
        return counters_;
    }

    [[nodiscard]] std::span<const RecordedDraw> draws() const noexcept {
        return draws_;
    }

    [[nodiscard]] std::size_t live_resources() const noexcept;
    [[nodiscard]] std::span<const std::byte> buffer_bytes(void* handle) const;
    [[nodiscard]] std::span<const std::byte> texture_bytes(void* handle) const;

    struct CompositionRecord final {
        graphics::SceneCompositionOp operation;
        void* target{};
        void* source{};
        void* filtered{};
    };

    [[nodiscard]] std::span<const CompositionRecord> composition_records() const noexcept {
        return composition_records_;
    }

    void set_auto_complete_frames(bool value) noexcept {
        auto_complete_frames_ = value;
    }

    void complete_frames() noexcept {
        completed_composition_fence_ = composition_fence_;
    }

    void* create_composition_target(CompositionTargetSpec) override;
    void release_composition_target(void*) noexcept override;
    void* create_composition_weights(std::size_t) override;
    bool upload_composition_weights(void*, std::span<const std::byte>) override;
    void release_composition_weights(void*) noexcept override;
    bool composition_fence_complete(std::uint64_t) override;
    void wait_composition_fence(std::uint64_t) noexcept override;
    bool begin_upload_batch() override;
    bool finish_upload_batch() override;
    void cancel_upload_batch() noexcept override;
    void* create_image_texture(std::uint32_t width, std::uint32_t height) override;
    void* create_image_buffer(std::size_t size) override;
    bool upload_image_texture(void*, const ImageTextureUpload&) override;
    bool upload_image_buffer(void*, std::size_t, std::span<const std::byte>) override;
    void release_image_texture(void*) noexcept override;
    void release_image_buffer(void*) noexcept override;
    void draw_image(std::uint32_t index, std::uint32_t generation) override;
    void* create_vertex_buffer(std::size_t size) override;
    void release_buffer(void* handle) noexcept override;
    bool upload(void* handle, std::size_t offset, std::span<const std::byte> bytes) override;
    void* create_glyph_sampler() override;
    void* create_glyph_texture(std::uint32_t width, std::uint32_t height) override;
    void* create_glyph_buffer(std::size_t size) override;
    bool upload_glyph_texture(void* handle, const GlyphTextureUpload& upload) override;
    bool upload_glyph_buffer(void* handle, std::size_t offset, std::span<const std::byte> bytes) override;
    void release_glyph_buffer(void* handle) noexcept override;
    void release_glyph_texture(void* handle) noexcept override;
    void release_glyph_sampler(void* handle) noexcept override;
    void* create_effect_buffer(std::size_t size) override;
    bool upload_effect_buffer(void* handle, std::size_t offset, std::span<const std::byte> bytes) override;
    void release_effect_buffer(void* handle) noexcept override;
    void* create_effect_paint_buffer(EffectPaintBufferKind kind, std::size_t size) override;
    bool upload_effect_paint_buffer(EffectPaintBufferKind kind, void* handle, std::size_t offset,
                                    std::span<const std::byte> bytes) override;
    void release_effect_paint_buffer(EffectPaintBufferKind kind, void* handle) noexcept override;
    void* create_cap_geometry_buffer(std::size_t size) override;
    bool upload_cap_geometry_buffer(void* handle, std::size_t offset, std::span<const std::byte> bytes) override;
    void release_cap_geometry_buffer(void* handle) noexcept override;

    [[nodiscard]] const char* last_error() const noexcept override {
        return error_.c_str();
    }

    [[nodiscard]] const char* glyph_gpu_error() const noexcept override {
        return last_error();
    }

    [[nodiscard]] const char* effect_gpu_error() const noexcept override {
        return last_error();
    }

    void draw_quad(std::uint32_t first, std::uint32_t count) override;
    void draw_glyph(std::uint32_t page, std::uint32_t first, std::uint32_t count) override;
    void draw_rounded_effect(std::uint32_t first, std::uint32_t count) override;
    runtime::FrameSubmissionResult submit_frame(animation::AnimationTime time) override;

private:
    enum class Kind {
        quad,
        glyph,
        effect,
        texture,
        sampler,
        image_texture,
        image_buffer,
        effect_link,
        effect_field,
        effect_stop,
        cap_geometry,
        composition_target,
        composition_weights
    };
    [[nodiscard]] static Kind paint_kind(EffectPaintBufferKind kind) noexcept;

    struct Resource final {
        Kind kind;
        std::uint64_t epoch;
        bool live{true};
        std::uint32_t width{};
        std::uint32_t height{};
        std::vector<std::byte> bytes;
    };

    struct Upload final {
        Resource* resource;
        std::size_t offset{};
        graphics::GlyphAtlasRect rectangle{};
        std::uint32_t pitch{};
        std::vector<std::byte> bytes;
    };

    void require_owner() const;
    [[nodiscard]] bool inject(RecordingFailure stage);
    void* create(Kind kind, std::size_t size, std::uint32_t width = 0, std::uint32_t height = 0);
    Resource* find(void* handle) const noexcept;
    Resource& require(void* handle, Kind kind) const;
    void release(void* handle, Kind kind) noexcept;
    bool upload_buffer(void* handle, Kind kind, std::size_t offset, std::span<const std::byte> bytes);
    void record(graphics::SceneDrawKind kind, void* handle, Kind resource_kind, std::uint32_t first,
                std::uint32_t count, std::uint32_t limit, std::size_t stride,
                std::uint32_t page = graphics::invalid_glyph_atlas_page, void* texture = nullptr);

    std::thread::id owner_{std::this_thread::get_id()};
    SceneBackendCapabilities capabilities_;
    std::uint64_t epoch_{1};
    bool batch_{};
    bool surface_available_{true};
    bool drawing_{};
    RecordingFailure failure_{RecordingFailure::none};
    std::size_t failure_after_{};
    std::string error_;
    std::vector<std::unique_ptr<Resource>> resources_;
    std::vector<Upload> pending_;
    std::vector<RecordedDraw> draws_;
    RecordingCounters counters_;
    std::vector<CompositionRecord> composition_records_;
    std::uint64_t composition_fence_{};
    std::uint64_t completed_composition_fence_{};
    bool auto_complete_frames_{true};
};

} // namespace ryn::detail
