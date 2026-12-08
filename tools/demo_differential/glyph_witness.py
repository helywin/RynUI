"""Generate CPU glyph witnesses from independent cmap and OpenType shaping."""
from __future__ import annotations

import math
import unicodedata
import uuid
from bisect import bisect_right
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache

from .adapters import process
from .protocol import ProtocolError, read, relative_path
from .reporting import write_json


@dataclass(frozen=True)
class GlyphWitness:
    left: int
    top: int
    width: int
    height: int
    ink: bytes

    def at(self, x, y):
        x -= self.left
        y -= self.top
        return self.ink[y * self.width + x] if 0 <= x < self.width and 0 <= y < self.height else 0


def build(manifest, root, cells):
    policy, = manifest['environment']['native_capture']['font_raster_policies']
    identity = policy.get('rasterizer')
    if identity not in ('directwrite-3x1', 'fontations-skia-a8'):
        return None
    dpr = manifest['scope']['actual_dpr']
    fonts = manifest['fonts']
    descriptors = {(item['identity'], item['weight']): (i, item['sha256']) for i, item in enumerate(fonts)}
    priors = manifest['font_priors']
    specs = {}
    for cell in cells:
        if cell['kind'] != 'text':
            continue
        content, size = cell['content'], cell['font_size']
        key = 'noto-sans' if content.isascii() else 'noto-sans-cjk-sc'
        font_index, font_sha = descriptors[key, cell['font_weight']]
        glyph_id = priors[font_sha + ':' + content]['glyph_id']
        px = cell['rect']['x'] * dpr
        phase = math.floor(px * 4 + .5) % 4 if identity == 'directwrite-3x1' else 0
        specs[font_sha, content, size, phase] = dict(font=font_index, glyph_id=glyph_id,
                                                    phase=phase, physical_em=size * dpr)
    admitted = [{**font, 'path': str(root / relative_path(font['path']))} for font in fonts]
    return identity, read_masks(manifest, root, identity, specs, policy=policy, fonts=admitted)


def _shaped_glyphs(manifest, root, fonts, font_indices, texts):
    def font_index(font):
        key = (font['sha256'], font['face_index'])
        if key not in font_indices:
            raise ProtocolError('text shaping witness uses an unlocked face')
        return font_indices[key]

    requests = {}
    text_runs = []
    for text in texts:
        source = text['display_content']
        encoded = source.encode()
        runs = []
        previous_end = 0
        for run in text['font_runs']:
            font = font_index(run['font'])
            begin, end = run['byte_start'], run['byte_end']
            rtl = run['right_to_left']
            if (type(rtl) is not bool or type(begin) is not int or type(end) is not int
                    or not previous_end <= begin < end <= len(encoded)
                    or encoded[begin] & 0xC0 == 0x80 or end < len(encoded) and encoded[end] & 0xC0 == 0x80
                    or any(encoded[previous_end:begin].decode().splitlines())):
                raise ProtocolError('actual directional runs do not cover the UTF-8 text')
            key = (font, source, begin, end, rtl)
            requests[key] = dict(font=font, text=source, byte_start=begin, byte_end=end, right_to_left=rtl)
            runs.append(key)
            previous_end = end
        if any(encoded[previous_end:].decode().splitlines()):
            raise ProtocolError('actual directional runs do not cover the UTF-8 text')
        text_runs.append(runs)

    witnesses = read_shaped_runs(manifest, root, fonts, requests)
    for text, runs in zip(texts, text_runs, strict=True):
        expected = [(key[0], glyph[0], glyph[1]) for key in runs for glyph in witnesses[key][1]]
        observed = [(font_index(glyph['font']), glyph['cluster'], glyph['glyph_id']) for glyph in text['glyphs']]
        if expected != observed or any(type(cluster) is not int or type(glyph) is not int for _, cluster, glyph in observed):
            raise ProtocolError('actual shaped glyph IDs or UTF-8 clusters differ from the locked font runs')
        yield set(expected)


def read_shaped_runs(manifest, root, fonts, requests):
    keys = list(requests)
    witnesses = {}
    for start in range(0, len(keys), 384):
        batch = keys[start:start + 384]
        result = _witness_receipt(manifest, root, 'text-shaping-witnesses',
                                  dict(fonts=fonts, runs=[requests[key] for key in batch]))
        if set(result) != {'runs'} or not isinstance(result['runs'], list) or len(result['runs']) != len(batch):
            raise ProtocolError('CPU shaping witness set differs from the admitted runs')
        for key, shaped in zip(batch, result['runs'], strict=True):
            request = requests[key]
            content, begin, end = (request[field] for field in ('text', 'byte_start', 'byte_end'))
            encoded = content.encode()
            if (not isinstance(shaped, dict) or set(shaped) != {'units', 'glyphs'}
                    or type(shaped['units']) is not int or not 16 <= shaped['units'] <= 16384):
                raise ProtocolError('CPU shaping witness has invalid design units')
            sequence = shaped['glyphs']
            if (not isinstance(sequence, list) or not sequence or
                    any(not isinstance(glyph, list) or len(glyph) != 5 or any(type(value) is not int for value in glyph)
                        or not begin <= glyph[0] < end <= len(encoded) or encoded[glyph[0]] & 0xC0 == 0x80
                        or not 0 < glyph[1] <= 0xFFFF for glyph in sequence)):
                raise ProtocolError('CPU shaping witness lacks a valid UTF-8 cluster or admitted glyph')
            witnesses[key] = (shaped['units'], sequence)
    return witnesses


def scenario_masks(manifest, root, texts):
    """Rasterize independently shaped SFNT glyphs at their submitted phases."""
    policy, = manifest['environment']['native_capture']['font_raster_policies']
    rasterizer = policy['rasterizer']
    if rasterizer not in ('directwrite-3x1', 'fontations-skia-a8'):
        return None
    fonts = [{**font, 'path': str(root / relative_path(font['path']))} for font in manifest['fonts']]
    font_indices = {(font['sha256'], font['face_index']): i for i, font in enumerate(fonts)}
    ordinary = [text for text in texts if text.get('kind') != 'icon-font']
    shaped = _shaped_glyphs(manifest, root, fonts, font_indices, ordinary)
    specs = {}
    for text, expected in zip(ordinary, shaped, strict=True):
        content = text['display_content'].encode()
        for ink in text.get('ink_instances', []):
            left, top, right, bottom = ink['clip']
            if left >= right or top >= bottom or ink['paint_opacity'] == 0 or ink['color'][3] == 0:
                continue
            cluster = content[ink['byte_begin']:ink['byte_end']].decode()
            if cluster.isspace():
                continue
            source = ink['atlas_source']
            font = source['font']
            glyph_id = source['glyph_id']
            index = font_indices.get((font['sha256'], font['face_index']))
            if (index, ink['byte_begin'], glyph_id) not in expected:
                raise ProtocolError('submitted atlas glyph differs from the independently shaped UTF-8 cluster')
            if font['raster_policy'] != policy or source.get('phase_y', 0) != 0:
                raise ProtocolError('scenario glyph raster policy differs for ' + repr(cluster))
            specs[mask_identity(cluster, source)] = dict(font=index, glyph_id=glyph_id, phase=source['phase'],
                              physical_em=font['logical_pixel_size'] * source['display_scale'])
    if not specs:
        return rasterizer, {}
    return rasterizer, read_masks(manifest, root, rasterizer, specs, policy=policy, fonts=fonts)


def _nominal_horizontal_intervals(content, groups, glyphs, sha, units, priors):
    if len(glyphs)<2:
        return {}
    positions = {}
    pen = 0
    for byte,glyph,advance,x,y in glyphs:
        group = groups.get(byte)
        if group is None or x or y or advance<=0 or len(group['boxes'])!=1:
            return {}
        char = content[byte:group['byte_end']].decode()
        size = group.get('font_size')
        box = group['boxes'][0]
        if (len(char)!=1 or priors.get(sha+':'+char,{}).get('glyph_id')!=glyph or
                not isinstance(size,str) or not size.endswith('px') or
                positions and (byte!=previous_end or size!=previous_size or box['y']!=previous_y)):
            return {}
        measured_left = Fraction(box['x'])
        if (measured_left*64).denominator!=1:
            return {}
        advance_to_glyph = Fraction(pen,units)*Fraction(size[:-2])
        positions[byte] = measured_left-advance_to_glyph
        previous_end,previous_size,previous_y = group['byte_end'],size,box['y']
        pen += advance
    # Each observed LayoutUnit left edge bounds the origin of the entire
    # shaped run. Intersect those bounds before choosing any device phase.
    lower = max(positions.values())
    upper = min(positions.values())+Fraction(1,64)
    if lower>=upper:
        return {}
    return {byte:(lower-anchor,upper-anchor) for byte,anchor in positions.items()}


def browser_shaped_clusters(manifest, root, rows, priors, *, origin_intervals=None):
    """Identify non-nominal glyphs using actual UTF-16 layout fragments and locked faces."""
    fonts = [{**font, 'path': str(root / relative_path(font['path']))} for font in manifest['fonts']]
    indices = {font['sha256']: index for index, font in enumerate(fonts)}
    requests = {}
    node_runs = {}
    for node_id, node in {id(row['source']): row['source'] for row in rows}.items():
        text = node['actual']['text']
        content = text['content']
        style = node['style']
        if any(style.get(field, 'normal') != 'normal'
               for field in ('font-variant-ligatures', 'font-feature-settings', 'letter-spacing')):
            continue
        family = [name.strip(' "\'') for name in style['font-family'].split(',')]
        weight = int(style['font-weight'])
        faces = [indices[sha] for name in family if (sha := priors['web_fonts'].get((name, weight))) in indices]
        fragments = node['inline_text_nodes']
        if not fragments or not faces:
            continue

        utf16_to_utf8 = {0: 0}
        utf16 = utf8 = 0
        for character in content:
            utf16 += len(character.encode('utf-16-le')) // 2
            utf8 += len(character.encode())
            utf16_to_utf8[utf16] = utf8
        encoded = content.encode()
        groups = text['semantic_groups']
        node_runs[node_id] = (encoded, groups, [])
        for fragment in fragments:
            first = fragment['startCharacterIndex']
            last = first + fragment['numCharacters']
            if not 0 <= first < last or first not in utf16_to_utf8 or last not in utf16_to_utf8:
                raise ProtocolError('Chromium text fragment divides a UTF-16 scalar')
            start, end = utf16_to_utf8[first], utf16_to_utf8[last]
            members = [group for group in groups if start <= group['byte_begin'] < group['byte_end'] <= end]
            visible = [group for group in members if group['boxes']]
            if not visible:
                continue
            left = visible[0]['boxes'][0]['x']
            right = visible[-1]['boxes'][0]['x']
            rtl = left > right if left != right else any(
                unicodedata.bidirectional(c) in ('R', 'AL') for c in encoded[start:end].decode())
            spans = []
            for group in members:
                begin, finish = group['byte_begin'], group['byte_end']
                cluster = encoded[begin:finish].decode()
                face = next((index for index in faces if all(
                    c.isspace() or fonts[index]['sha256'] + ':' + c in priors for c in cluster)), None)
                if face is None:
                    continue
                if spans and spans[-1][0] == face and spans[-1][2] == begin:
                    spans[-1] = (face, spans[-1][1], finish)
                else:
                    spans.append((face, begin, finish))
            for face, begin, finish in spans:
                key = (face, content, begin, finish, rtl)
                requests[key] = dict(font=face, text=content, byte_start=begin, byte_end=finish, right_to_left=rtl)
                node_runs[node_id][2].append(key)

    shaped = read_shaped_runs(manifest, root, fonts, requests)
    plans = {}
    for node_id, (content, groups, runs) in node_runs.items():
        starts = {group['byte_begin'] for group in groups}
        ends = {group['byte_end'] for group in groups}
        group_starts = {group['byte_begin']:group for group in groups}
        for run in runs:
            face, _, start, limit, rtl = run
            sha = fonts[face]['sha256']
            units, glyphs = shaped[run]
            if origin_intervals is not None and not rtl and (intervals := _nominal_horizontal_intervals(
                    content,group_starts,glyphs,sha,units,priors)):
                origin_intervals.setdefault(node_id,{}).update(intervals)
            boundaries = sorted(({glyph[0] for glyph in glyphs} & starts & ends) | {start, limit})
            spans = {}
            for glyph in glyphs:
                interval = bisect_right(boundaries, glyph[0]) - 1
                spans.setdefault(interval, []).append(glyph)
            for interval, members in spans.items():
                begin, end = boundaries[interval:interval+2]
                if begin not in starts or end not in ends:
                    continue
                span = content[begin:end].decode()
                if span.isspace() or (len(members) == 1 and
                        priors.get(sha + ':' + span, {}).get('glyph_id') == members[0][1]):
                    continue
                placed = []
                pen = 0
                for _, glyph, advance, x, y in members:
                    placed.append((glyph, (pen+x)/units, y/units))
                    pen += advance
                plans.setdefault(node_id, []).append((begin, end, sha, placed))
    return plans


def browser_scenario_masks(manifest, root, glyphs):
    """Rasterize the independently resolved Web faces and observed placements."""
    policy, = manifest['environment']['native_capture']['font_raster_policies']
    rasterizer = policy['rasterizer']
    if rasterizer not in ('directwrite-3x1', 'fontations-skia-a8'):
        return None
    dpr=manifest['scope']['actual_dpr']
    fonts=[{**font,'path':str(root/relative_path(font['path']))} for font in manifest['fonts']]
    indices={font['sha256']:i for i,font in enumerate(fonts)}
    specs={}
    for source,size,origin,prior in glyphs:
        sha=source['actual_font_sha256'];scalar=source['content']
        if sha not in indices:
            raise ProtocolError('browser glyph has no independent locked face or cmap')
        for _,_,phase in browser_placements(rasterizer,origin,dpr,origin_interval=source.get('origin_interval')):
            specs[sha,scalar,prior['glyph_id'],size,phase]=dict(font=indices[sha],glyph_id=prior['glyph_id'],phase=phase,
                                               physical_em=size*dpr)
    return rasterizer,read_masks(manifest,root,rasterizer,specs,policy=policy,fonts=fonts) if specs else {}


def mask_identity(scalar, source):
    font = source['font']
    return (font['sha256'], font['face_index'], scalar, source.get('glyph_id'), font['logical_pixel_size'],
            source['display_scale'], source['phase'])


def glyph_content(text, ink):
    content = text.get('display_content', text['content']).encode()
    return content[ink['byte_begin']:ink['byte_end']].decode()


def scenario_origin(mask, source, bounds, dpr):
    if (mask.left != source['bearing_x'] or mask.top != -source['bearing_y'] or
            mask.width != source['coverage_width'] or mask.height != source['coverage_height']):
        raise ProtocolError('submitted glyph extent differs from the independently rasterized face')
    x, y = (bounds[name] * dpr for name in ('x', 'y'))
    if abs(x - round(x)) > 1/64 or abs(y - round(y)) > 1/64:
        raise ProtocolError('submitted unrotated glyph is not positioned on the capture device grid')
    return round(x) + source['padding'] - mask.left, round(y) + source['padding'] - mask.top


def scenario_ink_byte(mask, source, bounds, point, dpr):
    x, y = scenario_origin(mask, source, bounds, dpr)
    return mask.at(math.floor(point[0] * dpr) - x, math.floor(point[1] * dpr) - y)


@lru_cache(maxsize=4096)
def encoded_coverage(byte, color, rasterizer):
    from .color_metrics import srgb_to_linear

    coverage = byte / 255
    if byte in (0, 255):
        return coverage
    def canonical(value):
        high = value & 224
        return high | (high >> 3) | (high >> 6)
    r,g,b = (canonical(math.floor(channel * 255 + .5)) for channel in color)
    luma = canonical((r*54 + g*183 + b*19) >> 8) / 255
    inverse = 1 - luma
    srgb = rasterizer == 'directwrite-3x1'
    # The grayscale mask table receives Skia's 2.6 fixed-point gamma.
    gamma = 76 / 64
    back, front = srgb_to_linear((inverse, luma, 0))[:2] if srgb else (inverse**gamma, luma**gamma)
    weight = coverage + (1 - coverage) * coverage * back * (1 if srgb else .2)
    if abs(luma - inverse) > 1/256:
        linear = back * (1 - weight) + front * weight
        if srgb:
            encoded = 12.92 * linear if linear <= .0031308 else 1.055 * linear**(1/2.4) - .055
        else:
            encoded = linear**(1/gamma)
        weight = (encoded - inverse) / (luma - inverse)
    return math.floor(255 * min(1, max(0, weight)) + .5) / 255


def black_a8_ink(coverage_byte, alpha):
    """Return the integer source alpha written by the pinned black A8 blitter."""
    return math.floor(alpha*255+.5)*(coverage_byte+1)//256


def glyph_ink_coverage(byte, color, rasterizer, alpha):
    """Measure source coverage in the compositor's declared material-alpha units."""
    coverage=encoded_coverage(byte,color,rasterizer)
    if rasterizer in ('directwrite-3x1','fontations-skia-a8') and color==(0.,0.,0.) and 0<alpha<1:
        # The pinned black A8 path writes an integer source alpha before the
        # framebuffer blend. Keep the same units as the unmixing denominator.
        mask_byte=round(coverage*255)
        return black_a8_ink(mask_byte,alpha)/(255*alpha)
    return coverage


def read_masks(manifest, root, identity, specs, **inputs):
    # Each process has the same bounded input as the finite control producer.
    ordered=list(specs.items())
    result={}
    for start in range(0,len(ordered),384):
        result.update(_read_mask_batch(manifest,root,identity,dict(ordered[start:start+384]),**inputs))
    return result


def _witness_receipt(manifest, root, mode, inputs):
    work = root / 'out/demo-differential/control-witnesses' / uuid.uuid4().hex
    work.mkdir(parents=True)
    request = work / 'request.json'
    write_json(request, inputs)
    output = work / 'output'
    binary = root / relative_path(manifest['tools']['control_binary'])
    process([binary, '--' + mode, request, '--output', output], work / 'process', 60, failure_code=3)
    return read(output / (mode + '.json'))


def _read_mask_batch(manifest, root, identity, specs, **inputs):
    from .calibration import exact_fields

    receipt = exact_fields(_witness_receipt(manifest, root, 'glyph-witnesses',
                                           dict(rasterizer=identity, glyphs=list(specs.values()), **inputs)),
                           'rasterizer masks', 'glyph witness output')
    masks = receipt['masks']
    if receipt['rasterizer'] != identity or not isinstance(masks, list) or len(masks) != len(specs):
        raise ProtocolError('CPU witness set does not match the admitted glyphs')
    result = {}
    for key, entry in zip(specs, masks, strict=True):
        row = exact_fields(entry, 'left top width height r8', 'glyph witness mask')
        if (any(type(row[name]) is not int for name in ('left', 'top', 'width', 'height')) or
                not all(0 < row[name] <= 256 for name in ('width', 'height'))):
            raise ProtocolError('glyph witness extent is invalid')
        try:
            ink = bytes.fromhex(row['r8'])
        except (TypeError, ValueError) as error:
            raise ProtocolError('glyph witness is not encoded R8') from error
        if len(ink) != row['width'] * row['height'] or not any(ink):
            raise ProtocolError('glyph witness has no admitted outline coverage')
        result[key] = GlyphWitness(row['left'], row['top'], row['width'], row['height'], ink)
    return result


def icon_layers(cell, dpr):
    from .formal_icon_source import resource

    entry, _, _, cmap = resource(cell['content'])
    x, phase_x = divmod(math.floor(4 * cell['rect']['x'] * dpr + .5), 4)
    y, phase_y = divmod(math.floor(4 * cell['rect']['y'] * dpr + .5), 4)
    em = cell['font_size'] * dpr
    return [((cmap[layer['codepoint']], em, phase_x, phase_y), x, y, layer['opacity']) for layer in entry['layers']]


def build_icons(manifest, root, cells):
    native_capture = manifest['environment']['native_capture']
    if native_capture.get('icon_rasterizer') != 'skia-svg-a8':
        return None
    dpr = manifest['scope']['actual_dpr']
    specs = {}
    for cell in cells:
        if cell['kind'] != 'icon':
            continue
        for key, *_ in icon_layers(cell, dpr):
            glyph, em, phase_x, phase_y = key
            specs[key] = dict(glyph_id=glyph, physical_em=em, phase=phase_x, phase_y=phase_y)
    return read_masks(manifest, root, 'skia-svg-a8', specs)


def quarter_icon_key(ink):
    from .formal_icon_source import official, single_path_for_glyph

    _, source_manifest, _ = official()
    source = ink['atlas_source']
    font = source['font']
    glyph = source['glyph_id']
    em = font['logical_pixel_size'] * source['display_scale']
    if (not source.get('svg_viewport_origin') or source['phase'] != 0 or source.get('phase_y', 0) != 0 or
            font['sha256'] != source_manifest['outline_container_sha256'] or font['face_index'] != 0 or
            font['source'] != 'bundled-icon' or font['raster_policy']['rasterizer'] != 'skia-svg-a8' or
            tuple(ink['color'][:3]) != (0, 0, 0) or ink['color'][3] * ink['paint_opacity'] != .25 or
            not 0 < em <= 256 or em != int(em) or not single_path_for_glyph(glyph)):
        return None
    return glyph, em


def quarter_icon_masks(manifest, root, texts):
    environment = manifest['environment']
    capture = environment['native_capture']
    if (environment.get('native',{}).get('backend') not in ('vulkan','direct3d12','d3d12') or
            capture.get('icon_rasterizer')!='skia-svg-a8' or capture.get('framebuffer_format')!='BGRA8_UNORM'):
        return {}
    specs = {}
    for text in texts:
        if text.get('kind')!='icon-font':
            continue
        for ink in text.get('ink_instances',[]):
            if (key := quarter_icon_key(ink)) is not None:
                glyph, em = key
                specs[key] = dict(glyph_id=glyph, physical_em=em, phase=0, phase_y=0)
    return read_masks(manifest, root, 'skia-svg-a8', specs) if specs else {}


def layout_icon_key(ink):
    from .formal_icon_source import official, single_path_for_glyph

    _, source_manifest, _ = official()
    source = ink['atlas_source']
    font = source['font']
    em = font['logical_pixel_size'] * source['display_scale']
    if (source.get('svg_viewport_origin') is not True
            or ink.get('rotation_degrees') != 0
            or font['sha256'] != source_manifest['outline_container_sha256'] or font['face_index'] != 0
            or font['source'] != 'bundled-icon' or font['raster_policy']['rasterizer'] != 'skia-svg-a8'
            or not 0 < em <= 128):
        return None
    phase = source['phase'], source['phase_y']
    if any(type(value) is not int or not 0 <= value <= 3 for value in phase):
        return None
    key = source['glyph_id'], em, *phase
    if source.get('svg_layout_snap') is True:
        return key
    if source.get('svg_layout_snap') is False and single_path_for_glyph(source['glyph_id']):
        return (*key, False)
    return None


def layout_icon_masks(manifest, root, texts, *, reference_keys=()):
    if manifest['environment']['native_capture'].get('icon_rasterizer') != 'skia-svg-a8':
        return {}
    keys = dict.fromkeys(reference_keys)
    for text in texts:
        if text.get('kind') != 'icon-font':
            continue
        for ink in text.get('ink_instances', ()):
            if (key := layout_icon_key(ink)) is not None:
                keys[key] = None
    specs = {}
    for key in keys:
        glyph, em, x, y = key[:4]
        specs[key] = dict(glyph_id=glyph, physical_em=em, phase=x, phase_y=y, layout_snap=len(key) == 4)
    return read_masks(manifest, root, 'skia-svg-a8', specs) if specs else {}


def place_layout_icon(masks, ink, bounds, dpr):
    mask = masks.get(layout_icon_key(ink))
    if mask is None:
        return None
    source = ink['atlas_source']
    pad = source['padding']
    if (source['display_scale'] != dpr or
            abs(bounds['width']*dpr - mask.width - 2*pad) > 1e-6 or
            abs(bounds['height']*dpr - mask.height - 2*pad) > 1e-6 or
            any(abs(value-round(value)) > 1/64 for value in (bounds['x']*dpr,bounds['y']*dpr))):
        return None
    return mask, *scenario_origin(mask, source, bounds, dpr)


def verified_quarter_icon_tie(coverage,observed):
    # Chromium rounds the destination gray. Vulkan's BGRA8 black source-over
    # rounds the source contribution; only exact half codes can differ.
    if coverage % 4 != 2:
        return None
    web=(255-(coverage+1)//4,)*3
    native=(255-(coverage+2)//4,)*3
    return web if observed==(web,native) else None


def place_icon(masks, cell, dpr):
    return [(masks[key], x, y, opacity) for key, x, y, opacity in icon_layers(cell, dpr)]


def icon_ink_at(layers, x, y):
    coverage = 0.
    for mask, left, top, opacity in layers:
        alpha = opacity * mask.at(x-left, y-top) / 255
        coverage = alpha + coverage * (1-alpha)
    return True if coverage == 1 else False if coverage == 0 else None


def placement(identity, origin, dpr):
    physical_x, physical_y = (value * dpr for value in origin)
    y = math.floor(physical_y + .5)
    if identity == 'directwrite-3x1':
        x, phase = divmod(math.floor(4 * physical_x + .5), 4)
    else:
        x, phase = math.floor(physical_x + .5), 0
    return x,y,phase


def browser_placements(rasterizer, origin, dpr, *, origin_interval=None):
    # Chromium's horizontal DOM Range left edge floors the shaped float to a
    # LayoutUnit. Enumerate only the raster phases in that half-open CSS cell.
    phases=4 if rasterizer=='directwrite-3x1' else 1
    left,baseline=origin
    if origin_interval is None:
        first=math.floor(left*dpr*phases+.5)
        stop=math.ceil((left+1/64)*dpr*phases+.5)
    else:
        lower,upper = origin_interval
        scale = Fraction(dpr)*phases
        first = math.floor((Fraction(left)+lower)*scale+Fraction(1,2))
        stop = math.ceil((Fraction(left)+upper)*scale+Fraction(1,2))
    y=math.floor(baseline*dpr+.5)
    for ordinal in range(first,max(first+1,stop)):
        x,phase=divmod(ordinal,phases)
        yield x,y,phase


def place_browser(witnesses, source, size, origin, dpr):
    rasterizer,masks=witnesses
    face=source['actual_font_sha256'];scalar=source['content'];glyph=source['glyph_id']
    try:
        return tuple((masks[face,scalar,glyph,size,phase],x,y)
                     for x,y,phase in browser_placements(rasterizer,origin,dpr,origin_interval=source.get('origin_interval')))
    except KeyError as error:
        raise ProtocolError('browser source has no independent layout-cell glyph witness') from error


def place(witnesses, source, size, origin, dpr):
    identity, masks = witnesses
    x,y,phase=placement(identity,origin,dpr)
    key = source['actual_font_sha256'], source['content'], size, phase
    try:
        return masks[key], x, y
    except KeyError as error:
        raise ProtocolError('control source has no independent glyph witness') from error
