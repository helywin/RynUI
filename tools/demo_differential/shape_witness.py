"""Source-only physical samples for locked rounded fills and borders."""
from __future__ import annotations

import base64
import hashlib
import io
import math
import struct
import uuid
from functools import lru_cache

from .adapters import process
from .protocol import ProtocolError, read, relative_path
from .regions import _is_window_paint
from .reporting import write_json
from .shape_blend_witness import (_hard_backdrop_source, bind_blends, bind_button_outlines, bind_clear_outlines,
                                  bind_hard_shadow_backdrops, neutral_shadow_contribution_matches, observed_focus_halo)


def shape_request(row, dpr):
    if row['alpha'] != 1 or row['opacity'] != 1:
        return None
    kind = row['kind']
    if kind not in ('fill', 'outline', 'border'):
        return None
    bounds = row['bounds']
    radii = row['radii']
    if kind == 'fill' and row['side'] in ('native', 'web'):
        if isinstance(radii, (list, tuple)):
            if len(set(radii)) != 1:
                return None
            radii = radii[0]
        radius = radii
        width = offset = 0
    elif row['side'] == 'native' and kind == 'outline':
        width = row['width']
        offset = row['offset_width']
        radius = radii
    elif row['side'] == 'web' and kind == 'border' and len(set(radii)) == len(set(row['widths'])) == 1:
        width = row['widths'][0]
        offset = 0
        radius = radii[0] - width
        bounds = dict(x=bounds['x'] + width, y=bounds['y'] + width,
                      width=bounds['width'] - 2 * width, height=bounds['height'] - 2 * width)
    else:
        return None
    if radius <= 0 or (kind != 'fill' and width <= 0) or offset < 0 or min(bounds['width'], bounds['height']) <= 0:
        return None
    x, y, w, h, radius, width, offset = (
        value * dpr for value in (bounds['x'], bounds['y'], bounds['width'], bounds['height'], radius, width, offset))
    # The physical source has to survive normalization without a phase change.
    if not all(value * 4 == round(value * 4) for value in (x, y, w, h, radius, width, offset)):
        return None
    outset = width + offset
    pad = math.ceil(outset) + 2
    dx, dy = math.floor(x) - pad, math.floor(y) - pad
    px, py = x - dx, y - dy
    # The rasterizer caps the drawn mask with its one-pixel guard.
    # Normalization padding is outside that mask.
    if (outset > 32 or radius > 256 or px + w > 512 or py + h > 512 or
            any(math.ceil(start + span + outset + 1) - math.floor(start - outset - 1) > 512
                for start, span in ((px,w),(py,h)))):
        return None
    dark = sum(component * weight for component, weight in zip(row['color'], (.2126, .7152, .0722))) < .5
    return (kind, px, py, w, h, radius, width, offset, dark), (dx, dy)


def edge_samples(entry):
    if not isinstance(entry, dict) or set(entry) != {'coverage_extent', 'edges'}:
        raise ProtocolError('malformed CPU rounded witness')
    extent, samples = entry['coverage_extent'], entry['edges']
    if (not isinstance(extent, list) or len(extent) != 4 or any(type(value) is not int for value in extent)
            or not isinstance(samples, list)):
        raise ProtocolError('invalid CPU rounded witness extent')
    x, y, width, height = extent
    if min(x, y) < 0 or not 0 < width <= 512 or not 0 < height <= 512 or max(x + width, y + height) > 576:
        raise ProtocolError('CPU rounded witness exceeds its aperture')
    result = {}
    for pixel in samples:
        if (not isinstance(pixel, list) or len(pixel) != 3 or any(type(value) is not int for value in pixel)
                or not x <= pixel[0] < x + width or not y <= pixel[1] < y + height or not 0 < pixel[2] < 255
                or tuple(pixel[:2]) in result):
            raise ProtocolError('invalid or duplicate CPU rounded witness sample')
        result[tuple(pixel[:2])] = pixel[2] / 255
    return result


def shadow_group_request(rows, dpr):
    source = rows[0]['source']
    fact = source.get('isolated_shadow_group')
    if fact is None:
        return None
    if (not isinstance(fact, dict) or fact.get('source') != 'Chromium LayerTree.snapshotCommandLog' or
            not isinstance(fact.get('layer_id'), str) or not fact['layer_id'].isdigit() or
            fact.get('bounds') != source['actual']['bounds']):
        raise ProtocolError('invalid Chromium isolated shadow source')
    if (not 2 <= len(rows) <= 4 or any(row['kind'] != 'shadow' or row['color'] != (0, 0, 0) or
            row['bounds'] != rows[0]['bounds'] or row['clips'] or row['opacity'] != 1 or
            not row.get('knockout') or row.get('caster_inset') != 1 or
            any(opacity != 1 for _, opacity in row['groups']) for row in rows)):
        return None
    if (fact.get('shadows') != [dict(spread=row['spread'], offset=list(row['offset'])) for row in rows]
            or any(row['radii'] != fact.get('radius') for row in rows)):
        raise ProtocolError('Chromium isolated shadow draw differs from its actual CSS source')
    box = rows[0]['bounds']
    x, y, w, h = [box[key] * dpr for key in ('x', 'y', 'width', 'height')]
    radius = fact['radius'] * dpr
    values = tuple((row['offset'][0] * dpr, row['offset'][1] * dpr, row['blur'] * dpr,
                    row['spread'] * dpr, row['alpha']) for row in rows)
    if (not all(v * 4 == round(v * 4) for v in (x, y, w, h, radius)) or radius <= dpr or
            any(not 0 < blur <= 64 or abs(spread) > 32 or max(abs(ox), abs(oy)) > 64 or not 0 < alpha < 1 or
                radius + spread <= 0 for ox, oy, blur, spread, alpha in values)):
        return None
    pad = math.ceil(max(2 + max(abs(ox), abs(oy)) + abs(spread) + 2 * blur
                        for ox, oy, blur, spread, _ in values))
    left, top = math.floor(x) - pad, math.floor(y) - pad
    width, height = math.ceil(x + w) - left + pad, math.ceil(y + h) - top + pad
    if max(width, height) > 1024:
        return None
    return ((x - left, y - top, w, h, radius, dpr, width, height, values), (left, top))


@lru_cache(maxsize=16)
def _placed_shadow_pixels(image_module, encoded, fingerprint, size, crop):
    try:
        png = base64.b64decode(encoded,validate=True)
        if len(png)>65536 or hashlib.sha256(png).hexdigest()!=fingerprint:
            raise ValueError('placed shadow PNG digest differs')
        with image_module.open(io.BytesIO(png)) as picture:
            if picture.format!='PNG' or picture.mode!='RGB' or picture.size!=size:
                raise ValueError('placed shadow device RGB8 extent differs')
            return picture.crop(crop).tobytes()
    except (OSError,ValueError) as error:
        raise ProtocolError('invalid independent Chromium placed shadow') from error


def _placed_shadow_control(image_module, source, metrics, *, child=None, tail=0):
    group = source['isolated_shadow_group']
    receipt = child['opaque_outline_surface'] if child else group
    control = receipt.get('placed_shadow_control')
    if control is None or image_module is None:
        return None
    dpr = metrics['dpr']
    placement = group.get('raster_placement')
    fields = {'source','caster','radius','shadow','placement','png','sha256'}
    if child:
        fields.add('outline')
    if (not isinstance(control,dict) or set(control)!=fields or
            control['source']!='independent Chromium placed shadow' or control['caster']!=group['bounds'] or
            control['radius']!=group['radius'] or control['shadow']!=source['style']['box-shadow'] or
            control['placement']!=placement or not isinstance(placement,dict) or
            set(placement)!={'bounds','scale','translation'} or placement['bounds']!=group.get('compositor_bounds') or
            placement['scale']!=[dpr,dpr] or not isinstance(control['png'],str) or len(control['png'])>87384):
        raise ProtocolError('placed shadow source disagrees with actual compositor or CSS')
    surface = placement['bounds']
    axes = 'x','y','width','height'
    if not isinstance(surface,dict) or set(surface)!=set(axes) or any(
            type(value) not in (int,float) or not math.isfinite(value) for value in surface.values()):
        raise ProtocolError('invalid measured shadow compositor bounds')
    translation = [surface[key]*dpr%1 for key in ('x','y')]
    if placement['translation']!=translation or not any(translation):
        raise ProtocolError('placed shadow transform lost its measured pixel phase')
    bounds = group['bounds']
    if child:
        bounds = receipt['bounds']
        style = receipt['geometry']
        expected = dict(bounds=bounds,radius=style['radius'],stroke=style['stroke'],color=style['color'],
                        shadow=child['style']['box-shadow'])
        backdrop = receipt['popup_backdrop']
        if (control['outline']!=expected or receipt['layer_id']!=group['layer_id'] or
                backdrop['node']!=source['backend_node_id'] or group['white_fill_command']>=backdrop['last_command']):
            raise ProtocolError('placed outline is outside its measured shadow surface or paint order')
    x,y,width,height = (bounds[key] for key in axes)
    crop = (math.floor(x*dpr),math.floor(y*dpr),math.ceil((x+width)*dpr),math.ceil((y+height+tail)*dpr))
    size = metrics['pixel_width'],metrics['pixel_height']
    if not (0<=crop[0]<crop[2]<=size[0] and 0<=crop[1]<crop[3]<=size[1]):
        raise ProtocolError('placed shadow caster is outside its device aperture')
    pixels = _placed_shadow_pixels(image_module,control['png'],control['sha256'],size,crop)
    return pixels,crop[2]-crop[0],crop[3]-crop[1]


def placed_caster_witness(image_module, source, bounds, metrics):
    sample = _placed_shadow_control(image_module,source,metrics)
    if sample is None:
        return None
    rgb,width,height = sample
    red = rgb[::3]
    if red!=rgb[1::3] or red!=rgb[2::3]:
        raise ProtocolError('placed black shadow over white is not neutral')
    positions = tuple(round(bounds[key]*metrics['dpr']) for key in ('x','y'))
    return red.translate(bytes(reversed(range(256)))),width,height,positions


def _placed_outline_witness(image_module, stack, inventory, metrics):
    shadow,fill,_ = stack
    child = fill['source']
    receipt = child['opaque_outline_surface']
    if receipt.get('placed_shadow_control') is None:
        return None
    parent = receipt['popup_backdrop']['node']
    owners = [row['source'] for row in inventory if row['kind']=='fill' and
              row['source'].get('backend_node_id')==parent and row['source'].get('isolated_shadow_group')]
    if len(owners)!=1:
        raise ProtocolError('placed outline requires one observed parent shadow')
    return _placed_shadow_control(image_module,owners[0],metrics,child=child,tail=shadow['offset'][1])


def _shared_shadow_geometry(row):
    return (row['bounds'], row['radii'], row['caster_inset'], list(row['offset']), row['blur'], row['spread'],
            struct.pack('<f', row['alpha']))


def _shadow_outline_nodes(source):
    members = source.get('outline_prefix_members')
    if members is None:
        return frozenset()
    clip = source.get('clip_command')
    if not isinstance(members,list) or not 1<=len(members)<=32 or type(clip) is not int:
        raise ProtocolError('invalid Chromium outline prefix')
    nodes,commands = set(),set()
    for member in members:
        if not isinstance(member,dict) or set(member)!={'node','command'}:
            raise ProtocolError('invalid Chromium outline prefix member')
        node,command = member['node'],member['command']
        if (type(node) is not int or node<=0 or type(command) is not int or not 0<command<clip or
                node in nodes or command in commands):
            raise ProtocolError('invalid Chromium outline prefix order or identity')
        nodes.add(node)
        commands.add(command)
    return frozenset(nodes)


def _shadow_svg_prefix_members(source, bounds):
    members = source.get('svg_prefix_members')
    if members is None:
        return {}
    outlines = {row['node']: row['command'] for row in (source.get('outline_prefix_members') or ())}
    if not isinstance(members, list) or not 1 <= len(members) <= len(outlines):
        raise ProtocolError('invalid Chromium shadow prefix SVG membership')
    result = {}
    dx = bounds['x'] - source['bounds']['x']
    dy = bounds['y'] - source['bounds']['y']
    for member in members:
        if not isinstance(member, dict) or set(member) != {'node', 'backing', 'command', 'alpha', 'viewport'}:
            raise ProtocolError('invalid Chromium shadow prefix SVG member')
        node, backing, command, alpha, viewport = (member[field] for field in
                                                    ('node', 'backing', 'command', 'alpha', 'viewport'))
        if (type(node) is not int or node <= 0 or node in result or type(backing) is not int or
                backing not in outlines or node in outlines or type(command) is not int or
                command != outlines[backing] + 6 or command + 3 >= source['clip_command'] or
                type(alpha) is not int or not 0 < alpha < 255 or not isinstance(viewport, dict) or
                set(viewport) != {'x', 'y', 'width', 'height'} or
                any(type(value) not in (int, float) or not math.isfinite(value) for value in viewport.values()) or
                not 0 < viewport['width'] == viewport['height'] <= 128):
            raise ProtocolError('invalid Chromium shadow prefix SVG order, bounds or identity')
        result[node] = backing, alpha, dict(viewport, x=viewport['x'] + dx, y=viewport['y'] + dy)
    return result


def _common_paint_targets(rows):
    targets = set(rows[0]['source'].get('owner_targets', ()))
    for row in rows[1:]:
        targets.intersection_update(row['source'].get('owner_targets', ()))
    return targets


def _native_shadow_group(web_rows, native_layers, web_sample_root, sample):
    if web_sample_root is None or not all(_is_window_paint(row,web_sample_root) for row in web_rows):
        return ()
    owners = _common_paint_targets(web_rows) - {sample}
    if not owners:
        return ()
    geometry = [_shared_shadow_geometry(row) for row in web_rows]
    width = len(web_rows)
    matches = []
    for start, row in enumerate(native_layers):
        if row['kind'] != 'shadow' or not owners.intersection(row['source'].get('owner_targets', ())):
            continue
        rows = native_layers[start:start + width]
        if len(rows) == width and all(
                item['kind'] == 'shadow' and item.get('knockout') and item.get('shadow_filter') == 1 and
                item['color'] == (0, 0, 0) and item['opacity'] == 1 and not item['groups'] and
                _is_window_paint(item,web_sample_root) for item in rows):
            if owners.intersection(_common_paint_targets(rows)) and [_shared_shadow_geometry(item) for item in rows] == geometry:
                matches.append(rows)
    return matches[0] if len(matches) == 1 else ()


def _single_native_shadow_draw(rows, native_stack):
    members = [row['source'].get('submitted_membership', ()) for row in rows]
    if any(len(items) != 1 or items[0].get('coverage_role', 0) != 0 for items in members):
        return False
    command = members[0][0]['command']
    commands = native_stack['commands']
    if not 0 <= command < len(commands):
        return False
    draw = commands[command]
    return (draw['kind'] == 2 and draw['count'] == len(rows) and
            all(items[0]['command'] == command and items[0]['instance'] == index and
                row['source']['packed_index'] == draw['first'] + index
                for index,(row,items) in enumerate(zip(rows,members,strict=True))))


def _shadow_prefix_clips(source, bounds, dpr):
    if 'prefix_text_clips' not in source:
        return None
    clips = source['prefix_text_clips']
    command = source.get('clip_command')
    if (not isinstance(clips, list) or type(command) is not int or 4+4*len(clips)!=command or
            'clear_prefix_bottom' not in source):
        raise ProtocolError('invalid Chromium shadow prefix clip sequence')
    dx = bounds['x'] - source['bounds']['x']
    dy = bounds['y'] - source['bounds']['y']
    edges = 'left','top','right','bottom'
    physical = []
    for clip in clips:
        if (not isinstance(clip,dict) or clip.keys()!=set(edges) or
                any(type(clip[key]) not in (float,int) or not math.isfinite(clip[key]) for key in edges) or
                clip['left']>=clip['right'] or clip['top']>=clip['bottom'] or
                clip['top']<source['clear_prefix_bottom']):
            raise ProtocolError('invalid Chromium shadow prefix clip')
        physical.append(tuple((clip[key]+offset)*dpr for key,offset in zip(edges,(dx,dy,dx,dy),strict=True)))
    return tuple(physical)


def _shadow_prefix_text_members(source, clips):
    if 'prefix_text_members' not in source:
        return None
    members = source['prefix_text_members']
    if not isinstance(members,list) or clips is None or len(members)!=len(clips) or all(m is None for m in members):
        raise ProtocolError('invalid Chromium shadow prefix text membership')
    for index,member in enumerate(members):
        if member is not None and (
                not isinstance(member,dict) or member.keys()!={'node','command','alpha'} or
                type(member['node']) is not int or member['node']<=0 or type(member['command']) is not int or
                member['command']!=5+4*index or type(member['alpha']) is not int or not 0<member['alpha']<=255):
            raise ProtocolError('invalid Chromium shadow prefix text command')
    return tuple(zip(clips,members,strict=True))


def _shadow_clear_corner_mask(source, dpr):
    receipt = source.get('clear_corner_prefix')
    if receipt is None:
        return None
    logical_radius = source.get('radius')
    command = source.get('clip_command')
    if type(logical_radius) not in (int,float) or type(command) is not int:
        raise ProtocolError('Chromium clear corner prefix lacks its caster source')
    radius = logical_radius*dpr
    if not 1<=radius<=32 or radius!=int(radius):
        raise ProtocolError('Chromium clear corner prefix has a different physical radius')
    count = 4*int(radius)**2
    if (not isinstance(receipt,dict) or receipt.get('source')!='Chromium LayerTree.replaySnapshot' or
            type(receipt.get('before_command')) is not int or receipt['before_command']!=command-1 or
            receipt.get('scale')!=2*dpr or type(receipt.get('radius_px')) is not int or receipt['radius_px']!=radius or
            not isinstance(encoded:=receipt.get('mask'),str) or len(encoded)!=4*((count+2)//3)):
        raise ProtocolError('Chromium clear corner prefix does not bind the shadow commands')
    try:
        mask = base64.b64decode(encoded,validate=True)
    except ValueError as error:
        raise ProtocolError('invalid Chromium clear corner prefix bytes') from error
    if (len(mask)!=count or set(mask)-{0,1} or not any(mask) or
            hashlib.sha256(mask).hexdigest()!=receipt.get('sha256')):
        raise ProtocolError('invalid Chromium clear corner prefix mask')
    return mask


def _white_popup_fill(shadows, layers, *, web, sample=None):
    source = shadows[0]['source']
    owners = _common_paint_targets(shadows) - {sample}
    last = next(i for i, row in enumerate(layers) if row is shadows[-1])
    start = last + 1 - len(shadows)
    if not owners or last+1>=len(layers) or any(layers[start+i] is not row for i,row in enumerate(shadows)):
        return None
    fill = layers[last+1]
    if (fill['kind'] != 'fill' or fill['alpha'] != 1 or fill['opacity'] != 1 or fill['color'] != (1,)*3 or
            fill['bounds'] != shadows[0]['bounds'] or fill['clips'] or fill['groups'] != shadows[0]['groups'] or
            not owners.intersection(fill['source']['owner_targets']) or
            not web and fill['source'].get('window_layer') is not True):
        return None
    radii = fill['radii'] if web else (fill['radii'],)*4
    if not isinstance(radii, (tuple,list)) or tuple(radii) != (shadows[0]['radii'],)*4:
        return None
    if web and (fill['source'] is not source or type(source['isolated_shadow_group'].get('white_fill_command')) is not int or
                source['isolated_shadow_group']['white_fill_command'] <= 0):
        return None
    return fill


def _shadow_plane(output, entry, name, size):
    if not isinstance(entry, dict) or entry.get('path') != name:
        raise ProtocolError('CPU shadow witness names differ from the bounded request')
    path = output / name
    if not path.is_file() or path.stat().st_size != size:
        raise ProtocolError('CPU shadow witness alpha extent differs')
    plane = path.read_bytes()
    if hashlib.sha256(plane).hexdigest() != entry.get('sha256'):
        raise ProtocolError('CPU shadow witness alpha bytes differ')
    return plane


class ShapeWitnesses:
    def __init__(self, manifest, root, *, outline_controls=None, image_module=None):
        self.manifest = manifest
        self.root = root
        self.binary = root / relative_path(manifest['tools']['control_binary'])
        self.image_module = image_module
        self.samples = {}
        self.shared = {}
        self.blend_samples = {}
        self.shadow_groups = {}
        self.shadow_opaque = {}
        self.shadow_grouped = {}
        self.shadow_sources = {}
        self.native_shadow_apertures = {}
        self.native_shadow_layers = {}
        self.native_halo_apertures = {}
        self.native_button_outlines = {}
        self.native_outline_readbacks = {}
        self.d3d12_opacity_codes = {}
        self.d3d12_svg_codes = {}
        environment = manifest.get('environment', {})
        native = environment.get('native', {})
        capture = environment.get('native_capture', {})
        web = environment.get('web', {})
        d3d12_bgra8 = (native.get('backend', '').lower() in ('d3d12', 'direct3d12') and
                      capture.get('framebuffer_format') == 'BGRA8_UNORM')
        self.split_coverage = (native.get('backend') == 'vulkan' and
                               native.get('gpu', {}).get('driver_name') == 'llvmpipe' and
                               capture.get('framebuffer_format') == 'BGRA8_UNORM')
        chromium = web.get('version') == '141.0.7390.37'
        self.opacity_surface_rgb8 = chromium and (self.split_coverage or d3d12_bgra8)
        rasterization = web.get('actual_gpu', {}).get('feature_status', {}).get('rasterization')
        self.flat_black_rgb8 = chromium and d3d12_bgra8 and rasterization == 'disabled_software'
        self.paired_shadow_rgb8 = chromium and self.split_coverage and rasterization == 'disabled_software'
        self.fractional_translucent_outline = (self.flat_black_rgb8 and
            capture.get('shape_rasterizer') == 'skia-rounded-coverage')
        self.outline_controls = (outline_controls if chromium and rasterization == 'disabled_software' and
            (self.split_coverage or self.fractional_translucent_outline) else None)

    def blend_pixels(self, inventories, dpr):
        integral_focus = (dpr==1 and self.paired_shadow_rgb8 and
            self.manifest['environment']['native_capture'].get('shape_rasterizer')=='skia-rounded-coverage')
        read_native_outline = self._native_outline if (
            integral_focus or dpr==1.5 and self.fractional_translucent_outline) else None
        pixels = bind_blends(inventories, dpr, self.root, self.binary, self.blend_samples,
                             split_coverage=self.split_coverage, isolated_opacity=self.opacity_surface_rgb8,
                             fractional_outline=self.fractional_translucent_outline,
                             outline_controls=self.outline_controls, read_native_outline=read_native_outline)
        if dpr==1.5 and self.fractional_translucent_outline and self.outline_controls:
            def placed_outline(stack):
                return _placed_outline_witness(self.image_module,stack,inventories[0],self.manifest['environment']['metrics'])

            bind_button_outlines(pixels,inventories,self.outline_controls,self._native_button_outline,
                                 read_placed=placed_outline)
            bind_clear_outlines(pixels,inventories,self.outline_controls,self._native_outline)
        return pixels

    def _native_outline(self, rows, *, popup=()):
        from .native_shadow_witness import capture_rounded_outline

        focus = len(rows)==3
        source = [row['source'] for row in rows]
        effects = [p['actual'] for p in source]
        fill = effects[-2]
        owners = [p.get('owner') for p in source]
        members = [p.get('submitted_membership',[]) for p in source]
        if (owners[0] is None or any(owner!=owners[0] for owner in owners) or
                any(len(m)!=1 or m[0].get('composition_group_path') for m in members) or
                [p.get('effect_kind') for p in effects]!=([6,0,2] if focus else [0,2]) or
                any(p.get('translation')!=[0,0] or p.get('paint_present') or p.get('path_present') for p in effects)):
            return None
        order = [(m[0]['command'],m[0]['instance']) for m in members]
        if order!=sorted(set(order)):
            return None
        guard = 2 if focus else 0
        if focus:
            halo = effects[0]
            if halo.get('shadow_filter')!=1 or halo.get('shadow_caster_inset')!=1:
                return None
            box,radius=halo['bounds'],halo['radius']
        else:
            bounds=fill['bounds']
            box=dict(x=bounds['x']-.5,y=bounds['y']-.5,width=bounds['width']+1,height=bounds['height']+1)
            radius=fill['radius']+.5
        coords = tuple(box[axis] for axis in ('x','y','width','height'))
        limits = self.manifest['environment']['metrics']
        dpr = limits['dpr']
        if any(v*dpr!=round(v*dpr) for v in coords):
            return None
        x,y,w,h=coords
        if x<guard or y<guard or x+w+guard>limits['logical_width'] or y+h+guard>limits['logical_height']:
            return None
        for p in effects:
            if 'clip' not in p:
                return None
            clip=p['clip']
            if clip is not None and (clip['x']>x-guard or clip['y']>y-guard or
                                     clip['x']+clip['width']<x+w+guard or clip['y']+clip['height']<y+h+guard):
                return None
        popup_layers = ()
        popup_key = ()
        if popup:
            caster = popup[0]['source']['actual']['bounds']
            caster_coords = tuple(caster[axis] for axis in ('x','y','width','height'))
            # The control interleaves opaque caster fills. Keep the outline
            # aperture outside those fills and their raster guard.
            separated = caster['y'] >= y+h+3 or caster['y']+caster['height'] <= y-3
            if (not separated or caster['y']<0 or caster['y']+caster['height']>limits['logical_height'] or
                    caster['x']<0 or caster['x']+caster['width']>limits['logical_width'] or
                    any(row['source']['actual']['bounds']!=caster for row in popup)):
                return None
            caster_radius = popup[0]['radii']
            shadows = tuple((*row['offset'],row['blur'],row['spread'],row['alpha']) for row in popup)
            popup_layers = tuple((caster,caster_radius,shadow,(0,)*3) for shadow in shadows)
            popup_key = caster_coords,caster_radius,shadows
        key=coords,radius,focus,popup_key
        if key not in self.native_outline_readbacks:
            self.native_outline_readbacks[key] = capture_rounded_outline(
                self.manifest,self.root,self.binary,box,radius,focus=focus,popup=popup_layers)
        return self.native_outline_readbacks[key]

    def _native_button_outline(self, width, height, radius, color, *, layout_offset=None):
        from .native_shadow_witness import capture_button_outline

        key = width,height,radius,color,layout_offset
        if key not in self.native_button_outlines:
            self.native_button_outlines[key] = capture_button_outline(
                self.manifest,self.root,self.binary,width,height,radius,color,layout_offset=layout_offset)
        return self.native_button_outlines[key]

    def d3d12_opacity_palette(self, activation_key, *, transparent_ink=False):
        from .native_shadow_witness import capture_opacity_palette

        key = activation_key,transparent_ink
        if key not in self.d3d12_opacity_codes:
            activation, = struct.unpack('<f', activation_key)
            self.d3d12_opacity_codes[key] = capture_opacity_palette(
                self.manifest, self.root, self.binary, activation, transparent_ink=transparent_ink)
        return self.d3d12_opacity_codes[key]

    def d3d12_svg_palette(self, opacity, *, backdrop=255):
        from .native_shadow_witness import capture_svg_alpha_codes

        key = backdrop, struct.pack('<f', opacity)
        if key not in self.d3d12_svg_codes:
            self.d3d12_svg_codes[key] = capture_svg_alpha_codes(self.manifest, self.root, self.binary,
                                                               backdrop=backdrop, opacity=opacity)
        return self.d3d12_svg_codes[key]

    def bind_shadow_groups(self, layers, dpr, *, native_layers=(), native_rasterizer=None, native_origin=None,
                           native_overlap_limit=None, web_sample_root=None, sample=None, native_stack=None):
        if dpr==1 and self.paired_shadow_rgb8 and native_rasterizer=='skia-rounded-coverage':
            bind_hard_shadow_backdrops(layers,native_layers,self.root,self.binary,self.blend_samples)
        owned = {}
        for row in layers:
            if row['kind'] in ('shadow', 'inset-shadow') and row['source'].get('isolated_shadow_group'):
                owned.setdefault(row['source']['source_material_id'], []).append(row)
        inputs = [(rows, request) for rows in owned.values()
                  if (request := shadow_group_request(rows, dpr)) is not None]
        needed = list(dict.fromkeys(spec for _,(spec,_) in inputs if spec not in self.shadow_groups))
        for start in range(0, len(needed), 8):
            self._shadow_batch(needed[start:start+8])
        white_groups = []
        for rows, (spec, shift) in inputs:
            witness = self.shadow_groups[spec], spec[6], spec[7], shift
            for row in rows:
                row['isolated_shadow_witness'] = witness
            if not (native_rasterizer=='skia-rounded-coverage' and (self.flat_black_rgb8 or self.paired_shadow_rgb8) and
                    (native:=_native_shadow_group(rows,native_layers,web_sample_root,sample))):
                continue
            grouped = _single_native_shadow_draw(native, native_stack or {})
            if grouped:
                for row in native:
                    row['native_shadow_grouped'] = True
            if (self.flat_black_rgb8 and dpr == 1.5 and native_origin is not None and native_overlap_limit is not None):
                self._bind_native_shadow_aperture(rows,native,spec,shift,witness,native_origin,layers,native_layers,
                                                  native_overlap_limit,sample=sample,grouped=grouped)
            if self.paired_shadow_rgb8 and (opaque := self.shadow_opaque.get(spec)) is not None:
                if grouped:
                    opaque = self.shadow_grouped[spec]
                native_witness = opaque, spec[6], spec[7], shift
                binding = (object(), len(rows), witness, native_witness)
                for row in (*rows, *native):
                    row['bound_shadow_pair'] = binding
                clip_chain = tuple(clip for shadow in native for clip in shadow['clips'])
                for row in native:
                    row['native_shadow_witness'] = native_witness
                    row['native_shadow_clip_chain'] = clip_chain
                    if grouped:
                        row['native_shadow_sources'] = (opaque,), spec[6], spec[7], shift
                    elif spec in self.shadow_sources:
                        row['native_shadow_sources'] = self.shadow_sources[spec], spec[6], spec[7], shift
                if (dpr == 1 and all(value == int(value) for value in spec[:5]) and
                        (web_fill := _white_popup_fill(rows,layers,web=True,sample=sample)) is not None and (
                        native_fill := _white_popup_fill(native,native_layers,web=False,sample=sample)) is not None):
                    white_groups.append(((*spec,True),shift,(*rows,web_fill),(*native,native_fill),grouped))
        needed = list(dict.fromkeys(spec for spec,_,_,_,_ in white_groups if spec not in self.shadow_groups))
        for start in range(0, len(needed), 8):
            self._shadow_batch(needed[start:start+8])
        for spec,shift,web_rows,native_rows,grouped in white_groups:
            native_masks = self.shadow_grouped if grouped else self.shadow_opaque
            if (opaque := native_masks.get(spec)) is None:
                continue
            group = (len(web_rows), (self.shadow_groups[spec],spec[6],spec[7],shift),
                     (opaque,spec[6],spec[7],shift))
            for row in (*web_rows,*native_rows):
                row['white_popup_group'] = group

    def _bind_native_shadow_aperture(self, web, native, spec, shift, witness, origin, web_layers, native_layers,
                                     overlap_limit, *, sample, grouped):
        from .native_shadow_witness import capture_shadow_plane

        metrics = self.manifest['environment']['metrics']
        dpr = metrics['dpr']
        px,py = origin['x']*dpr,origin['y']*dpr
        if dpr!=1.5 or px!=round(px) or py!=round(py):
            return
        viewport = dict(x=-origin['x'],y=-origin['y'],width=metrics['logical_width'],height=metrics['logical_height'])
        if any(row['clips'] != [viewport] for row in native):
            return
        bounds = native[0]['bounds']
        caster = dict(bounds,x=bounds['x']+origin['x'],y=bounds['y']+origin['y'])
        radius = native[0]['radii']
        if any(value*dpr!=round(value*dpr) for value in (*caster.values(),radius)):
            return
        width,height = spec[6:8]
        aperture = (int(px)+shift[0],int(py)+shift[1],width,height)
        sources = [(*row['offset'],row['blur'],row['spread'],row['alpha']) for row in native]

        def readback(backdrop, *, include_caster=False):
            apertures = self.native_shadow_apertures.setdefault((backdrop,include_caster),{})
            key = (spec,shift,px,py,grouped)
            if key not in apertures:
                if len(apertures)>=24:
                    return None
                apertures[key] = capture_shadow_plane(
                    self.manifest,self.root,self.binary,caster,radius,sources,aperture,backdrop,
                    include_caster=include_caster,grouped=grouped)
            return apertures[key],width,height,shift

        opaque = readback((255,)*3)
        if opaque is None:
            return
        rgba = opaque[0]
        plane = bytes(0 if rgba[i:i+4] == b'\xff'*4 else 255 for i in range(0,len(rgba),4)),width,height,shift
        # A live native control can inherit the same rendering defect as the
        # scenario. Bound its shadow contribution against the independent Web
        # control on white before using it to explain an RGB8 encoding.
        code_limit = overlap_limit * 255
        valid = bytes(a == 255 and neutral_shadow_contribution_matches(alpha, (r, g, b), code_limit)
                      for alpha, r, g, b, a in
                      zip(witness[0], rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4], strict=True))
        domain = valid, width, height, shift
        backdrop = (len(native),witness,readback)
        source = web[0]['source']['isolated_shadow_group']
        clear_bottom = source.get('clear_prefix_bottom')
        if 'clear_prefix_bottom' in source:
            if type(clear_bottom) not in (int,float) or not math.isfinite(clear_bottom):
                raise ProtocolError('invalid Chromium shadow prefix boundary')
            clear_bottom = (bounds['y'] + clear_bottom - source['bounds']['y'])*dpr
        prefix_clips = _shadow_prefix_clips(source,bounds,dpr)
        prefix_text = _shadow_prefix_text_members(source,prefix_clips)
        for row in (*web,*native):
            row['zero_shadow_pair'] = (witness,plane)
            row['d3d12_shadow_backdrop'] = backdrop
            row['d3d12_shadow_domain'] = domain
            if clear_bottom is not None:
                row['d3d12_clear_shadow_prefix_bottom'] = clear_bottom
            if prefix_clips is not None:
                row['d3d12_shadow_prefix_clips'] = prefix_clips
        if prefix_text is not None:
            for row in web:
                row['d3d12_shadow_prefix_text'] = prefix_text
        # The filled readback writes the complete shadow group, then the caster.
        if (grouped and (web_fill := _white_popup_fill(web,web_layers,web=True,sample=sample)) is not None
                and (native_fill := _white_popup_fill(native,native_layers,web=False,sample=sample)) is not None):
            filled = (*spec,True)

            def web_surface():
                if placed := placed_caster_witness(self.image_module,web_fill['source'],bounds,metrics):
                    return placed
                if filled not in self.shadow_groups:
                    self._shadow_batch([filled])
                return self.shadow_groups[filled],width,height,shift

            def native_surface(backdrop=(255,)*3):
                return readback(backdrop,include_caster=True)

            physical = tuple(round(bounds[key]*dpr) for key in ('x','y','width','height'))
            surface = (len(native)+1,web_surface,native_surface,physical,round(radius*dpr),clear_bottom,code_limit)
            for row in (*web,web_fill,*native,native_fill):
                row['d3d12_popup_surface'] = surface
            if clear_corner := _shadow_clear_corner_mask(source,dpr):
                web_fill['d3d12_clear_corner_prefix'] = clear_corner

        web_planes = None

        def web_sources():
            nonlocal web_planes
            if web_planes is None:
                individual = [(*spec[:8],(shadow,)) for shadow in spec[8]]
                missing = [item for item in individual if item not in self.shadow_groups]
                if missing:
                    self._shadow_batch(list(dict.fromkeys(missing)))
                web_planes = tuple(self.shadow_groups[item] for item in individual)
            return web_planes

        def native_sources():
            if grouped:
                sample = readback((255,)*3)
                return (sample[0],) if sample is not None else None
            key = spec,shift,px,py
            if key not in self.native_shadow_layers:
                if len(self.native_shadow_layers)>=24:
                    return None
                self.native_shadow_layers[key] = tuple(capture_shadow_plane(
                    self.manifest,self.root,self.binary,caster,radius,[source],aperture,(255,)*3) for source in sources)
            return self.native_shadow_layers[key]

        ordered = (web_sources,native_sources,width,height,shift)
        for row in (*web,*native):
            row['d3d12_ordered_shadow_sources'] = ordered
        if outlines := _shadow_outline_nodes(source):
            for row in web:
                row['d3d12_shadow_outline_prefix'] = outlines
        if svgs := _shadow_svg_prefix_members(source, bounds):
            for row in web:
                row['d3d12_shadow_svg_prefix'] = svgs
        # A nearby focus halo can underlie the popup shadow. Match the source
        # preceding that popup on both sides before preparing a joined readback.
        web_start = next(index for index,row in enumerate(web_layers) if row is web[0])
        native_start = next(index for index,row in enumerate(native_layers) if row is native[0])
        for lower in web_layers[:web_start]:
            lower_bounds = lower['bounds']
            if not (lower.get('source',{}).get('focus_halo') and lower_bounds['x']==bounds['x'] and
                    lower_bounds['width']==bounds['width'] and 0<=lower_bounds['y']-bounds['y']-bounds['height']<=20):
                continue
            rgb = observed_focus_halo(lower,dpr)
            if rgb is None:
                continue
            owners = set(lower['source']['owner_targets'])
            _,span,_,(left,top) = rgb
            def contains_halo(clip):
                return (clip['x']*dpr<=left and (clip['x']+clip['width'])*dpr>=left+span and
                        clip['y']*dpr<=top and (clip['y']+clip['height'])*dpr>=top+3)

            matches = [row for row in native_layers[:native_start] if row['bounds']==lower_bounds and
                       all(map(contains_halo,row['clips'])) and row['radii']==lower['radii'] and _hard_backdrop_source(row) and
                       row.get('shadow_filter')==1 and not row['groups'] and
                       owners.intersection(row['source']['owner_targets'])]
            if len(matches)!=1:
                continue
            lower_native = matches[0]
            shape = dict(lower_bounds,x=lower_bounds['x']+origin['x'],y=lower_bounds['y']+origin['y'])
            if any(value*dpr!=round(value*dpr) for value in (*shape.values(),lower_native['radii'])):
                continue
            halo = (shape,lower_native['radii'],(0,0,0,2,lower_native['alpha']),(5,145,255))

            def read_halo(halo=halo):
                key = spec,shift,px,py,tuple(halo[0].values()),halo[1:],grouped
                if key not in self.native_halo_apertures:
                    if len(self.native_halo_apertures)>=8:
                        return None
                    self.native_halo_apertures[key] = capture_shadow_plane(
                        self.manifest,self.root,self.binary,caster,radius,sources,aperture,(255,)*3,halo=halo,grouped=grouped)
                return self.native_halo_apertures[key],width,height,shift

            proof = backdrop,rgb,read_halo
            for row in (lower,lower_native):
                row.setdefault('d3d12_focus_halos',{})[id(backdrop)] = proof

    def _shadow_batch(self, specs):
        work = self.root / 'out/demo-differential/shadow-group-witnesses' / uuid.uuid4().hex
        work.mkdir(parents=True)
        request, output = work / 'request.json', work / 'output'
        groups = []
        for x,y,w,h,r,i,width,height,shadows,*white_fill in specs:
            group = dict(caster=dict(x=x,y=y,width=w,height=h),radius=r,caster_inset=i,width=width,height=height,
                         shadows=[dict(offset_x=ox,offset_y=oy,blur=b,spread=s,alpha=a) for ox,oy,b,s,a in shadows])
            if white_fill:
                group['include_white_fill'] = True
            groups.append(group)
        write_json(request, dict(groups=groups, paired_native=self.paired_shadow_rgb8))
        process([self.binary, '--shadow-group-witnesses', request, '--output', output], work / 'process', 60,
                failure_code=3)
        receipt = read(output / 'shadow-group-witnesses.json')
        if (not isinstance(receipt, dict) or receipt.get('rasterizer') != 'skia-isolated-shadow-n32' or
                not isinstance(receipt.get('groups'), list) or len(receipt['groups']) != len(specs)):
            raise ProtocolError('CPU shadow witness set differs from its source requests')
        for index, (spec, result) in enumerate(zip(specs, receipt['groups'], strict=True)):
            name = f'shadow-alpha-{index}.r8'
            width, height = spec[6:8]
            if not isinstance(result, dict) or result.get('width') != width or result.get('height') != height:
                raise ProtocolError('CPU shadow witness alpha extent differs')
            alpha = _shadow_plane(output, result, name, width * height)
            if self.paired_shadow_rgb8:
                if 'opaque' not in result:
                    raise ProtocolError('CPU shadow witness omitted the opaque R8 playback receipt')
                if result['opaque'] is not None:
                    opaque = result['opaque']
                    self.shadow_opaque[spec] = _shadow_plane(
                        output, opaque, f'shadow-opaque-alpha-{index}.r8', width * height)
                    self.shadow_grouped[spec] = _shadow_plane(
                        output, opaque.get('grouped'), f'shadow-grouped-alpha-{index}.r8', width * height)
                    sources = opaque.get('layers')
                    if not isinstance(sources, list) or len(sources) != len(spec[8]):
                        raise ProtocolError('CPU shadow witness omitted an ordered source coverage plane')
                    self.shadow_sources[spec] = tuple(
                        _shadow_plane(output, entry, f'shadow-native-alpha-{index}-{layer}.r8', width * height)
                        for layer, entry in enumerate(sources))
            self.shadow_groups[spec] = alpha

    def bind(self, layers, dpr):
        paired = {}
        integral_tint = dpr==1 and self.paired_shadow_rgb8
        integral_alphas = tuple(struct.pack('<f',alpha) for alpha in (.04,.06,.5))
        for row in layers:
            material = struct.pack('<f',row['alpha'])
            d3d12_tint = (dpr==1.5 and self.flat_black_rgb8 and
                          0<row['alpha']<1 and
                          all(value*dpr==round(value*dpr) for value in row['bounds'].values()))
            tint = ((integral_tint and material in integral_alphas or d3d12_tint) and
                    row['kind']=='fill' and row['color']==(0,0,0) and row['opacity']==1 and
                    all(opacity==1 for _,opacity in row['groups']))
            geometry = dict(row,alpha=1) if tint else row
            if (request := shape_request(geometry, dpr)) is not None:
                spec, shift = request
                key = spec[1:], shift, struct.pack('<3f', *row['color']), material if tint else None
                paired.setdefault(key, {}).setdefault(row['side'], []).append((row, spec))
        needed = list(dict.fromkeys(
            spec for sides in paired.values() if len(sides) == 2
            for rows in sides.values() for _, spec in rows if spec not in self.samples))
        for start in range(0, len(needed), 128):
            self._batch(needed[start:start+128])
        for (_, shift, _, tint), sides in paired.items():
            if len(sides) != 2:
                continue
            web = sides['web'][0][1]
            native = sides['native'][0][1]
            key = web, native
            if key not in self.shared:
                left, right = self.samples[web], self.samples[native]
                self.shared[key] = {point: value for point, value in left.items() if right.get(point) == value}
            for rows in sides.values():
                for row, _ in rows:
                    name = 'locked_tint_edge_witness' if tint else 'locked_edge_witness'
                    row[name] = (self.shared[key], shift)

    def _batch(self, specs):
        work = self.root / 'out/demo-differential/shape-witnesses' / uuid.uuid4().hex
        work.mkdir(parents=True)
        request, output = work / 'request.json', work / 'output'
        shapes = [dict(kind=kind, bounds=dict(x=x, y=y, width=w, height=h), radius=radius,
                       outline_width=width, outline_offset=offset, dark_ink=dark)
                  for kind, x, y, w, h, radius, width, offset, dark in specs]
        write_json(request, dict(shapes=shapes))
        process([self.binary, '--shape-witnesses', request, '--output', output], work / 'process', 60, failure_code=3)
        receipt = read(output / 'shape-witnesses.json')
        if (not isinstance(receipt, dict) or set(receipt) != {'rasterizer', 'shapes'}
                or receipt['rasterizer'] != 'skia-rounded-coverage' or not isinstance(receipt['shapes'], list)
                or len(receipt['shapes']) != len(specs)):
            raise ProtocolError('CPU shape witness set differs from the requested sources')
        self.samples.update({spec: edge_samples(result) for spec, result in zip(specs, receipt['shapes'], strict=True)})


def locked_edge_value(layer, point, dpr, value):
    witness = layer.get('locked_edge_witness')
    if witness and value == 1:
        samples, (dx, dy) = witness
        return samples.get((math.floor(point[0] * dpr) - dx, math.floor(point[1] * dpr) - dy), value)
    return value
