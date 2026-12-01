#pragma once

#include "graphics/dirty_ranges.hpp"
#include "graphics/effect_paint.hpp"
#include "graphics/glyph_scene.hpp"
#include "runtime/geometry.hpp"

#include <ryn/design_token.hpp>

#include <cstddef>
#include <array>
#include <cstdint>
#include <limits>
#include <optional>
#include <span>
#include <variant>
#include <vector>

namespace ryn::graphics {

enum class RoundedEffectKind : std::uint8_t {
    outer_shadow,
    inset_shadow,
    outline,
    arc,
    dashed_outline,
    tooltip_fill,
    exterior_shadow,
    bottom_border,
};

enum class ArcCap : std::uint8_t { Round, Butt, Square };
enum class RoundedShadowFilter : std::uint8_t { gaussian, device_box };

struct RoundedArcPath final {
    float start_radians{};
    float sweep_radians{};
    ArcCap cap{ArcCap::Round};
    friend constexpr bool operator==(RoundedArcPath, RoundedArcPath) = default;
};

struct RoundedDashPath final {
    float length{};
    float gap{};
    float phase{};
    std::array<bool, 4> rounded_corners{true, true, true, true};
    friend constexpr bool operator==(RoundedDashPath, RoundedDashPath) = default;
};

enum class TooltipArrowSide : std::uint8_t { bottom, top, right, left };

struct TooltipArrowPath final {
    TooltipArrowSide side{TooltipArrowSide::bottom};
    float center{};
    float half_width{};
    float length{};
    friend constexpr bool operator==(TooltipArrowPath, TooltipArrowPath) = default;
};

using RoundedEffectPath = std::variant<std::monostate, RoundedArcPath, RoundedDashPath, TooltipArrowPath>;

struct LogicalRoundedRect final {
    runtime::Rect rect;
    float radius{};

    friend constexpr bool operator==(LogicalRoundedRect, LogicalRoundedRect) = default;
};

struct EffectClip final {
    std::uint64_t identity{};
    runtime::Rect bounds;

    friend constexpr bool operator==(EffectClip, EffectClip) = default;
};

struct RoundedEffectGeometry final {
    LogicalRoundedRect shape;
    RoundedEffectKind kind{RoundedEffectKind::outer_shadow};
    LogicalOffset offset;
    float blur{};
    float spread{};
    float outline_width{};
    float outline_offset{};
    runtime::Point translation;
    std::optional<EffectClip> ancestor_clip;
    RoundedEffectPath path;
    float shadow_caster_inset{};
    RoundedShadowFilter shadow_filter{RoundedShadowFilter::gaussian};

    friend bool operator==(const RoundedEffectGeometry&, const RoundedEffectGeometry&) = default;
};

struct RoundedEffectMaterial final {
    Color color;
    float opacity{1.0F};
    bool visible{true};
    std::optional<EffectPaint> paint;

    friend bool operator==(const RoundedEffectMaterial&, const RoundedEffectMaterial&) = default;
};

struct RoundedEffectInstance final {
    RoundedEffectGeometry geometry;
    RoundedEffectMaterial material;

    friend bool operator==(const RoundedEffectInstance&, const RoundedEffectInstance&) = default;
};

[[nodiscard]] RoundedEffectInstance make_shadow_effect(LogicalRoundedRect shape, const ShadowLayer& layer,
                                                       runtime::Point translation = {},
                                                       std::optional<EffectClip> ancestor_clip = std::nullopt);

// Outer box shadow with an unshifted caster knockout. The device box filter
// also supports a sharp shadow. An opaque fill may cover the inner pixel of
// the shadow without cutting away its edge coverage.
[[nodiscard]] RoundedEffectInstance
make_exterior_shadow_effect(LogicalRoundedRect shape, const ShadowLayer& layer, runtime::Point translation = {},
                            std::optional<EffectClip> ancestor_clip = std::nullopt, bool opaque_caster = false,
                            RoundedShadowFilter filter = RoundedShadowFilter::gaussian);

[[nodiscard]] RoundedEffectInstance make_outline_effect(LogicalRoundedRect shape, float width, float offset,
                                                        Color color, float opacity = 1.0F,
                                                        runtime::Point translation = {},
                                                        std::optional<EffectClip> ancestor_clip = std::nullopt);

// The bottom edge of a square border box, mitered against equally wide sides.
[[nodiscard]] RoundedEffectInstance make_bottom_border_effect(runtime::Rect box, float width, Color color,
                                                              std::optional<EffectClip> ancestor_clip);

// Finite clockwise circular centerline with round caps; zero sweep is empty.
[[nodiscard]] RoundedEffectInstance make_arc_effect(runtime::Point center, float radius, float width,
                                                    float start_degrees, float sweep_degrees, Color color,
                                                    float opacity = 1, runtime::Point translation = {},
                                                    std::optional<EffectClip> ancestor_clip = {});

// Explicit cap entry. Angles remain centerline angles; component percent/cap
// compensation belongs to the caller. Zero-radius non-round arcs are empty.
[[nodiscard]] RoundedEffectInstance make_arc_effect(runtime::Point center, float radius, float width,
                                                    float start_degrees, float sweep_degrees, ArcCap cap, Color color,
                                                    float opacity = 1, runtime::Point translation = {},
                                                    std::optional<EffectClip> ancestor_clip = {});

// The declared shape is the outer border box. Whole-perimeter fitting keeps
// every dash/gap equal at the closing seam; phase is a logical path distance.
[[nodiscard]] RoundedEffectInstance make_dashed_outline_effect(LogicalRoundedRect shape, float width,
                                                               RoundedDashPath pattern, Color color, float opacity = 1,
                                                               runtime::Point translation = {},
                                                               std::optional<EffectClip> ancestor_clip = {});

[[nodiscard]] RoundedEffectInstance make_tooltip_fill_effect(LogicalRoundedRect shape, TooltipArrowPath arrow,
                                                             Color color, float opacity = 1,
                                                             runtime::Point translation = {},
                                                             std::optional<EffectClip> ancestor_clip = {});

void validate_rounded_effect(const RoundedEffectInstance& instance);

// Corner order: top-left, top-right, bottom-right, bottom-left. Each quadrant
// clips a regular rounded outline; renderer GPU ABI stays unchanged.
[[nodiscard]] std::array<RoundedEffectInstance, 4>
make_corner_outline_effects(LogicalRoundedRect shape, std::array<bool, 4> rounded_corners, float width, float offset,
                            Color color, float opacity = 1, runtime::Point translation = {},
                            std::optional<EffectClip> ancestor_clip = {});

[[nodiscard]] std::array<RoundedEffectInstance, 4>
make_corner_fill_effects(LogicalRoundedRect shape, std::array<bool, 4> rounded_corners, Color color, float opacity = 1,
                         runtime::Point translation = {}, std::optional<EffectClip> ancestor_clip = {});

[[nodiscard]] std::array<RoundedEffectInstance, 4>
make_corner_shadow_effects(LogicalRoundedRect shape, std::array<bool, 4> rounded_corners, const ShadowLayer& layer,
                           runtime::Point translation = {}, std::optional<EffectClip> ancestor_clip = {});

[[nodiscard]] float rounded_rect_signed_distance(runtime::Point point, LogicalRoundedRect shape) noexcept;
[[nodiscard]] float rounded_rect_fill_coverage(runtime::Point point, LogicalRoundedRect shape,
                                               float antialias_width) noexcept;
[[nodiscard]] float rounded_rect_pixel_coverage(runtime::Point point, LogicalRoundedRect shape,
                                                float pixel_width) noexcept;
[[nodiscard]] float bottom_border_pixel_coverage(runtime::Point point, runtime::Rect box, float width,
                                                 float pixel_width) noexcept;

struct RoundedPathSample final {
    float distance{};
    float coordinate{};
    float length{};
};

// Logical geometry helpers also feed the renderer's packed reference; no GPU
// types or backend dependencies cross this boundary.
[[nodiscard]] RoundedPathSample rounded_rect_path_sample(runtime::Point point, LogicalRoundedRect shape,
                                                         std::array<bool, 4> rounded_corners = {true, true, true,
                                                                                                true});
[[nodiscard]] float arc_signed_distance(runtime::Point point, LogicalRoundedRect centerline, float width,
                                        RoundedArcPath arc) noexcept;
[[nodiscard]] float tooltip_signed_distance(runtime::Point point, LogicalRoundedRect shape,
                                            TooltipArrowPath arrow) noexcept;
[[nodiscard]] float dashed_outline_coverage(runtime::Point point, LogicalRoundedRect shape, float width,
                                            RoundedDashPath dash, float antialias_width);

[[nodiscard]] float rounded_effect_coverage(runtime::Point point, const RoundedEffectInstance& instance,
                                            float antialias_width = 1.0F);

// Field domains precede retained translation. Ancestor opacity is applied once;
// callers whose material already contains it leave ancestor_opacity at one.
[[nodiscard]] Color rounded_effect_fragment_reference(runtime::Point point, const RoundedEffectInstance& instance,
                                                      float antialias_width = 1, float ancestor_opacity = 1);

[[nodiscard]] runtime::Rect rounded_effect_bounds(const RoundedEffectInstance& instance, float antialias_guard = 1.0F);

// Non-round draw/cull endpoints remain wide until after clipping. Converting a
// huge expanded LTWH to float first can erase a visible stroke and its AA guard.
struct EffectBounds64 final {
    double left{};
    double top{};
    double right{};
    double bottom{};

    [[nodiscard]] bool empty() const noexcept {
        return right <= left || bottom <= top;
    }
};

[[nodiscard]] EffectBounds64 nonround_arc_draw_bounds(const RoundedEffectInstance& instance, runtime::Rect clip,
                                                      double antialias_guard = 1);

[[nodiscard]] runtime::Rect intersect_effect_bounds(runtime::Rect bounds, runtime::Rect clip) noexcept;

struct RoundedEffectId final {
    static constexpr std::uint32_t invalid_index = std::numeric_limits<std::uint32_t>::max();

    std::uint32_t index{invalid_index};
    std::uint32_t generation{};

    [[nodiscard]] constexpr bool valid() const noexcept {
        return index != invalid_index && generation != 0;
    }

    friend constexpr bool operator==(RoundedEffectId, RoundedEffectId) = default;
};

struct RoundedEffectInstanceRange final {
    std::uint32_t first{};
    std::uint32_t count{};

    friend constexpr bool operator==(RoundedEffectInstanceRange, RoundedEffectInstanceRange) = default;
};

struct RoundedEffectStoreDiagnostics final {
    std::uint64_t additions{};
    std::uint64_t removals{};
    std::uint64_t slot_reuses{};
    std::uint64_t compactions{};
    std::uint64_t idle_compactions{};
    std::uint64_t capacity_growths{};
    std::uint64_t material_updates{};
    std::uint64_t geometry_updates{};
    std::size_t live_instances{};
    std::size_t packed_instances{};
    std::size_t culled_instances{};
};

struct RoundedEffectRequirements final {
    bool paint{};
    bool nonround_caps{};
    bool exterior_shadow{};
    bool device_box_shadow{};
    bool bottom_border{};

    friend constexpr bool operator==(RoundedEffectRequirements, RoundedEffectRequirements) = default;
};

class RoundedEffectStore final {
public:
    RoundedEffectStore();
    ~RoundedEffectStore();
    RoundedEffectStore(const RoundedEffectStore&) = delete;
    RoundedEffectStore& operator=(const RoundedEffectStore&) = delete;
    RoundedEffectStore(RoundedEffectStore&&) noexcept;
    RoundedEffectStore& operator=(RoundedEffectStore&&) noexcept;

    void reserve(std::size_t capacity);
    [[nodiscard]] RoundedEffectId add(RoundedEffectInstance instance);
    [[nodiscard]] std::vector<RoundedEffectId> add_batch(std::span<const RoundedEffectInstance> instances);
    bool remove(RoundedEffectId id);
    [[nodiscard]] bool contains(RoundedEffectId id) const noexcept;

    [[nodiscard]] const RoundedEffectInstance& at(RoundedEffectId id) const;
    [[nodiscard]] bool update_material(RoundedEffectId id, RoundedEffectMaterial material);
    [[nodiscard]] bool update_geometry(RoundedEffectId id, RoundedEffectGeometry geometry);

    [[nodiscard]] bool compact(runtime::Rect window_clip, double nonround_antialias_guard = 1);
    [[nodiscard]] std::optional<std::uint32_t> packed_index(RoundedEffectId id) const;
    [[nodiscard]] std::span<const RoundedEffectInstance> packed_instances() const noexcept;
    [[nodiscard]] std::span<const std::byte> bytes(RoundedEffectInstanceRange range) const;

    [[nodiscard]] std::span<const RoundedEffectInstanceRange> material_dirty_ranges() const noexcept;
    [[nodiscard]] std::span<const RoundedEffectInstanceRange> geometry_dirty_ranges() const noexcept;
    void clear_dirty_ranges() noexcept;

    [[nodiscard]] std::size_t live_count() const noexcept;
    // Includes hidden, clipped, and out-of-viewport instances, independently of
    // compacted draw topology. A renderer must preflight live scene semantics.
    [[nodiscard]] RoundedEffectRequirements live_requirements() const noexcept;
    [[nodiscard]] std::span<const RoundedEffectId> live_ids() const noexcept;
    [[nodiscard]] std::size_t slot_capacity() const noexcept;
    [[nodiscard]] const RoundedEffectStoreDiagnostics& diagnostics() const noexcept;

private:
    struct Slot;

    [[nodiscard]] Slot* find_slot(RoundedEffectId id) noexcept;
    [[nodiscard]] const Slot* find_slot(RoundedEffectId id) const noexcept;
    [[nodiscard]] Slot& require_slot(RoundedEffectId id);
    [[nodiscard]] const Slot& require_slot(RoundedEffectId id) const;
    static void advance_generation(Slot& slot) noexcept;
    static void validate_clip(runtime::Rect clip);
    void note_capacity_growth(std::size_t slots_before, std::size_t order_before, std::size_t packed_before) noexcept;

    std::vector<Slot> slots_;
    std::vector<std::uint32_t> free_slots_;
    std::vector<RoundedEffectId> draw_order_;
    std::vector<RoundedEffectInstance> packed_instances_;
    DirtyRangeAccumulator<RoundedEffectInstanceRange> material_dirty_ranges_;
    DirtyRangeAccumulator<RoundedEffectInstanceRange> geometry_dirty_ranges_;
    std::optional<runtime::Rect> compact_clip_;
    double nonround_antialias_guard_{1};
    RoundedEffectStoreDiagnostics diagnostics_;
    bool compact_dirty_{true};
};

struct RoundedEffectPrimitive final {
    std::vector<RoundedEffectId> before_fill;
    std::vector<RoundedEffectId> after_fill;
};

class RoundedEffectScene final {
public:
    [[nodiscard]] RoundedEffectPrimitive append_shadow_list(LogicalRoundedRect shape, const ShadowList& shadows,
                                                            runtime::Point translation = {},
                                                            std::optional<EffectClip> ancestor_clip = std::nullopt);
    [[nodiscard]] RoundedEffectPrimitive append_outline(LogicalRoundedRect shape, float width, float offset,
                                                        Color color, float opacity = 1.0F,
                                                        runtime::Point translation = {},
                                                        std::optional<EffectClip> ancestor_clip = std::nullopt);
    bool remove(const RoundedEffectPrimitive& primitive);

    void compose_surface(const RoundedEffectPrimitive& primitive, SceneDrawCommand fill,
                         std::vector<SceneDrawCommand>& output) const;

    [[nodiscard]] RoundedEffectStore& store() noexcept;
    [[nodiscard]] const RoundedEffectStore& store() const noexcept;

private:
    void append_effect_commands(std::span<const RoundedEffectId> effects, std::vector<SceneDrawCommand>& output) const;

    RoundedEffectStore store_;
};

} // namespace ryn::graphics
