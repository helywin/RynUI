#include "renderer/canvas/canvas_renderer.hpp"
#include "renderer/common/scene_resources.hpp"

#include <algorithm>
#include <array>
#include <iostream>
#include <stdexcept>

namespace {
using namespace ryn;
using namespace ryn::detail;
using namespace ryn::graphics;

void check(bool value, const char* message) {
    if (!value) {
        throw std::runtime_error(message);
    }
}

void transactionalStorage() {
    canvas::Pool pool;
    using canvas::Kind;
    auto* buffer = pool.create(Kind::quad, 8);
    std::array bytes{std::byte{4}, std::byte{5}, std::byte{6}};
    auto& stored = pool.get(Kind::quad, buffer).bytes;
    const auto original = pool.get(Kind::quad, buffer).revision;
    check(!pool.write(Kind::quad, buffer, 1, bytes), "write outside transaction");
    check(pool.begin() && !pool.begin(), "re-entrant batch");
    check(!pool.write(Kind::glyph, buffer, 1, bytes) && !pool.write(Kind::quad, buffer, 7, bytes), "kind or extent");
    check(pool.write(Kind::quad, buffer, 2, bytes), "valid subrange");
    bytes.fill(std::byte{9});
    check(stored[2] == std::byte{0} && pool.commit(), "premature mutation");
    const auto published = pool.get(Kind::quad, buffer).revision;
    check(published != original, "committed content kept stale texture key");
    check(stored[1] == std::byte{0} && stored[2] == std::byte{4} && stored[4] == std::byte{6}, "source not captured");
    check(pool.begin() && pool.write(Kind::quad, buffer, 1, bytes), "cancel begin");
    pool.cancel();
    check(!pool.commit() && stored[2] == std::byte{4}, "cancel changed live bytes");
    auto* released = pool.create(Kind::quad, 8);
    check(pool.begin() && pool.write(Kind::quad, buffer, 1, bytes) && pool.write(Kind::quad, released, 0, bytes),
          "retirement fixture");
    pool.release(Kind::quad, released);
    check(!pool.commit() && stored[2] == std::byte{4}, "retired destination allowed partial commit");
    check(published == pool.get(Kind::quad, buffer).revision, "cancelled write invalidated texture key");
    pool.cancel();
    pool.release(Kind::quad, buffer);

    CanvasRenderer backend;
    CanvasRenderer other;
    auto* texture = backend.create_glyph_texture(4, 4);
    std::array<std::byte, 7> data{};
    const GlyphTextureUpload upload{0, {1, 1, 2, 2}, 1, 4, data};
    check(backend.begin_upload_batch() && other.begin_upload_batch(), "texture begin");
    check(!other.upload_glyph_texture(texture, upload), "foreign upload");
    other.release_glyph_texture(texture);
    check(!backend.upload_glyph_texture(texture, {0, {1, 1, 2, 2}, 2, 4, data}), "truncated source");
    check(backend.upload_glyph_texture(texture, upload), "valid pitched source");
    check(backend.finish_upload_batch(), "texture commit");
    other.cancel_upload_batch();
    backend.release_glyph_texture(texture);
    check(!backend.create_image_texture(0, 8) && !backend.create_image_texture(100000, 1), "oversized image");
}

struct Fixture final {
    explicit Fixture(canvas::Present present = nullptr) : backend(present) {}

    CanvasRenderer backend;
    GlyphAtlas atlas{{16, 16, 1}};
    GlyphInstanceStore glyphs;
    QuadInstanceStore quads;
    RoundedEffectStore effects;
    ImageStore images;
    OrderedScene scene;
    SceneResources resources{backend};
    SceneDeviceMetrics metrics{32, 24, 1};

    void quad(QuadInstance value) {
        const auto range = quads.append(std::span(&value, 1));
        scene.append_quad(range.first, range.count);
    }

    void submit() {
        check(resources.synchronize({&quads, atlas, glyphs, &effects, metrics, &images, &scene}), "scene sync");
        check(backend.attach_scene(resources.attach(scene)), "scene attachment");
        check(backend.submit_frame({}) == runtime::FrameSubmissionResult::submitted, "frame submit");
    }

    void render() {
        submit();
        check(backend.pixels().size() == metrics.pixel_width * metrics.pixel_height, "surface extent");
    }

    CanvasRenderer::Pixel pixel(std::size_t x, std::size_t y) const {
        return backend.pixels()[y * metrics.pixel_width + x];
    }

    void compareFullRender() {
        const std::vector saved(backend.pixels().begin(), backend.pixels().end());
        backend.invalidate_surface();
        render();
        check(backend.damage().width == metrics.pixel_width && backend.damage().height == metrics.pixel_height,
              "surface loss did not invalidate history");
        check(std::ranges::equal(saved, backend.pixels()), "incremental render diverged from a clean replay");
    }
};

constexpr CanvasRenderer::Pixel white{255, 255, 255, 255};
constexpr CanvasRenderer::Pixel red{255, 0, 0, 255};
constexpr CanvasRenderer::Pixel blue{0, 0, 255, 255};

void orderingAndLifetime() {
    Fixture f;
    f.quad({{2, 2, 10, 10}, {1, 0, 0, 1}});
    f.quad({{8, 6, 10, 10}, {0, 0, 1, 1}, .5F});
    f.render();
    check(f.pixel(0, 0) == white && f.pixel(4, 4) == red, "quad geometry");
    const auto overlap = f.pixel(9, 8);
    check(overlap.g == 0 && overlap.r == 127 && overlap.b == 128 && overlap.a == 255, "draw order or alpha");
    const auto old = f.resources.attach(f.scene);
    CanvasRenderer other;
    check(!other.attach_scene(old), "foreign attachment");
    const std::array next{QuadMaterial{{0, 0, 1, 1}, 1}};
    static_cast<void>(f.quads.update_material({0, 1}, next));
    f.render();
    check(!f.backend.attach_scene(old) && f.pixel(4, 4) == blue, "material revision");
    check(f.backend.damage().width < f.metrics.pixel_width, "material change repainted the viewport");
    f.compareFullRender();
    f.metrics = {48, 36, 1.5F};
    f.render();
    check(f.pixel(2, 2) == white && f.pixel(17, 5) == blue, "logical to device scaling");
    check(f.backend.damage().width == 48 && f.backend.damage().height == 36, "resize did not repaint everything");
    f.resources.retire();
    check(f.backend.submit_frame({}) == runtime::FrameSubmissionResult::failed, "retired scene submitted");
}

void localDamage() {
    Fixture f;
    // Adjacent clips split the very same background. A scissored replay must
    // preserve both the shared edge and the pixels outside the hard clips.
    for (const auto x : {4.F, 16.F}) {
        static_cast<void>(f.effects.add(make_shadow_effect(
            {{1, 1, 30, 22}, 3}, {ShadowKind::outer, {}, 0, 0, Color{1, 0, 0, 1}}, {}, EffectClip{1, {x, 2, 12, 20}})));
    }
    f.scene.append_command({SceneDrawKind::rounded_effect, 0, 2});
    f.quad({{5, 5, 5, 5}, {0, 0, 1, 1}});
    f.quad({{9, 7, 12, 4}, {1, 1, 1, 1}, .5F});
    f.render();
    check(f.pixel(3, 12) == white && f.pixel(4, 12) == red && f.pixel(15, 12) == red && f.pixel(16, 12) == red &&
              f.pixel(27, 12) == red && f.pixel(28, 12) == white,
          "hard clip span");
    f.render();
    check(!f.backend.damage().width && !f.backend.damage().height, "identical frame was dirty");
    const std::array moved{QuadGeometry{{5, 5, 5, 5}, 0, {15, 1}}};
    static_cast<void>(f.quads.update_geometry({0, 1}, moved));
    f.render();
    check(f.pixel(6, 6) == red && f.pixel(22, 8) == blue && f.backend.damage().height < 12, "move damage");
    f.compareFullRender();
    f.scene.clear();
    f.scene.append_command({SceneDrawKind::rounded_effect, 0, 2});
    f.scene.append_quad(1, 1);
    f.render();
    check(f.pixel(22, 8) == red && f.backend.damage().width < 10, "removed item left stale pixels");
    f.compareFullRender();
    f.backend.clear_color(blue);
    f.render();
    check(f.pixel(0, 0) == blue && f.backend.damage().width == 32 && f.backend.damage().height == 24, "background");
}

void texturesAndClip() {
    Fixture f;
    font::GlyphBitmap bitmap;
    bitmap.width = 2;
    bitmap.height = 2;
    bitmap.row_stride = 2;
    bitmap.coverage = {255, 0, 128, 255};
    const auto entry = f.atlas.insert({{0, 1}, 1, 14}, bitmap);
    check(bool(entry), "glyph atlas insert");
    const auto uv = entry.entry->uv;
    GlyphInstance glyph;
    // Atlas UVs include the transparent gutter. Match the extent used by GlyphScene.
    constexpr float padding = glyph_atlas_padding;
    glyph.position_size = {4 - padding, 3 - padding, 2 + 2 * padding, 2 + 2 * padding};
    glyph.color = {0, 0, 1, 1};
    glyph.clip_bounds = {4, 3, 5, 5};
    glyph.uv_rect = {uv.left, uv.top, uv.right, uv.bottom};
    const auto range = f.glyphs.append(std::span(&glyph, 1));
    f.scene.append_glyph(GlyphDrawRange{entry.entry->page, range});
    const std::array<std::uint8_t, 8> texels{255, 0, 0, 255, 0, 0, 255, 255};
    ImageInstance image;
    image.pixels = ImagePixels::copy(2, 1, 8, std::as_bytes(std::span(texels)));
    image.bounds = {10, 10, 2, 1};
    image.clip = {0, 0, 32, 24};
    image.pivot = {11, 10.5F};
    image.flip_x = true;
    const auto id = f.images.create(image);
    f.scene.append_command({SceneDrawKind::image, id.index, 1, id.generation});
    f.render();
    check(f.pixel(4, 3) == blue && f.pixel(4, 4).r == 127 && f.pixel(5, 4) == white, "glyph rows/coverage/clip");
    check(f.pixel(10, 10) == blue && f.pixel(11, 10) == red, "flipped image UV");
    image.flip_x = false;
    image.angle_degrees = 180;
    image.clip = {10, 10, 1, 1};
    check(f.images.update(id, image), "image update");
    f.render();
    check(f.pixel(10, 10) == blue && f.pixel(11, 10) == white, "image transform and hard clip");
    f.compareFullRender();
    const std::array<std::uint8_t, 8> replacement{0, 0, 255, 255, 255, 0, 0, 255};
    image.pixels = ImagePixels::copy(2, 1, 8, std::as_bytes(std::span(replacement)));
    check(f.images.update(id, image), "image pixels");
    f.render();
    check(f.pixel(10, 10) == red, "texture-only change kept previous pixels");
    f.compareFullRender();
}

void isolatedOpacity() {
    Fixture f;
    f.quad({{3, 3, 12, 10}, {1, 0, 0, 1}});
    f.quad({{7, 5, 12, 10}, {0, 0, 1, 1}});
    auto program = std::make_shared<SceneCompositionProgram>();
    program->scene_revision = f.scene.revision();
    program->requests.push_back(
        {.owner = {1, 1}, .hard_clip = {0, 0, 32, 24}, .activation = .5F, .opacity_group = true});
    using Op = SceneCompositionOpKind;
    program->operations = {{Op::BeginMaskedGroup, 0, 0, 0},
                           {Op::DrawRange, 0, static_cast<std::uint32_t>(f.scene.commands().size())},
                           {Op::EndMaskedGroup, 0, 0, 0}};
    f.scene.set_composition(program);
    f.render();
    check(f.pixel(4, 4) == CanvasRenderer::Pixel{255, 127, 127, 255}, "isolated opacity on single child");
    check(f.pixel(10, 8) == CanvasRenderer::Pixel{127, 127, 255, 255} && f.pixel(10, 8) == f.pixel(17, 8),
          "group opacity applied more than once at overlap");
    check(f.pixel(20, 15) == white, "opacity target crop leaked");
}

void groupCoverageAndPresentation() {
    using Op = SceneCompositionOpKind;
    using Batch = canvas::Operation;
    const auto populate = [](Fixture& f) {
        f.quad({{2, 2, 16, 16}, {1, 0, 0, 1}, 1, 6});
        auto program = std::make_shared<SceneCompositionProgram>();
        program->scene_revision = f.scene.revision();
        program->requests.push_back({{1, 1}, {{2, 2, 16, 16}, 6}, {0, 0, 32, 24}});
        program->operations = {{Op::BeginMaskedGroup, 0, 0, 0},
                               {Op::DrawRange, 0, 1, 0, DrawCoverageRole::GroupOwnsOuterCoverage},
                               {Op::EndMaskedGroup, 0, 0, 0}};
        f.scene.set_composition(program);
    };
    Fixture software;
    populate(software);
    software.render();
    const auto edge = software.pixel(4, 3);
    check(edge.g > 0 && edge.g < 255, "expected a partially covered corner");
    software.scene.set_composition(nullptr);
    software.render();
    check(software.pixel(4, 3) == edge, "outer coverage applied twice");

    Fixture gpu{[](const canvas::Frame& frame, SceneDeviceMetrics, canvas::Pixel, std::uint64_t) {
        check(frame.batches.size() == 3 && frame.items.size() == 2, "group frame structure");
        check(frame.batches[0].operation == Batch::begin && frame.batches[1].operation == Batch::draw &&
                  frame.batches[2].operation == Batch::end && frame.batches[0].resource == frame.batches[2].resource,
              "group target or order");
        check(frame.items[0].primitive == canvas::Primitive::quad && frame.items[0].parameter == 1 &&
                  frame.items[1].primitive == canvas::Primitive::group &&
                  frame.items[0].target == frame.items[1].data[3],
              "target origin or delegated coverage");
        return true;
    }};
    populate(gpu);
    gpu.submit();
    check(gpu.backend.pixels().empty() && !gpu.backend.damage().width, "GPU frame triggered software rasterization");
}

void maskedAndBlurred() {
    Fixture f;
    static_cast<void>(
        f.effects.add(make_shadow_effect({{2, 2, 16, 16}, 0}, {ShadowKind::outer, {}, 0, 0, Color{1, 0, 0, 1}})));
    f.scene.append_command({SceneDrawKind::rounded_effect, 0, 1});
    auto program = std::make_shared<SceneCompositionProgram>();
    program->scene_revision = f.scene.revision();
    program->requests.push_back({{1, 1}, {{2, 2, 16, 16}, 6}, {0, 0, 32, 24}});
    using Op = SceneCompositionOpKind;
    program->operations = {{Op::BeginMaskedGroup, 0, 0, 0}, {Op::DrawRange, 0, 1}, {Op::EndMaskedGroup, 0, 0, 0}};
    f.scene.set_composition(program);
    f.render();
    check(f.pixel(2, 2) == white && f.pixel(10, 10) == red && f.pixel(18, 10) == white, "rounded mask and crop");
    auto blur = std::make_shared<SceneCompositionProgram>(*program);
    blur->scene_revision = f.scene.revision();
    blur->requests.push_back({{2, 1}, {{0, 0, 32, 24}, 0}, {0, 0, 32, 24}, true, 1.5F, {0, 0, 0, 0}, 1});
    blur->operations.push_back({Op::Backdrop, 0, 0, 1});
    f.scene.set_composition(blur);
    f.render();
    const auto edge = f.pixel(18, 10);
    check(edge.r == 255 && edge.g > 128 && edge.g < 255 && edge.g == edge.b, "backdrop filter");
    check(f.pixel(30, 20) == white, "blur changed far pixels");
}
} // namespace

int main() {
    try {
        transactionalStorage();
        orderingAndLifetime();
        localDamage();
        texturesAndClip();
        isolatedOpacity();
        groupCoverageAndPresentation();
        maskedAndBlurred();
        std::cout << "Canvas renderer contracts passed\n";
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
