"""Hidden D3D12 readback of black shadow apertures over an opaque color."""
import hashlib
import math
import struct
import uuid

from .adapters import process
from .protocol import ProtocolError, read


def read_shadow_plane(output, process_dir, request, request_path, manifest, binary, aperture, caster):
    from .calibration import sha, verify_native_control_geometry
    from .device_metrics import stable_device_metrics

    record = read(output / 'stream-0.json')
    launch = read(process_dir / 'launch.json')
    provenance = record['provenance']
    environment = manifest['environment']
    capture = record['capture']
    metrics = stable_device_metrics(provenance['metrics'])
    width, height = metrics['pixel_width'], metrics['pixel_height']
    dpr = metrics['dpr']
    expected_argv = list(map(str,(binary,'--request',request_path,'--output',output)))
    if (type(width) is not int or type(height) is not int or
            record.get('complete') is not True or record.get('side') != 'native' or
            record.get('sample_ordinal') != 0 or record.get('nonce') != f"{request['nonce']}-0" or
            record.get('request_sha256') != sha(request_path) or
            record['process'].get('launch_id') != request['process_launch_id'] or
            launch.get('launch_id') != request['process_launch_id'] or record['process'].get('pid') != launch.get('pid') or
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
        raise ProtocolError('hidden native shadow readback differs from its launched source or device')
    raw = (output / 'capture-0.rgba').read_bytes()
    if len(raw) != width*height*4 or hashlib.sha256(raw).hexdigest() != capture.get('raw_sha256'):
        raise ProtocolError('hidden native shadow RGBA bytes differ from the readback')
    commands = record['submitted_commands']
    if ([command['kind'] for command in commands] != ['quad'] + ['rounded_effect','quad']*len(request['cells']) or
            any(command['instance_count'] != 1 for command in commands)):
        raise ProtocolError('hidden native shadow command sequence changed')
    for index,(cell,row) in enumerate(zip(request['cells'],record['controls'],strict=True)):
        verify_native_control_geometry(cell,row,commands)
        source = row['source']
        shadow = cell['shadow']
        if (row.get('identity') != cell['identity'] or row.get('rect') != caster or source.get('radius') != cell['radius'] or
                source.get('foreground') != [0]*3 or struct.pack('<f',source['alpha']) != struct.pack('<f',shadow['alpha']) or
                any(source[key] != shadow[key] for key in ('offset','blur','spread')) or source.get('effect_kind') != 6 or
                source.get('paint_opacity') != 1 or source.get('packed_index_commands') != [2*index+1] or
                source['occluding_fill'].get('foreground') != [255]*3 or source['occluding_fill'].get('alpha') != 1):
            raise ProtocolError('hidden native shadow material or order differs')

    left,top,span,rows = aperture
    x,y,w,h = (caster[key]*dpr for key in ('x','y','width','height'))
    plane = bytearray(4*span*rows)
    # The calibration board interleaves white caster fills. Outside their
    # guarded aperture the only possible paint is the ordered black shadows.
    for py in range(max(top,0),min(top+rows,height)):
        dy = (py-top)*span
        if py+2<=y or py>=y+h+1:
            ranges = (range(max(left,0),min(left+span,width)),)
        else:
            ranges = (range(max(left,0),min(left+span,width,math.floor(x-1))),
                      range(max(left,0,math.ceil(x+w+1)),min(left+span,width)))
        for columns in ranges:
            if columns:
                first = columns.start
                end = columns.stop
                at = 4*(dy+first-left)
                plane[at:at+4*(end-first)] = raw[4*(py*width+first):4*(py*width+end)]
    return bytes(plane)


def capture_shadow_plane(manifest, root, binary, caster, radius, shadows, aperture, backdrop):
    from .calibration import KIND, request_bytes

    launch_id = uuid.uuid4().hex
    work = root / 'out/demo-differential/native-shadow-witnesses' / launch_id
    work.mkdir(parents=True)
    request_path, output = work / 'request.json', work / 'output'
    environment = manifest['environment']
    metrics = environment['metrics']
    capture = environment['native_capture']
    cells = [dict(identity=f'shadow-{index}',kind='shadow',alpha=1,background=list(backdrop),foreground=[0]*3,
                  radius=radius,rect=caster,occluding_fill=dict(alpha=1,rgb=[255]*3),
                  shadow=dict(alpha=alpha,blur=blur,offset=[ox,oy],rgb=[0]*3,spread=spread))
             for index,(ox,oy,blur,spread,alpha) in enumerate(shadows)]
    request = dict(schema_version=1,calibration_kind=KIND,nonce=uuid.uuid4().hex,process_launch_id=launch_id,
                   side='native',partition='train',board='train',fault='none',restart=False,repetitions=1,
                   actual_dpr=metrics['dpr'],font_files=[],binding=manifest['binding'],cells=cells,
                   panels=[dict(x=0,y=0,width=metrics['logical_width'],height=metrics['logical_height'],rgb=list(backdrop))],
                   clear_rgba=[1]*4,raster_policy=capture['font_raster_policies'][0],shape_rasterizer='skia-rounded-coverage')
    request_path.write_bytes(request_bytes(request))
    process([binary,'--request',request_path,'--output',output],work/'process',60,launch_id=launch_id)
    return read_shadow_plane(output,work/'process',request,request_path,manifest,binary,aperture,caster)
