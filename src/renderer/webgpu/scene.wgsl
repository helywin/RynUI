// Browser scene v1. Each payload is the original packed ABI v2 instance.
// Pass coordinates and masks use physical pixels in the full viewport.
struct Item {
    data: array<vec4f, 7>,
    viewport: vec4f,
    extent: vec2f,
    kind: u32,
    parameter: u32,
}
struct Vertex {
    @builtin(position) position: vec4f,
    @location(0) @interpolate(flat) index: u32,
    @location(1) uv: vec2f,
}
@group(0) @binding(0) var<storage, read> items: array<Item>;
@group(1) @binding(0) var linearSampler: sampler;
@group(1) @binding(1) var source: texture_2d<f32>;

const QUAD = 0u;
const GLYPH = 1u;
const IMAGE = 2u;
const EFFECT = 3u;
const GROUP = 4u;

fn pixels(ndc: vec2f, extent: vec2f) -> vec2f {
    return (ndc * vec2f(0.5, -0.5) + 0.5) * extent;
}

@vertex fn vertex(@builtin(vertex_index) id: u32, @builtin(instance_index) index: u32) -> Vertex {
    let corners = array(vec2f(0,0), vec2f(1,0), vec2f(1,1), vec2f(0,0), vec2f(1,1), vec2f(0,1));
    let corner = corners[id];
    let item = items[index];
    let a = item.data[0];
    var pos = a.xy + corner * a.zw;
    var uv = corner;
    if (item.kind == QUAD) {
        pos = pixels(pos + item.data[2].zw, item.extent);
        if (a.z > 0 && a.w < 0) { pos += corner * 2.0 - 1.0; }
    } else if (item.kind == GLYPH || item.kind == IMAGE) {
        let basis = item.data[5];
        let delta = corner * a.zw;
        let shift = vec2f(dot(basis.xy, delta), dot(basis.zw, delta));
        pos = pixels(a.xy + item.data[4].xy + shift, item.extent);
        uv = mix(item.data[1].xy, item.data[1].zw, corner);
    } else if (item.kind == EFFECT) {
        pos = pixels(pos, item.extent);
    } else {
        let crop = item.data[3];
        pos = crop.xy + corner * crop.zw;
    }
    let local = (pos - item.viewport.xy) / item.viewport.zw;
    return Vertex(vec4f(local * vec2f(2,-2) + vec2f(-1,1), 0, 1), index, uv);
}

fn inside(p: vec2f, box: vec4f) -> bool {
    return all(p >= box.xy) && all(p < box.zw);
}

fn boxDistance(p: vec2f, rect: vec4f, radius: f32) -> f32 {
    let halfSize = 0.5 * rect.zw;
    let r = clamp(radius, 0.0, min(halfSize.x, halfSize.y));
    let delta = abs(p - (rect.xy + halfSize)) - (halfSize - r);
    return length(max(delta, vec2f(0))) + min(max(delta.x, delta.y), 0.0) - r;
}

fn rectCoverage(p: vec2f, rect: vec4f, radius: f32, aa: f32) -> f32 {
    if (min(rect.z, rect.w) <= 0.0) { return 0.0; }
    if (radius > 0.0) {
        return 1.0 - smoothstep(-0.5 * aa, 0.5 * aa, boxDistance(p, rect, radius));
    }
    let offset = abs(p - (rect.xy + 0.5 * rect.zw));
    let overlap = clamp((rect.zw + aa) * 0.5 - offset, vec2f(0), min(rect.zw, vec2f(aa)));
    return (overlap.x / aa) * (overlap.y / aa);
}

fn expand(rect: vec4f, amount: f32) -> vec4f {
    return vec4f(rect.xy - amount, rect.zw + 2.0 * amount);
}

fn erfApprox(value: f32) -> f32 {
    let a = abs(value);
    let t = 1.0 / (1.0 + 0.3275911 * a);
    let poly = ((((1.061405429*t - 1.453152027)*t + 1.421413741)*t - 0.284496736)*t + 0.254829592)*t;
    return sign(value) * (1.0 - poly * exp(-a*a));
}

fn edge(d: f32, sigma: f32, aa: f32) -> f32 {
    if (sigma <= 0) { return 1.0 - smoothstep(-0.5*aa, 0.5*aa, d); }
    return saturate(0.5 * (1.0 - erfApprox(d * 0.707106781 / sigma)));
}

fn interval(a: f32, b: f32) -> f32 {
    return 0.5 * (erfApprox(0.707106781*b) - erfApprox(0.707106781*a));
}

// Same Gaussian quadrature as the native exterior-shadow coverage.
fn roundedStrip(x: f32, y: f32, h: f32, r: f32, sigma: f32) -> f32 {
    let a = max(-4.0, -x/sigma);
    let b = min(4.0, (r-x)/sigma);
    if (a >= b) { return 0.0; }
    let nodes = vec4f(0.1834346425, 0.5255324099, 0.7966664774, 0.9602898565);
    let weights = vec4f(0.3626837834, 0.3137066459, 0.2223810345, 0.1012285363);
    let span = (b-a)*0.5;
    var sum = 0.0;
    for (var i = 0; i < 4; i++) {
        let t = (a+b)*0.5 + span*nodes[i] * vec2f(-1,1);
        let v = clamp(x + sigma*t, vec2f(0), vec2f(r));
        let inset = r - sqrt(max(vec2f(0), v*(2.0*r-v)));
        let vertical = vec2f(interval((inset.x-y)/sigma, (h-inset.x-y)/sigma),
                             interval((inset.y-y)/sigma, (h-inset.y-y)/sigma));
        sum += span*weights[i]*0.39894228 * dot(exp(-0.5*t*t), vertical);
    }
    return sum;
}

fn gaussian(p: vec2f, rect: vec4f, r: f32, sigma: f32, aa: f32) -> f32 {
    if (sigma <= 0.0) { return rectCoverage(p, rect, r, aa); }
    let q = p - rect.xy;
    var c = interval((r-q.x)/sigma, (rect.z-r-q.x)/sigma) * interval(-q.y/sigma, (rect.w-q.y)/sigma);
    if (r > 0) {
        c += roundedStrip(q.x,q.y,rect.w,r,sigma) + roundedStrip(rect.z-q.x,q.y,rect.w,r,sigma);
    }
    return saturate(c);
}

// Device box shadows use the discrete three-box filter and quantized coverage
// from rounded_effect_coverage.hlsli, including partial rows at the corners.
struct Kernel {
    width: i32,
    last: i32,
    limit: i32,
    divisor: i32,
}
fn tri(i: i32) -> i32 {
    if (i < 0) { return 0; }
    return (i+1)*(i+2)*(i+3)/6;
}

fn cumulative(k: Kernel, i: i32) -> i32 {
    if (i < 0) { return 0; }
    if (i >= k.limit) { return k.divisor; }
    let w = k.width;
    let l = k.last;
    return tri(i) - 2*tri(i-w) - tri(i-l) + tri(i-2*w) + 2*tri(i-w-l) - tri(i-2*w-l);
}

fn horizontal(k: Kernel, x: f32) -> f32 {
    if (x <= 0.0) { return 0.0; }
    if (x >= f32(k.limit+1)) { return 1.0; }
    let i = i32(floor(x));
    let v = cumulative(k, i-1);
    return (f32(v) + fract(x)*f32(cumulative(k,i)-v))/f32(k.divisor);
}

fn insetAt(y: f32, height: f32, radius: f32) -> f32 {
    let t = max(0.0, max(radius-y, y-(height-radius)));
    return radius - sqrt(max(0.0, radius*radius - t*t));
}

fn spanAt(y: f32, x: f32, size: vec2f, r: f32) -> f32 {
    let inset = insetAt(y,size.y,r);
    return max(0.0, min(size.x-inset,x+0.5) - max(inset,x-0.5));
}

fn pixelCoverage(p: vec2f, rect: vec4f, radius: f32, aa: f32) -> f32 {
    let size = rect.zw/aa;
    let q = (p-rect.xy)/aa;
    let r = radius/aa;
    let lo = max(0.0,q.y-0.5);
    let hi = min(size.y,q.y+0.5);
    if (lo >= hi || q.x+0.5 <= 0 || q.x-0.5 >= size.x || size.x <= 0) { return 0.0; }
    let m = 0.5*(lo+hi);
    let h = 0.5*(hi-lo);
    let d = h*0.774596669;
    let sides = spanAt(m-d,q.x,size,r) + spanAt(m+d,q.x,size,r);
    return (sides*(5.0/9.0) + spanAt(m,q.x,size,r)*(8.0/9.0))*h;
}

fn rowAt(k: Kernel, y: f32, x: f32, size: vec2f, r: f32) -> f32 {
    let inset = insetAt(y,size.y,r);
    return horizontal(k,x+size.x-inset) - horizontal(k,x+inset);
}

fn deviceBox(p: vec2f, rect: vec4f, radius: f32, sigma: f32, aa: f32) -> f32 {
    let windows = floor(sigma/aa*1.879971206 + 0.5);
    if (windows > 64) { return gaussian(p,rect,radius,sigma,aa); }
    let w = max(1,i32(windows));
    let last = w + select(0,1,w%2 == 0);
    let k = Kernel(w,last,2*w+last-3,w*w*last);
    let q = (p-rect.xy)/aa;
    let size = rect.zw/aa;
    let r = radius/aa;
    let border = k.limit/2;
    let x = f32(border)+0.5-q.x;
    let full = horizontal(k,x+size.x) - horizontal(k,x);
    var flatLo = 0;
    var flatHi = -1;
    var sum = 0;
    if (size.y >= 2.0*r + 1.0) {
        flatLo = i32(clamp(ceil(r+0.5-q.y+f32(border)),0.0,f32(k.limit+1)));
        flatHi = i32(clamp(floor(size.y-r-0.5-q.y+f32(border)),-1.0,f32(k.limit)));
        if (flatLo <= flatHi) {
            sum = i32(floor(full*255.0+0.5)) * (cumulative(k,flatHi)-cumulative(k,flatLo-1));
        }
    }
    for(var i=0; i<=k.limit; i++) {
        if (i >= flatLo && i <= flatHi) { i = flatHi; continue; }
        let y = q.y + f32(i-border);
        let lo = max(0.0,y-0.5);
        let hi = min(size.y,y+0.5);
        if (lo >= hi) { continue; }
        let m = (lo+hi)*0.5;
        let h = (hi-lo)*0.5;
        let d = h*0.774596669;
        let sides = rowAt(k,m-d,x,size,r) + rowAt(k,m+d,x,size,r);
        let c = (sides*(5.0/9.0) + rowAt(k,m,x,size,r)*(8.0/9.0))*h;
        sum += i32(floor(c*255.0+0.5)) * (cumulative(k,i)-cumulative(k,i-1));
    }
    return f32((sum+k.divisor/2)/k.divisor)/255.0;
}

fn cutArea(lo: f32, hi: f32, top: f32, bottom: f32, thickness: f32) -> f32 {
    let full = clamp(thickness-hi, top, bottom);
    let last = clamp(thickness-lo, full, bottom);
    return (full-top)*(hi-lo) + (last-full)*(thickness-lo-0.5*(full+last));
}

fn lowerBorder(p: vec2f, rect: vec4f, stroke: f32, aa: f32) -> f32 {
    let q = (p-rect.xy-vec2f(0,rect.w-stroke))/aa;
    let w = rect.z/aa;
    let h = stroke/aa;
    let a = clamp(q-0.5, vec2f(0), vec2f(w,h));
    let b = clamp(q+0.5, a, vec2f(w,h));
    return saturate((b.x-a.x)*(b.y-a.y) - cutArea(a.x,b.x,a.y,b.y,h) - cutArea(w-b.x,w-a.x,a.y,b.y,h));
}

fn effect(p: vec2f, shape: vec4f, shadow: vec4f, params: vec4f, material: vec4f, owned: bool) -> f32 {
    let r = shadow.x;
    let offset = shadow.yz;
    let sigma = shadow.w*0.5;
    let spread = params.x;
    let stroke = params.y;
    let shift = params.z;
    let kind = params.w;
    let aa = material.y;
    if (kind == 0 || kind == 6) {
        let rect = expand(shape,spread) + vec4f(offset,0,0);
        let limit = min(rect.z,rect.w)*0.5;
        if (limit <= 0) { return 0.0; }
        let radius = clamp(r+spread,0.0,limit);
        if (kind == 6) {
            let caster = expand(shape,-shift);
            let cr = max(0.0,r-shift);
            if (material.z == 1.0) {
                let outside = 1.0 - pixelCoverage(p,caster,cr,aa);
                if (outside <= 0) { return 0.0; }
                return outside * deviceBox(p,rect,radius,sigma,aa);
            }
            let outside = 1.0 - rectCoverage(p,caster,cr,aa);
            if (outside <= 0) { return 0.0; }
            return outside * gaussian(p,rect,radius,sigma,aa);
        }
        if (sigma > 0) { return edge(boxDistance(p,rect,radius),sigma,aa); }
        if (owned && spread == 0 && all(offset == vec2f(0))) { return 1.0; }
        return rectCoverage(p,rect,radius,aa);
    }
    if (kind == 1) {
        let insideDist = -boxDistance(p-offset,shape,r)-spread;
        let mask = select(rectCoverage(p,shape,r,aa), 1.0, owned);
        return mask * edge(insideDist,sigma,aa);
    }
    if (kind == 2) {
        let d = boxDistance(p,shape,r);
        if (owned && shift+stroke == 0) { return smoothstep(shift-0.5,shift+0.5,d); }
        if (r == 0) {
            return saturate(rectCoverage(p,expand(shape,shift+stroke),0,aa) -
                            rectCoverage(p,expand(shape,shift),0,aa));
        }
        let inner = smoothstep(shift-0.5*aa,shift+0.5*aa,d);
        return inner * edge(d-shift-stroke,0,aa);
    }
    if (kind == 3) {
        let turn = 6.28318530718;
        let radius = shape.z*0.5;
        let v = p-(shape.xy+shape.zw*0.5);
        if (offset.y <= 0 || stroke <= 0) { return 0.0; }
        var dist = abs(length(v)-radius);
        let angle = fract((atan2(v.y,v.x)-offset.x)/turn)*turn;
        if (offset.y < turn && angle > offset.y) {
            let end = offset.x+offset.y;
            let a = vec2f(cos(offset.x),sin(offset.x))*radius;
            let b = vec2f(cos(end),sin(end))*radius;
            dist = min(length(v-a),length(v-b));
        }
        return edge(dist-0.5*stroke,0,aa);
    }
    return lowerBorder(p,shape,stroke,aa);
}

fn pm(c: vec4f, opacity: f32) -> vec4f {
    let a = saturate(c.a * opacity);
    return vec4f(c.rgb * a, a);
}

fn canonical(v: u32) -> u32 {
    let hi = v & 224u;
    return hi | (hi >> 3u) | (hi >> 6u);
}

fn decode(x: f32, srgb: bool) -> f32 {
    if (!srgb) { return pow(x,76.0/64.0); }
    if (x <= 0.04045) { return x/12.92; }
    return pow((x+0.055)/1.055,2.4);
}

fn encode(x: f32, srgb: bool) -> f32 {
    if (!srgb) { return pow(x,64.0/76.0); }
    if (x <= 0.0031308) { return x*12.92; }
    return 1.055*pow(x,1.0/2.4)-0.055;
}

fn contrast(mask: f32, rgb: vec3f, srgb: bool) -> f32 {
    if (mask <= 0.0 || mask >= 1.0) { return mask; }
    let v = vec3u(floor(saturate(rgb)*255.0+0.5));
    let lum = (canonical(v.r)*54u + canonical(v.g)*183u + canonical(v.b)*19u) >> 8u;
    let fg = f32(canonical(lum))/255.0;
    let bg = 1.0-fg;
    let base = decode(bg,srgb);
    var c = mask + (1.0-mask)*mask*base*select(0.2,1.0,srgb);
    if (abs(fg-bg) > 1.0/256.0) {
        c = (encode(mix(base,decode(fg,srgb),c),srgb)-bg)/(fg-bg);
    }
    return floor(255.0*saturate(c)+0.5)/255.0;
}

@fragment fn fragment(input: Vertex) -> @location(0) vec4f {
    let item = items[input.index];
    let p = input.position.xy + item.viewport.xy;
    let a = item.data[0];
    let b = item.data[1];
    let c = item.data[2];
    if (item.kind == QUAD) {
        let rect = vec4f(pixels(a.xy+c.zw,item.extent), a.zw*item.extent*vec2f(0.5,-0.5));
        let r = saturate(c.y) * min(rect.z,rect.w);
        let coverage = select(rectCoverage(p,rect,r,1), 1.0, item.parameter != 0u);
        return pm(b,c.x*coverage);
    }
    if (item.kind == GROUP) {
        let src = item.data[3];
        if (!inside(p,c) || any(p < src.xy) || any(p >= src.xy + src.zw)) { discard; }
        let mask = select(rectCoverage(p,a,b.x,b.y),1.0,b.w != 0);
        return textureLoad(source,vec2i(p-src.xy),0) * (b.z*mask);
    }
    let color = item.data[3];
    let attr = item.data[4];
    if (item.kind == EFFECT) {
        if (!inside(p,c)) { discard; }
        let params = item.data[5];
        let material = item.data[6];
        let coverage = effect(p,b,attr,params,material,item.parameter != 0u);
        var alpha = saturate(color.a*material.x*coverage);
        if (params.w == 6 && material.z == 1) { alpha = floor(alpha*255.0)/255.0; }
        return vec4f(color.rgb*alpha,alpha);
    }
    if (!inside(p,vec4f(pixels(c.xy,item.extent),pixels(c.zw,item.extent)))) { discard; }
    let texel = textureSampleLevel(source,linearSampler,input.uv,0);
    if (item.kind == GLYPH) {
        var coverage = texel.r;
        if (attr.w != 0) {
            coverage = contrast(coverage,color.rgb,attr.w == 1);
            if (all(color.rgb == vec3f(0))) {
                let ink = u32(floor(saturate(color.a*attr.z)*255.0+0.5));
                let mask = u32(floor(coverage*255.0+0.5));
                return vec4f(0,0,0,f32(ink*(mask+1u)/256u)/255.0);
            }
        }
        return pm(color,attr.z*coverage);
    }
    let circle = item.data[6];
    var coverage = 1.0;
    if (circle.z > circle.x && circle.y > circle.w) {
        let origin = pixels(circle.xy,item.extent);
        let size = pixels(circle.zw,item.extent)-origin;
        let delta = (p-origin)/size-0.5;
        let dist = length(delta);
        let slope = dot(abs(delta),1.0/size)/max(dist,0.00001);
        coverage = saturate((0.5-dist)/max(slope,0.00001)+0.5);
    }
    return pm(texel*color,attr.z*coverage);
}
