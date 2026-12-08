#include "renderer/common/scene_resources.hpp"
#include "renderer/sdl/scene_renderer.hpp"
#include "component/card_component.hpp"
#include "component/image_component.hpp"
#include "support/input_fixture.hpp"
#include "support/composition_reference.hpp"
#include "component/app_component.hpp"
#include "component/modal_component.hpp"
#include "component/popconfirm_component.hpp"
#include <chrono>
#include <SDL3/SDL.h>
#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <cstdlib>
#if defined(_MSC_VER)
#include <crtdbg.h>
#endif
#endif
#include <algorithm>
#include <array>
#include <cmath>
#include <iostream>
#include <optional>
#include <span>
#include <stdexcept>
#include <string>

namespace {
using namespace ryn;
using namespace ryn::detail;
using namespace ryn::graphics;

void require(bool value, const std::string& message) {
    if (!value) {
        throw std::runtime_error(message);
    }
}

void no_dialogs() {
#if defined(_WIN32)
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX);
#if defined(_MSC_VER)
    _set_error_mode(_OUT_TO_STDERR);
    _set_abort_behavior(0, _WRITE_ABORT_MSG | _CALL_REPORTFAULT);
    for (const int kind : {_CRT_WARN, _CRT_ERROR, _CRT_ASSERT}) {
        _CrtSetReportMode(kind, _CRTDBG_MODE_FILE);
        _CrtSetReportFile(kind, _CRTDBG_FILE_STDERR);
    }
#endif
#endif
    SDL_SetAssertionHandler(
        [](const SDL_AssertData* data, void*) -> SDL_AssertState {
            std::cerr << data->condition << '\n';
            return SDL_ASSERTION_ABORT;
        },
        nullptr);
}

double coverage(double x, double y, runtime::RoundedContentClip s, double scale) {
    const double l = double(s.bounds.x) * scale;
    const double t = double(s.bounds.y) * scale;
    const double w = double(s.bounds.width) * scale;
    const double h = double(s.bounds.height) * scale;
    const double r = std::min(double(s.radius) * scale, std::min(w, h) * .5);
    const double qx = std::abs(x - (l + w * .5)) - (w * .5 - r);
    const double qy = std::abs(y - (t + h * .5)) - (h * .5 - r);
    const double d = std::hypot(std::max(0.0, qx), std::max(0.0, qy)) + std::min(std::max(qx, qy), 0.0) - r;
    const double u = std::clamp(d + .5, 0.0, 1.0);
    return 1 - u * u * (3 - 2 * u);
}

int quantize(double v) {
    return int(std::lround(std::clamp(v, 0.0, 1.0) * 255));
}

void pixel(const SceneRgbaReadback& f, unsigned x, unsigned y, std::array<int, 4> expected, int tolerance = 1) {
    const auto offset = std::size_t(y) * f.row_pitch + x * 4;
    for (unsigned c = 0; c < 4; ++c) {
        const int actual = std::to_integer<unsigned char>(f.pixels[offset + c]);
        require(std::abs(actual - expected[c]) <= tolerance,
                "RGBA at " + std::to_string(x) + "," + std::to_string(y) + " channel " + std::to_string(c) +
                    " actual=" + std::to_string(actual) + " expected=" + std::to_string(expected[c]));
    }
}

struct RawScene {
    SdlSceneRenderer& renderer;
    GlyphAtlas atlas;
    GlyphInstanceStore glyphs;
    RoundedEffectStore effects;
    ImageStore images;
    SceneResources resources;
    OrderedScene order;
    SceneDeviceMetrics metrics;

    RawScene(SdlSceneRenderer& r, PlatformState& p, float scale = 1) : renderer(r), resources(r) {
        const auto m = p.window_metrics();
        metrics = {std::uint32_t(m.pixel_width), std::uint32_t(m.pixel_height), scale};
    }

    SceneRgbaReadback read(QuadInstanceStore* quads = nullptr) {
        require(resources.synchronize({quads, atlas, glyphs, &effects, metrics, &images, &order}),
                "composition upload");
        require(renderer.attach_scene(resources.attach(order)), "composition attach");
        SceneRgbaReadback result;
        require(renderer.read_frame_rgba(result), renderer.last_error());
        require(result.row_pitch == result.width * 4 &&
                    result.pixels.size() == std::size_t(result.row_pitch) * result.height,
                "owned tight RGBA");
        require(result.evidence.fence_completed && result.evidence.readback_id != 0 && result.evidence.fence_id != 0 &&
                    result.evidence.renderer_owner == renderer.owner_id() &&
                    result.evidence.device_epoch == renderer.device_epoch() &&
                    result.evidence.scene_revision == order.revision() && result.evidence.scene_metrics == metrics &&
                    result.evidence.metrics.pixel_width == result.width &&
                    result.evidence.metrics.pixel_height == result.height,
                "readback receipt must preserve submitted scene metrics and actual target metrics separately");
        return result;
    }
};

void masks(SdlSceneRenderer& renderer, PlatformState& platform) {
    renderer.set_clear_color(Color{0, 0, 0, 0});
    for (const float scale : {.25F, .75F, 1.0F, 1.25F, 1.5F, 2.0F}) {
        for (const bool self : {false, true}) {
            RawScene f(renderer, platform, scale);
            const runtime::RoundedContentClip shape{{7.25F / scale, 9.5F / scale, 62.5F / scale, 51.25F / scale},
                                                    11.5F / scale};
            (void)f.effects.add(make_shadow_effect({{0, 0, 1, 1}, 0}, {ShadowKind::outer, {}, 0, 0, Color{0, 1, 0}}));
            const auto fill =
                self ? LogicalRoundedRect{shape.bounds, shape.radius}
                     : LogicalRoundedRect{
                           {0, 0, float(f.metrics.pixel_width) / scale, float(f.metrics.pixel_height) / scale}, 0};
            (void)f.effects.add(make_shadow_effect(fill, {ShadowKind::outer, {}, 0, 0, Color{1, 0, 0, .5F}}));
            f.order.append_command({SceneDrawKind::rounded_effect, 1, 1});
            auto p = std::make_shared<SceneCompositionProgram>();
            p->scene_revision = f.order.revision();
            p->requests.push_back(
                {{1, 1}, shape, {0, 0, float(f.metrics.pixel_width) / scale, float(f.metrics.pixel_height) / scale}});
            p->operations = {{SceneCompositionOpKind::BeginMaskedGroup, 0, 0, 0},
                             {SceneCompositionOpKind::DrawRange, 0, 1, 0,
                              self ? DrawCoverageRole::GroupOwnsOuterCoverage : DrawCoverageRole::Normal},
                             {SceneCompositionOpKind::EndMaskedGroup, 0, 0, 0}};
            f.order.set_composition(p);
            const auto frame = f.read();
            for (unsigned y = 0; y < frame.height; ++y) {
                for (unsigned x = 0; x < frame.width; ++x) {
                    const int a = quantize((128.0 / 255) * coverage(x + .5, y + .5, shape, scale));
                    pixel(frame, x, y, {a, 0, 0, a}, 1); // One RGBA8 write per group; no coverage squared.
                }
            }
            require(f.order.commands()[0].first_instance == 1, "readback rebuilt command first");
        }
    }
}

void bottom_border_miters(SdlSceneRenderer& renderer, PlatformState& platform) {
    renderer.set_clear_color(Color{1, 1, 1, 1});
    for (const float scale : {1.0F, 1.5F, 2.0F}) {
        RawScene f(renderer, platform, scale);
        constexpr float ink = 217.0F / 255;
        const runtime::Rect box{10 / scale, 8.5F / scale, 12 / scale, 8.5F / scale};
        (void)f.effects.add(make_bottom_border_effect(box, 1.5F / scale, Color{ink, ink, ink, 1}, {}));
        f.order.append_command({SceneDrawKind::rounded_effect, 0, 1});
        const auto frame = f.read();
        pixel(frame, 10, 15, {255, 255, 255, 255}, 0);
        pixel(frame, 11, 15, {241, 241, 241, 255});
        pixel(frame, 12, 15, {236, 236, 236, 255});
        pixel(frame, 10, 16, {236, 236, 236, 255});
        pixel(frame, 11, 16, {217, 217, 217, 255}, 0);
        pixel(frame, 20, 15, {241, 241, 241, 255});
        pixel(frame, 21, 16, {236, 236, 236, 255});
        pixel(frame, 15, 17, {255, 255, 255, 255}, 0);
    }
}

void opacity_group(SdlSceneRenderer& renderer, PlatformState& platform) {
    for (const float scale : {1.0F, 1.5F}) {
        RawScene f(renderer, platform, scale);
        (void)f.effects.add(make_shadow_effect({{8, 12, 28, 24}, 0}, {ShadowKind::outer, {}, 0, 0, Color{1, 0, 0}}));
        (void)f.effects.add(make_shadow_effect({{22, 12, 38, 24}, 0}, {ShadowKind::outer, {}, 0, 0, Color{0, 0, 1}}));
        f.order.append_command({SceneDrawKind::rounded_effect, 0, 2});
        auto p = std::make_shared<SceneCompositionProgram>();
        p->scene_revision = f.order.revision();
        p->requests.push_back(
            {.owner = {1, 1}, .hard_clip = {0, 0, 40, 60}, .activation = .65F, .opacity_group = true});
        p->operations = {{SceneCompositionOpKind::BeginMaskedGroup, 0, 0, 0},
                         {SceneCompositionOpKind::DrawRange, 0, 1, 0},
                         {SceneCompositionOpKind::EndMaskedGroup, 0, 0, 0}};
        f.order.set_composition(p);
        const auto physical = [&](float logical) {
            return static_cast<unsigned>(logical * scale);
        };
        renderer.set_clear_color(Color{0, 0, 0, 0});
        const auto transparent = f.read();
        pixel(transparent, physical(13), physical(18), {166, 0, 0, 166});
        pixel(transparent, physical(25), physical(18), {0, 0, 166, 166});
        pixel(transparent, physical(39), physical(18), {0, 0, 166, 166});
        pixel(transparent, physical(40), physical(18), {0, 0, 0, 0});
        renderer.set_clear_color(Color{1, 1, 1, 1});
        const auto opaque = f.read();
        pixel(opaque, physical(13), physical(18), {255, 89, 89, 255});
        pixel(opaque, physical(25), physical(18), {89, 89, 255, 255});
        pixel(opaque, physical(40), physical(18), {255, 255, 255, 255});
    }
}

#if defined(RYNUI_TEST_LOCKED_SHAPE_COVERAGE)
void locked_coverage_in_composition(const std::string& driver) {
    PlatformConfig config;
    config.title = "RynUI hidden locked coverage readback";
    config.width = 128;
    config.height = 96;
    config.hidden = true;
    config.high_pixel_density = false;
    auto platform = PlatformState::create(config);
    require(bool(platform), "hidden locked coverage platform");
    SdlSceneRenderer renderer(*platform.state, default_sdl_gpu_debug, true);
    require(renderer.locked_coverage() && std::string(renderer.gpu_driver()) == driver, "actual locked coverage GPU");
    renderer.set_clear_color(Color{0, 0, 0, 0});

    constexpr float scale = 1.5F;
    QuadInstanceStore quads;
    RawScene f(renderer, *platform.state, scale);
    for (const float y : {9.25F, 50.25F}) {
        const QuadInstance quad{.bounds = {18.25F / scale, y / scale, 31 / scale, 27 / scale},
                                .color = {1, 0, 0, 1},
                                .corner_radius = 7 / scale};
        (void)quads.append(std::span{&quad, 1});
        (void)f.effects.add(make_shadow_effect({{55.5F / scale, (y - 3) / scale, 28 / scale, 27 / scale}, 7 / scale},
                                               {ShadowKind::outer, {2 / scale, 3 / scale}, 0, 0, Color{0, 0, 1}}));
    }
    for (const unsigned i : {0U, 1U}) {
        f.order.append_command({SceneDrawKind::quad, i, 1});
        f.order.append_command({SceneDrawKind::rounded_effect, i, 1});
    }
    auto before = renderer.counters().locked_coverage_draws;
    const auto baseline = f.read(&quads);
    require(renderer.counters().locked_coverage_draws - before == 4, "ordinary frame must draw all four locked masks");
    pixel(baseline, 70, 7, {0, 0, 0, 0}, 0);
    pixel(baseline, 70, 12, {0, 0, 255, 255}, 0);

    auto p = std::make_shared<SceneCompositionProgram>();
    p->scene_revision = f.order.revision();
    p->requests.push_back({.owner = {1, 1},
                           .hard_clip = {12 / scale, 43 / scale, 82 / scale, 41 / scale},
                           .activation = .65F,
                           .opacity_group = true});
    p->operations = {{SceneCompositionOpKind::DrawRange, 0, 2, 0},
                     {SceneCompositionOpKind::BeginMaskedGroup, 0, 0, 0},
                     {SceneCompositionOpKind::DrawRange, 2, 2, 0},
                     {SceneCompositionOpKind::EndMaskedGroup, 0, 0, 0}};
    f.order.set_composition(std::move(p));
    before = renderer.counters().locked_coverage_draws;
    const auto composed = f.read(&quads);
    require(composed.evidence.source_bgra == baseline.evidence.source_bgra,
            "composition export must use the same presentation storage as an ordinary frame");
    require(renderer.counters().locked_coverage_draws - before == 4,
            "root and cropped passes must both draw their locked masks");
    for (unsigned y = 0; y < baseline.height; ++y) {
        for (unsigned x = 0; x < baseline.width; ++x) {
            const auto offset = std::size_t(y) * baseline.row_pitch + x * 4;
            std::array<int, 4> rgba{};
            for (std::size_t channel = 0; channel < rgba.size(); ++channel) {
                const int code = std::to_integer<unsigned char>(baseline.pixels[offset + channel]);
                rgba[channel] = y < 43 ? code : int(std::lround(code * .65));
            }
            pixel(composed, x, y, rgba, y < 43 ? 0 : 1);
        }
    }
    {
        RawScene shadow(renderer, *platform.state, scale);
        renderer.set_clear_color(Color{1, 1, 1, 1});
        (void)shadow.effects.add(make_shadow_effect({{0, 0, 60 / scale, 36 / scale}, 6 / scale},
                                                    {ShadowKind::outer, {0, 3 / scale}, 0, 0, Color{0, 0, 0, .02F}}));
        shadow.order.append_command({SceneDrawKind::rounded_effect, 0, 1});
        const auto frame = shadow.read();
        pixel(frame, 0, 34, {252, 252, 252, 255}, 0);
        pixel(frame, 0, 35, {254, 254, 254, 255}, 0);
        pixel(frame, 16, 38, {250, 250, 250, 255}, 0);
        pixel(frame, 16, 39, {255, 255, 255, 255}, 0);
    }
    for (const bool srgb : {true, false}) {
        RawScene text(renderer, *platform.state);
        const auto transfer =
            srgb ? font::GlyphCoverageTransfer::text_contrast_srgb : font::GlyphCoverageTransfer::text_contrast_gamma12;
        const font::GlyphBitmap bitmap{
            .coverage = {198, 246, 255}, .width = 3, .height = 1, .row_stride = 3, .coverage_transfer = transfer};
        const auto atlas = text.atlas.insert({{0, 1}, 1, 21}, bitmap);
        require(bool(atlas), "locked black A8 bitmap");
        const auto& entry = *atlas.entry;
        const GlyphInstance glyph{
            .position_size = {20, 20, float(entry.padded_rect.width), float(entry.padded_rect.height)},
            .uv_rect = {entry.uv.left, entry.uv.top, entry.uv.right, entry.uv.bottom},
            .clip_bounds = {0, 0, 128, 96},
            .color = {0, 0, 0, .88F},
            .coverage_transfer = entry.coverage_transfer,
        };
        const auto instance = text.glyphs.append(std::span{&glyph, 1});
        text.order.append_glyph(GlyphDrawRange{entry.page, instance});
        const auto frame = text.read();
        pixel(frame, 20, 21, {255, 255, 255, 255}, 0);
        pixel(frame, 21, 21, {87, 87, 87, 255}, 0);
        const int middle = srgb ? 35 : 43;
        pixel(frame, 22, 21, {middle, middle, middle, 255}, 0);
        pixel(frame, 23, 21, {31, 31, 31, 255}, 0);
    }
    // For self coverage the rounded group still owns the outer mask once.
    masks(renderer, *platform.state);
}

void locked_shadow_uses_the_same_raster_at_visible_extents(const std::string& driver) {
    PlatformConfig config;
    config.title = "RynUI hidden wide shadow readback";
    config.width = 800;
    config.height = 360;
    config.hidden = true;
    config.high_pixel_density = false;
    auto platform = PlatformState::create(config);
    require(bool(platform), "hidden wide shadow platform");
    SdlSceneRenderer renderer(*platform.state, default_sdl_gpu_debug, true);
    require(renderer.locked_coverage() && std::string(renderer.gpu_driver()) == driver, "actual wide shadow GPU");
    renderer.set_clear_color(Color{1, 1, 1, 1});

    constexpr float scale = 1.5F;
    const auto read = [&](float width, std::optional<EffectClip> clip = {}) {
        RawScene scene(renderer, *platform.state, scale);
        (void)scene.effects.add(make_exterior_shadow_effect({{132 / scale, 120 / scale, width, 80}, 8},
                                                            {ShadowKind::outer, {0, 9}, 28, 8, Color{0, 0, 0, .18F}},
                                                            {}, clip, true, RoundedShadowFilter::device_box));
        scene.order.append_command({SceneDrawKind::rounded_effect, 0, 1});
        const auto before = renderer.counters().locked_coverage_draws;
        auto frame = scene.read();
        require(renderer.counters().locked_coverage_draws - before == 1,
                "wide visible shadow switched away from locked coverage");
        return frame;
    };
    const auto narrow = read(210);
    const auto wide = read(340);
    const auto clip = read(340, EffectClip{1, {92.5F / scale, 112.5F / scale, 49.F / scale, 36.F / scale}});
    bool visible_shadow = false;
    for (unsigned y = 100; y < 164; ++y) {
        for (unsigned x = 78; x < 156; ++x) {
            const auto at = std::size_t(y) * narrow.row_pitch + x * 4;
            std::array<int, 4> rgba{};
            for (std::size_t channel = 0; channel < rgba.size(); ++channel) {
                rgba[channel] = std::to_integer<unsigned char>(narrow.pixels[at + channel]);
            }
            pixel(wide, x, y, rgba, 0);
            if (92 <= x && x < 141 && 112 <= y && y < 148) {
                visible_shadow |= rgba[0] < 255;
                pixel(clip, x, y, rgba, 0);
            } else {
                pixel(clip, x, y, {255, 255, 255, 255}, 0);
            }
        }
    }
    require(visible_shadow, "wide shadow control has no ink in the clipped aperture");

    RawScene group(renderer, *platform.state, scale);
    const LogicalRoundedRect caster{{132 / scale, 120 / scale, 340, 80}, 8};
    const auto add = [&](const ShadowLayer& layer) {
        return group.effects.add(
            make_exterior_shadow_effect(caster, layer, {}, {}, true, RoundedShadowFilter::device_box));
    };
    (void)add({ShadowKind::outer, {0, 9}, 28, 8, Color{0, 0, 0, .05F}});
    const auto middle = add({ShadowKind::outer, {0, 3}, 6, -4, Color{0, 0, 0, .12F}});
    (void)add({ShadowKind::outer, {0, 6}, 16, 0, Color{0, 0, 0, .08F}});
    group.order.append_command({SceneDrawKind::rounded_effect, 0, 3});
    const auto group_read = [&](std::uint64_t expected_draws) {
        const auto before = renderer.counters().locked_coverage_draws;
        auto frame = group.read();
        const auto draws = renderer.counters().locked_coverage_draws - before;
        require(draws == expected_draws, "ordered shadow group selected " + std::to_string(draws) +
                                             " coverage draws, expected " + std::to_string(expected_draws));
        return frame;
    };
    const auto initial = group_read(1);
    const auto original = group.effects.at(middle).material;
    auto stronger = original;
    stronger.opacity = .5F;
    require(group.effects.update_material(middle, stronger), "shadow group partial upload");
    require(group_read(1).pixels != initial.pixels, "shadow group ignored a changed source");
    require(group.effects.update_material(middle, original), "shadow group material restore");
    require(group_read(1).pixels == initial.pixels, "shadow group did not restore its original readback");

    auto colored = original;
    colored.color = Color{1, 0, 0, .12F};
    require(group.effects.update_material(middle, colored), "different shadow color");
    require(group_read(3).pixels != initial.pixels, "different colors used a single shadow mask");
    require(group.effects.update_material(middle, original), "restore compatible shadow color");
    group.order.clear();
    for (std::uint32_t index = 0; index < 3; ++index) {
        group.order.append_command({SceneDrawKind::rounded_effect, index, 1});
        group.order.barrier();
    }
    require(group_read(3).pixels != initial.pixels, "draw barriers did not preserve separate shadow rounding");

    group.order.clear();
    group.order.append_command({SceneDrawKind::rounded_effect, 0, 2});
    group.order.barrier();
    group.order.append_command({SceneDrawKind::rounded_effect, 0, 3});
    const auto reused = group_read(2);
    require(reused.pixels != initial.pixels, "overlapping draw ranges did not apply both shadows");
    group.order.clear();
    group.order.append_command({SceneDrawKind::rounded_effect, 0, 3});
    group.order.barrier();
    group.order.append_command({SceneDrawKind::rounded_effect, 0, 2});
    require(group_read(2).pixels == reused.pixels, "shared instances used a stale mask for another draw range");

    const runtime::Rect marker{728 / scale, 12 / scale, 32 / scale, 32 / scale};
    const runtime::Rect masked{728 / scale, 80 / scale, 32 / scale, 32 / scale};
    (void)group.effects.add(make_shadow_effect({marker, 0}, {ShadowKind::outer, {}, 0, 0, Color{0, 1, 0}}));
    (void)group.effects.add(make_shadow_effect({masked, 0}, {ShadowKind::outer, {}, 0, 0, Color{0, 0, 1}}));
    group.order.clear();
    group.order.append_command({SceneDrawKind::rounded_effect, 0, 3});
    group.order.barrier();
    group.order.append_command({SceneDrawKind::rounded_effect, 3, 1});
    group.order.barrier();
    group.order.append_command({SceneDrawKind::rounded_effect, 4, 1});
    auto program = std::make_shared<SceneCompositionProgram>();
    program->scene_revision = group.order.revision();
    const runtime::Rect viewport{0, 0, float(group.metrics.pixel_width) / scale,
                                 float(group.metrics.pixel_height) / scale};
    program->requests = {{{1, 1}, {masked, 8 / scale}, viewport}};
    program->operations = {{SceneCompositionOpKind::DrawRange, 0, 2},
                           {SceneCompositionOpKind::BeginMaskedGroup, 0, 0, 0},
                           {SceneCompositionOpKind::DrawRange, 2, 1},
                           {SceneCompositionOpKind::EndMaskedGroup, 0, 0, 0}};
    group.order.set_composition(program);
    const auto composed = group_read(1);
    for (unsigned y = 0; y < composed.height; ++y) {
        const auto at = std::size_t(y) * composed.row_pitch;
        require(std::ranges::equal(std::span{initial.pixels}.subspan(at, 728 * 4),
                                   std::span{composed.pixels}.subspan(at, 728 * 4)),
                "unrelated masked group changed the root shadow pixels");
    }
    pixel(composed, 744, 28, {0, 255, 0, 255}, 0);
    pixel(composed, 744, 96, {0, 0, 255, 255}, 0);
    pixel(composed, 728, 80, {255, 255, 255, 255}, 0);
}
#endif

void real_card(SdlSceneRenderer& renderer, float scale) {
    ryn_test::input_component::Fixture f;
    f.font_scale = scale;
    f.services.set_display_scale(scale);
    std::array<std::byte, 16> bytes;
    bytes.fill(std::byte{255});
    const auto pixels = ImagePixels::copy(2, 2, 8, bytes);
    Signal<bool> clip{true};
    int runs = 0;
    f.services.mount(Content{[&] {
        Card(CardProps{}.clipContent(clip).layout(LayoutStyle{}.width(dp(100)).height(dp(80))), CardContent{[&] {
                 ++runs;
                 Input(InputProps{}.defaultValue(u8"Glyph atlas and caret"));
                 Image(ImageProps{}.source(ImageSource{pixels}).layout(LayoutStyle{}.width(dp(24)).height(dp(24))));
             }});
    }});
    const auto card = f.services.card().mounted().front();
    ThemeConfig theme;
    theme.card.tokens.background = Color{1, 1, 1, 1};
    theme.card.tokens.border = Color{0, 0, 1, 1};
    f.services.components().theme_scope(card)->update(theme);
    f.synchronize(128 / scale, {0, 0, 128 / scale, 96 / scale});
    const auto editor = f.inputs.mounted_inputs().front().editor;
    SceneResources resources(renderer);
    for (const bool value : {true, false, true}) {
        clip.set(value);
        f.synchronize(128 / scale, {0, 0, 128 / scale, 96 / scale});
        const auto& order = f.services.scene_composer().ordered_scene();
        require(resources.synchronize({&f.services.surfaces().instances(),
                                       f.scene.atlas(),
                                       f.scene.glyph_scene().instances(),
                                       &f.services.rounded_effects(),
                                       {128, 96, scale},
                                       &f.services.images(),
                                       &order}),
                "real Card upload");
        require(renderer.attach_scene(resources.attach(order)), "real Card attach");
        SceneRgbaReadback frame;
        require(renderer.read_frame_rgba(frame), renderer.last_error());
        require(runs == 1 && f.inputs.mounted_inputs().front().editor == editor, "real Card toggle remounted content");
        if (value) {
            const auto bounds = f.nodes.require(f.services.components().root(card)).bounds;
            const auto center = static_cast<unsigned>((bounds.x + bounds.width / 2) * scale);
            // The straight top edge is independent of the rounded SDF. White
            // background plus a blue 1dp inset border must retain its width.
            for (unsigned y = 0; y < static_cast<unsigned>(std::ceil(2 * scale)); ++y) {
                const double depth = y + .5 - double(bounds.y) * scale;
                const double t = std::clamp(depth - scale + .5, 0.0, 1.0);
                const int white = quantize(t * t * (3 - 2 * t));
                pixel(frame, center, y, {white, white, 255, 255}, 2);
            }
        }
    }
}
namespace reference = ryn_test::composition_reference;

reference::Image from_readback(const SceneRgbaReadback& frame) {
    reference::Image result(std::size_t(frame.width) * frame.height);
    for (unsigned y = 0; y < frame.height; ++y) {
        for (unsigned x = 0; x < frame.width; ++x) {
            for (unsigned c = 0; c < 4; ++c) {
                result[std::size_t(y) * frame.width + x][c] =
                    std::to_integer<unsigned char>(frame.pixels[std::size_t(y) * frame.row_pitch + x * 4 + c]) / 255.0;
            }
        }
    }
    return result;
}

void compare(const SceneRgbaReadback& frame, const reference::Image& expected, int tolerance = 3) {
    // At <=513 taps, coefficient/FP32 accumulation error is <0.01 byte.
    // A rounding-boundary flip can cost one byte per Gaussian pass and one
    // replacement write. Three is the fixed format-derived bound.
    for (unsigned y = 0; y < frame.height; ++y) {
        for (unsigned x = 0; x < frame.width; ++x) {
            std::array<int, 4> p;
            for (unsigned c = 0; c < 4; ++c) {
                p[c] = quantize(expected[std::size_t(y) * frame.width + x][c]);
            }
            pixel(frame, x, y, p, tolerance);
        }
    }
}

reference::Image apply_filter(const reference::Image& input, unsigned width, unsigned height,
                              const SceneCompositionRequest& request, float scale) {
    if (request.activation == 0) {
        return input;
    }
    auto filtered = reference::gaussian(input, width, height, double(request.sigma) * scale);
    const auto t = request.tint;
    const reference::Pixel tint{double(t.red) * t.alpha, double(t.green) * t.alpha, double(t.blue) * t.alpha, t.alpha};
    reference::Image result = input;
    for (unsigned y = 0; y < height; ++y) {
        for (unsigned x = 0; x < width; ++x) {
            const double px = x + .5;
            const double py = y + .5;
            const auto h = request.hard_clip;
            if (px < double(h.x) * scale || py < double(h.y) * scale || px >= (double(h.x) + h.width) * scale ||
                py >= (double(h.y) + h.height) * scale) {
                continue;
            }
            const double m = coverage(px, py, request.shape, scale) * request.activation;
            result[std::size_t(y) * width + x] = reference::replacement(input[std::size_t(y) * width + x],
                                                                        filtered[std::size_t(y) * width + x], tint, m);
        }
    }
    return result;
}

void nested_masks_and_shadows(SdlSceneRenderer& renderer, PlatformState& platform) {
    renderer.set_clear_color(Color{0, 0, 0, 0});
    RawScene f(renderer, platform);
    const runtime::Rect full{0, 0, float(f.metrics.pixel_width), float(f.metrics.pixel_height)};
    const runtime::RoundedContentClip outer{{12.25F, 10.5F, 70, 58}, 14};
    const runtime::RoundedContentClip inner{{14.5F, 8.75F, 65, 62}, 15};
    (void)f.effects.add(make_shadow_effect({full, 0}, {ShadowKind::outer, {}, 0, 0, Color{1, 0, 0, .5F}}));
    f.order.append_command({SceneDrawKind::rounded_effect, 0, 1});
    auto p = std::make_shared<SceneCompositionProgram>();
    p->scene_revision = f.order.revision();
    p->requests = {{{1, 1}, outer, full}, {{2, 1}, inner, full}};
    p->operations = {{SceneCompositionOpKind::BeginMaskedGroup, 0, 0, 0},
                     {SceneCompositionOpKind::BeginMaskedGroup, 0, 0, 1},
                     {SceneCompositionOpKind::DrawRange, 0, 1},
                     {SceneCompositionOpKind::EndMaskedGroup, 0, 0, 1},
                     {SceneCompositionOpKind::EndMaskedGroup, 0, 0, 0}};
    f.order.set_composition(p);
    const auto frame = f.read();
    for (unsigned y = 0; y < frame.height; ++y) {
        for (unsigned x = 0; x < frame.width; ++x) {
            const double child = reference::quantized((128.0 / 255) * coverage(x + .5, y + .5, inner, 1));
            const int a = quantize(child * coverage(x + .5, y + .5, outer, 1));
            pixel(frame, x, y, {a, 0, 0, a}, 2);
        }
    }
    RawScene shadows(renderer, platform);
    (void)shadows.effects.add(
        make_shadow_effect({outer.bounds, outer.radius}, {ShadowKind::outer, {}, 8, 0, Color{0, 0, 1, .7F}}));
    (void)shadows.effects.add(
        make_shadow_effect({{8, 20, 24, 24}, 4}, {ShadowKind::outer, {}, 6, 0, Color{0, 1, 0, .7F}}));
    shadows.order.append_command({SceneDrawKind::rounded_effect, 0, 1});
    shadows.order.barrier();
    shadows.order.append_command({SceneDrawKind::rounded_effect, 1, 1});
    p = std::make_shared<SceneCompositionProgram>();
    p->scene_revision = shadows.order.revision();
    p->requests = {{{3, 1}, outer, full}};
    p->operations = {{SceneCompositionOpKind::DrawRange, 0, 1},
                     {SceneCompositionOpKind::BeginMaskedGroup, 0, 0, 0},
                     {SceneCompositionOpKind::DrawRange, 1, 1},
                     {SceneCompositionOpKind::EndMaskedGroup, 0, 0, 0}};
    shadows.order.set_composition(p);
    const auto image = shadows.read();
    const auto outside = std::size_t(30) * image.row_pitch + 10 * 4;
    require(std::to_integer<unsigned char>(image.pixels[outside + 2]) > 0 && image.pixels[outside + 1] == std::byte{0},
            "own outer shadow disappeared or child shadow escaped rounded mask");
    const auto inside = std::size_t(30) * image.row_pitch + 22 * 4;
    require(std::to_integer<unsigned char>(image.pixels[inside + 1]) > 0, "real child shadow missing inside mask");
}

void backdrop_numerics(SdlSceneRenderer& renderer, PlatformState& platform) {
    renderer.set_clear_color(Color{0, 0, 0, 0});
    for (unsigned pattern = 0; pattern < 4; ++pattern) {
        for (const float scale : {.75F, 1.25F, 2.0F}) {
            RawScene f(renderer, platform, scale);
            const auto w = f.metrics.pixel_width;
            const auto h = f.metrics.pixel_height;
            std::vector<std::byte> bytes(std::size_t(w) * h * 4);
            reference::Image initial(std::size_t(w) * h);
            const auto generate = [&](bool updated) {
                for (unsigned y = 0; y < h; ++y) {
                    for (unsigned x = 0; x < w; ++x) {
                        const bool high = ((x + y + unsigned(updated)) % 2) == 0;
                        std::array<unsigned, 4> value{255, 64, 128, 128};
                        if (pattern == 1) {
                            value = {high ? 255U : 0U, high ? 0U : 255U, 64, 255};
                        }
                        if (pattern == 2) {
                            value = {x == w / 2 && y == h / 2 ? 255U : 0U, 0, 0, 255};
                        }
                        if (pattern == 3) {
                            value = {x % 4 == 0 ? 255U : 0U, x % 4 == 1 ? 255U : 0U, x % 4 == 2 ? 255U : 0U, 128};
                        }
                        if (updated && pattern != 1) {
                            value[1] = 255 - value[1];
                        }
                        auto& expected = initial[std::size_t(y) * w + x];
                        for (unsigned c = 0; c < 4; ++c) {
                            bytes[(std::size_t(y) * w + x) * 4 + c] = std::byte(value[c]);
                            expected[c] =
                                c == 3 ? value[c] / 255.0 : reference::quantized(value[c] / 255.0 * (value[3] / 255.0));
                        }
                    }
                }
            };
            generate(false);
            ImageInstance image{ImagePixels::copy(w, h, w * 4, bytes),
                                {0, 0, float(w) / scale, float(h) / scale},
                                {0, 0, float(w) / scale, float(h) / scale},
                                {}};
            const auto id = f.images.create(image);
            f.order.append_command({SceneDrawKind::image, id.index, 1, id.generation});
            const auto baseline = f.read();
            compare(baseline, initial, 1);
            for (const float sigma : {0.0F, 1.75F, 4.0F}) {
                for (const float activation : {0.0F, 1.0F}) {
                    auto p = std::make_shared<SceneCompositionProgram>();
                    p->scene_revision = f.order.revision();
                    // Partial rounded output exercises source halo, hard output clip and clamp-to-window independently.
                    SceneCompositionRequest request{
                        {7, 1},
                        {{5.25F / scale, 3.5F / scale, float(w - 12) / scale, float(h - 9) / scale}, 7.25F / scale},
                        {0, 0, float(w) / scale, float(h) / scale},
                        true,
                        sigma,
                        {0, 0, 0, 0},
                        activation};
                    if (pattern == 0) {
                        request.shape = {{0, 0, float(w) / scale, float(h) / scale}, 0};
                    }
                    p->requests = {request};
                    p->operations = {{SceneCompositionOpKind::DrawRange, 0, 1},
                                     {SceneCompositionOpKind::Backdrop, 0, 0, 0}};
                    f.order.set_composition(p);
                    const auto frame = f.read();
                    compare(frame, apply_filter(initial, w, h, request, scale));
                    if (sigma == 0 || activation == 0) {
                        require(frame.pixels == baseline.pixels, "sigma0/m0 must be exact identity");
                    }
                    if (pattern == 0) {
                        pixel(frame, w / 2, h / 2, {128, 32, 64, 128}, 1);
                    } // F over B would produce alpha192.
                }
            }
            generate(true);
            image.pixels = ImagePixels::copy(w, h, w * 4, bytes);
            require(f.images.update(id, image), "late/background Image revision");
            auto p = std::make_shared<SceneCompositionProgram>(*f.order.composition());
            p->requests[0].tint = {.2F, .4F, .7F, .25F};
            p->requests[0].activation = .65F;
            f.order.set_composition(p);
            compare(f.read(), apply_filter(initial, w, h, p->requests[0], scale));
        }
    }
}

void multiple_prefixes(SdlSceneRenderer& renderer, PlatformState& platform) {
    RawScene f(renderer, platform);
    const auto w = f.metrics.pixel_width;
    const auto h = f.metrics.pixel_height;
    std::vector<std::byte> bytes(std::size_t(w) * h * 4);
    reference::Image initial(std::size_t(w) * h);
    for (unsigned y = 0; y < h; ++y) {
        for (unsigned x = 0; x < w; ++x) {
            const unsigned c = (x + y) % 2 ? 255 : 0;
            for (unsigned k = 0; k < 4; ++k) {
                const unsigned v = k == 3 ? 128 : c;
                bytes[(std::size_t(y) * w + x) * 4 + k] = std::byte(v);
                initial[std::size_t(y) * w + x][k] =
                    k == 3 ? 128.0 / 255 : reference::quantized(c / 255.0 * (128.0 / 255));
            }
        }
    }
    const auto image = f.images.create(
        {ImagePixels::copy(w, h, w * 4, bytes), {0, 0, float(w), float(h)}, {0, 0, float(w), float(h)}, {}});
    (void)f.effects.add(make_shadow_effect({{30, 16, 1, 40}, 0}, {ShadowKind::outer, {}, 0, 0, Color{0, 1, 0}}));
    (void)f.effects.add(make_shadow_effect({{44, 12, 1, 48}, 0}, {ShadowKind::outer, {}, 0, 0, Color{1, 0, 0}}));
    f.order.append_command({SceneDrawKind::image, image.index, 1, image.generation});
    f.order.append_command({SceneDrawKind::rounded_effect, 0, 1});
    f.order.barrier();
    f.order.append_command({SceneDrawKind::rounded_effect, 1, 1});
    auto p = std::make_shared<SceneCompositionProgram>();
    p->scene_revision = f.order.revision();
    const runtime::Rect full{0, 0, float(w), float(h)};
    p->requests = {{{1, 1}, {full, 0}, full, true, 2, {0, 0, 0, .15F}, 1},
                   {{2, 1}, {full, 0}, full, true, 1, {0, 0, 0, 0}, 1}};
    p->operations = {{SceneCompositionOpKind::DrawRange, 0, 1},
                     {SceneCompositionOpKind::Backdrop, 0, 0, 0},
                     {SceneCompositionOpKind::DrawRange, 1, 1},
                     {SceneCompositionOpKind::Backdrop, 0, 0, 1},
                     {SceneCompositionOpKind::DrawRange, 2, 1}};
    f.order.set_composition(p);
    auto expected = apply_filter(initial, w, h, p->requests[0], 1);
    for (unsigned y = 16; y < 56; ++y) {
        expected[std::size_t(y) * w + 30] = {0, 1, 0, 1};
    }
    expected = apply_filter(expected, w, h, p->requests[1], 1);
    for (unsigned y = 12; y < 60; ++y) {
        expected[std::size_t(y) * w + 44] = {1, 0, 0, 1};
    }
    const auto frame = f.read();
    compare(frame, expected);
    pixel(frame, 44, 30, {255, 0, 0, 255}, 0); // This dialog and higher layers were never in either prefix.
}

void service_readback(SdlSceneRenderer& renderer) {
    ryn_test::input_component::Fixture f;
    AppRef app;
    f.services.mount(Content{[&] {
        App(AppProps{}.ref(app), AppContent{[] { Input(InputProps{}.defaultValue(u8"Real background glyph atlas")); }});
    }});
    const auto root = f.services.components().root_components().front();
    ThemeConfig theme;
    theme.modal.tokens.mask = Color{0, 0, 0, 0};
    theme.modal.tokens.shadow = ShadowList{};
    f.services.components().theme_scope(root)->update(theme);
    const auto sync = [&] {
        require(f.services.layout_and_synchronize({128, 96}, {0, 0, 128, 96}), "service native layout");
    };
    SceneResources resources(renderer);
    const auto read = [&] {
        sync();
        const auto& scene = f.services.scene_composer().ordered_scene();
        require(resources.synchronize({&f.services.surfaces().instances(),
                                       f.scene.atlas(),
                                       f.scene.glyph_scene().instances(),
                                       &f.services.rounded_effects(),
                                       {128, 96, 1},
                                       &f.services.images(),
                                       &scene}),
                "service native upload");
        require(renderer.attach_scene(resources.attach(scene)), "service native attach");
        SceneRgbaReadback frame;
        require(renderer.read_frame_rgba(frame), renderer.last_error());
        return frame;
    };
    const auto baseline = read();
    const auto handle =
        app.modal().confirm(ModalProps{}.mask(ModalMask{true, true, true}).centered(true).width(64).title(u8"Sharp"),
                            ModalContent{[] { Text(u8"Dialog"); }});
    const auto frame = read();
    const auto modal = f.services.modal().mounted().back();
    const auto bounds = f.services.modal().snapshot(modal).bounds;
    const auto expected = reference::gaussian(from_readback(baseline), 128, 96, 4);
    unsigned checked = 0;
    for (unsigned y = 0; y < 96; ++y) {
        for (unsigned x = 0; x < 128; ++x) {
            if (x + .5 >= bounds.x - 2 && x + .5 < bounds.x + bounds.width + 2 && y + .5 >= bounds.y - 2 &&
                y + .5 < bounds.y + bounds.height + 2) {
                continue;
            }
            std::array<int, 4> e;
            for (unsigned c = 0; c < 4; ++c) {
                e[c] = quantize(expected[std::size_t(y) * 128 + x][c]);
            }
            pixel(frame, x, y, e, 3);
            ++checked;
        }
    }
    require(checked > 100, "service native oracle did not inspect backdrop pixels");
    require(handle.destroy() && handle.closed().wait_for(std::chrono::seconds(0)) == std::future_status::ready,
            "service close waited for GPU lease");
    const auto restored = read();
    require(restored.pixels == baseline.pixels, "service cleanup left backdrop contents/request");
}

void modal_presentation_readback(const char* driver) {
    PlatformConfig config;
    config.title = "RynUI hidden Modal presentation";
    config.width = 720;
    config.height = 600;
    config.hidden = true;
    config.high_pixel_density = false;
    auto platform = PlatformState::create(config);
    require(bool(platform), "Modal native platform");
    SdlSceneRenderer renderer(*platform.state);
    require(std::string(renderer.gpu_driver()) == driver, "Modal native GPU driver");
    ryn_test::input_component::Fixture f;
    f.services.set_motion_preference(animation::MotionPreference::normal);
    Signal<bool> open{false};
    InputRef input;
    f.services.mount(Content{[&] {
        Modal(ModalProps{}
                  .open(open)
                  .title(u8"Move retained dialog")
                  .width(300)
                  .animated()
                  .lazy()
                  .destroyOnHidden()
                  .draggable()
                  .resizable()
                  .mask(ModalMask{true, true, true}),
              ModalContent{[&] { Input(InputProps{}.ref(input).defaultValue(u8"Retained editor")); }});
    }});
    const auto root = f.services.components().root_components().front();
    ThemeConfig theme;
    theme.modal.tokens.background = Color{0, 0, 1, 1};
    theme.modal.tokens.header_background = Color{0, 0, 1, 1};
    theme.modal.tokens.footer_background = Color{0, 0, 1, 1};
    theme.modal.tokens.mask = Color{0, 0, 0, 0};
    theme.modal.tokens.shadow = ShadowList{};
    f.services.components().theme_scope(root)->update(theme);
    SceneResources resources(renderer);
    const auto read = [&](std::int64_t time) {
        (void)f.services.tick_animations(animation::AnimationTime::microseconds(time));
        for (int i = 0; i < 2; ++i) {
            require(f.services.layout_and_synchronize({720, 600}, {0, 0, 720, 600}), "Modal native layout");
        }
        const auto& scene = f.services.scene_composer().ordered_scene();
        require(resources.synchronize({&f.services.surfaces().instances(),
                                       f.scene.atlas(),
                                       f.scene.glyph_scene().instances(),
                                       &f.services.rounded_effects(),
                                       {720, 600, 1},
                                       &f.services.images(),
                                       &scene}),
                "Modal native upload");
        require(renderer.attach_scene(resources.attach(scene)), "Modal native attach");
        SceneRgbaReadback frame;
        require(renderer.read_frame_rgba(frame), renderer.last_error());
        return frame;
    };
    const auto baseline = read(0);
    open.set(true);
    (void)read(0);
    const auto middle = read(150000);
    const auto id = f.services.modal().mounted().front();
    auto snapshot = f.services.modal().snapshot(id);
    require(snapshot.transitioning && snapshot.progress > 0 && snapshot.progress < 1 && input.bound(),
            "Modal native entry did not retain finite presentation");
    const auto bx = static_cast<unsigned>(snapshot.bounds.x + 12);
    const auto by = static_cast<unsigned>(snapshot.bounds.y + snapshot.bounds.height / 2);
    const auto baseline_offset = std::size_t(by) * baseline.row_pitch + bx * 4;
    std::array<int, 4> midpoint;
    for (unsigned channel = 0; channel < 4; ++channel) {
        const auto background = std::to_integer<unsigned char>(baseline.pixels[baseline_offset + channel]);
        midpoint[channel] = static_cast<int>(
            std::lround((channel >= 2 ? 255 : 0) * snapshot.progress + background * (1 - snapshot.progress)));
    }
    pixel(middle, bx, by, midpoint, 2);
    const auto settled = read(300000);
    snapshot = f.services.modal().snapshot(id);
    pixel(settled, static_cast<unsigned>(snapshot.bounds.x + 12),
          static_cast<unsigned>(snapshot.bounds.y + snapshot.bounds.height / 2), {0, 0, 255, 255}, 1);
    const auto node_bounds = [&](runtime::ComponentId component) {
        const auto& node = f.nodes.require(f.services.components().root(component));
        return runtime::Rect{node.bounds.x + node.translation.x, node.bounds.y + node.translation.y, node.bounds.width,
                             node.bounds.height};
    };
    const auto pointer = [&](input::PointerAction action, float x, float y) {
        f.services.pointer().dispatch(
            {input::PointerIdentity::mouse(), action,
             action == input::PointerAction::move ? input::PointerButton::none : input::PointerButton::primary, x, y});
    };
    const auto original = snapshot.bounds;
    const auto title = node_bounds(snapshot.title);
    pointer(input::PointerAction::down, title.x + 8, title.y + 8);
    pointer(input::PointerAction::move, title.x + 58, title.y + 33);
    pointer(input::PointerAction::up, title.x + 58, title.y + 33);
    const auto moved = read(300000);
    snapshot = f.services.modal().snapshot(id);
    require(std::abs(snapshot.bounds.x - original.x - 50) < .02F &&
                std::abs(snapshot.bounds.y - original.y - 25) < .02F,
            "Modal native title drag failed");
    pixel(moved, static_cast<unsigned>(snapshot.bounds.x + 12),
          static_cast<unsigned>(snapshot.bounds.y + snapshot.bounds.height / 2), {0, 0, 255, 255}, 1);
    const auto before_resize = snapshot.bounds;
    const auto grip = node_bounds(snapshot.resize_handle);
    pointer(input::PointerAction::down, grip.x + grip.width / 2, grip.y + grip.height / 2);
    pointer(input::PointerAction::move, grip.x + grip.width / 2 + 40, grip.y + grip.height / 2 + 24);
    pointer(input::PointerAction::up, grip.x + grip.width / 2 + 40, grip.y + grip.height / 2 + 24);
    (void)read(300000);
    snapshot = f.services.modal().snapshot(id);
    require(std::abs(snapshot.bounds.width - before_resize.width - 40) < .02F &&
                std::abs(snapshot.bounds.height - before_resize.height - 24) < .02F && input.bound(),
            "Modal native corner resize failed");
    open.set(false);
    (void)read(450000);
    require(input.bound() && f.services.modal().snapshot(id).paint_visible,
            "Modal native exit destroyed content before completion");
    const auto hidden = read(600000);
    require(!input.bound() && hidden.pixels == baseline.pixels && !f.services.modal().next_auxiliary_deadline(),
            "Modal native completion left paint, editor or deadline");
}

void popconfirm_joint_readback(const char* driver) {
    PlatformConfig config;
    config.title = "RynUI hidden Popconfirm joint";
    config.width = 720;
    config.height = 600;
    config.hidden = true;
    config.high_pixel_density = false;
    auto platform = PlatformState::create(config);
    require(bool(platform), "Popconfirm native platform");
    SdlSceneRenderer renderer(*platform.state);
    require(std::string(renderer.gpu_driver()) == driver, "Popconfirm native GPU driver");
    renderer.set_clear_color(Color{1, 1, 1, 1});
    for (const float scale : {1.0F, 1.25F}) {
        for (const float alpha : {.5F, .85F}) {
            ryn_test::input_component::Fixture f;
            f.services.set_display_scale(scale);
            Signal<bool> open{false};
            Signal<PopconfirmPlacement> placement{PopconfirmPlacement::Top};
            const runtime::Size viewport{720 / scale, 600 / scale};
            f.services.mount(Content{[&] {
                Flex(FlexProps{}
                         .justify(FlexJustify::Center)
                         .align(FlexAlign::Center)
                         .layout(LayoutStyle{}.width(dp(viewport.width)).height(dp(viewport.height))),
                     [&] {
                         Popconfirm(PopconfirmProps{}.open(open).title(u8"Joint coverage").placement(placement),
                                    PopconfirmTrigger{[] { Button(ButtonProps{}, [] { Text(u8"Anchor"); }); }});
                     });
            }});
            ThemeConfig theme;
            theme.popconfirm.tokens.background = Color{0, 0, 1, alpha};
            theme.popconfirm.tokens.shadow = ShadowList{};
            f.services.components().theme_scope(f.services.components().root_components().front())->update(theme);
            SceneResources resources(renderer);
            const auto read = [&] {
                for (int i = 0; i < 2; ++i) {
                    require(f.services.layout_and_synchronize(viewport, {0, 0, viewport.width, viewport.height}),
                            "Popconfirm native layout");
                }
                const auto& scene = f.services.scene_composer().ordered_scene();
                require(resources.synchronize({&f.services.surfaces().instances(),
                                               f.scene.atlas(),
                                               f.scene.glyph_scene().instances(),
                                               &f.services.rounded_effects(),
                                               {720, 600, scale},
                                               &f.services.images(),
                                               &scene}),
                        "Popconfirm native upload");
                require(renderer.attach_scene(resources.attach(scene)), "Popconfirm native attach");
                SceneRgbaReadback frame;
                require(renderer.read_frame_rgba(frame), renderer.last_error());
                return frame;
            };
            const auto baseline = read();
            open.set(true);
            for (const auto side : {PopconfirmPlacement::Top, PopconfirmPlacement::Bottom, PopconfirmPlacement::Left,
                                    PopconfirmPlacement::Right}) {
                placement.set(side);
                const auto frame = read();
                const auto s = f.services.popconfirm().snapshot(f.services.popconfirm().mounted().front());
                const auto b = s.geometry.bounds;
                const auto direction = static_cast<int>(s.geometry.placement) / 3;
                const float x = direction < 2 ? b.x + s.geometry.arrow_center : direction == 2 ? b.x + b.width : b.x;
                const float y = direction >= 2 ? b.y + s.geometry.arrow_center : direction == 0 ? b.y + b.height : b.y;
                require(direction == static_cast<int>(side) / 3, "Popconfirm joint unexpectedly flipped");
                for (int dy = -1; dy <= 1; ++dy) {
                    for (int dx = -1; dx <= 1; ++dx) {
                        const auto px = static_cast<unsigned>(std::floor(x * scale) + dx);
                        const auto py = static_cast<unsigned>(std::floor(y * scale) + dy);
                        const auto offset = std::size_t(py) * baseline.row_pitch + px * 4;
                        std::array<int, 4> expected;
                        for (unsigned c = 0; c < 4; ++c) {
                            const auto bg = std::to_integer<unsigned char>(baseline.pixels[offset + c]);
                            expected[c] = static_cast<int>(std::lround((c >= 2 ? 255 : 0) * alpha + bg * (1 - alpha)));
                        }
                        pixel(frame, px, py, expected, 2);
                    }
                }
            }
            open.set(false);
            (void)read(); // Let the normal close path restore its native anchor focus.
            (void)f.services.focus().clear_focus();
            require(read().pixels == baseline.pixels, "Popconfirm joint cleanup left paint");
        }
    }
}

} // namespace

int main(int argc, char** argv) {
    try {
        no_dialogs();
        require(argc == 2, "expected actual GPU driver argument");
        PlatformConfig config;
        config.title = "RynUI hidden composition readback";
        config.width = 128;
        config.height = 96;
        config.hidden = true;
        config.high_pixel_density = false;
        auto platform = PlatformState::create(config);
        require(bool(platform), "hidden platform");
        SdlSceneRenderer renderer(*platform.state);
        require(std::string(renderer.gpu_driver()) == argv[1], "actual GPU driver differs");
        const auto flags = SDL_GetWindowFlags(static_cast<SDL_Window*>(platform.state->window()));
        require((flags & SDL_WINDOW_HIDDEN) != 0 && (flags & SDL_WINDOW_INPUT_FOCUS) == 0,
                "test window took desktop focus");
        masks(renderer, *platform.state);
        bottom_border_miters(renderer, *platform.state);
        opacity_group(renderer, *platform.state);
#if defined(RYNUI_TEST_LOCKED_SHAPE_COVERAGE)
        locked_coverage_in_composition(argv[1]);
        locked_shadow_uses_the_same_raster_at_visible_extents(argv[1]);
#endif
        for (const float scale : {.75F, 1.0F, 1.25F, 1.5F, 2.0F}) {
            real_card(renderer, scale);
        }
        nested_masks_and_shadows(renderer, *platform.state);
        backdrop_numerics(renderer, *platform.state);
        multiple_prefixes(renderer, *platform.state);
        service_readback(renderer);
        modal_presentation_readback(argv[1]);
        popconfirm_joint_readback(argv[1]);
        std::cout << "composition native RGBA passed, driver=" << renderer.gpu_driver() << '\n';
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
