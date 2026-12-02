#include "graphics/glyph_scene.hpp"
#include "graphics/scene_composition.hpp"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <functional>
#include <limits>
#include <numbers>
#include <optional>
#include <stdexcept>
#include <type_traits>
#include <utility>

namespace ryn::graphics {
namespace {

struct PendingGlyphText final {
    std::vector<GlyphInstance> instances;
    std::vector<GlyphDrawRange> draw_ranges;
    std::vector<GlyphInstanceRange> line_ranges;
    std::vector<GlyphCoverage> coverage;
    GlyphAtlasError error{};

    [[nodiscard]] explicit operator bool() const noexcept {
        return !error;
    }
};

struct QuantizedPhysicalOrigin final {
    float integer_position{};
    font::GlyphRasterPhase phase{font::GlyphRasterPhase::zero};
};

[[nodiscard]] QuantizedPhysicalOrigin quantize_physical_origin(double value, bool round_to_pixel) noexcept {
    if (round_to_pixel) {
        return {static_cast<float>(std::round(value)), font::GlyphRasterPhase::zero};
    }
    // Select the physical phase after adding a half-sample to the position.
    const auto position = static_cast<float>(std::floor(value * 4.0 + 0.5) * 0.25);
    const float integer_position = std::floor(position);
    auto phase_index = static_cast<std::uint8_t>(std::lround((position - integer_position) * 4.0F));
    if (phase_index == 4) {
        phase_index = 0;
    }
    return {
        phase_index == 0 ? position : integer_position,
        static_cast<font::GlyphRasterPhase>(phase_index),
    };
}

void validate_finite(std::span<const float> values, const char* message) {
    if (!std::ranges::all_of(values, [](float value) { return std::isfinite(value); })) {
        throw std::invalid_argument(message);
    }
}

void validate_placement(const GlyphPlacement& placement) {
    const std::array values{
        placement.origin_pixels.x,
        placement.origin_pixels.y,
        placement.viewport_pixels.width,
        placement.viewport_pixels.height,
        placement.clip_pixels.x,
        placement.clip_pixels.y,
        placement.clip_pixels.width,
        placement.clip_pixels.height,
        placement.translation_pixels.x,
        placement.translation_pixels.y,
        placement.opacity,
    };
    validate_finite(values, "Glyph placement values must be finite");
    validate_finite(placement.color, "Glyph color values must be finite");
    if (placement.viewport_pixels.width <= 0.0F || placement.viewport_pixels.height <= 0.0F ||
        placement.clip_pixels.width < 0.0F || placement.clip_pixels.height < 0.0F || placement.opacity < 0.0F ||
        placement.opacity > 1.0F) {
        throw std::invalid_argument("Glyph placement dimensions or opacity are invalid");
    }
}

[[nodiscard]] std::array<float, 4> clip_bounds(runtime::Rect pixels, runtime::Size) noexcept {
    return {
        pixels.x,
        pixels.y,
        pixels.x + pixels.width,
        pixels.y + pixels.height,
    };
}

[[nodiscard]] PendingGlyphText build_text(font::FontRuntime& fonts, GlyphAtlas& atlas, const text::ShapedText& shaped,
                                          const text::TextMeasurement& measurement, const GlyphPlacement& placement) {
    validate_placement(placement);
    const auto clip = clip_bounds(placement.clip_pixels, placement.viewport_pixels);

    PendingGlyphText pending;
    for (std::size_t line_index = 0; line_index < measurement.lines.size(); ++line_index) {
        const auto& line = measurement.lines[line_index];
        auto cluster_index = static_cast<std::size_t>(line.cluster_begin);
        const auto line_first = static_cast<std::uint32_t>(pending.instances.size());
        const std::uint64_t line_end = static_cast<std::uint64_t>(line.glyph_begin) + line.glyph_count;
        const auto available_glyphs =
            measurement.visual_glyphs.empty() ? shaped.glyphs.size() : measurement.visual_glyphs.size();
        if (line_end > available_glyphs) {
            throw std::invalid_argument("TextMeasurement references glyphs outside ShapedText");
        }
        float pen_x = 0.0F;
        for (std::size_t glyph_index = line.glyph_begin; glyph_index < line_end; ++glyph_index) {
            const text::ShapedGlyph& glyph = shaped.glyphs.at(measurement.glyph_index(glyph_index));
            const auto metrics = fonts.metrics(glyph.font);
            if (!metrics) {
                pending.error = {
                    GlyphAtlasErrorKind::font_failure,
                    0,
                    0,
                    static_cast<std::uint32_t>(atlas.page_count()),
                    metrics.error,
                };
                return pending;
            }
            const float display_scale = metrics.metrics.display_scale;
            // Retain the fractional advance through the physical phase selection.
            const double baseline_x = static_cast<double>(placement.origin_pixels.x) + pen_x + glyph.offset_x +
                                      placement.translation_pixels.x;
            const float baseline_y =
                placement.origin_pixels.y + line.baseline - glyph.offset_y + placement.translation_pixels.y;
            const bool svg = fonts.uses_svg_glyph(glyph.font, glyph.glyph_id);
            // SVG masks are positioned by their viewBox's top edge. Font
            // layout still uses the unchanged embedded face and baseline.
            const float origin_y = svg ? baseline_y - metrics.metrics.ascent : baseline_y;
            const bool static_svg = svg && placement.snap_static_svg;
            // Snap in layout coordinates before applying density; a stationary
            // viewBox can still have a fractional position in physical pixels.
            const double x = static_svg ? std::floor(baseline_x + .5) : baseline_x;
            const float y = static_svg ? static_cast<float>(std::floor(static_cast<double>(origin_y) + .5)) : origin_y;
            const auto physical_x = quantize_physical_origin(x * display_scale, metrics.metrics.snaps_horizontal);
            const auto physical_y = quantize_physical_origin(y * display_scale, !svg);
            const auto mode = static_svg ? font::GlyphRasterMode::svg_layout : font::GlyphRasterMode::grayscale;
            const GlyphAtlasResult atlas_result =
                atlas.ensure(fonts, glyph.font, glyph.glyph_id, physical_x.phase, physical_y.phase, mode);
            if (!atlas_result) {
                pending.error = atlas_result.error;
                return pending;
            }
            const GlyphAtlasEntry& entry = *atlas_result.entry;
            if (!entry.empty) {
                const float inverse_display_scale = 1.0F / entry.display_scale;
                const float left_pixels =
                    (physical_x.integer_position +
                     static_cast<float>(entry.bearing_x - static_cast<int>(glyph_atlas_padding))) *
                    inverse_display_scale;
                const float top_pixels = (physical_y.integer_position -
                                          static_cast<float>(entry.bearing_y + static_cast<int>(glyph_atlas_padding))) *
                                         inverse_display_scale;
                pending.instances.push_back({
                    {
                        left_pixels,
                        top_pixels,
                        entry.padded_rect.width * inverse_display_scale,
                        entry.padded_rect.height * inverse_display_scale,
                    },
                    {entry.uv.left, entry.uv.top, entry.uv.right, entry.uv.bottom},
                    clip,
                    placement.color,
                    {0.0F, 0.0F, placement.opacity, 0.0F},
                    {},
                    entry.coverage_transfer,
                });
                while (cluster_index < static_cast<std::size_t>(line.cluster_begin) + line.cluster_count &&
                       measurement.visual_clusters[cluster_index].glyph_begin +
                               measurement.visual_clusters[cluster_index].glyph_count <=
                           glyph_index) {
                    ++cluster_index;
                }
                if (cluster_index < static_cast<std::size_t>(line.cluster_begin) + line.cluster_count) {
                    const auto& cluster = measurement.visual_clusters[cluster_index];
                    pending.coverage.push_back(
                        {cluster.byte_start, cluster.byte_end, line_index, cluster.x, cluster.width});
                } else {
                    pending.coverage.push_back(
                        {glyph.cluster, glyph.cluster + 1, line_index, pen_x, std::abs(glyph.advance_x)});
                }
                const std::uint32_t local_index = static_cast<std::uint32_t>(pending.instances.size() - 1);
                if (!pending.draw_ranges.empty() && pending.draw_ranges.back().atlas_page == entry.page &&
                    pending.draw_ranges.back().instances.first + pending.draw_ranges.back().instances.count ==
                        local_index) {
                    ++pending.draw_ranges.back().instances.count;
                } else {
                    pending.draw_ranges.push_back({entry.page, {local_index, 1}});
                }
            }
            pen_x += std::abs(glyph.advance_x);
        }
        pending.line_ranges.push_back({line_first, static_cast<std::uint32_t>(pending.instances.size()) - line_first});
    }
    return pending;
}

void offset_draw_ranges(std::vector<GlyphDrawRange>& ranges, std::uint32_t first) noexcept {
    for (GlyphDrawRange& range : ranges) {
        range.instances.first += first;
    }
}

} // namespace

runtime::Point glyph_vertex(const GlyphInstance& instance, runtime::Point corner) {
    const auto transform = instance.transform;
    validate_finite(std::array{transform.pivot.x, transform.pivot.y, transform.angle_degrees},
                    "Glyph transform must be finite");
    const auto radians = std::remainder(static_cast<double>(transform.angle_degrees), 360.0) * std::numbers::pi / 180.0;
    const auto cosine = static_cast<float>(std::cos(radians));
    const auto sine = static_cast<float>(std::sin(radians));
    const auto x = instance.position_size[0] + corner.x * instance.position_size[2] - transform.pivot.x;
    const auto y = instance.position_size[1] + corner.y * instance.position_size[3] - transform.pivot.y;
    return {transform.pivot.x + cosine * x - sine * y + instance.translation_opacity[0],
            transform.pivot.y + sine * x + cosine * y + instance.translation_opacity[1]};
}

GlyphInstanceRange GlyphInstanceStore::append(std::span<const GlyphInstance> instances) {
    if (instances_.size() + instances.size() > std::numeric_limits<std::uint32_t>::max()) {
        throw std::length_error("GlyphInstanceStore exhausted instance indices");
    }
    const GlyphInstanceRange range{
        static_cast<std::uint32_t>(instances_.size()),
        static_cast<std::uint32_t>(instances.size()),
    };
    instances_.insert(instances_.end(), instances.begin(), instances.end());
    return range;
}

GlyphInstanceRange GlyphInstanceStore::replace(GlyphInstanceRange range, std::span<const GlyphInstance> instances) {
    require_range(range);
    const std::uint64_t replacement_size =
        static_cast<std::uint64_t>(instances_.size()) - range.count + instances.size();
    if (replacement_size > std::numeric_limits<std::uint32_t>::max()) {
        throw std::length_error("GlyphInstanceStore exhausted instance indices");
    }
    if (range.count == 0 && instances.empty()) {
        return {range.first, 0};
    }

    if (range.count == instances.size()) {
        static_assert(std::is_trivially_copyable_v<GlyphInstance>);
        // Prepare the only potentially throwing work before changing the retained instances.
        geometry_dirty_ranges_.reserve_for_append();
        std::memmove(instances_.data() + range.first, instances.data(), instances.size_bytes());
        geometry_dirty_ranges_.append(range);
        return range;
    }

    if (range.count == 0) {
        static_assert(std::is_trivially_copyable_v<GlyphInstance>);
        std::span<const GlyphInstance> source = instances;
        std::vector<GlyphInstance> aliased_source;
        if (!instances_.empty()) {
            const auto* source_begin = instances.data();
            const auto* source_end = source_begin + instances.size();
            const auto* store_begin = instances_.data();
            const auto* store_end = store_begin + instances_.size();
            const std::less<const GlyphInstance*> less;
            if (less(source_begin, store_end) && less(store_begin, source_end)) {
                aliased_source.assign(instances.begin(), instances.end());
                source = aliased_source;
            }
        }
        geometry_dirty_ranges_.reserve_for_append();
        instances_.insert(instances_.begin() + range.first, source.begin(), source.end());
        material_dirty_ranges_.discard_shifted(range.first);
        geometry_dirty_ranges_.discard_shifted(range.first);
        geometry_dirty_ranges_.append({
            range.first,
            static_cast<std::uint32_t>(instances_.size() - range.first),
        });
        return {range.first, static_cast<std::uint32_t>(instances.size())};
    }

    std::vector<GlyphInstance> replacement;
    replacement.reserve(static_cast<std::size_t>(replacement_size));
    replacement.insert(replacement.end(), instances_.begin(), instances_.begin() + range.first);
    replacement.insert(replacement.end(), instances.begin(), instances.end());
    replacement.insert(replacement.end(), instances_.begin() + range.first + range.count, instances_.end());
    instances_.swap(replacement);

    material_dirty_ranges_.discard_shifted(range.first);
    geometry_dirty_ranges_.discard_shifted(range.first);
    geometry_dirty_ranges_.append({
        range.first,
        static_cast<std::uint32_t>(instances_.size() - range.first),
    });
    return {range.first, static_cast<std::uint32_t>(instances.size())};
}

const GlyphInstance& GlyphInstanceStore::at(std::uint32_t index) const {
    return instances_.at(index);
}

GlyphInstance& GlyphInstanceStore::at(std::uint32_t index) {
    return instances_.at(index);
}

std::span<const GlyphInstance> GlyphInstanceStore::instances() const noexcept {
    return instances_;
}

std::size_t GlyphInstanceStore::size() const noexcept {
    return instances_.size();
}

std::span<const std::byte> GlyphInstanceStore::bytes(GlyphInstanceRange range) const {
    require_range(range);
    return std::as_bytes(std::span(instances_).subspan(range.first, range.count));
}

std::size_t GlyphInstanceStore::update_material(GlyphInstanceRange range, std::array<float, 4> color, float opacity) {
    require_range(range);
    validate_finite(color, "Glyph color values must be finite");
    if (!std::isfinite(opacity) || opacity < 0.0F || opacity > 1.0F) {
        throw std::invalid_argument("Glyph opacity must be finite and within [0, 1]");
    }

    std::size_t updated = 0;
    std::optional<std::uint32_t> dirty_start;
    for (std::uint32_t offset = 0; offset < range.count; ++offset) {
        const std::uint32_t index = range.first + offset;
        GlyphInstance& instance = instances_[index];
        if (instance.color == color && instance.translation_opacity[2] == opacity) {
            if (dirty_start) {
                material_dirty_ranges_.append({*dirty_start, index - *dirty_start});
                dirty_start.reset();
            }
            continue;
        }
        instance.color = color;
        instance.translation_opacity[2] = opacity;
        dirty_start = dirty_start.value_or(index);
        ++updated;
    }
    if (dirty_start) {
        material_dirty_ranges_.append({*dirty_start, range.first + range.count - *dirty_start});
    }
    return updated;
}

std::size_t GlyphInstanceStore::update_geometry(GlyphInstanceRange range, std::array<float, 4> clip,
                                                std::array<float, 2> translation) {
    require_range(range);
    validate_finite(clip, "Glyph clip bounds must be finite");
    validate_finite(translation, "Glyph translation must be finite");

    std::size_t updated = 0;
    std::optional<std::uint32_t> dirty_start;
    for (std::uint32_t offset = 0; offset < range.count; ++offset) {
        const std::uint32_t index = range.first + offset;
        GlyphInstance& instance = instances_[index];
        const std::array<float, 2> existing_translation{
            instance.translation_opacity[0],
            instance.translation_opacity[1],
        };
        if (instance.clip_bounds == clip && existing_translation == translation) {
            if (dirty_start) {
                geometry_dirty_ranges_.append({*dirty_start, index - *dirty_start});
                dirty_start.reset();
            }
            continue;
        }
        instance.clip_bounds = clip;
        instance.translation_opacity[0] = translation[0];
        instance.translation_opacity[1] = translation[1];
        dirty_start = dirty_start.value_or(index);
        ++updated;
    }
    if (dirty_start) {
        geometry_dirty_ranges_.append({*dirty_start, range.first + range.count - *dirty_start});
    }
    return updated;
}

std::span<const GlyphInstanceRange> GlyphInstanceStore::material_dirty_ranges() const noexcept {
    return material_dirty_ranges_.ranges();
}

std::size_t GlyphInstanceStore::update_transform(GlyphInstanceRange range, GlyphTransform transform) {
    require_range(range);
    validate_finite(std::array{transform.pivot.x, transform.pivot.y, transform.angle_degrees},
                    "Glyph transform must be finite");
    std::size_t updated{};
    std::optional<std::uint32_t> dirty_start;
    for (std::uint32_t offset = 0; offset < range.count; ++offset) {
        const auto index = range.first + offset;
        auto& instance = instances_[index];
        if (instance.transform == transform) {
            if (dirty_start) {
                geometry_dirty_ranges_.append({*dirty_start, index - *dirty_start});
                dirty_start.reset();
            }
            continue;
        }
        instance.transform = transform;
        dirty_start = dirty_start.value_or(index);
        ++updated;
    }
    if (dirty_start) {
        geometry_dirty_ranges_.append({*dirty_start, range.first + range.count - *dirty_start});
    }
    return updated;
}

std::span<const GlyphInstanceRange> GlyphInstanceStore::geometry_dirty_ranges() const noexcept {
    return geometry_dirty_ranges_.ranges();
}

void GlyphInstanceStore::clear_dirty_ranges() noexcept {
    material_dirty_ranges_.clear();
    geometry_dirty_ranges_.clear();
}

void GlyphInstanceStore::mark_all_dirty() {
    clear_dirty_ranges();
    if (!instances_.empty()) {
        geometry_dirty_ranges_.append({
            0,
            static_cast<std::uint32_t>(instances_.size()),
        });
    }
}

void GlyphInstanceStore::require_range(GlyphInstanceRange range) const {
    const std::uint64_t end = static_cast<std::uint64_t>(range.first) + range.count;
    if (end > instances_.size()) {
        throw std::out_of_range("Glyph instance range is out of bounds");
    }
}

GlyphSceneResult GlyphScene::append_text(font::FontRuntime& fonts, GlyphAtlas& atlas, const text::ShapedText& shaped,
                                         const text::TextMeasurement& measurement, GlyphPlacement placement) {
    auto pending = build_text(fonts, atlas, shaped, measurement, placement);
    if (!pending) {
        return {{}, std::move(pending.error)};
    }
    const GlyphInstanceRange inserted = instances_.append(pending.instances);
    offset_draw_ranges(pending.draw_ranges, inserted.first);
    for (auto& line : pending.line_ranges) {
        line.first += inserted.first;
    }
    return {{inserted, std::move(pending.draw_ranges), std::move(pending.line_ranges), std::move(pending.coverage)},
            {}};
}

GlyphSceneResult GlyphScene::replace_text(GlyphInstanceRange range, font::FontRuntime& fonts, GlyphAtlas& atlas,
                                          const text::ShapedText& shaped, const text::TextMeasurement& measurement,
                                          GlyphPlacement placement) {
    auto pending = build_text(fonts, atlas, shaped, measurement, placement);
    if (!pending) {
        return {{}, std::move(pending.error)};
    }
    const GlyphInstanceRange replaced = instances_.replace(range, pending.instances);
    offset_draw_ranges(pending.draw_ranges, replaced.first);
    for (auto& line : pending.line_ranges) {
        line.first += replaced.first;
    }
    return {{replaced, std::move(pending.draw_ranges), std::move(pending.line_ranges), std::move(pending.coverage)},
            {}};
}

std::size_t GlyphScene::update_geometry(GlyphInstanceRange range, GlyphPlacement placement) {
    validate_placement(placement);
    return instances_.update_geometry(range, clip_bounds(placement.clip_pixels, placement.viewport_pixels),
                                      {0.0F, 0.0F});
}

GlyphInstanceStore& GlyphScene::instances() noexcept {
    return instances_;
}

const GlyphInstanceStore& GlyphScene::instances() const noexcept {
    return instances_;
}

void OrderedScene::reserve(std::size_t command_capacity) {
    commands_.reserve(command_capacity);
}

void OrderedScene::append_quad(std::uint32_t first_instance, std::uint32_t instance_count) {
    append({
        SceneDrawKind::quad,
        first_instance,
        instance_count,
        invalid_glyph_atlas_page,
    });
}

void OrderedScene::append_glyph(GlyphDrawRange range) {
    append({
        SceneDrawKind::glyph,
        range.instances.first,
        range.instances.count,
        range.atlas_page,
    });
}

void OrderedScene::append_glyph(const GlyphPrimitive& primitive) {
    for (const GlyphDrawRange range : primitive.draw_ranges) {
        append_glyph(range);
    }
}

void OrderedScene::append_command(SceneDrawCommand command) {
    append(command);
}

std::span<const SceneDrawCommand> OrderedScene::commands() const noexcept {
    return commands_;
}

void OrderedScene::barrier() noexcept {
    barrier_ = true;
}

void OrderedScene::set_composition(std::shared_ptr<const SceneCompositionProgram> program) {
    if (program && program->scene_revision != revision_) {
        throw std::invalid_argument("Composition belongs to another draw revision");
    }
    composition_ = std::move(program);
}

void OrderedScene::clear() noexcept {
    commands_.clear();
    composition_.reset();
    barrier_ = false;
    ++revision_;
}

void OrderedScene::append(SceneDrawCommand command) {
    if (command.instance_count == 0) {
        return;
    }
    ++revision_;
    composition_.reset();
    const bool can_merge = !barrier_;
    barrier_ = false;
    if (can_merge && !commands_.empty()) {
        SceneDrawCommand& previous = commands_.back();
        const bool compatible =
            command.kind != SceneDrawKind::image && previous.kind == command.kind &&
            previous.atlas_page == command.atlas_page &&
            static_cast<std::uint64_t>(previous.first_instance) + previous.instance_count == command.first_instance;
        if (compatible) {
            const std::uint64_t merged = static_cast<std::uint64_t>(previous.instance_count) + command.instance_count;
            if (merged > std::numeric_limits<std::uint32_t>::max()) {
                throw std::length_error("Ordered Scene command range exceeds uint32_t");
            }
            previous.instance_count = static_cast<std::uint32_t>(merged);
            return;
        }
    }
    commands_.push_back(command);
}

} // namespace ryn::graphics
