#pragma once

#include "graphics/glyph_scene.hpp"
#include "runtime/frame_scheduler.hpp"
#include "runtime/node_store.hpp"
#include "text/text_engine.hpp"
#include <ryn/icon.hpp>

#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <memory>
#include <optional>
#include <thread>
#include <vector>

namespace ryn::detail {

struct TextSceneId final {
    static constexpr std::uint32_t invalid_index = std::numeric_limits<std::uint32_t>::max();

    std::uint32_t index{invalid_index};
    std::uint32_t generation{0};

    [[nodiscard]] constexpr bool valid() const noexcept {
        return index != invalid_index && generation != 0;
    }

    friend constexpr bool operator==(TextSceneId, TextSceneId) = default;
};

struct TextSceneRevisions final {
    std::uint64_t content{1};
    std::uint64_t tone{1};
    std::uint64_t layout{1};
    std::uint64_t placement{0};

    friend constexpr bool operator==(TextSceneRevisions, TextSceneRevisions) = default;
};

struct TextSceneRecordCounters final {
    std::uint64_t measurement_synchronizations{};
    std::uint64_t synchronizations{};
    std::uint64_t instance_rebuilds{};
    std::uint64_t material_updates{};
    std::uint64_t geometry_updates{};
    std::uint64_t geometry_rebuilds{};
    std::uint64_t geometry_patches{};
};

struct TextSceneServiceCounters final {
    std::uint64_t creates{};
    std::uint64_t destroys{};
    std::uint64_t range_compactions{};
    std::uint64_t ordered_scene_rebuilds{};
};

struct TextCoverageClip final {
    std::size_t line{};
    std::size_t byte_begin{};
    std::size_t byte_end{};
    runtime::Rect rect;
    friend bool operator==(const TextCoverageClip&, const TextCoverageClip&) = default;
};

struct TextColorRange final {
    std::size_t byte_start{};
    std::size_t byte_end{};
    std::array<float, 4> color{};
    friend bool operator==(const TextColorRange&, const TextColorRange&) = default;
};

class TextSceneService final {
public:
    TextSceneService(font::FontRuntime& fonts, text::TextEngine& engine,
                     runtime::FrameRequestState& frame_requests) noexcept;
    TextSceneService(const TextSceneService&) = delete;
    TextSceneService& operator=(const TextSceneService&) = delete;
    TextSceneService(TextSceneService&&) = delete;
    TextSceneService& operator=(TextSceneService&&) = delete;
    ~TextSceneService();

    [[nodiscard]] TextSceneId create(runtime::NodeId node, String content,
                                     std::vector<font::FontIdentity> fallback_chain, std::uint32_t pixel_size,
                                     text::TextLayoutConfig layout);
    [[nodiscard]] font::FontIdentity icon_font(font::FontIdentity reference, std::uint32_t logical_pixel_size);
    [[nodiscard]] bool is_bundled_icon_font(font::FontIdentity) const;
    [[nodiscard]] font::FontIdentity icon_font(const IconSource& source, font::FontIdentity reference,
                                               std::uint32_t logical_pixel_size);
    bool destroy(TextSceneId id);
    // Independent retained draw range/material, shared shaping ownership.
    // A view keeps the shaped state alive if its source record is destroyed.
    [[nodiscard]] TextSceneId create_view(TextSceneId source, runtime::NodeId node);
    // Draw order is independent of physical instance storage/compaction order.
    bool place_after(TextSceneId id, TextSceneId previous);

    bool set_content(TextSceneId id, String content);
    bool set_direction(TextSceneId id, TextDirection direction);
    bool set_font_chain(TextSceneId id, std::vector<font::FontIdentity> fallback_chain);
    bool set_font_ranges(TextSceneId id, std::vector<text::TextFontRange> ranges);
    bool set_color_ranges(TextSceneId id, std::vector<TextColorRange> ranges);
    bool set_pixel_size(TextSceneId id, std::uint32_t pixel_size);
    bool set_line_height(TextSceneId id, float line_height, bool round_leading_above_baseline_up = false);
    bool set_ellipsis(TextSceneId id, text::TextEllipsisConfig config, bool request_frame = true);
    void request_reshape(TextSceneId id);
    bool set_width_constraint(TextSceneId id, float width);
    bool set_color(TextSceneId id, std::array<float, 4> color);
    bool set_opacity(TextSceneId id, float opacity);
    bool set_content_opacity(TextSceneId id, float opacity);
    bool set_placement(TextSceneId id, graphics::GlyphPlacement placement);
    // Post-rasterization scrolling; callers align the offset to physical pixels.
    // Unlike placement.translation_pixels, this never changes rasterization phase.
    bool set_scroll_translation(TextSceneId id, runtime::Point pixels);
    // World logical coverage per measured line; absent entries are hidden.
    // Empty span restores the common placement clip for all lines.
    bool set_line_clips(TextSceneId id, std::span<const runtime::Rect> clips);
    // Logical ownership and visual coverage both restrict the shared selected view.
    // Empty coverage hides every instance without rebuilding or reshaping.
    bool set_coverage_clips(TextSceneId id, std::span<const TextCoverageClip> clips);
    // Pivot is relative to the content origin; rotation precedes scroll translation.
    bool set_transform(TextSceneId id, graphics::GlyphTransform transform);
    // Splits a requested translation into an aligned scroll patch and the
    // residual that must retain normal raster-phase placement semantics.
    // Stationary SVG layout snaps the full logical origin before scaling.
    [[nodiscard]] runtime::Point set_phase_preserving_scroll_translation(TextSceneId id, runtime::Point pixels,
                                                                         runtime::Point aligned_offset = {},
                                                                         bool snap_static_svg = false);

    [[nodiscard]] bool synchronize(TextSceneId id);
    [[nodiscard]] bool synchronize_measurement(TextSceneId id);
    [[nodiscard]] bool synchronize_caret_map(TextSceneId id, text::TextCaretMap& output, bool rtl_editor_edges = false);
    [[nodiscard]] bool synchronize_line_caret_map(TextSceneId id, text::TextCaretMap& output);
    [[nodiscard]] bool synchronize_measurement(TextSceneId id, float width_constraint);
    [[nodiscard]] bool synchronize(TextSceneId id, graphics::GlyphPlacement placement);
    // Hide retained coverage during the host's sync without shaping/rasterizing.
    // A subsequent visible placement restores the clip and pending content.
    bool synchronize_culled(TextSceneId id);
    [[nodiscard]] bool synchronize_all();
    // Only the owner-thread host synchronization loop may defer rebuilding.
    // Read ordered_scene() after finish, never inside an active batch.
    void begin_ordered_scene_batch();

    [[nodiscard]] bool ordered_scene_batch_active() const noexcept {
        return ordered_scene_batch_active_;
    }

    void finish_ordered_scene_batch();
    void cancel_ordered_scene_batch() noexcept;

    [[nodiscard]] bool contains(TextSceneId id) const noexcept;
    [[nodiscard]] std::size_t size() const noexcept;
    [[nodiscard]] runtime::NodeId node(TextSceneId id) const;
    [[nodiscard]] std::size_t declaration_order(TextSceneId id) const;
    [[nodiscard]] text::TextState& text_state(TextSceneId id);
    [[nodiscard]] const text::TextState& text_state(TextSceneId id) const;
    [[nodiscard]] const graphics::GlyphPrimitive& primitive(TextSceneId id) const;
    [[nodiscard]] const TextSceneRevisions& revisions(TextSceneId id) const;
    [[nodiscard]] const TextSceneRecordCounters& record_counters(TextSceneId id) const;
    [[nodiscard]] const graphics::GlyphAtlasError& last_error(TextSceneId id) const;

    [[nodiscard]] graphics::GlyphAtlas& atlas() noexcept;
    [[nodiscard]] const graphics::GlyphAtlas& atlas() const noexcept;
    [[nodiscard]] graphics::GlyphScene& glyph_scene() noexcept;
    [[nodiscard]] const graphics::GlyphScene& glyph_scene() const noexcept;
    [[nodiscard]] const graphics::OrderedScene& ordered_scene() const noexcept;
    [[nodiscard]] const TextSceneServiceCounters& counters() const noexcept;
    [[nodiscard]] font::FontMetricsResult font_metrics(font::FontIdentity font) const;

private:
    struct Record;
    struct Slot;

    [[nodiscard]] Record* find_record(TextSceneId id) noexcept;
    [[nodiscard]] const Record* find_record(TextSceneId id) const noexcept;
    [[nodiscard]] Record& require_record(TextSceneId id);
    [[nodiscard]] const Record& require_record(TextSceneId id) const;
    [[nodiscard]] std::uint32_t acquire_slot();
    void release_slot(TextSceneId id) noexcept;
    void ensure_owner_thread() const;
    bool update_placement(TextSceneId id, graphics::GlyphPlacement placement, bool request_frame);
    void remap_following(TextSceneId id, std::int64_t offset);
    std::size_t patch_geometry(Record& record, const graphics::GlyphPlacement& placement);
    std::size_t patch_material(Record& record, const text::TextMaterial& material, float opacity);
    void invalidate_ordered_scene();
    void rebuild_ordered_scene();
    static void shift_primitive(graphics::GlyphPrimitive& primitive, std::int64_t offset);
    static void advance_generation(Slot& slot) noexcept;

    font::FontRuntime* fonts_;

    struct IconFontCache final {
        std::uint32_t logical_pixel_size{};
        float display_scale{};
        font::FontIdentity font;
    };

    std::vector<IconFontCache> icon_fonts_;

    struct VectorFontCache final {
        std::shared_ptr<const IconVectorData> source;
        std::uint32_t logical_pixel_size{};
        float display_scale{};
        font::FontIdentity font;
    };

    std::vector<VectorFontCache> vector_fonts_;
    text::TextEngine* engine_;
    runtime::FrameRequestState* frame_requests_;
    std::thread::id owner_thread_;
    graphics::GlyphAtlas atlas_;
    graphics::GlyphScene glyph_scene_;
    graphics::OrderedScene ordered_scene_;
    std::vector<Slot> slots_;
    std::vector<std::uint32_t> free_slots_;
    std::vector<TextSceneId> ordered_ids_;
    std::vector<TextSceneId> paint_ids_;
    std::size_t live_records_{0};
    std::size_t next_declaration_order_{0};
    bool ordered_scene_batch_active_{};
    bool ordered_scene_pending_{};
    TextSceneServiceCounters counters_;
};

} // namespace ryn::detail
