#include "renderer/canvas/raster.hpp"

namespace ryn::detail {
namespace {
using namespace canvas;

float mask(runtime::Point p, const RoundedClipUniformV1& clip) {
    if (!inside(clip.hard_clip, p)) {
        return 0;
    }
    const auto& aa = clip.radius_aa;
    if (aa[3] != 0) {
        return aa[2];
    }
    const auto& r = clip.shape;
    return aa[2] * graphics::rounded_rect_fill_coverage(p, {{r[0], r[1], r[2], r[3]}, aa[0]}, aa[1]);
}

} // namespace

void CanvasRenderer::blend_group(Target source, const RoundedClipUniformV1& clip) {
    const auto& r = source.crop;
    const auto area = canvas::bounds(target_.crop, float(r.x), float(r.y), float(r.x + r.width), float(r.y + r.height));
    for (int y = area.y0; y < area.y1; ++y) {
        for (int x = area.x0; x < area.x1; ++x) {
            auto pixel = source.at(x, y);
            if (!pixel.a) {
                continue;
            }
            const auto factor = mask({x + .5F, y + .5F}, clip);
            if (factor != 1) {
                pixel = {canvas::channel(pixel.r * factor), canvas::channel(pixel.g * factor),
                         canvas::channel(pixel.b * factor), canvas::channel(pixel.a * factor)};
            }
            canvas::over(target_.at(x, y), pixel, true);
        }
    }
}

void CanvasRenderer::backdrop(const CompositionFrame& frame, const PackedCompositionRequest& request) {
    using namespace canvas;
    // Scene preflight restricts backdrop reads to the previously drawn root.
    const auto& plan = frame.plan;
    const auto width = static_cast<int>(target_.crop.width);
    const auto height = static_cast<int>(target_.crop.height);
    const auto& uniform = request.backdrop;
    const auto& tint = uniform.tint_pm;
    const auto& shape = uniform.clip.shape;
    const auto area =
        bounds(target_.crop, shape[0] - 1, shape[1] - 1, shape[0] + shape[2] + 1, shape[1] + shape[3] + 1);
    if (area.x0 >= area.x1 || area.y0 >= area.y1 || !request.weight_count) {
        return;
    }
    auto& intermediate = pool_.get(Kind::target, frame.targets.at(plan.horizontal_target)).pixels;
    const auto radius = static_cast<int>(request.weight_count) - 1;
    const auto filter = [&](const Pixel* pixels, int pos, int size, int step) {
        std::array<float, 4> result{};
        for (int i = -radius; i <= radius; ++i) {
            const auto weight = plan.weights[request.first_weight + std::abs(i)].value[0];
            const auto pixel = pixels[std::clamp(pos + i, 0, size - 1) * step];
            result[0] += weight * pixel.r;
            result[1] += weight * pixel.g;
            result[2] += weight * pixel.b;
            result[3] += weight * pixel.a;
        }
        return Pixel{channel(result[0]), channel(result[1]), channel(result[2]), channel(result[3])};
    };
    for (int y = std::max(0, area.y0 - radius); y < std::min(height, area.y1 + radius); ++y) {
        for (int x = area.x0; x < area.x1; ++x) {
            intermediate[y * width + x] = filter(&target_.at(0, y), x, width, 1);
        }
    }
    for (int y = area.y0; y < area.y1; ++y) {
        for (int x = area.x0; x < area.x1; ++x) {
            const auto alpha = mask({x + .5F, y + .5F}, uniform.clip) * uniform.activation[0];
            if (alpha <= 0) {
                continue;
            }
            const auto blurred = filter(intermediate.data() + x, y, height, width);
            auto& p = target_.at(x, y);
            const auto mix = [&](float old, float filtered, float c) {
                return channel(old + (c * 255 + filtered * (1 - tint[3]) - old) * alpha);
            };
            p = {mix(p.r, blurred.r, tint[0]), mix(p.g, blurred.g, tint[1]), mix(p.b, blurred.b, tint[2]), 255};
        }
    }
}

void CanvasRenderer::composite(const CompositionFrame& frame) {
    using Kind = graphics::SceneCompositionOpKind;

    struct Layer final {
        Target parent;
        const RoundedClipUniformV1* clip;
    };

    const auto& plan = frame.plan;
    std::vector<Layer> stack;
    for (const auto& op : plan.program.operations) {
        switch (op.kind) {
        case Kind::DrawRange:
            owner_ = op.coverage == graphics::DrawCoverageRole::GroupOwnsOuterCoverage ? stack.back().clip : nullptr;
            draw_scene_commands(attachment().scene()->commands().subspan(op.first, op.count), *this);
            owner_ = nullptr;
            break;
        case Kind::BeginMaskedGroup: {
            const auto& request = plan.requests.at(op.request);
            stack.push_back({target_, &request.clip});
            auto& pixels = pool_.get(canvas::Kind::target, frame.targets.at(request.target)).pixels;
            std::fill(pixels.begin(), pixels.end(), Pixel{});
            target_ = {request.crop, pixels};
            break;
        }
        case Kind::EndMaskedGroup: {
            const auto layer = stack.back();
            stack.pop_back();
            const auto source = target_;
            target_ = layer.parent;
            blend_group(source, *layer.clip);
            break;
        }
        case Kind::Backdrop:
            backdrop(frame, plan.requests.at(op.request));
            break;
        }
    }
}

} // namespace ryn::detail
