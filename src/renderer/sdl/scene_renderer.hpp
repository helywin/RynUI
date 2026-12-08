#pragma once

#include "graphics/glyph_scene.hpp"
#include "graphics/quad_primitive.hpp"
#include "platform/sdl/platform_state.hpp"
#include "renderer/sdl/gpu_binding.hpp"
#include "renderer/sdl/locked_shape_coverage.hpp"
#include "renderer/common/glyph_gpu_resources.hpp"
#include "renderer/sdl/buffer_upload_batch_layout.hpp"
#include "renderer/sdl/texture_upload_batch_layout.hpp"
#include "renderer/common/rounded_effect_gpu_resources.hpp"
#include "renderer/common/scene_backend.hpp"
#include "runtime/frame_scheduler.hpp"

#include <ryn/design_token.hpp>

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <span>
#include <string>
#include <vector>
#include <memory>
#include <unordered_map>

namespace ryn::detail {

struct SceneRendererCounters {
    std::uint64_t upload_submissions{};
    std::uint64_t uploaded_bytes{};
    std::uint64_t buffer_upload_regions{};
    std::uint64_t buffer_transfer_creations{};
    std::uint64_t buffer_transfer_maps{};
    std::uint64_t texture_transfer_creations{};
    std::uint64_t texture_transfer_maps{};
    std::uint64_t command_buffers{};
    std::uint64_t render_passes{};
    std::uint64_t quad_draws{};
    std::uint64_t glyph_draws{};
    std::uint64_t effect_draws{};
    std::uint64_t effect_instances{};
    std::uint64_t atlas_page_bindings{};
    std::uint64_t frame_submissions{};
    std::uint64_t no_texture_frames{};
    std::uint64_t effect_paint_pipeline_creations{};
    std::uint64_t effect_cap_pipeline_creations{};
    std::uint64_t locked_coverage_draws{};
};

struct SceneReadbackEvidence final {
    std::uint64_t readback_id{};
    std::uint64_t fence_id{};
    std::uint64_t scene_revision{};
    std::uint64_t renderer_owner{};
    std::uint64_t device_epoch{};
    SceneDeviceMetrics metrics;
    SceneDeviceMetrics scene_metrics;
    bool fence_completed{};
    bool source_bgra{};
    // Unavailable until the completed owned RGBA rows have actually been scanned.
    bool raw_alpha_available{};
    std::uint8_t raw_alpha_min{};
    std::uint8_t raw_alpha_max{};
    std::uint64_t raw_opaque_pixels{};
    std::uint64_t raw_total_pixels{};
    // Tight normalized RGBA bytes; diagnostic FNV-1a, not a cryptographic source identity.
    std::uint64_t raw_rgba_fnv1a64{};
    std::array<float, 4> clear_rgba{};
};

struct SceneRgbaReadback final {
    std::uint32_t width{};
    std::uint32_t height{};
    std::uint32_t row_pitch{};
    // Owned, top-left RGBA framebuffer bytes, without unpremultiplication.
    std::vector<std::byte> pixels;
    SceneReadbackEvidence evidence;
};

struct SceneDeviceDescription final {
    std::string name;
    std::string driver_name;
    std::string driver_version;
    std::string driver_info;
};

class SdlSceneRenderer final : public SceneBackend {
public:
    explicit SdlSceneRenderer(PlatformState& platform, bool debug_mode = default_sdl_gpu_debug,
                              bool locked_coverage = false);
    SdlSceneRenderer(const SdlSceneRenderer&) = delete;
    SdlSceneRenderer& operator=(const SdlSceneRenderer&) = delete;
    ~SdlSceneRenderer() override;

    bool attach_scene(const SceneAttachment& attachment) noexcept override;

    [[nodiscard]] std::uint64_t device_epoch() const noexcept override {
        return binding_.epoch();
    }

    [[nodiscard]] SceneBackendCapabilities capabilities() const noexcept override {
#if defined(RYNUI_SDL_TEST_HOOKS)
        if (pending_paint_validation_ || pending_cap_validation_) {
            auto candidate = capabilities_;
            candidate.effect_paints = true;
            candidate.effect_linear_fields = true;
            candidate.effect_conic_fields = true;
            candidate.effect_underlays = true;
            candidate.effect_arc_caps = pending_cap_validation_;
            return candidate;
        }
#endif
        return capabilities_;
    }

    bool resize_window(int width, int height);

    void set_clear_color(Color value) noexcept {
        clear_color_ = value;
    }

    detail::QuadGpuBufferHandle create_vertex_buffer(std::size_t size) override;
    void release_buffer(detail::QuadGpuBufferHandle buffer) noexcept override;
    bool upload(detail::QuadGpuBufferHandle buffer, std::size_t offset, std::span<const std::byte> bytes) override;
    [[nodiscard]] const char* last_error() const noexcept override;

    void* create_image_texture(std::uint32_t width, std::uint32_t height) override;
    void* create_image_buffer(std::size_t size) override;
    bool upload_image_texture(void*, const ImageTextureUpload&) override;
    bool upload_image_buffer(void*, std::size_t, std::span<const std::byte>) override;
    void release_image_texture(void*) noexcept override;
    void release_image_buffer(void*) noexcept override;
    void draw_image(std::uint32_t index, std::uint32_t generation) override;
    GlyphGpuSamplerHandle create_glyph_sampler() override;
    GlyphGpuTextureHandle create_glyph_texture(std::uint32_t width, std::uint32_t height) override;
    GlyphGpuBufferHandle create_glyph_buffer(std::size_t size) override;
    bool upload_glyph_texture(GlyphGpuTextureHandle texture, const GlyphTextureUpload& upload) override;
    bool upload_glyph_buffer(GlyphGpuBufferHandle buffer, std::size_t offset,
                             std::span<const std::byte> bytes) override;
    void release_glyph_buffer(GlyphGpuBufferHandle buffer) noexcept override;
    void release_glyph_texture(GlyphGpuTextureHandle texture) noexcept override;
    void release_glyph_sampler(GlyphGpuSamplerHandle sampler) noexcept override;
    [[nodiscard]] const char* glyph_gpu_error() const noexcept override;

    RoundedEffectGpuBufferHandle create_effect_buffer(std::size_t size) override;
    bool upload_effect_buffer(RoundedEffectGpuBufferHandle buffer, std::size_t offset,
                              std::span<const std::byte> bytes) override;
    bool upload_quad_coverage(QuadGpuBufferHandle, std::uint32_t, std::span<const graphics::QuadInstance>,
                              SceneDeviceMetrics) override;
    bool upload_effect_coverage(RoundedEffectGpuBufferHandle, std::uint32_t, std::span<const RoundedEffectGpuInstance>,
                                SceneDeviceMetrics) override;

    [[nodiscard]] bool locked_coverage() const noexcept {
        return locked_coverage_;
    }

    void release_effect_buffer(RoundedEffectGpuBufferHandle buffer) noexcept override;
    [[nodiscard]] const char* effect_gpu_error() const noexcept override;
    RoundedEffectGpuBufferHandle create_effect_paint_buffer(EffectPaintBufferKind kind, std::size_t size) override;
    bool upload_effect_paint_buffer(EffectPaintBufferKind kind, RoundedEffectGpuBufferHandle buffer, std::size_t offset,
                                    std::span<const std::byte> bytes) override;
    void release_effect_paint_buffer(EffectPaintBufferKind kind, RoundedEffectGpuBufferHandle buffer) noexcept override;
    RoundedEffectGpuBufferHandle create_cap_geometry_buffer(std::size_t size) override;
    bool upload_cap_geometry_buffer(RoundedEffectGpuBufferHandle buffer, std::size_t offset,
                                    std::span<const std::byte> bytes) override;
    void release_cap_geometry_buffer(RoundedEffectGpuBufferHandle buffer) noexcept override;

    void draw_quad(std::uint32_t first, std::uint32_t count) override;
    void draw_glyph(std::uint32_t atlas_page, std::uint32_t first, std::uint32_t count) override;
    void draw_rounded_effect(std::uint32_t first, std::uint32_t count) override;
    runtime::FrameSubmissionResult submit_frame(animation::AnimationTime frame_time) override;
    // Render the attached scene into a matching offscreen target for visual QA.
    bool save_frame_bmp(const std::filesystem::path& path, SceneReadbackEvidence* evidence = nullptr);
    bool read_frame_rgba(SceneRgbaReadback& output);

#if defined(RYNUI_SDL_TEST_HOOKS)
    // Two owner-local, one-shot failure seams. Only compiled in test builds.
    bool fail_next_effect_field_upload_for_test() noexcept;
    bool fail_next_cap_geometry_upload_for_test() noexcept;
    bool fail_next_upload_finish_for_test() noexcept;
    bool begin_pending_paint_validation_for_test() noexcept;
    void end_pending_paint_validation_for_test() noexcept;
    // Explicit validation scope only; the production capability stays false.
    bool begin_pending_cap_validation_for_test() noexcept;
    void end_pending_cap_validation_for_test() noexcept;
    // One fixed Linear fragment variant per fresh renderer, in the pending scope.
    bool use_linear_test_fragment_for_test(std::span<const std::byte> code);
#endif

    [[nodiscard]] SceneDeviceDescription device_description() const;
    [[nodiscard]] const char* shader_format() const noexcept;

    [[nodiscard]] const char* gpu_driver() const noexcept {
        return binding_.driver();
    }

    [[nodiscard]] const SceneRendererCounters& counters() const noexcept;
    void* create_composition_target(CompositionTargetSpec) override;
    void release_composition_target(void*) noexcept override;
    void* create_composition_weights(std::size_t) override;
    bool upload_composition_weights(void*, std::span<const std::byte>) override;
    void release_composition_weights(void*) noexcept override;
    bool composition_fence_complete(std::uint64_t) override;
    void wait_composition_fence(std::uint64_t) noexcept override;
    void trim_idle_composition() noexcept override;
    bool begin_upload_batch() override;
    bool finish_upload_batch() override;
    void cancel_upload_batch() noexcept override;

private:
    bool begin_buffer_upload_chunk(std::uint32_t minimum_capacity);
    bool begin_texture_upload_chunk(std::uint32_t minimum_capacity);
    bool ensure_upload_copy_pass();
    bool flush_buffer_upload_chunk();
    bool flush_texture_upload_chunk();
    bool upload_buffer(void* buffer, std::size_t offset, std::span<const std::byte> bytes, const char* label);
    enum class ResourceKind {
        quad,
        glyph,
        effect,
        effect_link,
        effect_field,
        effect_stop,
        cap_geometry,
        texture,
        sampler,
        image_texture,
        image_buffer,
        composition_target,
        composition_weights
    };
    static ResourceKind effect_paint_resource_kind(EffectPaintBufferKind kind);
    bool ensure_effect_paint_pipeline(bool cap_geometry = false);

    struct CoverageDraw final {
        GlyphGpuTextureHandle texture{};
        GlyphGpuBufferHandle vertices{};
        std::uint32_t width{};
        std::uint32_t height{};
    };

    struct ShadowGroupCoverage final {
        std::vector<RoundedEffectGpuInstance> sources;
        SceneDeviceMetrics metrics;
        CoverageDraw draw;
    };

    static constexpr std::uint64_t shadow_group_key(std::uint32_t first, std::uint32_t count) noexcept {
        return (std::uint64_t{first} << 32) | count;
    }

    struct Resource final {
        void* native{};
        GpuDeviceHandle device{};
        ResourceKind kind{};
        std::size_t size{};
        std::uint32_t width{};
        std::uint32_t height{};
        std::unique_ptr<std::unordered_map<std::uint32_t, CoverageDraw>> coverage;
        std::unordered_map<std::uint64_t, ShadowGroupCoverage> shadow_groups;
        void release() noexcept;
        ~Resource();
    };

    void* track_resource(void* native, ResourceKind kind, std::size_t size = 0, std::uint32_t width = 0,
                         std::uint32_t height = 0);
    [[nodiscard]] Resource* resource(void* handle, ResourceKind kind) const noexcept;
    void release_resource(void* handle, ResourceKind kind) noexcept;
    [[nodiscard]] void* native_resource(void* handle, ResourceKind kind) const;
    bool update_coverage(Resource&, std::uint32_t, std::optional<LockedShapeGeometry>, SceneDeviceMetrics,
                         std::array<float, 4> color, float opacity, const std::array<float, 4>& clip);
    bool upload_coverage_draw(CoverageDraw&, const LockedShapeCoverage&, SceneDeviceMetrics, std::array<float, 4> color,
                              float opacity);
    bool prepare_shadow_group_coverage();
    void release_coverage(CoverageDraw&) noexcept;
    void draw_coverage(const CoverageDraw&);
    void draw_coverage_ranges(const Resource&, std::uint32_t first, std::uint32_t count,
                              void (SdlSceneRenderer::*draw_range)(std::uint32_t, std::uint32_t));
    void draw_quad_range(std::uint32_t first, std::uint32_t count);
    void draw_effect_range(std::uint32_t first, std::uint32_t count);

    bool ensure_composition_pipelines();
    bool ensure_backdrop_pipelines();
    void execute_backdrop(void* command, const CompositionFrame&, std::uint32_t request);
    void execute_composition(void* command);
    void blit_composition(void* command, const CompositionFrame& frame, void* destination, std::uint32_t width,
                          std::uint32_t height);
    runtime::FrameSubmissionResult submit_composition();
    std::uint64_t store_composition_fence(void* fence);
    std::array<void*, 8> composition_pipelines_{};
    std::unordered_map<std::uint64_t, void*> composition_fences_;
    std::uint64_t next_composition_fence_{};
    std::uint64_t completed_composition_fence_{};
    std::uint64_t next_readback_id_{};
    bool composition_active_{};
    bool composition_owns_outer_coverage_{};
    bool locked_coverage_{};
    PlatformState* platform_;
    SdlGpuBinding binding_;
    SceneBackendCapabilities capabilities_;
    void* quad_pipeline_{nullptr};
    void* glyph_pipeline_{nullptr};
    void* image_pipeline_{nullptr};
    void* image_sampler_{nullptr};
    void* effect_pipeline_{nullptr};
    void* effect_paint_pipeline_{nullptr};
    void* effect_cap_pipeline_{nullptr};
    void* quad_buffer_{nullptr};
    const GlyphGpuResources* glyph_resources_{nullptr};
    const RoundedEffectGpuResources* effect_resources_{nullptr};
    const graphics::OrderedScene* scene_{nullptr};
    void* active_render_pass_{nullptr};
    bool upload_batch_active_{false};
    void* upload_command_{nullptr};
    void* upload_pass_{nullptr};
    void* active_upload_transfer_{nullptr};
    void* active_upload_mapped_{nullptr};
    BufferUploadBatchLayout upload_layout_;
    void* active_texture_transfer_{nullptr};
    void* active_texture_mapped_{nullptr};
    TextureUploadBatchLayout texture_layout_;
    std::vector<void*> upload_transfers_;
    std::string shader_format_;
    std::string last_error_;
    Color clear_color_{Color::rgba8(255, 255, 255)};
    SceneRendererCounters counters_;
#if defined(RYNUI_SDL_TEST_HOOKS)
    bool fail_effect_field_upload_{};
    bool fail_cap_geometry_upload_{};
    bool fail_upload_finish_{};
    bool pending_cap_validation_{};
    bool pending_paint_validation_{};
    std::vector<std::byte> linear_test_fragment_;
#endif
    // Opaque handles are tombstone addresses, never reusable native SDK pointers.
    std::unordered_map<void*, std::unique_ptr<Resource>> resources_;
};

} // namespace ryn::detail
