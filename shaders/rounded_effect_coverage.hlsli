#ifndef RYNUI_ROUNDED_EFFECT_COVERAGE
#define RYNUI_ROUNDED_EFFECT_COVERAGE

#include "rect_coverage.hlsli"

float RoundedRectDistance(float2 samplePosition, float4 rect, float radius) {
    radius = clamp(radius, 0.0, 0.5 * min(rect.z, rect.w));
    float2 center = rect.xy + 0.5 * rect.zw;
    float2 halfExtent = 0.5 * rect.zw;
    float2 q = abs(samplePosition - center) - (halfExtent - radius.xx);
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - radius;
}

float ErfApprox(float value) {
    const float signValue = value < 0.0 ? -1.0 : 1.0;
    const float absoluteValue = abs(value);
    const float t = 1.0 / (1.0 + 0.3275911 * absoluteValue);
    const float polynomial =
        (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t;
    return signValue * (1.0 - polynomial * exp(-absoluteValue * absoluteValue));
}

float GaussianEdge(float signedDistance, float sigma, float antialiasWidth) {
    if (sigma <= 0.0) {
        float halfAntialias = 0.5 * antialiasWidth;
        return 1.0 - smoothstep(-halfAntialias, halfAntialias, signedDistance);
    }
    return saturate(0.5 * (1.0 - ErfApprox(signedDistance * 0.7071067811865475 / sigma)));
}

float RoundedRectFillCoverage(float2 samplePosition, float4 rect, float radius, float antialiasWidth) {
    if (radius <= 0.0) {
        return RectSampleCoverage(samplePosition - (rect.xy + rect.zw * 0.5), rect.zw, antialiasWidth);
    }
    return GaussianEdge(RoundedRectDistance(samplePosition, rect, radius), 0.0, antialiasWidth);
}

float GaussianInterval(float first, float last) {
    return 0.5 * (ErfApprox(0.7071067811865475 * last) - ErfApprox(0.7071067811865475 * first));
}

float RoundedShadowStrip(float fromSide, float y, float height, float radius, float sigma) {
    float first = max(-4.0, -fromSide / sigma);
    float last = min(4.0, (radius - fromSide) / sigma);
    if (first >= last) {
        return 0.0;
    }
    const float4 nodes = float4(0.1834346425, 0.5255324099, 0.7966664774, 0.9602898565);
    const float4 weights = float4(0.3626837834, 0.3137066459, 0.2223810345, 0.1012285363);
    float middle = 0.5 * (first + last);
    float span = 0.5 * (last - first);
    float coverage = 0.0;
    [unroll] for (int i = 0; i < 4; ++i) {
        float2 t = middle + span * nodes[i] * float2(-1.0, 1.0);
        float2 inward = clamp(fromSide + sigma * t, 0.0, radius);
        float2 inset = radius - sqrt(max(0.0, inward * (2.0 * radius - inward)));
        float2 vertical = float2(GaussianInterval((inset.x - y) / sigma, (height - inset.x - y) / sigma),
                                 GaussianInterval((inset.y - y) / sigma, (height - inset.y - y) / sigma));
        coverage += span * weights[i] * 0.3989422804014327 * dot(exp(-0.5 * t * t), vertical);
    }
    return coverage;
}

float RoundedShadowGaussian(float2 samplePosition, float4 shape, float radius, float sigma, float antialiasWidth) {
    if (sigma <= 0.0) {
        return RoundedRectFillCoverage(samplePosition, shape, radius, antialiasWidth);
    }
    float2 local = samplePosition - shape.xy;
    float coverage = GaussianInterval((radius - local.x) / sigma, (shape.z - radius - local.x) / sigma) *
                     GaussianInterval(-local.y / sigma, (shape.w - local.y) / sigma);
    if (radius > 0.0) {
        coverage += RoundedShadowStrip(local.x, local.y, shape.w, radius, sigma);
        coverage += RoundedShadowStrip(shape.z - local.x, local.y, shape.w, radius, sigma);
    }
    return saturate(coverage);
}

float PositiveMod(float value, float period) {
    float result = fmod(value, period);
    return result < 0.0 ? result + period : result;
}

void BoundaryCandidate(float2 samplePoint, float2 candidate, float along, inout float squareDistance,
                       inout float coordinate) {
    float2 delta = samplePoint - candidate;
    float square = dot(delta, delta);
    if (square < squareDistance) {
        squareDistance = square;
        coordinate = along;
    }
}

void BoundaryLine(float2 samplePoint, float2 first, float2 last, inout float squareDistance, inout float coordinate,
                  inout float perimeter) {
    float2 delta = last - first;
    float extent = length(delta);
    float t = extent > 0.0 ? saturate(dot(samplePoint - first, delta) / (extent * extent)) : 0.0;
    BoundaryCandidate(samplePoint, first + t * delta, perimeter + t * extent, squareDistance, coordinate);
    perimeter += extent;
}

void BoundaryArc(float2 samplePoint, float2 center, float radius, float start, inout float squareDistance,
                 inout float coordinate, inout float perimeter) {
    if (radius <= 0.0) {
        return;
    }
    const float pi = 3.14159265358979323846;
    BoundaryCandidate(samplePoint, center + radius * float2(cos(start), sin(start)), perimeter, squareDistance,
                      coordinate);
    float end = start + pi * 0.5;
    BoundaryCandidate(samplePoint, center + radius * float2(cos(end), sin(end)), perimeter + radius * pi * 0.5,
                      squareDistance, coordinate);
    float2 relative = samplePoint - center;
    float angle = PositiveMod(atan2(relative.y, relative.x) - start, 2.0 * pi);
    if (angle <= pi * 0.5) {
        float theta = start + angle;
        BoundaryCandidate(samplePoint, center + radius * float2(cos(theta), sin(theta)), perimeter + radius * angle,
                          squareDistance, coordinate);
    }
    perimeter += radius * pi * 0.5;
}

void RoundedPathNearest(float2 samplePoint, float4 rect, float radius, uint mask, out float coordinate,
                        out float perimeter) {
    const float pi = 3.14159265358979323846;
    float4 r = float4((mask & 1u) != 0u ? radius : 0.0, (mask & 2u) != 0u ? radius : 0.0,
                      (mask & 4u) != 0u ? radius : 0.0, (mask & 8u) != 0u ? radius : 0.0);
    float x = rect.x;
    float y = rect.y;
    float right = x + rect.z;
    float bottom = y + rect.w;
    float squareDistance = 3.402823466e+38;
    coordinate = 0.0;
    perimeter = 0.0;
    BoundaryLine(samplePoint, float2(x + r.x, y), float2(right - r.y, y), squareDistance, coordinate, perimeter);
    BoundaryArc(samplePoint, float2(right - r.y, y + r.y), r.y, -pi * 0.5, squareDistance, coordinate, perimeter);
    BoundaryLine(samplePoint, float2(right, y + r.y), float2(right, bottom - r.z), squareDistance, coordinate,
                 perimeter);
    BoundaryArc(samplePoint, float2(right - r.z, bottom - r.z), r.z, 0.0, squareDistance, coordinate, perimeter);
    BoundaryLine(samplePoint, float2(right - r.z, bottom), float2(x + r.w, bottom), squareDistance, coordinate,
                 perimeter);
    BoundaryArc(samplePoint, float2(x + r.w, bottom - r.w), r.w, pi * 0.5, squareDistance, coordinate, perimeter);
    BoundaryLine(samplePoint, float2(x, bottom - r.w), float2(x, y + r.x), squareDistance, coordinate, perimeter);
    BoundaryArc(samplePoint, float2(x + r.x, y + r.x), r.x, pi, squareDistance, coordinate, perimeter);
}

float CircularArcDistance(float2 samplePoint, float4 shape, float width, float start, float sweep) {
    const float fullTurn = 6.28318530717958647692;
    if (sweep <= 0.0 || width <= 0.0) {
        return 1.0e30;
    }
    float radius = shape.z * 0.5;
    float2 relative = samplePoint - (shape.xy + shape.zw * 0.5);
    float distance = abs(length(relative) - radius);
    if (distance > width * 0.5 + 0.5) {
        return distance - width * 0.5;
    }
    float angle = PositiveMod(atan2(relative.y, relative.x) - start, fullTurn);
    if (sweep < fullTurn && angle > sweep) {
        float2 first = radius * float2(cos(start), sin(start));
        float end = start + sweep;
        float2 last = radius * float2(cos(end), sin(end));
        distance = min(length(relative - first), length(relative - last));
    }
    return distance - width * 0.5;
}

float DashedOutlineCoverage(float2 samplePoint, float4 shape, float radius, float width, float3 dash, uint mask,
                            float antialiasWidth) {
    float2 center = shape.xy + shape.zw * 0.5;
    bool right = samplePoint.x >= center.x;
    bool bottom = samplePoint.y >= center.y;
    uint corner = bottom ? (right ? 2u : 3u) : (right ? 1u : 0u);
    float cornerRadius = (mask & (1u << corner)) != 0u ? radius : 0.0;
    float outer = GaussianEdge(RoundedRectDistance(samplePoint, shape, cornerRadius), 0.0, antialiasWidth);
    float4 inner = float4(shape.xy + width.xx, shape.zw - 2.0 * width.xx);
    float inside =
        min(inner.z, inner.w) > 0.0
            ? GaussianEdge(RoundedRectDistance(samplePoint, inner, max(0.0, cornerRadius - width)), 0.0, antialiasWidth)
            : 0.0;
    float band = outer * (1.0 - inside);
    if (band == 0.0 || dash.y == 0.0) {
        return band;
    }
    float4 centerline = float4(shape.xy + 0.5 * width.xx, shape.zw - width.xx);
    float coordinate;
    float perimeter;
    RoundedPathNearest(samplePoint, centerline, max(0.0, radius - width * 0.5), mask, coordinate, perimeter);
    // The packer fitted the period to the complete logical perimeter once.
    float period = dash.x + dash.y;
    float phase = PositiveMod(coordinate + dash.z, period);
    float distance = phase <= dash.x ? min(phase, dash.x - phase) : -min(phase - dash.x, period - phase);
    return band * smoothstep(-0.5 * antialiasWidth, 0.5 * antialiasWidth, distance);
}

float TooltipDistance(float2 samplePoint, float4 shape, float radius, float3 arrow, uint side) {
    const float pi = 3.14159265358979323846;
    samplePoint -= shape.xy;
    float width = shape.z;
    float height = shape.w;
    float center = arrow.x;
    if (side == 1u) {
        samplePoint = float2(width, height) - samplePoint;
        center = width - center;
    } else if (side == 2u) {
        samplePoint = float2(height - samplePoint.y, samplePoint.x);
        center = height - center;
        float swap = width;
        width = height;
        height = swap;
    } else if (side == 3u) {
        samplePoint = float2(samplePoint.y, width - samplePoint.x);
        float swap = width;
        width = height;
        height = swap;
    }
    float bodyDistance = RoundedRectDistance(samplePoint, float4(0.0, 0.0, width, height), radius);
    if (bodyDistance <= -0.5) {
        return bodyDistance;
    }
    float squareDistance = 3.402823466e+38;
    float coordinate = 0.0;
    float perimeter = 0.0;
    BoundaryLine(samplePoint, float2(radius, 0.0), float2(width - radius, 0.0), squareDistance, coordinate, perimeter);
    BoundaryArc(samplePoint, float2(width - radius, radius), radius, -pi * 0.5, squareDistance, coordinate, perimeter);
    BoundaryLine(samplePoint, float2(width, radius), float2(width, height - radius), squareDistance, coordinate,
                 perimeter);
    BoundaryArc(samplePoint, float2(width - radius, height - radius), radius, 0.0, squareDistance, coordinate,
                perimeter);
    BoundaryLine(samplePoint, float2(width - radius, height), float2(center + arrow.y, height), squareDistance,
                 coordinate, perimeter);
    BoundaryLine(samplePoint, float2(center + arrow.y, height), float2(center, height + arrow.z), squareDistance,
                 coordinate, perimeter);
    BoundaryLine(samplePoint, float2(center, height + arrow.z), float2(center - arrow.y, height), squareDistance,
                 coordinate, perimeter);
    BoundaryLine(samplePoint, float2(center - arrow.y, height), float2(radius, height), squareDistance, coordinate,
                 perimeter);
    BoundaryArc(samplePoint, float2(radius, height - radius), radius, pi * 0.5, squareDistance, coordinate, perimeter);
    BoundaryLine(samplePoint, float2(0.0, height - radius), float2(0.0, radius), squareDistance, coordinate, perimeter);
    BoundaryArc(samplePoint, float2(radius, radius), radius, pi, squareDistance, coordinate, perimeter);
    bool inBody = bodyDistance <= 0.0;
    bool inArrow = samplePoint.y >= height && samplePoint.y <= height + arrow.z &&
                   abs(samplePoint.x - center) <= arrow.y * (1.0 - (samplePoint.y - height) / arrow.z);
    float distance = sqrt(squareDistance);
    return inBody || inArrow ? -distance : distance;
}

int BoxTriangleCount(int index) {
    return index < 0 ? 0 : (index + 1) * (index + 2) * (index + 3) / 6;
}

int BoxCumulativeCount(int index, int boxWidth, int lastWidth, int limit, int divisor) {
    if (index < 0) {
        return 0;
    }
    if (index >= limit) {
        return divisor;
    }
    return BoxTriangleCount(index) - 2 * BoxTriangleCount(index - boxWidth) - BoxTriangleCount(index - lastWidth) +
           BoxTriangleCount(index - 2 * boxWidth) + 2 * BoxTriangleCount(index - boxWidth - lastWidth) -
           BoxTriangleCount(index - 2 * boxWidth - lastWidth);
}

float BoxHorizontal(float offset, int boxWidth, int lastWidth, int limit, int divisor) {
    if (offset <= 0) {
        return 0.0;
    }
    if (offset >= float(limit + 1)) {
        return 1.0;
    }
    int column = int(floor(offset));
    int completed = BoxCumulativeCount(column - 1, boxWidth, lastWidth, limit, divisor);
    int next = BoxCumulativeCount(column, boxWidth, lastWidth, limit, divisor);
    return (float(completed) + (offset - float(column)) * float(next - completed)) / float(divisor);
}

float BoxRoundedRow(float row, float xOffset, float width, float height, float radius, int boxWidth, int lastWidth,
                    int limit, int divisor) {
    float offset = max(0.0, max(radius - row, row - (height - radius)));
    float inset = radius - sqrt(max(0.0, radius * radius - offset * offset));
    return BoxHorizontal(xOffset + width - inset, boxWidth, lastWidth, limit, divisor) -
           BoxHorizontal(xOffset + inset, boxWidth, lastWidth, limit, divisor);
}

float RoundedRectPixelSpan(float row, float x, float2 size, float radius) {
    float offset = max(0.0, max(radius - row, row - (size.y - radius)));
    float inset = radius - sqrt(max(0.0, radius * radius - offset * offset));
    return max(0.0, min(size.x - inset, x + 0.5) - max(inset, x - 0.5));
}

float RoundedRectPixelCoverage(float2 position, float4 rect, float radius, float pixelWidth) {
    float2 size = rect.zw / pixelWidth;
    float2 local = (position - rect.xy) / pixelWidth;
    radius /= pixelWidth;
    float lo = max(0.0, local.y - 0.5);
    float hi = min(size.y, local.y + 0.5);
    if (lo >= hi || local.x + 0.5 <= 0.0 || local.x - 0.5 >= size.x || size.x <= 0.0) {
        return 0.0;
    }
    float midpoint = (lo + hi) * 0.5;
    float halfHeight = (hi - lo) * 0.5;
    float offset = halfHeight * 0.774596669;
    float first = RoundedRectPixelSpan(midpoint - offset, local.x, size, radius);
    float middle = RoundedRectPixelSpan(midpoint, local.x, size, radius);
    float last = RoundedRectPixelSpan(midpoint + offset, local.x, size, radius);
    return ((first + last) * (5.0 / 9.0) + middle * (8.0 / 9.0)) * halfHeight;
}

float RoundedShadowDeviceBox(float2 samplePosition, float4 shape, float radius, float sigma, float pixelWidth) {
    float windows = floor(sigma / pixelWidth * 1.879971206 + 0.5);
    if (windows > 64.0) {
        return RoundedShadowGaussian(samplePosition, shape, radius, sigma, pixelWidth);
    }
    float2 local = (samplePosition - shape.xy) / pixelWidth;
    float2 size = shape.zw / pixelWidth;
    radius /= pixelWidth;
    int boxWidth = max(1, int(windows));
    int lastWidth = boxWidth + (boxWidth % 2 == 0 ? 1 : 0);
    int limit = 2 * boxWidth + lastWidth - 3;
    int border = limit / 2;
    int divisor = boxWidth * boxWidth * lastWidth;
    float xOffset = float(border) + 0.5 - local.x;
    float horizontal = BoxHorizontal(xOffset + size.x, boxWidth, lastWidth, limit, divisor) -
                       BoxHorizontal(xOffset, boxWidth, lastWidth, limit, divisor);
    int firstFlat = 0;
    int lastFlat = -1;
    if (size.y >= radius * 2.0 + 1.0) {
        firstFlat = int(clamp(ceil(radius + 0.5 - local.y + float(border)), 0.0, float(limit + 1)));
        lastFlat = int(clamp(floor(size.y - radius - 0.5 - local.y + float(border)), -1.0, float(limit)));
    }
    int total = firstFlat <= lastFlat ? int(floor(horizontal * 255.0 + 0.5)) *
                                            (BoxCumulativeCount(lastFlat, boxWidth, lastWidth, limit, divisor) -
                                             BoxCumulativeCount(firstFlat - 1, boxWidth, lastWidth, limit, divisor))
                                      : 0;
    [loop] for (int i = 0; i <= limit; ++i) {
        if (i >= firstFlat && i <= lastFlat) {
            i = lastFlat;
            continue;
        }
        float center = local.y + float(i - border);
        float lo = max(0.0, center - 0.5);
        float hi = min(size.y, center + 0.5);
        if (lo >= hi) {
            continue;
        }
        float midpoint = (lo + hi) * 0.5;
        float halfHeight = (hi - lo) * 0.5;
        float position = halfHeight * 0.774596669;
        float first =
            BoxRoundedRow(midpoint - position, xOffset, size.x, size.y, radius, boxWidth, lastWidth, limit, divisor);
        float middle = BoxRoundedRow(midpoint, xOffset, size.x, size.y, radius, boxWidth, lastWidth, limit, divisor);
        float last =
            BoxRoundedRow(midpoint + position, xOffset, size.x, size.y, radius, boxWidth, lastWidth, limit, divisor);
        float rows = (first * (5.0 / 9.0) + middle * (8.0 / 9.0) + last * (5.0 / 9.0)) * halfHeight;
        int count = BoxCumulativeCount(i, boxWidth, lastWidth, limit, divisor) -
                    BoxCumulativeCount(i - 1, boxWidth, lastWidth, limit, divisor);
        total += int(floor(rows * 255.0 + 0.5)) * count;
    }
    return float((total + divisor / 2) / divisor) / 255.0;
}

float EffectOutputAlpha(float alpha, float kind, float filterMode) {
    return kind == 6.0 && filterMode == 1.0 ? floor(alpha * 255.0) / 255.0 : alpha;
}

float BottomBorderCutArea(float lo, float hi, float top, float bottom, float thickness) {
    float full = clamp(thickness - hi, top, bottom);
    float last = clamp(thickness - lo, full, bottom);
    return (full - top) * (hi - lo) + (last - full) * (thickness - lo - 0.5 * (full + last));
}

float BottomBorderPixelCoverage(float2 samplePosition, float4 shape, float width, float pixelWidth) {
    float2 local = (samplePosition - shape.xy - float2(0.0, shape.w - width)) / pixelWidth;
    float extent = shape.z / pixelWidth;
    float thickness = width / pixelWidth;
    float left = clamp(local.x - 0.5, 0.0, extent);
    float right = clamp(local.x + 0.5, left, extent);
    float top = clamp(local.y - 0.5, 0.0, thickness);
    float bottom = clamp(local.y + 0.5, top, thickness);
    float leftCut = BottomBorderCutArea(left, right, top, bottom, thickness);
    float rightCut = BottomBorderCutArea(extent - right, extent - left, top, bottom, thickness);
    return saturate((right - left) * (bottom - top) - leftCut - rightCut);
}

float LegacyEffectCoverage(float2 samplePosition, float4 shapeRect, float4 shadowParams, float4 effectParams,
                           float4 materialParams) {
    float4 shape = shapeRect;
    float radius = shadowParams.x;
    float2 offset = shadowParams.yz;
    float blur = shadowParams.w;
    float spread = effectParams.x;
    float outlineWidth = effectParams.y;
    float outlineOffset = effectParams.z;
    float kind = effectParams.w;
    float coverage = 0.0;

    if (kind < 0.5 || kind == 6.0) {
        shape.xy -= spread.xx;
        shape.zw += 2.0 * spread.xx;
        clip(min(shape.z, shape.w));
        radius = clamp(radius + spread, 0.0, 0.5 * min(shape.z, shape.w));
        shape.xy += offset;
        if (kind == 6.0) {
            float inset = effectParams.z;
            float4 casterRect = float4(shapeRect.xy + inset.xx, max(0.0, shapeRect.zw - 2.0 * inset.xx));
            float casterRadius = max(0.0, shadowParams.x - inset);
            bool boxFilter = materialParams.z == 1.0;
            float caster = boxFilter
                               ? RoundedRectPixelCoverage(samplePosition, casterRect, casterRadius, materialParams.y)
                               : RoundedRectFillCoverage(samplePosition, casterRect, casterRadius, materialParams.y);
            float outside = 1.0 - caster;
            if (outside > 0.0) {
                float blurred =
                    boxFilter ? RoundedShadowDeviceBox(samplePosition, shape, radius, 0.5 * blur, materialParams.y)
                              : RoundedShadowGaussian(samplePosition, shape, radius, 0.5 * blur, materialParams.y);
                coverage = outside * blurred;
            }
        } else {
            coverage = blur > 0.0 ? GaussianEdge(RoundedRectDistance(samplePosition, shape, radius), 0.5 * blur,
                                                 materialParams.y)
                                  : RoundedRectFillCoverage(samplePosition, shape, radius, materialParams.y);
        }
    } else if (kind < 1.5) {
        float surfaceCoverage = RoundedRectFillCoverage(samplePosition, shape, radius, materialParams.y);
        shape.xy += offset;
        float distanceInside = -RoundedRectDistance(samplePosition, shape, radius) - spread;
        coverage = surfaceCoverage * GaussianEdge(distanceInside, 0.5 * blur, materialParams.y);
    } else if (kind < 2.5) {
        if (radius == 0.0) {
            return RectOutlineSampleCoverage(samplePosition - (shape.xy + shape.zw * 0.5), shape.zw, outlineWidth,
                                             outlineOffset, materialParams.y);
        }
        float distance = RoundedRectDistance(samplePosition, shape, radius);
        float halfAntialias = 0.5 * materialParams.y;
        float inner = smoothstep(outlineOffset - halfAntialias, outlineOffset + halfAntialias, distance);
        float outer = 1.0 - smoothstep(outlineOffset + outlineWidth - halfAntialias,
                                       outlineOffset + outlineWidth + halfAntialias, distance);
        coverage = saturate(inner * outer);
    } else if (kind < 3.5) {
        coverage = GaussianEdge(CircularArcDistance(samplePosition, shape, outlineWidth, offset.x, offset.y), 0.0,
                                materialParams.y);
    } else if (kind < 4.5) {
        coverage = DashedOutlineCoverage(samplePosition, shape, radius, outlineWidth, shadowParams.yzw,
                                         (uint)materialParams.z, materialParams.y);
    } else if (kind == 7.0) {
        coverage = BottomBorderPixelCoverage(samplePosition, shape, outlineWidth, materialParams.y);
    } else {
        coverage =
            GaussianEdge(TooltipDistance(samplePosition, shape, radius, shadowParams.yzw, (uint)materialParams.z), 0.0,
                         materialParams.y);
    }

    return coverage;
}

#endif
