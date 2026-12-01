#pragma once

#include "font/font_runtime.hpp"
#include "text/bidi_analysis.hpp"

#include <ryn/string.hpp>

#include <array>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <limits>
#include <optional>
#include <span>
#include <string_view>
#include <vector>

namespace ryn::text {

class TextCaretMap;

struct Utf8Scalar {
    char32_t value{};
    std::size_t byte_start{};
    std::size_t byte_end{};
    bool whitespace{};
    bool newline{};
    bool cjk{};

    friend bool operator==(const Utf8Scalar&, const Utf8Scalar&) = default;
};

[[nodiscard]] std::vector<Utf8Scalar> decode_utf8(StringView text);

enum class TextErrorKind : std::uint8_t {
    none,
    empty_font_chain,
    font_failure,
    shaping_failure,
    mixed_direction_unsupported,
    invalid_line_height,
    invalid_width_constraint,
    invalid_direction,
};

struct TextError {
    TextErrorKind kind{TextErrorKind::none};
    std::size_t byte_offset{};
    font::FontError font_error{};

    [[nodiscard]] explicit operator bool() const noexcept {
        return kind != TextErrorKind::none;
    }
};

struct ShapedGlyph {
    font::FontIdentity font{};
    std::uint32_t glyph_id{};
    std::size_t cluster{};
    float advance_x{};
    float advance_y{};
    float offset_x{};
    float offset_y{};
    float extent_x_bearing{};
    float extent_y_bearing{};
    float extent_width{};
    float extent_height{};

    friend bool operator==(const ShapedGlyph&, const ShapedGlyph&) = default;
};

struct GlyphRun {
    font::FontIdentity font{};
    std::size_t byte_start{};
    std::size_t byte_end{};
    std::size_t glyph_begin{};
    std::size_t glyph_count{};
    bool right_to_left{};
    std::uint8_t level{};
    std::uint32_t script{};

    friend bool operator==(const GlyphRun&, const GlyphRun&) = default;
};

struct ShapedParagraph {
    std::size_t byte_start{};
    std::size_t byte_end{};
    std::size_t glyph_begin{};
    std::size_t glyph_count{};

    friend bool operator==(const ShapedParagraph&, const ShapedParagraph&) = default;
};

struct ShapedText {
    std::vector<Utf8Scalar> scalars;
    std::vector<ShapedGlyph> glyphs;
    std::vector<GlyphRun> runs;
    std::vector<ShapedParagraph> paragraphs;
    font::FontMetrics default_metrics{};
    std::size_t normalized_size_bytes{};
    std::size_t replacement_count{};
    BidiAnalysis bidi;

    friend bool operator==(const ShapedText&, const ShapedText&) = default;
};

struct TextShapeResult {
    ShapedText text;
    TextError error{};

    [[nodiscard]] explicit operator bool() const noexcept {
        return !error;
    }
};

// Source byte ranges share paragraph Unicode analysis. Boundaries inside a
// grapheme inherit the face of its first scalar.
struct TextFontRange final {
    std::size_t byte_start{};
    std::size_t byte_end{};
    std::vector<font::FontIdentity> fonts;
    float inline_padding{};
    friend bool operator==(const TextFontRange&, const TextFontRange&) = default;
};

struct TextLayoutConfig {
    float line_height{20.0F};
    float max_width{std::numeric_limits<float>::infinity()};
    bool round_leading_above_baseline_up{};
    bool preserve_fractional_leading{};

    friend bool operator==(const TextLayoutConfig&, const TextLayoutConfig&) = default;
};

struct TextEllipsisConfig final {
    std::optional<std::size_t> rows;
    String suffix{u8"…"};
    bool expanded{};
    float reserved_inline{};
    friend bool operator==(const TextEllipsisConfig&, const TextEllipsisConfig&) = default;
};

struct TextLine {
    std::size_t glyph_begin{};
    std::size_t glyph_count{};
    std::size_t byte_start{};
    std::size_t byte_end{};
    float width{};
    float baseline{};
    bool overflow{};
    std::size_t cluster_begin{};
    std::size_t cluster_count{};

    friend bool operator==(const TextLine&, const TextLine&) = default;
};

struct TextBounds {
    float left{};
    float top{};
    float right{};
    float bottom{};

    friend bool operator==(const TextBounds&, const TextBounds&) = default;
};

struct TextMeasurement {
    std::vector<TextLine> lines;
    TextBounds content_bounds{};
    float width{};
    float height{};
    float first_baseline{};
    bool overflow{};
    // TextLine glyph ranges index this visual order. Empty metadata preserves
    // manually constructed legacy LTR measurements with contiguous glyphs.
    std::vector<std::size_t> visual_glyphs;

    struct Cluster final {
        std::size_t byte_start{};
        std::size_t byte_end{};
        std::size_t glyph_begin{};
        std::size_t glyph_count{};
        float x{};
        float width{};
        std::uint8_t level{};
        friend bool operator==(const Cluster&, const Cluster&) = default;
    };

    std::vector<Cluster> visual_clusters;

    [[nodiscard]] std::size_t glyph_index(std::size_t visual_index) const {
        return visual_glyphs.empty() ? visual_index : visual_glyphs.at(visual_index);
    }

    friend bool operator==(const TextMeasurement&, const TextMeasurement&) = default;
};

struct TextMeasureResult {
    TextMeasurement measurement;
    TextError error{};

    [[nodiscard]] explicit operator bool() const noexcept {
        return !error;
    }
};

// Geometry-only single line for CaretMap; no font/resource query or line wrap.
[[nodiscard]] bool unwrapped_caret_geometry(const ShapedText&, float baseline, TextMeasurement& output);

class TextEngine final {
public:
    explicit TextEngine(font::FontRuntime& fonts) noexcept;
    [[nodiscard]] bool map_carets(const ShapedText&, StringView source, std::uint64_t revision, float baseline,
                                  TextCaretMap& output, bool rtl_editor_edges = false) const;
    [[nodiscard]] bool map_carets(const ShapedText&, StringView source, std::uint64_t revision, const TextMeasurement&,
                                  TextCaretMap& output) const;

    [[nodiscard]] TextShapeResult shape(StringView text, std::span<const font::FontIdentity> fallback_chain,
                                        TextDirection direction = TextDirection::Auto,
                                        std::span<const TextFontRange> ranges = {},
                                        const BidiAnalysis* source_analysis = nullptr,
                                        std::size_t source_prefix = std::numeric_limits<std::size_t>::max()) const;

    [[nodiscard]] TextShapeResult shape_utf8_lossy(std::string_view bytes,
                                                   std::span<const font::FontIdentity> fallback_chain,
                                                   TextDirection direction = TextDirection::Auto) const;

    [[nodiscard]] TextMeasureResult measure(const ShapedText& text, TextLayoutConfig config) const;
    [[nodiscard]] bool has_exact_glyphs(StringView text, std::span<const font::FontIdentity> fallback_chain) const;

private:
    font::FontRuntime* fonts_;
};

struct TextMaterial {
    std::array<float, 4> color{0.0F, 0.0F, 0.0F, 1.0F};
    float opacity{1.0F};

    friend bool operator==(const TextMaterial&, const TextMaterial&) = default;
};

struct TextStateCounters {
    std::size_t shape_count{};
    std::size_t measure_count{};
    std::size_t layout_count{};
    std::size_t material_range_updates{};
    std::size_t ellipsis_searches{};
    std::size_t ellipsis_shapes{};
};

class TextState final {
public:
    TextState(TextEngine& engine, String content, std::vector<font::FontIdentity> fallback_chain,
              std::uint32_t pixel_size, TextLayoutConfig layout, std::function<void()> request_frame = {});

    bool set_content(String content);
    bool set_font_chain(std::vector<font::FontIdentity> fallback_chain);
    bool set_font_ranges(std::vector<TextFontRange> ranges);
    bool set_pixel_size(std::uint32_t pixel_size);
    bool set_line_height(float line_height, bool round_leading_above_baseline_up = false);
    bool set_direction(TextDirection direction);

    [[nodiscard]] TextDirection direction() const noexcept {
        return direction_;
    }

    void request_reshape();
    bool set_width_constraint(float max_width, bool request_frame = true);
    bool set_color(std::array<float, 4> color);
    bool set_opacity(float opacity);
    bool set_ellipsis(TextEllipsisConfig config, bool request_frame = true);

    [[nodiscard]] bool synchronize();
    [[nodiscard]] const ShapedText& shaped() const noexcept;
    [[nodiscard]] const TextMeasurement& measurement() const noexcept;
    [[nodiscard]] const TextMaterial& material() const noexcept;
    [[nodiscard]] const TextStateCounters& counters() const noexcept;

    [[nodiscard]] StringView content() const noexcept {
        return content_.view();
    }

    [[nodiscard]] std::span<const font::FontIdentity> font_chain() const noexcept {
        return fallback_chain_;
    }

    [[nodiscard]] StringView display_content() const noexcept {
        return ellipsis_.rows ? displayed_.view() : content_.view();
    }

    [[nodiscard]] bool truncated() const noexcept {
        return truncated_;
    }

    [[nodiscard]] std::size_t displayed_source_bytes() const noexcept {
        return truncated_ ? displayed_source_bytes_ : content_.size_bytes();
    }

    [[nodiscard]] bool suffix_available() const noexcept {
        return suffix_available_;
    }

    [[nodiscard]] const TextEllipsisConfig& ellipsis() const noexcept {
        return ellipsis_;
    }

    [[nodiscard]] std::uint64_t revision() const noexcept {
        return revision_;
    }

    [[nodiscard]] const TextError& last_error() const noexcept;

private:
    void invalidate_shape(bool request_frame = true);
    void invalidate_layout(bool request_frame = true);
    void request_frame();
    bool synchronize_ellipsis();

    TextEngine* engine_;
    String content_;
    std::vector<font::FontIdentity> fallback_chain_;
    std::vector<TextFontRange> font_ranges_;
    std::uint32_t pixel_size_{};
    TextLayoutConfig layout_;
    TextDirection direction_{TextDirection::Auto};
    TextMaterial material_;
    std::function<void()> request_frame_callback_;
    ShapedText shaped_;
    ShapedText natural_shaped_;
    TextEllipsisConfig ellipsis_;
    String displayed_;
    bool truncated_{};
    std::size_t displayed_source_bytes_{};
    bool suffix_available_{true};
    TextMeasurement measurement_;
    TextStateCounters counters_;
    std::uint64_t revision_{1};
    TextError last_error_;
    bool shape_dirty_{true};
    bool layout_dirty_{true};
    bool material_dirty_{};
};

} // namespace ryn::text
