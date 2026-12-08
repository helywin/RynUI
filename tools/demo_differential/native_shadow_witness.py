"""Hidden native readback of rounded focus, shadows and opacity groups."""
import hashlib
import math
import struct
import sys
import uuid

from .adapters import process
from .protocol import ProtocolError, read


def read_opaque_control(output, process_dir, request, request_path, manifest, binary, *, launcher=()):
    from .calibration import sha
    from .device_metrics import stable_device_metrics

    record = read(output / 'stream-0.json')
    launch = read(process_dir / 'launch.json')
    provenance = record['provenance']
    environment = manifest['environment']
    capture = record['capture']
    metrics = stable_device_metrics(provenance['metrics'])
    width, height = metrics['pixel_width'], metrics['pixel_height']
    dpr = metrics['dpr']
    expected_argv = list(map(str,(*launcher,binary,'--request',request_path,'--output',output)))
    worker = record['process']
    launcher_pid = launch.get('pid')
    worker_pid = worker.get('pid')
    launched = (all(type(pid) is int and pid>0 for pid in (launcher_pid,worker_pid)) and
                (launcher_pid in worker.get('ancestry',()) if launcher else worker_pid==launcher_pid))
    if (type(width) is not int or type(height) is not int or
            record.get('complete') is not True or record.get('side') != 'native' or
            record.get('sample_ordinal') != 0 or record.get('nonce') != f"{request['nonce']}-0" or
            record.get('request_sha256') != sha(request_path) or
            record['process'].get('launch_id') != request['process_launch_id'] or
            launch.get('launch_id') != request['process_launch_id'] or not launched or
            launch.get('argv') != expected_argv or
            provenance.get('binary_sha256') != sha(binary) or provenance.get('binding') != manifest['binding'] or
            any(provenance.get(key) != environment['native'][key] for key in ('backend','gpu','shader','preset','configuration')) or
            metrics != environment['metrics'] or provenance.get('shape_rasterizer') != 'skia-rounded-coverage' or
            capture.get('framebuffer_format') != 'BGRA8_UNORM' or capture.get('source_channel_order') != 'BGRA' or
            capture.get('color_profile') != 'native-encoded-SDR' or capture.get('dpr') != dpr or
            (capture.get('width'),capture.get('height')) != (width,height) or capture.get('clear_rgba') != [1]*4 or
            capture.get('fence_completed') is not True or capture.get('readback_id') != capture.get('fence_id') or
            type(capture.get('fence_id')) is not int or capture['fence_id'] <= 0 or
            capture.get('raw') != 'capture-0.rgba' or capture.get('raw_alpha_min') != 255):
        raise ProtocolError('hidden native readback differs from its launched source or device')
    raw = (output / 'capture-0.rgba').read_bytes()
    if len(raw) != width*height*4 or hashlib.sha256(raw).hexdigest() != capture.get('raw_sha256'):
        raise ProtocolError('hidden native RGBA bytes differ from the readback')
    return record,raw


def read_shadow_plane(output, process_dir, request, request_path, manifest, binary, aperture, caster,
                      *, include_caster=False):
    record,raw = read_opaque_control(output,process_dir,request,request_path,manifest,binary)
    capture = record['capture']
    width,height,dpr = (capture[key] for key in ('width','height','dpr'))
    commands = record['submitted_commands']
    cells = request['cells']
    controls = record['controls']
    expected = [('quad',1)]
    command_indices = []
    for cell in cells:
        kind,count = expected[-1]
        if kind == 'rounded_effect':
            expected[-1] = kind,count+1
        else:
            expected.append(('rounded_effect',1))
        command_indices.append(len(expected)-1)
        if not cell.get('omit_caster_fill'):
            expected.append(('quad',1))
    if [row['source'].get('packed_index') for row in controls]!=list(range(len(cells))):
        raise ProtocolError('hidden native shadows did not retain their paint order')
    if [(row['kind'],row['instance_count']) for row in commands] != expected:
        raise ProtocolError('hidden native shadow command sequence changed')
    for cell,row,command in zip(cells,controls,command_indices,strict=True):
        _verify_shadow_control(cell,row,commands,command)
    if include_caster and (controls[-1]['source']['occluding_fill'].get('actual_shape') != caster or
                          controls[-1]['source']['occluding_fill'].get('radius') != cells[-1]['radius']):
        raise ProtocolError('hidden native popup fill geometry differs')

    left,top,span,rows = aperture
    x,y,w,h = (caster[key]*dpr for key in ('x','y','width','height'))
    plane = bytearray(4*span*rows)
    # An isolated group contains no caster fill. Its measured knockout exposes
    # shadow samples even inside the bounding rectangle of rounded corners.
    interleaved_caster = not include_caster and any(
        cell['rect'] == caster and not cell.get('omit_caster_fill') for cell in cells)
    for py in range(max(top,0),min(top+rows,height)):
        dy = (py-top)*span
        if not interleaved_caster or py+1<=y or py>=y+h:
            ranges = (range(max(left,0),min(left+span,width)),)
        else:
            ranges = (range(max(left,0),min(left+span,width,math.floor(x))),
                      range(max(left,0,math.ceil(x+w)),min(left+span,width)))
        for columns in ranges:
            if columns:
                first = columns.start
                end = columns.stop
                at = 4*(dy+first-left)
                plane[at:at+4*(end-first)] = raw[4*(py*width+first):4*(py*width+end)]
    return bytes(plane)


def _verify_shadow_control(cell, row, commands, command):
    from .calibration import verify_native_control_geometry

    verify_native_control_geometry(cell,row,commands)
    source = row['source']
    shadow = cell['shadow']
    fill = source.get('occluding_fill')
    if (row.get('identity') != cell['identity'] or row.get('rect') != cell['rect'] or
            source.get('radius') != cell['radius'] or source.get('foreground') != shadow['rgb'] or
            struct.pack('<f',source['alpha']) != struct.pack('<f',shadow['alpha']) or
            any(source[key] != shadow[key] for key in ('offset','blur','spread')) or source.get('effect_kind') != 6 or
            source.get('paint_opacity') != 1 or source.get('packed_index_commands') != [command] or
            source.get('caster_knockout') is not True or source.get('caster_inset') != 1 or
            source.get('caster_filter') != 1 or source.get('translation') != [0,0] or
            (fill is None) != bool(cell.get('omit_caster_fill')) or
            (fill is not None and (fill.get('foreground') != [255]*3 or fill.get('alpha') != 1))):
        raise ProtocolError('hidden native shadow material or order differs')


def _shadow_cells(layers, backdrop):
    return [dict(identity=f'shadow-{index}',kind='shadow',alpha=1,background=list(backdrop),foreground=list(rgb),
                 radius=radius,rect=rect,occluding_fill=dict(alpha=1,rgb=[255]*3),
                 shadow=dict(alpha=alpha,blur=blur,offset=[ox,oy],rgb=list(rgb),spread=spread))
            for index,(rect,radius,(ox,oy,blur,spread,alpha),rgb) in enumerate(layers)]


def capture_shadow_plane(manifest, root, binary, caster, radius, shadows, aperture, backdrop, *, halo=None,
                         include_caster=False, grouped=False):
    from .calibration import KIND, request_bytes

    launch_id = uuid.uuid4().hex
    work = root / 'out/demo-differential/native-shadow-witnesses' / launch_id
    work.mkdir(parents=True)
    request_path, output = work / 'request.json', work / 'output'
    environment = manifest['environment']
    metrics = environment['metrics']
    capture = environment['native_capture']
    layers = [(caster,radius,(ox,oy,blur,spread,alpha),(0,0,0)) for ox,oy,blur,spread,alpha in shadows]
    if halo is not None:
        layers.insert(0,halo)
    cells = _shadow_cells(layers,backdrop)
    if include_caster:
        for cell in cells[:-1]:
            cell['omit_caster_fill'] = True
    elif grouped:
        for cell in cells[len(cells)-len(shadows):]:
            cell['omit_caster_fill'] = True
    request = dict(schema_version=1,calibration_kind=KIND,nonce=uuid.uuid4().hex,process_launch_id=launch_id,
                   side='native',partition='train',board='train',fault='none',restart=False,repetitions=1,
                   actual_dpr=metrics['dpr'],font_files=[],binding=manifest['binding'],cells=cells,
                   panels=[dict(x=0,y=0,width=metrics['logical_width'],height=metrics['logical_height'],rgb=list(backdrop))],
                   clear_rgba=[1]*4,raster_policy=capture['font_raster_policies'][0],shape_rasterizer='skia-rounded-coverage')
    request_path.write_bytes(request_bytes(request))
    process([binary,'--request',request_path,'--output',output],work/'process',60,launch_id=launch_id)
    return read_shadow_plane(output,work/'process',request,request_path,manifest,binary,aperture,caster,
                             include_caster=include_caster)


def _opacity_palette_cells(*, transparent_ink=False):
    if transparent_ink:
        samples = [((0,)*3, (255-level)/255) for level in range(256)]
    else:
        colors = [(level,)*3 for level in range(256)]
        colors += [(0, 128, 255), (238, 19, 139), (93, 203, 17)]
        samples = [(rgb, 1) for rgb in colors]
    return [dict(identity=f'opacity-{index}',kind='fill',rgb=list(rgb),source_alpha=alpha,
                 rect=dict(x=8+8*(index%16),y=8+8*(index//16),width=8,height=8))
            for index,(rgb,alpha) in enumerate(samples)]


def capture_opacity_palette(manifest, root, binary, activation, *, transparent_ink=False):
    from .calibration import KIND, request_bytes

    launch_id = uuid.uuid4().hex
    work = root / 'out/demo-differential/native-opacity-palette' / launch_id
    work.mkdir(parents=True)
    request_path,output = work/'request.json',work/'output'
    environment = manifest['environment']
    capture = environment['native_capture']
    request = dict(schema_version=1,calibration_kind=KIND,nonce=uuid.uuid4().hex,process_launch_id=launch_id,
                   side='native',partition='train',board='train',fault='none',restart=False,repetitions=1,
                   actual_dpr=environment['metrics']['dpr'],font_files=[],binding=manifest['binding'],
                   cells=_opacity_palette_cells(transparent_ink=transparent_ink),panels=[],opacity_palette=activation,
                   clear_rgba=[1]*4,raster_policy=capture['font_raster_policies'][0],shape_rasterizer='skia-rounded-coverage')
    request_path.write_bytes(request_bytes(request))
    process([binary,'--request',request_path,'--output',output],work/'process',60,launch_id=launch_id)
    record,raw = read_opaque_control(output,work/'process',request,request_path,manifest,binary)
    return opacity_codes(request,record,raw,transparent_ink=transparent_ink)


def capture_svg_alpha_codes(manifest, root, binary, *, opacity, backdrop=255):
    from .calibration import KIND, request_bytes, verify_native_control_geometry

    def f32(value):
        return struct.unpack('<f', struct.pack('<f', value))[0]

    work = root/'out/demo-differential/native-svg-alpha'/uuid.uuid4().hex
    work.mkdir(parents=True)
    request_path, output = work/'request.json', work/'output'
    cells = [dict(identity=f'ink-{value}',kind='alpha',rgb=[0]*3,radius=0,
                  rect=dict(x=40+value%16*14,y=40+value//16*14,width=8,height=8),
                  source_alpha=f32(f32(opacity)*f32(value*f32(1/255)))) for value in range(256)]
    environment = manifest['environment']
    capture = environment['native_capture']
    metrics = environment['metrics']
    panels = [] if backdrop == 255 else [dict(x=0,y=0,width=metrics['logical_width'],
                                               height=metrics['logical_height'],rgb=[backdrop]*3)]
    request = dict(schema_version=1,calibration_kind=KIND,nonce=uuid.uuid4().hex,process_launch_id=work.name,
                   side='native',partition='train',board='train',fault='none',restart=False,repetitions=1,
                   actual_dpr=1.5,font_files=[],binding=manifest['binding'],cells=cells,panels=panels,clear_rgba=[1]*4,
                   raster_policy=capture['font_raster_policies'][0],shape_rasterizer='skia-rounded-coverage')
    request_path.write_bytes(request_bytes(request))
    process([binary,'--request',request_path,'--output',output],work/'process',60,launch_id=work.name)
    record, raw = read_opaque_control(output,work/'process',request,request_path,manifest,binary)
    commands = record['submitted_commands']
    planned = ([('quad',0,1)] if panels else []) + [('rounded_effect',0,256)]
    if ([(row['kind'],row['first_instance'],row['instance_count']) for row in commands] != planned or
            len(record['controls']) != 256):
        raise ProtocolError('native SVG alpha controls have a different draw sequence')
    width = record['capture']['width']
    codes = []
    for index,(cell,observed) in enumerate(zip(cells,record['controls'],strict=True)):
        verify_native_control_geometry(cell,observed,commands)
        source = observed['source']
        if (observed['identity'] != cell['identity'] or source.get('effect_kind') != 0 or
                source.get('foreground') != [0]*3 or source.get('radius') != 0 or source.get('translation') != [0,0] or
                source.get('packed_index') != index or source.get('packed_index_commands') != [len(panels)] or
                source.get('paint_opacity') != 1 or f32(source['source_alpha']) != cell['source_alpha']):
            raise ProtocolError('native SVG alpha control differs from its source')
        x,y = (round((cell['rect'][axis]+4)*1.5) for axis in ('x','y'))
        at = 4*(y*width+x)
        pixel = raw[at:at+4]
        if len(pixel)!=4 or pixel[3]!=255 or len(set(pixel[:3]))!=1 or pixel!=raw[at+4:at+8]:
            raise ProtocolError('native SVG alpha control is not opaque uniform gray')
        codes.append(pixel[0])
    if (codes[0]!=backdrop or codes[-1]!=round(backdrop*(1-opacity)) or
            any(first-second not in (0,1) for first,second in zip(codes,codes[1:]))):
        raise ProtocolError('native SVG alpha codes do not span the declared SDR transfer')
    return bytes(codes)


def capture_button_outline(manifest, root, binary, width, height, radius, color=(64,150,255), *, layout_offset=None):
    from .calibration import KIND, request_bytes, verify_native_control_geometry

    work = root/'out/demo-differential/native-button-outlines'/uuid.uuid4().hex
    work.mkdir(parents=True)
    request_path,output = work/'request.json',work/'output'
    x,y = layout_offset or (0,0)
    geometry = dict(x=80+x,y=40+y,width=width,height=height)
    displaced = layout_offset is not None or color == (217,)*3
    offset = [0,2] if displaced else [0,0]
    shadow = geometry if displaced else dict(geometry,y=geometry['y']+2)
    shadow_args = dict(shadow_offset=offset) if displaced else {}
    cells = [dict(identity='shadow',kind='alpha',rgb=[0]*3,source_alpha=.02,radius=radius,rect=shadow,**shadow_args),
             dict(identity='fill',kind='round',rgb=[255]*3,radius=radius,rect=geometry),
             dict(identity='border',kind='border',rgb=list(color),radius=radius,rect=geometry)]
    launch_id = work.name
    capture = manifest['environment']['native_capture']
    request = dict(schema_version=1,calibration_kind=KIND,nonce=uuid.uuid4().hex,process_launch_id=launch_id,
                   side='native',partition='train',board='train',fault='none',restart=False,repetitions=1,
                   actual_dpr=1.5,font_files=[],binding=manifest['binding'],cells=cells,panels=[],
                   clear_rgba=[1]*4,raster_policy=capture['font_raster_policies'][0],shape_rasterizer='skia-rounded-coverage')
    request_path.write_bytes(request_bytes(request))
    process([binary,'--request',request_path,'--output',output],work/'process',60,launch_id=launch_id)
    record,raw = read_opaque_control(output,work/'process',request,request_path,manifest,binary)
    commands = record['submitted_commands']
    if ([(row['kind'],row['first_instance'],row['instance_count']) for row in commands]!=
            [('rounded_effect',0,1),('quad',0,1),('rounded_effect',1,1)] or len(record['controls'])!=3):
        raise ProtocolError('native button outline has a different draw sequence')
    for index,(cell,observed) in enumerate(zip(cells,record['controls'],strict=True)):
        verify_native_control_geometry(cell,observed,commands)
        source = observed['source']
        key = 'primitive_index' if index==1 else 'packed_index'
        if (observed.get('identity')!=cell['identity'] or observed.get('kind')!=cell['kind'] or
                observed.get('rect')!=cell['rect'] or source.get('foreground')!=cell['rgb'] or
                source.get('radius')!=radius or source.get('translation')!=[0,0] or
                struct.pack('<f',source['source_alpha'])!=struct.pack('<f',cell.get('source_alpha',1)) or
                source.get(key+'_commands')!=[index] or source.get('paint_opacity')!=1 or
                (index==0 and (source.get('effect_kind')!=0 or source.get('offset')!=offset)) or
                (index==1 and source.get('clip_kind')!='viewport')):
            raise ProtocolError('native button outline differs from its independent source')
    pixel_width = record['capture']['width']
    left,top = math.floor(geometry['x']*1.5),math.floor(geometry['y']*1.5)
    span = math.ceil((geometry['x']+width)*1.5)-left
    lines = math.ceil((geometry['y']+height+2)*1.5)-top
    result = bytearray()
    for y in range(top,top+lines):
        at = 4*(y*pixel_width+left)
        row = raw[at:at+4*span]
        if len(row)!=4*span or any(alpha!=255 for alpha in row[3::4]):
            raise ProtocolError('native button outline readback omitted opaque pixels')
        for i in range(0,len(row),4):
            result.extend(row[i:i+3])
    return bytes(result),span,lines


def capture_rounded_outline(manifest, root, binary, bounds, radius, *, focus, popup=()):
    from .calibration import KIND, request_bytes, verify_native_control_geometry

    work = root/'out/demo-differential/native-outline-witnesses'/uuid.uuid4().hex
    work.mkdir(parents=True)
    request_path,output = work/'request.json',work/'output'
    left,top,w,h = (bounds[key] for key in ('x','y','width','height'))
    inset = dict(x=left+.5,y=top+.5,width=w-1,height=h-1)
    if focus:
        halo = dict(alpha=.1,blur=0,offset=[0,0],rgb=[5,145,255],spread=2)
        face = dict(identity='halo',kind='shadow',rect=bounds,radius=radius,foreground=halo['rgb'],
                    background=[255]*3,focus_centerline=True,occluding_fill=dict(alpha=1,rgb=[255]*3),shadow=halo)
        edge = [22,119,255]
    else:
        face = dict(identity='face',kind='alpha',rect=inset,radius=radius-.5,rgb=[255]*3)
        edge = [217]*3
    cells = [face,dict(identity='border',kind='border',rect=bounds,radius=radius,rgb=edge)]
    cells.extend(_shadow_cells(popup,(255,)*3))
    environment = manifest['environment']
    capture = environment['native_capture']
    dpr = environment['metrics']['dpr']
    request = dict(schema_version=1,calibration_kind=KIND,nonce=uuid.uuid4().hex,process_launch_id=work.name,
                   side='native',partition='train',board='train',fault='none',restart=False,repetitions=1,
                   actual_dpr=dpr,font_files=[],binding=manifest['binding'],cells=cells,panels=[],clear_rgba=[1]*4,
                   raster_policy=capture['font_raster_policies'][0],shape_rasterizer='skia-rounded-coverage')
    request_path.write_bytes(request_bytes(request))
    launcher = ()
    if environment['native']['platform']=='linux':
        launcher = (sys.executable,'-B',root/'tools/run_background_wayland.py','--log-dir',work/'wayland',
                    '--timeout','60','--')
    process([*launcher,binary,'--request',request_path,'--output',output],work/'process',80 if launcher else 60,
            launch_id=work.name)
    record,raw = read_opaque_control(output,work/'process',request,request_path,manifest,binary,launcher=launcher)
    commands = record['submitted_commands']
    lower_count = 3 if focus else 2
    order = [('rounded_effect',0,lower_count+bool(popup))]
    for index in range(len(popup)):
        if index:
            order.append(('rounded_effect',lower_count+index,1))
        order.append(('quad',index,1))
    if (len(record['controls'])!=len(cells) or
            [(p['kind'],p['first_instance'],p['instance_count']) for p in commands]!=order):
        raise ProtocolError('outline readback has a different source order')
    body,border,*popup_controls = record['controls']
    verify_native_control_geometry(cells[1],border,commands)
    for i,(cell,row) in enumerate(zip(cells[2:],popup_controls,strict=True)):
        _verify_shadow_control(cell,row,commands,2*i)
    outline = border['source']
    material = body['source']
    if focus:
        fill = material['occluding_fill']
        if (material.get('radius')!=radius or material.get('caster_inset')!=1 or
                material.get('caster_filter')!=1 or material.get('caster_knockout') is not True or
                material.get('offset')!=[0,0] or material.get('blur')!=0 or material.get('spread')!=2 or
                struct.pack('<f',material['source_alpha'])!=struct.pack('<f',.1) or fill.get('actual_shape')!=inset):
            raise ProtocolError('focus readback differs from the measured halo')
        sources = ((material,6,halo['rgb']), (fill,0,[255]*3), (outline,2,edge))
    else:
        verify_native_control_geometry(face,body,commands)
        fill = material
        sources = ((fill,0,[255]*3), (outline,2,edge))
    if (any(row.get('identity')!=cell['identity'] or row.get('kind')!=cell['kind'] or row.get('rect')!=cell['rect']
            for row,cell in zip((body,border),cells[:2],strict=True)) or
            fill.get('radius')!=radius-.5 or fill.get('source_alpha')!=1 or outline.get('source_alpha')!=1 or
            any(source.get('packed_index')!=i or source.get('packed_index_commands')!=[0] or
                source.get('paint_opacity')!=1 or source.get('translation')!=[0,0] or
                source.get('effect_kind')!=kind or source.get('foreground')!=color
                for i,(source,kind,color) in enumerate(sources))):
        raise ProtocolError('outline readback differs from the measured fill or border')
    display = record['capture']
    guard = 2 if focus else 0
    x,y,width,height = (round(v*dpr) for v in (left-guard,top-guard,w+2*guard,h+2*guard))
    stride = display['width']
    if not (0<=x and x+width<=stride and 0<=y and y+height<=display['height']):
        raise ProtocolError('outline readback exceeds the viewport')
    rgb = bytearray()
    for line in range(y,y+height):
        start = 4*(line*stride+x)
        row = raw[start:start+4*width]
        if len(row)!=4*width or any(alpha!=255 for alpha in row[3::4]):
            raise ProtocolError('outline readback omitted opaque pixels')
        for i in range(0,len(row),4):
            rgb.extend(row[i:i+3])
    return bytes(rgb),width,height


def opacity_codes(request, record, raw, *, transparent_ink=False):
    capture = record['capture']
    comp = record.get('opacity_palette',{})
    width,height = capture['width'],capture['height']
    dpr = capture['dpr']
    commands = record['submitted_commands']
    activation = request['opacity_palette']
    cells = _opacity_palette_cells(transparent_ink=transparent_ink)
    if (type(activation) not in (int,float) or not 0 < activation < 1 or
            dpr!=request['actual_dpr'] or comp.get('opacity_group') is not True or
            struct.pack('<f',comp.get('activation',0))!=struct.pack('<f',activation) or
            comp.get('scene_revision')!=capture['native_receipt']['scene_revision'] or
            comp.get('clip')!=dict(x=0,y=0,width=width/dpr,height=height/dpr) or
            comp.get('operations')!=[[1,0,0,0],[0,0,1,0],[2,0,0,0]] or len(commands)!=1 or
            commands[0].get('kind')!='quad' or commands[0].get('first_instance')!=0 or
            commands[0].get('instance_count')!=len(cells) or request['cells']!=cells or
            len(record['controls'])!=len(cells) or raw[:4]!=b'\xff'*4):
        raise ProtocolError('native opacity palette was not drawn in one admitted composition group')
    result = []
    for index,(cell,row) in enumerate(zip(cells,record['controls'],strict=True)):
        source = row['source']
        if (row.get('kind')!='fill' or row.get('identity')!=cell['identity'] or row.get('rect')!=cell['rect']
                or source.get('foreground')!=cell['rgb'] or source.get('primitive_index')!=index or
                source.get('primitive_index_commands')!=[0] or source.get('translation')!=[0,0]
                or struct.pack('<f',source.get('source_alpha',-1))!=struct.pack('<f',cell['source_alpha'])
                or source.get('paint_opacity')!=1 or source.get('radius')!=0
                or source.get('clip_kind')!='viewport'):
            raise ProtocolError('native opacity palette color or command differs from its source')
        x,y = (round((cell['rect'][axis]+4)*dpr) for axis in ('x','y'))
        at = 4*(y*width+x)
        pixel = raw[at:at+4]
        if not (0<=x<width-1 and 0<=y<height) or len(pixel)!=4 or pixel[3]!=255 or raw[at+4:at+8]!=pixel:
            raise ProtocolError('native opacity palette does not contain its opaque uniform sample')
        result.append(tuple(pixel[:3]))
    grayscale = tuple(result[:256])
    if (any(abs(code-255*(1-activation))>.5+2**-12 for code in grayscale[0]) or
            grayscale[-1]!=(255,)*3 or any(not 0<=b-a<=1 for first,second in zip(grayscale,grayscale[1:])
                                           for a,b in zip(first,second,strict=True))):
        raise ProtocolError('native opacity palette does not match its bounded SDR endpoints')
    if any(pixel!=tuple(grayscale[value][channel] for channel,value in enumerate(cell['rgb']))
           for cell,pixel in zip(cells[256:],result[256:],strict=True)):
        raise ProtocolError('native opacity palette does not reconstruct independent mixed RGB controls')
    if transparent_ink and any(len(set(pixel))!=1 for pixel in grayscale):
        raise ProtocolError('native transparent black ink control is not neutral')
    return grayscale
