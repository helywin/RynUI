#pragma once

#include "renderer/common/scene_backend.hpp"
#include "renderer/canvas/frame.hpp"

#include <array>
#include <cstdint>
#include <span>
#include <vector>

namespace ryn::detail {

// Browser scene backend. An optional GPU presenter consumes prepared frames
// synchronously. Otherwise the same resources drive the software rasterizer.
class CanvasRenderer final : public SceneBackend {
public:
    using Pixel = canvas::Pixel;

    explicit CanvasRenderer(canvas::Present present = nullptr) : present_(present) {}

    [[nodiscard]] CompositionCrop damage() const noexcept {
        return damage_;
    }

    void invalidate_surface() noexcept {
        history_.discard();
    }

    [[nodiscard]] SceneBackendCapabilities capabilities() const noexcept override;

    [[nodiscard]] std::uint64_t device_epoch() const noexcept override {
        return 1;
    }

    [[nodiscard]] const char* last_error() const noexcept override {
        return "Canvas scene transaction failed";
    }

    [[nodiscard]] const char* glyph_gpu_error() const noexcept override {
        return last_error();
    }

    [[nodiscard]] const char* effect_gpu_error() const noexcept override {
        return last_error();
    }

    bool begin_upload_batch() override;
    bool finish_upload_batch() override;
    void cancel_upload_batch() noexcept override;
    runtime::FrameSubmissionResult submit_frame(animation::AnimationTime) override;

    [[nodiscard]] std::span<const Pixel> pixels() const noexcept {
        return output_;
    }

    void clear_color(Pixel color) {
        background_ = {color.r, color.g, color.b, 255};
    }

    void* create_vertex_buffer(std::size_t) override;
    void release_buffer(void*) noexcept override;
    bool upload(void*, std::size_t, std::span<const std::byte>) override;
    void* create_glyph_sampler() override;
    void* create_glyph_buffer(std::size_t) override;
    void* create_glyph_texture(std::uint32_t, std::uint32_t) override;
    void release_glyph_sampler(void*) noexcept override;
    void release_glyph_buffer(void*) noexcept override;
    void release_glyph_texture(void*) noexcept override;
    bool upload_glyph_buffer(void*, std::size_t, std::span<const std::byte>) override;
    bool upload_glyph_texture(void*, const GlyphTextureUpload&) override;
    void* create_image_buffer(std::size_t) override;
    void* create_image_texture(std::uint32_t, std::uint32_t) override;
    void release_image_buffer(void*) noexcept override;
    void release_image_texture(void*) noexcept override;
    bool upload_image_buffer(void*, std::size_t, std::span<const std::byte>) override;
    bool upload_image_texture(void*, const ImageTextureUpload&) override;
    void* create_effect_buffer(std::size_t) override;
    void* create_effect_paint_buffer(EffectPaintBufferKind, std::size_t) override;
    void* create_cap_geometry_buffer(std::size_t) override;
    void release_effect_buffer(void*) noexcept override;
    void release_effect_paint_buffer(EffectPaintBufferKind, void*) noexcept override;
    void release_cap_geometry_buffer(void*) noexcept override;
    bool upload_effect_buffer(void*, std::size_t, std::span<const std::byte>) override;
    bool upload_effect_paint_buffer(EffectPaintBufferKind, void*, std::size_t, std::span<const std::byte>) override;
    bool upload_cap_geometry_buffer(void*, std::size_t, std::span<const std::byte>) override;
    void* create_composition_target(CompositionTargetSpec) override;
    void release_composition_target(void*) noexcept override;
    void* create_composition_weights(std::size_t) override;
    bool upload_composition_weights(void*, std::span<const std::byte>) override;
    void release_composition_weights(void*) noexcept override;

    bool composition_fence_complete(std::uint64_t) override {
        return true;
    }

    void draw_quad(std::uint32_t, std::uint32_t) override;
    void draw_glyph(std::uint32_t, std::uint32_t, std::uint32_t) override;
    void draw_image(std::uint32_t, std::uint32_t) override;
    void draw_rounded_effect(std::uint32_t, std::uint32_t) override;

private:
    struct Target final {
        CompositionCrop crop;
        std::span<Pixel> pixels;
        std::uint32_t stride{crop.width};

        Pixel& at(int x, int y) const {
            return pixels[(std::size_t(y) - crop.y) * stride + (std::size_t(x) - crop.x)];
        }
    };

    void composite(const CompositionFrame&);
    void blend_group(Target source, const RoundedClipUniformV1& clip);
    void backdrop(const CompositionFrame&, const PackedCompositionRequest&);
    canvas::Pool pool_;
    canvas::Present present_{};
    canvas::Frame frame_;
    canvas::Damage history_;
    CompositionCrop damage_;
    bool drawing_{};
    Pixel background_{255, 255, 255, 255};
    std::vector<Pixel> output_;
    Target target_;
    const RoundedClipUniformV1* owner_{};
};

} // namespace ryn::detail
