"""Exact RGB8 encoding checks for finite rounded and hard-shadow stacks."""
from __future__ import annotations

import base64
import hashlib
import io
import math
import struct
import uuid

from .adapters import process
from .protocol import ProtocolError, read
from .reporting import write_json


def _radius(row):
    radius = row['radii']
    if isinstance(radius, (tuple, list)):
        return radius[0] if len(set(radius)) == 1 else 0
    return radius


def _inset(bounds, width):
    return dict(x=bounds['x'] + width, y=bounds['y'] + width, width=bounds['width'] - 2 * width,
                height=bounds['height'] - 2 * width)


def _rgb8(color):
    channels = tuple(round(channel * 255) for channel in color)
    return channels if struct.pack('<3f', *color) == struct.pack('<3f', *(v / 255 for v in channels)) else None


_HALF_BLACK = struct.pack('<f', .5)
_ACTIVE_BLACK = struct.pack('<f', .04)
_GRAY_OUTLINE = (217,)*3
_BLUE_OUTLINE = (64,150,255)
_MAX_OUTLINE_PHYSICAL_PX = 512


def _outline_control_key(geometry, color, dpr, placement=None, layout_offset=None, layout_clip=None, *, root_surface=False):
    if type(root_surface) is not bool:
        raise ProtocolError('invalid independent Chromium outline surface')
    if root_surface:
        if dpr!=1.5 or len(geometry)!=4 or any(value is not None for value in (placement,layout_offset,layout_clip)):
            raise ProtocolError('independent Chromium outline root conflicts with its placement')
        return (*geometry,color,'root')
    # A gray and blue button can share the same dimensions.
    distinct_color = _BLUE_OUTLINE if dpr==1 else _GRAY_OUTLINE
    key = (*geometry,color) if len(geometry)==4 and color==distinct_color else geometry
    if layout_offset is not None:
        if (dpr != 1.5 or len(geometry) != 4 or placement is not None or not isinstance(layout_offset, list) or
                len(layout_offset) != 2 or any(type(value) is not int or value not in (0, 1) for value in layout_offset)):
            raise ProtocolError('invalid independent Chromium outline layout offset')
        key = (*key, tuple(layout_offset))
        if layout_clip is None:
            return key
        clip_fields = 'x','y','width','height','radius'
        if (not isinstance(layout_clip, dict) or set(layout_clip) != set(clip_fields) or
                any(type(layout_clip[name]) is not int for name in clip_fields)):
            raise ProtocolError('invalid independent Chromium outline clip')
        x,y,w,h,radius = (layout_clip[name] for name in clip_fields)
        if (x>0 or y>0 or x+w<geometry[0] or y+h<geometry[1]+2 or
                not 0<2*radius<=min(w,h) or max(w,h)>768):
            raise ProtocolError('independent Chromium outline clip excludes its declared aperture')
        return (*key,(x,y,w,h,radius))
    if layout_clip is not None:
        raise ProtocolError('independent Chromium outline clip lacks a layout offset')
    if placement is None:
        return key
    coords = ('x','y','width','height')
    fields = {*coords,'leading'}
    if (dpr!=1.5 or len(geometry)!=4 or color!=_GRAY_OUTLINE or not isinstance(placement,dict) or
            set(placement)-{'leading_offset'}!=fields or any(type(placement[k]) is not int or placement[k]%2 for k in coords)):
        raise ProtocolError('invalid independent Chromium outline placement')
    x,y,width,height = (placement[k] for k in coords)
    leading = placement['leading']
    if (not isinstance(leading,list) or len(leading)!=3 or any(type(v) is not int for v in leading)):
        raise ProtocolError('invalid independent Chromium leading outline')
    leading_offset = placement.get('leading_offset',[0,0])
    if (not isinstance(leading_offset,list) or len(leading_offset)!=2 or
            any(type(v) is not int or v<0 for v in leading_offset)):
        raise ProtocolError('invalid independent Chromium leading outline position')
    lead_x,lead_y = leading_offset
    lead_w,lead_h,radius = leading
    if (x<0 or x+geometry[0]>width or width>768 or y+geometry[1]+2!=height or height>2048 or
            not 1<radius<=16 or 2*radius>min(lead_w,lead_h) or lead_x+lead_w>width or lead_y+lead_h+2>y):
        raise ProtocolError('invalid independent Chromium outline layer bounds')
    layer_box = (x,y,width,height,*leading)
    if lead_x or lead_y:
        layer_box += (lead_x,lead_y)
    return (*key,layer_box)


def _clear_outline_control_key(geometry, placement):
    key = (*geometry,'clear')
    if placement is None:
        return key
    coordinates = 'x','y','width','height'
    if (not isinstance(placement,dict) or set(placement)!=set(coordinates) or
            any(type(placement[name]) is not int for name in coordinates)):
        raise ProtocolError('invalid independent Chromium clear outline surface')
    x,y,width,height = (placement[name] for name in coordinates)
    if not (0<=x and x+geometry[0]<=width<=768 and 0<=y and y+geometry[1]<=height<=384):
        raise ProtocolError('independent Chromium clear surface excludes its outline')
    return (*key,(x,y,width,height))


def opaque_outline_controls(rows, dpr, image_module):
    if not isinstance(rows, list) or len(rows) > 32:
        raise ProtocolError('invalid independent Chromium outline set')
    controls = {}
    counts = {False: 0, True: 0}
    for row in rows:
        if (not isinstance(row, dict) or type(row.get('dpr')) not in (int,float) or row['dpr'] != dpr or
                row.get('source') != 'independent Chromium composited outline'):
            raise ProtocolError('invalid independent Chromium outline source')
        g = row.get('geometry', {})
        if not isinstance(g, dict):
            raise ProtocolError('invalid independent Chromium outline geometry')
        shadow = g.get('shadow') is True
        placement = g.get('composited_placement')
        offset = g.get('layout_offset')
        clip = g.get('layout_clip')
        clear = row.get('clear_surface',False)
        root_surface = row.get('root_surface',False)
        clear_placement = row.get('clear_placement')
        fields = ({'width','height','radius','stroke','color'} | ({'shadow'} if shadow else set()) |
                  ({'composited_placement'} if placement is not None else set()) |
                  ({'layout_offset'} if offset is not None else set()) | ({'layout_clip'} if clip is not None else set()))
        colors = (_GRAY_OUTLINE,_BLUE_OUTLINE) if shadow else (_GRAY_OUTLINE,)
        if (set(g) != fields or (shadow and dpr not in (1,1.5)) or type(clear) is not bool or
                (clear_placement is not None and not clear) or
                (clear and (dpr!=1.5 or shadow or root_surface or placement or offset or clip)) or
                any(type(g[k]) is not int for k in ('width','height','radius','stroke')) or
                not 1 < g['radius'] <= 16 or not 2*g['radius'] <= min(g['width'],g['height']) or
                max(g['width'],g['height']) > (_MAX_OUTLINE_PHYSICAL_PX//dpr if clear else 340 if dpr==1 else 332) or
                g['stroke'] != 1 or
                not isinstance(g['color'],list) or tuple(g['color']) not in colors):
            raise ProtocolError('invalid independent Chromium outline geometry')
        geometry = (g['width'],g['height'],g['radius']) + ((True,) if shadow else ())
        key = _outline_control_key(geometry,tuple(g['color']),dpr,placement,offset,clip,root_surface=root_surface)
        if clear:
            key = _clear_outline_control_key(geometry,clear_placement)
        encoded = row.get('png')
        counts[shadow] += 1
        if not isinstance(encoded, str) or len(encoded) > 87384 or key in controls or counts[shadow] > 16:
            raise ProtocolError('duplicate or unbounded Chromium outline PNG')
        if dpr not in (1,1.5):
            raise ProtocolError('unexpected Chromium outline physical aperture')
        logical_size = g['width'], g['height'] + 2*shadow
        size = tuple(math.ceil(value*dpr) for value in logical_size)
        aperture = row.get('aperture')
        if offset is not None:
            size = tuple(3*math.ceil((value+shift)/2) for value,shift in zip(logical_size,offset,strict=True))
        if offset is not None or clear_placement is not None:
            if (not isinstance(aperture,dict) or set(aperture)!={'x','y','width','height'} or
                    any(type(value) is not int or value < 0 for value in aperture.values()) or
                    (aperture['width'],aperture['height'])!=size or aperture['x']%3 or aperture['y']%3):
                raise ProtocolError('unbound independent Chromium outline aperture')
        elif aperture is not None:
            raise ProtocolError('unexpected independent Chromium outline aperture')
        try:
            png = base64.b64decode(encoded,validate=True)
            if len(png) > 65536 or hashlib.sha256(png).hexdigest() != row.get('sha256'):
                raise ValueError('outline PNG digest differs')
            with image_module.open(io.BytesIO(png)) as picture:
                if picture.format != 'PNG' or picture.mode != ('RGBA' if clear else 'RGB') or max(picture.size)>3072:
                    raise ValueError('outline PNG dimensions, channels or profile differ')
                if aperture is None:
                    if picture.size!=size:
                        raise ValueError('clipped outline PNG dimensions differ')
                    controls[key] = picture.tobytes(), picture.width, picture.height
                else:
                    left,top = aperture['x'],aperture['y']
                    if left+size[0]>picture.width or top+size[1]>picture.height:
                        raise ValueError('outline aperture crosses its independent viewport')
                    dx,dy = offset or (0,0)
                    start = (left+math.floor(dx*dpr),top+math.floor(dy*dpr))
                    stop = (left+math.ceil((logical_size[0]+dx)*dpr),top+math.ceil((logical_size[1]+dy)*dpr))
                    with picture.crop((*start,*stop)) as region:
                        controls[key] = region.tobytes(), region.width, region.height
        except (OSError, ValueError) as error:
            raise ProtocolError('malformed independent Chromium outline PNG') from error
    return controls


def _observed_outline(fill, geometry, color=(217,217,217)):
    source = fill['source']
    receipt = source.get('opaque_outline_surface')
    expected = dict(zip(('width','height','radius'),geometry[:3]),stroke=1,color=list(color))
    if len(geometry) == 4:
        expected['shadow'] = True
    rendered = receipt.get('geometry') if isinstance(receipt, dict) else None
    clips = source.get('actual',{}).get('clips',())
    if isinstance(rendered, dict) and 'layout_offset' in rendered:
        bounds = source.get('actual', {}).get('bounds', {})
        contexts = ('shared_backdrop','popup_backdrop')
        if (any(type(bounds.get(key)) not in (int, float) or bounds[key]%1 for key in ('x','y')) or
                sum(isinstance(receipt.get(name),dict) for name in contexts) != 1):
            return False
        expected['layout_offset'] = [int(bounds[key]) % 2 for key in ('x','y')]
        if clips:
            clip = rendered.get('layout_clip')
            if not isinstance(clip,dict) or 'radius' not in clip or len(clips)!=1:
                return False
            outer = clips[0]['bounds']
            expected['layout_clip'] = dict(outer,x=outer['x']-bounds['x'],y=outer['y']-bounds['y'],radius=clip['radius'])
    if not (isinstance(receipt, dict) and receipt.get('source') == 'Chromium LayerTree.snapshotCommandLog' and
            receipt.get('bounds') == source.get('actual', {}).get('bounds') and
            isinstance(receipt.get('layer_id'),str) and receipt['layer_id'].isdigit() and
            type(receipt.get('command')) is int and receipt['command'] > 0 and receipt.get('geometry') == expected):
        return False
    shared = receipt.get('shared_backdrop')
    root = receipt.get('root_backdrop')
    if 'root_surface' in receipt and not (
            receipt['root_surface'] is True and len(geometry)==4 and root is None and shared is None and
            not clips and not receipt.get('composited_placement') and 'layout_offset' not in rendered):
        return False
    if clear := receipt.get('clear_backdrop'):
        width,height = map(int,geometry[:2])
        return (not clips and shared is None and root is None and len(geometry)==3 and
                0<min(width,height) and max(width,height)*1.5<=_MAX_OUTLINE_PHYSICAL_PX and isinstance(clear,dict) and
                type(clear.get('last_command')) is int and clear['last_command']==receipt['command']-2>0 and
                clear.get('sha256')==hashlib.sha256(bytes(4*width*height)).hexdigest())
    if root is not None:
        width,height = map(int,geometry[:2])
        return (not clips and shared is None and len(geometry)==3 and isinstance(root,dict) and
                type(root.get('last_command')) is int and root['last_command']==receipt['command']-1 and
                root['last_command']>0 and 0<width<=340 and 0<height<=384 and
                isinstance(rgb:=root.get('rgb'),str) and len(rgb)==4*width*height and
                root.get('sha256')==hashlib.sha256(b'\xff'*(4*width*height)).hexdigest())
    if not clips and shared is None:
        return True
    backdrop = receipt.get('popup_backdrop') if clips else shared
    width,height = int(geometry[0]),int(geometry[1])+2
    return (len(clips)<=1 and (not clips or shared is None) and len(geometry)==4 and isinstance(backdrop, dict) and
            type(backdrop.get('node')) is int and backdrop['node'] in source.get('ancestry',()) and
            type(backdrop.get('last_command')) is int and backdrop['last_command']==receipt['command']-9 and
            backdrop['last_command']>0 and 0<width<=332 and 0<height<=384 and
            isinstance(rgb:=backdrop.get('rgb'), str) and len(rgb)==4*width*height and
            backdrop.get('sha256')==hashlib.sha256(b'\xff'*(4*width*height)).hexdigest())


def _flat_black_stack(side):
    stack = []
    for row, coverage in zip(reversed(side['active']), reversed(side['coverages']), strict=True):
        if coverage == 0:
            continue
        if (coverage != 1 or row['kind'] != 'fill' or row['opacity'] != 1
                or any(opacity != 1 for _, opacity in row['groups'])):
            return None
        bounds = row['bounds']
        size = bounds['width'], bounds['height']
        radii = row['radii']
        if isinstance(radii, (tuple, list)) and len(set(radii)) != 1:
            return None
        radius = min(_radius(row), min(size) * .5)
        alpha = struct.pack('<f', row['alpha'])
        shape = (bounds['x'], bounds['y'], *size, radius)
        if row['alpha'] == 1:
            if row['color'] != (1, 1, 1):
                return None
            break
        if row['color'] != (0, 0, 0):
            return None
        stack.append((alpha, shape))
    else:
        return None
    opacities = tuple(alpha for alpha, _ in stack)
    if opacities not in ((_HALF_BLACK,), (_HALF_BLACK, _ACTIVE_BLACK)):
        return None
    return shape, tuple(stack)


def _button_outline_stacks(rows, side):
    for shadow,fill,border in zip(rows,rows[1:],rows[2:]):
        stack = shadow,fill,border
        web = side=='web'
        if (tuple(row['kind'] for row in stack)!=('shadow','fill','border' if web else 'outline') or
                any(row['opacity']!=1 or any(opacity!=1 for _,opacity in row['groups']) for row in stack) or
                shadow['blur'] or shadow['spread'] or shadow['offset']!=[0,2] or shadow['knockout']!=web or
                shadow['color']!=(0,)*3 or struct.pack('<f',shadow['alpha'])!=struct.pack('<f',.02) or
                fill['color']!=(1,)*3 or fill['alpha']!=1 or border['alpha']!=1):
            continue
        color = _rgb8(border['color'])
        if color not in (_BLUE_OUTLINE,_GRAY_OUTLINE):
            continue
        bounds,radius = shadow['bounds'],_radius(shadow)
        if fill['bounds']!=bounds or _radius(fill)!=radius:
            continue
        x,y,w,h = (bounds[key] for key in ('x','y','width','height'))
        if any(value!=round(value) for value in (x,y,w,h,radius)) or radius*1.5!=round(radius*1.5):
            continue
        geometry = int(w),int(h),int(radius),True
        if web:
            outline = fill['source'].get('opaque_outline_surface', {})
            offset = outline.get('geometry', {}).get('layout_offset')
            if (not all(row['source'] is fill['source'] for row in stack) or
                    any(row['clips'] for row in stack) and (offset is None or not outline.get('popup_backdrop')) or
                    (offset is None and (int(x)%2 or int(y)%2)) or
                    (offset is not None and offset != [int(x)%2,int(y)%2]) or
                    shadow['caster_inset']!=1 or border['bounds']!=bounds or _radius(border)!=radius or
                    tuple(border['widths'])!=(1,)*4 or not _observed_outline(fill,geometry,color)):
                continue
        else:
            owner = fill['source'].get('owner')
            if (owner is None or not all(row['source'].get('owner')==owner for row in stack) or
                    shadow['source'].get('actual',{}).get('effect_kind')!=0 or fill['source'].get('kind')!=0 or
                    border['bounds']!=_inset(bounds,1) or _radius(border)!=radius-1 or
                    border['width']!=1 or border['offset_width']!=0 or
                    any(clip['x']>x or clip['x']+clip['width']<x+w or clip['y']>y or clip['y']+clip['height']<y+h+2
                        for row in stack for clip in row['clips'])):
                continue
        yield (geometry,color,math.floor(x*1.5),math.floor(y*1.5)),stack


def _focus_prefix_source(row):
    source = row['source']
    for key in ('hard_shadow_backdrop', 'focus_halo'):
        evidence = source.get(key)
        if isinstance(evidence, dict) and evidence.get('focus_prefix') is not None:
            return evidence
    return None


def bind_button_outlines(pixels, inventories, controls, read_native, *, read_placed=None):
    possible = {}
    for side,rows in zip(('web','native'),inventories,strict=True):
        for key,stack in _button_outline_stacks(rows,side):
            possible.setdefault(key,{}).setdefault(side,[]).append(stack)
    for (geometry,color,left,top),pair in possible.items():
        if len(pair)!=2 or any(len(rows)!=1 for rows in pair.values()):
            continue
        layers = pair['web'][0],pair['native'][0]
        outline = layers[0][1]['source']['opaque_outline_surface']
        offset = outline['geometry'].get('layout_offset')
        composited = outline.get('composited_placement')
        key = _outline_control_key(geometry,color,1.5,composited,offset,outline['geometry'].get('layout_clip'),
                                   root_surface=outline.get('root_surface',False))
        web_sample = read_placed(layers[0]) if read_placed else None
        web_sample = web_sample or controls.get(key)
        if web_sample is None:
            continue
        web,width,height = web_sample
        placement = {} if offset is None else {'layout_offset': tuple(offset)}
        native,native_width,native_height = read_native(*geometry[:3],color,**placement)
        if ((native_width,native_height)!=(width,height) or len(native)!=len(web) or len(web)!=3*width*height):
            raise ProtocolError('independent button outline apertures differ')
        if offset is not None:
            aperture = layers,web,native,width,height,(left,top)
            for row in layers[0]:
                row['verified_outline_aperture'] = aperture
        phase_y = (offset[1]*1.5)%1 if offset is not None else 0
        first_tail = width*math.ceil(1.5*geometry[1]+phase_y)
        shadow_floor = 255-math.ceil(layers[0][0]['alpha']*255)
        exact_placement = composited is not None or offset is not None
        for i in range(width*height):
            left_code,right_code = web[3*i:3*i+3],native[3*i:3*i+3]
            if left_code==right_code:
                continue
            if exact_placement:
                # A rounded corner can expose shadow inside the bounding box.
                # The bound raster placement covers both the stroke and shadow.
                visible = True
            elif color==_GRAY_OUTLINE:
                # The legacy standalone control only binds the stroke and tail.
                visible = i>=first_tail or max(left_code+right_code)<shadow_floor
            else:
                visible = left_code[0]<left_code[2] and right_code[0]<right_code[2]
            if visible:
                pixels.setdefault((left+i%width,top+i//width),[]).append((layers,(tuple(left_code),tuple(right_code))))


def flat_black_fill_bytes(sides):
    """Exact interior RGB8 encodings for the supported opaque/black fill stack."""
    if any(side['variable'] or not side['active'] or side['active'][-1]['alpha'] != .5 for side in sides):
        return None
    web, native = map(_flat_black_stack, sides)
    if web is None or web != native:
        return None
    # A 4% black fill makes the opaque white backing 245 in both paths.
    # Chromium N32 then truncates the half-black write. D3D12 BGRA8
    # resolves the half code upward, as measured over all 256 backdrops.
    backing = 245 if len(web[1]) == 2 else 255
    return (backing // 2,) * 3, ((backing + 1) // 2,) * 3


def _isolated_opacity_stacks(rows, side, dpr, split_coverage=False, d3d12_rounded_rgb8=False):
    for shadow, fill in zip(rows, rows[1:]):
        if (shadow['kind']!='shadow' or fill['kind']!='fill' or fill['opacity']!=1
                or fill['alpha']!=1 or len(fill['groups'])!=1):
            continue
        if (not 0<shadow['alpha']<1 or shadow['opacity']!=1 or shadow['groups']!=fill['groups']
                or shadow['bounds']!=fill['bounds'] or _radius(shadow)!=_radius(fill)
                or shadow['blur'] or shadow['spread'] or shadow['knockout']!=(side=='web')
                or (side=='web' and (fill['source'] is not shadow['source'] or shadow['caster_inset']!=1))):
            continue
        bounds=fill['bounds']
        x,y,w,h,radius,ox,oy=(value*dpr for value in (
            bounds['x'],bounds['y'],bounds['width'],bounds['height'],_radius(fill),*shadow['offset']))
        if (ox or not 0<oy<=32 or not dpr<=radius<=min(w,h)*.5 or max(w,h+oy)>512
                or any(value!=round(value) for value in (x,y,w,h,oy,radius))):
            continue
        opacity=struct.unpack('<f',struct.pack('<f',fill['groups'][0][1]))[0]
        src=opacity*255
        if not 0<opacity<1 or abs(src-round(src))<2**-14:
            continue
        extent=fill.get('opacity_surface_extent')
        if side=='web' and (not isinstance(extent,list) or len(extent)!=2
                           or any(type(value) is not int for value in extent)
                           or tuple(value*dpr for value in extent)!=(w,h+oy)):
            continue
        shadow_color=_rgb8(shadow['color'])
        if shadow_color is None:
            continue
        alpha=struct.unpack('<f',struct.pack('<f',shadow['alpha']))[0]
        spec=(0,0,w,h,radius,0,dpr,0,alpha,shadow_color,(0,0,0),(0,0,0),0,oy,0,False,split_coverage,opacity)
        yield (spec,round(x),round(y)),(shadow,fill)
        d3d12_combined = d3d12_rounded_rgb8 and dpr == 1.5 and struct.pack('<f', opacity) == struct.pack('<f', .65)
        if (split_coverage or d3d12_combined) and (fill_color := _rgb8(fill['color'])) is not None:
            # Both independently observed stacks must agree on the fill color
            # to reconstruct the entire isolated surface.
            solid = spec[:11] + (fill_color,) + spec[12:] + (1, False, True)
            yield (solid,round(x),round(y)),(shadow,fill)


def _focus_mask_fits(width,height,spread):
    return max(width,height)+2*(math.ceil(spread)+1)<=512


def _plain_outline_boxes(rows, side, *, allow_translucent=False):
    for fill,border in zip(rows,rows[1:]):
        layers = fill,border
        if fill['kind']!='fill' or border['kind']!=('border' if side=='web' else 'outline'):
            continue
        translucent = (allow_translucent and fill['color']==(0,)*3 and
                       struct.pack('<f',fill['alpha'])==_ACTIVE_BLACK)
        if ((not translucent and (fill['color']!=(1,)*3 or fill['alpha']!=1)) or border['alpha']!=1 or
                any(row['opacity']!=1 or any(opacity!=1 for _,opacity in row['groups']) for row in layers)):
            continue
        centerline = False
        if side=='web':
            if (border['source'] is not fill['source'] or len(set(border['widths']))!=1 or
                    border['bounds']!=fill['bounds'] or _radius(border)!=_radius(fill)):
                continue
            bounds,radius,width = border['bounds'],_radius(border),border['widths'][0]
        else:
            width = border['width']
            radius = _radius(border)+width
            bounds = _inset(border['bounds'],-width)
            centerline = translucent and fill['bounds']==_inset(bounds,width*.5)
            inset = width*.5 if centerline or not translucent else 0
            if border['offset_width']!=0 or fill['bounds']!=_inset(bounds,inset) or _radius(fill)!=radius-inset:
                continue
        yield layers,bounds,radius,width,translucent,centerline


def bind_clear_outlines(pixels, inventories, controls, read_native):
    clear_geometries = {key[:3] for key in controls if len(key)>3 and key[3]=='clear'}
    if not clear_geometries:
        return
    pairs = {}
    for side,rows in zip(('web','native'),inventories,strict=True):
        for layers,bounds,radius,stroke,_,_ in _plain_outline_boxes(rows,side):
            geometry = bounds['width'],bounds['height'],radius
            x,y = bounds['x']*1.5,bounds['y']*1.5
            color = _rgb8(layers[1]['color'])
            if (geometry not in clear_geometries or stroke!=1 or color!=_GRAY_OUTLINE or
                    not all(value==int(value) for value in (x,y))):
                continue
            control = None
            if side=='web':
                clear = layers[0]['source'].get('opaque_outline_surface',{}).get('clear_backdrop')
                if not clear or not _observed_outline(layers[0],geometry,color):
                    continue
                control = controls.get(_clear_outline_control_key(geometry,clear.get('placement')))
                if control is None:
                    continue
            pairs.setdefault((geometry,x,y),{}).setdefault(side,[]).append((layers,control))
    for (_,x,y),matches in pairs.items():
        if len(matches)!=2 or any(len(rows)!=1 for rows in matches.values()):
            continue
        web,control = matches['web'][0]
        native_layers,_ = matches['native'][0]
        layers = web,native_layers
        native = read_native(layers[1])
        if native is None:
            continue
        rgba,width,height = control
        rgb,span,lines = native
        if ((width,height)!=(span,lines) or len(rgba)!=4*width*height or len(rgb)!=3*width*height):
            raise ProtocolError('independent clear outline apertures differ')
        aperture = layers,rgba,rgb,width,height,(int(x),int(y))
        for row in layers[0]:
            row['verified_clear_outline_aperture'] = aperture
        for i in range(width*height):
            alpha = rgba[4*i+3]
            web = tuple(255-alpha+(value*alpha+127)//255 for value in rgba[4*i:4*i+3])
            native_rgb = tuple(rgb[3*i:3*i+3])
            if web!=native_rgb:
                point = int(x)+i%width,int(y)+i//width
                pixels.setdefault(point,[]).append((layers,(web,native_rgb)))


def _stacks(rows, side, dpr, split_coverage=False, fractional_outline=False, outline_controls=(), *, wide_focus=False):
    translated_borders = set()
    for shadow, fill, border in zip(rows, rows[1:], rows[2:]):
        layers = (shadow, fill, border)
        if tuple(layer['kind'] for layer in layers) != ('shadow', 'fill', 'border' if side == 'web' else 'outline'):
            continue
        translated = any(shadow['offset'])
        if (any(opacity != 1 for layer in layers for _, opacity in layer['groups'])
                or shadow.get('knockout') != (side == 'web' or not translated) or shadow['blur'] != 0
                or (translated and not split_coverage)
                or not 0 < shadow['alpha'] < 1 or shadow['opacity'] != 1
                or any(layer['alpha'] != 1 or layer['opacity'] != 1 for layer in (fill, border))
                or fill['color'] != (1., 1., 1.)):
            continue
        bounds = shadow['bounds']
        radius = _radius(shadow)
        if side == 'web':
            if (not all(layer['source'] is shadow['source'] for layer in (fill, border))
                    or len(set(border['widths'])) != 1 or fill['bounds'] != bounds or border['bounds'] != bounds
                    or _radius(fill) != radius or _radius(border) != radius):
                continue
            width = border['widths'][0]
        else:
            width = border['width']
            fill_inset = 0 if translated else width * .5
            if (border['offset_width'] != 0 or fill['bounds'] != _inset(bounds, fill_inset)
                    or border['bounds'] != _inset(bounds, width)
                    or _radius(fill) != radius - fill_inset or _radius(border) != radius - width):
                continue
        shadow_color, border_color = _rgb8(shadow['color']), _rgb8(border['color'])
        if shadow_color is None or border_color is None:
            continue
        x, y, w, h, radius, width, inset, spread, ox, oy = (value * dpr for value in (
            bounds['x'], bounds['y'], bounds['width'], bounds['height'], radius, width,
            1 if translated else shadow.get('caster_inset', 0), shadow['spread'], *shadow['offset']))
        guard = 4 + math.ceil(max(spread, abs(ox), abs(oy)))
        if (not 0 < width <= 16 or not width < radius <= .5 * min(w, h)
                or not 0 < inset <= radius or max(w, h) + 2 * guard + 1 > 544
                or any(value * 4 != round(value * 4) for value in (x, y, w, h, radius, width, inset, spread))):
            continue
        split_border = (split_coverage and width == 1 and
                        all(value == round(value) for value in (x, y, w, h, radius)))
        if translated:
            if (not split_border or dpr != 1 or spread != 0
                    or max(abs(ox), abs(oy)) > 32 or any(value != round(value) for value in (ox, oy))
                    or (side == 'web' and shadow.get('caster_inset') != 1)):
                continue
            translated_borders.add(id(shadow))
        elif not 0 < spread <= 32:
            continue
        dx, dy = math.floor(x) - guard, math.floor(y) - guard
        alpha = struct.unpack('<f', struct.pack('<f', shadow['alpha']))[0]
        spec = (x - dx, y - dy, w, h, radius, width, inset, spread, alpha, shadow_color, border_color,
                (255, 255, 255), ox, oy, 0, split_border, False)
        if max(w, h) + 2 * guard + 1 <= 512:
            yield (spec, dx, dy), layers
        fractional_focus = (fractional_outline and dpr==1.5 and width==1.5 and
                            (wide_focus or _focus_mask_fits(w,h,spread)) and
                            all(value == int(value) for value in (x,y,w,h,radius)))
        if ((dpr==1 and split_border or fractional_focus) and not translated and spread==2*dpr and inset==dpr
                and shadow_color==(5,145,255) and border_color==(22,119,255)
                and alpha==struct.unpack('<f',struct.pack('<f',.1))[0]
                and (side=='native' or _focus_prefix_source(shadow) is not None)):
            yield (spec + (0,1,False,False,False,False,True), dx, dy), layers
        geometry = (w,h,radius,True)
        control_key = _outline_control_key(geometry,border_color,dpr)
        outline_surface = fill['source'].get('opaque_outline_surface')
        web_backdrop = border_color==_GRAY_OUTLINE or (border_color==_BLUE_OUTLINE and
            len(fill['source'].get('actual',{}).get('clips',()))==1 and
            isinstance(outline_surface, dict) and 'popup_backdrop' in outline_surface)
        if (translated and (ox,oy) == (0,2) and shadow_color == (0,)*3 and
                struct.pack('<f',alpha) == struct.pack('<f',.02) and control_key in outline_controls and
                (side == 'native' or web_backdrop and _observed_outline(fill,geometry,border_color))):
            yield (spec + (0,1,False,False,True), dx, dy), layers
    for index, (shadow, following) in enumerate(zip(rows, rows[1:])):
        if shadow['kind'] != 'shadow' or id(shadow) in translated_borders:
            continue
        outline = None
        if following['kind'] == 'fill':
            fill = following
            if side == 'web':
                outlines = [row for row in rows[index+2:] if row['kind'] == 'outline' and
                            row['source'] is shadow['source']]
                if len(outlines) == 1:
                    outline = outlines[0]
        elif side == 'native' and following['kind'] == 'outline' and index+2 < len(rows):
            outline, fill = following, rows[index+2]
        else:
            continue
        layers = (shadow, fill)
        if (fill['kind'] != 'fill'
                or any(opacity != 1 for layer in layers for _, opacity in layer['groups'])
                or shadow['knockout'] != (side == 'web') or shadow['blur'] != 0 or shadow['spread'] != 0
                or not any(shadow['offset']) or not 0 < shadow['alpha'] < 1 or shadow['opacity'] != 1
                or fill['opacity'] != 1 or fill['alpha'] != 1 or fill['bounds'] != shadow['bounds']
                or _radius(fill) != _radius(shadow)):
            continue
        if side == 'web' and (fill['source'] is not shadow['source'] or shadow['caster_inset'] != 1):
            continue
        shadow_color, fill_color = _rgb8(shadow['color']), _rgb8(fill['color'])
        if shadow_color is None or fill_color is None:
            continue
        bounds = shadow['bounds']
        x, y, w, h, radius, inset, ox, oy = (value * dpr for value in (
            bounds['x'], bounds['y'], bounds['width'], bounds['height'], _radius(shadow), 1, *shadow['offset']))
        offset = max(abs(ox), abs(oy))
        guard = 4 + math.ceil(offset)
        if (not 0 < inset <= radius <= .5 * min(w, h) or offset > 32 or max(w, h) + 2 * guard + 1 > 512
                or any(value * 4 != round(value * 4) for value in (x, y, w, h, radius, inset, ox, oy))):
            continue
        dx, dy = math.floor(x) - guard, math.floor(y) - guard
        alpha = struct.unpack('<f', struct.pack('<f', shadow['alpha']))[0]
        split_fill = (split_coverage and dpr == 1 and
                      all(value == round(value) for value in (x, y, w, h, radius, ox, oy)))
        spec = (x - dx, y - dy, w, h, radius, 0, inset, 0, alpha, shadow_color, (0, 0, 0),
                fill_color, ox, oy, 0, False, split_fill)
        yield (spec, dx, dy), layers
        if (not outline or outline['bounds'] != bounds or _radius(outline) * dpr != radius
                or outline['alpha'] != 1 or outline['opacity'] != 1
                or any(opacity != 1 for _, opacity in outline['groups'])):
            continue
        focus_color = _rgb8(outline['color'])
        stroke, gap = outline['width'] * dpr, outline['offset_width'] * dpr
        pad = 4 + math.ceil(max(offset, stroke + gap))
        if (focus_color is None or not 0 < stroke <= 16 or stroke >= radius or not 0 < gap <= 16 or
                max(w, h) + 2 * pad + 1 > 512 or any(value * 4 != round(value * 4) for value in (stroke, gap))):
            continue
        split_focus = (split_coverage and dpr == 1 and
                       all(value == round(value) for value in (x, y, w, h, radius, ox, oy, stroke, gap)))
        dx, dy = math.floor(x) - pad, math.floor(y) - pad
        spec = (x - dx, y - dy, w, h, radius, stroke, inset, 0, alpha, shadow_color, focus_color,
                fill_color, ox, oy, gap, split_focus, split_focus)
        layers = (shadow, fill, outline) if side == 'web' else (shadow, outline, fill)
        yield (spec, dx, dy), layers
    split_stroke = split_coverage and dpr == 1
    fractional_stroke = fractional_outline and dpr == 1.5
    for layers,bounds,radius,width,translucent_fill,centerline_fill in _plain_outline_boxes(
            rows,side,allow_translucent=split_stroke or fractional_stroke):
        fill,border = layers
        color = _rgb8(border['color'])
        x, y, w, h, radius, width = (value * dpr for value in (
            bounds['x'], bounds['y'], bounds['width'], bounds['height'], radius, width))
        independent = False
        if not translucent_fill and color == (217,)*3 and dpr in (1,1.5) and width == dpr:
            geometry = (bounds['width'],bounds['height'],radius/dpr)
            independent = geometry in outline_controls and (side == 'native' or _observed_outline(fill,geometry))
        expected_width = dpr if independent or (translucent_fill and fractional_stroke) else 1
        if (color is None or width != expected_width or not width < radius <= .5 * min(w, h) or max(w, h) + 9 > 512
                or any(value != round(value) for value in (x, y, w, h, radius))):
            continue
        dx, dy = round(x) - 4, round(y) - 4
        fill_color = (0, 0, 0) if translucent_fill else (255, 255, 255)
        split = translucent_fill and split_stroke
        spec = (4, 4, w, h, radius, width, 0, 0, 0, (0, 0, 0), color, fill_color, 0, 0, 0,
                split, split)
        if translucent_fill:
            spec += (0, struct.unpack('<f', _ACTIVE_BLACK)[0])
        if independent:
            yield (spec + (0,1,False,False,True), dx, dy), layers
            if width != 1:
                continue
        if not centerline_fill:
            yield (spec, dx, dy), layers
        if translucent_fill and (side == 'web' or centerline_fill):
            yield (spec + (True,), dx, dy), layers


def _samples(samples, *, allow_equal=False, limit=512):
    if not isinstance(samples, list) or len(samples) > limit * limit:
        raise ProtocolError('invalid rounded blend witness extent')
    result = {}
    for row in samples:
        if (not isinstance(row, list) or len(row) != 8 or any(type(v) is not int for v in row)
                or any(not 0 <= coordinate < limit for coordinate in row[:2])
                or any(not 0 <= channel <= 255 for channel in row[2:]) or (not allow_equal and row[2:5] == row[5:])
                or tuple(row[:2]) in result):
            raise ProtocolError('malformed rounded blend witness sample')
        result[tuple(row[:2])] = tuple(row[2:5]), tuple(row[5:])
    return result


def _batch(root, binary, needed, cache):
    work = root / 'out/demo-differential/shape-blend-witnesses' / uuid.uuid4().hex
    work.mkdir(parents=True)
    request, output = work / 'request.json', work / 'output'
    stacks=[]
    for spec in needed:
        x,y,w,h,radius,width,inset,spread,alpha,shadow,border,fill,ox,oy,gap,split_border,split_fill=spec[:17]
        stack=dict(bounds=dict(x=x,y=y,width=w,height=h),radius=radius,border_width=width,
                   caster_inset=inset,spread=spread,shadow_alpha=alpha,shadow_color=shadow,border_color=border,
                   fill_color=fill,offset_x=ox,offset_y=oy,outline_gap=gap,split_border=split_border,split_fill=split_fill)
        if len(spec)>17:
            stack['isolated_opacity']=spec[17]
        if len(spec)>18:
            stack['fill_alpha']=spec[18]
        if len(spec)>19:
            stack['native_fill_centerline']=spec[19]
        if len(spec)>20:
            stack['isolated_solid_fill']=spec[20]
        if len(spec)>21:
            stack['independent_outline']=spec[21]
        if len(spec)>22:
            stack['hard_backdrop']=spec[22]
        if len(spec)>23:
            stack['independent_focus_prefix']=spec[23]
        stacks.append(stack)
    write_json(request, dict(stacks=stacks))
    process([binary, '--shape-blend-witnesses', request, '--output', output], work / 'process', 60, failure_code=3)
    receipt = read(output / 'shape-blend-witnesses.json')
    if (not isinstance(receipt, dict) or set(receipt) != {'rasterizer', 'stacks'}
            or receipt['rasterizer'] != 'skia-and-sdl-rgb8-source-over'
            or not isinstance(receipt['stacks'], list) or len(receipt['stacks']) != len(needed)):
        raise ProtocolError('rounded blend witness set differs from requested sources')
    cache.update({spec: _samples(item,allow_equal=any(spec[21:24]) or (len(spec)>20 and spec[20] and not spec[16]),
                                 limit=544 if spec[23:] == (True,) else 512)
                  for spec, item in zip(needed, receipt['stacks'], strict=True)})


def _hard_backdrop_source(row):
    return (row['kind']=='shadow' and row.get('blur')==0 and row.get('offset')==[0,0] and row.get('spread')==2 and
            row.get('caster_inset')==1 and row.get('knockout') and row['opacity']==1 and
            all(opacity==1 for _,opacity in row['groups']) and _rgb8(row['color'])==(5,145,255) and
            struct.pack('<f',row['alpha'])==struct.pack('<f',.1))


def observed_focus_halo(row,dpr):
    source = row['source']
    receipt = source.get('focus_halo')
    if receipt is None or row['clips'] or not _hard_backdrop_source(row):
        return None
    left,top,width,height = ((row['bounds'][key]+delta)*dpr for key,delta in
                             (('x',-2),('y',-2),('width',4),('height',4)))
    if (not isinstance(receipt,dict) or receipt.get('source')!='Chromium LayerTree.replaySnapshot' or
            not isinstance(receipt.get('layer_id'),str) or not receipt['layer_id'].isdigit() or
            type(receipt.get('command')) is not int or receipt['command']<5 or
            receipt.get('bounds')!=source.get('actual',{}).get('bounds') or receipt.get('radius')!=row['radii'] or
            not all(value==int(value) for value in (left,top,width,height)) or
            (receipt.get('width'),receipt.get('height'))!=(width,height) or not 0<width<=544 or not 0<height<=80 or
            not isinstance(encoded:=receipt.get('rgb'),str) or len(encoded)!=4*((3*int(width)*int(height)+2)//3)):
        raise ProtocolError('Chromium focus halo differs from its isolated draw or aperture')
    try:
        raw = base64.b64decode(encoded,validate=True)
    except ValueError as error:
        raise ProtocolError('invalid isolated Chromium halo color bytes') from error
    if (len(raw)!=3*width*height or all(value==255 for value in raw) or
            any(229>r or r>g or g<243 or b!=255 for r,g,b in zip(raw[::3],raw[1::3],raw[2::3],strict=True))):
        raise ProtocolError('Chromium halo replay differs from its blue source')
    return raw,int(width),int(height),(int(left),int(top))


def _merge_observed_halo(colors,offset,halo):
    raw,width,height,(left,top) = halo
    dx,dy = offset
    white = (255,)*3
    merged = {position:(white,native) for position,(_,native) in colors.items()}
    for y in range(height):
        for x in range(width):
            at = 3*(y*width+x)
            web = tuple(raw[at:at+3])
            if web!=white:
                position = left+x-dx,top+y-dy
                merged[position] = web,merged.get(position,(white,white))[1]
    return merged


def bind_hard_shadow_backdrops(web,native,root,binary,cache):
    requests=[]
    for row in web:
        if not _hard_backdrop_source(row):
            continue
        node=row['source']
        receipt=node.get('hard_shadow_backdrop')
        direct=(isinstance(receipt,dict) and receipt.get('source')=='Chromium LayerTree.snapshotCommandLog' and
                receipt.get('bounds')==node.get('actual',{}).get('bounds') and receipt.get('radius')==row['radii'] and
                isinstance(receipt.get('layer_id'),str) and receipt['layer_id'].isdigit() and
                type(receipt.get('command')) is int and receipt['command']==5)
        halo = None if direct else observed_focus_halo(row,1)
        if not direct and halo is None:
            continue
        x,y,w,h=(row['bounds'][key] for key in ('x','y','width','height'))
        radius=row['radii']
        if (not all(v==round(v) for v in (x,y,w,h,radius)) or not 1<radius<=min(w,h)*.5 or max(w,h)>494):
            continue
        targets=set(node['owner_targets'])
        candidates=[native_row for native_row in native if _hard_backdrop_source(native_row) and
                    native_row['bounds']==row['bounds'] and native_row['radii']==radius and
                    targets.intersection(native_row['source']['owner_targets'])]
        if len(candidates)!=1:
            continue
        if halo is not None:
            _,width,height,(left,top)=halo
            if any(clip['x']>left or clip['x']+clip['width']<left+width or
                   clip['y']>top or clip['y']+clip['height']<top+height for clip in candidates[0]['clips']):
                continue
        spec=(6,6,w,h,radius,0,1,2,.1,(5,145,255),(0,0,0),(255,255,255),0,0,0,
              False,False,0,1,False,False,False,True)
        requests.append((spec,(round(x)-6,round(y)-6),row,candidates[0],halo))
    needed=list(dict.fromkeys(spec for spec,_,_,_,_ in requests if spec not in cache))
    for start in range(0,len(needed),32):
        _batch(root,binary,needed[start:start+32],cache)
    for spec,offset,web_row,native_row,halo in requests:
        colors=cache[spec]
        if halo is not None:
            colors = _merge_observed_halo(colors,offset,halo)
        if colors:
            width,height=(int(spec[0]+spec[2]+2+spec[7]),int(spec[1]+spec[3]+2+spec[7]))
            if any(not 0<=x<width or not 0<=y<height for x,y in colors):
                raise ProtocolError('hard shadow samples exceed the matching source aperture')
            pair=(colors,offset,width,height)
            web_row['hard_shadow_backdrop']=pair
            native_row['hard_shadow_backdrop']=pair


def _observed_focus_prefix(spec, row, dpr):
    evidence = _focus_prefix_source(row)
    prefix = evidence['focus_prefix']
    command = evidence.get('command')
    kind = evidence.get('source')
    radius = evidence.get('radius')
    direct = dpr==1 and kind=='Chromium LayerTree.snapshotCommandLog' and type(command) is int and command==5
    popup = prefix.get('popup_backdrop') if isinstance(prefix,dict) else None
    transparent = prefix.get('transparent_backdrop') if isinstance(prefix,dict) else None
    fractional = dpr==1.5 and popup is not None
    composited_source = 'independent Chromium composited focus control'
    composited = isinstance(prefix,dict) and prefix.get('source')==composited_source
    source = row['source']
    actual = source['actual']
    if popup is not None and (dpr not in (1,1.5) or kind!='Chromium LayerTree.replaySnapshot' or type(popup) is not int or
            popup not in source.get('ancestry',[]) or not _hard_backdrop_source(row) or
            actual.get('tag')!='INPUT' or actual.get('editor',{}).get('focused') is not True or
            len(actual.get('clips',[]))!=1 or not row['clips'] or
            type(command) is not int or command<5):
        raise ProtocolError('Chromium focus prefix lacks the actual clipped popup owner')
    if transparent is not None and (transparent is not True or dpr!=1.5 or popup is not None or row['clips']):
        raise ProtocolError('Chromium transparent focus backdrop is not a standalone layer')
    if composited or 'compositor_bounds' in evidence or isinstance(prefix,dict) and 'compositor_bounds' in prefix:
        layer = evidence.get('compositor_bounds')
        bounds = actual['bounds']
        if (not composited or transparent is not True or not isinstance(layer,dict) or
                layer.keys()!={'x','y','width','height'} or prefix.get('compositor_bounds')!=layer or
                any(type(value) not in (int,float) or not math.isfinite(value) or value*dpr!=round(value*dpr)
                    for value in layer.values()) or
                any(layer[axis]>bounds[axis]-2 or layer[axis]+layer[extent]<bounds[axis]+bounds[extent]+2
                    for axis,extent in (('x','width'),('y','height')))):
            raise ProtocolError('Chromium focus control differs from the observed compositing layer')
    phase = (0,0)
    if fractional:
        origin,clip = prefix.get('layer_origin'),prefix.get('popup_clip')
        if (not isinstance(origin,list) or len(origin)!=2 or
                any(type(value) not in (int,float) or not math.isfinite(value) for value in origin) or
                not isinstance(clip,dict) or clip.get('bounds')!=actual['clips'][0]['bounds'] or
                type(clip.get('radius')) is not int or clip['radius']<=1):
            raise ProtocolError('Chromium fractional focus phase or clip differs')
        phase = tuple(((actual['bounds'][axis]-value)*dpr)%1 for axis,value in zip(('x','y'),origin,strict=True))
        if .5 not in phase or any(value not in (0,.5) for value in phase):
            raise ProtocolError('Chromium focus control requires the measured half-pixel origin')
    shared = kind=='Chromium LayerTree.replaySnapshot' and (popup is not None or observed_focus_halo(row,dpr) is not None)
    width,height = int(spec[2]+4*dpr),int(spec[3]+4*dpr)
    prefix_source = 'Chromium LayerTree.replaySnapshot'
    if fractional:
        prefix_source = 'independent Chromium clipped focus control'
    elif composited:
        prefix_source = composited_source
    if (not (direct or shared) or
            evidence.get('bounds')!=row['source']['actual']['bounds'] or type(radius) not in (int,float) or radius*dpr!=spec[4] or
            not isinstance(evidence.get('layer_id'),str) or not evidence['layer_id'].isdigit() or
            not isinstance(prefix,dict) or prefix.get('source')!=prefix_source or
            prefix.get('last_command')!=command+3 or (prefix.get('width'),prefix.get('height'))!=(width,height) or
            not 0<width<=544 or not 0<height<=80 or not isinstance(encoded:=prefix.get('rgb'),str) or
            len(encoded)!=4*((3*width*height+2)//3)):
        raise ProtocolError('Chromium focus paint differs from its replay aperture')
    inset = int(2*dpr) if popup is not None else 0
    backing_size = 4*(width-2*inset+int(bool(phase[0])))*(height-2*inset+int(bool(phase[1])))
    if shared and (prefix.get('backdrop_command')!=command-1 or
                   prefix.get('backdrop_sha256')!=hashlib.sha256((b'\x00' if transparent else b'\xff')*backing_size).hexdigest()):
        raise ProtocolError('shared Chromium focus paint has a different backdrop')
    try:
        raw = base64.b64decode(encoded,validate=True)
    except ValueError as exc:
        raise ProtocolError('invalid RGB8 Chromium focus replay') from exc
    if len(raw)!=3*width*height:
        raise ProtocolError('Chromium focus replay omitted physical pixels')
    return raw,width,height,inset


def _observed_opacity_body(spec,fill):
    surface = fill['source'].get('opacity_surface')
    body = surface.get('clipped_body') if isinstance(surface,dict) else None
    if body is None:
        return None
    width,height = int(spec[2]),int(spec[3]+spec[13])
    if (not isinstance(body,dict) or body.get('source')!='Chromium LayerTree.replaySnapshot' or
            body.get('last_command')!=12 or body.get('radius')!=_radius(fill) or
            (body.get('width'),body.get('height'))!=(width,height) or not 0<width<=512 or not 0<height<=128 or
            spec[17]!=struct.unpack('<f',struct.pack('<f',.65))[0] or
            not isinstance(encoded:=body.get('rgba'),str) or len(encoded)!=4*((4*width*height+2)//3)):
        raise ProtocolError('Chromium clipped opacity body differs from its replay aperture')
    try:
        raw = base64.b64decode(encoded,validate=True)
    except ValueError as error:
        raise ProtocolError('invalid clipped Chromium opacity body bytes') from error
    if (len(raw)!=4*width*height or not any(raw[3::4]) or
            any(a and b!=255 for b,a in zip(raw[2::4],raw[3::4],strict=True))):
        raise ProtocolError('Chromium clipped opacity body differs from its blue source')
    return raw,width,height


def _following_popup_shadows(rows, lower, group_key, count_index):
    owners = {f'{owner}.popup' for owner in lower[0]['source'].get('owner_targets',())}
    if not owners:
        return {}
    start = next(i for i,row in enumerate(rows) if row is lower[-1]) + 1
    groups = {}
    for row in rows[start:]:
        group = row.get(group_key)
        if group is not None and owners.intersection(row['source'].get('owner_targets',())):
            groups.setdefault(id(group),[]).append(row)
    return {key: tuple(members) for key,members in groups.items()
            if len(members)==members[0][group_key][count_index]}


def _bind_focus_popup_shadow(pixels, inventories, layers, focus, read_native, *, dpr=1.5):
    group_key,count_index = ('bound_shadow_pair',1) if dpr==1 else ('d3d12_shadow_backdrop',0)
    web,native = (_following_popup_shadows(rows,part,group_key,count_index)
                  for rows,part in zip(inventories,layers,strict=True))
    matched = web.keys() & native.keys()
    if len(matched)!=1:
        return set()
    key, = matched
    web_shadows,native_shadows = web[key],native[key]
    group = web_shadows[0][group_key]
    alpha,span,lines,(shadow_x,shadow_y) = group[count_index+1]
    grouped = dpr == 1.5 and all(row.get('native_shadow_grouped') is True for row in native_shadows)
    rgb,width,height,_ = focus
    left,top = (round((layers[0][0]['bounds'][axis]-2)*dpr) for axis in ('x','y'))
    colors = {}
    for y in range(max(top,shadow_y),min(top+height,shadow_y+lines)):
        for x in range(max(left,shadow_x),min(left+width,shadow_x+span)):
            shadow = alpha[(y-shadow_y)*span+x-shadow_x]
            index = 3*((y-top)*width+x-left)
            if shadow and (dpr == 1 or d3d12_shadow_domain_contains(web_shadows[0], x, y)):
                color = rgb[index:index+3]
                colors[x,y] = index,tuple(code*(256-shadow)//256 for code in color)
    if not colors:
        return set()
    # A grouped draw blends once. Its independently checked white readback
    # provides the RGB8 transmission for the measured opaque lower stack.
    shadow_rgb = None
    if grouped:
        mask = group[2]((255,)*3)
        if mask is None:
            return set()
        shadow_rgb,native_span,native_lines,shift = mask
        if ((native_span,native_lines,shift)!=(span,lines,(shadow_x,shadow_y)) or
                len(shadow_rgb)!=4*span*lines):
            raise ProtocolError('grouped shadow readback aperture differs from the reference')
    readback = read_native(layers[1],popup=() if grouped else native_shadows)
    if readback is None:
        return set()
    native_rgb,native_width,native_height = readback
    if (width,height)!=(native_width,native_height) or len(native_rgb)!=3*width*height:
        raise ProtocolError('focus and popup shadow readback apertures differ')
    allowed = ((*layers[0],*web_shadows),(*layers[1],*native_shadows))
    witnessed = set()
    for xy,(index,web_pixel) in colors.items():
        native_pixel = tuple(native_rgb[index:index+3])
        if grouped:
            x,y = xy
            at = 4*((y-shadow_y)*span+x-shadow_x)
            transmission,green,blue,opaque = shadow_rgb[at:at+4]
            if opaque!=255 or transmission!=green or transmission!=blue:
                continue
            native_pixel = tuple((code*transmission+127)//255 for code in native_pixel)
        if grouped or web_pixel!=native_pixel:
            pixels.setdefault(xy,[]).append((allowed,(web_pixel,native_pixel)))
            witnessed.add(xy)
    return witnessed


def _bind_shadowed_outline(pixels, inventories, layers, read_native):
    outline = layers[0][0]['source']['opaque_outline_surface']
    receipt = outline.get('shadowed')
    if receipt is None:
        return
    if not isinstance(receipt,dict) or type(receipt.get('popup')) is not int:
        raise ProtocolError('invalid Chromium shadowed outline source')
    web,native = (_following_popup_shadows(rows,lower,'bound_shadow_pair',1)
                  for rows,lower in zip(inventories,layers,strict=True))
    matched = [key for key in web.keys() & native.keys()
               if web[key][0]['source'].get('backend_node_id')==receipt.get('popup')]
    if len(matched)!=1:
        return
    key, = matched
    web_shadows,native_shadows = web[key],native[key]
    shadow = web_shadows[0]['source']['isolated_shadow_group']
    left,top,width,height = (int(layers[0][0]['bounds'][name]) for name in ('x','y','width','height'))
    count = width*height
    if (receipt.get('source')!='Chromium LayerTree.replaySnapshot' or
            outline['layer_id']!=shadow['layer_id'] or
            any(type(shadow.get(name)) is not int for name in ('clip_command','white_fill_command')) or
            not outline['command']<shadow['clip_command']<shadow['white_fill_command'] or
            receipt.get('outline_command')!=outline['command'] or
            receipt.get('before_command')!=shadow['clip_command']-1 or
            receipt.get('last_command')!=shadow['white_fill_command']-1 or
            (receipt.get('width'),receipt.get('height'))!=(width,height) or
            not all(isinstance(receipt.get(name),str) and len(receipt[name])==4*((count+2)//3)
                    for name in ('mask','gray'))):
        raise ProtocolError('Chromium shadowed outline differs from its bound paint commands or aperture')
    try:
        mask,gray = (base64.b64decode(receipt[name],validate=True) for name in ('mask','gray'))
    except ValueError as error:
        raise ProtocolError('invalid Chromium shadowed outline bytes') from error
    if len(mask)!=count or len(gray)!=count or not any(mask) or set(mask)-{0,1}:
        raise ProtocolError('Chromium shadowed outline omitted the verified physical pixels')
    if (readback := read_native(layers[1],popup=native_shadows)) is None:
        return
    rgb,span,lines = readback
    if (span,lines)!=(width,height) or len(rgb)!=3*count:
        raise ProtocolError('native shadowed outline differs from its measured aperture')
    allowed = ((*layers[0],*web_shadows),(*layers[1],*native_shadows))
    for i,present in enumerate(mask):
        if present:
            expected = (gray[i],)*3,tuple(rgb[3*i:3*i+3])
            if expected[0]!=expected[1]:
                point = left+i%width,top+i//width
                pixels.setdefault(point,[]).append((allowed,expected))


def _overlapping_popup_shadow_pixels(rows, focus, aperture):
    left,top,width,height = aperture
    boundary = next(i for i,row in enumerate(rows) if row is focus[-1]) + 1
    groups = {id(group):group for row in rows[boundary:] if (group:=row.get('bound_shadow_pair')) is not None}
    pixels = set()
    for group in groups.values():
        for alpha,span,lines,(shadow_x,shadow_y) in group[2:]:
            for y in range(max(top,shadow_y),min(top+height,shadow_y+lines)):
                for x in range(max(left,shadow_x),min(left+width,shadow_x+span)):
                    if alpha[(y-shadow_y)*span+x-shadow_x]:
                        pixels.add((x,y))
    return pixels


def bind_blends(inventories, dpr, root, binary, cache, *, split_coverage=False,
                isolated_opacity=False, fractional_outline=False, outline_controls=None, read_native_outline=None):
    outline_controls = outline_controls or {}
    paired = {}
    for side, rows in zip(('web', 'native'), inventories, strict=True):
        for key, layers in _stacks(rows,side,dpr,split_coverage,fractional_outline,outline_controls,
                                   wide_focus=read_native_outline is not None):
            paired.setdefault(key, {}).setdefault(side, []).append(layers)
        if isolated_opacity:
            for key,layers in _isolated_opacity_stacks(rows,side,dpr,split_coverage,d3d12_rounded_rgb8=fractional_outline):
                paired.setdefault(key,{}).setdefault(side,[]).append(layers)
    valid = {key: (sides['web'][0], sides['native'][0]) for key, sides in paired.items()
             if len(sides) == 2 and all(len(value) == 1 for value in sides.values())}
    # A paired focus stack already covers its translated shadow and fill.
    # Keep the complete stack as the single witness for those exact layers.
    def fill_pair(layers):
        return tuple(tuple(id(row) for row in side if row['kind'] != 'outline') for side in layers)

    outlined = {fill_pair(layers) for (spec, _, _), layers in valid.items() if spec[14] > 0}
    isolated_solid = {fill_pair(layers) for (spec, _, _), layers in valid.items() if len(spec) > 20 and spec[20]}
    independent_outlines = {tuple(tuple(map(id,side)) for side in layers)
                            for (spec, _, _), layers in valid.items()
                            if (len(spec)>21 and spec[21]) or (len(spec)>23 and spec[23])}
    valid = {key: layers for key, layers in valid.items()
             if (key[0][5] or fill_pair(layers) not in outlined)
             and (len(key[0]) != 18 or fill_pair(layers) not in isolated_solid)
             and (len(key[0])>21 or tuple(tuple(map(id,side)) for side in layers) not in independent_outlines)}
    wide = {key for key in valid if dpr==1.5 and key[0][23:]==(True,) and
            not _focus_mask_fits(key[0][2],key[0][3],key[0][7])}
    needed = list(dict.fromkeys(key[0] for key in valid if key not in wide and key[0] not in cache))
    for start in range(0, len(needed), 32):
        _batch(root, binary, needed[start:start+32], cache)
    pixels = {}
    for (spec, dx, dy), layers in valid.items():
        focus = _observed_focus_prefix(spec,layers[0][0],dpr) if len(spec)>23 and spec[23] else None
        popup_focus = (_bind_focus_popup_shadow(pixels,inventories,layers,focus,read_native_outline,dpr=dpr)
                       if read_native_outline is not None and focus and focus[-1]==0 else ())
        is_wide = (spec,dx,dy) in wide
        shadowed = None
        if (focus and read_native_outline is not None and (dpr==1 or is_wide and focus[-1]==0) and
                (native := read_native_outline(layers[1])) is not None):
            x,y = dx+int(spec[0]),dy+int(spec[1])
            shadowed = (_overlapping_popup_shadow_pixels(inventories[0],layers[0],(x-2,y-2,*focus[1:3]))
                        if dpr==1 else set())
            _bind_focus_outline_readback(pixels,layers,focus,native,x,y,dpr,shadowed=shadowed)
            shadowed.difference_update(popup_focus)
            if not shadowed:
                continue
        if is_wide:
            continue
        geometry = (spec[2]/dpr,spec[3]/dpr,spec[4]/dpr) + ((True,) if spec[8]>0 else ())
        control = outline_controls[_outline_control_key(geometry,spec[10],dpr)] if len(spec)>21 and spec[21] else None
        if control and dpr==1:
            if len(layers[0])==2 and read_native_outline is not None:
                _bind_shadowed_outline(pixels,inventories,layers,read_native_outline)
            fill = layers[0][-2]['source']
            receipt = fill['opaque_outline_surface']
            backdrop = receipt.get('popup_backdrop') if fill.get('actual',{}).get('clips') else receipt.get('shared_backdrop')
            if backdrop is None:
                backdrop = receipt.get('root_backdrop')
            if backdrop is not None:
                width,height = control[1:]
                encoded = backdrop['rgb']
                try:
                    raw = base64.b64decode(encoded,validate=True)
                except ValueError as error:
                    raise ProtocolError('invalid Chromium outline replay bytes') from error
                if len(raw)!=3*width*height:
                    raise ProtocolError('Chromium outline replay differs from its aperture')
                control = raw,width,height
        opacity_body = (_observed_opacity_body(spec,layers[0][1]) if dpr==1.5 and len(spec)>20 and spec[20] else None)
        for (x, y), values in cache[spec].items():
            if shadowed is not None and (x+dx,y+dy) not in shadowed:
                continue
            if control:
                rgb,width,height = control
                px,py = x-int(spec[0]),y-int(spec[1])
                if not 0 <= px < width or not 0 <= py < height:
                    raise ProtocolError('native outline witness exceeds the matching Chromium aperture')
                at=3*(py*width+px)
                values=tuple(rgb[at:at+3]),values[1]
            if focus:
                rgb,width,height,inset = focus
                px,py = x-int(spec[0])+int(2*dpr),y-int(spec[1])+int(2*dpr)
                if not (inset<=px<width-inset and inset<=py<height-inset):
                    continue
                at = 3*(py*width+px)
                values = tuple(rgb[at:at+3]),values[1]
            if opacity_body is not None:
                rgba,width,height = opacity_body
                if not 0<=x<width or not 0<=y<height:
                    continue
                at = 4*(y*width+x)
                alpha = rgba[at+3]
                scale = 1+int(spec[17]*255)
                background = 255-alpha*scale//256
                values = (tuple(background+((code*alpha+127)//255)*scale//256 for code in rgba[at:at+3]),values[1])
            pixels.setdefault((x + dx, y + dy), []).append((layers, values))
    return pixels


def _bind_focus_outline_readback(pixels, layers, focus, native, x, y, dpr, *, shadowed=()):
    rgb,width,height = native
    web,web_width,web_height,inset = focus
    if ((web_width,web_height)!=(width,height) or len(rgb)!=3*width*height or
            2*inset>=min(width,height)):
        raise ProtocolError('focus readback and Chromium replay apertures differ')
    left,top = x-int(2*dpr),y-int(2*dpr)
    for dy in range(inset,height-inset):
        for dx in range(inset,width-inset):
            at = 3*(dy*width+dx)
            values = tuple(web[at:at+3]),tuple(rgb[at:at+3])
            point = left+dx,top+dy
            if values[0]!=values[1] and point not in shadowed:
                pixels.setdefault(point,[]).append((layers,values))


def pixel_inside_fill(row, x, y, dpr, *, rounded_core=False):
    px,py,right,bottom = x/dpr,y/dpr,(x+1)/dpr,(y+1)/dpr

    def contains_pixel(bounds):
        return (bounds['x'] <= px and right <= bounds['x']+bounds['width'] and
                bounds['y'] <= py and bottom <= bounds['y']+bounds['height'])

    bounds = row['bounds']
    radii = row['radii']
    radius = max(radii) if isinstance(radii,(tuple,list)) else radii
    if not contains_pixel(bounds) or not all(contains_pixel(clip) for clip in row['clips']):
        return False
    # The central strips are provably covered. A bound rounded popup uses
    # the furthest point of the whole pixel with half a physical pixel of AA.
    dx = max(bounds['x']+radius-px,right-(bounds['x']+bounds['width']-radius),0)
    dy = max(bounds['y']+radius-py,bottom-(bounds['y']+bounds['height']-radius),0)
    if dx==0 or dy==0:
        return True
    return rounded_core and math.hypot(dx,dy)<=radius-.5/dpr


def opaque_pixel_fill(row, coverage, x, y, dpr, *, rounded_core=False):
    return (coverage == 1 and row['kind'] == 'fill' and row['alpha'] == 1 and row['opacity'] == 1 and
            all(opacity == 1 for _,opacity in row['groups']) and
            pixel_inside_fill(row,x,y,dpr,rounded_core=rounded_core))


def neutral_shadow_contribution_matches(web_alpha, native_rgb, code_limit):
    r, g, b = native_rgb
    return r == g == b and abs(255 - r - web_alpha) <= code_limit


def d3d12_shadow_domain_contains(row, x, y):
    if (domain := row.get('d3d12_shadow_domain')) is None:
        return False
    mask, width, height, (left, top) = domain
    dx, dy = x - left, y - top
    return 0 <= dx < width and 0 <= dy < height and bool(mask[dy * width + dx])


def verified_blend(pixels, x, y, dpr, sides, observed, *, encode=None):
    entries = pixels.get((x,y))
    if not entries:
        return None
    px, py = (x + .5) / dpr, (y + .5) / dpr
    def opaque_backdrop_index(allowed, side, rounded_core):
        coverage = side.get('coverages')
        if coverage is None:
            return None
        backing = None
        for index, row in enumerate(side['active']):
            if any(row is member for member in allowed):
                break
            if (row.get('color')==(1,)*3 and opaque_pixel_fill(row,coverage[index],x,y,dpr,rounded_core=rounded_core)
                    and all(member['groups']==row['groups'] for member in allowed)):
                backing = index
        return backing

    def admissible(allowed, side, backing, popup, white_outline, full_clip):
        active = side['active']
        group_key = 'bound_shadow_pair' if dpr==1 else 'd3d12_shadow_backdrop'
        group = allowed[-1].get(group_key)
        if group is not None and (not active or active[-1].get(group_key) is not group or
                all(row.get(group_key) is group for row in active) or
                dpr != 1 and not d3d12_shadow_domain_contains(allowed[-1], x, y)):
            return False
        if (backing is not None and (dpr == 1 or popup is not None or white_outline) and
                (popup is None or (active[backing]['bounds'],_radius(active[backing]))==popup)):
            # Earlier paint cannot contribute through the verified opaque
            # backing. Keep every subsequent write for the order check.
            active = active[backing+1:]
        observed_order = [item for item in allowed if any(item is row for row in active)]
        return (active and len(observed_order) == len(active) and
                all(a is b for a, b in zip(observed_order, active, strict=True)) and
                all(clip['x'] <= px < clip['x'] + clip['width'] and clip['y'] <= py < clip['y'] + clip['height']
                    for row in allowed for clip in row.get('clips', ())) and
                (not full_clip or all(clip['x'] <= x/dpr and (x+1)/dpr <= clip['x']+clip['width'] and
                    clip['y'] <= y/dpr and (y+1)/dpr <= clip['y']+clip['height']
                    for row in allowed for clip in row.get('clips', ()))))

    matches = 0
    for layers, expected in entries:
        clear_outline = len(layers[0])==2 and 'verified_clear_outline_aperture' in layers[0][0]
        web_fill = layers[0][-2] if len(layers[0])==3 or clear_outline else {}
        source = web_fill.get('source',{})
        outline = source.get('opaque_outline_surface') or {}
        geometry = outline.get('geometry',{})
        layout_offset = geometry.get('layout_offset')
        white_outline = dpr==1.5 and (clear_outline or
            geometry.get('shadow') is True and (layout_offset is not None or geometry.get('color')==list(_GRAY_OUTLINE)))
        shared = outline.get('shared_backdrop') or (outline.get('popup_backdrop') if layout_offset is not None else None)
        focus = (source.get('focus_halo') or {}).get('focus_prefix') or {}
        enclosed = bool(source.get('actual',{}).get('clips') and
                        (outline.get('popup_backdrop') is not None or focus.get('popup_backdrop') is not None))
        backings = [opaque_backdrop_index(allowed,side,enclosed) for allowed,side in zip(layers,sides,strict=True)]
        active = sides[0]['active']
        base = active[backings[0] or 0] if active else None
        base_source = base.get('source',{}) if base else {}
        if shared is not None and base_source.get('backend_node_id')!=shared.get('node'):
            continue
        if clip := geometry.get('layout_clip'):
            if shared is None:
                continue
            bounds = web_fill['bounds']
            outer = base['bounds']
            if any(outer[name] != clip[name] + (bounds[name] if name in ('x','y') else 0) for name in outer) or (
                    _radius(base) != clip['radius']):
                continue
        popup = None
        if dpr==1.5 and focus.get('source')=='independent Chromium clipped focus control':
            if backings[0] is None:
                continue
            clip = focus['popup_clip']
            if (base_source.get('backend_node_id')!=focus['popup_backdrop'] or
                    base_source.get('actual',{}).get('bounds')!=clip['bounds'] or _radius(base)!=clip['radius']):
                continue
            popup = base['bounds'],clip['radius']
        if (all(admissible(rows,side,backing,popup,white_outline,layout_offset is not None or clear_outline)
                for rows,side,backing in zip(layers,sides,backings,strict=True)) and
                (expected if encode is None else encode(expected))==observed):
            matches += 1
    return observed[0] if matches == 1 else None
