#include "renderer/canvas/frame.hpp"
#include "renderer/canvas/raster.hpp"

#include <algorithm>
#include <type_traits>

namespace ryn::detail::canvas {
namespace {

using V4 = std::array<float, 4>;

V4 viewport(CompositionCrop crop) {
    return {float(crop.x), float(crop.y), float(crop.width), float(crop.height)};
}

template <class T> void pack(Item& item, const T& value) {
    static_assert(std::is_trivially_copyable_v<T> && sizeof(T) <= sizeof(item.data));
    std::memcpy(item.data.data(), &value, sizeof(value));
}

Box footprint(const Item& item, SceneDeviceMetrics metrics) {
    const CompositionCrop entire{0, 0, metrics.pixel_width, metrics.pixel_height};
    const auto& a = item.data[0];
    if (item.primitive == Primitive::effect) {
        return bounds(entire, px(a[0], metrics), py(a[1], metrics), px(a[0] + a[2], metrics), py(a[1] + a[3], metrics));
    }
    if (item.primitive == Primitive::quad) {
        const auto left = px(a[0] + item.data[2][2], metrics);
        const auto top = py(a[1] + item.data[2][3], metrics);
        return bounds(entire, left - 1, top - 1, left + a[2] * metrics.pixel_width * .5F + 1,
                      top - a[3] * metrics.pixel_height * .5F + 1);
    }
    // Images and glyphs may rotate around a translated origin.
    const auto& basis = item.data[5];
    const float x = px(a[0] + item.data[4][0], metrics);
    const float y = py(a[1] + item.data[4][1], metrics);
    const float xx = a[2] * basis[0] * metrics.pixel_width * .5F;
    const float xy = -a[2] * basis[2] * metrics.pixel_height * .5F;
    const float yx = a[3] * basis[1] * metrics.pixel_width * .5F;
    const float yy = -a[3] * basis[3] * metrics.pixel_height * .5F;
    return bounds(entire, x + std::min(xx, 0.F) + std::min(yx, 0.F), y + std::min(xy, 0.F) + std::min(yy, 0.F),
                  x + std::max(xx, 0.F) + std::max(yx, 0.F), y + std::max(xy, 0.F) + std::max(yy, 0.F));
}

void include(std::vector<CompositionCrop>& regions, Box box) {
    if (box.x1 <= box.x0 || box.y1 <= box.y0) {
        return;
    }
    auto x = static_cast<std::uint32_t>(box.x0);
    auto y = static_cast<std::uint32_t>(box.y0);
    auto right = static_cast<std::uint32_t>(box.x1);
    auto bottom = static_cast<std::uint32_t>(box.y1);
    for (std::size_t i = 0; i < regions.size();) {
        const auto& r = regions[i];
        if (x > r.x + r.width || y > r.y + r.height || right < r.x || bottom < r.y) {
            ++i;
            continue;
        }
        x = std::min(x, r.x);
        y = std::min(y, r.y);
        right = std::max(right, r.x + r.width);
        bottom = std::max(bottom, r.y + r.height);
        regions.erase(regions.begin() + i);
        i = 0;
    }
    regions.push_back({x, y, right - x, bottom - y});
}
} // namespace

bool Frame::prepare(const SceneAttachment& scene, const Pool& pool) {
    using Draw = graphics::SceneDrawKind;
    using Op = graphics::SceneCompositionOpKind;
    items.clear();
    batches.clear();
    textures.clear();
    const auto metrics = scene.metrics();
    const auto commands = scene.scene()->commands();
    const std::array<float, 2> extent{float(metrics.pixel_width), float(metrics.pixel_height)};
    V4 target{0, 0, extent[0], extent[1]};
    const auto add = [&](Primitive primitive, std::uint32_t parameter = 0) -> Item& {
        return items.emplace_back(Item{{}, target, extent, primitive, parameter});
    };
    const auto texture = [&](Kind kind, void* handle) {
        const auto& data = pool.get(kind, handle);
        auto found = std::ranges::find(textures, data.revision, &Texture::revision);
        if (found != textures.end()) {
            return static_cast<std::uint32_t>(found - textures.begin()) + 1;
        }
        textures.push_back(
            {data.revision, data.width, data.height, kind == Kind::glyphTexture ? 1U : 4U, data.bytes.data()});
        return static_cast<std::uint32_t>(textures.size());
    };
    const auto range = [&](std::span<const graphics::SceneDrawCommand> draws, const RoundedClipUniformV1* owner) {
        for (const auto& cmd : draws) {
            const auto start = static_cast<std::uint32_t>(items.size());
            const auto first = cmd.first_instance;
            const std::size_t last = std::size_t(first) + cmd.instance_count;
            if (last < first || std::uint64_t(items.size()) + cmd.instance_count > 64 * 1024 * 1024 / sizeof(Item)) {
                return false;
            }
            std::uint32_t slot{};
            switch (cmd.kind) {
            case Draw::quad: {
                const auto& data = pool.get(Kind::quad, scene.quads());
                for (std::size_t i = first; i < last; ++i) {
                    pack(add(Primitive::quad, owner ? 1U : 0U), data.read<QuadGpuInstance>(i));
                }
                break;
            }
            case Draw::glyph: {
                const auto& glyphs = *scene.glyphs();
                const auto& data = pool.get(Kind::glyph, glyphs.instance_buffer());
                slot = texture(Kind::glyphTexture, glyphs.texture(cmd.atlas_page));
                for (std::size_t i = first; i < last; ++i) {
                    pack(add(Primitive::glyph, slot), data.read<GlyphGpuInstance>(i));
                }
                break;
            }
            case Draw::image: {
                const auto& images = *scene.images();
                if (!images.drawable(first, cmd.atlas_page)) {
                    throw std::logic_error("Retired browser image");
                }
                slot = texture(Kind::imageTexture, images.texture(first));
                pack(add(Primitive::image, slot), pool.get(Kind::image, images.buffer()).read<ImageGpuInstance>(first));
                break;
            }
            case Draw::rounded_effect: {
                const auto& effects = *scene.effects();
                const auto& links = effects.paint_tables().links;
                if (last > effects.instances().size()) {
                    throw std::out_of_range("Browser effect range");
                }
                for (std::size_t i = first; i < last; ++i) {
                    const auto& value = effects.instances()[i];
                    const auto kind = value.effect_params[3];
                    const bool supported = kind == 0 || kind == 1 || kind == 2 || kind == 3 || kind == 6 || kind == 7;
                    if (!supported || (i < links.size() &&
                                       (links[i].foreground_field != effect_paint_no_field ||
                                        links[i].underlay_field != effect_paint_no_field || links[i].arc_cap != 0))) {
                        return false;
                    }
                    const auto owned =
                        owner && value.shape_rect == owner->shape && value.shadow_params[0] == owner->radius_aa[0];
                    pack(add(Primitive::effect, owned ? 1U : 0U), value);
                }
                break;
            }
            }
            const auto count = static_cast<std::uint32_t>(items.size()) - start;
            if (!batches.empty() && batches.back().operation == Operation::draw && batches.back().resource == slot) {
                batches.back().count += count;
            } else {
                batches.push_back({Operation::draw, start, count, slot});
            }
        }
        return true;
    };
    const auto& composition = scene.composition();
    if (!composition) {
        return range(commands, nullptr);
    }
    const auto& plan = composition->plan;

    struct Layer final {
        V4 parent;
        const PackedCompositionRequest* request;
    };

    std::vector<Layer> stack;
    for (const auto& op : plan.program.operations) {
        switch (op.kind) {
        case Op::DrawRange: {
            const auto* owner = op.coverage == graphics::DrawCoverageRole::GroupOwnsOuterCoverage
                                    ? &stack.back().request->clip
                                    : nullptr;
            if (!range(commands.subspan(op.first, op.count), owner)) {
                return false;
            }
            break;
        }
        case Op::BeginMaskedGroup: {
            const auto& request = plan.requests.at(op.request);
            stack.push_back({target, &request});
            target = viewport(request.crop);
            if (!request.crop.width || !request.crop.height) {
                return false;
            }
            batches.push_back({Operation::begin, request.crop.width, request.crop.height, request.target});
            break;
        }
        case Op::EndMaskedGroup: {
            const auto& request = *stack.back().request;
            target = stack.back().parent;
            stack.pop_back();
            batches.push_back({Operation::end, static_cast<std::uint32_t>(items.size()), 1, request.target});
            pack(add(Primitive::group), request.clip);
            break;
        }
        case Op::Backdrop:
            return false;
        }
    }
    return true;
}

std::span<const CompositionCrop> Damage::compare(Frame& frame, SceneDeviceMetrics metrics, Pixel background) {
    const CompositionCrop entire{0, 0, metrics.pixel_width, metrics.pixel_height};
    regions_.clear();
    const auto sameTextures =
        std::ranges::equal(textures_, frame.textures, std::equal_to<>{}, std::identity{}, &Texture::revision);
    if (!valid_ || background != background_ || metrics != metrics_ || !sameTextures) {
        regions_.push_back(entire);
    } else {
        const auto old = std::span(previous_);
        const auto next = std::span(frame.items);
        std::size_t first{};
        std::size_t endOld = old.size();
        std::size_t endNew = next.size();
        while (first < endOld && first < endNew && old[first] == next[first]) {
            ++first;
        }
        while (endOld > first && endNew > first && old[endOld - 1] == next[endNew - 1]) {
            --endOld;
            --endNew;
        }
        // Preserve separated hot spots. Bound both coalescing and replay work when
        // a layout change or a document switch invalidates many unrelated items.
        for (auto i = first; i < std::max(endOld, endNew); ++i) {
            if (endOld == endNew && old[i] == next[i]) {
                continue;
            }
            if (i < endOld) {
                include(regions_, footprint(old[i], metrics));
            }
            if (i < endNew) {
                include(regions_, footprint(next[i], metrics));
            }
            if (regions_.size() > 8) {
                regions_.assign(1, entire);
                break;
            }
        }
    }
    background_ = background;
    metrics_ = metrics;
    textures_.clear();
    for (const auto& texture : frame.textures) {
        textures_.push_back(texture.revision);
    }
    previous_.swap(frame.items);
    valid_ = true;
    return regions_;
}

} // namespace ryn::detail::canvas
