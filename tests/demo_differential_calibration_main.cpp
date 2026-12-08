#include "gallery_demo_hash.hpp"
#include "gallery_demo_json.hpp"
#include "gallery_demo_protocol.hpp"
#include "demo_differential_control_geometry.hpp"
#include "graphics/scene_composition.hpp"
#include "icons/bundled_icon_catalog.hpp"
#include "renderer/common/scene_resources.hpp"
#include "renderer/sdl/scene_renderer.hpp"
#include "text/text_scene_service.hpp"

#if defined(_WIN32)
#include "platform/directwrite_grayscale.hpp"
#elif defined(RYNUI_HAS_FONTATIONS_GRAYSCALE)
#include "platform/fontations_grayscale.hpp"
#endif
#if defined(RYNUI_HAS_PINNED_SVG_ICON_RASTER)
#include "demo_differential_shape_blend.hpp"
#include "platform/skia_icon_rasterizer.hpp"
#include "renderer/sdl/locked_shape_coverage.hpp"
#endif

#include <SDL3/SDL.h>
#include <hb-ot.h>
#include <hb.h>
#include <algorithm>
#include <array>
#include <chrono>
#include <climits>
#include <cmath>
#include <fstream>
#include <iostream>
#include <map>
#include <memory>
#include <cstdlib>
#if defined(_WIN32)
#include <process.h>
#else
#include <unistd.h>
#endif
#include <stdexcept>
#include <sstream>
#include <tuple>

namespace {
using namespace ryn;
using namespace ryn::detail;
using namespace ryn::graphics;
using namespace rynui::example;
using Json = GalleryDemoJson;

void require(bool condition, const char* message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

Json integer(std::uint64_t value) {
    require(value <= static_cast<std::uint64_t>(INT64_MAX), "JSON integer overflow");
    return static_cast<std::int64_t>(value);
}

Json process_ancestry(std::int64_t pid) {
    Json::Array result;
    for (int depth = 0; depth < 32 && pid > 0; ++depth) {
        result.emplace_back(pid);
#if defined(_WIN32)
        break;
#else
        std::ifstream stat("/proc/" + std::to_string(pid) + "/stat");
        std::string line;
        require(bool(std::getline(stat, line)), "actual process ancestry unavailable");
        const auto end = line.rfind(')');
        require(end != std::string::npos, "actual process ancestry malformed");
        std::istringstream fields(line.substr(end + 1));
        char state{};
        std::int64_t parent{};
        require(bool(fields >> state >> parent), "actual process parent unavailable");
        if (parent == pid) {
            break;
        }
        pid = parent;
#endif
    }
    return result;
}

std::filesystem::path owned_path(const std::filesystem::path& value) {
    const auto root = std::filesystem::weakly_canonical(std::filesystem::path{RYNUI_CONTROL_SOURCE_ROOT} / "out");
    const auto path = std::filesystem::weakly_canonical(value);
    const auto relative = path.lexically_relative(root);
    require(!relative.empty() && relative != "." && *relative.begin() != ".." && !relative.is_absolute(),
            "control file must stay strictly under this checkout out");
    return path;
}

Json read_json(const std::filesystem::path& path) {
    require(std::filesystem::file_size(path) <= 16 * 1024 * 1024, "control JSON exceeds 16 MiB");
    std::ifstream input(path, std::ios::binary);
    input.exceptions(std::ios::badbit | std::ios::failbit);
    std::string text(static_cast<std::size_t>(std::filesystem::file_size(path)), '\0');
    input.read(text.data(), static_cast<std::streamsize>(text.size()));
    return Json::parse(text);
}

void write(const std::filesystem::path& path, std::span<const std::byte> bytes) {
    require(!std::filesystem::exists(path), "control output already exists");
    std::ofstream output(path, std::ios::binary);
    output.exceptions(std::ios::badbit | std::ios::failbit);
    output.write(reinterpret_cast<const char*>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
}

void write_json(const std::filesystem::path& path, const Json& value) {
    const auto bytes = value.dump() + '\n';
    write(path, std::as_bytes(std::span{bytes.data(), bytes.size()}));
}

struct WitnessFont {
    std::shared_ptr<const std::vector<std::byte>> bytes;
    long face_index{};
};

WitnessFont load_witness_font(const Json& resource) {
    const auto path = owned_path(resource.at("path").string());
    const auto length = std::filesystem::file_size(path);
    require(length > 0 && length <= 32U * 1024U * 1024U, "glyph witness font extent");
    std::ifstream input(path, std::ios::binary);
    input.exceptions(std::ios::badbit | std::ios::failbit);
    std::vector<std::byte> content(static_cast<std::size_t>(length));
    input.read(reinterpret_cast<char*>(content.data()), static_cast<std::streamsize>(content.size()));
    const auto bytes = std::span{reinterpret_cast<const unsigned char*>(content.data()), content.size()};
    require(gallery_demo_sha256(bytes) == resource.at("sha256").string(), "glyph witness source hash differs");
    const auto face_index = resource.at("face_index").integer();
    require(face_index >= 0 && face_index <= LONG_MAX, "glyph witness face index range");
    return {std::make_shared<const std::vector<std::byte>>(std::move(content)), static_cast<long>(face_index)};
}

void write_text_shaping_witnesses(const Json& request, const std::filesystem::path& output) {
    // Shape the original run from locked SFNT bytes, independently of the
    // FontRuntime, text layout, glyph atlas, and submitted renderer state.
    const auto& files = request.at("fonts").array();
    const auto& runs = request.at("runs").array();
    require(!files.empty() && files.size() <= 16 && !runs.empty() && runs.size() <= 384,
            "text shaping witness inputs exceed fixed control bounds");
    using Blob = std::unique_ptr<hb_blob_t, decltype(&hb_blob_destroy)>;
    using Face = std::unique_ptr<hb_face_t, decltype(&hb_face_destroy)>;
    using Font = std::unique_ptr<hb_font_t, decltype(&hb_font_destroy)>;
    using Buffer = std::unique_ptr<hb_buffer_t, decltype(&hb_buffer_destroy)>;
    std::vector<WitnessFont> resources;
    std::vector<Font> fonts;
    for (const auto& file : files) {
        const auto& source = resources.emplace_back(load_witness_font(file));
        const Blob blob{hb_blob_create_or_fail(reinterpret_cast<const char*>(source.bytes->data()),
                                               static_cast<unsigned int>(source.bytes->size()), HB_MEMORY_MODE_READONLY,
                                               nullptr, nullptr),
                        &hb_blob_destroy};
        require(static_cast<bool>(blob), "text shaping witness could not open SFNT bytes");
        require(static_cast<unsigned long>(source.face_index) < hb_face_count(blob.get()),
                "text shaping witness face is absent");
        const Face face{hb_face_create(blob.get(), static_cast<unsigned int>(source.face_index)), &hb_face_destroy};
        require(hb_face_get_glyph_count(face.get()) > 0 && hb_face_get_upem(face.get()) > 0,
                "text shaping witness face has invalid SFNT metrics");
        Font font{hb_font_create(face.get()), &hb_font_destroy};
        require(font.get() != hb_font_get_empty(), "text shaping witness could not create a font");
        hb_ot_font_set_funcs(font.get());
        fonts.push_back(std::move(font));
    }
    Json::Array shaped;
    for (const auto& run : runs) {
        const auto& text = run.at("text").string();
        const auto font = run.at("font").integer();
        const auto begin = run.at("byte_start").integer();
        const auto end = run.at("byte_end").integer();
        require(font >= 0 && static_cast<std::size_t>(font) < fonts.size() && text.size() <= 16384 && begin >= 0 &&
                    begin < end && static_cast<std::size_t>(end) <= text.size(),
                "text shaping witness run is outside the locked face or text range");
        const auto is_boundary = [&](std::size_t byte) {
            return byte == text.size() || (static_cast<unsigned char>(text[byte]) & 0xC0) != 0x80;
        };
        require(is_boundary(static_cast<std::size_t>(begin)) && is_boundary(static_cast<std::size_t>(end)),
                "text shaping witness run divides a UTF-8 scalar");
        const Buffer buffer{hb_buffer_create(), &hb_buffer_destroy};
        require(hb_buffer_allocation_successful(buffer.get()), "text shaping witness buffer allocation failed");
        hb_buffer_set_cluster_level(buffer.get(), HB_BUFFER_CLUSTER_LEVEL_MONOTONE_CHARACTERS);
        hb_buffer_add_utf8(buffer.get(), text.data(), static_cast<int>(text.size()), static_cast<unsigned int>(begin),
                           static_cast<int>(end - begin));
        hb_buffer_set_direction(buffer.get(), run.at("right_to_left").boolean() ? HB_DIRECTION_RTL : HB_DIRECTION_LTR);
        hb_buffer_guess_segment_properties(buffer.get());
        auto* shaping_font = fonts[static_cast<std::size_t>(font)].get();
        hb_shape(shaping_font, buffer.get(), nullptr, 0);
        unsigned int count{};
        const auto* glyphs = hb_buffer_get_glyph_infos(buffer.get(), &count);
        const auto* positions = hb_buffer_get_glyph_positions(buffer.get(), nullptr);
        require(hb_buffer_allocation_successful(buffer.get()) && count > 0 && count <= 16384 && glyphs && positions,
                "text shaping witness has no bounded glyph sequence");
        Json::Array sequence;
        for (unsigned int index = 0; index < count; ++index) {
            sequence.emplace_back(Json::Array{integer(glyphs[index].cluster), integer(glyphs[index].codepoint),
                                              positions[index].x_advance, positions[index].x_offset,
                                              positions[index].y_offset});
        }
        shaped.emplace_back(Json::Object{{"units", integer(hb_face_get_upem(hb_font_get_face(shaping_font)))},
                                         {"glyphs", std::move(sequence)}});
    }
    write_json(output / "text-shaping-witnesses.json", Json::Object{{"runs", std::move(shaped)}});
}

std::shared_ptr<font::PlatformFontRasterizer> control_rasterizer(std::string_view identity) {
#if defined(_WIN32)
    if (identity == "directwrite-3x1") {
        return make_directwrite_grayscale_rasterizer();
    }
#elif defined(RYNUI_HAS_FONTATIONS_GRAYSCALE)
    if (identity == "fontations-skia-a8") {
        return make_fontations_grayscale_rasterizer();
    }
#else
    static_cast<void>(identity);
#endif
    return {};
}

Json glyph_witness_mask(const font::GlyphBitmap& bitmap) {
    require(bitmap.width && bitmap.height && bitmap.width <= 256 && bitmap.height <= 256 &&
                bitmap.row_stride >= bitmap.width &&
                bitmap.coverage.size() == static_cast<std::size_t>(bitmap.row_stride) * bitmap.height,
            "glyph witness has no valid R8 bitmap");
    constexpr std::string_view hex = "0123456789abcdef";
    std::string coverage;
    coverage.reserve(2U * bitmap.width * bitmap.height);
    for (std::uint32_t y = 0; y < bitmap.height; ++y) {
        for (std::uint32_t x = 0; x < bitmap.width; ++x) {
            const auto v = bitmap.coverage[static_cast<std::size_t>(y) * bitmap.row_stride + x];
            coverage.push_back(hex[v >> 4]);
            coverage.push_back(hex[v & 15]);
        }
    }
    return Json::Object{{"left", static_cast<std::int64_t>(bitmap.bearing_x)},
                        {"top", -static_cast<std::int64_t>(bitmap.bearing_y)},
                        {"width", integer(bitmap.width)},
                        {"height", integer(bitmap.height)},
                        {"r8", std::move(coverage)}};
}

#if defined(RYNUI_HAS_PINNED_SVG_ICON_RASTER)
void write_icon_witnesses(const Json& request, const std::filesystem::path& output) {
    const auto& glyphs = request.at("glyphs").array();
    require(!glyphs.empty() && glyphs.size() <= 384, "icon witness inputs exceed the fixed control bounds");
    Json::Array masks;
    for (const auto& glyph : glyphs) {
        const auto id = glyph.at("glyph_id").integer();
        const auto x = glyph.at("phase").integer();
        const auto y = glyph.at("phase_y").integer();
        const auto em = glyph.at("physical_em").number();
        const auto mode = glyph.object().contains("layout_snap") && glyph.at("layout_snap").boolean()
                              ? font::GlyphRasterMode::svg_layout
                              : font::GlyphRasterMode::grayscale;
        require(id > 0 && id <= UINT32_MAX && x >= 0 && x <= 3 && y >= 0 && y <= 3 && em > 0 && em <= 128,
                "invalid icon witness placement");
        font::GlyphBitmap bitmap;
        const auto error =
            rasterize_bundled_svg_glyph(static_cast<std::uint32_t>(id), static_cast<float>(em),
                                        static_cast<float>(x) * .25F, static_cast<float>(y) * .25F, mode, bitmap);
        require(!error && bitmap.svg_viewport_origin, "independent SVG raster witness failed");
        masks.push_back(glyph_witness_mask(bitmap));
    }
    write_json(output / "glyph-witnesses.json",
               Json::Object{{"rasterizer", "skia-svg-a8"}, {"masks", std::move(masks)}});
}
#endif

void write_glyph_witnesses(const Json& request, const std::filesystem::path& output) {
    // This source probe uses independently requested glyph IDs and CPU font
    // coverage. It does not create a window, scene, atlas or renderer.
    const auto& identity = request.at("rasterizer").string();
#if defined(RYNUI_HAS_PINNED_SVG_ICON_RASTER)
    if (identity == "skia-svg-a8") {
        write_icon_witnesses(request, output);
        return;
    }
#endif
    const auto backend = control_rasterizer(identity);
    require(bool(backend), "trusted glyph witness rasterizer is unavailable");
    const auto& files = request.at("fonts").array();
    const auto& glyphs = request.at("glyphs").array();
    require(!files.empty() && files.size() <= 16 && !glyphs.empty() && glyphs.size() <= 384,
            "glyph witness inputs exceed the fixed control bounds");
    std::vector<std::unique_ptr<font::PlatformFontFace>> faces;
    for (const auto& resource : files) {
        const auto source = load_witness_font(resource);
        font::FontError error;
        auto face = backend->create_face(source.bytes, source.face_index, error);
        require(!error && bool(face), "glyph witness could not create the admitted face");
        faces.push_back(std::move(face));
    }
    const auto& policy = request.at("policy");
    const auto hint_style = policy.at("hint_style").integer();
    require(hint_style >= 0 && hint_style <= 4 && policy.at("antialias").boolean(), "invalid glyph witness policy");
    font::FontRasterPolicy raster_policy;
    raster_policy.hinting = policy.at("hinting").boolean();
    raster_policy.hint_style = static_cast<font::FontHintStyle>(hint_style);
    Json::Array masks;
    for (const auto& glyph : glyphs) {
        const auto index = glyph.at("font").integer();
        const auto id = glyph.at("glyph_id").integer();
        const auto phase = glyph.at("phase").integer();
        const auto em = glyph.at("physical_em").number();
        require(index >= 0 && static_cast<std::size_t>(index) < faces.size() && id > 0 && id <= UINT32_MAX &&
                    phase >= 0 && phase <= 3 && em > 0 && em <= 128,
                "invalid glyph witness placement");
        font::GlyphBitmap bitmap;
        const auto error = faces[static_cast<std::size_t>(index)]->rasterize(
            static_cast<std::uint32_t>(id), static_cast<float>(em), static_cast<font::GlyphRasterPhase>(phase),
            raster_policy, bitmap);
        require(!error, "CPU font glyph witness failed");
        masks.push_back(glyph_witness_mask(bitmap));
    }
    write_json(output / "glyph-witnesses.json", Json::Object{{"rasterizer", identity}, {"masks", std::move(masks)}});
}

runtime::Rect rect(const Json& value) {
    return {static_cast<float>(value.at("x").number()), static_cast<float>(value.at("y").number()),
            static_cast<float>(value.at("width").number()), static_cast<float>(value.at("height").number())};
}

void write_shape_witnesses(const Json& request, const std::filesystem::path& output) {
#if defined(RYNUI_HAS_PINNED_SVG_ICON_RASTER)
    const auto& probes = request.at("shapes").array();
    require(!probes.empty() && probes.size() <= 128, "rounded witness inputs exceed the fixed control bounds");
    Json::Array shapes;
    for (const auto& probe : probes) {
        const auto& kind = probe.at("kind").string();
        require(kind == "outline" || kind == "border" || kind == "fill", "unknown rounded witness shape");
        LockedShapeGeometry shape;
        shape.bounds = rect(probe.at("bounds"));
        shape.radius = static_cast<float>(probe.at("radius").number());
        if (kind == "outline") {
            shape.kind = LockedShapeKind::outline;
        } else if (kind == "border") {
            shape.kind = LockedShapeKind::double_rounded_border;
        }
        shape.outline_width = static_cast<float>(probe.at("outline_width").number());
        shape.outline_offset = static_cast<float>(probe.at("outline_offset").number());
        shape.dark_ink = probe.at("dark_ink").boolean();
        const auto& bounds = shape.bounds;
        require(bounds.x >= 0 && bounds.y >= 0 && bounds.width > 0 && bounds.height > 0 &&
                    bounds.x + bounds.width <= 512 && bounds.y + bounds.height <= 512 && shape.radius > 0 &&
                    shape.radius <= 256 && (kind == "fill" ? shape.outline_width == 0 : shape.outline_width > 0) &&
                    shape.outline_offset >= 0 && shape.outline_width + shape.outline_offset <= 32 &&
                    (shape.kind == LockedShapeKind::outline || shape.outline_offset == 0),
                "rounded witness shape lies outside the fixed physical domain");
        const auto mask = rasterize_locked_shape(shape, 576, 576);
        require(mask.has_value(), "rounded witness produced no bounded source mask");
        Json::Array edges;
        for (std::uint32_t y = 0; y < mask->height; ++y) {
            for (std::uint32_t x = 0; x < mask->width; ++x) {
                const auto coverage = mask->pixels[static_cast<std::size_t>(y) * mask->width + x];
                if (coverage > 0 && coverage < 255) {
                    edges.emplace_back(Json::Array{integer(mask->left + x), integer(mask->top + y), integer(coverage)});
                }
            }
        }
        shapes.emplace_back(Json::Object{{"coverage_extent", Json::Array{integer(mask->left), integer(mask->top),
                                                                         integer(mask->width), integer(mask->height)}},
                                         {"edges", std::move(edges)}});
    }
    write_json(output / "shape-witnesses.json",
               Json::Object{{"rasterizer", "skia-rounded-coverage"}, {"shapes", std::move(shapes)}});
#else
    static_cast<void>(request);
    static_cast<void>(output);
    throw std::runtime_error("the pinned rounded witness rasterizer is unavailable");
#endif
}

void write_shape_blend_witnesses(const Json& request, const std::filesystem::path& output) {
#if defined(RYNUI_HAS_PINNED_SVG_ICON_RASTER)
    const auto rgb8 = [](const Json& value) {
        const auto& channels = value.array();
        require(channels.size() == 3, "rounded blend source RGB8 extent");
        std::array<std::uint8_t, 3> result{};
        for (std::size_t i = 0; i < result.size(); ++i) {
            const auto component = channels[i].integer();
            require(component >= 0 && component <= 255, "rounded blend source RGB8 channel");
            result[i] = static_cast<std::uint8_t>(component);
        }
        return result;
    };
    const auto inset = [](LockedShapeGeometry shape, float amount) {
        shape.bounds.x += amount;
        shape.bounds.y += amount;
        shape.bounds.width -= 2 * amount;
        shape.bounds.height -= 2 * amount;
        shape.radius -= amount;
        return shape;
    };
    const auto& probes = request.at("stacks").array();
    require(!probes.empty() && probes.size() <= 32, "rounded blend inputs exceed the fixed control bounds");
    Json::Array stacks;
    for (const auto& probe : probes) {
        const auto number = [&](const char* key) {
            return static_cast<float>(probe.at(key).number());
        };
        const auto bounds = rect(probe.at("bounds"));
        const float radius = number("radius");
        const float width = number("border_width");
        const float caster_inset = number("caster_inset");
        const float spread = number("spread");
        const float alpha = number("shadow_alpha");
        const float outline_gap = number("outline_gap");
        const runtime::Point offset{number("offset_x"), number("offset_y")};
        const bool split_border = probe.at("split_border").boolean();
        const bool split_fill = probe.object().contains("split_fill") && probe.at("split_fill").boolean();
        const float isolated_opacity = probe.object().contains("isolated_opacity") ? number("isolated_opacity") : 0;
        const float fill_alpha = probe.object().contains("fill_alpha") ? number("fill_alpha") : 1;
        const bool translucent_fill = fill_alpha == .04F;
        const bool native_fill_centerline =
            probe.object().contains("native_fill_centerline") && probe.at("native_fill_centerline").boolean();
        const bool isolated_solid_fill =
            probe.object().contains("isolated_solid_fill") && probe.at("isolated_solid_fill").boolean();
        const bool independent_outline =
            probe.object().contains("independent_outline") && probe.at("independent_outline").boolean();
        const bool hard_backdrop = probe.object().contains("hard_backdrop") && probe.at("hard_backdrop").boolean();
        const bool independent_focus_prefix =
            probe.object().contains("independent_focus_prefix") && probe.at("independent_focus_prefix").boolean();
        const float extent_limit = independent_focus_prefix ? 544.0F : 512.0F;
        const bool isolated = isolated_opacity > 0;
        const bool bordered = width > 0;
        const bool focus = outline_gap > 0;
        const float max_offset = std::max(std::abs(offset.x), std::abs(offset.y));
        const bool integer_stroke = width == 1 && std::floor(bounds.x) == bounds.x &&
                                    std::floor(bounds.y) == bounds.y && std::floor(bounds.width) == bounds.width &&
                                    std::floor(bounds.height) == bounds.height && std::floor(radius) == radius;
        const bool integer_body = std::floor(bounds.x) == bounds.x && std::floor(bounds.y) == bounds.y &&
                                  std::floor(bounds.width) == bounds.width &&
                                  std::floor(bounds.height) == bounds.height && std::floor(radius) == radius &&
                                  std::floor(offset.x) == offset.x && std::floor(offset.y) == offset.y;
        const bool split_focus = focus && integer_body && caster_inset == 1 && split_border && split_fill &&
                                 std::floor(width) == width && std::floor(outline_gap) == outline_gap;
        const bool fractional_stroke =
            (translucent_fill || independent_outline) && integer_body && width == 1.5F && !split_border && !split_fill;
        const bool opaque_stroke =
            alpha == 0 && (integer_stroke || fractional_stroke) && spread == 0 && max_offset == 0 && caster_inset == 0;
        const bool translated_stroke = integer_stroke && integer_body && split_border && caster_inset == 1 &&
                                       max_offset > 0 && max_offset <= 32 && spread == 0;
        const bool independent_translated_stroke =
            translated_stroke && !split_fill && offset.x == 0 && offset.y == 2 && alpha == .02F;
        const bool translucent_caster =
            caster_inset > 0 && caster_inset <= radius && alpha > 0 && alpha < 1 &&
            (bordered && !focus ? translated_stroke || (max_offset == 0 && spread > 0 && spread <= 32)
                                : max_offset > 0 && max_offset <= 32 && spread == 0);
        const bool backdrop_geometry = integer_body && !bordered && !focus && !isolated && !independent_outline &&
                                       !split_fill && !split_border && fill_alpha == 1 && caster_inset == 1 &&
                                       radius > 1 && spread == 2 && max_offset == 0 && alpha == .1F;
        const float guard = 2 + std::max(spread + max_offset, focus ? width + outline_gap : 0.0F);
        const auto extent_x = isolated ? bounds.width : std::ceil(bounds.x + bounds.width + guard);
        const auto extent_y = isolated ? bounds.height + offset.y : std::ceil(bounds.y + bounds.height + guard);
        const bool isolated_extent = integer_body && bounds.x == 0 && bounds.y == 0 && width == 0 && offset.x == 0 &&
                                     offset.y > 0 && !split_border && !focus && translucent_caster;
        const bool combined_group = isolated_opacity == .65F && caster_inset == 1.5F;
        require(extent_x <= extent_limit && extent_y <= extent_limit && width >= 0 &&
                    (isolated ? isolated_extent : bounds.x >= guard && bounds.y >= guard) && isolated_opacity >= 0 &&
                    isolated_opacity < 1 && width <= 16 && radius > width &&
                    radius <= 0.5F * std::min(bounds.width, bounds.height) &&
                    (opaque_stroke || translucent_caster || (hard_backdrop && backdrop_geometry)) && outline_gap >= 0 &&
                    outline_gap <= 16 &&
                    (!focus || (bordered && translucent_caster && ((!split_border && !split_fill) || split_focus))) &&
                    (fill_alpha == 1 || (translucent_fill && opaque_stroke && !focus && !isolated &&
                                         ((split_border && split_fill) || fractional_stroke))) &&
                    (!native_fill_centerline || translucent_fill) &&
                    (!isolated_solid_fill || (isolated && (split_fill || combined_group) && fill_alpha == 1)) &&
                    (!independent_outline ||
                     ((opaque_stroke || independent_translated_stroke) && !focus && !isolated && fill_alpha == 1)) &&
                    (!hard_backdrop || backdrop_geometry) &&
                    (!split_border || split_focus || (integer_stroke && (translucent_caster || translucent_fill))) &&
                    (!split_fill || split_focus || translucent_fill ||
                     (!bordered && !focus && translucent_caster && integer_body)),
                "rounded blend source outside the fixed physical domain");
        LockedShapeGeometry outer{bounds, radius};
        LockedShapeGeometry fill = (focus || translated_stroke || (translucent_fill && !native_fill_centerline))
                                       ? outer
                                       : inset(outer, width * 0.5F);
        LockedShapeGeometry border = focus ? outer : inset(outer, width);
        border.kind = LockedShapeKind::outline;
        border.outline_width = width;
        border.outline_offset = outline_gap;
        const auto fill_color = rgb8(probe.at("fill_color"));
        require(!translucent_fill || fill_color == std::array<std::uint8_t, 3>{0, 0, 0},
                "translucent rounded blend source must use the admitted black fill");
        fill.dark_ink = fill_color[0] * 0.2126F + fill_color[1] * 0.7152F + fill_color[2] * 0.0722F < 127.5F;
        const auto border_color = rgb8(probe.at("border_color"));
        const bool admitted_outline_color =
            border_color == std::array<std::uint8_t, 3>{217, 217, 217} ||
            (independent_translated_stroke && border_color == std::array<std::uint8_t, 3>{64, 150, 255});
        require(!independent_outline ||
                    (fill_color == std::array<std::uint8_t, 3>{255, 255, 255} && admitted_outline_color),
                "independent opaque outline requires its admitted RGB8 source");
        border.dark_ink = border_color[0] * 0.2126F + border_color[1] * 0.7152F + border_color[2] * 0.0722F < 127.5F;
        outer.kind = (bordered && !focus && !translated_stroke) || hard_backdrop ? LockedShapeKind::exterior_shadow
                                                                                 : LockedShapeKind::hard_shadow;
        outer.shadow_offset = offset;
        outer.shadow_spread = spread;
        outer.shadow_caster_inset = caster_inset;
        outer.shadow_alpha = alpha;
        const auto shadow_color = rgb8(probe.at("shadow_color"));
        require(!independent_translated_stroke || !independent_outline || shadow_color == std::array<std::uint8_t, 3>{},
                "independent translated outline requires a black shadow source");
        require(!hard_backdrop || shadow_color == std::array<std::uint8_t, 3>{5, 145, 255},
                "hard backdrop requires its admitted RGB8 source");
        const bool fractional_focus = integer_body && width == 1.5F && !split_border && !split_fill &&
                                      std::max(bounds.width, bounds.height) + 2 * (std::ceil(spread) + 1) <= 512;
        require(!independent_focus_prefix ||
                    ((integer_stroke || fractional_focus) && !focus && !isolated && !hard_backdrop &&
                     !independent_outline && fill_alpha == 1 && caster_inset == width && spread == 2 * width &&
                     max_offset == 0 && alpha == .1F && shadow_color == std::array<std::uint8_t, 3>{5, 145, 255} &&
                     fill_color == std::array<std::uint8_t, 3>{255, 255, 255} &&
                     border_color == std::array<std::uint8_t, 3>{22, 119, 255}),
                "focus prefix requires the bounded RGB8 focus source");
        Json::Array samples;
        for (const auto& sample : shape_blend_samples(
                 {outer, fill, bordered ? std::optional{border} : std::nullopt, shadow_color, fill_color, border_color,
                  static_cast<std::uint32_t>(extent_x), static_cast<std::uint32_t>(extent_y), split_border, split_fill,
                  isolated_opacity, fill_alpha, isolated_solid_fill, independent_outline, hard_backdrop,
                  independent_focus_prefix})) {
            samples.emplace_back(Json::Array{integer(sample.x), integer(sample.y), integer(sample.web[0]),
                                             integer(sample.web[1]), integer(sample.web[2]), integer(sample.native[0]),
                                             integer(sample.native[1]), integer(sample.native[2])});
        }
        stacks.emplace_back(std::move(samples));
    }
    write_json(output / "shape-blend-witnesses.json",
               Json::Object{{"rasterizer", "skia-and-sdl-rgb8-source-over"}, {"stacks", std::move(stacks)}});
#else
    static_cast<void>(request);
    static_cast<void>(output);
    throw std::runtime_error("the pinned rounded blend witness rasterizer is unavailable");
#endif
}

void write_shadow_group_witnesses(const Json& request, const std::filesystem::path& output) {
#if defined(RYNUI_HAS_PINNED_SVG_ICON_RASTER)
    const auto& groups = request.at("groups").array();
    const bool paired_native = request.contains("paired_native") && request.at("paired_native").boolean();
    require(!groups.empty() && groups.size() <= 8, "shadow group inputs exceed the fixed control bounds");
    Json::Array results;
    for (const auto& group : groups) {
        const auto width = group.at("width").integer();
        const auto height = group.at("height").integer();
        const auto& shadows = group.at("shadows").array();
        require(width > 0 && width <= 1024 && height > 0 && height <= 1024 && !shadows.empty() && shadows.size() <= 4,
                "isolated shadow group exceeds the fixed physical extent");

        ShadowGroupSource source;
        source.caster = rect(group.at("caster"));
        source.radius = static_cast<float>(group.at("radius").number());
        source.caster_inset = static_cast<float>(group.at("caster_inset").number());
        source.width = static_cast<std::uint32_t>(width);
        source.height = static_cast<std::uint32_t>(height);
        source.include_white_fill = group.contains("include_white_fill") && group.at("include_white_fill").boolean();
        float guard = 2;
        for (const auto& item : shadows) {
            ShadowGroupSource::Shadow shadow{
                {static_cast<float>(item.at("offset_x").number()), static_cast<float>(item.at("offset_y").number())},
                static_cast<float>(item.at("blur").number()),
                static_cast<float>(item.at("spread").number()),
                static_cast<float>(item.at("alpha").number())};
            const auto offset = std::max(std::abs(shadow.offset.x), std::abs(shadow.offset.y));
            require(offset <= 64 && shadow.blur > 0 && shadow.blur <= 64 && std::abs(shadow.spread) <= 32 &&
                        source.radius + shadow.spread > 0 && shadow.alpha > 0 && shadow.alpha < 1,
                    "isolated shadow material outside the admitted profile");
            guard = std::max(guard, 2 + offset + std::abs(shadow.spread) + 2 * shadow.blur);
            source.shadows.push_back(shadow);
        }
        const auto& bounds = source.caster;
        require(source.radius > 0 && source.radius <= .5F * std::min(bounds.width, bounds.height) &&
                    source.caster_inset >= 0 && source.caster_inset < source.radius && bounds.x >= guard &&
                    bounds.y >= guard && bounds.x + bounds.width + guard <= static_cast<float>(width) &&
                    bounds.y + bounds.height + guard <= static_cast<float>(height),
                "isolated shadow source exceeds its fixed raster aperture");
        require(!source.include_white_fill ||
                    (source.caster_inset == (paired_native ? 1.F : 1.5F) &&
                     source.radius == std::floor(source.radius) && bounds.x == std::floor(bounds.x) &&
                     bounds.y == std::floor(bounds.y) && bounds.width == std::floor(bounds.width) &&
                     bounds.height == std::floor(bounds.height)),
                "white popup replay requires a supported integral physical aperture");
        const auto bytes = shadow_group_alpha(source);
        const auto index = std::to_string(results.size());
        const auto name = "shadow-alpha-" + index + ".r8";
        write(output / name, std::as_bytes(std::span{bytes}));
        Json::Object result{{"path", name},
                            {"sha256", gallery_demo_file_sha256(output / name)},
                            {"width", integer(width)},
                            {"height", integer(height)}};
        if (paired_native) {
            const auto native = shadow_group_native_alpha(source);
            if (!native.opaque_alpha.empty()) {
                const auto native_name = "shadow-opaque-alpha-" + index + ".r8";
                write(output / native_name, std::as_bytes(std::span{native.opaque_alpha}));
                const auto grouped_name = "shadow-grouped-alpha-" + index + ".r8";
                write(output / grouped_name, std::as_bytes(std::span{native.grouped_alpha}));
                Json::Array layers;
                for (const auto& plane : native.layers) {
                    const auto layer_name =
                        "shadow-native-alpha-" + index + "-" + std::to_string(layers.size()) + ".r8";
                    write(output / layer_name, std::as_bytes(std::span{plane}));
                    layers.emplace_back(
                        Json::Object{{"path", layer_name}, {"sha256", gallery_demo_file_sha256(output / layer_name)}});
                }
                result.emplace(
                    "opaque",
                    Json::Object{{"path", native_name},
                                 {"sha256", gallery_demo_file_sha256(output / native_name)},
                                 {"grouped", Json::Object{{"path", grouped_name},
                                                          {"sha256", gallery_demo_file_sha256(output / grouped_name)}}},
                                 {"layers", std::move(layers)}});
            } else {
                result.emplace("opaque", Json{});
            }
        }
        results.emplace_back(std::move(result));
    }
    write_json(output / "shadow-group-witnesses.json",
               Json::Object{{"rasterizer", "skia-isolated-shadow-n32"}, {"groups", std::move(results)}});
#else
    static_cast<void>(request);
    static_cast<void>(output);
    throw std::runtime_error("the pinned isolated shadow witness rasterizer is unavailable");
#endif
}

Json rectangle(runtime::Rect value) {
    return Json::Object{{"x", value.x}, {"y", value.y}, {"width", value.width}, {"height", value.height}};
}

std::array<float, 4> rgba(const Json& bytes, float alpha = 1) {
    require(bytes.array().size() == 3, "control RGB extent");
    std::array<float, 4> result{0, 0, 0, alpha};
    for (std::size_t index = 0; index < 3; ++index) {
        const auto value = bytes.array()[index].number();
        require(value >= 0 && value <= 255, "control RGB channel range");
        result[index] = static_cast<float>(value / 255);
    }
    return result;
}

std::string utf8(char32_t value) {
    std::string result;
    if (value <= 0x7F) {
        result.push_back(static_cast<char>(value));
    } else if (value <= 0x7FF) {
        result.push_back(static_cast<char>(0xC0 | (value >> 6)));
        result.push_back(static_cast<char>(0x80 | (value & 63)));
    } else if (value <= 0xFFFF) {
        result.push_back(static_cast<char>(0xE0 | (value >> 12)));
        result.push_back(static_cast<char>(0x80 | ((value >> 6) & 63)));
        result.push_back(static_cast<char>(0x80 | (value & 63)));
    } else {
        result.push_back(static_cast<char>(0xF0 | (value >> 18)));
        result.push_back(static_cast<char>(0x80 | ((value >> 12) & 63)));
        result.push_back(static_cast<char>(0x80 | ((value >> 6) & 63)));
        result.push_back(static_cast<char>(0x80 | (value & 63)));
    }
    return result;
}

IconName icon_name(std::string_view name) {
    for (std::size_t index = 0; index < bundled_icon_count; ++index) {
        const auto icon = static_cast<IconName>(index);
        if (bundled_icon_entry(icon).name == name) {
            return icon;
        }
    }
    throw std::invalid_argument("unknown formal control Icon");
}

struct Board final {
    SdlSceneRenderer& renderer;
    font::FontRuntime& fonts;
    runtime::FrameRequestState frames;
    TextSceneService text;
    runtime::NodeStore nodes;
    QuadInstanceStore quads;
    RoundedEffectStore effects;

    struct PendingDraw final {
        SceneDrawCommand command;
        RoundedEffectId effect;
    };

    std::vector<PendingDraw> pending;
    OrderedScene order;
    SceneResources resources;
    SceneDeviceMetrics metrics;
    font::FontRasterPolicy raster_policy;
    Json::Array observations;
    std::map<std::tuple<int, int, bool>, std::vector<font::FontIdentity>> font_chains;
    std::map<std::pair<std::uint32_t, std::uint32_t>, std::string> font_digests;

    Board(SdlSceneRenderer& renderer, font::FontRuntime& fonts, text::TextEngine& engine, SceneDeviceMetrics metrics)
        : renderer(renderer), fonts(fonts), text(fonts, engine, frames), resources(renderer), metrics(metrics) {}

    std::uint32_t fill(runtime::Rect area, std::array<float, 4> color, float radius = 0, float opacity = 1) {
        const auto primitive =
            quads.add(nodes.create_root(), {{area.x, area.y, area.width, area.height}, color, opacity, radius});
        pending.push_back({{SceneDrawKind::quad, primitive.instance_index, 1}, {}});
        return primitive.instance_index;
    }

    void actual_color(Json::Object& source, std::array<float, 4> color, float opacity, bool second = false) {
        Json::Array channels;
        for (std::size_t index = 0; index < 3; ++index) {
            require(std::isfinite(color[index]) && color[index] >= 0 && color[index] <= 1,
                    "actual control material is outside encoded SDR");
            channels.emplace_back(static_cast<std::int64_t>(std::lround(color[index] * 255)));
        }
        source.insert_or_assign(second ? "second_foreground" : "foreground", std::move(channels));
        source.insert_or_assign(second ? "second_alpha" : "alpha", color[3] * opacity);
        source.insert_or_assign(second ? "second_encoded_rgba" : "encoded_rgba",
                                Json::Array{color[0], color[1], color[2], color[3]});
        source.insert_or_assign(second ? "second_opacity" : "opacity", opacity);
        source.insert_or_assign(second ? "second_source_alpha" : "source_alpha", color[3]);
        source.insert_or_assign(second ? "second_paint_opacity" : "paint_opacity", opacity);
    }

    runtime::Rect actual_quad(Json::Object& source, std::uint32_t index, bool second = false) {
        const auto& instance = quads.at(index);
        actual_color(source, instance.color, instance.opacity, second);
        source.insert_or_assign(second ? "second_primitive_index" : "primitive_index", integer(index));
        source.insert_or_assign(second ? "second_translation" : "translation",
                                Json::Array{instance.translation[0], instance.translation[1]});
        source.insert_or_assign("clip_kind", "viewport");
        if (!second) {
            source.insert_or_assign("radius", instance.corner_radius);
        }
        return {instance.bounds[0], instance.bounds[1], instance.bounds[2], instance.bounds[3]};
    }

    runtime::Rect actual_effect(Json::Object& source, RoundedEffectId id) {
        const auto& instance = effects.at(id);
        const auto& g = instance.geometry;
        const auto& m = instance.material;
        actual_color(source, {m.color.red(), m.color.green(), m.color.blue(), m.color.alpha()}, m.opacity);
        source.insert_or_assign("radius", g.shape.radius);
        source.insert_or_assign("primitive",
                                Json::Object{{"index", integer(id.index)}, {"generation", integer(id.generation)}});
        source.insert_or_assign("effect_kind", static_cast<std::int64_t>(g.kind));
        source.insert_or_assign("offset", Json::Array{g.offset.x, g.offset.y});
        source.insert_or_assign("blur", g.blur);
        source.insert_or_assign("spread", g.spread);
        source.insert_or_assign("outline_width", g.outline_width);
        source.insert_or_assign("outline_offset", g.outline_offset);
        source.insert_or_assign("caster_knockout", g.kind == RoundedEffectKind::exterior_shadow);
        source.insert_or_assign("caster_inset", g.shadow_caster_inset);
        source.insert_or_assign("caster_filter", static_cast<std::int64_t>(g.shadow_filter));
        source.insert_or_assign("translation", Json::Array{g.translation.x, g.translation.y});
        if (g.ancestor_clip) {
            source.insert_or_assign("clip_rect", rectangle(g.ancestor_clip->bounds));
        }
        return g.shape.rect;
    }

    const std::string& font_digest(font::FontIdentity identity, std::span<const std::byte> actual_bytes) {
        const auto key = std::pair{identity.slot, identity.generation};
        if (const auto existing = font_digests.find(key); existing != font_digests.end()) {
            return existing->second;
        }
        const auto bytes = std::span{reinterpret_cast<const unsigned char*>(actual_bytes.data()), actual_bytes.size()};
        return font_digests.emplace(key, gallery_demo_sha256(bytes)).first->second;
    }

    const std::vector<font::FontIdentity>& chain(const Json& files, int size, int weight, bool replace) {
        const auto key = std::tuple{size, weight, replace};
        if (const auto existing = font_chains.find(key); existing != font_chains.end()) {
            return existing->second;
        }
        std::vector<font::FontIdentity> result;
        for (const auto& file : files.array()) {
            if (file.at("weight").integer() != weight || file.at("identity").string() == "noto-emoji") {
                continue;
            }
            const auto path = owned_path(file.at("path").string());
            require(std::filesystem::file_size(path) <= 32 * 1024 * 1024, "control font exceeds 32 MiB");
            if (replace && file.at("identity").string() == "noto-sans-cjk-sc") {
                continue;
            }
            auto loaded = fonts.load_font_file(
                path, static_cast<long>(file.at("face_index").integer()),
                font::FontRasterConfig{static_cast<std::uint32_t>(size), metrics.display_scale, raster_policy});
            require(bool(loaded), "control pinned font load failed");
            const auto source = fonts.source(loaded.font);
            require(source && font_digest(loaded.font, source->bytes) == file.at("sha256").string(),
                    "control font bytes differ");
            result.push_back(loaded.font);
        }
        require(!result.empty(), "control font chain is empty");
        return font_chains.emplace(key, std::move(result)).first->second;
    }

    Json::Array atlas_raster_origin(const GlyphInstance& instance, std::uint32_t page,
                                    const ryn::text::ShapedGlyph& glyph) {
        const auto& entries = text.atlas().entries();
        const auto entry = std::ranges::find_if(entries, [&](const auto& atlas_entry) {
            return atlas_entry.page == page && atlas_entry.uv.left == instance.uv_rect[0] &&
                   atlas_entry.uv.top == instance.uv_rect[1] && atlas_entry.uv.right == instance.uv_rect[2] &&
                   atlas_entry.uv.bottom == instance.uv_rect[3];
        });
        require(entry != entries.end() && entry->key.font == glyph.font && entry->key.glyph_id == glyph.glyph_id,
                "control actual glyph atlas entry unavailable");
        const auto padding = static_cast<int>(glyph_atlas_padding);
        const auto phase = static_cast<float>(entry->key.phase) * .25F;
        const auto phase_y = static_cast<float>(entry->key.phase_y) * .25F;
        return {instance.position_size[0] + instance.translation_opacity[0] +
                    (static_cast<float>(padding - entry->bearing_x) + phase) / entry->display_scale,
                instance.position_size[1] + instance.translation_opacity[1] +
                    (static_cast<float>(entry->bearing_y + padding) + phase_y) / entry->display_scale};
    }

    void glyph(const Json& cell, const Json& files, Json::Object& source) {
        const auto area = rect(cell.at("rect"));
        const auto size = static_cast<int>(cell.at("font_size").integer());
        const auto weight = static_cast<int>(cell.at("font_weight").integer());
        const auto is_icon = cell.at("kind").string() == "icon";
        const auto& selected = chain(files, size, weight, cell.contains("replace_font"));
        const auto name = cell.contains("render_icon") ? cell.at("render_icon").string() : cell.at("content").string();
        if (!is_icon) {
            const bool black_panel = cell.at("background").array()[0].integer() == 0;
            const Color border_color = black_panel ? Color{1, 1, 1, 1} : Color{0, 0, 0, 1};
            const auto frame = effects.add(
                rynui::test::inside_border({area.x - 4, area.y - 4, area.width + 8, area.height + 8}, 0, border_color));
            pending.push_back({{}, frame});
        }
        std::vector<std::pair<std::string, font::FontIdentity>> layers;
        if (is_icon) {
            const auto icon = icon_name(name);
            const auto actual = text.icon_font(IconSource{icon}, selected.front(), static_cast<std::uint32_t>(size));
            for (const auto layer : bundled_layers(icon)) {
                layers.emplace_back(utf8(layer.codepoint), actual);
            }
        } else {
            layers.emplace_back(name, font::FontIdentity{});
        }
        Json::Array boxes;
        Json::Array icon_layers;
        std::string actual_hash;
        double advance{};
        for (const auto& [content, icon_font] : layers) {
            const auto node = nodes.create_root();
            auto fallback = is_icon ? std::vector{icon_font} : selected;
            const auto id = text.create(node, String::from_utf8(content).value(), std::move(fallback), size,
                                        {is_icon ? static_cast<float>(size) : 32.0F, area.width});
            // The Web control permits glyph ink to extend outside its layout box.
            const runtime::Rect viewport{0, 0, metrics.pixel_width / metrics.display_scale,
                                         metrics.pixel_height / metrics.display_scale};
            const auto color = rgba(cell.at("foreground"));
            static_cast<void>(text.set_color(id, color));
            GlyphPlacement placement{{area.x, area.y}, {area.width, area.height}, viewport, {}, color};
            require(text.synchronize(id, placement), "control formal Text/Icon synchronization failed");
            const auto& shaped = text.text_state(id).shaped();
            require(!shaped.glyphs.empty() && shaped.replacement_count == 0, "control font shaping is unavailable");
            const auto& measurement = text.text_state(id).measurement();
            advance = measurement.width;
            source.insert_or_assign("glyph_id", integer(shaped.glyphs.front().glyph_id));
            const auto actual_source = fonts.source(shaped.glyphs.front().font);
            require(actual_source.has_value(), "actual control font source unavailable");
            actual_hash = font_digest(shaped.glyphs.front().font, actual_source->bytes);
            const auto font_metrics = fonts.metrics(shaped.glyphs.front().font);
            require(bool(font_metrics), "actual control font metrics unavailable");
            source.insert_or_assign("font_size", integer(font_metrics.metrics.logical_pixel_size));
            const auto declared = std::ranges::find_if(
                files.array(), [&](const auto& file) { return file.at("sha256").string() == actual_hash; });
            require(is_icon || declared != files.array().end(), "actual control font has no pinned identity");
            source.insert_or_assign("font_weight", is_icon ? Json{400} : declared->at("weight"));
            source.insert_or_assign("scene_identity",
                                    Json::Object{{"index", integer(id.index)}, {"generation", integer(id.generation)}});
            const auto& policy = actual_source->raster_policy;
            source.insert_or_assign("raster_policy",
                                    Json::Object{{"antialias", policy.antialias},
                                                 {"hinting", policy.hinting},
                                                 {"hint_style", static_cast<std::int64_t>(policy.hint_style)},
                                                 {"subpixel_order", static_cast<std::int64_t>(policy.subpixel_order)},
                                                 {"lcd_filter", static_cast<std::int64_t>(policy.lcd_filter)},
                                                 {"embedded_bitmap", policy.embedded_bitmap},
                                                 {"rasterizer", actual_source->rasterizer_name}});
            const auto& primitive = text.primitive(id);
            require(primitive.coverage.size() == primitive.instances.count, "control glyph coverage unavailable");
            if (!is_icon) {
                require(shaped.glyphs.size() == 1 && primitive.instances.count == 1 &&
                            primitive.draw_ranges.size() == 1,
                        "single-scalar control needs one observed glyph");
                const auto primary = fonts.source(selected.front());
                require(primary.has_value(), "control primary line font unavailable");
                source.emplace("primary_font_sha256", font_digest(selected.front(), primary->bytes));
                const auto& glyph = shaped.glyphs.front();
                source.emplace("layout_origin", Json::Array{area.x + glyph.offset_x,
                                                            area.y + measurement.first_baseline - glyph.offset_y});
                const auto& instance = text.glyph_scene().instances().at(primitive.instances.first);
                source.emplace("coverage_transfer", static_cast<std::int64_t>(instance.coverage_transfer));
                source.emplace("raster_origin",
                               atlas_raster_origin(instance, primitive.draw_ranges.front().atlas_page, glyph));
            }
            for (std::uint32_t index = 0; index < primitive.instances.count; ++index) {
                const auto& instance = text.glyph_scene().instances().at(primitive.instances.first + index);
                actual_color(source, instance.color, instance.translation_opacity[2]);
                const auto padding = glyph_atlas_padding / metrics.display_scale;
                boxes.push_back(
                    rectangle({instance.position_size[0] + padding, instance.position_size[1] + padding,
                               instance.position_size[2] - 2 * padding, instance.position_size[3] - 2 * padding}));
            }
            if (cell.contains("clip_glyph_right_px") && !boxes.empty()) {
                double right{};
                for (const auto& box : boxes) {
                    right = std::max(right, box.at("x").number() + box.at("width").number());
                }
                auto clip = area;
                clip.width = static_cast<float>(right - area.x - cell.at("clip_glyph_right_px").number());
                placement.clip_pixels = clip;
                require(text.synchronize(id, placement), "control clip input failed");
            }
            // Fault changes the actual draw stream before publication; retained
            // font/coverage metadata is deliberately still observable.
            if (!cell.contains("omit_draw")) {
                for (const auto range : primitive.draw_ranges) {
                    pending.push_back(
                        {{SceneDrawKind::glyph, range.instances.first, range.instances.count, range.atlas_page}, {}});
                }
            }
            if (is_icon) {
                require(shaped.scalars.size() == 1 && shaped.glyphs.size() == 1, "formal layer must shape one glyph");
                Json::Array instances;
                for (const auto range : primitive.draw_ranges) {
                    for (std::uint32_t i = 0; i < range.instances.count; ++i) {
                        const auto index = range.instances.first + i;
                        const auto& instance = text.glyph_scene().instances().at(index);
                        instances.emplace_back(Json::Object{
                            {"instance_index", integer(index)},
                            {"atlas_page", integer(range.atlas_page)},
                            {"raster_origin", atlas_raster_origin(instance, range.atlas_page, shaped.glyphs.front())},
                            {"atlas_uv", Json::Array{instance.uv_rect[0], instance.uv_rect[1], instance.uv_rect[2],
                                                     instance.uv_rect[3]}},
                            {"clip", Json::Array{instance.clip_bounds[0], instance.clip_bounds[1],
                                                 instance.clip_bounds[2], instance.clip_bounds[3]}},
                            {"bounds", Json::Array{instance.position_size[0], instance.position_size[1],
                                                   instance.position_size[2], instance.position_size[3]}},
                            {"translation",
                             Json::Array{instance.translation_opacity[0], instance.translation_opacity[1]}},
                            {"paint_opacity", instance.translation_opacity[2]},
                            {"color",
                             Json::Array{instance.color[0], instance.color[1], instance.color[2], instance.color[3]}}});
                    }
                }
                const auto declared = bundled_layers(icon_name(name))[icon_layers.size()];
                icon_layers.emplace_back(
                    Json::Object{{"layer_ordinal", integer(icon_layers.size())},
                                 {"codepoint", integer(shaped.scalars.front().value)},
                                 {"role", declared.secondary ? "secondary" : "primary"},
                                 {"layer_opacity", text.text_state(id).material().opacity},
                                 {"glyph_id", integer(shaped.glyphs.front().glyph_id)},
                                 {"font_sha256", actual_hash},
                                 {"font_source", actual_source->family == "RynUI Ant Icons" ? "bundled-icon" : "other"},
                                 {"face_index", static_cast<std::int64_t>(actual_source->face_index)},
                                 {"scene_identity",
                                  Json::Object{{"index", integer(id.index)}, {"generation", integer(id.generation)}}},
                                 {"ink_instances", std::move(instances)}});
            }
        }
        source.emplace("actual_font_sha256", actual_hash);
        source.emplace("content", name);
        source.emplace("advance", advance);
        source.emplace("ink_boxes", std::move(boxes));
        if (is_icon) {
            source.emplace("icon_layers", std::move(icon_layers));
        }
    }

    Json draw_commands() const {
        Json::Array commands;
        for (const auto& command : order.commands()) {
            commands.emplace_back(Json::Object{{"kind", command.kind == SceneDrawKind::glyph  ? "glyph"
                                                        : command.kind == SceneDrawKind::quad ? "quad"
                                                                                              : "rounded_effect"},
                                               {"first_instance", integer(command.first_instance)},
                                               {"instance_count", integer(command.instance_count)},
                                               {"atlas_page", integer(command.atlas_page)}});
        }
        return commands;
    }

    void bind_source(Json::Object& source) const {
        for (const auto& [key, kind] : {std::pair{"primitive_index", SceneDrawKind::quad},
                                        std::pair{"second_primitive_index", SceneDrawKind::quad},
                                        std::pair{"packed_index", SceneDrawKind::rounded_effect}}) {
            if (key == std::string_view{"packed_index"} && source.contains("primitive")) {
                const auto& value = source.at("primitive");
                const RoundedEffectId id{static_cast<std::uint32_t>(value.at("index").integer()),
                                         static_cast<std::uint32_t>(value.at("generation").integer())};
                const auto index = effects.packed_index(id);
                require(index.has_value(), "control effect source missing after compaction");
                source.insert_or_assign("packed_index", integer(*index));
            }
            if (!source.contains(key)) {
                continue;
            }
            const auto index = source.at(key).integer();
            Json::Array membership;
            for (std::size_t i = 0; i < order.commands().size(); ++i) {
                const auto& command = order.commands()[i];
                if (command.kind == kind && index >= command.first_instance &&
                    index < std::int64_t{command.first_instance} + command.instance_count) {
                    membership.emplace_back(integer(i));
                }
            }
            source.insert_or_assign(std::string{key} + "_commands", std::move(membership));
        }
        if (source.contains("quad_parts")) {
            for (auto& part : std::get<Json::Array>(source.at("quad_parts").value)) {
                bind_source(std::get<Json::Object>(part.value));
            }
        }
        if (source.contains("occluding_fill")) {
            bind_source(std::get<Json::Object>(source.at("occluding_fill").value));
        }
    }

    void build(const Json& request) {
        for (const auto& panel : request.at("panels").array()) {
            fill(rect(panel), rgba(panel.at("rgb")));
        }
        require(request.at("cells").array().size() <= 384, "control cell count exceeds 384");
        for (const auto& cell : request.at("cells").array()) {
            const auto area = rect(cell.at("rect"));
            auto observed_area = area;
            const auto kind = cell.at("kind").string();
            const auto& rgb = cell.contains("rgb") ? cell.at("rgb") : cell.at("foreground");
            const auto alpha =
                cell.contains("source_alpha") ? static_cast<float>(cell.at("source_alpha").number()) : 1.0F;
            const auto opacity =
                cell.contains("paint_opacity") ? static_cast<float>(cell.at("paint_opacity").number()) : 1.0F;
            Json::Object source{{"foreground", rgb}, {"alpha", alpha}};
            if (cell.contains("radius")) {
                source.emplace("radius", cell.at("radius"));
            }
            if (kind == "text" || kind == "icon") {
                glyph(cell, request.at("font_files"), source);
            } else if (kind == "shadow") {
                const auto& shadow = cell.at("shadow");
                source["foreground"] = shadow.at("rgb");
                source["alpha"] = shadow.at("alpha");
                const auto c = rgba(shadow.at("rgb"), static_cast<float>(shadow.at("alpha").number()));
                const auto& occlusion = cell.at("occluding_fill");
                const auto fill_alpha = static_cast<float>(occlusion.at("alpha").number());
                const auto effect = effects.add(
                    make_exterior_shadow_effect({area, static_cast<float>(cell.at("radius").number())},
                                                {ShadowKind::outer,
                                                 {static_cast<float>(shadow.at("offset").array()[0].number()),
                                                  static_cast<float>(shadow.at("offset").array()[1].number())},
                                                 static_cast<float>(shadow.at("blur").number()),
                                                 static_cast<float>(shadow.at("spread").number()),
                                                 Color{c[0], c[1], c[2], c[3]}},
                                                {}, std::nullopt, fill_alpha == 1.0F, RoundedShadowFilter::device_box));
                pending.push_back({{}, effect});
                observed_area = actual_effect(source, effect);
                if (cell.contains("omit_caster_fill") && cell.at("omit_caster_fill").boolean()) {
                    require(rgba(occlusion.at("rgb"), fill_alpha) == std::array{1.F, 1.F, 1.F, 1.F} &&
                                !cell.contains("focus_centerline") && !cell.contains("reverse_shadow_order"),
                            "deferred caster must retain the exterior knockout and white fill");
                } else {
                    Json::Object fill_source;
                    const auto radius = static_cast<float>(cell.at("radius").number());
                    if (cell.contains("focus_centerline") && cell.at("focus_centerline").boolean()) {
                        const auto fill_color = rgba(occlusion.at("rgb"), fill_alpha);
                        require(radius > 1 && area.width > 1 && area.height > 1 &&
                                    fill_color == std::array{1.F, 1.F, 1.F, 1.F} && shadow.at("blur").number() == 0 &&
                                    shadow.at("spread").number() == 2,
                                "focus centerline requires the known exterior halo and white fill");
                        const auto face = effects.add(make_shadow_effect(
                            {{area.x + .5F, area.y + .5F, area.width - 1, area.height - 1}, radius - .5F},
                            {ShadowKind::outer, {}, 0, 0, Color{1, 1, 1, 1}}));
                        pending.push_back({{}, face});
                        fill_source.emplace("actual_shape", rectangle(actual_effect(fill_source, face)));
                    } else {
                        const auto face = fill(area, rgba(occlusion.at("rgb"), fill_alpha), radius);
                        fill_source.emplace("actual_shape", rectangle(actual_quad(fill_source, face)));
                    }
                    source.emplace("occluding_fill", std::move(fill_source));
                    if (cell.contains("reverse_shadow_order")) {
                        std::iter_swap(pending.end() - 1, pending.end() - 2);
                    }
                }
            } else if (kind == "border") {
                const auto color = rgba(rgb);
                const auto radius = static_cast<float>(cell.at("radius").number());
                if (radius == 0 && cell.contains("omit_right_edge")) {
                    Json::Array parts;
                    const auto edges = rynui::test::square_border(area);
                    for (std::size_t i = 0; i < edges.size(); ++i) {
                        if (i == 3 && cell.contains("omit_right_edge")) {
                            continue;
                        }
                        Json::Object part;
                        const auto actual = actual_quad(part, fill(edges[i], color));
                        part.emplace("rect", rectangle(actual));
                        part.emplace("edge", integer(i));
                        parts.emplace_back(std::move(part));
                    }
                    actual_color(source, color, 1);
                    source.emplace("border_width", 1);
                    source.emplace("quad_parts", std::move(parts));
                } else {
                    const auto effect = effects.add(
                        rynui::test::inside_border(area, radius, Color{color[0], color[1], color[2], color[3]}));
                    pending.push_back({{}, effect});
                    source.emplace("actual_shape", rectangle(actual_effect(source, effect)));
                    source.emplace("actual_shape_radius", effects.at(effect).geometry.shape.radius);
                    const auto canonical = rynui::test::border_box(effects.at(effect));
                    observed_area = canonical.rect;
                    source["radius"] = canonical.radius;
                }
            } else if (kind == "clip") {
                auto clip = area;
                clip.width = static_cast<float>(cell.at("clip_width").number());
                const auto color = rgba(rgb, alpha);
                const auto effect = effects.add(
                    make_shadow_effect({area, static_cast<float>(cell.at("radius").number())},
                                       {ShadowKind::outer, {}, 0, 0, Color{color[0], color[1], color[2], color[3]}}, {},
                                       EffectClip{1, clip}));
                pending.push_back({{}, effect});
                observed_area = actual_effect(source, effect);
            } else {
                require(kind == "fill" || kind == "alpha" || kind == "sourceover" || kind == "round" || kind == "clip",
                        "unknown control material");
                const auto radius = cell.contains("radius") ? static_cast<float>(cell.at("radius").number()) : 0.0F;
                if (kind == "alpha") {
                    // Actual single Effect material opacity; no group-opacity ABI exists.
                    LogicalOffset offset{};
                    if (cell.contains("shadow_offset")) {
                        const auto& shift = cell.at("shadow_offset").array();
                        require(shift.size() == 2 && shift[0].number() == 0 && shift[1].number() == 2,
                                "hard shadow control requires its observed button offset");
                        offset = {0, 2};
                    }
                    auto material = make_shadow_effect(
                        {area, radius}, {ShadowKind::outer, offset, 0, 0,
                                         Color{rgba(rgb, alpha)[0], rgba(rgb, alpha)[1], rgba(rgb, alpha)[2], alpha}});
                    material.material.opacity = opacity;
                    const auto effect = effects.add(material);
                    pending.push_back({{}, effect});
                    observed_area = actual_effect(source, effect);
                } else {
                    observed_area = actual_quad(source, fill(area, rgba(rgb, alpha), radius, opacity));
                }
                if (kind == "sourceover") {
                    static_cast<void>(actual_quad(
                        source,
                        fill(area, rgba(cell.at("second_rgb"), static_cast<float>(cell.at("second_alpha").number()))),
                        true));
                    if (cell.contains("reverse_layers")) {
                        std::iter_swap(pending.end() - 1, pending.end() - 2);
                    }
                }
            }
            observations.emplace_back(Json::Object{{"identity", cell.at("identity")},
                                                   {"kind", kind},
                                                   {"rect", rectangle(observed_area)},
                                                   {"source", std::move(source)}});
        }
        static_cast<void>(effects.compact(
            {0, 0, metrics.pixel_width / metrics.display_scale, metrics.pixel_height / metrics.display_scale}));
        for (const auto& draw : pending) {
            if (!draw.effect.valid()) {
                order.append_command(draw.command);
            } else if (const auto index = effects.packed_index(draw.effect)) {
                order.append_command({SceneDrawKind::rounded_effect, *index, 1});
            } else {
                throw std::runtime_error("declared control effect absent after compaction");
            }
        }
        for (auto& observation : observations) {
            auto& fields = std::get<Json::Object>(observation.value);
            bind_source(std::get<Json::Object>(fields.at("source").value));
        }
        if (request.contains("opacity_palette")) {
            const auto activation = static_cast<float>(request.at("opacity_palette").number());
            require(activation > 0.0F && activation < 1.0F && request.at("panels").array().empty() &&
                        order.commands().size() == 1 && order.commands().front().kind == SceneDrawKind::quad &&
                        order.commands().front().first_instance == 0 &&
                        order.commands().front().instance_count == request.at("cells").array().size(),
                    "invalid opacity palette");
            auto program = std::make_shared<SceneCompositionProgram>();
            program->scene_revision = order.revision();
            const runtime::Rect viewport{0, 0, metrics.pixel_width / metrics.display_scale,
                                         metrics.pixel_height / metrics.display_scale};
            program->requests.push_back(
                {.owner = nodes.create_root(), .hard_clip = viewport, .activation = activation, .opacity_group = true});
            program->operations = {{SceneCompositionOpKind::BeginMaskedGroup, 0, 0, 0},
                                   {SceneCompositionOpKind::DrawRange, 0, 1, 0},
                                   {SceneCompositionOpKind::EndMaskedGroup, 0, 0, 0}};
            order.set_composition(std::move(program));
        }
        require(resources.synchronize(
                    {&quads, text.atlas(), text.glyph_scene().instances(), &effects, metrics, nullptr, &order}),
                "control common resource upload failed");
        require(renderer.attach_scene(resources.attach(order)), "control common scene attach failed");
    }
};
} // namespace

int main(int argc, char** argv) {
    try {
        SDL_SetAssertionHandler(
            [](const SDL_AssertData* data, void*) -> SDL_AssertState {
                std::cerr << data->condition << '\n';
                return SDL_ASSERTION_ABORT;
            },
            nullptr);
        const bool glyph_witness = argc == 5 && std::string_view{argv[1]} == "--glyph-witnesses";
        const bool shaping_witness = argc == 5 && std::string_view{argv[1]} == "--text-shaping-witnesses";
        const bool shape_witness = argc == 5 && std::string_view{argv[1]} == "--shape-witnesses";
        const bool shape_blend = argc == 5 && std::string_view{argv[1]} == "--shape-blend-witnesses";
        const bool shadow_group = argc == 5 && std::string_view{argv[1]} == "--shadow-group-witnesses";
        require(argc == 5 &&
                    (glyph_witness || shaping_witness || shape_witness || shape_blend || shadow_group ||
                     std::string_view{argv[1]} == "--request") &&
                    std::string_view{argv[3]} == "--output",
                "expected a calibration or witness mode <owned.json> --output <fresh-out>");
        const auto request = read_json(owned_path(argv[2]));
        const auto output = owned_path(argv[4]);
        require(!std::filesystem::exists(output), "control output must be fresh");
        std::filesystem::create_directories(output);
        if (glyph_witness) {
            write_glyph_witnesses(request, output);
            return 0;
        }
        if (shaping_witness) {
            write_text_shaping_witnesses(request, output);
            return 0;
        }
        if (shape_witness) {
            write_shape_witnesses(request, output);
            return 0;
        }
        if (shape_blend) {
            write_shape_blend_witnesses(request, output);
            return 0;
        }
        if (shadow_group) {
            write_shadow_group_witnesses(request, output);
            return 0;
        }
        require(request.at("calibration_kind").string() == "pilot-independent-v1", "unknown control kind");
        const auto repetitions = request.at("repetitions").integer();
        require(repetitions >= 1 && repetitions <= 16, "control repetitions exceed bound");
        PlatformConfig config;
        config.title = "RynUI independent pilot controls";
        config.width = 1280;
        config.height = 900;
        config.hidden = true;
        auto platform = PlatformState::create(config);
        require(bool(platform), "hidden control platform failed");
        const auto initial = platform.state->window_metrics();
        require(std::isfinite(initial.pixel_density) && initial.pixel_density > 0 &&
                    std::isfinite(initial.display_scale) && initial.display_scale > 0,
                "actual control display scale/density unavailable");
        const auto coordinate_scale = initial.display_scale / initial.pixel_density;
        auto* window_handle = static_cast<SDL_Window*>(platform.state->window());
        require(SDL_SetWindowSize(window_handle, static_cast<int>(std::lround(1280 * coordinate_scale)),
                                  static_cast<int>(std::lround(900 * coordinate_scale))) &&
                    SDL_SyncWindow(window_handle),
                "fixed logical control viewport could not be applied");
        const auto window = platform.state->window_metrics();
        require(std::abs(window.logical_width() - 1280) <= .01F && std::abs(window.logical_height() - 900) <= .01F &&
                    window.display_scale == request.at("actual_dpr").number(),
                "actual control viewport/DPR differs from the frozen input");
        const auto shape_rasterizer =
            request.contains("shape_rasterizer") ? request.at("shape_rasterizer").string() : std::string{"shader"};
        require(shape_rasterizer == "shader" || shape_rasterizer == "skia-rounded-coverage",
                "requested control shape rasterizer is unavailable");
        SdlSceneRenderer renderer(*platform.state, default_sdl_gpu_debug, shape_rasterizer == "skia-rounded-coverage");
        const auto device = renderer.device_description();
        const std::string driver = renderer.gpu_driver();
#if defined(_WIN32)
        require(driver == "direct3d12", "control requires actual D3D12");
#else
        require(driver == "vulkan", "control requires actual Vulkan");
#endif
        const auto flags = SDL_GetWindowFlags(static_cast<SDL_Window*>(platform.state->window()));
        require((flags & SDL_WINDOW_HIDDEN) && !(flags & SDL_WINDOW_INPUT_FOCUS), "control window took desktop focus");
        const SceneDeviceMetrics metrics{static_cast<std::uint32_t>(window.pixel_width),
                                         static_cast<std::uint32_t>(window.pixel_height), window.display_scale};
        const auto& policy = request.at("raster_policy");
        if (policy.contains("rasterizer")) {
            gallery_demo_fields(policy, {"antialias", "hinting", "hint_style", "subpixel_order", "lcd_filter",
                                         "embedded_bitmap", "rasterizer"});
        } else {
            gallery_demo_fields(
                policy, {"antialias", "hinting", "hint_style", "subpixel_order", "lcd_filter", "embedded_bitmap"});
        }
        require(policy.at("hint_style").integer() >= 0 && policy.at("hint_style").integer() <= 4 &&
                    policy.at("subpixel_order").integer() >= 0 && policy.at("subpixel_order").integer() <= 5 &&
                    policy.at("lcd_filter").integer() >= 0 && policy.at("lcd_filter").integer() <= 4,
                "unknown actual font raster policy");
        const auto rasterizer_name = policy.contains("rasterizer") ? policy.at("rasterizer").string() : "freetype";
        font::FontRuntimeOptions font_options;
        font_options.platform_rasterizer = control_rasterizer(rasterizer_name);
        const auto icon_rasterizer =
            request.contains("icon_rasterizer") ? request.at("icon_rasterizer").string() : std::string{"freetype"};
#if defined(RYNUI_HAS_PINNED_SVG_ICON_RASTER)
        if (icon_rasterizer == "skia-svg-a8") {
            font_options.has_svg_glyph = &ryn::detail::has_bundled_svg_glyph;
            font_options.svg_glyph = &ryn::detail::rasterize_bundled_svg_glyph;
        }
#endif
        require(icon_rasterizer == "freetype" || font_options.svg_glyph != nullptr,
                "requested control icon rasterizer is unavailable");
        require(rasterizer_name == "freetype" || bool(font_options.platform_rasterizer),
                "requested control rasterizer is unavailable");
        const auto rasterizer = font_options.platform_rasterizer ? font::FontRasterizer::platform_grayscale
                                                                 : font::FontRasterizer::freetype;
        auto runtime = font::FontRuntime::create(std::move(font_options));
        require(bool(runtime.runtime), "control font runtime failed");
        text::TextEngine engine(*runtime.runtime);
        Board board(renderer, *runtime.runtime, engine, metrics);
        board.raster_policy = {policy.at("antialias").boolean(),
                               policy.at("hinting").boolean(),
                               static_cast<font::FontHintStyle>(policy.at("hint_style").integer()),
                               static_cast<font::FontSubpixelOrder>(policy.at("subpixel_order").integer()),
                               static_cast<font::FontLcdFilter>(policy.at("lcd_filter").integer()),
                               policy.at("embedded_bitmap").boolean(),
                               rasterizer};
        const auto& clear = request.at("clear_rgba").array();
        require(clear.size() == 4 && clear[3].number() == 1, "control requires actual opaque native clear");
        renderer.set_clear_color(Color{static_cast<float>(clear[0].number()), static_cast<float>(clear[1].number()),
                                       static_cast<float>(clear[2].number()), static_cast<float>(clear[3].number())});
        board.build(request);
        const auto* launch_id = std::getenv("RYNUI_CONTROL_LAUNCH_ID");
        require(launch_id && request.at("process_launch_id").string() == launch_id, "actual process launch ID differs");
#if defined(_WIN32)
        const auto process_id = _getpid();
#else
        const auto process_id = getpid();
#endif
        const auto process_started = std::chrono::steady_clock::now().time_since_epoch().count();
        const auto process_nonce = std::to_string(process_id) + ":" + std::to_string(process_started);
        const auto request_sha256 = gallery_demo_file_sha256(owned_path(argv[2]));
        const auto commands = board.draw_commands();
        const auto snapshot_sha256 = [&] {
            const auto encoded =
                Json{Json::Object{{"controls", board.observations}, {"commands", board.draw_commands()}}}.dump();
            return gallery_demo_sha256({reinterpret_cast<const unsigned char*>(encoded.data()), encoded.size()});
        };
        for (std::int64_t index = 0; index < repetitions; ++index) {
            const auto before = snapshot_sha256();
            const auto mask_draws_before = renderer.counters().locked_coverage_draws;
            SceneRgbaReadback raw;
            require(renderer.read_frame_rgba(raw), "control current raw readback failed");
            const auto mask_draws = renderer.counters().locked_coverage_draws - mask_draws_before;
            const auto raw_name = "capture-" + std::to_string(index) + ".rgba";
            write(output / raw_name, raw.pixels);
            const auto name = "capture-" + std::to_string(index) + ".bmp";
            // Production BMP encoding performs its own real readback. Preserve
            // both fences and prove stable owned bytes; never merge receipts.
            SceneReadbackEvidence codec;
            require(renderer.save_frame_bmp(output / name, &codec), "production control BMP codec failed");
            const auto& e = raw.evidence;
            require(e.scene_revision == board.order.revision(),
                    "readback does not belong to the observed control scene");
            require(snapshot_sha256() == before && board.draw_commands().dump() == commands.dump(),
                    "control source snapshot changed during capture");
            require(codec.fence_id > e.fence_id && codec.raw_rgba_fnv1a64 == e.raw_rgba_fnv1a64 &&
                        codec.scene_revision == e.scene_revision && codec.metrics == e.metrics,
                    "opaque codec and raw readbacks are not the same stable control scene");
            const Json capture = Json::Object{
                {"path", name},
                {"sha256", gallery_demo_file_sha256(output / name)},
                {"raw", raw_name},
                {"raw_sha256", gallery_demo_file_sha256(output / raw_name)},
                {"width", integer(raw.width)},
                {"height", integer(raw.height)},
                {"dpr", metrics.display_scale},
                {"clear_rgba", Json::Array{e.clear_rgba[0], e.clear_rgba[1], e.clear_rgba[2], e.clear_rgba[3]}},
                {"readback_id", integer(e.readback_id)},
                {"fence_id", integer(e.fence_id)},
                {"fence_completed", e.fence_completed},
                {"raw_alpha_available", e.raw_alpha_available},
                {"raw_alpha_min", integer(e.raw_alpha_min)},
                {"raw_alpha_max", integer(e.raw_alpha_max)},
                {"raw_opaque_pixels", integer(e.raw_opaque_pixels)},
                {"raw_total_pixels", integer(e.raw_total_pixels)},
                {"source_channel_order", e.source_bgra ? "BGRA" : "RGBA"},
                {"framebuffer_format", e.source_bgra ? "BGRA8_UNORM" : "RGBA8_UNORM"},
                {"codec_fence_id", integer(codec.fence_id)},
                {"codec_readback_id", integer(codec.readback_id)},
                {"codec_raw_match", true},
                {"native_receipt", Json::Object{{"renderer_owner", integer(e.renderer_owner)},
                                                {"device_epoch", integer(e.device_epoch)},
                                                {"scene_revision", integer(e.scene_revision)},
                                                {"pixel_width", integer(e.scene_metrics.pixel_width)},
                                                {"pixel_height", integer(e.scene_metrics.pixel_height)},
                                                {"dpr", e.scene_metrics.display_scale}}},
                {"color_profile", "native-encoded-SDR"},
                {"alpha", "premultiplied"}};
            Json::Object result{
                {"schema_version", 1},
                {"calibration_kind", "pilot-independent-v1"},
                {"side", "native"},
                {"nonce", request.at("nonce").string() + "-" + std::to_string(index)},
                {"process_nonce", process_nonce},
                {"process", Json::Object{{"pid", static_cast<std::int64_t>(process_id)},
                                         {"launch_id", launch_id},
                                         {"started_ticks", static_cast<std::int64_t>(process_started)},
                                         {"ancestry", process_ancestry(process_id)}}},
                {"request_sha256", request_sha256},
                {"sample_ordinal", index},
                {"snapshot_sha256", before},
                {"snapshot_json",
                 Json{Json::Object{{"controls", board.observations}, {"commands", board.draw_commands()}}}.dump()},
                {"board", request.at("board")},
                {"fault", request.at("fault")},
                {"restart", request.at("restart")},
                {"provenance",
                 Json::Object{{"binding", request.at("binding")},
                              {"source", gallery_demo_native_build_manifest()},
                              {"shape_rasterizer", renderer.locked_coverage() ? "skia-rounded-coverage" : "shader"},
                              {"locked_coverage_draws", integer(mask_draws)},
                              {"backend", driver},
                              {"preset", RYNUI_CONTROL_PRESET},
                              {"toolchain", RYNUI_CONTROL_TOOLCHAIN},
                              {"configuration", RYNUI_CONTROL_CONFIGURATION},
                              {"shader", renderer.shader_format()},
#if defined(_WIN32)
                              {"platform", "windows"},
#else
                              {"platform", "linux"},
#endif
                              {"metrics", Json::Object{{"logical_width", window.logical_width()},
                                                       {"logical_height", window.logical_height()},
                                                       {"pixel_width", window.pixel_width},
                                                       {"pixel_height", window.pixel_height},
                                                       {"dpr", window.display_scale}}},
                              {"gpu", Json::Object{{"name", device.name},
                                                   {"driver_name", device.driver_name},
                                                   {"driver_version", device.driver_version},
                                                   {"driver_info", device.driver_info}}},
                              {"binary_sha256", gallery_demo_file_sha256(std::filesystem::absolute(argv[0]))}}},
                {"capture", capture},
                {"submitted_commands", board.draw_commands()},
                {"controls", board.observations},
                {"complete", true}};
            if (const auto& program = board.order.composition()) {
                const auto& composition = program->requests.front();
                Json::Array operations;
                for (const auto& operation : program->operations) {
                    operations.emplace_back(Json::Array{integer(static_cast<unsigned>(operation.kind)),
                                                        integer(operation.first), integer(operation.count),
                                                        integer(operation.request)});
                }
                result.emplace("opacity_palette", Json::Object{{"activation", composition.activation},
                                                               {"opacity_group", composition.opacity_group},
                                                               {"clip", rectangle(composition.hard_clip)},
                                                               {"scene_revision", integer(program->scene_revision)},
                                                               {"operations", std::move(operations)}});
            }
            write_json(output / ("stream-" + std::to_string(index) + ".json"), std::move(result));
        }
        Json::Array alpha_cells;
        for (const auto& cell : request.at("cells").array()) {
            if (cell.at("kind").string() == "alpha") {
                alpha_cells.push_back(cell);
            }
        }
        Json transparent_request = request;
        std::get<Json::Object>(transparent_request.value)["panels"] = Json::Array{};
        std::get<Json::Object>(transparent_request.value)["cells"] = alpha_cells;
        std::get<Json::Object>(transparent_request.value).erase("opacity_palette");
        renderer.set_clear_color(Color{0, 0, 0, 0});
        Board transparent(renderer, *runtime.runtime, engine, metrics);
        transparent.build(transparent_request);
        SceneRgbaReadback probe;
        require(renderer.read_frame_rgba(probe), "transparent raw alpha probe failed");
        write(output / "transparent-probe.rgba", probe.pixels);
        write_json(output / "transparent-probe.json",
                   Json::Object{{"raw", "transparent-probe.rgba"},
                                {"raw_sha256", gallery_demo_file_sha256(output / "transparent-probe.rgba")},
                                {"width", integer(probe.width)},
                                {"height", integer(probe.height)},
                                {"dpr", metrics.display_scale},
                                {"readback_id", integer(probe.evidence.readback_id)},
                                {"fence_id", integer(probe.evidence.fence_id)},
                                {"fence_completed", probe.evidence.fence_completed},
                                {"cells", alpha_cells},
                                {"clear_rgba", Json::Array{0, 0, 0, 0}},
                                {"storage", "native-encoded-SDR/premultiplied"}});
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 4;
    }
}
