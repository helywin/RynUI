"""Pilot AND gates using existing logical ROI and local raster metric contracts.

This is deliberately not the full stage 6 typography/color/animation comparator.
Missing calibration or actual font/ROI evidence is an error, never a weaker pass.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import re
import platform
import struct
from collections import Counter
from functools import lru_cache, reduce
from pathlib import Path

from .adapters import RunError
from .oracle import exact
from .protocol import ROOT, ProtocolError, validate
from .regions import (crop_rgba, geometry, physical_box, raster_metrics, rect, relative, union, sample_anchor, paired_text_groups,
                      capture_aperture, vertical_capture_slices, _is_window_paint, web_sample_paint_root)
from .runner_evidence import artifact, metrics
from .calibration import CAPS, gaussian_rounded_shadow, rounded_distance
from .pilots import displayed_slot_text
from .shape_blend_witness import (_rgb8, d3d12_shadow_domain_contains, flat_black_fill_bytes,
                                  neutral_shadow_contribution_matches, opaque_outline_controls, opaque_pixel_fill,
                                  pixel_inside_fill, verified_blend)
from .shape_witness import ShapeWitnesses, locked_edge_value

LEGACY_DIAGNOSTIC_CAPS = {'geometry.logical_px': .25, 'pixels.max_channel_residual': 0,
        'pixels.coverage_mass_relative_error': .05, 'pixels.contour_distance_px': .5,
        'text.coverage_mass_relative_error': .05, 'text.contour_distance_px': 1}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def algorithm_hash():
    from .protocol import FIXTURES
    files={name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
           for name in ('comparison.py', 'regions.py', 'color_metrics.py','calibration.py','schema_definitions.py',
                        'pilots.py','glyph_witness.py','formal_icon_source.py','shape_witness.py','shape_blend_witness.py',
                        'native_shadow_witness.py')}
    files['profile.schema.json']=hashlib.sha256((FIXTURES/'profile.schema.json').read_bytes()).hexdigest()
    return digest(files)


def binding(case, native, web):
    from .calibration import required
    n, w = native['hello']['provenance'], web['hello']['provenance']
    source=source_description(n,w)
    environment=environment_description(case,n,w,metrics(native,'native'),capture_description(native))
    return {'algorithm_hash': algorithm_hash(),
            'source_hash': digest(source), 'environment_hash': digest(environment),
            'font_hashes': [f['sha256'] for f in case['fixture']['fonts']], 'font_policy': case['fixture']['font_policy']}


def source_description(native,web):
    from .calibration import required
    required(native,('source',),'native source')
    required(web,('source_commit','source_tree_sha256','source_closure'),'official source')
    return {'native':native['source'],'official_commit':web['source_commit'],
            'official_tree':web['source_tree_sha256'],'closure':web['source_closure']}


def capture_description(native):
    from .calibration import required
    checkpoint=next(iter(native['checkpoints'].values()))
    capture=checkpoint['captures'][0]
    raw=checkpoint['resources'].get('readback',{})
    required(raw,('source_channel_order','clear_rgba'),'native actual readback')
    policies={}
    for checkpoint in native['checkpoints'].values():
        for target in checkpoint['targets']:
            for text in target['text']:
                if text.get('kind')=='icon-font':continue
                for run in text.get('font_runs',[]):
                    policy=required(run['font'],('raster_policy',),'actual native font')['raster_policy']
                    policies[digest(policy)]=policy
    if not policies:
        raise RunError(3,'calibration','actual native font raster policy is unavailable')
    icon_rasterizer = native.get('hello', {}).get('provenance', {}).get('icon_rasterizer', 'freetype')
    if icon_rasterizer not in ('freetype', 'skia-svg-a8'):
        raise RunError(3, 'calibration', 'actual native icon raster policy is unavailable')
    shape_rasterizer = native.get('hello', {}).get('provenance', {}).get('shape_rasterizer', 'shader')
    if shape_rasterizer not in ('shader', 'skia-rounded-coverage'):
        raise RunError(3, 'calibration', 'actual native shape raster policy is unavailable')
    return {**required(capture,('framebuffer_format','channel_order','alpha','color_profile'),'native original storage'),
            'source_channel_order':raw['source_channel_order'],'clear_rgba':raw['clear_rgba'],
            'font_raster_policies':[policies[key] for key in sorted(policies)],
            'icon_rasterizer': icon_rasterizer, 'shape_rasterizer': shape_rasterizer}


def environment_description(case,native,web,actual_metrics,capture_facts):
    from .calibration import required
    from .device_metrics import stable_device_metrics
    native_fields=('preset','configuration','toolchain','platform','backend','shader','gpu','font_policy')
    n=required(native,native_fields,'native environment')
    gpu = n['gpu']
    gpu_fields = ('name', 'driver_version', 'driver_name', 'driver_info')
    if not isinstance(gpu, dict) or any(type(gpu.get(key)) is not str for key in gpu_fields):
        raise RunError(3, 'calibration', 'actual native GPU binding lacks the driver observation fields')
    # SDL's D3D12 backend records the adapter description and DXGI UMD version.
    # Keep the recorded empty strings in the binding so a change still invalidates it.
    required_gpu_fields = gpu_fields[:2] if n['backend'].lower() in ('d3d12', 'direct3d12') else gpu_fields
    for key in required_gpu_fields:
        if not gpu[key].strip():
            raise RunError(3, 'calibration', 'actual native GPU binding unavailable: ' + key)
    required(web,('browser','environment'),'Web environment')
    required(web['browser'],('version','executable_sha256','revision','launch_args','actual_gpu','os','release','arch'),'actual browser')
    libraries=required(web['environment'],('browser_libraries','browser_sha256','node_sha256'),'browser library/tool closure')
    os_fields={'system':platform.system(),'release':platform.release(),'version':platform.version(),'machine':platform.machine()}
    required(os_fields,tuple(os_fields),'OS/build')
    return {'native':n,'native_capture':capture_facts,'metrics':stable_device_metrics(actual_metrics),'web':web['browser'],'libraries':libraries,
            'os':os_fields,'fonts':case['fixture']['fonts']}


def profile_thresholds(profile, expected, identity, *, image_module=None,native_binary_sha256=None, proof=None):
    if profile.get('calibration_kind') != 'pilot-independent-v1' or not profile.get('evidence'):
        raise RunError(3, 'calibration', 'profile has no independent pilot evidence; hand-written calibrated declarations are invalid')
    validate('profile', profile)
    if profile['identity'] != identity or not profile['calibrated']:
        raise RunError(3, 'calibration', 'no calibrated profile for selected case/environment')
    for key, value in expected.items():
        if not exact(profile[key], value):
            raise RunError(3, 'calibration', 'profile binding differs: ' + key)
    if profile['masks']:
        raise RunError(2, 'calibration', 'pilot requires empty masks; protected content cannot be excluded')
    if proof is not None:
        return proof.thresholds_for(profile,image_module,native_binary_sha256)
    from .calibration import verify_profile_evidence
    return verify_profile_evidence(profile,image_module=image_module,native_binary_sha256=native_binary_sha256)


def decoded(image_module, path, capture):
    with image_module.open(path) as image:
        if image.size != (capture['width'], capture['height']):
            raise ProtocolError('decoded capture dimensions differ')
        return image.convert('RGBA').tobytes(), image.size


def _crop_pair(images, reference, native, origins, dpr, guard):
    common = union(relative(reference, origins[0]), relative(native, origins[1]))
    box = physical_box(common, dpr, guard)
    return _crop_pair_box(images,box,origins,dpr)


def _crop_pair_box(images,box,origins,dpr):
    crops = []
    for (data, size), origin in zip(images, origins):
        # Fractional origin phases must match; no subpixel shift/resampling.
        ox, oy = origin['x'] * dpr, origin['y'] * dpr
        if abs(ox - round(ox)) > 1e-6 or abs(oy - round(oy)) > 1e-6:
            raise RunError(3, 'environment', 'sample origin has uncalibrated fractional physical phase')
        absolute = (box[0] + round(ox), box[1] + round(oy), box[2] + round(ox), box[3] + round(oy))
        crops.append(crop_rgba(data, size, absolute))
    return crops, (box[2] - box[0], box[3] - box[1]), box


def _font_evidence(target, side, fonts, provenance):
    allowed = {(f['sha256'], f['face_index']) for f in fonts}
    weights = {(f['sha256'], f['face_index']): f['weight'] for f in fonts}
    if side == 'native':
        for text in target['text']:
            if text.get('kind') == 'icon-font' or not text.get('content'):
                continue
            if (text.get('font_coverage_available') is not True or text.get('missing_font_scalars') != [] or
                    text.get('replacement_count') != 0 or not text.get('font_runs')):
                raise RunError(3, 'environment', 'native actual font coverage/run is missing or invalid')
            for run in text['font_runs']:
                font = run.get('font', {})
                key = (font.get('sha256'), font.get('face_index'))
                source = 'pinned-file' if provenance.get('font_policy', 'pinned') == 'pinned' else 'system-file'
                if ((font.get('sha256'), font.get('face_index')) not in allowed or
                        font.get('source') != source or type(font.get('logical_pixel_size')) not in (int, float) or
                        font['logical_pixel_size'] <= 0 or type(font.get('bold')) is not bool or type(font.get('italic')) is not bool or
                        font.get('bold') and weights.get(key, 0) < 600 or font.get('italic')):
                    raise RunError(3, 'environment', 'native font source/face or unlocked synthesis differs')
    else:
        sources = provenance.get('actual_font_sources', [])
        if {(f.get('sha256'), f.get('face_index')) for f in sources} != allowed:
            raise RunError(3, 'environment', 'Web actual font byte sources differ')
        names = {name for f in sources for name in f.get('names', {}).get('6', [])}
        faces = target['tokens'].get('platform_fonts')
        if _text_rows(target,'web') and (not faces or any(
                f.get('isCustomFont') is not True or f.get('postScriptName') not in names for f in faces)):
            raise RunError(3, 'environment', 'Web selected font face/fallback is unverified')


def _css_number(value):
    if type(value) in (int, float):
        return value
    if isinstance(value, str) and value.endswith('px'):
        return float(value[:-2])
    raise ProtocolError('unsupported token unit; a recipe mapping is required')


def _text_rows(target, side):
    rows=[t for t in target['text'] if t.get('content') and t.get('semantic_role')!='unused-base' and
          (t.get('semantic_role') in ('selector-caption','editor-hint') or
           t.get('kind') not in ('editor-selected','editor-placeholder','icon-font'))]
    if side=='web':
        rows=[text for text in rows if not _suppressed_web_text(text)]
    # DOM text and UA editor text are independent semantic streams. A Select
    # value can paint a static label with its editor's base or placeholder face.
    return sorted(rows,key=lambda t: bool(t.get('editable') or t.get('semantic_role')=='editor-hint' or
                                          t.get('kind')=='editor-base' and t.get('semantic_role')!='selector-caption'))


def _suppressed_web_text(text):
    clip=text.get('zero_clip',{})
    bounds=clip.get('bounds',{})
    clips=('hidden','clip','scroll','auto')
    return (text.get('actual_ancestor_opacity')==0 or text.get('hidden_visibility') in ('hidden','collapse') or
            bounds.get('width')==0 and clip.get('overflow_x') in clips or
            bounds.get('height')==0 and clip.get('overflow_y') in clips)


def _text_advance_error(web,native,*,layered):
    raw=abs(web['advance']-native['advance'])
    if not layered or len(web['content'])!=1 or len(web['boxes'])!=1:
        return raw
    box=web['boxes'][0]
    if (box['width']!=web['advance'] or any(abs(edge*64-round(edge*64))>1e-6
            for edge in (box['x'],box['x']+box['width']))):
        return raw
    # The locked DOM Range reports each endpoint in Blink's 26.6 layout grid.
    # Its width is a difference of two rounded endpoints; the native advance
    # retains the unrounded shaping position. Charge the residual outside the
    # two endpoint intervals, while preserving the raw hard cap.
    return raw if raw>CAPS['text.geometry_logical_px'] else max(0.,raw-2/64)


def _declared_text(case, target):
    fixture = case['fixture']
    if target == case['native']['sample_id']:
        required = []
        def visit(node):
            if node.get('component') == 'Typography.Text':
                value = node.get('content') if 'content' in node else fixture['slots'].get(node.get('target'), {}).get(node.get('slot'))
                if isinstance(value, str) and value:
                    required.append(value)
            for child in node.get('children', []):
                visit(child)
        visit(fixture.get('props', {}).get('composition', {}))
        return required
    slots = fixture.get('slots', {}).get(target, {})
    return [displayed_slot_text(fixture,target,key,value) for key,value in slots.items()
            if key in ('content','prefix','suffix') and isinstance(value,str) and value]


def _local_background(target, context_background):
    value = target['tokens'].get('backgroundColor')
    if value is None:
        raise ProtocolError('missing actual computed local text/icon background')
    match = re.fullmatch(r'rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*([\d.]+))?\s*\)', value)
    if not match:
        raise RunError(3, 'calibration', 'text/icon background has no supported computed-color calibration')
    rgb = tuple(int(x) for x in match.groups()[:3])
    alpha = float(match[4]) if match[4] else 1
    if any(x > 255 for x in rgb) or alpha not in (0, 1):
        raise RunError(3, 'calibration', 'semi-transparent local background needs later alpha calibration')
    return (*rgb, 255) if alpha else context_background


def _css_rgba(value):
    if not isinstance(value,str):
        raise RunError(3,'calibration','actual computed color unavailable')
    match=re.fullmatch(r'rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*([\d.]+))?\s*\)',value)
    if not match:
        raise RunError(3,'calibration','unsupported actual CSS color')
    rgb=tuple(int(v)/255 for v in match.groups()[:3]);alpha=float(match[4] or 1)
    if any(not 0<=v<=1 for v in (*rgb,alpha)):
        raise ProtocolError('actual CSS color is outside encoded SDR scope')
    return (*rgb,alpha)


def _actual_material(target,role,expected,*,require_input_paint=False,shape=None):
    """Actual retained paint, never a native Theme recipe or fixture declaration."""
    tokens=target['tokens']
    if 'paint' in tokens:
        paint=tokens['paint']
        if paint.get('source')!='published-retained-input-fragment' or paint.get('status')!='published' or paint.get('branch_active') is not True:
            raise RunError(3,'calibration','Input/Select actual retained paint is unavailable')
        owner=paint.get('owner',{})
        if not owner.get('generation') or not paint.get('layers'):
            raise ProtocolError('Input paint has no live owner/generation/layers')
        layers=[r for r in paint['layers'] if r['role']==role]
        if not layers:
            raise RunError(3,'calibration','required retained Input paint role is absent: '+role)
        active=[r for r in layers if r['exists'] and not r['hidden'] and not r['clipped']]
        if expected[3]==0 and not active:
            return True
        if not active or any(not r['in_fragment'] or not r.get('actual') for r in active):
            raise RunError(3,'calibration','required retained Input paint is absent/clipped')
        for row in active:
            material=row['actual']
            if material['paint_present'] or material['translation'] != [0,0]:
                raise RunError(3,'calibration','Input paint is outside independent pilot material scope')
            if shape is not None:
                if (not row.get('primitive',{}).get('generation') or material.get('kind') not in (0,2) or
                        material.get('offset')!=[0,0] or material.get('blur')!=0 or material.get('spread')!=0):
                    raise RunError(3,'calibration','retained Input material/identity lacks matching finite controls')
                if role=='background' and material['kind']!=0:
                    return False
                bounds,radius,width=shape
                inset=dict(x=bounds['x']+width,y=bounds['y']+width,
                    width=max(0,bounds['width']-2*width),height=max(0,bounds['height']-2*width))
                allowed=[(bounds,radius),(inset,max(0,radius-width))]
                if not any(all(abs(material['bounds'][k]-candidate[k])<=.25 for k in candidate) and
                        abs(material['radius']-r)<=.25 for candidate,r in allowed):
                    return False
                if role=='border' and material['kind']==2 and abs(material.get('outline_width',-1)-width)>.25:
                    return False
            if any(abs(a-b)>1e-6 for a,b in zip(material['color'][:3],expected[:3])) or abs(material['color'][3]*material['opacity']-expected[3])>1e-6:
                return False
    else:
        raise RunError(3,'calibration','actual published retained paint is required; Theme/presentation colors are not paint evidence')
    return True


def _css_parts(value, delimiter=','):
    """Split only outside parentheses/quotes; rgba commas are not shadow separators."""
    if not isinstance(value,str):raise ProtocolError('CSS observation is not text')
    result=[];start=0;depth=0;quote=None;escaped=False
    for i,char in enumerate(value):
        if escaped:escaped=False;continue
        if char=='\\':escaped=True;continue
        if quote:
            if char==quote:quote=None
        elif char in ('"',"'"):quote=char
        elif char=='(':depth+=1
        elif char==')':
            depth-=1
            if depth<0:raise ProtocolError('unbalanced CSS function')
        elif char==delimiter and depth==0:
            result.append(value[start:i].strip());start=i+1
    if quote or depth:raise ProtocolError('unbalanced CSS value')
    result.append(value[start:].strip())
    return result


def css_shadows(value):
    if value=='none':return []
    result=[]
    for ordinal,part in enumerate(_css_parts(value)):
        colors=re.findall(r'rgba?\([^()]*\)',part)
        if len(colors)!=1:raise RunError(3,'calibration','shadow has unsupported computed color')
        color=_css_rgba(colors[0]);tokens=part.replace(colors[0],'').split()
        inset='inset' in tokens
        if inset:tokens.remove('inset')
        if not 2<=len(tokens)<=4:raise ProtocolError('shadow needs two to four finite lengths')
        lengths=[_css_number(token) for token in tokens]
        if any(not math.isfinite(x) for x in lengths):raise ProtocolError('nonfinite shadow geometry')
        lengths += [0]*(4-len(lengths))
        if lengths[2]<0:raise ProtocolError('negative shadow blur')
        result.append(dict(ordinal=ordinal,inset=inset,offset=lengths[:2],blur=lengths[2],spread=lengths[3],color=color))
    return result


def _inset(bounds,amount):
    top,right,bottom,left=(amount,)*4 if isinstance(amount,(int,float)) else amount
    return dict(x=bounds['x']+left,y=bounds['y']+top,width=max(0,bounds['width']-left-right),height=max(0,bounds['height']-top-bottom))


def _support(layer):
    b=layer['bounds'];kind=layer['kind']
    if kind=='shadow':
        # Four sigma includes every RGB8-observable Gaussian tail; guard remains
        # separate. This changes capture accounting, never the physical AA band.
        extent=max(0,layer['spread'])+2*layer['blur']
        return dict(x=b['x']+layer['offset'][0]-extent,y=b['y']+layer['offset'][1]-extent,
                    width=b['width']+2*extent,height=b['height']+2*extent)
    if kind=='outline':return _inset(b,-layer['offset_width']-layer['width'])
    return b


def _contains(bounds,point):
    return bounds['x']<=point[0]<bounds['x']+bounds['width'] and bounds['y']<=point[1]<bounds['y']+bounds['height']


def _pixel_aperture_overlaps(bounds,point,dpr):
    x,y=point[0]*dpr,point[1]*dpr
    left,top=bounds['x'],bounds['y']
    return (x+.5>left*dpr and x-.5<(left+bounds['width'])*dpr and
            y+.5>top*dpr and y-.5<(top+bounds['height'])*dpr)


def _glyph_aperture(row, box, dpr):
    left,top,right,bottom=box
    for rect in (row['bounds'],*row['clips']):
        left=max(left,math.ceil(rect['x']*dpr-.5))
        top=max(top,math.ceil(rect['y']*dpr-.5))
        right=min(right,math.ceil((rect['x']+rect['width'])*dpr-.5))
        bottom=min(bottom,math.ceil((rect['y']+rect['height'])*dpr-.5))
    return (left,top,right,bottom) if left<right and top<bottom else None


def _glyph_mask_ink_pixels(support, aperture):
    mask, origin_x, origin_y = support
    left, top, right, bottom = aperture
    mask_left = origin_x + mask.left
    mask_top = origin_y + mask.top
    for y in range(max(top, mask_top), min(bottom, mask_top + mask.height)):
        for x in range(max(left, mask_left), min(right, mask_left + mask.width)):
            if mask.at(x - origin_x, y - origin_y):
                yield x, y


def _glyph_in_sampled_region(row, box, dpr):
    aperture = _glyph_aperture(row,box,dpr)
    if aperture is None:
        return False
    support=row.get('native_glyph_mask')
    if support is None:
        return True
    # The submitted quad includes transparent atlas padding. A context tile
    # that only intersects that padding cannot independently witness ink.
    return any(_glyph_mask_ink_pixels(support, aperture))


def _glyph_fully_occluded(row, later_layers, dpr):
    if row['groups']:
        return False
    visible = row['bounds']
    for clip in row['clips']:
        visible = _clip_intersection(visible,clip)
    if visible['width']<=0 or visible['height']<=0:
        return False
    guard = 1/dpr
    for layer in later_layers:
        if (layer['kind']!='fill' or layer['alpha']!=1 or layer['opacity']!=1 or layer['groups'] or
                any(_clip_intersection(visible,clip)!=visible for clip in layer['clips'])):
            continue
        x,y,w,h = (layer['bounds'][key] for key in ('x','y','width','height'))
        # These two interior bands avoid the rounded corners and the entire
        # AA fringe. A later opaque fill must cover the full clipped glyph.
        inset = max(guard,layer['radii'])
        for dx,dy in ((inset,guard),(guard,inset)):
            interior = dict(x=x+dx,y=y+dy,width=w-2*dx,height=h-2*dy)
            if _clip_intersection(visible,interior)==visible:
                return True
    return False


def _sampled_glyph_ink_occluded(row, later_layers, box, dpr):
    support = row.get('native_glyph_mask')
    aperture = _glyph_aperture(row,box,dpr)
    if support is None or aperture is None:
        return False
    fills = [layer for layer in later_layers if layer['kind']=='fill' and layer['alpha']==1 and
             layer['opacity']==1 and all(opacity==1 for _,opacity in layer['groups'])]
    if not fills:
        return False
    # The independent raster mask skips transparent padding.
    # Every sampled ink pixel still needs a fully opaque later write.
    found_ink = False
    for px,py in _glyph_mask_ink_pixels(support, aperture):
        found_ink = True
        if not any(opaque_pixel_fill(fill,1,px,py,dpr) for fill in fills):
            return False
    return found_ink


_PAINT_BIN_PHYSICAL_PX = 32


def _paint_bins(layers,box,dpr):
    """Index conservative physical support while preserving source paint order."""
    bins={}
    block=_PAINT_BIN_PHYSICAL_PX
    for row in layers:
        support=_inset(_support(row),-1/dpr)
        left=max(math.floor(support['x']*dpr),box[0])
        top=max(math.floor(support['y']*dpr),box[1])
        right=min(math.ceil((support['x']+support['width'])*dpr),box[2])
        bottom=min(math.ceil((support['y']+support['height'])*dpr),box[3])
        if right<=left or bottom<=top:
            continue
        for y in range(top//block,(bottom-1)//block+1):
            for x in range(left//block,(right-1)//block+1):
                bins.setdefault((x,y),[]).append((row,support))
    return bins


def _layered_pixels(crops,size,box,bins,counts,dpr):
    block=_PAINT_BIN_PHYSICAL_PX
    white=tuple(b'\xff\xff\xff\xff'*length for length in range(block+1))
    for y in range(box[1],box[3]):
        logical_y=(y+.5)/dpr
        index=(y-box[1])*size[0]
        row_bin=y//block
        for column_bin in range(box[0]//block,(box[2]-1)//block+1):
            x=max(box[0],column_bin*block)
            end=min(box[2],(column_bin+1)*block)
            length=end-x
            key=(column_bin,row_bin)
            start_byte=index*4
            end_byte=start_byte+length*4
            # Both independent source predictions and both actual spans are
            # opaque white. A shared stray pixel still takes the normal path.
            if (key not in bins[0] and key not in bins[1] and
                    crops[0][start_byte:end_byte]==crops[1][start_byte:end_byte]==white[length]):
                counts['guard']+=length
            else:
                # The vertical support and horizontal bounds are invariant
                # across this scanline span. Preserve each bin's paint order.
                candidates=tuple(tuple((row,support['x'],support['x']+support['width'])
                                       for row,support in scene.get(key,())
                                       if support['y']<=logical_y<support['y']+support['height'])
                                 for scene in bins)
                for offset in range(length):
                    yield index+offset,x+offset,y,logical_y,candidates
            index+=length


def _shape_distance(point,bounds,radii):
    radius=radii[(0 if point[1]<bounds['y']+bounds['height']/2 else 3) if point[0]<bounds['x']+bounds['width']/2
                  else (1 if point[1]<bounds['y']+bounds['height']/2 else 2)] if isinstance(radii,(tuple,list)) else radii
    return rounded_distance(*point,bounds,radius)


def _shadow_edge(row):
    spread=row['spread'] if row['kind']=='shadow' else -row['spread']
    bounds=_inset(row['bounds'],-spread)
    bounds['x']+=row['offset'][0]
    bounds['y']+=row['offset'][1]
    radius=row['radii']
    return bounds,max(0,radius+spread) if radius>0 else 0


def _shadow_tail(row,point,dpr):
    bounds,radius=_shadow_edge(row)
    if min(bounds['width'],bounds['height'])<=0:
        return False
    distance=_shape_distance(point,bounds,radius)
    if row['kind']=='inset-shadow':
        distance=-distance
    return distance>max(math.sqrt(.5)/dpr,row['blur'])


def _square_border_side(bounds,widths,edge):
    """One CSS square side owns the miters adjoining transparent sides."""
    def corners(rect):
        x,y=rect['x'],rect['y']
        right,bottom=x+rect['width'],y+rect['height']
        return (x,y),(right,y),(right,bottom),(x,bottom)
    inner=_inset(bounds,widths)
    if min(inner['width'],inner['height'])<0:
        raise RunError(3,'calibration','square border has no finite inner miter box')
    outside,inside=corners(bounds),corners(inner)
    other=(edge+1)%4
    polygon=(outside[edge],outside[other],inside[other],inside[edge])
    xs,ys=zip(*polygon)
    box=dict(x=min(xs),y=min(ys),width=max(xs)-min(xs),height=max(ys)-min(ys))
    return polygon,box


def _square_side_coverage(polygon,point,dpr):
    # Work in one unit pixel. Clipping before computing area keeps the result
    # independent of the location of the physical viewport and of paint color.
    clipped=[((x-point[0])*dpr,(y-point[1])*dpr) for x,y in polygon]
    for axis,bound,sign in ((0,-.5,1),(0,.5,-1),(1,-.5,1),(1,.5,-1)):
        if not clipped:
            return 0.
        original,clipped=clipped,[]
        previous=original[-1]
        for current in original:
            a,b=(previous[axis]-bound)*sign,(current[axis]-bound)*sign
            if (a>=0)!=(b>=0):
                ratio=a/(a-b)
                clipped.append(tuple(p+(c-p)*ratio for p,c in zip(previous,current)))
            if b>=0:
                clipped.append(current)
            previous=current
    return min(1.,.5*abs(sum(x*v-y*u for (x,y),(u,v) in zip(clipped,clipped[1:]+clipped[:1]))))


_PIXEL_DIAGONAL_REACH = math.sqrt(.5)


def _rounded_stroke_transition(bounds,radii,point,dpr,distance):
    reach=abs(distance)*dpr
    if reach<.5 or reach>_PIXEL_DIAGONAL_REACH:
        return reach<.5
    radius=max(radii) if isinstance(radii,(tuple,list)) else radii
    left,top=bounds['x'],bounds['y']
    right,bottom=left+bounds['width'],top+bounds['height']
    x,y=point
    half=.5/dpr
    straight=(left+radius+half<=x<=right-radius-half or top+radius+half<=y<=bottom-radius-half)
    if straight and all(edge*dpr==round(edge*dpr) for edge in (left,top,right,bottom)):
        # The aperture can meet only a flat side on an integer device edge.
        # Touching that side without interior overlap contributes no coverage.
        return False
    return True


def _stroke_geometry(layer):
    bounds=layer['bounds']
    radii=layer.get('radii',0)
    if layer['kind']=='outline':
        width=layer['width']
        offset=layer['offset_width']
        return _inset(bounds,-offset-width),radii+offset+width,_inset(bounds,-offset),radii+offset
    widths=layer['widths']
    inset=max(widths)
    return bounds,radii,_inset(bounds,widths),tuple(max(0,radius-inset) for radius in radii)


def _layer_coverage(layer,point,dpr):
    """Independent source geometry; transitions are exactly <=1 physical pixel."""
    if any(not _contains(clip,point) for clip in layer.get('clips',[])):return 0,False
    b=layer['bounds'];kind=layer['kind'];r=layer.get('radii',0)
    if kind=='border-side':
        coverage=_square_side_coverage(layer['polygon'],point,dpr)
        return coverage,0<coverage<1
    if layer.get('solid_status_caret'):
        return float(_contains(b,point)),False
    if layer.get('caret_paint_bounds'):
        half=.5/dpr
        x,y=point
        width=max(0.,min(x+half,b['x']+b['width'])-max(x-half,b['x']))
        height=max(0.,min(y+half,b['y']+b['height'])-max(y-half,b['y']))
        coverage=min(1.,width*dpr)*min(1.,height*dpr)
        return coverage,0<coverage<1-1e-10
    if layer.get('formal_svg'):
        if (support := layer.get('web_svg_support')) is not None:
            mask, x, y = support
            px, py = (math.floor(coordinate * dpr) for coordinate in point)
            # Keep a one-pixel guard for the browser's independent rasterizer.
            if not any(mask.at(px - x + dx, py - y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
                return 0, False
        # Chromium supplies continuous path bounds. Their intersection
        # with the pixel aperture can be nonempty outside the pixel center.
        reach=.5/dpr
        x,y=point
        exposed=(b['x']-reach<x<b['x']+b['width']+reach and
                 b['y']-reach<y<b['y']+b['height']+reach)
        return float(_contains(b,point)),exposed
    glyph_mask=layer.get('web_glyph_mask') or layer.get('native_glyph_mask')
    if glyph_mask is not None:
        mask,x,y=glyph_mask
        px,py=(math.floor(coordinate*dpr) for coordinate in point)
        if mask.at(px-x,py-y)==0 and not any(
                alternate.at(px-ax,py-ay) for alternate,ax,ay in layer.get('web_glyph_alternates',())):
            return 0,False
    if kind in ('glyph','caret'):
        if (excluded := layer.get('excluded_clip')) is not None and _contains(excluded, point):
            return 0, False
        return (1 if _contains(b,point) else 0),_contains(b,point)
    if kind=='fill' and not _pixel_aperture_overlaps(b,point,dpr):
        # The rounded edge may reach the pixel diagonal, but it cannot
        # contribute outside the aperture of its axis-aligned bounds.
        return 0,False
    # A hard shape can partially cover a unit pixel only if an edge reaches
    # its square aperture. The half diagonal bounds every edge direction.
    pixel_reach=_PIXEL_DIAGONAL_REACH
    if kind in ('shadow','inset-shadow'):
        if (kind=='shadow' and layer.get('knockout') and layer['blur']==0 and layer['spread']==0 and
                not any(layer['offset'])):
            return 0,False
        if kind=='inset-shadow':
            distance=_shape_distance(point,b,r)
            if distance>0:return 0,abs(distance)*dpr<=1
        caster_distance = math.inf
        if kind == 'shadow' and layer.get('knockout'):
            inset = layer.get('caster_inset', 0)
            caster = _inset(b, inset)
            if caster['width'] > 0 and caster['height'] > 0:
                caster_radius = max(0, r - inset)
                caster_distance = _shape_distance(point, caster, caster_radius)
                x, y = point
                straight = (caster['x'] + caster_radius <= x <= caster['x'] + caster['width'] - caster_radius or
                            caster['y'] + caster_radius <= y <= caster['y'] + caster['height'] - caster_radius)
                if caster_distance * dpr < -pixel_reach or straight and caster_distance * dpr <= -.5:
                    return 0, False
        shape,radius=_shadow_edge(layer)
        if shape['width']<=0 or shape['height']<=0:return (0 if kind=='shadow' else float(distance<=0)),False
        if layer['blur']>0:
            shadow={'offset':[0,0],'blur':layer['blur'],'spread':0}
            value=gaussian_rounded_shadow(*point,shape,shadow,radius)
        else:
            if kind=='shadow' and not _pixel_aperture_overlaps(shape,point,dpr):
                return 0,False
            edge=_shape_distance(point,shape,radius);value=float(edge<=0)
            if kind=='shadow' and edge*dpr>pixel_reach:
                return 0,False
        if kind=='inset-shadow':value=1-value
        elif caster_distance<0:value=0
        if layer['blur']>0:return value,True
        return value,min(abs(edge),abs(caster_distance))*dpr<=pixel_reach
    if kind in ('outline','border'):
        outer,outer_radius,inner,inner_radius=layer.get('stroke_geometry') or _stroke_geometry(layer)
        if not _pixel_aperture_overlaps(outer,point,dpr):
            return 0,False
        distance=_shape_distance(point,outer,outer_radius)
        inner_distance=(_shape_distance(point,inner,inner_radius)
                        if kind=='outline' or inner['width'] and inner['height'] else math.inf)
        if kind=='border' and layer.get('device_aligned_square'):
            # Each aperture is wholly inside or outside both snapped
            # rectangles, including a pixel touching a straight edge.
            return float(distance <= 0 and inner_distance >= 0), False
        if distance<=0 and inner_distance>=0:
            return 1.,min(abs(distance),abs(inner_distance))*dpr<=pixel_reach
        return 0.,(
            _rounded_stroke_transition(outer,outer_radius,point,dpr,distance) or
            _rounded_stroke_transition(inner,inner_radius,point,dpr,inner_distance))
    distance=_shape_distance(point,b,r)
    if layer.get('device_aligned_square'):
        return float(distance <= 0), False
    return float(distance<=0),abs(distance)*dpr<=pixel_reach


def _native_paint_inventory(checkpoint,origin,dpr=1):
    stack=checkpoint['resources'].get('paint_stack')
    if not isinstance(stack,dict) or stack.get('status')!='published':
        raise RunError(3,'calibration','actual native published paint inventory unavailable')
    capture=checkpoint['captures'][0];raw=checkpoint['resources'].get('readback',{});binding=stack.get('capture_binding',{})
    if (stack.get('source')!='actual-submitter-visible' or stack.get('scene_revision')!=capture['scene_revision'] or
            binding.get('run_nonce')!=checkpoint['nonce'] or binding.get('nonce')!=capture['nonce'] or
            binding.get('checkpoint')!=checkpoint['step'] or any(binding.get(k)!=raw.get(k) for k in
            ('scene_revision','readback_id','fence_id','renderer_owner','device_epoch'))):
        raise RunError(4,'protocol','paint inventory is not bound to this exact capture/fence/revision')
    commands=stack.get('commands');layers=stack.get('layers')
    if not isinstance(commands,list) or not isinstance(layers,list):raise ProtocolError('missing actual submitted commands/layers')
    if stack.get('composition') and (stack.get('composition_version')!=1 or stack.get('composition_scene_revision')!=stack['scene_revision']):
        raise RunError(4,'protocol','actual composition program does not bind the submitted scene revision')
    group_paths={i:[] for i in range(len(commands))};coverage_roles={i:0 for i in range(len(commands))};opened=[]
    for op in stack.get('composition',[]):
        if op['kind']==1:opened.append(op['request'])
        elif op['kind']==2:
            if not opened or opened.pop()!=op['request']:raise ProtocolError('unbalanced actual submitted composition')
        elif op['kind']==0:
            for ordinal in range(op['first'],op['first']+op['count']):
                if ordinal not in group_paths:raise ProtocolError('composition range escapes actual commands')
                group_paths[ordinal]=list(opened);coverage_roles[ordinal]=op['coverage']
        elif op['kind']!=3:raise ProtocolError('unknown actual composition operation')
    if opened:raise ProtocolError('unclosed actual submitted composition')
    sources={};seen=set();result=[]
    for text in stack.get('glyph_inventory',[]):
        for ink in text.get('ink_instances',[]):
            key=(ink.get('instance_index'),ink.get('atlas_page'))
            if key in sources and sources[key][1]!=ink:raise ProtocolError('conflicting actual glyph source inventory')
            sources[key]=(text,ink)
    for layer in layers:
        identity=layer.get('source_material_id')
        if not identity or identity in seen:raise ProtocolError('paint source identity missing/duplicated')
        seen.add(identity)
        for name in ('owner','fragment'):
            if not layer.get(name,{}).get('generation'):raise ProtocolError('paint owner/fragment generation missing')
        if not layer.get('publication_revision') or layer.get('in_fragment') is not True:
            raise ProtocolError('paint has no actual fragment publication')
        index=layer['packed_index'];kind=layer['kind'];page=layer['atlas_page']
        actual=[{'command':i,'instance':index-command['first']} for i,command in enumerate(commands)
                if command['kind']==kind and command['atlas_page']==page and command['first']<=index<command['first']+command['count']]
        supplied=layer.get('submitted_membership',[])
        if actual!=[{k:m.get(k) for k in ('command','instance')} for m in supplied] or bool(actual)!=layer.get('in_submitted_scene'):
            raise RunError(4,'protocol','paint final-command membership contradicts actual visible commands')
        for member in supplied:
            ordinal=member['command']
            if member.get('composition_group_path',[])!=group_paths[ordinal] or member.get('coverage_role',0)!=coverage_roles[ordinal]:
                raise RunError(4,'protocol','paint membership composition group/coverage contradicts actual submitted program')
        if not actual:continue
        if len(actual)!=1:raise ProtocolError('ambiguous/repeated native final paint membership')
        a=layer.get('actual')
        if not isinstance(a,dict):raise RunError(3,'calibration','actual image/unknown paint material unsupported')
        if a.get('paint_present') or a.get('path_present') or a.get('angle',0)!=0:
            raise RunError(3,'calibration','gradient/path/rotated glyph is outside finite pilot domain')
        rgba=a['color'];opacity=a['opacity']
        from .color_metrics import vector
        vector(rgba,4,unit=True);vector([opacity],1,unit=True)
        if not a.get('visible',True) or opacity==0 or rgba[3]==0:continue
        bounds=dict(a['bounds']);translation=a.get('translation',[0,0]);bounds['x']+=translation[0];bounds['y']+=translation[1]
        # The quad shader emits zero coverage for a degenerate extent. Keep
        # its verified command membership without treating it as visible ink.
        if kind==0 and (bounds['width']==0 or bounds['height']==0):continue
        bounds=relative(bounds,origin)
        clips=[]
        clip=a.get('clip')
        if kind==1:
            l,t,r,bottom=a['clip_bounds'];clip=dict(x=l,y=t,width=max(0,r-l),height=max(0,bottom-t))
        if clip:
            if clip['width']<=0 or clip['height']<=0:continue
            clips.append(relative(clip,origin))
        row=dict(identity=identity,side='native',bounds=bounds,radii=a.get('radius',0),color=tuple(rgba[:3]),
                 alpha=rgba[3],opacity=opacity,groups=[],clips=clips,order=(actual[0]['command'],actual[0]['instance']),
                 source=layer,kind='fill',role=layer.get('role'))
        if kind==0 and layer.get('role')=='caret':row.update(kind='caret',caret_paint_bounds=True)
        if kind==1:
            source=sources.get((index,page))
            if source is None:raise ProtocolError('submitted glyph has no actual scene/atlas/font inventory')
            text,ink=source
            if not text.get('scene_identity',{}).get('generation') or 'atlas_source' not in ink:
                raise RunError(3,'calibration','actual glyph generation/atlas source unavailable')
            if ink['bounds']!=a['bounds'] or ink['translation']!=translation or ink['clip']!=a['clip_bounds']:
                raise ProtocolError('glyph inventory differs from actual final submitted instance')
            row.update(kind='glyph',glyph_source=source)
        elif kind==2:
            if not layer.get('primitive',{}).get('generation'):raise ProtocolError('effect lacks actual generation-bearing source identity')
            effect=a['effect_kind']
            if effect in (0,1) and (a['blur']>0 or a['spread'] or a['offset']!=[0,0] or layer.get('role') in ('shadow','inset-shadow')):
                row.update(kind='shadow' if effect==0 else 'inset-shadow',offset=a['offset'],blur=a['blur'],spread=a['spread'],knockout=False)
            elif effect==2:row.update(kind='outline',width=a['outline_width'],offset_width=a['outline_offset'])
            elif effect==6:
                inset = a.get('shadow_caster_inset')
                if type(inset) not in (int, float) or not math.isfinite(inset) or inset < 0:
                    raise ProtocolError('submitted exterior shadow lacks its actual caster inset')
                shadow_filter = a.get('shadow_filter')
                if shadow_filter is not None and (type(shadow_filter) is not int or shadow_filter not in (0, 1)):
                    raise ProtocolError('invalid captured exterior shadow filter')
                row.update(kind='shadow',offset=a['offset'],blur=a['blur'],spread=a['spread'],knockout=True,
                           caster_inset=inset,shadow_filter=shadow_filter)
            elif effect==7:
                width=a.get('outline_width')
                if (type(width) not in (int,float) or not math.isfinite(width) or
                        not 0<width<=.5*min(bounds['width'],bounds['height']) or a.get('radius')!=0):
                    raise ProtocolError('submitted bottom border has invalid miter geometry')
                polygon,side_bounds=_square_border_side(bounds,(width,)*4,2)
                row.update(kind='border-side',bounds=side_bounds,polygon=polygon)
            elif effect not in (0,1):raise RunError(3,'calibration','non-round effect unsupported in finite pilot')
        for group in group_paths[actual[0]['command']]:
            requests=stack.get('composition_requests',[])
            if not 0<=group<len(requests):raise ProtocolError('composition group has no actual request')
            request=requests[group]
            if request.get('opacity_group') is True:
                opacity=request['activation']
                if request.get('backdrop') or type(opacity) not in (int,float) or not 0<=opacity<=1:
                    raise ProtocolError('invalid submitted opacity composition')
                row['clips'].append(relative(request['hard_clip'],origin))
                row['groups'].append((f'paint:{group}',opacity))
                continue
            if request.get('backdrop') or request.get('activation',1)!=1:
                raise RunError(3,'calibration','intersecting backdrop/animated mask outside finite pilot')
            support=_support(row);shape=relative(request['shape'],origin);hard=relative(request['hard_clip'],origin)
            corners=[(support['x']+x*support['width'],support['y']+y*support['height']) for x,y in ((0,0),(1,0),(0,1),(1,1))]
            if any(_shape_distance(point,shape,request['radius'])>=-1/dpr or not (hard['x']<=point[0]<=hard['x']+hard['width'] and
                    hard['y']<=point[1]<=hard['y']+hard['height']) for point in corners):
                raise RunError(3,'calibration','actual rounded composition mask intersects finite paint support')
            row.setdefault('verified_nonintersecting_masks',[]).append(group)
        result.append(row)
    # Retain real composition program separately. No claim that an unobserved mask
    # is equivalent to a hard clip or opacity applied to each child.
    return sorted(result,key=lambda row:row['order']),stack


def _observed_editor_paints_caret(node):
    editor=node['actual'].get('editor',{})
    style=node['style']
    color=editor.get('caret_color')
    return (editor.get('focused') and editor.get('read_only') is not True and editor.get('disabled') is not True and
            style.get('display')!='none' and style.get('visibility') not in ('hidden','collapse') and
            style.get('opacity')!='0' and all(group['opacity']!='0' for group in node.get('composition_group_path',())) and
            color!='transparent' and not (isinstance(color,str) and
                re.fullmatch(r'rgba\([^,]+,[^,]+,[^,]+,\s*0(?:\.0+)?\s*\)',color)))


def _empty_select_compositor_caret(node,viewport):
    actual=node['actual'];editor=actual.get('editor',{})
    fact=node.get('compositor_caret')
    if (actual.get('attributes',{}).get('role')!='combobox' or not _observed_editor_paints_caret(node) or
            editor.get('value')!='' or any(editor.get('selection_'+end)!=0 for end in ('start','end')) or
            editor.get('caret_animation')!='manual'):
        if fact is not None:raise ProtocolError('empty Select caret is not bound to its focused DOM owner')
        return None
    box=actual['bounds'];rtl=node['style'].get('direction')=='rtl';edge=box['x']+(box['width'] if rtl else 0)
    if not 0<=edge<viewport['width'] or box['y']>=viewport['height'] or box['y']+box['height']<=0:
        if fact is not None:raise ProtocolError('invisible empty Select caret has unexpected compositor evidence')
        return None
    if fact is None and not any(0<float(group['opacity'])<1 for group in node['composition_group_path']):
        return None
    if not isinstance(fact,dict) or fact.get('source')!='Chromium LayerTree.snapshotCommandLog':
        raise RunError(3,'calibration','actual empty Select compositor caret unavailable')
    geometry=fact.get('bounds',{});encoded=fact.get('argb','')
    if (not isinstance(geometry,dict) or set(geometry)!={'x','y','width','height'} or
            any(type(value) not in (int,float) or not math.isfinite(value) for value in geometry.values()) or
            geometry['width']!=1 or geometry['height']<=0 or
            abs(geometry['x']+(geometry['width'] if rtl else 0)-edge)>1 or geometry['y']<box['y'] or
            geometry['y']+geometry['height']>box['y']+box['height'] or
            not re.fullmatch(r'[0-9]+',str(fact.get('compositor_layer_id',''))) or
            not isinstance(encoded,str) or not re.fullmatch(r'#[0-9A-Fa-f]{8}',encoded)):
        raise ProtocolError('invalid observed empty Select compositor caret geometry or material')
    rgba=tuple(int(encoded[i:i+2],16)/255 for i in (3,5,7,1))
    if any(abs(a-b)>.5/255 for a,b in zip(rgba,_css_rgba(editor['caret_color']),strict=True)):
        raise ProtocolError('empty Select compositor caret differs from actual editor material')
    return geometry,rgba


def _rtl_editor_caret(node,owner,viewport):
    fact=node.get('rtl_compositor_caret')
    editor=owner['actual'].get('editor',{}) if owner else {}
    text=node['actual'].get('text',{})
    box=node['actual'].get('bounds',{})
    visible=box and box['x']>=0 and box['y']>=0 and box['x']+box['width']<=viewport.get('width',0) and (
        box['y']+box['height']<=viewport.get('height',0))
    eligible=(owner and owner['actual'].get('tag')=='INPUT' and owner['style'].get('direction')=='rtl' and
              _observed_editor_paints_caret(owner) and editor.get('value') and editor['value']==text.get('content') and
              editor.get('selection_start')==editor.get('selection_end') and editor.get('caret_animation')=='manual' and
              node.get('node_type')==3 and owner['backend_node_id'] in node['ancestry'] and
              text.get('caret') and len(text.get('boxes',()))==1 and visible)
    if not eligible:
        if fact is not None:
            raise ProtocolError('RTL compositor caret lacks its actual focused single-line owner')
        return None
    if fact is None:
        raise RunError(3,'calibration','actual RTL editor compositor caret unavailable')
    if (not isinstance(fact,dict) or fact.get('source')!='Chromium LayerTree.snapshotCommandLog' or
            fact.get('owner')!=owner['backend_node_id'] or fact.get('compositing_reason')!='Caret'):
        raise ProtocolError('invalid RTL editor compositor caret source')
    geometry=fact.get('bounds',{});encoded=fact.get('argb','')
    if (not isinstance(geometry,dict) or set(geometry)!={'x','y','width','height'} or
            any(type(value) not in (int,float) or not math.isfinite(value) for value in geometry.values()) or
            geometry['width']!=1 or geometry['height']<=0 or not box['x']-1<=geometry['x']<=box['x']+box['width'] or
            geometry['y']<box['y'] or geometry['y']+geometry['height']>box['y']+box['height'] or
            not re.fullmatch(r'[0-9]+',str(fact.get('compositor_layer_id',''))) or
            not isinstance(encoded,str) or not re.fullmatch(r'#[0-9A-Fa-f]{8}',encoded)):
        raise ProtocolError('invalid RTL editor compositor caret geometry or material')
    rgba=tuple(int(encoded[i:i+2],16)/255 for i in (3,5,7,1))
    if any(abs(a-b)>.5/255 for a,b in zip(rgba,_css_rgba(editor['caret_color']),strict=True)):
        raise ProtocolError('RTL compositor caret differs from actual editor material')
    return geometry,rgba


def _web_isolated_opacity_ink(node, groups, origin):
    receipt = node.get('isolated_opacity_ink')
    if receipt is None:
        return None
    if (not isinstance(receipt,dict) or set(receipt)!={'source','owner','layer_id','command','alpha','bounds'} or
            receipt['source']!='Chromium LayerTree.snapshotCommandLog' or
            not isinstance(receipt['layer_id'],str) or not receipt['layer_id'].isdigit() or
            type(receipt['owner']) is not int or receipt['owner'] not in node['ancestry'] or
            [name for name,opacity in groups if opacity!=1]!=[str(receipt['owner'])] or
            type(receipt['command']) is not int or receipt['command']!=5 or
            type(receipt['alpha']) is not int or not 0<receipt['alpha']<=255 or
            receipt['bounds']!=node['actual'].get('bounds')):
        raise ProtocolError('isolated Chromium text layer does not bind its actual opacity owner and clip')
    return relative(rect(receipt['bounds']),origin),receipt['alpha']


def _web_paint_inventory(checkpoint,origin,dpr):
    stack=checkpoint['resources'].get('paint_stack')
    if not isinstance(stack,dict) or stack.get('status')!='published':raise RunError(3,'calibration','actual Chromium paint order inventory unavailable')
    binding=stack.get('capture_binding',{});capture=checkpoint['captures'][0]
    if (binding.get('run_nonce')!=checkpoint['nonce'] or binding.get('capture_nonce')!=capture['nonce'] or
            binding.get('checkpoint')!=checkpoint['step'] or binding.get('capture_sha256')!=capture['sha256'] or
            binding.get('scene_revision')!=capture['scene_revision']):
        raise RunError(4,'protocol','Web paint inventory/capture binding differs')
    result=[];seen=set()
    focused=next((node for node in stack['layers'] if node['actual'].get('editor',{}).get('focused')),None)
    svg_roots={node['backend_node_id']:node for node in stack['layers'] if node.get('node_name','').lower()=='svg'}
    for node in stack['layers']:
        identity=node['source_material_id'];s=node['style'];a=node['actual']
        if identity in seen:raise ProtocolError('duplicate Web backend paint node')
        seen.add(identity)
        if (s.get('display')=='none' or s.get('visibility') in ('hidden','collapse') or s.get('opacity')=='0' or
                any(group.get('opacity')=='0' for group in node['composition_group_path'])):
            continue
        if not isinstance(node.get('paint_order'),int):raise RunError(3,'calibration','actual Chromium paint group missing')
        for field in ('background-image','filter','backdrop-filter','clip-path','mask-image','text-shadow'):
            if s.get(field,'none')!='none':raise RunError(3,'calibration','unsupported actual CSS '+field)
        if node.get('pseudo') and s.get('content','none') not in ('none','normal','""',"''"):
            raise RunError(3,'calibration','generated pseudo text has no finite actual-font outline control')
        if s.get('mix-blend-mode','normal')!='normal':raise RunError(3,'calibration','unsupported actual CSS blend')
        transform=s.get('transform','none')
        if transform!='none':
            match=re.fullmatch(r'matrix\(1, 0, 0, 1, [-\d.]+, [-\d.]+\)',transform)
            if not match:raise RunError(3,'calibration','nontranslation actual CSS transform unsupported')
        groups=[]
        for group in node['composition_group_path']:
            opacity=float(group['opacity'])
            if not 0<=opacity<=1:raise ProtocolError('invalid actual opacity group')
            groups.append((str(group['backend_node_id']),opacity))
        if any(opacity==0 for _,opacity in groups):continue
        bounds=a.get('bounds',node['bounds']) if node.get('node_type')!=3 else node['bounds']
        if bounds['width']<=0 or bounds['height']<=0:continue
        bounds=relative(bounds,origin)
        clips=[]
        clipped_out=False
        for clip in a.get('clips',[]):
            if clip['clip_path']!='none' or clip['transform']!='none' and not re.fullmatch(r'matrix\(1, 0, 0, 1, [-\d.]+, [-\d.]+\)',clip['transform']):
                raise RunError(3,'calibration','CSS ancestor clip transform/path unsupported')
            if clip['bounds']['width']==0 or clip['bounds']['height']==0:
                clipped_out=True
                break
            clips.append(relative(clip['bounds'],origin))
        if clipped_out:
            continue
        base=dict(identity=identity,side='web',bounds=bounds,groups=groups,clips=clips,alpha=1.,opacity=1.,
                  order=(node['paint_order'],node['layout_ordinal']),source=node,radii=(0,0,0,0))
        def add(kind,color,suffix,**fields):
            if color[3]==0:return
            result.append(dict(base,identity=identity+suffix,kind=kind,color=color[:3],alpha=color[3],**fields))
        compositor_caret=_empty_select_compositor_caret(node,stack.get('viewport',{}))
        if compositor_caret:
            geometry,rgba=compositor_caret
            add('caret',rgba,'/compositor-caret',bounds=relative(geometry,origin),caret_paint_bounds=True)
        if node['node_type']==3:
            text=a.get('text')
            if not text or text['content']!=node['layout_text']:raise RunError(3,'calibration','actual DOM/UA Text paint source unavailable')
            if (ink_surface:=_web_isolated_opacity_ink(node,groups,origin)) is not None:
                base['isolated_opacity_ink']=ink_surface
            line_top=text.get('block_line_top')
            line_shift=0
            if line_top is not None:
                span=a.get('bounds',{})
                if (type(line_top) not in (float,int) or not math.isfinite(line_top) or
                        span.get('y')!=line_top or text['boxes']!=[span] or a.get('tag')!='SPAN'):
                    raise ProtocolError('invalid Chromium single-line block origin')
                # Blink snaps the line fragment in CSS pixels before glyphs
                # are rasterized at the device scale. The Range stays unsnapped.
                line_shift=math.floor(line_top+.5)-line_top
            selection=text.get('selection')
            selection_boxes = [relative(rect(box), origin) for box in selection.get('boxes', [])] if selection else []
            for group in text['semantic_groups']:
                content=text['content'].encode()[group['byte_begin']:group['byte_end']].decode()
                if content.isspace():continue
                color=_css_rgba(group['color']);utf16_begin=len(text['content'].encode()[:group['byte_begin']].decode().encode('utf-16-le'))//2
                utf16_end=utf16_begin+len(content.encode('utf-16-le'))//2
                selected=selection and selection['start']<utf16_end and utf16_begin<selection['end']
                for i,box in enumerate(group['boxes']):
                    local=relative(box,origin)
                    if selected:add('fill',_css_rgba(selection['background']),f'/selection/{group["byte_begin"]}/{i}',bounds=local)
                    ink=group.get('inline_ink')
                    outline_origin=None
                    if ink is not None:
                        if (i!=0 or len(group['boxes'])!=1 or
                                set(ink) not in ({'x','right'},{'x','right','top','bottom','baseline'}) or
                                not all(type(v) in (float,int) and math.isfinite(v) for v in ink.values()) or
                                ink['right']<ink['x'] or ('baseline' in ink and ink['bottom']<ink['top'])):
                            raise ProtocolError('invalid actual Chromium glyph ink metrics')
                        left=min(local['x'],ink['x']-origin['x'])
                        right=max(local['x']+local['width'],ink['right']-origin['x'])
                        local=dict(local,x=left,width=right-left)
                        if 'baseline' in ink:
                            if line_top is not None and box['y']!=line_top:
                                raise ProtocolError('Chromium glyph is outside its observed block line')
                            top=min(local['y'],ink['top']+line_shift-origin['y'])
                            bottom=max(local['y']+local['height'],ink['bottom']+line_shift-origin['y'])
                            local=dict(local,y=top,height=bottom-top)
                            outline_origin=(box['x']-origin['x'],ink['baseline']+line_shift-origin['y'])
                    add('glyph',_css_rgba(selection['color']) if selected else color,
                        f'/text/{group["byte_begin"]}/{i}',bounds=local,text_group=group,content=content,
                        outline_origin=outline_origin,selected_text=bool(selected),selection_boxes=selection_boxes)
            caret=text.get('caret')
            rtl_caret=_rtl_editor_caret(node,focused,stack.get('viewport',{}))
            if rtl_caret:
                geometry,rgba=rtl_caret
                add('caret',rgba,'/rtl-compositor-caret',bounds=relative(geometry,origin),caret_paint_bounds=True)
            elif caret and caret['edge']['height']>0 and caret['animation']=='manual':
                edge=caret['edge'];top=math.floor(edge['y']*dpr)/dpr
                bottom=math.ceil((edge['y']+edge['height'])*dpr)/dpr
                b=dict(x=edge['x']-1/dpr,y=top,width=2/dpr,height=bottom-top)
                add('caret',_css_rgba(caret['color']),'/caret',bounds=relative(b,origin),
                    caret_edge=dict(edge,x=edge['x']-origin['x'],y=edge['y']-origin['y']),
                    geometry_status='actual collapsed UA Range edge; thickness measured from unmasked pixels within one physical pixel of edge')
            continue
        # SVG paths remain their real paint sources. Formal identity is checked by
        # the shared oracle before a path's local glyph-like raster is consumed.
        if node['node_name'].lower()=='path':
            if s.get('stroke','none')!='none':raise RunError(3,'calibration','SVG stroke is outside formal finite fill domain')
            color=_css_rgba(s['fill']);color=(*color[:3],color[3]*float(s.get('fill-opacity','1')))
            ancestors=node.get('ancestry',[])
            svg=svg_roots.get(ancestors[1]) if len(ancestors)>1 else None
            viewport=view_box=None
            if svg and svg['style'].get('transform','none')=='none' and svg['actual'].get('bounds'):
                attrs=svg['actual'].get('attributes',{})
                if attrs.get('transform') in (None,''):
                    viewport=relative(svg['actual']['bounds'],origin)
                    view_box=attrs.get('viewBox')
            add('glyph',color,'/path',formal_svg=True,svg_viewport=viewport,svg_view_box=view_box)
            continue
        radii=[]
        for corner in ('top-left','top-right','bottom-right','bottom-left'):
            pair=s.get('border-'+corner+'-radius','0px').split()
            if len(pair)>2:raise ProtocolError('invalid computed radius')
            values=[_css_number(p) for p in pair]
            if len(values)==2 and values[0]!=values[1]:raise RunError(3,'calibration','elliptical radius unsupported')
            radii.append(values[0])
        base['radii']=tuple(radii)
        widths=[];colors=[]
        for edge in ('top','right','bottom','left'):
            width=_css_number(s.get('border-'+edge+'-width','0px'));style=s.get('border-'+edge+'-style','none')
            if width and style not in ('none','solid'):raise RunError(3,'calibration','non-solid actual border unsupported')
            widths.append(width if style!='none' else 0);colors.append(_css_rgba(s.get('border-'+edge+'-color','rgba(0, 0, 0, 0)')))
        shadows=css_shadows(s.get('box-shadow','none'))
        if shadows and len(set(radii))!=1:raise RunError(3,'calibration','asymmetric-radius shadow has no fixed integral control')
        fill_color = _css_rgba(s.get('background-color','rgba(0, 0, 0, 0)'))
        if (node['node_name']=='BUTTON' and transform=='none' and fill_color[3]==1 and len(set(widths))==1 and
                len(set(colors))==1 and colors[0][3]==1 and len(set(radii))==1 and widths[0]>0 and
                widths[0]<=radii[0]<.5*min(bounds['width'],bounds['height'])):
            # Blink's uniform opaque rounded border paints a pixel-snapped
            # border box. Keep the actual DOM bounds on the source record.
            x=bounds['x']+origin['x']
            left=math.floor(x+.5)
            right=math.floor(x+bounds['width']+.5)
            if right-left>2*widths[0]:
                bounds=dict(bounds,x=left-origin['x'],width=right-left)
                base['bounds']=bounds
        if len(set(radii))==1:
            # Uniform circular CSS radii are reduced to the used size when
            # adjacent corners overlap. The computed token remains on source.
            radius=min(radii[0],.5*min(bounds['width'],bounds['height']))
            radii=(radius,)*4
        for shadow in reversed(shadows):
            if not shadow['inset']:
                # Blink ClipToBorderEdge insets the knockout by one CSS pixel
                # when the local background paint is opaque.
                add('shadow',shadow['color'],'/shadow/'+str(shadow['ordinal']),offset=shadow['offset'],
                    blur=shadow['blur'],spread=shadow['spread'],knockout=True,radii=radii[0],
                    caster_inset=1 if fill_color[3] == 1 else 0)
        clip=s.get('background-clip','border-box');fill_bounds=bounds;fill_radii=tuple(radii)
        if clip in ('padding-box','content-box'):
            fill_bounds=_inset(fill_bounds,widths);fill_radii=tuple(max(0,r-max(widths)) for r in radii)
            if clip=='content-box':fill_bounds=_inset(fill_bounds,[_css_number(s['padding-'+edge]) for edge in ('top','right','bottom','left')])
        elif clip!='border-box':raise RunError(3,'calibration','unsupported actual background clip')
        def rect_on_device_grid(rect):
            x, y = rect['x'], rect['y']
            edges = (x, y, x+rect['width'], y+rect['height'])
            return all(edge * dpr == round(edge * dpr) for edge in edges)

        # With shadow ink beneath the square interfaces, keep fully covered
        # device pixels fixed so the hidden shadow is never an extra unknown.
        square_shadow = not any(radii) and any(
            not shadow['inset'] and (any(shadow['offset']) or shadow['blur'] or shadow['spread'])
            for shadow in shadows)
        if fill_bounds['width'] and fill_bounds['height']:
            add('fill',fill_color,'/fill',bounds=fill_bounds,radii=fill_radii,
                device_aligned_square=square_shadow and rect_on_device_grid(fill_bounds))
        for shadow in reversed(shadows):
            if shadow['inset']:
                padding_box=_inset(bounds,widths)
                if padding_box['width'] and padding_box['height']:
                    add('inset-shadow',shadow['color'],'/inset/'+str(shadow['ordinal']),bounds=padding_box,
                        offset=shadow['offset'],blur=shadow['blur'],spread=shadow['spread'],radii=max(0,radii[0]-max(widths)))
        if any(widths):
            visible=[edge for edge,(width,color) in enumerate(zip(widths,colors)) if width and color[3]]
            if visible and len({colors[edge] for edge,width in enumerate(widths) if width})==1:
                inner = _inset(bounds,widths)
                aligned = square_shadow and rect_on_device_grid(bounds) and (
                    min(inner['width'],inner['height']) == 0 or rect_on_device_grid(inner))
                add('border',colors[visible[0]],'/border',widths=widths,device_aligned_square=aligned)
            elif len(visible)==1 and not any(radii):
                edge=visible[0]
                polygon,box=_square_border_side(bounds,widths,edge)
                add('border-side',colors[edge],f'/border/{edge}',bounds=box,polygon=polygon)
            elif visible:
                raise RunError(3,'calibration','multi-color or rounded split border outside finite pilot')
        outline_width=_css_number(s.get('outline-width','0px'))
        if outline_width and s.get('outline-style')!='none':
            if s['outline-style']!='solid':raise RunError(3,'calibration','non-solid outline unsupported')
            add('outline',_css_rgba(s['outline-color']),'/outline',width=outline_width,offset_width=_css_number(s['outline-offset']),radii=radii[0])
            descendants=[n for n in stack['layers'] if node['backend_node_id'] in n.get('ancestry',[])]
            if descendants:
                last=max((n['paint_order'],n['layout_ordinal']) for n in descendants)
                result[-1]['order']=(last[0],last[1]+.5)
    return sorted(result,key=lambda row:row['order']),stack


def _composite_point(layers,coverages):
    """One finite source-over stack; actual opacity groups close exactly once."""
    if not layers:
        return (1.,)*3
    if len(layers)==1 and coverages and coverages[0]==1:
        layer=layers[0]
        if layer['alpha']==layer['opacity']==1 and not layer['groups']:
            return tuple(layer['color'])
    materials=tuple((tuple(row['color']),row['alpha'],row['opacity'],tuple(tuple(group) for group in row['groups']))
                    for row in layers)
    return _composite_materials(materials,tuple(coverages))


@lru_cache(maxsize=32768)
def _composite_materials(materials,coverages):
    # Only the full ordered material stack and source coverages enter this cache.
    # Captured RGB never shares or substitutes any source-over calculation.
    from .color_metrics import source_over
    frames=[([1.,1.,1.],1.,None,1.)];opened=[]
    def close():
        rgb,alpha,_,opacity=frames.pop();opened.pop();effective=alpha*opacity
        if alpha:
            parent=frames[-1];straight=[v/alpha for v in rgb]
            frames[-1]=(list(source_over(straight,parent[0],effective)),effective+(1-effective)*parent[1],parent[2],parent[3])
    for (color,source_alpha,source_opacity,chain),coverage in zip(materials,coverages):
        common=0
        while common<min(len(chain),len(opened)) and chain[common][0]==opened[common]:common+=1
        while len(opened)>common:close()
        for name,opacity in chain[common:]:opened.append(name);frames.append(([0.,0.,0.],0.,name,opacity))
        rgb,alpha,name,opacity=frames[-1];effective=coverage*source_alpha*source_opacity
        frames[-1]=(list(source_over(color,rgb,effective)),effective+(1-effective)*alpha,name,opacity)
    while opened:close()
    return tuple(frames[0][0])


def _palette_basis(layers,background,*,byte_error=.5/255):
    """Choose at most three source color axes, preserving every source identity."""
    from itertools import combinations
    from .color_metrics import visible_basis,solve_visible_contributions
    colors=list(dict.fromkeys(layer['color'] for layer in layers if layer['color']!=background))
    if not colors:return visible_basis(background,[],byte_error=byte_error)
    # Same-axis sources are joint observations. They are never assigned separate
    # alpha values, even if a color basis happens to be full rank.
    joint=None
    try:joint=visible_basis(background,colors,byte_error=byte_error)
    except ProtocolError:pass
    if joint is not None:return joint
    for count in (1,2,3):
        for palette in combinations(colors,count):
            try:basis=visible_basis(background,palette,byte_error=byte_error)
            except ProtocolError:continue
            if basis['mode']!='visible-contribution':continue
            if all(solve_visible_contributions(color,basis)['valid'] for color in colors):return basis
    raise RunError(3,'calibration','source palette has no quantization-safe finite <=3-axis visible basis')


def _visible_weight(layers,coverages,position):
    source=layers[position];high=list(layers);low=list(layers);coverage=list(coverages);coverage[position]=1.
    high[position]=dict(source,color=(1.,1.,1.));low[position]=dict(source,color=(0.,0.,0.))
    white=_composite_point(high,coverage);black=_composite_point(low,coverage)
    weights=tuple(x-y for x,y in zip(white,black))
    if max(weights)-min(weights)>1e-10 or not -1e-10<=weights[0]<=1+1e-10:
        raise ProtocolError('fixed source-over visible weight is inconsistent')
    return min(1.,max(0.,weights[0]))


def _paint_endpoints(layers,coverages,variable):
    for mask in range(1<<len(variable)):
        candidate=coverages.copy()
        for bit,position in enumerate(variable):
            candidate[position]=float(bool(mask&(1<<bit)))
        yield _composite_point(layers,candidate)


def _matches_soft_shadow_rgb(layers,coverages,variable,observed):
    from .color_metrics import contribution_domain,in_contribution_domain

    hard=[position for position in variable if layers[position]['blur']==0]
    if not hard:
        expected=tuple(round(channel*255) for channel in _composite_point(layers,coverages))
        return max(abs(a-b) for a,b in zip(observed,expected,strict=True))<=2
    # Only the hard edge has unknown aperture coverage. Keep every soft
    # source fixed at its independent profile and test the possible RGB
    # outputs with the same two-code bound.
    domain=contribution_domain(_paint_endpoints(layers,coverages,hard))
    return in_contribution_domain(tuple(channel/255 for channel in observed),domain,(2/255,)*3)


def _shadow_alpha_at(witness,x,y):
    alpha,width,height,(left,top)=witness
    dx,dy=x-left,y-top
    return alpha[dy*width+dx] if 0<=dx<width and 0<=dy<height else None


def _bound_shadow_is_transparent(row,x,y):
    pair=row.get('bound_shadow_pair')
    # Zero on both independently rendered RGB8 maps proves that the black
    # shadow group cannot change this pixel, including over a nonwhite layer.
    masks=pair[2:] if pair else row.get('zero_shadow_pair')
    return bool(masks and _shadow_alpha_at(masks[0],x,y)==_shadow_alpha_at(masks[1],x,y)==0)


def _isolated_shadow_backdrop(layers, coverages):
    composite = _composite_point(layers, coverages)
    if composite == (1, 1, 1):
        return (255,)*3
    if not layers or any(c != 1 or row['opacity'] != 1 or any(opacity != 1 for _, opacity in row['groups'])
                         for row, c in zip(layers, coverages, strict=True)):
        return None
    if any(row['kind'] != 'fill' or row['color'] != (1, 1, 1) or row['alpha'] != 1 for row in layers[:-1]):
        return None
    backing = layers[-1]
    alpha = struct.pack('<f', backing['alpha'])
    tint = backing['kind'] == 'fill' and backing['color'] == (0, 0, 0) and alpha == struct.pack('<f', .06)
    hard_shadow = backing['kind'] == 'shadow' and backing.get('blur') == 0 and alpha == struct.pack('<f', .1)
    if tint or hard_shadow:
        return tuple(round(channel*255) for channel in composite)
    return None


def _isolated_shadow_suffix(layers,coverages,variable,x,y,key):
    first=variable[0]
    if variable!=list(range(first,len(layers))):
        return None
    if (first==0 and len(layers)>1 and not layers[0].get(key) and
            (hard:=layers[0].get('hard_shadow_backdrop'))):
        samples,(left,top),width,height=hard
        px,py=x-left,y-top
        if not 0<=px<width or not 0<=py<height:
            return None
        # The independent control emits every pixel with nonzero coverage in
        # either mask. An omitted pixel inside its aperture is white on both.
        pair=samples.get((px,py),((255,)*3,(255,)*3))
        return 1,pair[0 if key=='isolated_shadow_witness' else 1],hard
    return first,_isolated_shadow_backdrop(layers[:first],coverages[:first]),None


def _matches_isolated_shadow_rgb(layers,coverages,variable,observed,x,y,*,key='isolated_shadow_witness'):
    suffix=_isolated_shadow_suffix(layers,coverages,variable,x,y,key)
    if suffix is None:
        return False
    first,backdrop,_=suffix
    witness=layers[first].get(key)
    if not witness or any(row.get(key) is not witness for row in layers[first:]):
        return False
    alpha=_shadow_alpha_at(witness,x,y)
    if backdrop is None or alpha is None:
        return False
    if backdrop == (255,)*3:
        return tuple(observed)==(255-alpha,)*3
    if not layers[first].get('bound_shadow_pair'):
        return False
    if key == 'isolated_shadow_witness':
        return tuple(observed)==tuple(channel*(256-alpha)//256 for channel in backdrop)
    if not (source := layers[first].get('native_shadow_sources')):
        return False
    planes, width, height, shift = source
    if len(planes) != len(layers)-first:
        return False
    return tuple(observed)==_replay_native_black_shadows(backdrop,planes,width,height,shift,x,y)


def _replay_native_black_shadows(backdrop, planes, width, height, shift, x, y):
    for plane in planes:
        sample = _shadow_alpha_at((plane,width,height,shift),x,y)
        if sample is None:
            return None
        backdrop = tuple((channel*(255-sample)+127)//255 for channel in backdrop)
    return backdrop


def _encoded_shadow_pair(sides, observed, x, y, *, dpr=1):
    if observed[0] == observed[1] or not all(side['variable'] for side in sides):
        return None
    keys=('isolated_shadow_witness','native_shadow_witness')
    suffixes=[_isolated_shadow_suffix(side['active'],side['coverages'],side['variable'],x,y,key)
              for side,key in zip(sides,keys,strict=True)]
    if not all(suffixes):
        return None
    (web_start,web_backdrop,web_hard),(native_start,native_backdrop,native_hard)=suffixes
    if web_hard is not native_hard or (web_hard is None and web_backdrop!=native_backdrop):
        return None
    group=sides[0]['active'][web_start].get('bound_shadow_pair')
    if group is None or sides[1]['active'][native_start].get('bound_shadow_pair') is not group:
        return None
    for side, rgb, key, suffix in zip(sides,observed,keys,suffixes,strict=True):
        count = len(side['active'])-suffix[0]
        if count!=group[1]:
            # The integral controls render every shadow source on white.
            # The analytic support can omit a near-transparent member here.
            if (dpr!=1 or count>group[1] or suffix[1]!=(255,)*3 or suffix[2] is not None or
                    any(not _covers_pixel(clip,x,y) for clip in side['active'][-1].get('native_shadow_clip_chain',()))):
                return None
        if not _matches_isolated_shadow_rgb(side['active'], side['coverages'], side['variable'], rgb, x, y, key=key):
            return None
    return observed[0]


def _encoded_white_popup(sides, observed, x, y, blend_pixels=None):
    if observed[0] == observed[1] or any(not side['variable'] or side['active'][-1]['kind']!='fill' for side in sides):
        return None
    group = sides[0]['active'][-1].get('white_popup_group')
    if group is None or sides[1]['active'][-1].get('white_popup_group') is not group:
        return None
    count,*witnesses = group
    prefixes = []
    variable_backdrop = False
    for side in sides:
        rows,coverages,variable = (side[key] for key in ('active','coverages','variable'))
        first = len(rows)-count
        if (first<0 or variable[-1]!=len(rows)-1 or
                any(row.get('white_popup_group') is not group for row in rows[first:])):
            return None
        variable_backdrop |= variable[0]<first
        prefixes.append(dict(active=rows[:first],coverages=coverages[:first]))
    white = ((255,)*3,)*2
    chip = ((240,)*3,)*2
    if variable_backdrop:
        if all(_solid_chip_backdrop(side['active'],x,y) for side in prefixes):
            expected = _encoded_popup_edge(sides,group,x,y,chip)
            return observed[0] if expected==observed else None
        if not blend_pixels or (x,y) not in blend_pixels:
            return None
    else:
        backdrops = tuple(_isolated_shadow_backdrop(side['active'],side['coverages']) for side in prefixes)
        if backdrops==chip:
            expected = _encoded_popup_edge(sides,group,x,y,backdrops)
            return observed[0] if expected==observed else None
        if backdrops!=white:
            return None
    contrasts = tuple(_shadow_alpha_at(witness,x,y) for witness in witnesses)
    on_white = tuple((255-code,)*3 for code in contrasts) if None not in contrasts else None
    if not variable_backdrop:
        return observed[0] if on_white==observed else None

    # Compose over the independent raster of the exact lower source order.
    def encode(backdrops):
        return on_white if backdrops==white else _encoded_popup_edge(sides,group,x,y,backdrops)

    return verified_blend(blend_pixels,x,y,1,prefixes,observed,encode=encode)


def _solid_chip_backdrop(rows, x, y):
    if not rows:
        return False
    tint = rows[-1]
    return (tint['kind']=='fill' and tint['color']==(0,)*3 and
            struct.pack('<f',tint['alpha'])==struct.pack('<f',.06) and tint['opacity']==1 and
            all(opacity==1 for _,opacity in tint['groups']) and pixel_inside_fill(tint,x,y,1,rounded_core=True) and
            all(row['kind']=='fill' and row['color']==(1,)*3 for row in rows[:-1]))


def _encoded_popup_edge(sides, group, x, y, backdrops):
    web, native = (side['active'] for side in sides)
    edges = web[-1].get('locked_edge_witness')
    native_edges = native[-1].get('locked_edge_witness')
    if edges is None or native_edges is None or native_edges[0] is not edges[0] or native_edges[1] != edges[1]:
        return None
    samples, (left, top) = edges
    coverage = samples.get((x-left, y-top))
    shadow = native[-2]
    sources = shadow.get('native_shadow_sources')
    clips = shadow.get('native_shadow_clip_chain')
    expected_planes = 1 if shadow.get('native_shadow_grouped') else group[0]-1
    if (coverage is None or not sources or len(sources[0]) != expected_planes or shadow['white_popup_group'] is not group or
            clips is None or any(not _covers_pixel(clip, x, y) for clip in clips)):
        return None
    contrast = _shadow_alpha_at(group[1], x, y)
    fill = round(255 * coverage)
    if contrast is None or contrast+fill > 255:
        return None
    shadowed = _replay_native_black_shadows(backdrops[1], *sources, x, y)
    if shadowed is None:
        return None
    # On white the stored contrast is (group alpha minus its premultiplied
    # white fill). Recover that alpha using the independently witnessed edge.
    web_codes = tuple(fill + code*(256-contrast-fill)//256 for code in backdrops[0])
    native_codes = tuple((255*fill + code*(255-fill) + 127)//255 for code in shadowed)
    return web_codes,native_codes


def _covers_pixel(clip, x, y, dpr=1):
    return (clip['x']*dpr<=x and x+1<=(clip['x']+clip['width'])*dpr and
            clip['y']*dpr<=y and y+1<=(clip['y']+clip['height'])*dpr)


def _shadow_backdrop_sources(sides, x, y):
    prefixes = []
    groups = []
    for side in sides:
        active = side['active']
        if not active or (group := active[-1].get('bound_shadow_pair')) is None:
            return None
        first = len(active)-1
        while first>0 and active[first-1].get('bound_shadow_pair') is group:
            first -= 1
        if first==0 or len(active)-first>group[1]:
            return None
        coverages = side.get('coverages')
        prefixes.append(dict(active=active[:first],coverages=coverages[:first] if coverages is not None else None))
        groups.append(group)
    if groups[0] is not groups[1]:
        return None
    native = sides[1]['active'][-1]
    clip_chain = native.get('native_shadow_clip_chain')
    sources = native.get('native_shadow_sources')
    web_alpha = _shadow_alpha_at(groups[0][2],x,y)
    if (clip_chain is None or any(not _covers_pixel(clip,x,y) for clip in clip_chain)
            or web_alpha is None or not sources or len(sources[0])!=(1 if native.get('native_shadow_grouped') else groups[0][1])):
        return None

    def encode(expected):
        web,native = expected
        return (tuple(channel*(256-web_alpha)//256 for channel in web),
                _replay_native_black_shadows(native,*sources,x,y))

    return prefixes,encode


def _encoded_shadow_over_blend(pixels, sides, observed, x, y):
    if observed[0]==observed[1] or (x,y) not in pixels:
        return None
    if (bound := _shadow_backdrop_sources(sides,x,y)) is None:
        return None
    prefixes,encode = bound
    return verified_blend(pixels,x,y,1,prefixes,observed,encode=encode)


def _locked_tint_edge_coverage(rows,x,y,alpha,*,dpr=1):
    masks = []
    for tint in rows:
        witness = tint.get('locked_tint_edge_witness')
        if (witness is None or struct.pack('<f',tint['alpha'])!=struct.pack('<f',alpha) or
                any(not _covers_pixel(clip,x,y,dpr) for clip in tint['clips'])):
            return None
        samples,(left,top) = witness
        masks.append(samples.get((x-left,y-top)))
    if masks[0] is None or masks[0]!=masks[1]:
        return None
    return round(255*masks[0])


def _locked_black_tint_edge_codes(prefixes,x,y,alpha,*,dpr=1):
    if any(not side['active'] or any(row['color']!=(1,1,1) for row in side['active'][:-1]) for side in prefixes):
        return None
    tints = tuple(side['active'][-1] for side in prefixes)
    coverage = _locked_tint_edge_coverage(tints,x,y,alpha,dpr=dpr)
    if coverage is None:
        return None
    attenuation = coverage*tints[1]['alpha']
    if abs(attenuation-math.floor(attenuation)-.5)<=2**-14:
        return None
    # Skia modulates the integer source alpha by the A8 edge. The native
    # BGRA8 target rounds the single rounded fill before any later writes.
    web = 255-(coverage+1)*math.floor(alpha*255+.5)//256
    native = 255-round(attenuation)
    return (web,)*3,(native,)*3


def _encoded_shadow_over_tint(sides, observed, x, y):
    if observed[0]==observed[1] or (bound := _shadow_backdrop_sources(sides,x,y)) is None:
        return None
    prefixes,encode = bound
    values=_locked_black_tint_edge_codes(prefixes,x,y,.06)
    if values is None:
        # A tint's straight boundary can be conservatively flagged as
        # variable even when the complete physical pixel is inside it.
        for side in prefixes:
            rows,coverages = side['active'],side['coverages']
            if (not coverages or rows[-1]['kind']!='fill' or not pixel_inside_fill(rows[-1],x,y,1) or
                    _isolated_shadow_backdrop(rows,coverages)!=(240,)*3):
                return None
        values=((240,)*3,)*2
    return observed[0] if encode(values)==observed else None


def _encoded_plain_tint_edge(sides,observed,x,y,*,dpr=1):
    if observed[0]==observed[1] or any(not side['active'] or side['variable']!=[len(side['active'])-1] for side in sides):
        return None
    alpha = sides[0]['active'][-1]['alpha']
    if struct.pack('<f',alpha) not in (struct.pack('<f',.04),struct.pack('<f',.06)):
        return None
    return observed[0] if _locked_black_tint_edge_codes(sides,x,y,alpha,dpr=dpr)==observed else None


def _border_aperture(row, x, y, *, web, dpr, partial=False, rounded_core=False):
    if (row['kind']!=('border' if web else 'outline') or row['alpha']!=1 or row['opacity']!=1 or
            any(opacity!=1 for _,opacity in row['groups'])):
        return None
    bounds = row['bounds']
    if web:
        radii = row['radii']
        if list(row['widths'])!=[1]*4 or len(set(radii))!=1:
            return None
        radius = radii[0]
    else:
        if row['width']!=1 or row['offset_width']!=0:
            return None
        bounds = _inset(bounds,-1)
        radius = row['radii']+1
    def aperture_inside(box):
        return (box['x']*dpr<=x and x+1<=(box['x']+box['width'])*dpr and
                box['y']*dpr<=y and y+1<=(box['y']+box['height'])*dpr)
    if not aperture_inside(bounds) or not all(map(aperture_inside,row.get('clips',()))):
        return None
    l,t,w,h = (bounds[key]*dpr for key in ('x','y','width','height'))
    radius *= dpr
    if not all(value==int(value) for value in (l,t,w,h,radius)) or not 1<=radius<=min(w,h)*.5:
        return None
    if partial:
        on_vertical = x<l+dpr<x+1 or x<l+w-dpr<x+1
        on_horizontal = y<t+dpr<y+1 or y<t+h-dpr<y+1
    else:
        on_vertical = x+1<=l+dpr or x>=l+w-dpr
        on_horizontal = y+1<=t+dpr or y>=t+h-dpr
    vertical = on_vertical and t+radius<=y and y+1<=t+h-radius
    horizontal = on_horizontal and l+radius<=x and x+1<=l+w-radius
    # Away from both rounded edges by the pixel half diagonal, the entire
    # physical aperture has the same opaque material as the straight stroke.
    if not (vertical or horizontal) and (not rounded_core or partial or
            _layer_coverage(row,((x+.5)/dpr,(y+.5)/dpr),dpr)!=(1.,False)):
        return None
    color = _rgb8(row['color'])
    return (l,t,w,h,radius,color) if color is not None else None


def _opaque_shadow_pixel(readback, x, y):
    if readback is None:
        return None
    rgba,width,height,(left,top) = readback
    px,py = x-left,y-top
    if not (0<=px<width and 0<=py<height):
        return None
    offset = 4*(py*width+px)
    return tuple(rgba[offset:offset+3]) if rgba[offset+3]==255 else None


def _d3d12_shadow_suffix(active, variable, x, y, *, key='d3d12_shadow_backdrop'):
    if (not variable or not active or (group := active[-1].get(key)) is None or
            key == 'd3d12_shadow_backdrop' and not d3d12_shadow_domain_contains(active[-1], x, y)):
        return None
    first = len(active)-1
    while first>0 and active[first-1].get(key) is group:
        first -= 1
    if len(active)-first>group[0] or variable[-1]<first:
        return None
    return first,group


def _white_backdrop_prefix(active, coverages, variable, end, x, y, dpr=1.5):
    for index in range(end-1,-1,-1):
        row = active[index]
        if (index in variable or row['kind']!='fill' or row['color']!=(1,)*3 or row['alpha']!=1 or
                row['opacity']!=1 or any(opacity!=1 for _,opacity in row['groups'])):
            return False
        # An opaque fill covering the full pixel makes earlier paint irrelevant
        # to this backing. Partial fills still need the layers underneath.
        if index and opaque_pixel_fill(row,coverages[index],x,y,dpr,rounded_core=True):
            return True
    return True


def _d3d12_white_shadow_group(active, coverages, variable, x, y):
    suffix = _d3d12_shadow_suffix(active,variable,x,y)
    if suffix is None:
        return None
    first,group = suffix
    return group if _white_backdrop_prefix(active,coverages,variable,first,x,y) else None


def _d3d12_halo_shadow(active, coverages, variable, x, y, *, web):
    suffix = _d3d12_shadow_suffix(active,variable,x,y)
    if suffix is None:
        return None
    first,group = suffix
    if (first==0 or (proof:=active[first-1].get('d3d12_focus_halos',{}).get(id(group))) is None or
            proof[0] is not group or not _white_backdrop_prefix(active,coverages,variable,first-1,x,y)):
        return None
    _,(rgb,width,_,(left,top)),read_halo = proof
    # Only the exterior physical rows above the focus box are admitted. The
    # control's white caster is otherwise allowed to cover its own interior.
    if not (left<=x<left+width and top<=y<top+3):
        return None
    opacity = _shadow_alpha_at(group[1],x,y)
    if opacity is None:
        return None
    if web:
        at = 3*((y-top)*width+x-left)
        pixel = tuple(code*(256-opacity)//256 for code in rgb[at:at+3])
    else:
        pixel = _opaque_shadow_pixel(read_halo(),x,y)
    return (proof,pixel) if pixel is not None else None


def _native_d3d12_white_shadow_matches(active, coverages, variable, observed, x, y):
    group = _d3d12_white_shadow_group(active,coverages,variable,x,y)
    return group is not None and _opaque_shadow_pixel(group[2]((255,)*3),x,y)==observed


def _encoded_d3d12_white_shadow(sides, observed, x, y):
    if observed[0]==observed[1]:
        return None
    web,native = (_d3d12_white_shadow_group(side['active'],side['coverages'],side['variable'],x,y) for side in sides)
    if web is None or web is not native:
        return None
    _,web_mask,read_native = web
    opacity = _shadow_alpha_at(web_mask,x,y)
    if opacity is None or (255-opacity,)*3!=observed[0]:
        return None
    return observed[0] if _opaque_shadow_pixel(read_native((255,)*3),x,y)==observed[1] else None


def _d3d12_shadow_prefix_is_clear(row, x, y):
    bottom = row.get('d3d12_clear_shadow_prefix_bottom')
    if bottom is not None and y+2<=bottom:
        return True
    clips = row.get('d3d12_shadow_prefix_clips')
    # Stay one device pixel beyond all possible paint on the shadow surface.
    return clips is not None and all(x+2<=left or right<=x-1 or y+2<=top or clip_bottom<=y-1
                                     for left,top,right,clip_bottom in clips)


def _d3d12_shadow_prefix_text_shares_layer(shadow, glyph, x, y):
    matches = [(clip,member) for clip,member in shadow.get('d3d12_shadow_prefix_text',())
               if clip[0]<x+1 and clip[1]<y+1 and clip[2]>x and clip[3]>y]
    if len(matches)!=1:
        return False
    (left,top,right,bottom),member = matches[0]
    return (member is not None and left<=x and top<=y and right>=x+1 and bottom>=y+1 and
            glyph['source'].get('backend_node_id')==member['node'] and
            math.floor(glyph['alpha']*glyph['opacity']*255+.5)==member['alpha'])


def _d3d12_chip_shadow(active, coverages, variable, x, y, *, web):
    suffix = _d3d12_shadow_suffix(active,variable,x,y)
    if suffix is None:
        return None
    first,group = suffix
    if first==0 or variable[0]<first or not _d3d12_shadow_prefix_is_clear(active[-1],x,y):
        return None
    prefix = active[:first]
    if (prefix[-1]['kind']!='fill' or not pixel_inside_fill(prefix[-1],x,y,1.5,rounded_core=True) or
            _isolated_shadow_backdrop(prefix,coverages[:first])!=(240,)*3):
        return None
    _,web_mask,read_native = group
    if web:
        alpha = _shadow_alpha_at(web_mask,x,y)
        pixel = (240*(256-alpha)//256,)*3 if alpha is not None else None
    else:
        pixel = _opaque_shadow_pixel(read_native((240,)*3),x,y)
    return (group,pixel) if pixel is not None else None


def _clear_popup_corner_pixel(mask, width, height, radius, x, y):
    if mask is None:
        return False
    horizontal = int(x>=width-radius)
    vertical = int(y>=height-radius)
    local_x = x-horizontal*(width-radius)
    local_y = y-vertical*(height-radius)
    return bool(mask[((2*vertical+horizontal)*radius+local_y)*radius+local_x])


def _encoded_d3d12_popup_corner(sides, observed, x, y):
    suffixes = [_d3d12_shadow_suffix(side['active'],side['variable'],x,y,key='d3d12_popup_surface') for side in sides]
    if not all(suffixes) or suffixes[0][1] is not suffixes[1][1]:
        return None
    _,read_web,read_native,(left,top,width,height),radius,clear_bottom,code_limit = suffixes[0][1]
    dx = min(x-left,left+width-x-1)
    dy = min(y-top,top+height-y-1)
    if not (0<=dx<radius and 0<=dy<radius):
        return None
    fill = sides[0]['active'][-1]
    if ((clear_bottom is None or y+2>clear_bottom) and
            not _clear_popup_corner_pixel(fill.get('d3d12_clear_corner_prefix'),width,height,radius,x-left,y-top)):
        return _encoded_d3d12_caster_over_outline(sides,suffixes,observed,x,y)
    ink = _shadow_alpha_at(read_web(),x,y)
    if ink is None:
        return None
    if all(_white_backdrop_prefix(side['active'],side['coverages'],side['variable'],first,x,y)
           for side,(first,_) in zip(sides,suffixes,strict=True)):
        if (255-ink,)*3!=observed[0] or not neutral_shadow_contribution_matches(ink,observed[1],code_limit):
            return None
        return observed[0] if _opaque_shadow_pixel(read_native(),x,y)==observed[1] else None

    prefixes = [dict(active=side['active'][:first],coverages=side['coverages'][:first])
                for side,(first,_) in zip(sides,suffixes,strict=True)]
    matte = _d3d12_black_fill_colors(prefixes,x,y,1)
    if matte is None:
        return _encoded_d3d12_caster_over_outline(sides,suffixes,observed,x,y,separate=True)
    if not (witness := fill.get('locked_edge_witness')):
        return None
    edge,(edge_x,edge_y) = witness
    coverage = edge.get((x-edge_x,y-edge_y))
    if coverage is None or any(not _covers_pixel(clip,x,y,1.5) for clip in fill['clips']):
        return None
    web_matte,native_matte,_ = matte
    white = round(coverage*255)
    if _web_caster_over_opaque((web_matte,)*3,white,ink)!=observed[0]:
        return None
    reference = _opaque_shadow_pixel(read_native(),x,y)
    if reference is None or not neutral_shadow_contribution_matches(ink,reference,code_limit):
        return None
    tinted = _opaque_shadow_pixel(read_native((native_matte,)*3),x,y)
    return observed[0] if tinted==observed[1] else None


def _web_opaque_shadow_codes(codes, alphas):
    for alpha in alphas:
        codes = tuple(channel*(256-alpha)//256 for channel in codes)
    return codes


def _web_caster_over_opaque(backdrop, white, ink):
    # The mask stores alpha minus premultiplied white. Its independent
    # caster coverage completes the surface's transmission.
    alpha = white+ink
    if alpha>255:
        return None
    return tuple(white+channel*(256-alpha)//256 for channel in backdrop)


def _web_shadow_on_clear_outline(rgba, alphas, *, caster_coverage=0):
    alpha = rgba[3]
    premultiplied = tuple((channel*alpha+127)//255 for channel in rgba[:3])
    for opacity in alphas:
        premultiplied = _web_opaque_shadow_codes(premultiplied,(opacity,))
        alpha = opacity+alpha*(256-opacity)//256
    if caster_coverage:
        premultiplied = tuple(caster_coverage+channel*(256-caster_coverage)//256 for channel in premultiplied)
        alpha = caster_coverage+alpha*(256-caster_coverage)//256
    return tuple(channel+255-alpha for channel in premultiplied)


def _d3d12_clear_outline_in_shadow_layer(row, shadow):
    aperture = row.get('verified_clear_outline_aperture')
    source = row.get('source',{})
    receipt = source.get('opaque_outline_surface',{})
    shadow_receipt = shadow.get('source',{}).get('isolated_shadow_group',{})
    if (aperture is None or source.get('backend_node_id') not in shadow.get('d3d12_shadow_outline_prefix',()) or
            receipt.get('layer_id')!=shadow_receipt.get('layer_id') or
            type(command:=receipt.get('command')) is not int or
            type(clip_command:=shadow_receipt.get('clip_command')) is not int or command>=clip_command):
        return None
    return aperture


def _d3d12_clear_outline_below_shadow_layer(row, shadow, x, y):
    aperture = row.get('verified_clear_outline_aperture')
    if aperture is None or not _d3d12_shadow_prefix_is_clear(shadow,x,y):
        return None
    lower = row.get('source',{}).get('opaque_outline_surface',{}).get('layer_id')
    upper = shadow.get('source',{}).get('isolated_shadow_group',{}).get('layer_id')
    return aperture if lower is not None and upper is not None and lower!=upper else None


def _outline_aperture_sample(aperture, x, y, channels):
    layers,web,native,width,height,(left,top) = aperture
    if not (left<=x<left+width and top<=y<top+height):
        return None
    i = (y-top)*width+x-left
    return layers,(tuple(web[i*channels:(i+1)*channels]),tuple(native[i*3:i*3+3]))


def _encoded_d3d12_caster_over_outline(sides,suffixes,observed,x,y,*,separate=False):
    web_rows = sides[0]['active']
    first,surface = suffixes[0]
    if first==0 or suffixes[1][0]==0:
        return None
    shadow = web_rows[first]
    outline = web_rows[first-1]
    if separate:
        aperture = _d3d12_clear_outline_below_shadow_layer(outline,shadow,x,y)
    else:
        aperture = _d3d12_clear_outline_in_shadow_layer(outline,shadow)
    if aperture is None or (sample := _outline_aperture_sample(aperture,x,y,4)) is None:
        return None
    fill = web_rows[-1]
    if not (edges := fill.get('locked_edge_witness')) or any(not _covers_pixel(clip,x,y,1.5) for clip in fill['clips']):
        return None
    samples,(edge_x,edge_y) = edges
    if (coverage := samples.get((x-edge_x,y-edge_y))) is None:
        return None
    _,read_web,read_native,_,_,_,code_limit = surface
    ink = _shadow_alpha_at(read_web(),x,y)
    if ink is None:
        return None
    alphas = ()
    if not separate:
        ordered = shadow.get('d3d12_ordered_shadow_sources')
        if ordered is None:
            return None
        read_sources,_,width,height,(left,top) = ordered
        px,py = x-left,y-top
        if not (0<=px<width and 0<=py<height):
            return None
        at = py*width+px
        alphas = tuple(mask[at] for mask in read_sources())
    edge_alpha = round(coverage*255)
    prefixes = [dict(active=side['active'][:start],coverages=side['coverages'][:start])
                for side,(start,_) in zip(sides,suffixes,strict=True)]

    def encode(expected):
        web,native = expected
        if separate:
            web = _web_caster_over_opaque(_web_shadow_on_clear_outline(web,()),edge_alpha,ink)
        else:
            web = _web_shadow_on_clear_outline(web,alphas,caster_coverage=edge_alpha)
        if web!=observed[0]:
            return None
        white = _opaque_shadow_pixel(read_native(),x,y)
        if white is None or not neutral_shadow_contribution_matches(ink,white,code_limit):
            return None
        return web,_opaque_shadow_pixel(read_native(native),x,y)

    return verified_blend({(x,y):[sample]},x,y,1.5,prefixes,observed,encode=encode)


def _d3d12_ordered_shadow_codes(codes, sources, index):
    if sources is None:
        return None
    for rgba in sources:
        transmission,green,blue,alpha = rgba[4*index:4*index+4]
        if transmission != green or transmission != blue or alpha != 255:
            return None
        codes = tuple((code*transmission+127)//255 for code in codes)
    return codes


def _witnessed_d3d12_ordered_shadows(sides, observed, x, y, dpr, priors, *, svg_palette=None):
    web_active,native_active = (side['active'] for side in sides)
    if not web_active or not native_active:
        return None
    ordered = web_active[-1].get('d3d12_ordered_shadow_sources')
    if ordered is None or native_active[-1].get('d3d12_ordered_shadow_sources') is not ordered:
        return None
    suffixes = [_d3d12_shadow_suffix(side['active'],side['variable'],x,y) for side in sides]
    if not all(suffixes) or suffixes[0][1] is not suffixes[1][1]:
        return None
    read_web,read_sources,width,height,shift = ordered
    px,py = x-shift[0],y-shift[1]
    if not (0<=px<width and 0<=py<height):
        return None
    prefixes = [dict(active=side['active'][:first],coverages=side['coverages'][:first],
                     variable=[index for index in side['variable'] if index<first])
                for side,(first,_) in zip(sides,suffixes,strict=True)]
    shadow = sides[0]['active'][-1]
    clear_prefix = _d3d12_shadow_prefix_is_clear(shadow,x,y)
    web_matte = native_matte = 255
    owner = None
    transparent_ink = None
    if not all(_white_backdrop_prefix(prefix['active'],prefix['coverages'],prefix['variable'],
                                     len(prefix['active']),x,y,dpr) for prefix in prefixes):
        paint = _paired_black_glyph_alpha(prefixes,priors,((x+.5)/dpr,(y+.5)/dpr),dpr,
                                         white_backing=True,rasterizer='directwrite-3x1')
        if paint is not None:
            web_matte = native_matte = 255-paint[1]
            owner = prefixes[1]['active'][-1]['identity']
            if _d3d12_shadow_prefix_text_shares_layer(shadow,prefixes[0]['active'][-1],x,y):
                transparent_ink = paint[1]
        elif clear_prefix and (ink := _inline_svg_codes(
                prefixes, (priors or {}).get('inline_svg_controls'), svg_palette, x, y)) is not None:
            # The measured Chromium source takes precedence when its clip and phase bind.
            web_matte,native_matte = (rgb[0] for rgb in ink)
            owner = prefixes[1]['active'][-1]['identity']
        elif (ink := _d3d12_svg_shadow_mattes(prefixes,shadow,x,y,dpr,svg_palette,clear_prefix=clear_prefix,
                                             inline_controls=(priors or {}).get('inline_svg_controls'))) is not None:
            web_matte,native_matte = ink
            if ink != (255, 255):
                owner = prefixes[1]['active'][-1]['identity']
        else:
            mattes = _d3d12_overlapping_glyph_mattes(prefixes,priors,x,y,dpr)
            if mattes is None:
                return None
            web_matte,native_matte = mattes
    at = py*width+px
    web = web_matte
    web_clear = 255
    if clear_prefix:
        # Apply the separately composited shadow surface to the paint below it.
        alpha = _shadow_alpha_at(suffixes[0][1][1],x,y)
        if alpha is None:
            return None
        web = web_matte*(256-alpha)//256
        web_clear = 255-alpha
    elif transparent_ink is not None:
        # Quantize each write in the transparent layer before the compositor
        # presents its black ink and shadow over the white backing.
        clear_alpha = 0
        for plane in read_web():
            alpha = plane[at]
            transparent_ink = alpha+transparent_ink*(256-alpha)//256
            clear_alpha = alpha+clear_alpha*(256-alpha)//256
        if clear_alpha != _shadow_alpha_at(suffixes[0][1][1],x,y):
            return None
        web = 255-transparent_ink
        web_clear = 255-clear_alpha
    else:
        # Each black shadow writes to the shared N32 surface in paint order.
        web,web_clear = _web_opaque_shadow_codes((web,web_clear),(plane[at] for plane in read_web()))
    if (web,)*3 != observed[0]:
        return None
    encoded = _d3d12_ordered_shadow_codes((native_matte,255),read_sources(),at)
    if encoded is None:
        return None
    native,native_clear = encoded
    _,_,read_native = suffixes[0][1]
    if ((native,)*3 != observed[1] or (native_clear,)*3 !=
            _opaque_shadow_pixel(read_native((255,)*3),x,y)):
        return None
    return observed[0],owner if web<web_clear and native<native_clear else None


def _encoded_d3d12_halo_shadow(sides, observed, x, y):
    if observed[0]==observed[1]:
        return None
    web = _d3d12_halo_shadow(sides[0]['active'],sides[0]['coverages'],sides[0]['variable'],x,y,web=True)
    if web is None or web[1]!=observed[0]:
        return None
    native = _d3d12_halo_shadow(sides[1]['active'],sides[1]['coverages'],sides[1]['variable'],x,y,web=False)
    return observed[0] if native is not None and native[0] is web[0] and native[1]==observed[1] else None


def _encoded_d3d12_shadow_over_outline(pixels, sides, observed, x, y):
    if observed[0]==observed[1] or ((x,y) not in pixels and
            not any('verified_outline_aperture' in row or 'verified_clear_outline_aperture' in row
                    for row in sides[0]['active'])):
        return None
    prefixes,groups,borders = [],[],[]
    ordered = None
    aperture = None
    separate = False
    transparent = False
    for index,side in enumerate(sides):
        active = side['active']
        suffix = _d3d12_shadow_suffix(active,side['variable'],x,y)
        if suffix is None or suffix[0]==0:
            return None
        first,group = suffix
        row = active[first-1]
        if index == 0:
            source = row.get('source', {})
            receipt = source.get('opaque_outline_surface',{})
            overlay = active[-1]
            same_layer = source.get('backend_node_id') in overlay.get('d3d12_shadow_outline_prefix',())
            if clear_aperture := _d3d12_clear_outline_in_shadow_layer(row,overlay):
                aperture = clear_aperture
                transparent = True
                ordered = overlay.get('d3d12_ordered_shadow_sources')
            elif clear_aperture := _d3d12_clear_outline_below_shadow_layer(row,overlay,x,y):
                aperture = clear_aperture
                transparent = separate = True
                ordered = overlay.get('d3d12_ordered_shadow_sources')
            elif receipt.get('geometry',{}).get('layout_offset') is not None:
                aperture = row.get('verified_outline_aperture')
                separate = aperture is not None and not same_layer and _d3d12_shadow_prefix_is_clear(overlay,x,y)
                if same_layer or separate:
                    ordered = overlay.get('d3d12_ordered_shadow_sources')
        if ordered is None:
            border = _border_aperture(row,x,y,web=index==0,dpr=1.5,partial=True)
            if border is None or border[-1]!=(22,119,255):
                return None
            borders.append(border)
        elif active[-1].get('d3d12_ordered_shadow_sources') is not ordered:
            return None
        coverage = side.get('coverages')
        prefixes.append(dict(active=active[:first],coverages=None if coverage is None else coverage[:first]))
        groups.append(group)
    if groups[0] is not groups[1]:
        return None
    _,web_mask,read_native = groups[0]
    if ordered is not None:
        read_web,read_sources,width,height,(left,top) = ordered
        px,py = x-left,y-top
        if not (0<=px<width and 0<=py<height):
            return None
        at = py*width+px
        if separate:
            alpha = _shadow_alpha_at(web_mask,x,y)
            if alpha is None:
                return None
            alphas = (alpha,)
        else:
            alphas = tuple(plane[at] for plane in read_web())

        def encode_ordered(expected):
            web,native = expected
            if transparent and not separate:
                web = _web_shadow_on_clear_outline(web,alphas)
            else:
                if transparent:
                    web = _web_shadow_on_clear_outline(web,())
                web = _web_opaque_shadow_codes(web,alphas)
            if web != observed[0]:
                return None
            return web,_d3d12_ordered_shadow_codes(native,read_sources(),at)

        if aperture is not None:
            if (sample := _outline_aperture_sample(aperture,x,y,4 if transparent else 3)) is None:
                return None
            pixels = {(x,y):[sample]}
        return verified_blend(pixels,x,y,1.5,prefixes,observed,encode=encode_ordered)
    if borders[0]!=borders[1]:
        return None
    alpha = _shadow_alpha_at(web_mask,x,y)
    if alpha is None:
        return None

    def encode(expected):
        web,native = expected
        web = tuple(channel*(256-alpha)//256 for channel in web)
        if web!=observed[0]:
            return None
        return web,_opaque_shadow_pixel(read_native(native),x,y)

    # The split straight stroke yields a fixed RGB8 backing in each rasterizer.
    # The native soft shadows must actually draw over that opaque color.
    return verified_blend(pixels,x,y,1.5,prefixes,observed,encode=encode)


def _encoded_shadow_over_border(sides, observed, x, y, *, dpr=1):
    if observed[0]==observed[1]:
        return None
    backdrops = []
    groups = []
    web_ordered = None
    rounded_core = False
    key = 'd3d12_shadow_backdrop' if dpr==1.5 else 'bound_shadow_pair'
    count_index = 0 if dpr==1.5 else 1
    for index,side in enumerate(sides):
        active = side['active']
        if (not active or (group := active[-1].get(key)) is None or
                dpr == 1.5 and not d3d12_shadow_domain_contains(active[-1], x, y)):
            return None
        first = len(active)-1
        while first>0 and active[first-1].get(key) is group:
            first -= 1
        if first==0 or len(active)-first>group[count_index]:
            return None
        border = active[first-1]
        if index==0 and dpr==1.5:
            shadow = active[-1]
            outlines = shadow.get('d3d12_shadow_outline_prefix',())
            if outlines and border['source'].get('backend_node_id') in outlines:
                web_ordered = shadow.get('d3d12_ordered_shadow_sources')
                if web_ordered is None:
                    return None
            rounded_core = web_ordered is not None or _d3d12_shadow_prefix_is_clear(shadow,x,y)
        backdrops.append(_border_aperture(border,x,y,web=index==0,dpr=dpr,rounded_core=rounded_core))
        groups.append(group)
    if groups[0] is not groups[1] or not all(backdrops) or backdrops[0]!=backdrops[1]:
        return None
    backdrop = backdrops[0][-1]
    if dpr==1.5:
        _,web_mask,read_native = groups[0]
        # Chromium rounds each draw over an opaque outline on the same layer.
        # A separately composited surface uses the complete transparent mask.
        if web_ordered is None:
            alpha = _shadow_alpha_at(web_mask,x,y)
            if alpha is None:
                return None
            alphas = (alpha,)
        else:
            read_web,_,width,height,(left,top) = web_ordered
            px,py = x-left,y-top
            if not (0<=px<width and 0<=py<height):
                return None
            at = py*width+px
            alphas = (plane[at] for plane in read_web())
        if _web_opaque_shadow_codes(backdrop,alphas)!=observed[0]:
            return None
        return observed[0] if _opaque_shadow_pixel(read_native(backdrop),x,y)==observed[1] else None
    web_alpha = _shadow_alpha_at(groups[0][2],x,y)
    native_source = sides[1]['active'][-1]
    native = native_source.get('native_shadow_sources')
    expected_planes = 1 if native_source.get('native_shadow_grouped') else groups[0][1]
    if backdrop is None or web_alpha is None or not native or len(native[0])!=expected_planes:
        return None
    # A source can be outside the analytic support list at this pixel. The
    # registered group still has the complete compositor and native masks.
    # Replaying every submitted shadow preserves the actual order and tails.
    web_codes = tuple(channel*(256-web_alpha)//256 for channel in backdrop)
    native_codes = _replay_native_black_shadows(backdrop,*native,x,y)
    return observed[0] if (web_codes,native_codes)==observed else None


def _opaque_white_border_box(layers):
    kinds=tuple(row['kind'] for row in layers)
    if kinds not in (('fill','border'),('shadow','fill','border')):
        return False
    fill,border=layers[-2:]
    return (fill['color']==(1.,1.,1.) and all(row['source'] is fill['source'] for row in layers) and
            (len(layers)==2 or layers[0].get('blur')==0) and
            all(opacity==1 for row in layers for _,opacity in row['groups']) and
            all(row['alpha']*row['opacity']==1 for row in (fill,border)))


def _hard_shadow_box_domain(layers,endpoints):
    """RGB8 domain for an opaque white box and its border over a hard shadow."""
    from .color_metrics import contribution_domain
    if len(layers)!=3 or not _opaque_white_border_box(layers):
        return None
    return contribution_domain(endpoints)


def _isolated_opacity_interface(layers,coverages,variable):
    if len(variable)!=1 or variable[0]!=len(layers)-1:
        return False
    groups=lambda row:tuple((name,opacity) for name,opacity in row['groups'] if opacity!=1)
    interface=layers[-1]
    opacity=groups(interface)
    if len(opacity)!=1 or any(groups(row)!=opacity for row in layers):
        return False
    if interface['kind']=='fill':
        # A fixed, unblurred shadow can be the backing at the lower edge.
        return interface['alpha']*interface['opacity']==1 and (
            len(layers)==1 or len(layers)==2 and layers[0]['kind']=='shadow' and layers[0].get('blur')==0)
    if len(layers)<2:
        return False
    # A fully covered opaque backing in the same group hides all earlier
    # members. The remaining interface is one glyph over this RGB8 backing.
    backing=layers[-2]
    return (interface['kind']=='glyph' and backing['kind']=='fill' and coverages[-2]==1 and
            backing['alpha']*backing['opacity']==1)


def _two_translucent_black_writes(layers,coverages,variable):
    return (len(layers)==2 and variable==[1] and coverages[0]==1 and
        tuple(row['kind'] for row in layers)==('fill','glyph') and
        all(not row['groups'] and row['color']==(0.,0.,0.) for row in layers) and
        all(0<row['alpha']*row['opacity']<1 for row in layers))


def _hard_shadow_fill_group_opacity(layers,variable):
    if len(layers)!=2 or variable!=[0,1]:
        return None
    shadow,fill=layers
    if (shadow['kind']!='shadow' or shadow.get('blur')!=0 or fill['kind']!='fill' or
            shadow['bounds']!=fill['bounds'] or fill['alpha']*fill['opacity']!=1):
        return None
    shadow_groups=tuple(group for group in shadow['groups'] if group[1]!=1)
    fill_groups=tuple(group for group in fill['groups'] if group[1]!=1)
    if shadow_groups==fill_groups and len(fill_groups)==1 and 0<fill_groups[0][1]<1:
        return fill_groups[0][1]
    return None


def _encoded_scrollbar_over_option(sides,observed,x,y):
    if observed[0]==observed[1] or any(len(side['active'])<3 for side in sides):
        return None
    thumbs = tuple(side['active'][-1] for side in sides)
    coverage = _locked_tint_edge_coverage(thumbs,x,y,.5)
    if not coverage:
        return None
    for side in sides:
        white,tint = side['active'][-3:-1]
        if (white['color']!=(1,)*3 or not opaque_pixel_fill(
                white,side['coverages'][-3],x,y,1,rounded_core=True) or
                tint['kind']!='fill' or tint['color']!=(0,)*3 or
                struct.pack('<f',tint['alpha'])!=struct.pack('<f',.04) or tint['opacity']!=1 or
                any(opacity!=1 for _,opacity in tint['groups']) or
                not pixel_inside_fill(tint,x,y,1,rounded_core=True)):
            return None
    # The full four-percent fill encodes to 245. Skia truncates after
    # modulating the top alpha, while the native UNORM8 write rounds once.
    backdrop = 245
    web = backdrop*(256-128*(coverage+1)//256)//256
    native_numerator = backdrop*(510-coverage)
    if native_numerator%510==255:
        return None
    native = (native_numerator+255)//510
    return observed[0] if observed==((web,)*3,(native,)*3) else None


def _black_transmission_rgb8(alpha, coverage):
    return math.floor(255-alpha*coverage+.5)


def _d3d12_black_fill_colors(sides,x,y,count):
    if any(len(side['active'])<=count for side in sides):
        return None
    dpr = 1.5
    backing_index = -count-1
    for side in sides:
        backing = side['active'][backing_index]
        if backing.get('color')!=(1,)*3 or not opaque_pixel_fill(
                backing,side['coverages'][backing_index],x,y,dpr,rounded_core=True):
            return None
    from .glyph_witness import black_a8_ink

    web = native = 255
    partial = False
    for pair in zip(*(side['active'][-count:] for side in sides),strict=True):
        reference, submitted = pair
        alpha = reference['alpha']
        if (not 0<alpha<1 or struct.pack('<f',alpha)!=struct.pack('<f',submitted['alpha']) or
                any(row['kind']!='fill' or row['color']!=(0,)*3 or row['opacity']!=1 or
                    any(opacity!=1 for _,opacity in row['groups']) for row in pair)):
            return None
        if all(pixel_inside_fill(row,x,y,dpr,rounded_core=True) for row in pair):
            coverage = 255
        else:
            coverage = _locked_tint_edge_coverage(pair,x,y,alpha,dpr=dpr)
            if coverage is None:
                return None
        partial |= coverage<255
        web = web*(256-black_a8_ink(coverage,alpha))//256
        transmission = _black_transmission_rgb8(submitted['alpha'],coverage)
        native = (native*transmission+127)//255
    return web,native,partial


def _encoded_d3d12_black_fills(sides,observed,x,y):
    if observed[0]==observed[1] or (colors := _d3d12_black_fill_colors(sides,x,y,2)) is None:
        return None
    web,native,partial = colors
    return observed[0] if partial and observed==((web,)*3,(native,)*3) else None


def _paint_byte_error(layers,coverages,variable):
    group_opacity=_hard_shadow_fill_group_opacity(layers,variable)
    if group_opacity is not None:
        # Each draw writes premultiplied RGB and alpha in the isolated target.
        # The transparent group's blit attenuates both errors before the final RGB write.
        return (1+4*group_opacity)*.5/255
    # Admit an extra half-code only for the witnessed intermediate RGB8 writes.
    if (_opaque_white_border_box(layers) or _isolated_opacity_interface(layers,coverages,variable) or
        _two_translucent_black_writes(layers,coverages,variable)):
        return 1/255
    return .5/255


def _exact_rgb8_color(color):
    candidate=tuple(round(channel*255)/255 for channel in color)
    return candidate if struct.pack('<3f',*candidate)==struct.pack('<3f',*color) else color


def _bounded_paint_basis(layers,coverages,variable):
    from .color_metrics import visible_basis
    # The CSS border path quantizes its PM color and then the final RGB8 blend.
    # Scope the two half-code terms to the observed single opaque CSS box.
    byte_error=_paint_byte_error(layers,coverages,variable)
    opaque_fills=all(row['kind']=='fill' and row['alpha']==1 and row['opacity']==1 and
                     not row['groups'] for row in layers)
    if len(variable)==1:
        lower,upper=_paint_endpoints(layers,coverages,variable)
        if opaque_fills:
            # An opaque fill on an RGB8 endpoint has the same source value
            # in CSS and in the packed float material. Its transition still
            # uses the unmodified observed pixels.
            lower=_exact_rgb8_color(lower)
            upper=_exact_rgb8_color(upper)
        # Known neighboring paint is the backdrop, not a second unknown.
        try:return visible_basis(lower,[] if lower==upper else [upper],byte_error=byte_error)
        except ProtocolError:pass
    palette=[dict(row,color=_exact_rgb8_color(row['color'])) for row in layers] if opaque_fills else layers
    try:return _palette_basis(palette,(1.,1.,1.),byte_error=byte_error)
    except RunError:
        joint=_joint_paint_output_basis(layers,coverages,variable)
        if joint is None:raise
        return joint


def _joint_paint_output_basis(layers,coverages,variable):
    """Observe inseparable RGB8 paint produced by a recognized finite stack.

    Their nearly parallel colors can leave individual weights unobservable.
    The fixed source-over endpoints still bound every visible pixel and
    determine an output scale without fitting it to either capture.
    """
    from .color_metrics import contribution_domain
    kinds=tuple(row['kind'] for row in layers)
    hard_outline=(kinds==('shadow','outline') and variable==[0,1] and layers[0].get('blur')==0)
    gapped_fill=(kinds in (('fill','outline'),('outline','fill')) and variable==[0,1] and
                 layers[kinds.index('outline')].get('offset_width',0)>0 and layers[0]['bounds']==layers[1]['bounds'] and
                 all(row['alpha']*row['opacity']==1 for row in layers))
    floating_shadow=(kinds[:3]==('shadow','fill','outline') and 4<=len(layers)<=6 and len(variable)>=2 and
                     layers[0].get('blur')==0 and layers[1]['color']==(1.,1.,1.) and
                     all(row['kind']=='shadow' and row.get('blur',0)>0 for row in layers[3:]))
    group_opacity=_hard_shadow_fill_group_opacity(layers,variable)
    if group_opacity is None and (not (hard_outline or gapped_fill or floating_shadow) or
                                  any(layer['groups'] for layer in layers)):
        return None
    endpoints=tuple(_paint_endpoints(layers,coverages,variable))
    # Set the origin at the lightest attainable value on each channel.
    # A white fill over a fixed lower shadow must not create negative ink.
    base=tuple(max(channel) for channel in zip(*endpoints,strict=True))
    span=max(abs(a-b) for endpoint in endpoints for a,b in zip(base,endpoint,strict=True))
    # Each physical RGB8 source-over can round the output by at most half
    # a code. Later layers attenuate earlier errors. The fixed output
    # domain must itself be distinguishable at the existing .05 cap.
    rounding=(len(layers)*.5/255 if group_opacity is None else _paint_byte_error(layers,coverages,variable))
    if not span or rounding/span>.05:
        return None
    return dict(mode='joint-paint-output',base=base,span=span,domain=contribution_domain(endpoints),rounding=rounding)


def _paint_coordinates(observed,basis):
    from .color_metrics import in_contribution_domain,solve_visible_contributions
    rgb=tuple(v/255 for v in observed)
    if basis['mode']=='joint-paint-output':
        valid=in_contribution_domain(rgb,basis['domain'],(basis['rounding'],)*3)
        values=tuple((b-v)/basis['span'] for b,v in zip(basis['base'],rgb,strict=True))
        return valid,values
    solution=solve_visible_contributions(rgb,basis)
    values=solution['contributions']
    return solution['valid'],tuple(values) if values is not None else (solution['joint_contrast'],)


def _formal_paint_gates(native,web,stack,origins,box,dpr):
    from .formal_icon_source import observed_web_icon_name,verify_native_icon

    def in_capture(bounds,clip,origin):
        left=max(bounds['x'],clip['x'],origin['x']+box[0]/dpr)
        top=max(bounds['y'],clip['y'],origin['y']+box[1]/dpr)
        right=min(bounds['x']+bounds['width'],clip['x']+clip['width'],origin['x']+box[2]/dpr)
        bottom=min(bounds['y']+bounds['height'],clip['y']+clip['height'],origin['y']+box[3]/dpr)
        return left<right and top<bottom

    commands=[dict(kind={0:'quad',1:'glyph',2:'rounded_effect',3:'image'}[c['kind']],
                   first_instance=c['first'],instance_count=c['count'],atlas_page=c['atlas_page']) for c in stack['commands']]
    def shown(ink):
        if ink.get('paint_opacity',0)<=0 or ink['color'][3]<=0:
            return False
        x,y=ink['translation']
        bounds=dict(ink['bounds'],x=ink['bounds']['x']+x,y=ink['bounds']['y']+y)
        left,top,right,bottom=ink['clip']
        clip=dict(x=left,y=top,width=right-left,height=bottom-top)
        return in_capture(bounds,clip,origins[1]) and any(c['kind']=='glyph' and
            c['atlas_page']==ink['atlas_page'] and
            c['first_instance']<=ink['instance_index']<c['first_instance']+c['instance_count'] for c in commands)

    seen=set();errors=[]
    nt={t['identity']:t for t in native['targets']};wt={t['identity']:t for t in web['targets']}
    for target in sorted(nt.keys() & wt.keys()):
        native_icons=Counter()
        web_icons=Counter()
        for icon in wt[target]['icons']:
            identity=observed_web_icon_name(icon)
            if in_capture(icon['bounds'],wt[target]['clip'],origins[0]) and any(
                    float(p['opacity'])*float(p['fill_opacity'])>0 for p in icon['paths']):
                web_icons[identity]+=1
        for icon in nt[target]['icons']:
            layers=icon.get('layers',[])
            if not any(shown(ink) for layer in layers for ink in layer.get('ink_instances',[])):
                continue
            identity=icon['identity']
            native_icons[identity]+=1
            key=tuple((layer['scene_identity']['index'],layer['scene_identity']['generation']) for layer in layers)
            if key in seen:
                continue
            seen.add(key)
            actual_layers=[]
            for layer in layers:
                ink=layer.get('ink_instances',[])
                if not ink:raise ProtocolError('formal icon layer has no actual atlas source')
                source=ink[0].get('atlas_source',{})
                font=source.get('font',{})
                actual_layers.append(dict(layer,layer_opacity=layer.get('layer_opacity'),
                    font_sha256=font.get('sha256'),font_source=font.get('source'),face_index=font.get('face_index'),glyph_id=source.get('glyph_id')))
            verify_native_icon(identity,actual_layers,commands)
        if web_icons!=native_icons:
            errors.append(dict(category='visual',step=native['step'],target=target,
                               message='actual formal icon submitted visibility differs',
                               expected=dict(sorted(web_icons.items())),actual=dict(sorted(native_icons.items()))))
    return errors


def _hard_paint_gates(native_layers,web_layers,step):
    """Source materials and canonical part geometry are checked before pixels.

    Surface implementations can use an opaque outer quad plus an inner fill
    instead of a CSS border. The two permitted boxes are derived from actual
    observed border geometry, never from native image residuals.
    """
    errors=[]
    def owners(row):return set(row['source'].get('owner_targets',[]))
    for row in native_layers:
        if row['kind'] in ('glyph','caret'):continue
        candidates=[r for r in web_layers if r['kind'] not in ('glyph','caret') and
                    (not owners(row) or not owners(r) or owners(row)&owners(r)) and
                    all(abs(x-y)<=1e-6 for x,y in zip(row['color'],r['color']))]
        if not candidates:
            errors.append(dict(category='visual',step=step,target=row['identity'],message='actual retained material has no matching observed Web part'))
            continue
        if row['kind'] in ('shadow','inset-shadow'):
            if not any(candidate['kind']==row['kind'] and
                       all(abs(a-b)<=.25 for a,b in zip(row['offset'],candidate['offset'],strict=True)) and
                       all(abs(row[field]-candidate[field])<=.25 for field in ('blur','spread','radii')) and
                       all(abs(row['bounds'][field]-candidate['bounds'][field])<=.25 for field in row['bounds'])
                       for candidate in candidates):
                errors.append(dict(category='layout',step=step,target=row['identity'],
                                   message='actual retained shadow geometry differs from observed Web shadow'))
            continue
        if row['kind']=='outline':continue
        matched=False
        for candidate in candidates:
            radii=candidate.get('radii',0);radii=(radii,)*4 if not isinstance(radii,(tuple,list)) else radii
            boxes=[(candidate['bounds'],radii)]
            if candidate['kind']=='border':boxes.append((_inset(candidate['bounds'],candidate['widths']),tuple(max(0,r-max(candidate['widths'])) for r in radii)))
            # CSS background paints under the border; native's inner fill is
            # derived from a real neighboring border part with the same owner.
            for border in web_layers:
                if border['kind']=='border' and owners(border)==owners(candidate) and border['bounds']==candidate['bounds']:
                    boxes.append((_inset(border['bounds'],border['widths']),tuple(max(0,r-max(border['widths'])) for r in radii)))
                    if (candidate['kind']=='fill' and any(radii) and border['alpha']==1 and
                            len(set(border['widths']))==1):
                        # Chromium's opaque rounded border uses a half-stroke
                        # inset to keep the background from bleeding at the edge.
                        inset=border['widths'][0]*.5
                        boxes.append((_inset(border['bounds'],inset),tuple(max(0,r-inset) for r in radii)))
            radius=row.get('radii',0)
            if any(all(abs(row['bounds'][k]-bounds[k])<=.25 for k in bounds) and
                   (all(abs(radius-r)<=.25 for r in expected) or row.get('clips') and any(abs(radius-r)<=.25 for r in expected))
                   for bounds,expected in boxes):matched=True;break
        if not matched:errors.append(dict(category='layout',step=step,target=row['identity'],message='actual retained part geometry differs from observed paint-bearing Web part'))
    return errors


def _glyph_priors_for_run(native,manifest,*,independent_masks=False,web=None):
    from .calibration import scenario_font_priors,font_priors_from_bytes
    from .formal_icon_source import official_font_bytes
    from .glyph_witness import scenario_masks,browser_shaped_clusters,browser_scenario_masks,quarter_icon_masks,layout_icon_masks
    from .protocol import ROOT,relative_path
    ordinary=set();icons=set();texts=[]
    for step,checkpoint in native['checkpoints'].items():
        views=(checkpoint['resources'],*native.get('context_tiles',{}).get(step,[]))
        for view in views:
            for text in view.get('paint_stack',{}).get('glyph_inventory',[]):
                texts.append(text)
                destination=icons if text.get('kind')=='icon-font' else ordinary
                destination.update(char for char in text['content'] if not char.isspace())
    web_rows=[];web_svg_keys=set()
    if web is not None:
        dpr=manifest['scope']['actual_dpr']
        for step,checkpoint in web['checkpoints'].items():
            views=[checkpoint]
            views.extend(dict(checkpoint,targets=[tile['target']],captures=[tile['capture']],resources=tile)
                         for tile in web.get('context_tiles',{}).get(step,[]))
            for view in views:
                anchor=next(row for row in view['targets'] if 'sample_anchor' in row['tokens'])
                rows,stack=_web_paint_inventory(view,sample_anchor(anchor),dpr)
                nodes={node['backend_node_id']:node for node in stack['layers']}
                for row in rows:
                    if row['kind']=='glyph' and not row.get('formal_svg'):
                        web_rows.append(row)
                        ordinary.update(row['content'])
                    elif independent_masks and (placement:=_stationary_web_svg(row,nodes,dpr)) is not None:
                        web_svg_keys.add(placement[0])
    library=ROOT/relative_path(manifest['fonttools_library'])
    result=scenario_font_priors(manifest['fonts'],sorted(ordinary),library)
    aliases={};web_fonts={}
    for index,font in enumerate(manifest['fonts']):
        alias=aliases.setdefault(font['identity'],'ReferenceFont'+str(index))
        web_fonts[alias,int(font['weight'])]=font['sha256']
    result['web_fonts']=web_fonts
    if independent_masks:
        result['scenario_masks']=scenario_masks(manifest,ROOT,texts)
        result['quarter_icon_masks']=quarter_icon_masks(manifest,ROOT,texts)
        result['layout_icon_masks']=layout_icon_masks(manifest,ROOT,texts,reference_keys=sorted(web_svg_keys))
        result['svg_tinted_framebuffer']=manifest['environment'].get('native',{}).get('backend') in ('direct3d12','d3d12')
        if web_rows:
            origin_intervals = {}
            result['web_shaped_clusters'] = browser_shaped_clusters(manifest, ROOT, web_rows, result,
                                                                   origin_intervals=origin_intervals)
            result['web_glyph_origin_intervals'] = origin_intervals
            shaped_rows = _web_shaped_layers(web_rows, result['web_shaped_clusters'])
            result['web_masks']=browser_scenario_masks(manifest,ROOT,(_web_glyph_source(row,result) for row in shaped_rows))
    if icons:result.update(font_priors_from_bytes(official_font_bytes(),[ord(c) for c in sorted(icons)],library))
    return result


def _glyph_witness_gate(row,point,dpr,priors,lower,observed,*,upper=None):
    """Independent SFNT interior witnesses; atlas padding and border are no ink."""
    from .calibration import outline_point
    from .color_metrics import unmix_coverage
    from .glyph_witness import glyph_content,glyph_ink_coverage,mask_identity,scenario_ink_byte
    text,ink=row['glyph_source'];source=ink['atlas_source'];font=source['font']
    content=glyph_content(text,ink)
    if content.isspace():return None
    display=source['display_scale']
    if display!=dpr:raise RunError(3,'calibration','actual glyph atlas scale differs from capture DPR')
    masks=priors.get('scenario_masks')
    if masks is not None and text.get('kind')!='icon-font':
        rasterizer,witnesses=masks
        mask=witnesses.get(mask_identity(content,source))
        if mask is None:raise ProtocolError('submitted glyph has no independent device mask')
        byte=scenario_ink_byte(mask,source,row['bounds'],point,dpr)
        if byte==0:return None
        minimum=glyph_ink_coverage(byte,row['color'],rasterizer,row['alpha']*row['opacity'])
    else:
        prior=priors.get(font['sha256']+':'+content)
        if prior is None:raise RunError(3,'calibration','actual glyph has no independently reconstructed SFNT prior')
        if source['glyph_id']!=prior['glyph_id']:raise ProtocolError('actual atlas glyph differs from independent SFNT cmap')
        scale=font['logical_pixel_size']/prior['units']
        baseline_x=row['bounds']['x']+(source['padding']-source['bearing_x']+source['phase']/4)/display
        baseline_y=row['bounds']['y']+(source['bearing_y']+source['padding']+source.get('phase_y',0)/4)/display
        if source.get('svg_viewport_origin') is True:
            baseline_y+=prior['ascent']*scale
        x=(point[0]-baseline_x)/scale;y=(baseline_y-point[1])/scale
        inside,distance=outline_point(prior['contours'],x,y)
        if not inside or distance*scale*dpr<=.125:return None
        # The interior disk is independently contained in the outline and pixel.
        minimum=math.pi*min(.5,max(0,distance*scale*dpr-1/1024))**2
    # A witness is used only where the caller proved this glyph is exposed.
    foreground,alpha=(row['color'],row['alpha']*row['opacity']) if upper is None else (upper,1.)
    try:unmixed=unmix_coverage(tuple(v/255 for v in observed),foreground,lower,alpha,byte_error=1/255)
    except ProtocolError:return False
    if minimum<=2*unmixed['quantization_bound']:return None
    return unmixed['coverage']+unmixed['quantization_bound']>=minimum


def _same_glyph_interface(first,second):
    if first['kind']!='glyph' or second['kind']!='glyph' or first['bounds']!=second['bounds']:return False
    a=first['glyph_source'][1]['atlas_source'];b=second['glyph_source'][1]['atlas_source']
    def identity(source):
        return (source['glyph_id'],source['font']['sha256'],source['phase'],source.get('phase_y',0),
                source.get('svg_viewport_origin',False))
    return identity(a)==identity(b)


def _glyph_witness_endpoints(layers, coverages, variable, position):
    # An unknown layer in front can change this pixel independently of the
    # glyph. Its joint contribution is checked separately below.
    if any(index > position for index in variable):
        return None
    if any(opacity!=1 for _,opacity in layers[position]['groups']) or any(coverages[position+1:]):
        # Recompose the actual group and fixed overlays at both coverage endpoints.
        return tuple(_paint_endpoints(layers,coverages,[position]))
    lower = _composite_point(layers[:position],coverages[:position])
    if _two_translucent_black_writes(layers,coverages,variable):
        lower = tuple(round(channel*255)/255 for channel in lower)
    return lower, None


def _glyph_samples_at_pixel(side,priors,point,dpr):
    from .glyph_witness import encoded_coverage,glyph_content,mask_identity,scenario_ink_byte
    pairs=[];coverages=side['coverages'].copy()
    rasterizer,masks=priors['scenario_masks']
    for position in side['variable']:
        row=side['active'][position]
        if (row['kind']!='glyph' or any(opacity!=1 for _,opacity in row['groups']) or
                row.get('formal_svg')):
            return None
        if row.get('web_glyph_mask') is not None:
            mask,x,y=row['web_glyph_mask']
            px,py=(math.floor(coordinate*dpr) for coordinate in point)
            byte=mask.at(px-x,py-y)
            if any(alternate.at(px-ax,py-ay)!=byte
                   for alternate,ax,ay in row.get('web_glyph_alternates',())):
                # The source does not identify one exact raster transfer here.
                return None
            source=row['outline_source']
            face=source['actual_font_sha256'];scalar=source['content']
        elif row.get('glyph_source') is not None:
            text,ink=row['glyph_source'];source=ink['atlas_source'];face=source['font']['sha256']
            scalar=glyph_content(text,ink)
            mask=masks.get(mask_identity(scalar,source))
            if mask is None:
                return None
            byte=scenario_ink_byte(mask,source,row['bounds'],point,dpr)
            x=round(row['bounds']['x']*dpr)+source['padding']-source['bearing_x']
            y=round(row['bounds']['y']*dpr)+source['padding']+source['bearing_y']
        else:
            return None
        coverages[position]=encoded_coverage(byte,row['color'],rasterizer)
        if byte:
            pairs.append(((face,scalar,mask,x,y,row['color']),row['alpha']*row['opacity']))
    return pairs,_composite_point(side['active'],coverages)


def _vulkan_svg_alpha_code(mask, opacity):
    def f32(value):
        return struct.unpack('<f', struct.pack('<f', value))[0]
    sampled = f32(mask * f32(1/255))
    return round(f32(f32(sampled * f32(opacity)) * 255))


def _same_isolated_tint_surface(tint, glyph):
    owner = tint.get('source', {})
    ink = glyph.get('source', {})
    receipt = owner.get('isolated_tint')
    if not isinstance(receipt, dict) or receipt.get('source') != 'Chromium LayerTree.snapshotCommandLog':
        return False
    layer_id, members = receipt.get('layer_id'), receipt.get('members')
    command = receipt.get('command')
    node = owner.get('backend_node_id')
    return (type(node) is int and isinstance(layer_id, str) and layer_id.isdigit() and
            type(command) is int and command > 0 and
            isinstance(members, list) and type(ink.get('backend_node_id')) is int and
            ink['backend_node_id'] in members and node in ink.get('ancestry', ()) and
            isinstance(receipt.get('bounds'), dict) and receipt['bounds'] == owner.get('actual', {}).get('bounds'))


def _black_glyph_over_tint_codes(sides, mask_byte=None, *, vulkan_svg=False):
    alphas=[]
    for side in sides:
        rows=side['active']
        if (not 2<=len(rows)<=3 or side['variable']!=[len(rows)-1] or
                any(coverage!=1 for coverage in side['coverages'][:-1]) or
                any(row['kind']!='fill' for row in rows[:-1]) or rows[-1]['kind']!='glyph' or
                any(opacity!=1 for row in rows for _,opacity in row['groups'])):
            return None
        tint,glyph=rows[-2:]
        if (any(row['color']!=(1,1,1) or row['alpha']*row['opacity']!=1 for row in rows[:-2]) or
                tint['color']!=(0,0,0) or glyph['color']!=(0,0,0)):
            return None
        alphas.append((tint['alpha']*tint['opacity'],glyph['alpha']*glyph['opacity']))
    if any(not 0<a<1 for a in alphas[0]) or struct.pack('<2f',*alphas[0])!=struct.pack('<2f',*alphas[1]):
        return None
    # SkPMSrcOver uses a 256 denominator for its opaque destination.
    # The native target encodes each normal source-over write as UNORM8.
    browser=target=255
    tint,ink=alphas[0]
    tint_byte=math.floor(255*tint+.5)
    browser=(browser*(256-tint_byte))>>8
    target=round(target*(1-tint))
    source_alpha=math.floor(255*ink+.5)
    native_alpha=None
    if mask_byte is not None:
        # The A8 mask and material alpha are multiplied in byte space before
        # the framebuffer blend. Vulkan SVG instead supplies shader float
        # coverage, which the UNORM8 blend converts using ties-to-even.
        source_alpha=source_alpha*(mask_byte+1)//256
        native_alpha=source_alpha
        if vulkan_svg:
            native_alpha=_vulkan_svg_alpha_code(mask_byte,ink)
    if _same_isolated_tint_surface(*sides[0]['active'][-2:]):
        # The browser writes these two black paints on a transparent N32
        # surface, then composites its premultiplied alpha over white.
        browser=255-source_alpha-(tint_byte*(256-source_alpha)//256)
    else:
        browser=(browser*(256-source_alpha))>>8
    target=(target*(255-native_alpha)+127)//255 if native_alpha is not None else round(target*(1-ink))
    return (browser,)*3,(target,)*3


def _encoded_black_glyph_over_tint(sides,observations):
    expected=_black_glyph_over_tint_codes(sides)
    return expected[1] if expected==tuple(observations) else None
    return None


def _witnessed_black_glyph_over_tint_codes(sides,samples,point,dpr,*,rasterizer=None):
    if any(len(items)!=1 for items in samples):
        return None
    (web,_),(native,_)=(items[0] for items in samples)
    if web[:2]!=native[:2] or web[3:]!=native[3:]:
        return None
    px,py=(math.floor(value*dpr) for value in point)
    web_byte,native_byte=(sample[2].at(px-sample[3],py-sample[4]) for sample in (web,native))
    if not web_byte or web_byte!=native_byte:
        return None
    if web_byte!=255:
        if rasterizer is None:
            return None
        from .glyph_witness import encoded_coverage
        web_byte=round(255*encoded_coverage(web_byte,(0,0,0),rasterizer))
    return _black_glyph_over_tint_codes(sides,web_byte if rasterizer is not None else None)


def _witnessed_black_glyph_over_tint(sides,samples,observations,point,dpr):
    expected=_witnessed_black_glyph_over_tint_codes(sides,samples,point,dpr)
    return expected[1] if expected==tuple(observations) else None


def _observed_opaque_popup_option(fill, tint, ink, x, y, dpr):
    root = fill.get('source', {})
    group = root.get('isolated_shadow_group')
    if not isinstance(group, dict) or group.get('source')!='Chromium LayerTree.snapshotCommandLog':
        return False
    proof = group.get('opaque_option_ink')
    aperture = group.get('bounds')
    white = group.get('white_fill_command')
    if (not isinstance(proof, dict) or not isinstance(aperture, dict) or set(aperture)!={'x','y','width','height'} or
            any(type(value) is not int for value in aperture.values()) or
            aperture!=root.get('actual',{}).get('bounds') or type(white) is not int or white<18 or
            proof.get('tint_command')!=white+7 or proof.get('ink_command')!=white+10 or
            not isinstance(group.get('layer_id'), str) or not group['layer_id'].isdigit()):
        return False
    option, text = tint['source'], ink['source']
    if (proof.get('option')!=option.get('backend_node_id') or proof.get('text')!=text.get('backend_node_id') or
            proof.get('option') not in text.get('ancestry',()) or root.get('backend_node_id') not in option.get('ancestry',()) or
            proof.get('option_bounds')!=option.get('actual',{}).get('bounds') or tint['groups']!=ink['groups'] or
            len(tint['groups'])!=len(fill['groups'])+1 or tint['groups'][:-1]!=fill['groups'] or
            any(opacity!=1 for _,opacity in tint['groups'])):
        return False
    clip = proof.get('text_clip')
    if (not isinstance(clip, dict) or set(clip)!={'x','y','width','height'} or
            any(type(value) is not int for value in clip.values())):
        return False
    left = (aperture['x']-fill['bounds']['x'])*dpr
    top = (aperture['y']-fill['bounds']['y'])*dpr
    return _covers_pixel(clip,x+left,y+top,dpr)


def _opaque_popup_ink_sides(sides, point, dpr):
    x,y = (math.floor(value*dpr) for value in point)
    visible = []
    for index,side in enumerate(sides):
        variable = side['variable']
        if not variable or variable[0]<2 or variable!=list(range(variable[0],len(side['active']))):
            return None
        start = variable[0]-2
        rows,coverage = side['active'][start:],side['coverages'][start:]
        if coverage[:2]!=[1,1]:
            return None
        fill,tint,*inks = rows
        if (fill['color']!=(1,)*3 or tint['kind']!='fill' or tint['color']!=(0,)*3 or
                not opaque_pixel_fill(fill,coverage[0],x,y,dpr) or not pixel_inside_fill(tint,x,y,dpr)):
            return None
        for ink in inks:
            if (fill['groups']!=tint['groups'] or tint['groups']!=ink['groups']) and (
                    index!=0 or not _observed_opaque_popup_option(fill,tint,ink,x,y,dpr)):
                return None
        visible.append(dict(active=rows,coverages=coverage,variable=list(range(2,len(rows)))))
    return visible


def _tinted_raster_ink_codes(sides,priors,point,dpr,rasterizer):
    if rasterizer is None or not priors or (priors.get('scenario_masks') or (None,))[0]!=rasterizer:
        return None
    if any(side['variable']!=[len(side['active'])-1] or len(side['active'])<2 or
           side['active'][-1]['kind']!='glyph' or side['active'][-1]['color']!=(0,0,0) for side in sides):
        return None
    tint, ink = sides[0]['active'][-2:]
    materials = struct.pack('<2f', tint['alpha'] * tint['opacity'], ink['alpha'] * ink['opacity'])
    # These material pairs have independently checked text masks and platform
    # color encodings. Other pairs stay in the calibrated color/coverage path.
    active_option = materials == struct.pack('<2f', .04, .88)
    popup_raster = (dpr,rasterizer) in ((1,'fontations-skia-a8'),(1.5,'directwrite-3x1'))
    popup = _opaque_popup_ink_sides(sides,point,dpr) if active_option and popup_raster else None
    if popup is not None:
        # The white popup fill has made this pixel opaque within the group.
        # Earlier material cannot contribute to the tint or glyph encoding.
        sides = popup
    else:
        isolated = active_option and _same_isolated_tint_surface(tint, ink)
        if not isolated and materials not in (struct.pack('<2f', .04, .25), struct.pack('<2f', .06, .88)):
            return None
        if any(len(side['active'])>3 for side in sides):
            return None
    samples=[_glyph_samples_at_pixel(side,priors,point,dpr) for side in sides]
    if any(sample is None for sample in samples):
        return None
    return _witnessed_black_glyph_over_tint_codes(
        sides,[sample[0] for sample in samples],point,dpr,rasterizer=rasterizer)


def _paired_black_glyph_alpha(sides, priors, point, dpr, *, white_backing=False, rasterizer='fontations-skia-a8'):
    from .glyph_witness import black_a8_ink, encoded_coverage

    if not priors or (priors.get('scenario_masks') or (None,))[0]!=rasterizer:
        return None
    directwrite = rasterizer=='directwrite-3x1'
    sources=[]
    x,y=(math.floor(value*dpr) for value in point)
    for side in sides:
        active=side['active']
        if not active or side['variable']!=[len(active)-1]:
            return None
        glyph=active[-1]
        if (glyph['kind']!='glyph' or glyph['color']!=(0,0,0) or
                any(opacity!=1 for _,opacity in glyph['groups'])):
            return None
        if len(active)==1:
            if not white_backing:
                return None
            # This pixel starts on the scene's verified opaque white clear.
            backdrop=(255,)*3
        else:
            fill=active[-2]
            if (side['coverages'][-2]!=1 or fill['kind']!='fill' or fill['alpha']*fill['opacity']!=1 or
                    any(opacity!=1 for _,opacity in fill['groups'])):
                return None
            backdrop=tuple(round(channel*255) for channel in fill['color'])
            if ((backdrop != (255,)*3 if white_backing else len(set(backdrop)) == 1) or
                    struct.pack('<3f',*fill['color'])!=struct.pack('<3f',*(code/255 for code in backdrop))):
                return None
            if directwrite and not opaque_pixel_fill(fill,side['coverages'][-2],x,y,dpr,rounded_core=True):
                return None
        if directwrite and any(not _covers_pixel(clip,x,y,dpr) for clip in glyph['clips']):
            return None
        result=_glyph_samples_at_pixel(side,priors,point,dpr)
        if result is None or len(result[0])!=1:
            return None
        ((face,scalar,mask,left,top,_),alpha),=result[0]
        mask_byte=mask.at(x-left,y-top)
        if not mask_byte or not 0<alpha<1:
            return None
        sources.append((backdrop,struct.pack('<f',alpha),face,scalar,mask_byte,(left,top) if directwrite else None))
    if sources[0]!=sources[1]:
        return None
    if directwrite and sides[1]['active'][-1]['source'].get('actual',{}).get('coverage_transfer')!=1:
        return None
    backdrop,opacity,_,_,mask_byte,_=sources[0]
    coverage=round(255*encoded_coverage(mask_byte,(0,0,0),rasterizer))
    return backdrop, black_a8_ink(coverage,struct.unpack('<f',opacity)[0])


def _d3d12_overlapping_glyph_mattes(sides,priors,x,y,dpr,*,backdrop=(255,255)):
    variables = [side['variable'] for side in sides]
    if len(variables[0])!=len(variables[1]) or any(
            len(indices)<2 or indices[0]==0 or indices!=list(range(indices[0],len(side['active'])))
            for side,indices in zip(sides,variables,strict=True)):
        return None
    point = ((x+.5)/dpr,(y+.5)/dpr)
    fills = [indices[0]-1 for indices in variables]
    web,native = backdrop
    for positions in zip(*variables,strict=True):
        pair = [dict(active=[side['active'][fill],side['active'][glyph]],variable=[1],
                     coverages=[side['coverages'][fill],side['coverages'][glyph]])
                for side,fill,glyph in zip(sides,fills,positions,strict=True)]
        paint = _paired_black_glyph_alpha(pair,priors,point,dpr,white_backing=True,rasterizer='directwrite-3x1')
        if paint is None:
            return None
        ink = paint[1]
        # Round each glyph write before applying the next mask.
        web = web*(256-ink)//256
        native = (native*(255-ink)+127)//255
    return web,native


def _encoded_d3d12_overlapping_tinted_ink(sides,observed,priors,x,y,dpr):
    if any(len(side['variable'])<2 for side in sides):
        return None
    point = ((x+.5)/dpr,(y+.5)/dpr)
    visible = _opaque_popup_ink_sides(sides,point,dpr)
    if visible is None:
        return None
    backgrounds = [dict(active=side['active'][:2],coverages=side['coverages'][:2]) for side in visible]
    backdrop = _d3d12_black_fill_colors(backgrounds,x,y,1)
    if backdrop is None:
        return None
    # The tint has already been encoded. Keep the actual opaque fill and
    # ordered glyph identities for the existing independent A8 witnesses.
    inks = [dict(active=[side['active'][0],*side['active'][2:]],
                 coverages=[side['coverages'][0],*side['coverages'][2:]],
                 variable=[index-1 for index in side['variable']]) for side in visible]
    values = _d3d12_overlapping_glyph_mattes(inks,priors,x,y,dpr,backdrop=backdrop[:2])
    return observed[0] if values is not None and tuple((code,)*3 for code in values)==observed else None


def _opaque_backdrop_glyph_codes(sides,priors,point,dpr,*,rasterizer='fontations-skia-a8'):
    paint = _paired_black_glyph_alpha(sides, priors, point, dpr, rasterizer=rasterizer)
    if paint is None:
        return None
    # N32 truncates a 256-denominator product, while native BGRA8 rounds
    # its UNORM product. Both use the same independently witnessed ink.
    backdrop, alpha = paint
    return (tuple(channel*(256-alpha)//256 for channel in backdrop),
            tuple((channel*(255-alpha)+127)//255 for channel in backdrop))


def _opacity_surface_owner(source,nodes):
    fact=source.get('opacity_surface')
    if not isinstance(fact,dict) or fact.get('source')!='Chromium LayerTree':
        return False
    owner,member=fact.get('owner'),fact.get('member')
    layer_ids=tuple(fact.get(name) for name in ('owner_layer','member_layer','parent_layer'))
    if (type(owner) is not int or owner!=source['backend_node_id'] or type(member) is not int or owner==member or
            any(not isinstance(value,str) or not value for value in layer_ids) or len(set(layer_ids))!=3):
        return False
    descendant=nodes.get(member)
    return bool(descendant and owner in descendant['ancestry'] and
                [group['backend_node_id'] for group in descendant['composition_group_path']
                 if group['opacity']!='1']==[owner])


def _opacity_rgb8(color, opacity, *, web, split_coverage=False):
    if web:
        alpha=math.floor(opacity*255)
        return tuple(channel*(alpha+1)//256+255-alpha for channel in color)
    if split_coverage:
        def f32(value):
            return struct.unpack('<f',struct.pack('<f',value))[0]

        def scaled(code):
            texel=f32(code*f32(1/255))
            return round(f32(f32(texel*opacity)*255))

        background=255-scaled(255)
        return tuple(min(255,scaled(channel)+background) for channel in color)
    # The native target rounds source and destination contributions separately.
    # A half-code tie can depend on shader or blend precision.
    terms=tuple(channel*opacity for channel in color)+(255*(1-opacity),)
    if any(abs(value-math.floor(value)-.5)<=2**-14 for value in terms):
        return None
    values=tuple(math.floor(value+.5) for value in terms)
    return tuple(min(255,channel+values[-1]) for channel in values[:-1])


def _opacity_fill_material(row,web_nodes=None):
    if (row['kind']!='fill' or row['alpha']!=1 or row['opacity']!=1 or len(row['groups'])!=1 or
            (web_nodes is not None and not _opacity_surface_owner(row['source'],web_nodes))):
        return None
    opacity=row['groups'][0][1]
    if not 0<opacity<1:
        return None
    color=tuple(round(channel*255) for channel in row['color'])
    if struct.pack('<3f',*row['color'])!=struct.pack('<3f',*(channel/255 for channel in color)):
        return None
    return color,struct.pack('<f',opacity)


def _opacity_palette_rgb8(color, palette):
    return tuple(palette[code][channel] for channel,code in enumerate(color))


def _opaque_fill_encoding(row,web_nodes=None,*,split_coverage=False,opacity_palettes=None):
    material=_opacity_fill_material(row,web_nodes)
    if material is None:
        return None
    color,opacity_bytes = material
    opacity = row['groups'][0][1]
    palette = opacity_palettes.get(opacity_bytes) if opacity_palettes and web_nodes is None else None
    if palette is None:
        encoded=_opacity_rgb8(color,opacity,web=web_nodes is not None,split_coverage=split_coverage)
    else:
        encoded = _opacity_palette_rgb8(color,palette)
    return (material,encoded) if encoded is not None else None


def _flat_opacity_fill(active,coverages,*,material_only=False):
    if not active or coverages[-1]!=1:
        return None
    top=active[-1]
    if any(row['groups']!=top['groups'] for row in active[:-1]):
        return None
    if material_only:
        material=_opacity_fill_material(top)
        return (material,None) if material is not None else None
    return top.get('opacity_fill_encoding')


def _opacity_fill_under_svg_guard(side, x, y, observed):
    active = side['active']
    if not active or side['variable'] != [len(active) - 1] or not active[-1].get('formal_svg'):
        return None
    support = active[-1].get('web_svg_support')
    if support is None:
        return None
    aperture, left, top = support
    if aperture.at(x - left, y - top) != 0:
        return None
    fill = _flat_opacity_fill(active[:-1], side['coverages'][:-1])
    # Web's independent edge guard still applies to ink that really appears.
    # Use the fill only when the stationary source and the captured pixel both
    # show that this guard texel is empty.
    return fill if fill and observed == fill[1] else None


def _paired_ink_coverage(web, native, x, y, rasterizer):
    if web.get('formal_svg'):
        support = web.get('web_svg_support')
        if support is None or support != native.get('native_glyph_mask'):
            return None
        mask, left, top = support
        return mask.at(x-left,y-top)
    if rasterizer not in ('fontations-skia-a8','directwrite-3x1'):
        return None
    support = web.get('web_glyph_mask')
    if (support is None or support != native.get('native_glyph_mask')
            or not web.get('outline_source') or not native.get('glyph_source')):
        return None
    web_source = web['outline_source']
    text, ink = native['glyph_source']
    native_scalar = text['content'].encode()[ink['byte_begin']:ink['byte_end']].decode()
    if (web_source['content'] != native_scalar or
            web_source['actual_font_sha256'] != ink['atlas_source']['font']['sha256']):
        return None
    mask, left, top = support
    byte = mask.at(x-left,y-top)
    if any(alternate.at(x-ax,y-ay)!=byte for alternate,ax,ay in web.get('web_glyph_alternates',())):
        return None
    from .glyph_witness import encoded_coverage
    return round(255*encoded_coverage(byte,web['color'],rasterizer))


def _white_ink_opacity_rgb8(sides, x, y, rasterizer=None, *, opacity_palettes=None):
    d3d12 = rasterizer == 'directwrite-3x1'
    for i,side in enumerate(sides):
        if (len(side['active']) < 2 or side['variable'] != [len(side['active']) - 1]
                and not (d3d12 and i==1 and side['variable']==[])):
            return None
    web, native = (side['active'][-1] for side in sides)
    if any(row['color'] != (1, 1, 1) or row['alpha'] != 1 or row['opacity'] != 1 for row in (web,native)):
        return None
    if d3d12 and web.get('formal_svg') and not web.get('verified_svg_paint_viewport'):
        return None
    coverage = _paired_ink_coverage(web,native,x,y,rasterizer)
    if not coverage:
        return None
    fills = [_flat_opacity_fill(side['active'][:-1], side['coverages'][:-1], material_only=d3d12 and i==1)
             for i,side in enumerate(sides)]
    if not all(fills) or fills[0][0] != fills[1][0]:
        return None
    groups = [side['active'][-2]['groups'] for side in sides]
    if any([group for group in row['groups'] if group[1] != 1] != fill_groups
           for row,fill_groups in zip((web,native),groups,strict=True)):
        return None
    opacity = [fill_groups[0][1] for fill_groups in groups]
    palette = opacity_palettes.get(fills[1][0][1]) if d3d12 and opacity_palettes else None
    if d3d12 and palette is None:
        return None
    color = fills[0][0][0]
    # The white mask writes once into the opaque group, before its opacity is
    # applied. Chromium consumes N32; llvmpipe resolves its UNORM8 blend first.
    web_coverage = coverage
    if d3d12 and (witness := web.get('web_svg_inline_clip_source')):
        alpha,width,height,left,top,inline_start,inline_end = witness
        col,row = x-left,y-top
        inline = min(inline_end,x+1)-max(inline_start,x)
        if 0<=col<width and 0<=row<height and 0<inline<1:
            web_coverage = alpha[row*width+col]*inline
            if math.floor(web_coverage+.5)!=coverage:
                return None
    # Chromium applies fractional inline coverage to the color contribution
    # before quantizing that channel. The native A8 mask is already rounded.
    web_group = tuple(channel + math.floor(web_coverage*(256-channel)/256) for channel in color)
    native_group = tuple(coverage + (channel*(255-coverage)+127)//255 for channel in color)
    if d3d12:
        return _opacity_rgb8(web_group,opacity[0],web=True),_opacity_palette_rgb8(native_group,palette)
    return (_opacity_rgb8(web_group,opacity[0],web=True),
            _opacity_rgb8(native_group,opacity[1],web=False,split_coverage=True))


def _encoded_d3d12_opacity_ink(sides, observed, x, y, read_palette, *, dpr):
    from .glyph_witness import black_a8_ink

    if observed[0]==observed[1]:
        return None
    glyphs,activations = [],[]
    for side in sides:
        active,coverages,variable = (side[key] for key in ('active','coverages','variable'))
        if not active or variable!=[len(active)-1]:
            return None
        glyph = active[-1]
        if (glyph['kind']!='glyph' or glyph.get('formal_svg') or glyph['color']!=(0,)*3 or
                glyph['opacity']!=1 or not 0<glyph['alpha']<=1 or
                any(not _covers_pixel(clip,x,y,dpr) for clip in glyph['clips']) or
                not _white_backdrop_prefix(active,coverages,variable,len(active)-1,x,y,dpr)):
            return None
        activation = [opacity for _,opacity in glyph['groups'] if opacity!=1]
        if len(activation)!=1 or not 0<activation[0]<1:
            return None
        glyphs.append(glyph)
        activations.append(activation[0])
    web,native = glyphs
    surface = web.get('isolated_opacity_ink')
    if (surface is None or not _covers_pixel(surface[0],x,y,dpr) or
            surface[1]!=math.floor(web['alpha']*255+.5) or
            struct.pack('<2f',web['alpha'],activations[0])!=struct.pack('<2f',native['alpha'],activations[1]) or
            native['source']['actual'].get('coverage_transfer')!=1):
        return None
    coverage = _paired_ink_coverage(web,native,x,y,'directwrite-3x1')
    if not coverage:
        return None
    # The common A8 ink is written into a transparent surface before either
    # compositor applies its group opacity over the verified white backing.
    ink = black_a8_ink(coverage,web['alpha'])
    web_code = 255-ink*(math.floor(activations[0]*255)+1)//256
    if (web_code,)*3!=observed[0]:
        return None
    palette = read_palette(struct.pack('<f',activations[1]),transparent_ink=True)
    return observed[0] if palette[255-ink]==observed[1] else None


def _quarter_opacity_black_ink(sides,x,y):
    count = len(sides[0]['active'])
    if count not in (2,3) or len(sides[1]['active'])!=count:
        return None
    for side in sides:
        if side['variable']!=[1]:
            return None
        fill,glyph = side['active'][:2]
        if (fill['color']!=(1,)*3 or not opaque_pixel_fill(fill,side['coverages'][0],x,y,1,rounded_core=True) or
                glyph['kind']!='glyph' or glyph.get('formal_svg') or glyph['color']!=(0,)*3 or
                struct.pack('<f',glyph['alpha'])!=struct.pack('<f',.88) or glyph['opacity']!=1 or
                [opacity for _,opacity in glyph['groups'] if opacity!=1]!=[.25]):
            return None
    web,native = (side['active'][1] for side in sides)
    if native['source']['actual'].get('coverage_transfer') != 2:
        return None
    coverage = _paired_ink_coverage(web,native,x,y,'fontations-skia-a8')
    if not coverage:
        return None
    # The black A8 glyph writes integer ink into both transparent groups.
    # Their subsequent opacity writes use the platform's encoding.
    ink = 224*(coverage+1)//256
    web_ink = native_ink = ink
    if count==3:
        web_caret,native_caret = (side['active'][2] for side in sides)
        if (web_caret['kind']!='caret' or native_caret['kind']!='caret' or
                web_caret['bounds']!=native_caret['bounds'] or web_caret['bounds']['width']!=1 or
                web_caret['alpha']!=224/255 or struct.pack('<f',native_caret['alpha'])!=struct.pack('<f',.88)):
            return None
        for caret,glyph in ((web_caret,web),(native_caret,native)):
            if (caret['color']!=(0,)*3 or caret['opacity']!=1 or
                    caret['groups']!=glyph['groups'] or not caret.get('caret_paint_bounds') or
                    not _covers_pixel(caret['bounds'],x,y) or any(
                        not _covers_pixel(clip,x,y) for row in (caret,glyph) for clip in row['clips'])):
                return None
        web_ink = 224+ink*32//256
        native_ink = 224+(ink*31+127)//255
    web_alpha = web_ink//4
    native_alpha = _vulkan_svg_alpha_code(native_ink,.25)
    return (255-web_alpha,)*3,(255-native_alpha,)*3


def _encoded_shadow_over_quarter_opacity_ink(sides,observed,x,y):
    if observed[0]==observed[1] or (bound:=_shadow_backdrop_sources(sides,x,y)) is None:
        return None
    prefixes,encode = bound
    for side,prefix in zip(sides,prefixes,strict=True):
        prefix['variable'] = [position for position in side['variable'] if position<len(prefix['active'])]
    backdrop = _quarter_opacity_black_ink(prefixes,x,y)
    if backdrop is not None and encode(backdrop)==observed:
        return observed[0]
    return None


def _placeholder_caret_rgb8(sides, x, y, *, dpr=1):
    web, native = (side['active'] for side in sides)
    if (tuple(row['kind'] for row in web)!=('fill','caret','glyph') or
            tuple(row['kind'] for row in native)!=('fill','glyph','caret')):
        return None
    web_fill, web_caret, web_glyph = web
    native_fill, native_glyph, native_caret = native
    rasterizer, transfer = ('directwrite-3x1',1) if dpr==1.5 else ('fontations-skia-a8',2)
    bounds = web_caret['bounds']
    alpha = math.floor(web_caret['alpha']*255+.5)
    if (dpr not in (1,1.5) or bounds!=native_caret['bounds'] or
            not 0<alpha<255 or math.floor(native_caret['alpha']*255+.5)!=alpha or
            not 0<web_glyph['alpha']<1 or struct.pack('<f',web_glyph['alpha'])!=struct.pack('<f',native_glyph['alpha']) or
            native_glyph['source']['actual'].get('coverage_transfer')!=transfer):
        return None
    left, right = bounds['x']*dpr, (bounds['x']+bounds['width'])*dpr
    covered = min(x+1,right)-max(x,left)
    caret_ink = alpha*covered
    if (y<bounds['y']*dpr or y+1>(bounds['y']+bounds['height'])*dpr or
            covered not in ((.5,1) if dpr==1.5 else (1,)) or caret_ink!=int(caret_ink)):
        return None
    for side, fill, caret, glyph in ((sides[0], web_fill, web_caret, web_glyph),
                                     (sides[1], native_fill, native_caret, native_glyph)):
        if (fill['color']!=(1,)*3 or not opaque_pixel_fill(fill,side['coverages'][0],x,y,dpr,rounded_core=True) or
                glyph.get('formal_svg') or not caret.get('caret_paint_bounds') or any(
                    row['color']!=(0,)*3 or row['opacity']!=1 or any(opacity!=1 for _,opacity in row['groups']) or
                    any(not _covers_pixel(clip,x,y,dpr) for clip in row['clips']) for row in (caret,glyph))):
            return None
    coverage = _paired_ink_coverage(web_glyph,native_glyph,x,y,rasterizer)
    if not coverage:
        return None
    from .glyph_witness import black_a8_ink

    # Each backend writes the same black inks in its observed order.
    ink = black_a8_ink(coverage,web_glyph['alpha'])
    web = (255-int(caret_ink))*(256-ink)//256
    native_transmission = _black_transmission_rgb8(native_caret['alpha'],covered*255)
    native = (native_transmission*(255-ink)+127)//255
    return (web,)*3,(native,)*3


def _witnessed_glyph_rounding(sides,basis,observations,priors,point,dpr):
    """Resolve RGB8 rounding only where both captured glyph sources agree."""
    if basis.get('rank')!=1 or not priors or not priors.get('scenario_masks'):
        return None
    samples=[_glyph_samples_at_pixel(side,priors,point,dpr) for side in sides]
    if any(sample is None for sample in samples):
        return None
    (web,web_rgb),(native,native_rgb)=samples
    if not web or len(web)!=len(native) or len({key[-1] for key,_ in web})!=1:
        return None
    if (exact:=_witnessed_black_glyph_over_tint(sides,(web,native),observations,point,dpr)) is not None:
        return exact
    # CSS color numbers arrive as JSON doubles. The submitted native material
    # stores the same channels as float32, so compare that exact representation.
    if any(a[:-1]!=b[:-1] or struct.pack('<3f',*a[-1])!=struct.pack('<3f',*b[-1]) or abs(x-y)>1e-6
           for (a,x),(b,y) in zip(web,native,strict=True)):
        return None
    if any(abs(a-b)>1e-6 for a,b in zip(web_rgb,native_rgb,strict=True)):
        return None
    # Each glyph's quantized coverage and its RGB8 blend can contribute half
    # a code each. Source-over cannot amplify preceding rounding error.
    radius=sum((1+alpha)*.5 for _,alpha in web)
    if any(abs(actual-ideal*255)>radius+1e-9 for colors,rgb in zip(observations,(web_rgb,native_rgb),strict=True)
           for actual,ideal in zip(colors,rgb,strict=True)):
        return None
    return tuple(round(value*255) for value in web_rgb)


def _possibly_solid_glyph_ink(sides, x, y):
    """Use the same full-coverage ink core as the independent controls."""
    if any(len(side['variable']) != 1 for side in sides):
        return True
    web, native = (side['active'][side['variable'][0]] for side in sides)
    web_mask = web.get('web_glyph_mask')
    native_mask = native.get('native_glyph_mask')
    if web_mask is None or native_mask is None:
        return True
    mask, left, top = native_mask
    if mask.at(x-left, y-top) != 255:
        return False
    # Retain the color check if an independently admitted Web phase can be solid.
    return any(mask.at(x-left, y-top) == 255
               for mask, left, top in (web_mask, *web.get('web_glyph_alternates', ())))


def _quarter_svg_coverage(sides,masks,point,dpr,placements,*,tinted_framebuffer=False):
    from .formal_icon_source import single_path_for_glyph
    from .glyph_witness import quarter_icon_key,scenario_origin

    if (not masks or any(len(side['variable'])!=1 or
            side['variable'][0]!=len(side['active'])-1 for side in sides)):
        return None
    web,native=(side['active'][-1] for side in sides)
    if (not web.get('formal_svg') or not native.get('glyph_source') or
            any(row['color']!=(0,0,0) or row['alpha']*row['opacity']!=.25 or
                any(opacity!=1 for _,opacity in row['groups']) for row in (web,native))):
        return None
    text,ink=native['glyph_source']
    if text.get('kind')!='icon-font':
        return None
    key=web['identity'],native['identity']
    if key not in placements:
        source=ink['atlas_source'];glyph=source['glyph_id']
        mask=masks.get(quarter_icon_key(ink))
        attrs=web['source']['actual']['attributes'];style=web['source']['style']
        path=(re.sub(r'\s+','',attrs.get('d') or ''),style.get('fill-rule','nonzero'))
        viewport=web.get('svg_viewport')
        if viewport:
            signature=(*path,web['svg_view_box'])
        else:
            signature=path
        placements[key]=None
        if (mask and (viewport or not tinted_framebuffer) and
                attrs.get('transform') in (None,'') and style.get('transform','none')=='none' and
                signature==single_path_for_glyph(glyph,include_view_box=bool(viewport))):
            try:
                x,y=scenario_origin(mask,source,native['bounds'],dpr)
            except ProtocolError:
                pass
            else:
                region=tuple((viewport or web['bounds'])[name]*dpr for name in ('x','y','width','height'))
                if region==(x,y,mask.width,mask.height):
                    placements[key]=(mask,x,y)
    placement=placements[key]
    if placement is None:
        return None
    mask,x,y=placement
    return mask.at(math.floor(point[0]*dpr)-x,math.floor(point[1]*dpr)-y)


def _witnessed_svg_rounding(sides,observed,masks,point,dpr,placements,*,tinted_framebuffer=False):
    from .glyph_witness import verified_quarter_icon_tie

    if observed[0]==observed[1]:
        return None
    coverage=_quarter_svg_coverage(sides,masks,point,dpr,placements,tinted_framebuffer=tinted_framebuffer)
    if coverage is None:
        return None
    if tinted_framebuffer:
        return _encoded_black_glyph_over_tint(sides,observed) if coverage==255 else None
    if any(_composite_point(side['active'][:-1],side['coverages'][:-1])!=(1,1,1)
                                for side in sides):
        return None
    return verified_quarter_icon_tie(coverage,observed)


def _tinted_svg_ink_codes(sides,masks,point,dpr,placements,*,vulkan_svg=False):
    coverage=_quarter_svg_coverage(sides,masks,point,dpr,placements,tinted_framebuffer=True)
    return _black_glyph_over_tint_codes(sides,coverage,vulkan_svg=vulkan_svg) if coverage else None


def _paired_svg_coverage(web, native, x, y):
    browser_shape = web.get('web_svg_outline')
    native_shape = native.get('native_glyph_mask')
    if (not browser_shape or not native_shape or web.get('web_svg_support') is not native_shape or
            browser_shape[1:] != native_shape[1:] or any(row['color'] != (0, 0, 0) or row['groups']
                                                       for row in (web, native))):
        return None
    web_alpha, native_alpha = (row['alpha'] * row['opacity'] for row in (web, native))
    if not 0 < web_alpha < 1 or struct.pack('<f', web_alpha) != struct.pack('<f', native_alpha):
        return None
    coverage = browser_shape[0].at(x-browser_shape[1], y-browser_shape[2])
    if not coverage or native_shape[0].at(x-native_shape[1], y-native_shape[2]) != coverage:
        return None
    return coverage


def _opaque_white_svg_backing(sides):
    for side in sides:
        rows = side['active']
        if len(rows) < 2 or side['variable'] != [len(rows)-1]:
            return False
        # An opaque last fill hides any earlier shadow or underlay.
        backing = rows[-2]
        if (side['coverages'][-2] != 1 or backing['kind'] != 'fill' or backing['color'] != (1, 1, 1) or
                backing['alpha'] * backing['opacity'] != 1 or backing['groups']):
            return False
    return True


def _white_backing_svg_codes(sides, x, y):
    from .glyph_witness import black_a8_ink

    if not _opaque_white_svg_backing(sides):
        return None
    web, native = (side['active'][-1] for side in sides)
    coverage = _paired_svg_coverage(web, native, x, y)
    if coverage is None:
        return None
    web_alpha, native_alpha = (row['alpha'] * row['opacity'] for row in (web, native))
    browser_source = black_a8_ink(coverage, web_alpha)
    return (255-browser_source,)*3, (255-_vulkan_svg_alpha_code(coverage,native_alpha),)*3


def _svg_before_shadow(shadow, web, backing, x, y, dpr):
    members = shadow.get('d3d12_shadow_svg_prefix', {})
    member = members.get(web['source']['backend_node_id'])
    if member is None:
        return False
    owner, alpha, viewport = member
    return (owner == backing['source']['backend_node_id'] and alpha == math.floor(web['alpha']*255+.5)
            and _covers_pixel(viewport,x,y,dpr))


def _d3d12_svg_shadow_mattes(sides, shadow, x, y, dpr, read_palette, *, clear_prefix, inline_controls=None):
    from .glyph_witness import black_a8_ink

    if read_palette is None or not (clear_prefix or shadow.get('d3d12_shadow_svg_prefix')):
        return None
    if not _opaque_white_svg_backing(sides) or any(
            not opaque_pixel_fill(side['active'][-2], side['coverages'][-2], x, y, dpr, rounded_core=True)
            for side in sides):
        if not clear_prefix and inline_controls and _blank_svg_on_white(sides,x,y,dpr):
            backing, svg = sides[0]['active'][-2:]
            # A transparent texel leaves no active native glyph row. Keep its
            # paired source for the independent Chromium control lookup.
            bound = svg.get('bound_native_svg')
            if (bound is not None and _svg_before_shadow(shadow,svg,backing,x,y,dpr) and
                    _inline_svg_sample(svg,bound,inline_controls,x,y)==(255,0)):
                return 255,255
        return None
    web, native = (side['active'][-1] for side in sides)
    if not web.get('formal_svg') or any(row['opacity'] != 1 or
            any(not _covers_pixel(clip, x, y, dpr) for clip in row['clips']) for row in (web, native)):
        return None
    coverage = _paired_svg_coverage(web, native, x, y)
    if coverage is None:
        return None
    if not clear_prefix and not _svg_before_shadow(shadow,web,sides[0]['active'][-2],x,y,dpr):
        return None
    return 255 - black_a8_ink(coverage, web['alpha']), read_palette(native['alpha'])[coverage]


def _read_inline_svg_control(row, image_module):
    from .formal_icon_source import stationary_svg_glyph

    if (not isinstance(row, dict) or row.get('source') != 'independent Chromium inline SVG' or
            not isinstance(label := row.get('label'), str) or not re.fullmatch('[a-z0-9-]{1,64}', label) or
            not isinstance(path := row.get('path'), str) or not 0 < len(path) <= 4096 or
            not isinstance(view_box := row.get('view_box'), str) or not 0 < len(view_box) <= 64 or
            (fill_rule := row.get('fill_rule')) not in ('nonzero', 'evenodd') or
            type(size := row.get('size')) is not int or not 0 < size * 1.5 <= 128 or
            type(opacity := row.get('opacity')) not in (int, float) or not 0 < opacity < 1 or
            type(isolated := row.get('isolated',False)) is not bool or
            not isinstance(offset := row.get('offset'), list) or len(offset) != 2 or
            any(type(value) not in (int, float) or not 0 <= value < 2 or value * 6 != round(value * 6) for value in offset) or
            not isinstance(encoded := row.get('png'), str) or not 0 < len(encoded) <= 43692):
        raise ProtocolError('invalid independent inline SVG source')
    signature = (re.sub(r'\s+', '', path), fill_rule, view_box)
    glyph = stationary_svg_glyph(label, signature)
    if glyph is None:
        return None
    width, height = (3 * math.ceil((size + value) / 2) for value in offset)
    try:
        png = base64.b64decode(encoded, validate=True)
        if len(png)>32768 or hashlib.sha256(png).hexdigest()!=row.get('sha256'):
            raise ValueError('inline SVG digest differs')
        with image_module.open(io.BytesIO(png)) as picture:
            if picture.format!='PNG' or picture.mode!='RGB' or picture.size!=(width,height):
                raise ValueError('inline SVG aperture differs')
            colors = picture.tobytes()
    except (OSError, ValueError) as error:
        raise ProtocolError('malformed inline SVG control PNG') from error
    if all(c==255 for c in colors) or colors[::3]!=colors[1::3] or colors[::3]!=colors[2::3]:
        raise ProtocolError('independent inline SVG lacks black ink')
    phase = tuple(round(value * 6) % 4 for value in offset)
    aperture_origin = tuple(math.floor(value * 1.5) for value in offset)
    key = glyph, size * 1.5, phase, struct.pack('<f', opacity)
    if isolated:
        key = (*key,True)
    return key, (colors[::3], width, height, aperture_origin)


def _inline_svg_sample(web, native, controls, x, y):
    if not controls:
        return None
    shape = native.get('native_glyph_mask')
    node = web.get('source',{})
    surface = node.get('isolated_svg_surface')
    if (not shape or not web.get('formal_svg') or web.get('web_svg_support') is not shape or
            any(row['kind']!='glyph' or row['color']!=(0,)*3 or row['opacity']!=1 or
                row['groups'] and (surface is None or any(opacity!=1 for _,opacity in row['groups'])) or
                any(not _covers_pixel(clip,x,y,1.5) for clip in row.get('clips',())) for row in (web,native))):
        return None
    alpha_key = struct.pack('<f', native['alpha'])
    if alpha_key != struct.pack('<f', web['alpha']):
        return None
    _, ink = native['glyph_source']
    source = ink['atlas_source']
    em = source['font']['logical_pixel_size'] * source['display_scale']
    phase = source['phase'], source['phase_y']
    key = source['glyph_id'],em,phase,alpha_key
    if surface is not None:
        if (not isinstance(surface,dict) or surface.get('source')!='Chromium LayerTree.snapshotCommandLog' or
                not isinstance(layer_id:=surface.get('layer_id'),str) or not layer_id.isdigit() or
                type(surface.get('owner')) is not int or surface['owner'] not in node.get('ancestry',()) or
                type(surface.get('command')) is not int or surface['command']<=0 or
                surface.get('alpha')!=math.floor(web['alpha']*255+.5) or
                not surface.get('viewport') or surface['viewport']!=node.get('actual',{}).get('bounds')):
            return None
        key = (*key,True)
    entry = controls.get(key)
    if entry is None or source.get('svg_layout_snap') is not False:
        return None
    mask, left, top = shape
    dx, dy = x-left, y-top
    shading, width, height, (shift_x, shift_y) = entry
    if (not 0 <= dx < mask.width or not 0 <= dy < mask.height or
            dx + shift_x >= width or dy + shift_y >= height):
        return None
    return shading[(dy + shift_y)*width + dx + shift_x], mask.at(dx,dy)


def _inline_svg_codes(sides, controls, read_palette, x, y):
    if read_palette is None or not _opaque_white_svg_backing(sides):
        return None
    web, native = (side['active'][-1] for side in sides)
    sample = _inline_svg_sample(web,native,controls,x,y)
    if sample is None:
        return None
    web_value, coverage = sample
    native_value = read_palette(native['alpha'])[coverage]
    return (web_value,)*3,(native_value,)*3


def _chip_backing_svg_codes(sides, x, y, *, d3d12_palette=None):
    if any(len(side['active']) != 3 or side['variable'] != [2] for side in sides):
        return None
    _, tint, web = sides[0]['active']
    if (not web.get('web_svg_outline') or
            struct.pack('<2f', tint['alpha'] * tint['opacity'], web['alpha'] * web['opacity']) !=
                struct.pack('<2f', .06, .45) or
            _same_isolated_tint_surface(tint, web)):
        return None
    coverage = _paired_svg_coverage(web, sides[1]['active'][-1], x, y)
    if coverage is None:
        return None
    codes = _black_glyph_over_tint_codes(sides, coverage, vulkan_svg=d3d12_palette is None)
    if codes is not None and d3d12_palette is not None:
        return codes[0], (d3d12_palette[coverage],)*3
    return codes


def _witnessed_shadowed_ink(prefixes, encode, expected, observed):
    if expected != observed:
        return None
    white = (255,)*3
    bare_shadow = encode((white, white))
    exposed = all(pixel != empty for pixel, empty in zip(observed, bare_shadow, strict=True))
    return observed[0], prefixes[1]['active'][-1]['identity'] if exposed else None


def _encoded_shadow_over_root_glyph(sides, observed, x, y):
    if any(len(side['active']) < 2 or side['variable'][:1] != [0] for side in sides):
        return None
    glyphs = [side['active'][0] for side in sides]
    if any(glyph['kind'] != 'glyph' or glyph.get('formal_svg') or glyph['groups'] or
           glyph['color'] != (0,)*3 or glyph['opacity'] != 1 or
           struct.pack('<f', glyph['alpha']) != struct.pack('<f', .88) or
           any(not _covers_pixel(clip, x, y) for clip in glyph['clips']) for glyph in glyphs):
        return None
    bound = _shadow_backdrop_sources(sides, x, y)
    if bound is None:
        return None
    prefixes, encode = bound
    if any(len(prefix['active']) != 1 for prefix in prefixes):
        return None
    web, native = glyphs
    if native['source']['actual'].get('coverage_transfer') != 2:
        return None
    coverage = _paired_ink_coverage(web, native, x, y, 'fontations-skia-a8')
    if not coverage:
        return None
    # The Fontations gamma-transfer path writes the same integer black ink as
    # Chromium. The calibrated white canvas supplies the backing on both sides.
    ink = 224*(coverage+1)//256
    expected = encode(((255-ink,)*3,)*2)
    return _witnessed_shadowed_ink(prefixes, encode, expected, observed)


def _blank_svg_on_white(sides, x, y, dpr):
    web, native = sides
    if (len(web['active'])<2 or web['variable']!=[len(web['active'])-1] or
            not native['active'] or native['variable']):
        return False
    path = web['active'][-1]
    outline,support = path.get('web_svg_outline'),path.get('web_svg_support')
    if (outline is None or support is None or outline[1:]!=support[1:] or
            any(not _covers_pixel(clip,x,y,dpr) for clip in path['clips']) or
            any(mask.at(x-left,y-top) for mask,left,top in (outline,support))):
        return False
    return all(side['active'][index]['color']==(1,)*3 and opaque_pixel_fill(
        side['active'][index],side['coverages'][index],x,y,dpr,rounded_core=True)
               for side,index in ((web,-2),(native,-1)))


def _encoded_shadow_over_svg(sides, observed, x, y):
    rows = sides[0]['active']
    if not rows or not rows[-1].get('bound_shadow_pair') or not any(row.get('web_svg_outline') for row in rows):
        return None
    bound = _shadow_backdrop_sources(sides, x, y)
    if bound is None:
        return None
    prefixes, encode = bound
    for side, prefix in zip(sides, prefixes, strict=True):
        count = len(prefix['active'])
        prefix['coverages'] = side['coverages'][:count]
        prefix['variable'] = [index for index in side['variable'] if index < count]
    ink = _white_backing_svg_codes(prefixes, x, y)
    if ink is not None:
        return _witnessed_shadowed_ink(prefixes, encode, encode(ink), observed)

    if not _blank_svg_on_white(prefixes,x,y,1):
        return None
    # The browser's conservative vector guard can extend into a jointly
    # clear mask pixel. The whole shadow over white must still replay exactly.
    white = (255,)*3
    return _witnessed_shadowed_ink(prefixes,encode,encode((white,white)),observed)


@lru_cache(maxsize=12)
def _shadowed_text_gray_planes(width, height, ink_rgb, shadowed_rgb):
    extent = width*height*3
    planes = []
    for text in (ink_rgb,shadowed_rgb):
        if not isinstance(text,str) or len(text)!=4*((extent+2)//3):
            raise ProtocolError('Chromium shadowed text replay differs from its aperture')
        try:
            rgb = base64.b64decode(text,validate=True)
        except ValueError as error:
            raise ProtocolError('invalid Chromium shadowed text replay') from error
        gray = rgb[::3]
        if len(rgb)!=extent or gray!=rgb[1::3] or gray!=rgb[2::3]:
            raise ProtocolError('Chromium black text replay has unexpected color')
        planes.append(gray)
    if any(after>before for before,after in zip(*planes,strict=True)):
        raise ProtocolError('Chromium black shadow replay brightened its underlying text')
    return tuple(planes)


def _encoded_shadow_over_leading_text(sides, observed, x, y, priors):
    if not sides[0]['active']:
        return None
    shadow = sides[0]['active'][-1]
    fact = shadow['source'].get('isolated_shadow_group')
    if not isinstance(fact, dict):
        return None
    separate = fact.get('clip_command') == 4
    opaque = 'opaque_leading_text' in fact
    receipt = fact.get('opaque_leading_text' if opaque else 'separate_text' if separate else 'leading_text')
    if not isinstance(receipt, dict):
        return None
    replayed = opaque or not separate and 'body_command' in receipt
    if opaque:
        command, clip_command = receipt.get('command'),fact.get('clip_command')
        if (any(type(value) is not int for value in (command,clip_command)) or command<9 or
                command+3!=clip_command):
            return None
    elif separate:
        layer, parent = receipt.get('layer_id'), receipt.get('parent_layer_id')
        order = receipt.get('paint_order')
        command = receipt.get('command')
        if (not isinstance(layer, str) or not layer.isdigit() or layer == fact.get('layer_id') or
                not isinstance(parent, str) or not parent.isdigit() or parent != fact.get('parent_layer_id') or
                not isinstance(order, list) or len(order)!=2 or any(type(value) is not int for value in order) or
                not 0<=order[0]<order[1] or type(command) is not int or command<5):
            return None
    elif fact.get('clip_command')!=8 or receipt.get('command')!=5:
        return None
    if replayed:
        white_fill = fact.get('white_fill_command')
        if (fact.get('source')!='Chromium LayerTree.snapshotCommandLog' or
                not isinstance(fact.get('layer_id'),str) or not fact['layer_id'].isdigit() or
                type(white_fill) is not int or white_fill<=fact['clip_command'] or
                receipt.get('body_command')!=white_fill-1):
            return None
    bound = _shadow_backdrop_sources(sides, x, y)
    if bound is None:
        return None
    prefixes, encode = bound
    web = prefixes[0]['active'][-1]
    if web['kind'] != 'glyph' or web['alpha'] * web['opacity'] != (.88 if opaque else .25):
        return None
    source = web['source']
    actual = source.get('actual', {})
    text = actual.get('text') or {}
    glyphs = text.get('semantic_groups', ())
    content = text.get('content')
    baseline = receipt.get('baseline')
    if (source.get('backend_node_id') != receipt.get('node') or
            (clip := receipt.get('bounds')) != actual.get('bounds') or not clip or
            type(baseline) is not int or not glyphs or not isinstance(content, str)):
        return None
    payload = content.encode('utf-8')
    has_ink = False
    for glyph in glyphs:
        ink = glyph.get('inline_ink')
        if isinstance(ink, dict) and ink.get('baseline') == baseline:
            has_ink = True
            continue
        begin, end = glyph.get('byte_begin'), glyph.get('byte_end')
        if ('inline_ink' not in glyph or ink is not None or type(begin) is not int or type(end) is not int or
                not 0 <= begin < len(payload) or end != begin+1 or payload[begin] != 0x20):
            return None
    if not has_ink:
        return None
    origin_x = fact['bounds']['x'] - shadow['bounds']['x']
    origin_y = fact['bounds']['y'] - shadow['bounds']['y']
    if not _covers_pixel(clip, x+origin_x, y+origin_y):
        return None
    for side, prefix in zip(sides, prefixes, strict=True):
        count = len(prefix['active'])
        prefix['coverages'] = side['coverages'][:count]
        prefix['variable'] = [index for index in side['variable'] if index < count]
    paint = _paired_black_glyph_alpha(prefixes, priors, (x+.5, y+.5), 1, white_backing=True)
    if paint is None:
        return None
    _, ink = paint
    if replayed:
        backdrop, _ = prefixes[0]['active'][-2:]
        trigger = receipt.get('trigger')
        width,height = clip.get('width'),clip.get('height')
        if opaque and (type(trigger) is not int or trigger not in source.get('ancestry',()) or
                       trigger!=backdrop['source'].get('backend_node_id')):
            return None
        if not opaque and any(not opaque_pixel_fill(prefix['active'][-2],prefix['coverages'][-2],x,y,1,
                                                   rounded_core=True) for prefix in prefixes):
            return None
        backdrop_byte = b'\xff' if opaque else b'\x00'
        if (any(type(clip.get(field)) is not int for field in ('x','y','width','height')) or
                not 0<width<=512 or not 0<height<=40 or
                receipt.get('backdrop_sha256')!=hashlib.sha256(backdrop_byte*(4*width*height)).hexdigest()):
            return None
        before,after = _shadowed_text_gray_planes(width,height,receipt.get('ink_rgb'),receipt.get('shadowed_rgb'))
        dx,dy = x+origin_x-clip['x'],y+origin_y-clip['y']
        if dx!=round(dx) or dy!=round(dy):
            return None
        index = round(dy)*width+round(dx)
        if before[index]!=255-ink:
            return None
        _,native = encode(((255,)*3,(255-ink,)*3))
        return _witnessed_shadowed_ink(prefixes,encode,((after[index],)*3,native),observed)
    if separate:
        backing = (255-ink,)*3
        return _witnessed_shadowed_ink(prefixes, encode, encode((backing,backing)), observed)
    shadow_alpha = _shadow_alpha_at(shadow['bound_shadow_pair'][2], x, y)
    # Chromium's transparent layer draws the text before its shadow group
    # and then flattens onto white. Native draws the same ink onto white
    # before the ordered UNORM8 shadow writes.
    web_code = 255 - shadow_alpha - ink*(256-shadow_alpha)//256
    _, native_codes = encode(((255,)*3, (255-ink,)*3))
    return _witnessed_shadowed_ink(prefixes, encode, ((web_code,)*3, native_codes), observed)


def _observed_svg_viewport(row, nodes):
    path = row['source']
    ancestry = path.get('ancestry', ())
    if len(ancestry) < 4 or row['svg_view_box'] != '0 0 1024 1024':
        return None
    svg, member = (nodes.get(index, {}) for index in ancestry[1:3])
    attrs = member.get('actual', {}).get('attributes', {})
    if attrs.get('role') != 'img' or attrs.get('aria-label') != 'loading':
        return None
    dom = svg.get('actual', {}).get('bounds')
    owners = [surface for index in ancestry[3:]
              if isinstance(surface := nodes.get(index, {}).get('opacity_surface'), dict) and
              surface.get('member') == ancestry[2] and surface.get('owner') == index]
    if not dom or len(owners) != 1:
        return None
    surface = owners[0]
    paint = surface.get('svg_paint')
    if not isinstance(paint, dict) or not isinstance(viewport := paint.get('viewport'), dict):
        return None
    if (surface.get('source') != 'Chromium LayerTree' or not surface.get('extent') or
            paint.get('source') != 'Chromium LayerTree.snapshotCommandLog' or
            paint.get('path') != ancestry[0] or paint.get('layer_id') != surface.get('member_layer') or
            not isinstance(paint.get('layer_id'), str) or not paint['layer_id'].isdigit() or
            type(paint.get('command')) is not int or paint['command'] not in (7,8) or paint.get('bounds') != dom or
            set(viewport) != {'x','y','width','height'} or any(type(value) is not int for value in viewport.values()) or
            any(viewport[key] != dom[key] for key in ('width','height')) or
            any(abs(viewport[key]-dom[key]) > .5 for key in ('x','y'))):
        return None
    # The snapped draw viewport places the mask only. The actual CSS bounds
    # still drive layout, clipping, formal path checks and semantic geometry.
    layout = row['svg_viewport']
    return (dict(layout, x=layout['x']+viewport['x']-dom['x'], y=layout['y']+viewport['y']-dom['y']),
            paint.get('inline_clip_source'))


def _web_svg_inline_clip_source(physical, receipt):
    x,y,w,h = physical
    left,top = math.floor(x),math.floor(y)
    width,height = math.ceil(x-left+w),math.ceil(y-top+h)
    if (not isinstance(receipt,dict) or receipt.get('source')!='Chromium Canvas Path2D' or
            x-left!=.5 or receipt.get('phase_x')!=x-left or receipt.get('phase_y')!=y-top or
            (receipt.get('width'),receipt.get('height'))!=(width,height) or not 0<min(width,height)<=max(width,height)<=128 or
            not isinstance(alpha:=receipt.get('alpha'),list) or len(alpha)!=width*height or
            any(type(value) is not int or not 0<=value<=255 for value in alpha)):
        raise ProtocolError('stationary SVG viewport raster does not bind its observed phase and extent')
    return bytes(alpha),width,height,left,top,x,x+w


def _bind_stationary_svg_support(web_layers, native_layers, nodes, dpr):
    from .formal_icon_source import single_path_for_glyph

    candidates = {}
    for row in native_layers:
        if row['kind'] != 'glyph' or (mask := row.get('native_glyph_mask')) is None:
            continue
        text, ink = row['glyph_source']
        if text.get('kind') != 'icon-font':
            continue
        source = ink['atlas_source']
        signature = single_path_for_glyph(source['glyph_id'], include_view_box=True)
        if signature is None:
            continue
        _, x, y = mask
        em = source['font']['logical_pixel_size'] * dpr
        viewport = (x + source['phase'] / 4, y + source['phase_y'] / 4, em, em)
        candidates[signature, viewport] = row
    for row in web_layers:
        if not row.get('formal_svg') or not (viewport := row.get('svg_viewport')):
            continue
        source = row['source']
        attrs = source['actual']['attributes']
        ancestry = (nodes[ancestor]['style'] for ancestor in source.get('ancestry', ()) if ancestor in nodes)
        if attrs.get('transform') not in (None, '') or any(
            style.get('transform', 'none') not in ('none', 'matrix(1, 0, 0, 1, 0, 0)')
            or style.get('filter', 'none') != 'none' for style in ancestry
        ):
            continue
        signature = (re.sub(r'\s+', '', attrs.get('d') or ''), source['style'].get('fill-rule', 'nonzero'),
                     row['svg_view_box'])
        draw = _observed_svg_viewport(row, nodes) if dpr==1.5 else None
        if draw is not None:
            viewport, inline_clip_source = draw
        physical = tuple(viewport[name] * dpr for name in ('x', 'y', 'width', 'height'))
        if (native := candidates.get((signature, physical))) is not None:
            row['web_svg_support'] = native['native_glyph_mask']
            row['bound_native_svg'] = native
            if draw is not None:
                row['verified_svg_paint_viewport'] = True
                if inline_clip_source is not None:
                    row['web_svg_inline_clip_source'] = _web_svg_inline_clip_source(physical,inline_clip_source)


def _web_shaped_layers(rows, plans):
    from .regions import _combine_text_groups

    if not plans:
        return rows
    by_source = {}
    for index, row in enumerate(rows):
        source = id(row['source'])
        if row['kind'] == 'glyph' and not row.get('formal_svg') and source in plans:
            by_source.setdefault(source, []).append((index, row))
    replacements = {}
    for source, source_rows in by_source.items():
        for begin, end, sha, glyphs in plans[source]:
            members = [(index, row) for index, row in source_rows
                       if begin <= row['text_group']['byte_begin'] < row['text_group']['byte_end'] <= end]
            if not members:
                continue
            logical = sorted((row for _, row in members), key=lambda row: row['text_group']['byte_begin'])
            first, last = logical[0], logical[-1]
            if (first['text_group']['byte_begin'] != begin or last['text_group']['byte_end'] != end or
                    any(a['text_group']['byte_end'] != b['text_group']['byte_begin']
                        for a, b in zip(logical, logical[1:]))):
                raise RunError(3, 'calibration', 'actual Chromium glyph does not cover its complete shaped span')
            if (any(not row.get('outline_origin') for row in logical) or
                    any(row[field] != first[field] for row in logical
                        for field in ('groups', 'clips', 'opacity')) or
                    len({row['outline_origin'][1] for row in logical}) != 1):
                raise RunError(3, 'calibration', 'shaped Web glyph needs its actual baseline and contiguous paint')
            for index, _ in members:
                replacements[index] = ()
            group = _combine_text_groups([dict(row['text_group'], content=row['content']) for row in logical], 'web')
            span = dict(
                first, content=group['content'], text_group=dict(first['text_group'], **group),
                bounds=reduce(union, (row['bounds'] for row in logical)))
            x = min(row['outline_origin'][0] for row in logical)
            baseline = first['outline_origin'][1]
            size = _css_number(span['text_group']['font_size'])
            parts = []
            for ordinal, (glyph, offset_x, offset_y) in enumerate(glyphs):
                identity = span['identity'] if len(glyphs) == 1 else span['identity']+'/glyph/'+str(ordinal)
                shaped = dict(span, identity=identity, shaped_face=(sha, glyph),
                              outline_origin=(x+offset_x*size, baseline-offset_y*size))
                parts.extend(_web_shaped_selection(shaped, logical))
            replacements[max(index for index, _ in members)] = parts
    return [part for index, row in enumerate(rows) for part in replacements.get(index, (row,))]


def _web_shaped_selection(shaped, members):
    paints = {(row['color'], row['alpha']) for row in members}
    if len(paints) == 1:
        return (shaped,)
    by_selection = {}
    for row in members:
        selected = row.get('selected_text', False)
        paint = row['color'], row['alpha']
        if selected in by_selection and by_selection[selected] != paint:
            raise RunError(3, 'calibration', 'shaped Web glyph lacks contiguous selection paint')
        by_selection[selected] = paint
    regions = [box for box in shaped.get('selection_boxes', ())
               if _clip_intersection(box, shaped['bounds'])['width'] > 0]
    if set(by_selection) != {False, True} or len(regions) != 1:
        raise RunError(3, 'calibration', 'shaped Web glyph lacks its actual selection clip')
    ordinary, selected = by_selection[False], by_selection[True]
    # Chromium paints the same glyph with complementary hard selection
    # clips. Its geometry and raster placement are shared by both colors.
    return (dict(shaped, color=ordinary[0], alpha=ordinary[1], excluded_clip=regions[0]),
            dict(shaped, identity=shaped['identity']+'/selected', color=selected[0], alpha=selected[1],
                 clips=[*shaped['clips'], regions[0]]))


def _web_glyph_source(row,priors):
    group=row['text_group'];text=row['content'];baseline=row.get('outline_origin')
    if baseline is not None and (shaped := row.get('shaped_face')) is not None:
        sha, glyph = shaped
        return (dict(actual_font_sha256=sha, content=text, glyph_id=glyph),
                _css_number(group['font_size']), baseline, {'glyph_id': glyph})
    if baseline is None or len(text)!=1:
        raise RunError(3,'calibration','actual Chromium glyph has no finite outline origin')
    families=[name.strip(' "\'') for name in row['source']['style']['font-family'].split(',')]
    weight=int(group['font_weight']);prior=None
    for family in families:
        sha=priors['web_fonts'].get((family,weight))
        if sha and (prior:=priors.get(f'{sha}:{text}')) is not None:
            break
    if prior is None:
        raise RunError(3,'calibration','actual Chromium glyph has no fixed-font SFNT prior')
    source = dict(actual_font_sha256=sha,content=text,glyph_id=prior['glyph_id'])
    intervals = priors.get('web_glyph_origin_intervals',{}).get(id(row['source']),{})
    if intervals and len(group.get('boxes',()))==1 and (interval:=intervals.get(group['byte_begin'])) is not None:
        source['origin_interval'] = interval
    return source,_css_number(group['font_size']),baseline,prior


def _web_glyph_support(row,priors,dpr,coverage,uncertainty,size,origin):
    """Check visible AA against the fixed SFNT outline, including thin strokes."""
    from .calibration import outline_witness
    _,font_size,baseline,prior=_web_glyph_source(row,priors)
    if 'units' not in prior:
        raise RunError(3, 'calibration', 'shaped Web glyph requires its independent device mask')
    scale=font_size/prior['units'];reach=1/(dpr*scale)
    width=size[0]
    for index,(alpha,error) in enumerate(zip(coverage,uncertainty,strict=True)):
        if alpha<=error:
            continue
        x=((origin[0]+index%width+.5)/dpr-baseline[0])/scale
        y=(baseline[1]-(origin[1]+index//width+.5)/dpr)/scale
        if outline_witness(prior,x,y,reach) is False:
            return False
    return True


def _stationary_web_svg(row,nodes,dpr):
    from .formal_icon_source import stationary_svg_glyph

    viewport=row.get('svg_viewport')
    if not row.get('formal_svg') or not viewport:
        return None
    source=row['source']
    ancestry=[nodes[index] for index in source.get('ancestry',()) if index in nodes]
    if len(ancestry)<2 or ancestry[0] is not source or ancestry[1]['node_name'].lower()!='svg':
        return None
    label=None
    for node in ancestry:
        attrs=node['actual'].get('attributes',{})
        style=node['style']
        if (attrs.get('transform') not in (None,'') or attrs.get('clip-path') not in (None,'') or
                style.get('transform','none') not in ('none','matrix(1, 0, 0, 1, 0, 0)') or
                any(style.get(field,'none')!='none' for field in ('clip-path','filter','mask-image'))):
            return None
        if label is None and attrs.get('role')=='img':
            label=attrs.get('aria-label')
    if not isinstance(label,str):
        return None
    x,y,w,h=(viewport[key]*dpr for key in ('x','y','width','height'))
    if not 0<w==h<=128 or any(value*4!=round(value*4) for value in (x,y,w,h)):
        return None
    signature=(re.sub(r'\s+','',source['actual']['attributes'].get('d') or ''),
               source['style'].get('fill-rule','nonzero'),row['svg_view_box'])
    glyph=stationary_svg_glyph(label,signature)
    if glyph is None:
        return None
    left,phase_x=divmod(round(x*4),4)
    top,phase_y=divmod(round(y*4),4)
    return (glyph,w,phase_x,phase_y),left,top


def _web_svg_aa_is_bounded(outline,coverage,uncertainty,size,origin):
    mask,left,top=outline
    for index,(alpha,error) in enumerate(zip(coverage,uncertainty,strict=True)):
        if alpha<=error:
            continue
        x=origin[0]+index%size[0]-left
        y=origin[1]+index//size[0]-top
        if not any(mask.at(x+dx,y+dy) for dx,dy in ((0,0),(-1,0),(1,0),(0,-1),(0,1))):
            return False
    return True


def _status_input_caret(case,targets,inventories,origins,dpr):
    """Bind the declared desktop status caret and Chromium UA caret separately."""
    if 'native-status-caret' not in case.get('features',()):
        return None
    controls=case['fixture']['props']['controls']
    names=[name for name,control in controls.items() if control['component']=='Input' and control.get('status') in ('warning','error')]
    if len(names)!=1:
        raise ProtocolError('status caret requires exactly one declared status Input')
    name=names[0]
    actual=[side[name] for side in targets]
    rows=[[row for row in side if row['kind']=='caret' and name in row['source'].get('owner_targets',())]
          for side in inventories]
    focus=[entry['state']['focused'] for entry in actual]
    if focus==[False,False] and rows==[[],[]]:
        return None
    if focus!=[True,True] or any(len(side)!=1 for side in rows):
        raise ProtocolError('focused status Input has no unique observed caret on both sides')
    web,native=(side[0] for side in rows)
    border=[row for row in inventories[0] if row['kind']=='border' and name in row['source'].get('owner_targets',())]
    edge=web['caret_edge'];bounds=native['bounds']
    editor=relative(actual[1]['tokens']['editor_clip'],origins[1])
    native_rgba=(*native['color'],native['alpha']*native['opacity'])
    web_rgba=(*web['color'],web['alpha']*web['opacity'])
    color=lambda row:(*row['color'],row['alpha']*row['opacity'])
    same=lambda a,b:all(abs(x-y)<=1e-6 for x,y in zip(a,b,strict=True))
    if (not border or not any(same(native_rgba,color(row)) for row in border) or
        not same(web_rgba,_css_rgba(web['source']['style']['color'])) or native_rgba[3]!=1 or
        any(opacity!=1 for row in (web,native) for _,opacity in row['groups'])):
        raise ProtocolError('observed status caret colors do not satisfy their source contracts')
    width=max(1,math.floor(dpr+.5))
    if (abs(bounds['width']*dpr-width)>1e-3 or any(abs(bounds[key]-editor[key])*dpr>1e-3 for key in ('y','height')) or
        bounds['x']<editor['x']-1e-4 or bounds['x']+bounds['width']>editor['x']+editor['width']+1e-4):
        raise ProtocolError('observed native status caret does not fit its editor clip')
    values = [entry['state'].get('value') for entry in actual]
    if all(isinstance(value, str) for value in values) and values[0]!=values[1]:
        # Each editor paints its own value. Leave both carets in the normal
        # visual comparison and report the independently observed value fault.
        return None
    if (abs(bounds['x']-edge['x'])*dpr>1 or
        abs(bounds['y']+bounds['height']/2-edge['y']-edge['height']/2)*dpr>1):
        raise ProtocolError('status caret does not track the observed collapsed selection edge')
    return web,native


def _observed_opaque_border_core(sides,observed):
    if any(side['variable'] or not side['active'] or side['coverages'][-1]!=1 or
           side['active'][-1]['kind']!='border-side' for side in sides):
        return None
    web,native=(side['active'][-1] for side in sides)
    if (web['bounds']!=native['bounds'] or web['polygon']!=native['polygon'] or
            any(row['alpha']*row['opacity']!=1 or any(opacity!=1 for _,opacity in row['groups'])
                for row in (web,native))):
        return None
    expected=tuple(round(c*255) for c in web['color'])
    if (tuple(observed)!=(expected,expected) or any(struct.pack('<3f',*row['color'])!=
            struct.pack('<3f',*(code/255 for code in expected)) for row in (web,native))):
        return None
    return web['identity']


def _layered_context(case,declaration,native,web,images,thresholds,origins,*,glyph_priors=None,physical_region=None,
                     shape_witnesses=None):
    from .color_metrics import (CoverageNotIdentifiable,rgb8_delta_e00,rgb8_between_source_endpoints,solve_visible_contributions,
                                unmix_coverage,contribution_domain,in_contribution_domain,visible_segment)
    from .regions import coverage_metrics,shadow_profile_metrics
    dpr=case['fixture']['viewport']['dpr'];sample=case['native']['sample_id']
    native_layers,native_stack=_native_paint_inventory(native,origins[1],dpr)
    web_layers,web_stack=_web_paint_inventory(web,origins[0],dpr)
    web_layers = _web_shaped_layers(web_layers, (glyph_priors or {}).get('web_shaped_clusters'))
    web_masks=glyph_priors and glyph_priors.get('web_masks')
    if web_masks:
        from .glyph_witness import place_browser
        for row in web_layers:
            if row['kind']=='glyph' and not row.get('formal_svg'):
                source,font_size,baseline,_=_web_glyph_source(row,glyph_priors)
                placements=place_browser(web_masks,source,font_size,baseline,dpr)
                row['outline_source']=source
                row['web_glyph_mask']=placements[0]
                row['web_glyph_alternates']=placements[1:]
                bounds=[dict(x=(x+mask.left)/dpr,y=(y+mask.top)/dpr,
                             width=mask.width/dpr,height=mask.height/dpr) for mask,x,y in placements]
                row['bounds']=reduce(union,bounds)
    if glyph_priors and (glyph_priors.get('scenario_masks') or glyph_priors.get('layout_icon_masks')):
        from .glyph_witness import glyph_content,mask_identity,scenario_origin,place_layout_icon
        _,masks=glyph_priors.get('scenario_masks') or (None,{})
        icons=glyph_priors.get('layout_icon_masks',{})
        for row in native_layers:
            if row['kind']!='glyph':
                continue
            text,ink=row['glyph_source']
            if text.get('kind')=='icon-font':
                if icons and (mask:=place_layout_icon(icons,ink,row['bounds'],dpr)) is not None:
                    row['native_glyph_mask']=mask
                continue
            scalar=glyph_content(text,ink)
            source=ink['atlas_source']
            if not scalar.isspace() and (mask:=masks.get(mask_identity(scalar,source))) is not None:
                row['native_glyph_mask']=(mask,*scenario_origin(mask,source,row['bounds'],dpr))
        if icons:
            nodes = {node['backend_node_id']:node for node in web_stack['layers']}
            _bind_stationary_svg_support(web_layers, native_layers, nodes, dpr)
            for row in web_layers:
                if (placement:=_stationary_web_svg(row,nodes,dpr)) is not None:
                    key,left,top=placement
                    if (mask:=icons.get(key)) is not None:
                        row['web_svg_outline']=(mask,left,top)
    inventories=(web_layers,native_layers)
    blend_pixels={}
    opacity_surfaces=False
    opacity_palettes={}
    chip_palette=None
    flat_black_rgb8=getattr(shape_witnesses,'flat_black_rgb8',False)
    inline_svg = (glyph_priors or {}).get('inline_svg_controls') if flat_black_rgb8 and dpr==1.5 else None
    software_vulkan_rgb8=(getattr(shape_witnesses,'paired_shadow_rgb8',False) and
                          native.get('provenance',{}).get('shape_rasterizer')=='skia-rounded-coverage')
    tinted_text_rasterizer=('directwrite-3x1' if flat_black_rgb8 else
                            'fontations-skia-a8' if software_vulkan_rgb8 else None)
    split_shape_rgb8=getattr(shape_witnesses,'split_coverage',False)
    d3d12_opacity_ink = flat_black_rgb8 and dpr == 1.5 and (
        native.get('provenance',{}).get('shape_rasterizer') == 'skia-rounded-coverage')
    svg_palette = shape_witnesses.d3d12_svg_palette if d3d12_opacity_ink else None
    if d3d12_opacity_ink and any(row.get('web_svg_support') and row['alpha']==.45 for row in web_layers):
        chip_palette = svg_palette(.45, backdrop=240)
    if shape_witnesses is not None:
        shape_witnesses.bind([*web_layers,*native_layers],dpr)
        shape_witnesses.bind_shadow_groups(web_layers,dpr,native_layers=native_layers,
                                          native_rasterizer=native.get('provenance',{}).get('shape_rasterizer'),
                                          native_origin=origins[1],web_sample_root=web_sample_paint_root(web_stack,sample),
                                          sample=sample,native_stack=native_stack,
                                          native_overlap_limit=thresholds['overlap.contribution_max_error'])
        if getattr(shape_witnesses,'opacity_surface_rgb8',False):
            nodes={node['backend_node_id']:node for node in web_stack['layers']}
            web_fill_materials=set()
            for row in web_layers:
                if (encoding:=_opaque_fill_encoding(row,nodes)) is not None:
                    row['opacity_fill_encoding']=encoding
                    row['opacity_surface_extent']=row['source']['opacity_surface'].get('extent')
                    opacity_surfaces=True
                    web_fill_materials.add(encoding[0])
            if opacity_surfaces:
                if d3d12_opacity_ink:
                    activation_keys={material[1] for row in native_layers
                                     if (material:=_opacity_fill_material(row)) in web_fill_materials}
                    opacity_palettes={key:shape_witnesses.d3d12_opacity_palette(key) for key in sorted(activation_keys)}
                for row in native_layers:
                    if (encoding:=_opaque_fill_encoding(row,split_coverage=split_shape_rgb8,
                                                       opacity_palettes=opacity_palettes)) is not None:
                        row['opacity_fill_encoding']=encoding
        blend_pixels=shape_witnesses.blend_pixels(inventories,dpr)
    nt={t['identity']:t for t in native['targets']};wt={t['identity']:t for t in web['targets']}
    caret=_status_input_caret(case,(wt,nt),inventories,origins,dpr)
    if caret:
        caret[1]['solid_status_caret']=True
    caret_rows={}
    context=next(r for r in declaration['rois'] if r['kind']=='sample-context')
    scope=union(relative(wt[sample]['bounds'],origins[0]),relative(nt[sample]['bounds'],origins[1]))
    for rows in inventories:
        for row in rows:scope=union(scope,_support(row))
    absolute=[dict(scope,x=scope['x']+origin['x'],y=scope['y']+origin['y']) for origin in origins]
    try:
        if physical_region is not None:
            crops,size,box=_crop_pair_box(images,physical_region,origins,dpr)
        else:
            crops,size,box=_crop_pair(images,*absolute,origins,dpr,int(context['guard_px']))
    except ProtocolError as error:
        raise RunError(4,'capture-coverage','full paint support/shadow/outline/popup plus guard is not captured; required relative support '+str(scope)) from error
    failures=_formal_paint_gates(native,web,native_stack,origins,box,dpr)
    failures.extend(_hard_paint_gates(native_layers,web_layers,declaration['step']))
    failure_counts=Counter((row['category'],row['message']) for row in failures)
    measurements=[];counts={k:0 for k in ('flat','edge','glyph','shadow','joint','guard')}
    verified_shadow_encoding_pixels=0
    def fail(category,message,**data):
        failure_counts[category,message]+=1
        if len(failures)<64:
            # Numeric loops use tuples for physical coordinates and source sets.
            # The strict report wire format represents both as JSON arrays.
            details={key:list(value) if isinstance(value,tuple) else value for key,value in data.items()}
            failures.append(dict(category=category,step=declaration['step'],target=sample,message=message,**details))
    basis_cache={};domain_cache={};presence={};paired_planes={};joint_planes={};max_joint=0.;max_color=0.;glyph_witnesses={}
    border_cores={}
    unmix_sample=lru_cache(maxsize=8192)(unmix_coverage)
    color_difference=lru_cache(maxsize=8192)(rgb8_delta_e00)

    @lru_cache(maxsize=8192)
    def paint_coordinates(rgb,basis_key):
        return _paint_coordinates(rgb,basis_cache[basis_key])

    @lru_cache(maxsize=8192)
    def inside_paint_domain(rgb,basis_key):
        basis=basis_cache[basis_key]
        values=paint_coordinates(rgb,basis_key)[1]
        if basis['mode']=='joint-collinear':
            low,high=domain_cache[basis_key]
            eps=solve_visible_contributions(tuple(v/255 for v in rgb),basis)['quantization_bound']
            return low-eps<=values[0]<=high+eps
        domain,rounded_box=domain_cache[basis_key]
        if rounded_box is None:
            return in_contribution_domain(values,domain,basis['quantization_bounds'])
        # Each write rounds once in the physical RGB8 domain. A later
        # source-over cannot amplify the preceding half-code error.
        rounding=len(basis_key[0])*.5/255
        return in_contribution_domain(tuple(v/255 for v in rgb),rounded_box,(rounding,)*3)

    svg_masks=(glyph_priors or {}).get('quarter_icon_masks')
    scenario_masks=(glyph_priors or {}).get('scenario_masks')
    ink_rasterizer=scenario_masks[0] if scenario_masks else None
    svg_placements={}
    for layers in inventories:
        for layer in layers:
            if layer['kind'] in ('outline','border'):
                layer['stroke_geometry']=_stroke_geometry(layer)
    bins=[_paint_bins(rows,box,dpr) for rows in inventories]
    for index,x,y,logical_y,candidates in _layered_pixels(crops,size,box,bins,counts,dpr):
        logical_x=(x+.5)/dpr
        point=(logical_x,logical_y)
        rgb_pair=tuple(tuple(data[index*4:index*4+3]) for data in crops)
        sides=[]
        domain_failures=[];color_domain_failures=[];collinear_domain_failures=[]
        flat_color_failures=[];local_material_failures=[]
        soft_shadow_failures=[]
        for side,rows in enumerate(candidates):
            active=[];coverages=[];variable=[]
            for row,left,right in rows:
                if not left<=logical_x<right or _bound_shadow_is_transparent(row,x,y):continue
                value,transition=_layer_coverage(row,point,dpr)
                if value==0 and not transition:continue
                active.append(row);coverages.append(value)
                if transition:variable.append(len(active)-1)
            if shape_witnesses is not None:
                # A fixed edge can have a measured fractional coverage even
                # when a different layer still requires an inverse solution.
                for position,row in enumerate(active):
                    if coverages[position]==1 and 'locked_edge_witness' in row and position not in variable:
                        coverages[position]=locked_edge_value(row,point,dpr,coverages[position])
            # A white interface over provably white lower content has no visible
            # degree of freedom. Keep its source identity, geometry and order;
            # do not let it create a fictitious second coverage unknown.
            variable=[position for position in variable if not (active[position]['color']==(1.,1.,1.) and
                all(lower['color']==(1.,1.,1.) or coverages[i]==0 and i not in variable
                    for i,lower in enumerate(active[:position])))]
            # A fully opaque popup fill can hide a lower source across a
            # Chromium group boundary. Require its whole pixel aperture.
            variable=[position for position in variable if not any(i not in variable and coverages[i]==1 and
                active[i]['alpha']*active[i]['opacity']==1 and (active[i]['groups']==active[position]['groups'] or
                    opaque_pixel_fill(active[i],coverages[i],x,y,dpr)) for i in range(position+1,len(active)))]
            observed=rgb_pair[side]
            if not variable:
                flat=tuple(round(v*255) for v in _composite_point(active,coverages))
                opacity_fill=_flat_opacity_fill(active,coverages) if opacity_surfaces else None
                deferred_black=flat_black_rgb8 and bool(active) and active[-1]['alpha']==.5 and opacity_fill is None
                if opacity_fill is None and not deferred_black:
                    error=color_difference(observed,flat);max_color=max(max_color,error)
                    if error>thresholds['color.flat_delta_e00']:
                        flat_color_failures.append((side,error))
                sides.append(dict(active=active,coverages=coverages,variable=variable,
                                  kind='flat' if active else 'guard',values=(),flat=flat,opacity_fill=opacity_fill,
                                  deferred_black=deferred_black))
                continue
            # The basis is chosen solely from retained/DOM source colors, never
            # fitted to either observed pixel. Full layer alpha is not recovered.
            key=tuple((r['identity'],r['color']) for r in active)
            basis_key=(key,tuple(variable),tuple(0 if i in variable else c for i,c in enumerate(coverages)))
            if basis_key not in basis_cache:
                basis_cache[basis_key]=_bounded_paint_basis(active,coverages,variable)
            basis=basis_cache[basis_key]
            if basis['mode']=='flat':
                flat=tuple(round(v*255) for v in _composite_point(active,coverages))
                error=color_difference(observed,flat)
                if error>thresholds['color.flat_delta_e00']:fail('visual','source-identical flat paint differs',side=side,pixel=point,actual=error)
                sides.append(dict(active=active,coverages=coverages,variable=[],kind='flat',values=()))
                continue
            valid,values=paint_coordinates(observed,basis_key)
            if not valid:
                color_domain_failures.append((side,'typography' if any(r['kind']=='glyph' for r in active) else 'visual'))
            # Joint same-color opacity/order bounds use actual finite stack
            # extrema. Enumerating endpoint coverages creates no pixel-fitted
            # alpha, palette, registration, or tolerance.
            if len(variable)>8:raise RunError(3,'calibration','more than eight simultaneous finite coverage interfaces')
            coordinates=lambda solution:tuple(solution['contributions']) if solution['contributions'] is not None else (solution['joint_contrast'],)
            if basis['mode']=='visible-contribution':
                if basis_key not in domain_cache:
                    endpoints=tuple(_paint_endpoints(active,coverages,variable))
                    vertices=[coordinates(solve_visible_contributions(endpoint,basis)) for endpoint in endpoints]
                    domain_cache[basis_key]=(contribution_domain(vertices),_hard_shadow_box_domain(active,endpoints))
                if not inside_paint_domain(observed,basis_key):
                    domain_failures.append(side)
            if basis['mode']=='joint-collinear':
                if basis_key not in domain_cache:
                    endpoints=[solve_visible_contributions(endpoint,basis)['joint_contrast']
                               for endpoint in _paint_endpoints(active,coverages,variable)]
                    domain_cache[basis_key]=(min(endpoints),max(endpoints))
                if not inside_paint_domain(observed,basis_key):
                    collinear_domain_failures.append(side)
            kinds={active[i]['kind'] for i in variable}
            kind='joint' if len(variable)>1 else ('glyph' if kinds & {'glyph','caret'} else 'shadow' if kinds & {'shadow','inset-shadow'} else 'edge')
            chip_group=None
            if kinds <= {'shadow','inset-shadow'} and any(active[i].get('blur',0)>0 for i in variable):
                # Gaussian source geometry is independently fixed, and can
                # expose a missing same-color shadow even when its alpha cannot
                # be individually unmixed from the final RGB.
                native_halo = (_d3d12_halo_shadow(active,coverages,variable,x,y,web=False)
                               if side==1 and flat_black_rgb8 and dpr==1.5 else None)
                if native_halo is not None:
                    if native_halo[1]!=observed:
                        fail('visual','native halo and popup shadow differ from their D3D12 readback',
                             side=side,pixel=point,expected=native_halo[1],actual=observed)
                elif flat_black_rgb8 and dpr==1.5 and (
                        chip:=_d3d12_chip_shadow(active,coverages,variable,x,y,web=side==0)) is not None:
                    if chip[1]==observed:
                        chip_group=chip[0]
                    else:
                        fail('visual','shadow over chip differs from independent replay',
                             side=side,pixel=point,expected=chip[1],actual=observed)
                elif (not _matches_soft_shadow_rgb(active,coverages,variable,observed) and
                        not _matches_isolated_shadow_rgb(active,coverages,variable,observed,x,y) and
                        not (side==1 and flat_black_rgb8 and dpr==1.5 and
                             _native_d3d12_white_shadow_matches(active,coverages,variable,observed,x,y))):
                    halo = (_d3d12_halo_shadow(active,coverages,variable,x,y,web=True)
                            if side==0 and flat_black_rgb8 and dpr==1.5 else None)
                    if halo is None or halo[1]!=observed:
                        soft_shadow_failures.append(side)
            if len(variable)==1:
                position=variable[0];row=active[position]
                low=coverages.copy();high=coverages.copy();low[position]=0.;high[position]=1.
                lower=_composite_point(active,low);upper=_composite_point(active,high)
                uncertainty=0.
                try:
                    shadow=row['kind'] in ('shadow','inset-shadow')
                    if shadow:
                        solved=visible_segment(tuple(v/255 for v in observed),lower,upper,_visible_weight(active,coverages,position))
                        if not solved['valid']:raise ProtocolError('known visible alpha pixel differs')
                        value=solved['contribution']
                    else:
                        unmixed=unmix_sample(tuple(v/255 for v in observed),upper,lower,1.,byte_error=1/255)
                        value=unmixed['coverage']
                        uncertainty=unmixed['quantization_bound']
                except ProtocolError as error:
                    # Below the RGB8 identifiability bound, retain any proof
                    # of the visible material without inferring coverage.
                    if (not isinstance(error,CoverageNotIdentifiable) or
                            not rgb8_between_source_endpoints(observed,lower,upper)):
                        local_material_failures.append((side,'typography' if row['kind'] in ('glyph','caret') else 'visual'))
                    value=None
                if value is not None:
                    # Quantization-safe integration only; invalid model pixels
                    # already failed and are never clamped into a valid result.
                    value=min(1.,max(0.,value))
                    presence[(side,row['identity'])]=presence.get((side,row['identity']),0)+value
                    if caret and side==0 and row is caret[0]:
                        caret_rows[y]=caret_rows.get(y,0)+value+uncertainty
            if side==1:
                for position in variable:
                    row=active[position]
                    if row['kind']!='glyph' or any(active[i]['kind'] in ('glyph','caret') and
                        not _same_glyph_interface(row,active[i]) for i in variable if i!=position):continue
                    if any(coverages[i]>0 and active[i]['alpha']*active[i]['opacity']>=1 for i in range(position+1,len(active))):continue
                    endpoints=_glyph_witness_endpoints(active,coverages,variable,position)
                    if endpoints is None:continue
                    if glyph_priors is None:raise RunError(3,'calibration','independent actual SFNT outline priors unavailable')
                    below,upper=endpoints
                    witness=_glyph_witness_gate(row,point,dpr,glyph_priors,below,observed,upper=upper)
                    if witness is not None:
                        glyph_witnesses[row['identity']]=glyph_witnesses.get(row['identity'],0)+1
                        if not witness:fail('typography','independent SFNT interior glyph witness has no ink',pixel=point,source=row['identity'])
            sides.append(dict(active=active,coverages=coverages,variable=variable,kind=kind,values=tuple(values),
                              basis=basis,basis_key=basis_key,chip_shadow_group=chip_group))
        classification=sides[0]['kind'];counts[classification]+=1
        a,b=rgb_pair
        corner = (_encoded_d3d12_popup_corner(sides,(a,b),x,y)
                  if flat_black_rgb8 and dpr==1.5 and a!=b else None)
        border_shadow = (_encoded_shadow_over_border(sides,(a,b),x,y,dpr=dpr)
                         if corner is None and soft_shadow_failures and flat_black_rgb8 and dpr==1.5 else None)
        failed_model = (local_material_failures or
                        (corner is None and (flat_color_failures or soft_shadow_failures and border_shadow is None)))
        replayed_material = (verified_blend(blend_pixels,x,y,dpr,sides,(a,b))
                             if failed_model and blend_pixels else None)
        if replayed_material is None:
            # A nearly opaque upper layer can make the lower coverage
            # unidentifiable. Only an exact, independently replayed stack can
            # establish both observed RGB8 pixels without the local inverse.
            for side,category in local_material_failures:
                fail(category,'known local material pixel differs',side=side,pixel=point)
        if (flat_color_failures or soft_shadow_failures) and corner is None and replayed_material is None:
            # Independently replayed RGB8 can establish a transition or
            # shadow composition that the continuous paint model cannot.
            for side,error in flat_color_failures:
                fail('visual','independent flat/material/guard color differs',side=side,pixel=point,actual=error)
            if border_shadow is None:
                for side in soft_shadow_failures:
                    fail('visual','independent soft-shadow profile/tail differs',side=side,pixel=point)
        web_paints=sides[0]['active']
        if web_paints and web_paints[-1]['kind']=='border-side':
            if (core:=_observed_opaque_border_core(sides,(a,b))) is not None:
                border_cores.setdefault(core,[]).append(index)
        tinted=(_tinted_raster_ink_codes(sides,glyph_priors,point,dpr,tinted_text_rasterizer)
                if len(web_paints)>=2 and web_paints[-1]['kind']=='glyph' else None)
        if tinted is None and (software_vulkan_rgb8 and dpr == 1 or chip_palette is not None):
            tinted = _chip_backing_svg_codes(sides, x, y, d3d12_palette=chip_palette)
        if tinted is not None:
            for side,(expected,observed) in enumerate(zip(tinted,(a,b),strict=True)):
                if observed!=expected:
                    fail('typography','tinted glyph pixel differs from its RGB8 encoding',
                         side=side,pixel=point,expected=expected,actual=observed)
            if tinted==(a,b):
                a=b=tinted[1]
        solid_backdrop_ink = (tinted is None and (software_vulkan_rgb8 and dpr==1 or flat_black_rgb8 and dpr==1.5) and
                              (a!=b or domain_failures) and _opaque_backdrop_glyph_codes(
                                  sides,glyph_priors,point,dpr,rasterizer=tinted_text_rasterizer)==(a,b))
        if solid_backdrop_ink:
            a=b
        elif (tinted is None and svg_masks and a!=b and (flat_black_rgb8 or software_vulkan_rgb8) and
              _tinted_svg_ink_codes(sides,svg_masks,point,dpr,svg_placements,vulkan_svg=software_vulkan_rgb8)==(a,b)):
            # An exact pair proves this encoding. Other SVG paint paths keep
            # their calibrated opacity, outline, and pixel checks.
            a=b
        if flat_black_rgb8 and any(side.get('deferred_black') for side in sides):
            encoded_black=flat_black_fill_bytes(sides)
            if encoded_black is not None:
                for side,(expected,observed) in enumerate(zip(encoded_black,(a,b),strict=True)):
                    if observed!=expected:
                        fail('visual','opaque backing and black fill differ from their RGB8 encoding',
                             side=side,pixel=point,expected=expected,actual=observed)
                if encoded_black==(a,b):
                    b=a
            else:
                for side,(state,observed) in enumerate(zip(sides,(a,b),strict=True)):
                    if state.get('deferred_black'):
                        error=color_difference(observed,state['flat']);max_color=max(max_color,error)
                        if error>thresholds['color.flat_delta_e00']:
                            fail('visual','independent flat/material/guard color differs',side=side,pixel=point,actual=error)
        if caret and any(any(row is marker for row in sides[side]['active']) for side,marker in enumerate(caret)):
            # These source-specific pixels already went through independent
            # material/opacity checks. Retain the ordinary comparison everywhere
            # outside those two observed caret footprints.
            continue
        # Every actual context pixel is compared, including overlaps and tails.
        # No full-context byte equality veto is used for calibrated AA.
        if opacity_surfaces:
            opacity_fills=[side.get('opacity_fill') for side in sides]
            if opacity_fills[0] is None and opacity_fills[1] is not None:
                if (guard_fill:=_opacity_fill_under_svg_guard(sides[0],x,y,a)) and guard_fill[0]==opacity_fills[1][0]:
                    opacity_fills[0]=guard_fill
            same_opacity_source=all(opacity_fills) and opacity_fills[0][0]==opacity_fills[1][0]
            for side,(predicted,observed) in enumerate(zip(opacity_fills,(a,b),strict=True)):
                if predicted is None:
                    continue
                expected=predicted[1] if same_opacity_source else sides[side]['flat']
                error=color_difference(observed,expected);max_color=max(max_color,error)
                if same_opacity_source and observed!=expected:
                    fail('visual','isolated opacity surface color differs from its encoding',side=side,pixel=point,actual=error)
                elif error>thresholds['color.flat_delta_e00']:
                    fail('visual','independent flat/material/guard color differs',side=side,pixel=point,actual=error)
            if same_opacity_source and (a,b)==tuple(fill[1] for fill in opacity_fills):
                b=a
        # The same source stack can have two exact RGB8 encodings. Both actual
        # pixels must independently match their encoding before pairing them.
        encoded=corner if corner is not None else border_shadow
        if encoded is not None:
            verified_shadow_encoding_pixels+=1
        elif blend_pixels:
            encoded=verified_blend(blend_pixels,x,y,dpr,sides,(a,b))
        if encoded is None and inline_svg and a!=b and _inline_svg_codes(sides,inline_svg,svg_palette,x,y)==(a,b):
            encoded=a
        if encoded is None and d3d12_opacity_ink and a!=b:
            encoded=_encoded_d3d12_opacity_ink(sides,(a,b),x,y,shape_witnesses.d3d12_opacity_palette,dpr=dpr)
            if encoded is None:
                encoded=_encoded_d3d12_overlapping_tinted_ink(sides,(a,b),glyph_priors,x,y,dpr)
        if encoded is None:
            encoded=_encoded_white_popup(sides,(a,b),x,y,blend_pixels)
        if encoded is None and flat_black_rgb8 and dpr==1.5 and sides[0]['active']:
            if 'locked_tint_edge_witness' in sides[0]['active'][-1]:
                encoded=_encoded_plain_tint_edge(sides,(a,b),x,y,dpr=dpr)
                if encoded is None:
                    encoded=_encoded_d3d12_black_fills(sides,(a,b),x,y)
        if encoded is None and flat_black_rgb8 and dpr==1.5:
            chip_group = sides[0].get('chip_shadow_group')
            if chip_group is not None and sides[1].get('chip_shadow_group') is chip_group:
                encoded=a
            else:
                layered = _witnessed_d3d12_ordered_shadows(sides,(a,b),x,y,dpr,glyph_priors,svg_palette=svg_palette)
                if layered is not None:
                    encoded,owner = layered
                    if owner is not None:
                        glyph_witnesses[owner] = glyph_witnesses.get(owner,0) + 1
                else:
                    encoded=_encoded_d3d12_white_shadow(sides,(a,b),x,y)
            if encoded is None:
                encoded=_encoded_d3d12_halo_shadow(sides,(a,b),x,y)
            if encoded is None:
                encoded=_encoded_d3d12_shadow_over_outline(blend_pixels,sides,(a,b),x,y)
            if encoded is not None:
                verified_shadow_encoding_pixels+=1
        if encoded is None and software_vulkan_rgb8 and dpr==1:
            encoded=_encoded_shadow_over_blend(blend_pixels,sides,(a,b),x,y)
            if encoded is None:
                encoded=_encoded_shadow_over_quarter_opacity_ink(sides,(a,b),x,y)
            if encoded is None:
                ink = _encoded_shadow_over_svg(sides,(a,b),x,y)
                if ink is None:
                    ink = _encoded_shadow_over_leading_text(sides,(a,b),x,y,glyph_priors)
                if ink is None:
                    ink = _encoded_shadow_over_root_glyph(sides,(a,b),x,y)
                if ink is not None:
                    encoded, owner = ink
                    if owner is not None:
                        glyph_witnesses[owner] = glyph_witnesses.get(owner, 0) + 1
            if encoded is None:
                encoded=_encoded_shadow_over_tint(sides,(a,b),x,y)
            if encoded is None and sides[0]['active'] and sides[0]['active'][-1]['alpha']==.5:
                encoded=_encoded_scrollbar_over_option(sides,(a,b),x,y)
            if encoded is None and sides[0]['active'] and 'locked_tint_edge_witness' in sides[0]['active'][-1]:
                encoded=_encoded_plain_tint_edge(sides,(a,b),x,y)
        if encoded is not None:
            a=b=encoded
        else:
            for side,category in color_domain_failures:
                fail(category,'known source pixel violates visible color domain',side=side,pixel=point)
            for side in collinear_domain_failures:
                fail('visual','joint color violates actual source opacity/order extrema',side=side,pixel=point)
            # The continuous inverse can reject a boundary RGB8 value. A
            # verified pair already proves the exact encoded source order.
            if not solid_backdrop_ink:
                for side in domain_failures:
                    fail('visual','visible contributions violate actual source-over order/opacity domain',side=side,pixel=point)
        same_shadow = _encoded_shadow_pair(sides,(a,b),x,y,dpr=dpr)
        if same_shadow is None and (dpr==1 or flat_black_rgb8 and dpr==1.5):
            same_shadow = _encoded_shadow_over_border(sides,(a,b),x,y,dpr=dpr)
        if same_shadow is not None:
            a=b=same_shadow
            verified_shadow_encoding_pixels+=1
        if svg_masks and (same:=_witnessed_svg_rounding(
                sides,(a,b),svg_masks,point,dpr,svg_placements,
                tinted_framebuffer=glyph_priors.get('svg_tinted_framebuffer',False))) is not None:
            a=b=same
        if software_vulkan_rgb8 and a!=b and _white_backing_svg_codes(sides,x,y)==(a,b):
            b=a
        if software_vulkan_rgb8 and dpr==1 and a!=b and _quarter_opacity_black_ink(sides,x,y)==(a,b):
            b=a
        if (a!=b and (software_vulkan_rgb8 and dpr==1 or flat_black_rgb8 and dpr==1.5) and
                _placeholder_caret_rgb8(sides,x,y,dpr=dpr)==(a,b)):
            b=a
        if opacity_surfaces and (split_shape_rgb8 or d3d12_opacity_ink) and sides[0]['variable']:
            web_ink=sides[0]['active'][-1]
            opacity_rasterizer = 'directwrite-3x1' if d3d12_opacity_ink else ink_rasterizer
            if ((web_ink.get('web_svg_support') is not None or web_ink.get('web_glyph_mask') is not None)
                    and (expected_ink:=_white_ink_opacity_rgb8(sides,x,y,opacity_rasterizer,
                                                            opacity_palettes=opacity_palettes)) is not None):
                for side,(expected,observed) in enumerate(zip(expected_ink,(a,b),strict=True)):
                    if observed!=expected:
                        fail('typography','opacity group ink pixel differs from its RGB8 encoding',
                            side=side,pixel=point,expected=expected,actual=observed)
                if expected_ink==(a,b):
                    b=a
        compared_coverage=False
        if not sides[0]['variable'] and not sides[1]['variable']:
            error=color_difference(a,b)
            if error>thresholds['color.flat_delta_e00']:fail('visual','paired flat/context/guard color differs',pixel=point,actual=error)
        if len(sides[0]['variable'])==1:
            reference=sides[0];position=reference['variable'][0];row=reference['active'][position]
            low=reference['coverages'].copy();high=reference['coverages'].copy();low[position]=0.;high[position]=1.
            lower=_composite_point(reference['active'],low);upper=_composite_point(reference['active'],high)
            values=[]
            reference_uncertainty=None
            shadow=row['kind'] in ('shadow','inset-shadow')
            maximum=_visible_weight(reference['active'],reference['coverages'],position) if shadow else 1.
            common_ink=(_witnessed_glyph_rounding(sides,sides[0]['basis'],(a,b),glyph_priors,point,dpr)
                        if a!=b and row['kind']=='glyph' and sides[1]['variable'] else None)
            paint_pixels=(common_ink,common_ink) if common_ink is not None else (a,b)
            for side,rgb in enumerate(paint_pixels):
                try:
                    if shadow:
                        solved=visible_segment(tuple(v/255 for v in rgb),lower,upper,maximum)
                        value=solved['contribution'] if solved['valid'] else None
                    else:
                        unmixed=unmix_sample(tuple(v/255 for v in rgb),upper,lower,1.,byte_error=1/255)
                        value=unmixed['coverage']
                        if side==0:reference_uncertainty=unmixed['quantization_bound']
                except ProtocolError:value=None
                values.append(None if value is None else min(1.,max(0.,value)))
            if all(v is not None for v in values):
                compared_coverage=True
                if row['identity'] not in paired_planes:paired_planes[row['identity']]=(row,{},{},{})
                _,first,second,uncertainty=paired_planes[row['identity']]
                first[index],second[index]=values
                if reference_uncertainty is not None:uncertainty[index]=reference_uncertainty
                if row['kind'] in ('glyph','caret') and min(values)>=.98 and _possibly_solid_glyph_ink(sides,x,y):
                    error=color_difference(*paint_pixels)
                    if error>thresholds['color.text_interior_delta_e00']:fail('typography','high contrast glyph/caret interior color differs',pixel=point,actual=error)
        if sides[0]['variable'] or sides[1]['variable']:
            if not sides[0]['variable'] or not sides[1]['variable']:
                # A source geometry disagreement is already independently known.
                # Keep comparing actual RGB rather than turning it into code 3.
                if not compared_coverage:
                    value=color_difference(a,b)
                    if value>thresholds['color.flat_delta_e00']:fail('visual','actual paint support/transition differs',pixel=point,actual=value)
            else:
                # One reference basis for both pixels; material differences are
                # output differences, never a choice of a favorable native basis.
                basis=sides[0]['basis'];solutions=[paint_coordinates(rgb,sides[0]['basis_key']) for rgb in (a,b)]
                if not all(valid for valid,_ in solutions):
                    if encoded is None:
                        fail('visual','known paired pixel is outside fixed reference visible basis',pixel=point)
                else:
                    coordinates=[values for _,values in solutions]
                    error=max((abs(x-y) for x,y in zip(*coordinates)),default=0);max_joint=max(max_joint,error)
                    cap=thresholds.get('overlap.contribution_max_error',thresholds['pixels.coverage_local_relative_error'])
                    if classification=='joint':
                        if error>cap:fail('visual','joint visible contribution differs',pixel=point,actual=error,threshold=cap)
                        group=tuple(row['identity'] for row in sides[0]['active'])
                        common_ink=_witnessed_glyph_rounding(sides,basis,(a,b),glyph_priors,point,dpr) if a!=b else None
                        shared=(_paint_coordinates(common_ink,basis)[1] if common_ink is not None else None)
                        for axis,(first,second) in enumerate(zip(*coordinates)):
                            key=(group,axis)
                            if key not in joint_planes:joint_planes[key]=({}, {})
                            joint_planes[key][0][index]=min(1.,max(0.,shared[axis] if shared else first))
                            joint_planes[key][1][index]=min(1.,max(0.,shared[axis] if shared else second))
    if sum(counts.values())!=size[0]*size[1]:raise ProtocolError('paint strata did not account for the entire crop exactly once')
    if caret:
        edge=caret[0]['caret_edge']
        core=range(math.ceil(edge['y']*dpr+.5),math.ceil((edge['y']+edge['height'])*dpr-1.5))
        if not core or any(caret_rows.get(row,0)<.5 for row in core):
            fail('typography','browser caret has a missing exposed physical stroke row')
        measurements.append(dict(target=sample,category='native-status-caret',physical_rows=len(core),
                                 native_source=caret[1]['identity'],web_source=caret[0]['identity']))
    for identity,(row,reference,native_plane,uncertainty) in paired_planes.items():
        if not reference:continue
        # A one-pixel border can expose only its two half-coverage endpoints
        # to the inverse. Include the actual solid center already verified in
        # both captures so the contour is computed on that same physical line.
        for index in border_cores.get(identity,()):
            reference.setdefault(index,1.)
            native_plane.setdefault(index,1.)
        coordinates=[(i%size[0],i//size[0]) for i in reference]
        left=min(x for x,y in coordinates);right=max(x for x,y in coordinates)+1
        top=min(y for x,y in coordinates);bottom=max(y for x,y in coordinates)+1
        local_size=(right-left,bottom-top)
        local=[[],[]];tail=[];local_uncertainty=[]
        shadow=row['kind'] in ('shadow','inset-shadow')
        for y in range(top,bottom):
            for x in range(left,right):
                index=y*size[0]+x;local_index=(y-top)*local_size[0]+x-left
                for values,plane in zip(local,(reference,native_plane)):values.append(plane.get(index,0.))
                if uncertainty:local_uncertainty.append(uncertainty.get(index,0.))
                point=((box[0]+x+.5)/dpr,(box[1]+y+.5)/dpr)
                if shadow and _shadow_tail(row,point,dpr):tail.append(local_index)
        prefix='shadow' if shadow else 'text' if row['kind'] in ('glyph','caret') else 'pixels'
        thin_ink = row.get('formal_svg') is True
        result=shadow_profile_metrics(*local,local_size,tail_indices=tail) if shadow else coverage_metrics(
            *local,local_size,thin_ink=thin_ink)
        if prefix=='text':
            from .regions import reference_aa_is_bounded
            if row.get('web_glyph_mask') is not None:
                # Only physical pixels with an independently reconstructed
                # nonzero raster sample could enter this coverage plane.
                bounded=True
            elif (outline:=row.get('web_svg_outline')) is not None:
                bounded=_web_svg_aa_is_bounded(outline,local[0],local_uncertainty,local_size,(box[0]+left,box[1]+top))
            elif row['kind']=='glyph' and not thin_ink and glyph_priors and 'web_fonts' in glyph_priors:
                bounded=_web_glyph_support(row,glyph_priors,dpr,local[0],local_uncertainty,local_size,
                                           (box[0]+left,box[1]+top))
            else:
                bounded=reference_aa_is_bounded(local[0],local_size,uncertainty=local_uncertainty,thin_ink=thin_ink)
            if not bounded:
                fail('typography','reference glyph transition exceeds the fixed one physical pixel AA bound',source=identity)
        if not result['required_ink_present']:fail('typography' if prefix=='text' else 'visual','required independently exposed paint ink missing',source=identity)
        fields=('coverage_mass_relative_error','projection_relative_error','profile_max_error','tail_max_error') if shadow else (
            'coverage_mass_relative_error','contour_distance_px','projection_relative_error' if prefix=='text' else 'coverage_local_relative_error')
        for field in fields:
            key=prefix+'.'+field
            if key not in thresholds:raise RunError(3,'calibration','actual stratum lacks independent frozen metric: '+key)
            if result[field] is None or result[field]>thresholds[key]:fail('typography' if prefix=='text' else 'visual','local paint contribution profile failed',source=identity,metric=key,actual=result[field],threshold=thresholds[key])
        measurements.append(dict(target=identity,category=prefix,metrics=result,exposed_pixels=len(reference)))
    for index,row in enumerate(native_layers):
        if (row['kind']=='glyph' and row['identity'] not in glyph_witnesses and
                _glyph_in_sampled_region(row,box,dpr)):
            # Thin glyphs may have no >1px core; they still require exposed local
            # coverage, projections and the strict actual atlas/SFNT source gate.
            joint_witness=any(_same_glyph_interface(row,other) and other['identity'] in glyph_witnesses for other in native_layers)
            if joint_witness:
                measurements.append(dict(target=row['identity'],category='typography',pixel_evidence='joint shared SFNT outline; this layer identity/order independently checked'))
            elif (presence.get((1,row['identity']),0)<=0 and
                  not _glyph_fully_occluded(row,native_layers[index+1:],dpr) and
                  not _sampled_glyph_ink_occluded(row,native_layers[index+1:],box,dpr)):
                fail('typography','visible glyph has no independent exposed ink witness',source=row['identity'])
    for (sources,axis),(first,second) in joint_planes.items():
        if not any(first.values()):continue
        xs=[i%size[0] for i in first];ys=[i//size[0] for i in first]
        left,right,top,bottom=min(xs),max(xs)+1,min(ys),max(ys)+1
        local_size=(right-left,bottom-top)
        planes=[[plane.get(y*size[0]+x,0.) for y in range(top,bottom) for x in range(left,right)] for plane in (first,second)]
        result=shadow_profile_metrics(*planes,local_size)
        for field,cap in (('profile_max_error',thresholds.get('overlap.contribution_max_error',thresholds['pixels.coverage_local_relative_error'])),
                          ('coverage_mass_relative_error',thresholds['pixels.coverage_mass_relative_error']),
                          ('projection_relative_error',thresholds['pixels.coverage_local_relative_error'])):
            if result[field] is None or result[field]>cap:fail('visual','joint local visible-contribution plane failed',sources=sources,axis=axis,metric=field,actual=result[field],threshold=cap)
        measurements.append(dict(target=sample,category='joint',sources=sources,axis=axis,metrics=result))
    measurements.append(dict(target=sample,category='paint-strata',box=box,size=size,classified_pixels=size[0]*size[1],counts=counts,
                             maximum_joint_error=max_joint,maximum_flat_delta_e00=max_color,
                             verified_shadow_encoding_pixels=verified_shadow_encoding_pixels,
                             retained_failure_examples=len(failures),
                             failure_counts=[dict(category=category,message=message,count=count)
                                             for (category,message),count in sorted(failure_counts.items())],
                             native_snapshot=native_stack.get('snapshot_digest'),web_snapshot=web_stack.get('snapshot_digest')))
    measurements.append(dict(target=sample,category='raw-byte-diagnostic',metrics=raster_metrics(*crops,size,(255,255,255,255))))
    return failures,measurements


def _clip_intersection(a,b):
    x=max(a['x'],b['x']);y=max(a['y'],b['y'])
    width=min(a['x']+a['width'],b['x']+b['width'])-x
    height=min(a['y']+a['height'],b['y']+b['height'])-y
    if width<=0 or height<=0:return dict(x=0,y=0,width=0,height=0)
    return dict(x=x,y=y,width=width,height=height)


def _tiled_target_clips(web,native,origins,camera):
    # Primary checkpoint metadata can come from independent scroll cameras.
    # Compare the target's actual ancestor clip within their common aperture.
    # The verified tile partition covers all remaining occupied rows and guards.
    targets=(web,native)
    scope=_clip_intersection(camera,union(*(relative(row['bounds'],origin)
                                           for row,origin in zip(targets,origins,strict=True))))
    return tuple(_clip_intersection(scope,relative(row['clip'],origin))
                 for row,origin in zip(targets,origins,strict=True))


def compare_checkpoint(case, declaration, native, web, images, thresholds, color,*,glyph_priors=None,context_tiles=(),
                       shape_witnesses=None):
    failures = []
    step = declaration['step']
    def fail(category, target, message, **values):
        failures.append({'category': category, 'step': step, 'target': target, 'message': message, **values})
    nt = {t['identity']: t for t in native['targets']}
    wt = {t['identity']: t for t in web['targets']}
    context = [r for r in declaration['rois'] if r['kind'] == 'sample-context']
    if len(context) != 1 or context[0]['target'] != case['native']['sample_id']:
        raise ProtocolError('pilot requires one complete real sample-context ROI')
    name = context[0]['target']
    origins = (sample_anchor(wt[name]), sample_anchor(nt[name]))
    camera = (_clip_intersection(relative(wt[name]['clip'],origins[0]),relative(nt[name]['clip'],origins[1]))
              if context_tiles else None)
    dpr = case['fixture']['viewport']['dpr']
    for side, target in (('web',wt[name]),('native',nt[name])):
        anchor = target['tokens']['sample_anchor']
        declared = case['fixture']['container']
        if abs(anchor['container']['width']-declared['width']) > thresholds['geometry.logical_px']:
            fail('layout',name,'fixed container width differs from independent fixture',side=side)
        if any(abs(v-declared['padding']) > thresholds['geometry.logical_px'] for v in anchor['padding'].values()):
            fail('layout',name,'fixed container padding differs from independent fixture',side=side)
    for target in declaration['targets']:
        a, b = wt[target], nt[target]
        errors = geometry(a['bounds'], b['bounds'], *origins)
        if any(error > thresholds['geometry.logical_px'] for error in errors.values()):
            fail('layout', target, 'relative target bounds differ', metric='geometry.logical_px', actual=errors,
                 threshold=thresholds['geometry.logical_px'])
        # A clip beyond the context is immaterial to this finite sample, while
        # intersection with the context must remain identical.
        def clipped(clip, origin):
            clip = relative(clip, origin)
            x, y = max(clip['x'], 0), max(clip['y'], 0)
            return {'x': x, 'y': y, 'width': max(0, min(clip['x'] + clip['width'], origin['width']) - x),
                    'height': max(0, min(clip['y'] + clip['height'], origin['height']) - y)}
        a_clip,b_clip=(_tiled_target_clips(a,b,origins,camera) if camera is not None else
                       (clipped(a['clip'],origins[0]),clipped(b['clip'],origins[1])))
        if any(abs(a_clip[k] - b_clip[k]) >
               thresholds['geometry.logical_px'] for k in ('x', 'y', 'width', 'height')):
            fail('layout', target, 'effective context clip differs')
        component = case['fixture'].get('props', {}).get('controls', {}).get(target, {}).get('component')
        pairs = [('borderWidth', 'border_width'), ('borderRadius', 'border_radius'), ('fontSize', 'font_size')]
        if component in ('Button', 'Input'):
            # Logical CSS px and native logical component metrics. Preserve
            # each side separately so asymmetric padding cannot average away.
            pairs += [('paddingInlineStart', 'padding_inline'), ('paddingInlineEnd', 'padding_inline')]
        for source, destination in pairs:
            if target == name:
                continue
            if source not in a['tokens'] or destination not in b['tokens']:
                raise ProtocolError('missing actual token mapping: ' + target + '.' + destination)
            if abs(_css_number(a['tokens'][source]) - _css_number(b['tokens'][destination])) > thresholds['geometry.logical_px']:
                fail('token', target, 'effective token differs', token=destination,
                     expected=a['tokens'][source], actual=b['tokens'][destination])
        applicable = {'Button': ('disabled', 'loading'), 'Input': ('disabled', 'value'),
                      'Select': ('disabled', 'loading', 'value', 'open')}.get(component, ())
        for field in applicable:
            if field not in a['state'] or field not in b['state']:
                raise ProtocolError('missing paired observed state: ' + field)
            if field != 'value' and (type(a['state'][field]) is not bool or type(b['state'][field]) is not bool):
                raise ProtocolError('applicable state is unknown, not an observed false: ' + field)
            if not exact(a['state'][field], b['state'][field]):
                fail('state', target, field + ' differs', expected=a['state'][field], actual=b['state'][field])
    background = case['fixture']['theme'].get('token', {}).get('colorBgContainer')
    if background != '#ffffff':
        raise RunError(3, 'calibration', 'pilot requires independently declared/calibrated opaque white background')
    background = (255, 255, 255, 255)
    measurements = []
    layered='transport.max_channel_residual' in thresholds
    def raster(target, a, b, guard, category, text=False, local_background=None):
        if layered:
            return
        crops, size, box = _crop_pair(images, a, b, origins, dpr, guard)
        result = raster_metrics(*crops, size, background if local_background is None else local_background)
        if local_background is not None:
            # Guard pixels may be outside the material. They must not make a
            # pure-background glyph/icon interior appear to contain real ink.
            inner = (guard, guard, size[0] - guard, size[1] - guard)
            local = [crop_rgba(data, size, inner) for data in crops]
            presence = raster_metrics(*local, (size[0] - guard * 2, size[1] - guard * 2), local_background)
            result['required_ink_present'] = presence['required_ink_present']
        measurements.append({'target': target, 'category': category, 'box': box, 'metrics': result})
        if not result['required_ink_present']:
            fail(category, target, 'required local foreground/ink missing', roi=list(box))
        for field in ('max_channel_residual', 'coverage_mass_relative_error', 'contour_distance_px'):
            prefix = 'text' if text and field != 'max_channel_residual' else 'pixels'
            threshold = thresholds[prefix + '.' + field]
            value = result[field]
            if value is None or value > threshold:
                fail(category, target, 'local raster metric failed', roi=list(box), metric=prefix + '.' + field,
                     actual=value, threshold=threshold)
    for roi in declaration['rois']:
        guard = roi['guard_px']
        if type(guard) not in (float, int) or guard < 2 or int(guard) != guard:
            raise ProtocolError('pilot ROI guard requires an integer >= 2 physical px')
        a, b = wt[roi['target']], nt[roi['target']]
        # Compare the common union and its guard, even when native self-reports
        # smaller bounds. No independent tight crops, image registration or mask.
        raster(roi['target'], a['bounds'], b['bounds'], int(guard), 'visual')
    for target in declaration['targets']:
        a, b = wt[target], nt[target]
        for side, row, provenance in (('native', b, native['provenance']), ('web', a, web['provenance'])):
            _font_evidence(row, side, case['fixture']['fonts'], provenance)
        at, bt = _text_rows(a, 'web'), _text_rows(b, 'native')
        for required in _declared_text(case, target):
            for side, rows in (('web', at), ('native', bt)):
                if required not in ''.join(t['content'] for t in rows):
                    fail('typography', target, 'independently declared text is missing', side=side, expected=required)
        slots = case['fixture'].get('slots', {}).get(target, {})
        required_icons = [v['icon'] for v in slots.values() if isinstance(v, dict) and 'icon' in v]
        if required_icons and (len(a['icons']) < len(required_icons) or len(b['icons']) < len(required_icons)):
            fail('visual', target, 'independently declared required icon is missing', expected=required_icons)
        if [t['content'] for t in at] != [t['content'] for t in bt]:
            fail('typography', target, 'actual text content/run order differs',
                 expected=[t['content'] for t in at], actual=[t['content'] for t in bt])
        else:
            for aw, bn in zip(at, bt):
                if layered:
                    web_size=_css_number(aw['font_size'])
                    web_weight=int(aw['font_weight'])
                    weights={(f['sha256'],f['face_index']):f['weight'] for f in case['fixture']['fonts']}
                    if any(run['font']['logical_pixel_size']!=web_size or
                           weights.get((run['font']['sha256'],run['font']['face_index']))!=web_weight for run in bn['font_runs']):
                        fail('typography',target,'actual font face weight/size differs between paired semantic runs')
                for ga,gb in paired_text_groups(aw,bn,allow_native_cull=layered):
                    if not ga['content'].isspace() and ga['line'] != gb['line']:
                        fail('typography', target, 'observed text wraps at different UTF-8 ranges',
                             span=[ga['byte_begin'], ga['byte_end']], expected=ga['line'], actual=gb['line'])
                    advance_cap=thresholds.get('text.geometry_logical_px',.5)
                    error=_text_advance_error(ga,gb,layered=layered)
                    if error>advance_cap:
                        fail('typography',target,'semantic group advance differs',metric='text.geometry_logical_px',
                             actual=error,raw=abs(ga['advance']-gb['advance']),threshold=advance_cap)
                    if layered or ga['content'].isspace():
                        continue
                    def group_rect(group):
                        value=group['boxes'][0]
                        for box in group['boxes'][1:]:
                            value=union(value,box)
                        return value
                    # Presence uses the common semantic interior, without guards.
                    # Full union+guard is separately compared by raster().
                    ar,br=group_rect(ga),group_rect(gb)
                    local_background=_local_background(a,background)
                    for (data,size),box in zip(images,(ar,br)):
                        l,t,r,bottom=physical_box(box,dpr,2)
                        raw=crop_rgba(data,size,(l+2,t+2,r-2,bottom-2))
                        presence=raster_metrics(raw,raw,(r-l-4,bottom-t-4),local_background)
                        if not presence['required_ink_present']:
                            fail('typography',target+'.text','required semantic glyph ink missing')
                    raster(target + '.text', ar, br, 2, 'typography', text=True,
                           local_background=local_background)
        if layered:
            continue  # Formal identities and visible membership are checked per captured aperture.
        if len(a['icons']) != len(b['icons']):
            fail('visual', target, 'required icon identity/count differs')
        for aw, bn in zip(a['icons'], b['icons']):
            if not aw.get('identity') or not bn.get('identity'):
                raise ProtocolError('icon source identity is unavailable')
            if aw['identity'].replace('-', '').lower() != re.sub(r'(Outlined|Filled|TwoTone)$','',bn['identity']).lower():
                fail('visual', target, 'required icon identity differs')
            raster(target + '.icon', aw['bounds'], bn['bounds'], 2, 'visual',
                   local_background=_local_background(a, background))
    if layered:
        if context_tiles:
            for tile_index,(n,w,frames,tile_origins,region) in enumerate(context_tiles):
                errors,observed=_layered_context(case,declaration,n,w,frames,thresholds,tile_origins,
                                                glyph_priors=glyph_priors,physical_region=region,
                                                shape_witnesses=shape_witnesses)
                failures.extend(dict(error,tile=tile_index) for error in errors)
                measurements.extend(dict(value,tile=tile_index) for value in observed)
        else:
            errors,layer_measurements=_layered_context(case,declaration,native,web,images,thresholds,origins,
                                                       glyph_priors=glyph_priors,shape_witnesses=shape_witnesses)
            failures.extend(errors);measurements.extend(layer_measurements)
    return failures, measurements


def _read_pair(native,web,directories,image_module,color):
    from .calibration import png_metadata
    captures=(web['captures'][0],native['captures'][0])
    for side,capture in zip(('web','native'),captures):
        descriptor=color[side]
        if capture['channel_order']!='RGBA' or capture['color_profile']!=descriptor['encoding']:
            raise RunError(3,'calibration','capture original channel/encoding differs from independent controls')
        if side=='native' and (capture['alpha']!='premultiplied' or capture['framebuffer_format']!=descriptor['framebuffer_format']):
            raise RunError(3,'calibration','native original storage differs from independent controls')
        if side=='web' and capture['alpha'] not in ('straight','opaque'):
            raise RunError(3,'calibration','Web original PNG alpha differs')
    images=[decoded(image_module,artifact(directories[side],capture['path']),capture)
            for side,capture in zip(('web','native'),captures)]
    if any(pixels[3::4].count(255)!=width*height for pixels,(width,height) in images):
        raise RunError(3,'calibration','pilot decoded capture is not all opaque')
    raw=native['resources'].get('readback',{})
    width,height=images[1][1]
    if (raw.get('raw_alpha_available') is not True or raw.get('raw_alpha_min')!=255 or raw.get('raw_alpha_max')!=255 or
            raw.get('raw_opaque_pixels')!=width*height or raw.get('raw_total_pixels')!=width*height or
            raw.get('clear_rgba')!=color['native']['clear_rgba'] or
            raw.get('source_channel_order')!=color['native']['source_channel_order']):
        raise RunError(3,'calibration','native opaque working domain lacks actual raw alpha/clear/channel proof')
    fingerprint=14695981039346656037
    for byte in images[1][0]:
        fingerprint=((fingerprint^byte)*1099511628211)&((1<<64)-1)
    if raw.get('raw_rgba_fnv1a64')!=str(fingerprint):
        raise RunError(3,'calibration','native opaque BMP differs from original owned raw RGBA')
    png=png_metadata(artifact(directories['web'],captures[0]['path']))
    if png['format'] not in color['web']['file_formats'] or png['color_chunks']!=color['web']['png_color_chunks']:
        raise RunError(3,'calibration','Web PNG format differs from the independent controls')
    return images


def _context_tile_pairs(native,web,sides,context,directories,image_module,color,dpr,required):
    if not any(sides):
        return []
    if len(sides[0])!=len(sides[1]) or not 1<=len(sides[0])<=8:
        raise RunError(4,'capture-coverage','actual context tile identities are incomplete')
    frames=[]
    apertures=[]
    for wt,nt in zip(*sides,strict=True):
        def observed(parent,tile):
            return dict(parent,targets=[tile['target']],captures=[tile['capture']],resources=tile)
        w=observed(web,wt)
        n=observed(native,nt)
        images=_read_pair(n,w,directories,image_module,color)
        origins=tuple(sample_anchor(tile['target']) for tile in (wt,nt))
        apertures.append(tuple(capture_aperture(origin,tile['target']['clip'],image[1],dpr)
                               for origin,tile,image in zip(origins,(wt,nt),images,strict=True)))
        frames.append((n,w,images,origins))
    try:
        slices=vertical_capture_slices(required,apertures,int(context['guard_px']))
    except ProtocolError as error:
        raise RunError(4,'capture-coverage',str(error)) from error
    return [(*frames[index],region) for index,region in slices]


def _font_differences_outside_profile(case, native, web, allowed):
    fonts = case['fixture']['fonts']
    weights = {(f['sha256'], f['face_index']): f['weight'] for f in fonts}
    failures = []
    for declaration in case['checkpoints']:
        step = declaration['step']
        n, w = native['checkpoints'][step], web['checkpoints'][step]
        web_targets = {target['identity']: target for target in w['targets']}
        for target in n['targets']:
            texts = _text_rows(target, 'native')
            unsupported = []
            for index, text in enumerate(texts):
                for run in text['font_runs']:
                    font = run['font']
                    style = font['logical_pixel_size'], weights.get((font['sha256'], font['face_index']))
                    if style not in allowed:
                        unsupported.append((index, style))
            if not unsupported:
                continue
            identity = target['identity']
            reference = web_targets.get(identity)
            if identity not in declaration['targets'] or reference is None:
                raise RunError(3, 'calibration', 'observed font size/weight has no independent pilot control')
            expected = _text_rows(reference, 'web')
            _font_evidence(target, 'native', fonts, n['provenance'])
            _font_evidence(reference, 'web', fonts, w['provenance'])
            if [t['content'] for t in texts] != [t['content'] for t in expected]:
                raise RunError(3, 'calibration', 'observed font size/weight has no independent pilot control')
            styles = set()
            for index, style in unsupported:
                wanted = _css_number(expected[index]['font_size']), int(expected[index]['font_weight'])
                if wanted not in allowed:
                    raise RunError(3, 'calibration', 'paired font size/weight has no independent pilot control')
                styles.add((wanted, style))
            for wanted, style in sorted(styles):
                failures.append({'category': 'typography', 'step': step, 'target': identity,
                                 'message': 'actual font size/weight differs from the calibrated reference',
                                 'expected': {'size': wanted[0], 'weight': wanted[1]},
                                 'actual': {'size': style[0], 'weight': style[1]}})
    return failures


def compare(case, native, web, directories, profile, image_module, *, profile_proof=None):
    expected = binding(case, native, web)
    thresholds = profile_thresholds(profile, expected, case['profile'],image_module=image_module,proof=profile_proof,
                                    native_binary_sha256=native['hello']['provenance']['binary_sha256'])
    from .calibration import evidence_manifest
    manifest=profile_proof.manifest() if profile_proof is not None else evidence_manifest(profile)[0]
    scope=profile['scope']
    fixture=case['fixture']
    if (case['identity'] not in scope['cases'] or fixture['locale']!=scope['locale'] or fixture['direction']!=scope['direction'] or
            fixture['motion']!=scope['motion'] or fixture['font_policy']!=scope['font_policy'] or
            fixture['theme'].get('algorithm')!=scope['theme'] or fixture['viewport']['dpr']!=scope['actual_dpr']):
        raise RunError(3,'calibration','selected case is outside the finite independent pilot scope')
    color=profile['color']
    if digest(web['hello']['provenance']['browser']['launch_args'])!=color['web']['launch_args_hash']:
        raise RunError(3,'calibration','Web actual sRGB launch parameters differ')
    allowed={(f['size'],f['weight']) for f in scope['font_sizes_weights']}
    # A proven mismatch in actual semantic runs can fail before raster
    # comparison. Unsupported font styles still have no pixel verdict.
    if failures := _font_differences_outside_profile(case, native, web, allowed):
        return failures, {}
    glyph_priors=_glyph_priors_for_run(native,manifest,independent_masks=True,web=web)
    outline_controls=opaque_outline_controls(web['records'][-1]['resources'].get('opaque_outline_controls', []),
                                            fixture['viewport']['dpr'],image_module)
    shape_witnesses=(ShapeWitnesses(manifest,ROOT,outline_controls=outline_controls,image_module=image_module)
                     if manifest['environment']['native_capture'].get('shape_rasterizer') == 'skia-rounded-coverage'
                     else None)
    if (glyph_priors is not None and shape_witnesses and shape_witnesses.flat_black_rgb8 and
            fixture['viewport']['dpr']==1.5 and
            (controls := web['records'][-1]['resources'].get('inline_svg_controls', []))):
        if not isinstance(controls, list) or len(controls)>32:
            raise ProtocolError('invalid independent inline SVG control set')
        web_ink = [entry for row in controls if (entry := _read_inline_svg_control(row, image_module)) is not None]
        glyph_priors['inline_svg_controls'] = dict(web_ink)
        if len(glyph_priors['inline_svg_controls']) != len(web_ink):
            raise ProtocolError('duplicate independent inline SVG paint source')
    failures, measurements = [], {}
    for checkpoint_index, declaration in enumerate(case['checkpoints']):
        step = declaration['step']
        n, w = native['checkpoints'][step], web['checkpoints'][step]
        images=_read_pair(n,w,directories,image_module,color)
        context = next(r for r in declaration['rois'] if r['kind'] == 'sample-context')
        at=next(t for t in w['targets'] if t['identity']==context['target'])
        bt=next(t for t in n['targets'] if t['identity']==context['target'])
        origins=(sample_anchor(at),sample_anchor(bt))
        dpr=fixture['viewport']['dpr']
        guard=int(context['guard_px'])
        required=union(relative(at['bounds'],origins[0]),relative(bt['bounds'],origins[1]))
        if required['height']>fixture['viewport']['height']*.75:
            # Document tiles have a document clip. A window-layer popup can
            # paint beyond that clip and moves with its trigger during a sweep.
            # Its complete paint and guard therefore come from the primary pair.
            web_rows, web_stack = _web_paint_inventory(w, origins[0], dpr)
            web_rows = _web_shaped_layers(web_rows, glyph_priors.get('web_shaped_clusters'))
            native_rows,_=_native_paint_inventory(n,origins[1],dpr)
            web_sample_root = web_sample_paint_root(web_stack, context['target'])
            if web_sample_root is None:
                raise RunError(4, 'capture-coverage', 'tiled Web context lacks its actual sample paint root')
            overlay=[]
            for row in (*web_rows,*native_rows):
                if _is_window_paint(row, web_sample_root):
                    overlay.append(_support(row))
                else:
                    required=union(required,_support(row))
            sides=(web['context_tiles'].get(step,[]),native['context_tiles'].get(step,[]))
            regions=_context_tile_pairs(n,w,sides,context,directories,image_module,color,dpr,physical_box(required,dpr,guard))
            if not regions:
                raise RunError(4,'capture-coverage','long context has no actual viewport tiles')
            by_target=({t['identity']:t for t in w['targets']},{t['identity']:t for t in n['targets']})
            for roi in declaration['rois']:
                if roi['kind']!='popup':
                    continue
                identity=roi['target']
                overlay.extend(relative(targets[identity]['bounds'],origin)
                               for targets,origin in zip(by_target,origins,strict=True))
                guard=max(guard,int(roi['guard_px']))
            if overlay:
                regions.append((n,w,images,origins,physical_box(reduce(union,overlay),dpr,guard)))
        else:
            regions=[]
        destination = Path(directories['native']).parent / 'comparison' / str(checkpoint_index)
        destination.mkdir(parents=True)
        try:
            if regions:
                crops_to_write=[(f'tile-{index}-diff.png',_crop_pair_box(frames,box,tile_origins,dpr))
                                for index,(_,_,frames,tile_origins,box) in enumerate(regions)]
            else:
                crops_to_write=[('diff.png',_crop_pair(images,at['bounds'],bt['bounds'],origins,dpr,guard))]
        except ProtocolError as error:
            raise RunError(4,'capture-coverage','full context or window-layer popup plus guard was not captured') from error
        for filename,(crops,size,_) in crops_to_write:
            diff=bytes(abs(x-y) if index%4!=3 else 255 for index,(x,y) in enumerate(zip(*crops)))
            image_module.frombytes('RGBA',size,diff).save(destination/filename)
        errors, measured = compare_checkpoint(case, declaration, n, w, images, thresholds, color,
                                              glyph_priors=glyph_priors,context_tiles=regions,
                                              shape_witnesses=shape_witnesses)
        failures.extend(errors)
        measurements[step] = measured
    return failures, {'bindings': expected, 'thresholds': thresholds, 'checkpoints': measurements}
