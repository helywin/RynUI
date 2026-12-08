"""Controls for source-bound rounded edges outside the analytic diagonal."""
import base64
import hashlib
from copy import deepcopy
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))

from demo_differential import comparison
from demo_differential.adapters import RunError
from demo_differential.comparison import _layer_coverage
from demo_differential.native_shadow_witness import read_shadow_plane
from demo_differential.protocol import ProtocolError
from demo_differential.shape_blend_witness import (
    _bind_focus_outline_readback, _bind_focus_popup_shadow, _bind_shadowed_outline, _isolated_opacity_stacks, _observed_outline,
    _overlapping_popup_shadow_pixels, _samples, _stacks, bind_blends, verified_blend,
)
from demo_differential.shape_witness import (
    ShapeWitnesses, _placed_outline_witness, edge_samples, locked_edge_value, placed_caster_witness,
    shape_request, shadow_group_request,
)


def native_outline():
    return dict(kind='outline', side='native', bounds=dict(x=1, y=133, width=258, height=30),
                width=1, offset_width=0, radii=5, alpha=1, opacity=1, color=(250/255, 173/255, 20/255))


class RoundedWitnessTests(unittest.TestCase):
    def test_placed_shadows_require_the_same_device_phase_and_source(self):
        metrics = dict(dpr=1.5,pixel_width=240,pixel_height=180)
        surface = dict(x=10,y=13,width=120,height=80)
        caster = dict(x=20,y=24,width=100,height=60)
        style = {'box-shadow': 'rgba(0, 0, 0, 0.08) 0px 6px 16px 0px'}
        placement = dict(bounds=surface,scale=[1.5,1.5],translation=[0,.5])
        control = dict(source='independent Chromium placed shadow',caster=caster,radius=8,
                       shadow=style['box-shadow'],placement=placement,png='rgb8',sha256='digest')
        group = dict(layer_id='2',bounds=caster,radius=8,white_fill_command=23,compositor_bounds=surface,
                     raster_placement=placement,placed_shadow_control=control)
        source = dict(backend_node_id=32,style=style,isolated_shadow_group=group)
        decoder = object()
        local = {**caster,'x': -2, 'y': 160}
        with patch('demo_differential.shape_witness._placed_shadow_pixels',return_value=b'\xec'*(150*90*3)) as read:
            self.assertEqual(placed_caster_witness(decoder,source,local,metrics),
                             (b'\x13'*(150*90),150,90,(-3,240)))
            read.assert_called_once_with(decoder,'rgb8','digest',(240,180),(30,36,180,126))
        wrong = {**control,'placement':dict(placement,translation=[0,0])}
        with self.assertRaisesRegex(ProtocolError,'disagrees with actual compositor'):
            placed_caster_witness(decoder,{**source,'isolated_shadow_group':{**group,'placed_shadow_control':wrong}},local,metrics)
        group['placed_shadow_control'] = wrong
        group['raster_placement'] = wrong['placement']
        with self.assertRaisesRegex(ProtocolError,'lost its measured pixel phase'):
            placed_caster_witness(decoder,source,local,metrics)

        child = dict(x=24,y=54,width=90,height=24)
        nested = dict(bounds=child,radius=6,stroke=1,color=[217]*3,shadow='rgba(0, 0, 0, 0.02) 0px 2px 0px 0px')
        outline = dict(layer_id='2',bounds=child,geometry=nested,popup_backdrop=dict(node=32,last_command=31),
                       placed_shadow_control={**control,'outline':nested})
        node = dict(opaque_outline_surface=outline,style={'box-shadow': nested['shadow']})
        group['raster_placement'] = placement
        inventory = [dict(kind='fill',source=source)]
        stack = ({'offset': [0,2]}, {'source': node}, {})
        with patch('demo_differential.shape_witness._placed_shadow_pixels',return_value=b'\xfa'*(135*39*3)) as read:
            self.assertEqual(_placed_outline_witness(decoder,stack,inventory,metrics),(b'\xfa'*(135*39*3),135,39))
            read.assert_called_once_with(decoder,'rgb8','digest',(240,180),(36,81,171,120))
        outline['popup_backdrop']['last_command'] = 22
        with self.assertRaisesRegex(ProtocolError,'outside its measured shadow surface or paint order'):
            _placed_outline_witness(decoder,stack,inventory,metrics)

    def test_isolated_group_keeps_actual_samples_inside_the_caster_rectangle(self):
        caster = dict(x=2, y=2, width=4, height=4)
        raw = bytes((240, 240, 240, 255)) * 64
        draw_start = [{'kind': 'quad', 'instance_count': 1}, {'kind': 'rounded_effect', 'instance_count': 2}]
        controls = [{'source': {'packed_index': index}} for index in range(2)]
        capture = {'width': 8, 'height': 8, 'dpr': 1}
        with patch('demo_differential.native_shadow_witness._verify_shadow_control'):
            for has_fill in (False, True):
                with self.subTest(has_fill=has_fill):
                    cells = [{'rect': caster, 'omit_caster_fill': True},
                             {'rect': caster, 'omit_caster_fill': not has_fill}]
                    commands = draw_start + ([{'kind': 'quad', 'instance_count': 1}] if has_fill else [])
                    receipt = dict(capture=capture, submitted_commands=commands, controls=controls)
                    with patch('demo_differential.native_shadow_witness.read_opaque_control',
                               return_value=(receipt, raw)):
                        result = read_shadow_plane(None, None, {'cells': cells}, None, None, None, (0, 0, 8, 8), caster)
                    corner = (2 * 8 + 2) * 4
                    self.assertEqual(result[:4], raw[:4])
                    self.assertEqual(result[corner:corner+4], bytes(4) if has_fill else raw[corner:corner+4])

    def test_mask_limit_counts_the_physical_mask_and_its_guard(self):
        native = native_outline()
        native['bounds'] = dict(native['bounds'],width=338)
        web = dict(native,kind='border',side='web',bounds=dict(x=0,y=132,width=340,height=32),
                   widths=(1,)*4,radii=(6,)*4)
        native_spec,native_shift = shape_request(native,1.5)
        web_spec,web_shift = shape_request(web,1.5)
        self.assertEqual(native_spec[1:],web_spec[1:])
        self.assertEqual(native_shift,web_shift)
        self.assertEqual(native_spec[3],507)
        self.assertIsNone(shape_request(dict(web,bounds=dict(web['bounds'],width=341)),1.5))
        self.assertIsNone(shape_request(dict(native,bounds=dict(native['bounds'],width=339)),1.5))

    def test_isolated_black_shadows_require_actual_clip_order_and_exact_rgb(self):
        bounds = dict(x=0, y=1460, width=340, height=204)
        measured = [dict(offset=[0, 9], spread=8), dict(offset=[0, 6], spread=0)]
        fact = dict(source='Chromium LayerTree.snapshotCommandLog', layer_id='33', bounds=bounds,
                    radius=8, shadows=measured)
        source = dict(source_material_id='popup', isolated_shadow_group=fact, actual=dict(bounds=bounds))
        base = dict(kind='shadow', source=source, bounds=bounds, color=(0, 0, 0), clips=[], opacity=1,
                    caster_inset=1, knockout=True, groups=[('popup', 1)], radii=8, blur=28, alpha=.05)
        rows = [dict(base, **shadow) for shadow in measured]
        spec, (left, top) = shadow_group_request(rows, 1.5)
        self.assertEqual(spec[2:6], (510, 306, 12, 1.5))
        with self.assertRaisesRegex(ProtocolError, 'draw differs'):
            shadow_group_request(rows[::-1], 1.5)
        self.assertIsNone(shadow_group_request([dict(rows[0], clips=[bounds]), rows[1]], 1.5))
        self.assertIsNone(shadow_group_request([dict(rows[0], groups=[('popup', .5)]), rows[1]], 1.5))

        widths = spec[6:8]
        witnesses = ShapeWitnesses({'tools': {'control_binary': 'out/bin/mock'}}, Path.cwd())
        witnesses.shadow_groups[spec] = bytes([5]) + bytes(widths[0] * widths[1] - 1)
        witnesses.bind_shadow_groups(rows, 1.5)
        self.assertIs(rows[0]['isolated_shadow_witness'], rows[1]['isolated_shadow_witness'])
        match = comparison._matches_isolated_shadow_rgb
        self.assertTrue(match(rows, [.25, .25], [0, 1], (250, 250, 250), left, top))
        self.assertFalse(match(rows, [.25, .25], [0, 1], (251, 251, 251), left, top))
        self.assertFalse(match(rows, [.25, .25], [0, 1], (255, 255, 255), left, top))
        self.assertFalse(match(rows, [.25, .25], [0, 1], (250, 250, 250), left-1, top))
        self.assertFalse(match(rows, [.25, .25], [0], (250, 250, 250), left, top))
        lower = dict(base, kind='fill', alpha=1, color=(.95, .95, .95))
        self.assertFalse(match([lower, *rows], [1, .25, .25], [1, 2], (250, 250, 250), left, top))

    def test_only_source_identical_shadow_stacks_can_pair_encoded_pixels(self):
        bounds = dict(x=0, y=0, width=60, height=38)
        fact = dict(source='Chromium LayerTree.snapshotCommandLog', layer_id='5', bounds=bounds, radius=8,
                    shadows=[dict(offset=[0, 9], spread=8), dict(offset=[0, 6], spread=0)])
        source = dict(source_material_id='layer', isolated_shadow_group=fact, actual=dict(bounds=bounds),
                      backend_node_id=33, ancestry=[1], owner_targets=['fixture.overlay'])
        base = dict(kind='shadow', bounds=bounds, color=(0, 0, 0), clips=[], opacity=1,
                    caster_inset=1, knockout=True, groups=[], radii=8, blur=16, alpha=.05)
        manifest = {'tools': {'control_binary': 'out/bin/mock'}, 'environment': {
            'native': {'backend': 'vulkan', 'gpu': {'driver_name': 'llvmpipe'}},
            'native_capture': {'framebuffer_format': 'BGRA8_UNORM'},
            'web': {'version': '141.0.7390.37', 'actual_gpu': {'feature_status': {'rasterization': 'disabled_software'}}}}}
        witnesses = ShapeWitnesses(manifest, Path.cwd())

        def candidates():
            web = [dict(base, side='web', source=source, **shadow) for shadow in fact['shadows']]
            native = [dict(row, side='native', source={'owner_targets': ['fixture.overlay'], 'window_layer': True},
                           shadow_filter=1) for row in web]
            return web, native

        spec, (left, top) = shadow_group_request(candidates()[0], 1)
        length = spec[6] * spec[7]
        witnesses.shadow_groups[spec] = bytes([13]) + bytes(length - 1)
        witnesses.shadow_opaque[spec] = bytes([15]) + bytes(length - 1)
        colors = ((242,)*3, (240,)*3)

        def sample(web, native, *, rasterizer='skia-rounded-coverage', observed=colors):
            witnesses.bind_shadow_groups(web, 1, native_layers=native, native_rasterizer=rasterizer,
                                         web_sample_root=15, sample='fixture')
            sides = [dict(active=rows, coverages=[.5]*len(rows), variable=list(range(len(rows)))) for rows in (web, native)]
            return comparison._encoded_shadow_pair(sides, observed, left, top)

        self.assertEqual(sample(*candidates()), colors[0])
        web, native = candidates()
        self.assertEqual(sample(web, native), colors[0])
        for row in (*web, *native):
            self.assertTrue(comparison._bound_shadow_is_transparent(row, left+1, top))
            self.assertFalse(comparison._bound_shadow_is_transparent(row, left, top))
            self.assertFalse(comparison._bound_shadow_is_transparent(row, left-1, top))
        witnesses.shadow_opaque[spec] = bytes([15,1]) + bytes(length-2)
        web, native = candidates()
        self.assertEqual(sample(web, native), colors[0])
        self.assertFalse(comparison._bound_shadow_is_transparent(web[0], left+1, top))
        self.assertFalse(comparison._bound_shadow_is_transparent(native[0], left+1, top))
        partial = [dict(active=rows[:1],coverages=[.5],variable=[0]) for rows in (web,native)]
        self.assertEqual(comparison._encoded_shadow_pair(partial,colors,left,top),colors[0])
        self.assertIsNone(comparison._encoded_shadow_pair(partial,((255,)*3,colors[1]),left,top))
        self.assertIsNone(comparison._encoded_shadow_pair(partial,(colors[0],(255,)*3),left,top))
        self.assertIsNone(comparison._encoded_shadow_pair(partial,colors,left,top,dpr=1.5))
        native[0]['native_shadow_clip_chain'] = [dict(x=left+.25,y=top,width=40,height=40)]
        self.assertIsNone(comparison._encoded_shadow_pair(partial,colors,left,top))
        self.assertIsNone(sample(*candidates(), observed=((241,)*3, colors[1])))
        self.assertIsNone(sample(*candidates(), observed=(colors[0], (239,)*3)))
        self.assertIsNone(sample(*candidates(), rasterizer='shader'))
        web, native = candidates()
        self.assertIsNone(sample(web, native[::-1]))
        self.assertIsNone(sample(web, native[:1]))
        native[0]['shadow_filter'] = 0
        self.assertIsNone(sample(web, native))
        web, native = candidates()
        native[0]['source'] = {'owner_targets': ['other.popup']}
        self.assertIsNone(sample(web, native))
        web, native = candidates()
        native[0]['source']['window_layer'] = False
        self.assertIsNone(sample(web, native))
        web, native = candidates()
        for row in web:
            row['source'] = dict(source,ancestry=[1,15],owner_targets=['fixture.overlay.popup'])
        for row in native:
            row['source']['owner_targets'] = ['fixture.overlay.popup']
        self.assertIsNone(sample(web, native))
        web, native = candidates()
        self.assertIsNone(sample(web, native+deepcopy(native)))

    def test_grouped_shadow_requires_the_complete_observed_draw(self):
        from demo_differential.shape_witness import _single_native_shadow_draw

        rows = [dict(source=dict(packed_index=8+i,submitted_membership=[dict(command=0,instance=i,coverage_role=0)]))
                for i in range(3)]
        stack = dict(composition_requests=[],commands=[dict(kind=2,first=8,count=3)])
        self.assertTrue(_single_native_shadow_draw(rows,stack))
        self.assertFalse(_single_native_shadow_draw(rows[:2],stack))
        self.assertFalse(_single_native_shadow_draw(rows[::-1],stack))
        composed = dict(stack,composition_requests=[{}])
        self.assertTrue(_single_native_shadow_draw(rows,composed))
        for row in rows:
            row['source']['submitted_membership'][0]['coverage_role'] = 1
        self.assertFalse(_single_native_shadow_draw(rows,composed))
        for row in rows:
            row['source']['submitted_membership'][0]['coverage_role'] = 0
        rows[1]['source']['packed_index'] = 12
        self.assertFalse(_single_native_shadow_draw(rows,stack))

    def test_d3d12_zero_shadow_requires_both_readbacks_and_an_exact_device_aperture(self):
        bounds = dict(x=0, y=0, width=60, height=38)
        shadows = [dict(offset=[0, 9], spread=8), dict(offset=[0, 6], spread=0)]
        source = dict(source_material_id='popup', actual=dict(bounds=bounds), owner_targets=['fixture.overlay'],
                      backend_node_id=33, ancestry=[1],
                      isolated_shadow_group=dict(source='Chromium LayerTree.snapshotCommandLog',
                                                 layer_id='5', bounds=bounds, radius=8, shadows=shadows))
        metrics = dict(logical_width=1280, logical_height=900, pixel_width=1920, pixel_height=1350, dpr=1.5)
        manifest = {'tools': {'control_binary': 'out/bin/mock'}, 'environment': {
            'native': {'backend': 'direct3d12'}, 'metrics': metrics,
            'native_capture': {'framebuffer_format': 'BGRA8_UNORM'},
            'web': {'version': '141.0.7390.37', 'actual_gpu': {'feature_status': {'rasterization': 'disabled_software'}}}}}
        witnesses = ShapeWitnesses(manifest, Path.cwd())
        origin = dict(x=100, y=100)
        clip = dict(x=-100, y=-100, width=1280, height=900)
        base = dict(kind='shadow', bounds=bounds, color=(0, 0, 0), clips=[], opacity=1,
                    caster_inset=1, knockout=True, groups=[], radii=8, blur=16, alpha=.05)
        web = [dict(base, side='web', source=source, **shadow) for shadow in shadows]
        native = [dict(row, side='native', source={'owner_targets': ['fixture.overlay'], 'window_layer': True},
                       clips=[clip], shadow_filter=1) for row in web]
        spec, (left, top) = shadow_group_request(web, 1.5)
        count = spec[6] * spec[7]
        witnesses.shadow_groups[spec] = bytes([0, 1, 0, 17, 17, 255]) + bytes(count-6)

        def bind(origin):
            witnesses.bind_shadow_groups(web, 1.5, native_layers=native, native_rasterizer='skia-rounded-coverage',
                                         native_origin=origin, native_overlap_limit=1/255,
                                         web_sample_root=15, sample='fixture')

        def gray(code):
            return bytes((code, code, code, 255))

        white = gray(255)
        opaque = white*2 + gray(254) + white + gray(246) + bytes(4) + white*(count-6)
        with patch('demo_differential.native_shadow_witness.capture_shadow_plane',
                   return_value=opaque) as capture:
            bind(dict(origin, x=100.5))
            self.assertNotIn('zero_shadow_pair', web[0])
            native[0]['clips'] = [dict(clip, width=1279)]
            bind(origin)
            self.assertNotIn('zero_shadow_pair', web[0])
            capture.assert_not_called()
            native[0]['clips'] = [clip]
            bind(origin)
            bind(origin)
            capture.assert_called_once()
            self.assertEqual(capture.call_args.args[3], dict(bounds, x=100, y=100))
            self.assertEqual(capture.call_args.args[6], (150+left, 150+top, *spec[6:8]))
            self.assertEqual(capture.call_args.args[7], (255,)*3)
        for row in (*web, *native):
            self.assertTrue(comparison._bound_shadow_is_transparent(row, left, top))
            self.assertFalse(comparison._bound_shadow_is_transparent(row, left+1, top))
            self.assertFalse(comparison._bound_shadow_is_transparent(row, left+2, top))
            self.assertFalse(comparison._bound_shadow_is_transparent(row, left-1, top))

        sides = [dict(active=rows, coverages=[1,1], variable=[0, 1]) for rows in (web, native)]
        self.assertEqual(comparison._encoded_d3d12_white_shadow(sides, ((255,)*3, (254,)*3), left+2, top),
                         (255,)*3)
        for index, web_code, native_code in ((3, 238, 255), (4, 238, 246), (5, 0, 0)):
            with self.subTest(web=web_code, native=native_code):
                self.assertIsNone(comparison._encoded_d3d12_white_shadow(
                    sides, ((web_code,)*3, (native_code,)*3), left+index, top))
                self.assertFalse(comparison._native_d3d12_white_shadow_matches(
                    native, [1,1], [0, 1], (native_code,)*3, left+index, top))

    def test_border_and_outline_share_the_same_physical_geometry(self):
        native = native_outline()
        web = dict(native, kind='border', side='web', bounds=dict(x=0, y=132, width=260, height=32),
                   widths=[1, 1, 1, 1], radii=(6, 6, 6, 6))
        n, ns = shape_request(native, 1.5)
        w, ws = shape_request(web, 1.5)
        self.assertEqual((n[0], w[0]), ('outline', 'border'))
        self.assertEqual(n[1:], w[1:])
        self.assertEqual(ns, ws)
        web['bounds']['x'] = .1
        self.assertIsNone(shape_request(web, 1.5))
        self.assertIsNone(shape_request(dict(native, opacity=.5), 1.5))

    def test_partial_source_byte_fixes_the_colour_prediction(self):
        row = native_outline()
        _, (dx, dy) = shape_request(row, 1.5)
        point = (1, 160 + 1/3)
        self.assertEqual(_layer_coverage(row, point, 1.5), (1, False))
        row['locked_edge_witness'] = ({(1 - dx, 240 - dy): 248/255}, (dx, dy))
        self.assertEqual(locked_edge_value(row, point, 1.5, 1), 248/255)
        self.assertEqual(locked_edge_value(row, point, 1.5, 0), 0)

    def test_opaque_rounded_fill_accepts_only_matching_uniform_geometry(self):
        native = dict(kind='fill', side='native', bounds=dict(x=268, y=96, width=260, height=32),
                      radii=6, alpha=1, opacity=1, color=(22/255, 119/255, 1.))
        web = dict(native, side='web', radii=(6, 6, 6, 6))
        spec, (dx, dy) = shape_request(native, 1.5)
        self.assertEqual(shape_request(web, 1.5), (spec, (dx, dy)))
        self.assertIsNone(shape_request(dict(web, radii=(6, 6, 6, 7)), 1.5))
        self.assertIsNone(shape_request(dict(web, alpha=.65), 1.5))
        witnesses = ShapeWitnesses({'tools': {'control_binary': 'out/bin/mock'}}, Path.cwd())
        witnesses.samples[spec] = {(403 - dx, 186 - dy): 248/255}
        witnesses.bind((web, native), 1.5)
        point = (269., 124 + 1/3)
        self.assertEqual(_layer_coverage(native, point, 1.5), (1, False))
        for row in (web, native):
            self.assertEqual(locked_edge_value(row, point, 1.5, 1), 248/255)

    def test_receipt_rejects_invalid_and_repeated_samples(self):
        good = dict(coverage_extent=[1, 2, 15, 8], edges=[[2, 3, 180]])
        self.assertEqual(edge_samples(good), {(2, 3): 180/255})
        for bad in ([2, 3, 180], [16, 3, 100], [3, 8, 255], [3, 8, 0], [3, 8, 100.0]):
            mutated = deepcopy(good)
            mutated['edges'].append(bad)
            with self.assertRaises(ProtocolError):
                edge_samples(mutated)

    def test_only_fragment_bytes_shared_by_both_paths_bind_to_actual_paint(self):
        web = dict(native_outline(), kind='border', side='web', bounds=dict(x=0, y=132, width=260, height=32),
                   widths=[1, 1, 1, 1], radii=(6, 6, 6, 6))
        native = native_outline()
        native['color'] = struct.unpack('<3f', struct.pack('<3f', *web['color']))
        witnesses = ShapeWitnesses({'tools': {'control_binary': 'out/bin/mock'}}, Path.cwd())
        witnesses.samples = {shape_request(row, 1.5)[0]: {(4, 7): 248/255, (9, 11): alpha}
                             for row, alpha in ((web, 240/255), (native, 243/255))}
        witnesses.bind((web, native), 1.5)
        self.assertEqual(web['locked_edge_witness'][0], {(4, 7): 248/255})
        self.assertEqual(web['locked_edge_witness'], native['locked_edge_witness'])


def hard_shadow_stack(side):
    owner = {}
    bounds = dict(x=0, y=132, width=260, height=32)
    web = side == 'web'
    base = dict(groups=[('owner', 1.)] if web else [], alpha=1., opacity=1., source=owner)
    return (
        dict(base, kind='shadow', bounds=bounds, radii=6, alpha=.1, color=(1, 215/255, 5/255),
             blur=0, spread=2, offset=[0, 0], caster_inset=1, knockout=True),
        dict(base, kind='fill', bounds=bounds if web else dict(x=.5, y=132.5, width=259, height=31),
             radii=(6,)*4 if web else 5.5, color=(1., 1., 1.)),
        dict(base, kind='border' if web else 'outline', color=(250/255, 173/255, 20/255),
             bounds=bounds if web else dict(x=1, y=133, width=258, height=30),
             radii=(6,)*4 if web else 5, widths=[1, 1, 1, 1], width=1, offset_width=0),
    )


class RoundedBlendWitnessTests(unittest.TestCase):
    def test_blue_popup_outline_uses_its_own_control_and_verified_backdrop(self):
        web, native = [hard_shadow_stack(side) for side in ('web','native')]
        bounds = web[0]['bounds']
        geometry = (260,32,6,True)
        color = (64,150,255)
        for rows in (web,native):
            rows[0].update(offset=[0,2],spread=0,color=(0,)*3,alpha=.02,knockout=rows is web)
            rows[1].update(bounds=bounds,radii=(6,)*4 if rows is web else 6)
            rows[2]['color'] = tuple(channel/255 for channel in color)
        expected = (187,216,252),(185,215,251)
        proof = dict(source='Chromium LayerTree.snapshotCommandLog',layer_id='7',command=12,bounds=bounds,
                     geometry=dict(width=260,height=32,radius=6,stroke=1,color=list(color),shadow=True))
        proof['popup_backdrop'] = dict(node=81,last_command=3,
            sha256=hashlib.sha256(b'\xff'*(4*260*34)).hexdigest(),
            rgb=base64.b64encode(bytes(expected[0])*(260*34)).decode('ascii'))
        web[1]['source'].update(actual=dict(bounds=bounds,clips=[dict(bounds=bounds)]),
                                ancestry=[81],opaque_outline_surface=proof)
        controls = {geometry: (bytes((239,))*260*34*3,260,34),
                    (*geometry,color): (bytes((237,))*260*34*3,260,34)}
        cache = {spec: {(8,37): ((238,)*3,expected[1])}
                 for side, rows in (('web',web),('native',native))
                 for (spec,_,_),_ in _stacks(rows,side,1,True,outline_controls=controls)}
        sides = [dict(active=list(rows)) for rows in (web,native)]

        def sample(available):
            pixels = bind_blends((web,native),1,Path.cwd(),Path('out/bin/mock'),cache,
                                 split_coverage=True,outline_controls=available)
            return verified_blend(pixels,2,163,1,sides,expected)

        self.assertEqual(sample(controls),expected[0])
        self.assertIsNone(sample({geometry: controls[geometry]}))
        proof.pop('popup_backdrop')
        self.assertIsNone(sample(controls))

    def test_root_outline_requires_opaque_backdrop_before_its_fill(self):
        fill = hard_shadow_stack('web')[1]
        bounds = fill['bounds']
        width,height,radius = bounds['width'],bounds['height'],6
        backing = dict(last_command=37,sha256=hashlib.sha256(b'\xff'*(4*width*height)).hexdigest(),
                       rgb=base64.b64encode(b'\xff'*(3*width*height)).decode('ascii'))
        evidence = dict(source='Chromium LayerTree.snapshotCommandLog',layer_id='10',command=38,bounds=bounds,
                        geometry=dict(width=width,height=height,radius=radius,stroke=1,color=[217]*3),
                        root_backdrop=backing)
        fill['source'] = dict(actual=dict(bounds=bounds,clips=[]),opaque_outline_surface=evidence)
        geometry = width,height,radius
        self.assertTrue(_observed_outline(fill,geometry))
        for change in (dict(last_command=38),dict(sha256='0'*64),dict(rgb=backing['rgb'][:-4])):
            evidence['root_backdrop'] = dict(backing,**change)
            self.assertFalse(_observed_outline(fill,geometry))
        evidence['root_backdrop'] = backing
        fill['source']['actual']['clips'] = [dict(bounds=bounds)]
        self.assertFalse(_observed_outline(fill,geometry))

    def test_popup_fill_replay_requires_opaque_white_and_the_complete_observed_stack(self):
        from demo_differential.comparison import _encoded_white_popup
        from demo_differential.shape_witness import _white_popup_fill

        bounds = dict(x=0,y=0,width=60,height=38)
        owner = {'owner_targets':['floating-layer'],'isolated_shadow_group':{'white_fill_command':22}}
        shadow = dict(kind='shadow',source=owner,radii=8,bounds=bounds,groups=[])
        fill = dict(kind='fill',source=owner,radii=(8,)*4,bounds=bounds,groups=[],clips=[],
                    alpha=1,opacity=1,color=(1,)*3)
        web = [shadow.copy(),shadow.copy(),fill]
        native_owner = dict(owner,window_layer=True)
        native = [dict(row,source=native_owner) for row in (shadow,shadow,dict(fill,radii=8))]
        self.assertIs(_white_popup_fill(web[:2],web,web=True),fill)
        self.assertIs(_white_popup_fill(native[:2],native,web=False),native[-1])
        owner['isolated_shadow_group'].clear()
        self.assertIsNone(_white_popup_fill(web[:2],web,web=True))
        group = (3,(bytes([5]),1,1,(2,1)),(bytes([7]),1,1,(2,1)))
        for row in (*web,*native):
            row['white_popup_group'] = group
        backdrop = dict(fill,white_popup_group=None)
        sides = [dict(active=[backdrop,*rows],coverages=[1,1,1,0],variable=[1,2,3]) for rows in (web,native)]
        pair = ((250,)*3,(248,)*3)
        self.assertEqual(_encoded_white_popup(sides,pair,2,1),(250,)*3)
        self.assertIsNone(_encoded_white_popup(sides,((249,)*3,pair[1]),2,1))
        self.assertIsNone(_encoded_white_popup(sides,(pair[0],(249,)*3),2,1))
        backdrop['color'] = (.5,)*3
        self.assertIsNone(_encoded_white_popup(sides,pair,2,1))
        backdrop['color'] = (1,)*3
        sides[1]['active'][2] = dict(shadow)
        self.assertIsNone(_encoded_white_popup(sides,pair,2,1))

    def test_popup_over_chip_needs_matching_fill_coverage_and_complete_shadow_sources(self):
        from demo_differential.comparison import _encoded_white_popup

        white = dict(kind='fill',alpha=1,opacity=1,color=(1,)*3,groups=[])
        tint = dict(white,alpha=.06,color=(0,)*3)
        group = (3,(bytes((1,)),1,1,(2,1)),(bytes((2,)),1,1,(2,1)))
        mask = {(0,0):194/255}
        fill = dict(white,white_popup_group=group,locked_edge_witness=(mask,(2,1)))
        shadow = dict(kind='shadow',white_popup_group=group)
        native_shadow = dict(shadow,native_shadow_sources=((bytes((5,)),bytes((5,))),1,1,(2,1)),
                             native_shadow_clip_chain=[])
        sides = [dict(active=[white,tint,dict(row),row,dict(fill)],coverages=[1,1,.5,.5,.75],
                      variable=[2,3,4]) for row in (shadow,native_shadow)]
        pair = ((251,)*3,(249,)*3)
        self.assertEqual(_encoded_white_popup(sides,pair,2,1),pair[0])
        self.assertIsNone(_encoded_white_popup(sides,((250,)*3,pair[1]),2,1))
        self.assertIsNone(_encoded_white_popup(sides,(pair[0],(250,)*3),2,1))
        sides[1]['active'][-1]['locked_edge_witness'] = (mask.copy(),(2,1))
        self.assertIsNone(_encoded_white_popup(sides,pair,2,1))
        sides[1]['active'][-1]['locked_edge_witness'] = (mask,(2,1))
        native_shadow['native_shadow_clip_chain'] = [dict(x=2.5,y=1,width=2,height=1)]
        self.assertIsNone(_encoded_white_popup(sides,pair,2,1))
        native_shadow['native_shadow_clip_chain'] = []
        tint.update(bounds=dict(x=0,y=0,width=8,height=8),radii=0,clips=[])
        for side in sides:
            side['variable'] = [1,2,3,4]
        self.assertEqual(_encoded_white_popup(sides,pair,2,1),pair[0])
        tint['clips'] = [dict(x=2.5,y=0,width=4,height=8)]
        self.assertIsNone(_encoded_white_popup(sides,pair,2,1))

    def test_popup_over_outline_uses_only_a_witnessed_white_backdrop(self):
        from demo_differential.comparison import _encoded_white_popup

        point = (2,174)
        white = (255,)*3
        group = (3,(bytes([18]),1,1,point),(bytes([20]),1,1,point))
        prefixes = tuple((dict(kind='fill'),dict(kind=kind)) for kind in ('border','outline'))
        popup = [dict(kind=kind,white_popup_group=group) for kind in ('shadow','shadow','fill')]
        sides = [dict(active=[*prefix,*popup],coverages=[1,0,.5,.5,0],variable=[1,2,3,4])
                 for prefix in prefixes]
        pair = ((237,)*3,(235,)*3)
        self.assertIsNone(_encoded_white_popup(sides,pair,*point))
        pixels = {point:[(prefixes,(white,white))]}
        self.assertEqual(_encoded_white_popup(sides,pair,*point,pixels),pair[0])
        self.assertIsNone(_encoded_white_popup(sides,(white,pair[1]),*point,pixels))
        self.assertIsNone(_encoded_white_popup(sides,(pair[0],white),*point,pixels))
        pixels[point] = [(prefixes,((254,)*3,white))]
        self.assertIsNone(_encoded_white_popup(sides,pair,*point,pixels))

    def test_popup_corner_over_outline_requires_a_complete_backdrop_and_edge_replay(self):
        from demo_differential.comparison import _encoded_white_popup

        point = (2,1)
        group = (3,(bytes([1]),1,1,point),(bytes([2]),1,1,point))
        prefixes = tuple((dict(kind='fill'),dict(kind=kind)) for kind in ('border','outline'))
        mask = {(0,0):194/255}
        fill = dict(kind='fill',white_popup_group=group,locked_edge_witness=(mask,point))
        shadow = dict(kind='shadow',white_popup_group=group)
        native_shadow = dict(shadow,native_shadow_sources=((bytes([5]),bytes([5])),1,1,point),
                             native_shadow_clip_chain=[])
        sides = [dict(active=[*prefix,dict(row),row,dict(fill)],coverages=[1,1,.5,.5,.75],variable=[1,2,3,4])
                 for prefix,row in zip(prefixes,(shadow,native_shadow),strict=True)]
        expected = (245,)*3,(244,)*3
        backdrop = ((217,)*3,)*2
        pixels = {point:[(prefixes,backdrop)]}
        self.assertEqual(_encoded_white_popup(sides,expected,*point,pixels),expected[0])
        self.assertIsNone(_encoded_white_popup(sides,expected,*point))
        self.assertIsNone(_encoded_white_popup(sides,((255,)*3,expected[1]),*point,pixels))
        self.assertIsNone(_encoded_white_popup(sides,(expected[0],(255,)*3),*point,pixels))
        mask.clear()
        self.assertIsNone(_encoded_white_popup(sides,expected,*point,pixels))

    def test_ordered_shadow_prefix_requires_unique_outline_draws_before_the_shadow(self):
        from demo_differential.shape_witness import _shadow_outline_nodes

        outline = {'node':17,'command':8}
        self.assertEqual(_shadow_outline_nodes({'clip_command':10,'outline_prefix_members':[outline]}),
                         frozenset({17}))
        for members in ([outline,dict(outline,node=18)], [outline,dict(outline,command=9)],
                        [dict(outline,command=10)], [dict(outline,node=False)]):
            with self.subTest(members=members), self.assertRaisesRegex(ProtocolError,'order or identity'):
                _shadow_outline_nodes({'clip_command':10,'outline_prefix_members':members})

    def test_shadow_svg_prefix_requires_a_bound_earlier_outline_draw(self):
        from demo_differential.shape_witness import _shadow_svg_prefix_members

        viewport = dict(x=4, y=5, width=12, height=12)
        member = dict(node=2, backing=1, command=16, alpha=64, viewport=viewport)
        bounds = dict(x=2, y=3, width=40, height=30)
        source = dict(bounds=bounds, clip_command=20, outline_prefix_members=[dict(node=1, command=10)],
                      svg_prefix_members=[member])
        translated = dict(bounds, y=253)
        self.assertEqual(_shadow_svg_prefix_members(source, translated), {2: (1, 64, dict(viewport, y=255))})
        for invalid in (dict(member, backing=3), dict(member, node=1), dict(member, command=15),
                        dict(member, viewport=dict(viewport, width=13)), dict(member, alpha=255)):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ProtocolError, 'prefix SVG order'):
                _shadow_svg_prefix_members(dict(source, svg_prefix_members=[invalid]), translated)

    def test_soft_shadow_replays_an_entire_straight_border_pixel(self):
        from demo_differential.comparison import _encoded_shadow_over_border

        point = (0,89)
        web_sample = bytes([1]),1,1,point
        native_sample = bytes([1]),1,1,point
        group = object(),3,web_sample,native_sample
        common = dict(alpha=1,opacity=1,color=(22/255,119/255,1),groups=[])
        web_border = dict(common, kind='border',radii=(6,)*4,widths=[1]*4,
                          bounds=dict(x=0,y=68,width=260,height=32))
        native_border = dict(common, kind='outline',radii=5,width=1,offset_width=0,
                             bounds=dict(x=1,y=69,width=258,height=30))
        web_shadow = dict(kind='shadow',bound_shadow_pair=group)
        native_shadow = dict(web_shadow,native_shadow_sources=((bytes([1]),bytes([0]),bytes([0])),1,1,point))
        sides = [dict(active=[border,shadow,shadow.copy()]) for border,shadow in
                 ((web_border,web_shadow),(native_border,native_shadow))]
        observed = ((21,118,254),(22,119,254))
        self.assertEqual(_encoded_shadow_over_border(sides,observed,*point),observed[0])
        self.assertIsNone(_encoded_shadow_over_border(sides,((21,117,254),observed[1]),*point))
        self.assertIsNone(_encoded_shadow_over_border(sides,(observed[0],(22,119,253)),*point))
        web_border['clips'] = [dict(x=.25,y=80,width=260,height=12)]
        self.assertIsNone(_encoded_shadow_over_border(sides,observed,*point))
        web_border['clips'] = []
        native_border['radii'] = 12
        self.assertIsNone(_encoded_shadow_over_border(sides,observed,*point))

    def test_d3d12_shadow_requires_an_opaque_entire_pixel_of_the_same_straight_border(self):
        from demo_differential.comparison import _encoded_shadow_over_border

        point = (0,135)
        web_mask = bytes([1,1]),2,1,point
        observed = ((21,118,254),(22,119,254))
        backing = (22,119,255)
        common = dict(alpha=1,opacity=1,color=tuple(value/255 for value in backing),groups=[])
        web_border = dict(common,kind='border',radii=(6,)*4,widths=[1]*4,
                          bounds=dict(x=0,y=68,width=260,height=32))
        native_border = dict(common,kind='outline',radii=5,width=1,offset_width=0,
                             bounds=dict(x=1,y=69,width=258,height=30))
        def capture(color):
            self.assertEqual(color,backing)
            return bytes([22,119,254,255])*2,2,1,point
        group = (3,web_mask,capture)
        shadow = dict(kind='shadow',d3d12_shadow_backdrop=group,
                      d3d12_shadow_domain=(bytes([1, 1]), 2, 1, point))
        sides = [dict(active=[border,shadow.copy()]) for border in (web_border,native_border)]
        def compare(x,y,colors=observed):
            return _encoded_shadow_over_border(sides,colors,x,y,dpr=1.5)

        self.assertEqual(compare(*point),observed[0])
        self.assertIsNone(compare(1,135))
        self.assertIsNone(compare(*point,colors=((20,118,254),observed[1])))
        self.assertIsNone(compare(*point,colors=(observed[0],(22,119,253))))
        native_shadow = sides[1]['active'][-1]
        valid_domain = native_shadow.pop('d3d12_shadow_domain')
        self.assertIsNone(compare(*point))
        native_shadow['d3d12_shadow_domain'] = valid_domain
        native_border['clips'] = [dict(x=.2,y=80,width=260,height=20)]
        self.assertIsNone(compare(*point))

        native_border['clips'] = []
        web_border['source'] = {'backend_node_id':17}
        web_shadow = sides[0]['active'][-1]
        web_shadow['d3d12_shadow_outline_prefix'] = frozenset({17})
        web_shadow['d3d12_ordered_shadow_sources'] = (lambda: (web_mask[0],)*3),None,2,1,point
        ordered = (19,116,252),observed[1]
        self.assertEqual(compare(*point,colors=ordered),ordered[0])
        self.assertIsNone(compare(*point))
        web_border['source']['backend_node_id'] = 18
        self.assertIsNone(compare(*point,colors=ordered))
        web_border['source']['backend_node_id'] = 17
        web_shadow.pop('d3d12_ordered_shadow_sources')
        self.assertIsNone(compare(*point))

    def test_d3d12_shadow_uses_the_full_rounded_stroke_on_a_verified_backdrop(self):
        from demo_differential.comparison import _encoded_shadow_over_border

        point = (5,46)
        backing = (217,)*3
        observed = (202,)*3,(203,)*3
        common = dict(alpha=1,opacity=1,color=(217/255,)*3,groups=[])
        web = dict(common,kind='border',radii=(6,)*4,widths=[1]*4,bounds=dict(x=0,y=0,width=100,height=32))
        native = dict(common,kind='outline',radii=5,width=1,offset_width=0,bounds=dict(x=1,y=1,width=98,height=30))

        def capture(color):
            self.assertEqual(color,backing)
            return bytes([203,203,203,255]),1,1,point

        group = (3,(bytes([17]),1,1,point),capture)
        shadow = dict(kind='shadow',d3d12_shadow_backdrop=group,d3d12_shadow_domain=(bytes([1]),1,1,point))
        sides = [dict(active=[border,shadow.copy()]) for border in (web,native)]
        web_shadow = sides[0]['active'][-1]

        def compare(colors=observed):
            return _encoded_shadow_over_border(sides,colors,*point,dpr=1.5)

        self.assertIsNone(compare())
        web_shadow['d3d12_shadow_prefix_clips'] = ()
        self.assertEqual(compare(),observed[0])
        self.assertIsNone(compare(((255,)*3,observed[1])))
        self.assertIsNone(compare((observed[0],(255,)*3)))
        native['clips'] = [dict(x=3.5,y=0,width=100,height=32)]
        self.assertIsNone(compare())
        native['clips'] = []
        web['radii'],native['radii'] = (8,)*4,7
        self.assertIsNone(compare())

    def test_d3d12_shadow_over_partial_focus_stroke_needs_a_verified_prefix(self):
        from demo_differential.comparison import _encoded_d3d12_shadow_over_outline

        point = (1,134)
        expected_prefix = ((138,186,255),(138,187,255))
        observed = ((137,185,254),(138,187,255))
        backdrop = (22,119,255)
        common = dict(alpha=1,opacity=1,color=tuple(value/255 for value in backdrop),groups=[])
        web_border = dict(common,kind='border',radii=(6,)*4,widths=[1]*4,
                          bounds=dict(x=0,y=68,width=260,height=32))
        native_border = dict(common,kind='outline',radii=5,width=1,offset_width=0,
                             bounds=dict(x=1,y=69,width=258,height=30))
        requested = []
        def capture(color):
            requested.append(color)
            return bytes((*color,255)),1,1,point
        group = (3,(bytes([1]),1,1,point),capture)
        shadow = dict(kind='shadow',d3d12_shadow_backdrop=group,
                      d3d12_shadow_domain=(bytes([1]), 1, 1, point))
        sides = [dict(active=[border,shadow.copy()],variable=[0,1]) for border in (web_border,native_border)]
        proof = (([web_border],[native_border]),expected_prefix)
        samples = {point:[proof]}
        compare = _encoded_d3d12_shadow_over_outline
        self.assertEqual(compare(samples,sides,observed,*point),observed[0])
        self.assertEqual(requested,[expected_prefix[1]])
        self.assertIsNone(compare(samples,sides,((254,)*3,observed[1]),*point))
        self.assertEqual(requested,[expected_prefix[1]])
        self.assertIsNone(compare(samples,sides,(observed[0],(254,)*3),*point))
        self.assertIsNone(compare({},sides,observed,*point))
        native_border['clips'] = [dict(x=1,y=70,width=258,height=28)]
        self.assertIsNone(compare(samples,sides,observed,*point))

    def test_d3d12_shadow_over_sampled_outline_uses_the_observed_layer_order(self):
        from demo_differential.comparison import _encoded_d3d12_shadow_over_outline

        point = (0, 1)
        white_shadow = bytes((249, 249, 249, 255))
        group = (3, (bytes((6,)), 1, 1, point), lambda color: (white_shadow, 1, 1, point))
        sources = (lambda: (bytes((5,)), bytes((0,)), bytes((2,))), lambda: (white_shadow,), 1, 1, point)
        shadow = dict(kind='shadow', d3d12_shadow_backdrop=group, d3d12_ordered_shadow_sources=sources,
                      d3d12_shadow_domain=(bytes((1,)), 1, 1, point))
        web_shadow = dict(shadow, d3d12_shadow_outline_prefix={9})
        common = dict(alpha=1, opacity=1, color=(217/255,)*3, groups=[], clips=[],
                      bounds=dict(x=0, y=0, width=24, height=24))
        web = dict(common, kind='border', widths=[1]*4, radii=(4,)*4,
                   source=dict(backend_node_id=9, opaque_outline_surface=dict(geometry={'layout_offset':[0,1]})))
        native = dict(common, kind='outline', width=1, offset_width=0, radii=3)
        lower = dict(kind='shadow')
        web_fill = dict(kind='fill', source=web['source'])
        native_fill = dict(kind='fill')
        prefixes = (lower,web_fill,web),(lower,native_fill,native)
        sides = [dict(active=[*prefix, overlay], variable=[2,3], coverages=[.1,1,.8,.1])
                 for prefix,overlay in zip(prefixes,(web_shadow,shadow),strict=True)]
        samples = {point: [(prefixes, ((222,)*3,(223,)*3))]}
        observed = (215,)*3,(218,)*3

        def compare(pixels=observed):
            return _encoded_d3d12_shadow_over_outline(samples,sides,pixels,*point)

        self.assertEqual(compare(), observed[0])
        for erased in (((250,)*3,observed[1]), (observed[0],(249,)*3)):
            self.assertIsNone(compare(erased))
        native['clips'] = [dict(x=.1,y=0,width=40,height=40)]
        self.assertIsNone(compare())
        native['clips'] = []
        web_shadow['d3d12_shadow_outline_prefix'] = {10}
        self.assertIsNone(compare())

        web['verified_outline_aperture'] = prefixes,b'\xde'*3,b'\xde'*3,1,1,point
        web_shadow['d3d12_clear_shadow_prefix_bottom'] = 3
        separate = (216,)*3,(217,)*3
        self.assertEqual(_encoded_d3d12_shadow_over_outline({},sides,separate,*point),separate[0])
        self.assertIsNone(_encoded_d3d12_shadow_over_outline({},sides,observed,*point))
        for erased in (((249,)*3,separate[1]), (separate[0],(249,)*3)):
            self.assertIsNone(_encoded_d3d12_shadow_over_outline({},sides,erased,*point))
        web_shadow['d3d12_clear_shadow_prefix_bottom'] = 2
        self.assertIsNone(_encoded_d3d12_shadow_over_outline({},sides,separate,*point))

    def test_same_layer_shadows_replay_premultiplied_outline_coverage(self):
        from demo_differential.comparison import _encoded_d3d12_popup_corner,_encoded_d3d12_shadow_over_outline

        point = (4,5)
        readback = bytes((247,247,247,255))
        group = (3,(bytes((8,)),1,1,point),lambda color:(readback,1,1,point))
        draws = (lambda:(bytes((6,)),bytes((0,)),bytes((3,))),lambda:(readback,),1,1,point)
        shadow = dict(kind='shadow',d3d12_shadow_backdrop=group,d3d12_ordered_shadow_sources=draws,
                      d3d12_shadow_domain=(bytes((1,)),1,1,point))
        bounds = dict(x=0,y=0,width=24,height=24)
        source = dict(backend_node_id=9,opaque_outline_surface=dict(layer_id='4',command=8))
        common = dict(alpha=1,opacity=1,groups=[],clips=[],bounds=bounds,radii=(4,)*4)
        web_fill = dict(common,kind='fill',source=source)
        native_fill = dict(common,kind='fill')
        web_border = dict(common,kind='border',widths=(1,)*4,color=(217/255,)*3,source=source)
        native_border = dict(common,kind='outline',width=1,offset_width=0,color=(217/255,)*3)
        layers = (web_fill,web_border),(native_fill,native_border)
        receipt = dict(layer_id='4',clip_command=12)
        web_shadow = dict(shadow,d3d12_shadow_outline_prefix={9},source=dict(isolated_shadow_group=receipt))
        sides = [dict(active=[*rows,overlay],variable=[0,1,2])
                 for rows,overlay in zip(layers,(web_shadow,shadow),strict=True)]
        aperture = layers,bytes((223,223,223,254)),bytes((224,)*3),1,1,point
        web_fill['verified_clear_outline_aperture'] = web_border['verified_clear_outline_aperture'] = aperture
        observed = (214,)*3,(217,)*3

        def compare(actual=observed):
            return _encoded_d3d12_shadow_over_outline({},sides,actual,*point)

        self.assertEqual(compare(),observed[0])
        self.assertIsNone(compare(((247,)*3,observed[1])))
        self.assertIsNone(compare((observed[0],(247,)*3)))
        native_border['clips'] = [dict(x=2.95,y=0,width=10,height=10)]
        self.assertIsNone(compare())
        native_border['clips'] = []
        receipt['layer_id'] = '5'
        self.assertIsNone(compare())
        web_shadow['d3d12_clear_shadow_prefix_bottom'] = 7
        self.assertEqual(compare(((216,)*3,(217,)*3)),(216,)*3)
        self.assertIsNone(compare())
        web_shadow['d3d12_clear_shadow_prefix_bottom'] = 6
        self.assertIsNone(compare(((216,)*3,(217,)*3)))
        web_shadow['d3d12_clear_shadow_prefix_bottom'] = 7
        receipt.update(layer_id='4',clip_command=7)
        self.assertIsNone(compare())

        receipt['clip_command'] = 12
        def caster_readback(matte=(255,)*3):
            rgb = {(224,)*3:220,(255,)*3:248}[matte]
            return bytes((rgb,)*3+(255,)),1,1,point

        surface = (2,lambda:(bytes((7,)),1,1,point),caster_readback,(0,0,20,20),6,None,2.5)
        for side,draw in zip(sides,(web_shadow,shadow),strict=True):
            draw['d3d12_popup_surface'] = surface
            side['active'].append(dict(kind='fill',clips=[],d3d12_popup_surface=surface,
                                       locked_edge_witness=({(0,0):22/255},point)))
            side['coverages'] = [1.,.8,.3,.1]
            side['variable'] = [0,1,2,3]
        caster = (217,)*3,(220,)*3

        def compare_caster(actual=caster):
            return _encoded_d3d12_popup_corner(sides,actual,*point)

        self.assertEqual(compare_caster(),caster[0])
        self.assertIsNone(compare_caster((observed[0],caster[1])))
        self.assertIsNone(compare_caster((caster[0],observed[1])))
        receipt['layer_id'] = '5'
        self.assertIsNone(compare_caster())
        receipt['layer_id'] = '4'

        def wrong_white(matte=(255,)*3):
            return (bytes((240,240,240,255)),1,1,point) if matte==(255,)*3 else caster_readback(matte)

        wrong_surface = (*surface[:2],wrong_white,*surface[3:])
        for side in sides:
            for draw in side['active'][-2:]:
                draw['d3d12_popup_surface'] = wrong_surface
        self.assertIsNone(compare_caster())

        separate_surface = (*surface[:-2],7,surface[-1])
        for side in sides:
            for draw in side['active'][-2:]:
                draw['d3d12_popup_surface'] = separate_surface
        receipt['layer_id'] = '5'
        separate = (219,)*3,(220,)*3
        self.assertEqual(compare_caster(separate),separate[0])
        self.assertIsNone(compare_caster(caster))
        self.assertIsNone(compare_caster((separate[0],(248,)*3)))
        receipt['layer_id'] = '4'
        self.assertIsNone(compare_caster(separate))

    def test_popup_shadow_replays_a_verified_colored_prefix_at_both_encodings(self):
        from demo_differential.comparison import _encoded_shadow_over_blend

        point = (3,5)
        web_mask = bytes([10]),1,1,point
        native_mask = bytes([11]),1,1,point
        pair = object(),3,web_mask,native_mask
        raw_prefix = ((109,171,255),(110,171,255))
        web_prefix = dict(kind='border')
        native_prefix = dict(kind='outline')
        pixels = {point: [(((web_prefix,),(native_prefix,)),raw_prefix)]}
        web_shadow = dict(kind='shadow',bound_shadow_pair=pair)
        # A layer may be outside the analytic support but still write RGB8.
        native_shadow = dict(web_shadow,native_shadow_clip_chain=(),
                             native_shadow_sources=((bytes([4]),bytes([7]),bytes([0])),1,1,point))
        sides = [dict(active=[web_prefix,web_shadow]),dict(active=[native_prefix,native_shadow])]
        observed = ((104,164,245),(105,163,244))
        self.assertEqual(_encoded_shadow_over_blend(pixels,sides,observed,*point),observed[0])
        self.assertIsNone(_encoded_shadow_over_blend(pixels,sides,((105,164,245),observed[1]),*point))
        self.assertIsNone(_encoded_shadow_over_blend(pixels,sides,(observed[0],(105,163,245)),*point))
        native_shadow['native_shadow_clip_chain'] = (dict(x=3.1,y=5,width=5,height=9),)
        self.assertIsNone(_encoded_shadow_over_blend(pixels,sides,observed,*point))
        native_shadow['native_shadow_clip_chain'] = ()
        sides[0]['active'].insert(1,dict(kind='fill'))
        self.assertIsNone(_encoded_shadow_over_blend(pixels,sides,observed,*point))

    def test_popup_shadow_over_independently_rasterized_translucent_tint(self):
        from demo_differential.comparison import _encoded_shadow_over_tint

        pixel = (5,7)
        web_mask = bytes([3]),1,1,pixel
        native_mask = bytes([4]),1,1,pixel
        pair = object(),3,web_mask,native_mask
        shadow = dict(kind='shadow',bound_shadow_pair=pair)
        natives = dict(shadow,native_shadow_clip_chain=(),
                       native_shadow_sources=((bytes([2]),bytes([0]),bytes([2])),1,1,pixel))
        base = dict(color=(1,1,1))
        edge = ({(0,0):76/255},pixel)
        tint = dict(clips=[],locked_tint_edge_witness=edge,alpha=.06)
        sides = [dict(active=[base,tint,shadow]),dict(active=[base,dict(tint),natives])]
        observed = ((248,)*3,(246,)*3)
        self.assertEqual(_encoded_shadow_over_tint(sides,observed,*pixel),observed[0])
        self.assertIsNone(_encoded_shadow_over_tint(sides,((249,)*3,observed[1]),*pixel))
        self.assertIsNone(_encoded_shadow_over_tint(sides,(observed[0],(247,)*3),*pixel))
        sides[1]['active'][1]['locked_tint_edge_witness'] = ({(0,0):73/255},pixel)
        self.assertIsNone(_encoded_shadow_over_tint(sides,observed,*pixel))
        sides[1]['active'][1]['locked_tint_edge_witness'] = edge
        sides[0]['active'][0] = dict(color=(1,1,.9))
        self.assertIsNone(_encoded_shadow_over_tint(sides,observed,*pixel))

    def test_popup_shadow_over_complete_tint_requires_full_pixel_geometry(self):
        from demo_differential.comparison import _encoded_shadow_over_tint

        pixel = (8,4)
        pair = object(),3,(bytes([5]),1,1,pixel),(bytes([5]),1,1,pixel)
        shadow = dict(kind='shadow',bound_shadow_pair=pair)
        native_shadow = dict(shadow,native_shadow_clip_chain=(),
                             native_shadow_sources=((bytes([3]),bytes([2]),bytes([0])),1,1,pixel))
        base = dict(kind='fill',opacity=1,alpha=1,color=(1,)*3,groups=[])
        tint = dict(base,color=(0,)*3,alpha=.06,radii=(4,)*4,clips=[],
                    bounds=dict(x=4,y=4,width=24,height=16))
        sides = [dict(active=[base,tint,shadow],coverages=[1.,1.,.2]),
                 dict(active=[base,dict(tint),native_shadow],coverages=[1.,1.,.2])]
        observed=((235,)*3,(235,)*3)
        self.assertIsNone(_encoded_shadow_over_tint(sides,observed,*pixel))
        # Chromium composites the shadow group once. Vulkan stores both writes.
        pair = object(),3,(bytes([4]),1,1,pixel),(bytes([5]),1,1,pixel)
        shadow['bound_shadow_pair'] = native_shadow['bound_shadow_pair'] = pair
        observed=((236,)*3,(235,)*3)
        self.assertEqual(_encoded_shadow_over_tint(sides,observed,*pixel),observed[0])
        self.assertIsNone(_encoded_shadow_over_tint(sides,((240,)*3,observed[1]),*pixel))
        self.assertIsNone(_encoded_shadow_over_tint(sides,(observed[0],(240,)*3),*pixel))
        for partial in (dict(tint,clips=[dict(x=8.25,y=4,width=12,height=16)]),
                        dict(tint,radii=(6,)*4),dict(tint,alpha=.05)):
            sides[0]['active'][1] = partial
            self.assertIsNone(_encoded_shadow_over_tint(sides,observed,*pixel))

    def test_scrollbar_edge_requires_exact_samples_and_fully_covered_option(self):
        from demo_differential.comparison import _encoded_scrollbar_over_option

        pixel = (4,18)
        base = dict(kind='fill',opacity=1,alpha=1,color=(1,)*3,groups=[],clips=[],radii=8,
                    bounds=dict(x=0,y=0,width=340,height=204))
        tint = dict(base,color=(0,)*3,alpha=.04,radii=4,bounds=dict(x=4,y=0,width=332,height=32))
        edge = ({(0,0):80/255},pixel)
        thumb = dict(tint,alpha=.5,locked_tint_edge_witness=edge)
        sides = [dict(active=[base,dict(tint),dict(thumb)],coverages=[1,1,0]) for _ in range(2)]
        expected = ((206,)*3,(207,)*3)
        self.assertEqual(_encoded_scrollbar_over_option(sides,expected,*pixel),expected[0])
        self.assertIsNone(_encoded_scrollbar_over_option(sides,((245,)*3,expected[1]),*pixel))
        self.assertIsNone(_encoded_scrollbar_over_option(sides,(expected[0],(245,)*3),*pixel))
        sides[1]['active'][-1]['locked_tint_edge_witness'] = ({(0,0):79/255},pixel)
        self.assertIsNone(_encoded_scrollbar_over_option(sides,expected,*pixel))
        sides[1]['active'][-1]['locked_tint_edge_witness'] = edge
        sides[0]['active'][-2]['clips'] = [dict(x=4.25,y=0,width=332,height=32)]
        self.assertIsNone(_encoded_scrollbar_over_option(sides,expected,*pixel))

    def test_observed_focus_prefix_binds_equal_native_samples_at_its_replay_origin(self):
        web,native = [hard_shadow_stack(side) for side in ('web','native')]
        for rows in (web,native):
            rows[0]['color'] = (5/255,145/255,1)
            rows[2]['color'] = (22/255,119/255,1)
        bounds = web[0]['bounds']
        data = bytearray(264*36*3)
        data[3*(2*264+2):3*(2*264+3)] = bytes((158,201,255))
        packet = dict(source='Chromium LayerTree.replaySnapshot',last_command=8,width=264,height=36,
                      rgb=base64.b64encode(data).decode('ascii'))
        web[0]['source'].update(actual=dict(bounds=bounds),
                               hard_shadow_backdrop=dict(source='Chromium LayerTree.snapshotCommandLog',
                                                         layer_id='9',command=5,bounds=bounds,radius=6,
                                                         focus_prefix=packet))
        cache = {}
        for side,rows in (('web',web),('native',native)):
            for (spec,_,_),_ in _stacks(rows,side,1,True):
                cache[spec] = {(6,6): ((159,202,255),(159,202,255))}
        def bind(readback=None):
            return bind_blends((web,native),1,Path.cwd(),Path('out/mock'),cache,split_coverage=True,
                               read_native_outline=readback)
        expected = ((158,201,255),(159,202,255))
        sides = [dict(active=list(rows)) for rows in (web,native)]
        self.assertEqual(verified_blend(bind(),0,132,1,sides,expected),expected[0])
        self.assertIsNone(verified_blend(bind(),0,132,1,sides,((157,201,255),expected[1])))
        native_rgb = bytearray(data)
        native_rgb[3*(2*264+2):3*(2*264+3)] = bytes((159,201,255))
        gpu = bind(lambda _: (bytes(native_rgb),264,36))
        self.assertEqual(verified_blend(gpu,0,132,1,sides,(expected[0],(159,201,255))),expected[0])
        self.assertIsNone(verified_blend(gpu,0,132,1,sides,expected))
        evidence = web[0]['source'].pop('hard_shadow_backdrop')
        halo = bytearray(b'\xff'*(264*36*3))
        halo[:3] = bytes((230,244,255))
        evidence.update(source='Chromium LayerTree.replaySnapshot', command=25, width=264, height=36,
                        rgb=base64.b64encode(halo).decode('ascii'))
        web[0]['source']['focus_halo'] = evidence
        web[0]['clips'] = []
        white_hash = hashlib.sha256(b'\xff'*(264*36*4)).hexdigest()
        packet.update(last_command=28,backdrop_command=24,backdrop_sha256=white_hash)
        self.assertEqual(verified_blend(bind(),0,132,1,sides,expected),expected[0])
        packet['backdrop_sha256'] = '0'*64
        with self.assertRaises(ProtocolError):
            bind()
        packet['backdrop_sha256'] = white_hash
        packet['last_command'] = 27
        with self.assertRaises(ProtocolError):
            bind()
        packet['last_command'] = 28
        packet['width'] = 263
        with self.assertRaises(ProtocolError):
            bind()
        packet.update(width=264, popup_backdrop=120,
                      backdrop_sha256=hashlib.sha256(b'\xff'*(260*32*4)).hexdigest())
        clip = dict(x=-4,y=90,width=268,height=78)
        web[0]['source'].update(ancestry=[120], actual=dict(bounds=bounds, tag='INPUT',
                               editor=dict(focused=True), clips=[dict(bounds=clip)]))
        for rows in (web,native):
            for row in rows:
                row['clips'] = [clip]
        for key in cache:
            cache[key][(5,6)] = expected
        pixels = bind()
        self.assertEqual(verified_blend(pixels,0,132,1,sides,expected),expected[0])
        self.assertNotIn((-1,132),pixels)
        web[0]['source']['ancestry'] = [121]
        with self.assertRaises(ProtocolError):
            bind()

    def test_translated_outline_needs_observed_source_and_exact_rendered_channels(self):
        web, native = [hard_shadow_stack(side) for side in ('web','native')]
        box = web[0]['bounds']
        geometry = (260,32,6,True)
        for rows in (web,native):
            rows[0].update(offset=[0,2],spread=0,color=(0,)*3,alpha=.02,knockout=rows is web)
            rows[1].update(bounds=box,radii=(6,)*4 if rows is web else 6)
            rows[2]['color'] = (217/255,)*3
        proof = dict(source='Chromium LayerTree.snapshotCommandLog',layer_id='7',command=12,bounds=box,
                     geometry=dict(width=260,height=32,radius=6,stroke=1,color=[217]*3,shadow=True))
        web[1]['source'].update(actual=dict(bounds=box),opaque_outline_surface=proof)
        ctrl = {geometry: (bytes((239,))*260*34*3,260,34)}
        mock = Path('out/bin/mock')
        cache = {}
        for side, rows in (('web',web),('native',native)):
            requests = list(_stacks(rows,side,1,True,outline_controls=ctrl))
            self.assertEqual(sum(spec[8]>0 for (spec,_,_),_ in requests),2)
            for (spec,_,_),_ in requests:
                cache[spec] = {(8,37): ((238,)*3,(241,)*3)}
        pixels = bind_blends((web,native),1,Path.cwd(),mock,cache,split_coverage=True,outline_controls=ctrl)
        sides = [dict(active=list(rows)) for rows in (web,native)]
        self.assertEqual(verified_blend(pixels,2,163,1,sides,((239,)*3,(241,)*3)),(239,)*3)
        self.assertIsNone(verified_blend(pixels,2,163,1,sides,((238,)*3,(241,)*3)))
        self.assertIsNone(verified_blend(pixels,2,163,1,sides,((239,)*3,(242,)*3)))
        proof['geometry']['radius'] = 7
        unbound = bind_blends((web,native),1,Path.cwd(),mock,cache,split_coverage=True,outline_controls=ctrl)
        self.assertIsNone(verified_blend(unbound,2,163,1,sides,((239,)*3,(241,)*3)))
        proof['geometry']['radius'] = 6
        white = hashlib.sha256(b'\xff'*(4*260*34)).hexdigest()
        proof['popup_backdrop'] = dict(node=81,last_command=3,sha256=white,
                                       rgb=base64.b64encode(bytes([239])*(3*260*34)).decode('ascii'))
        web[1]['source'].update(ancestry=[82,81])
        web[1]['source']['actual']['clips'] = [dict(bounds=box)]
        bound = bind_blends((web,native),1,Path.cwd(),mock,cache,split_coverage=True,outline_controls=ctrl)
        self.assertEqual(verified_blend(bound,2,163,1,sides,((239,)*3,(241,)*3)),(239,)*3)
        rounded = [dict(active=[dict(kind='fill',groups=rows[0]['groups'],color=(1,)*3,alpha=1,opacity=1,
                                    bounds=dict(x=-4,y=129,width=268,height=37),radii=8,clips=[]),*rows],
                        coverages=[1]*4) for rows in (web,native)]
        self.assertEqual(verified_blend(bound,2,163,1,rounded,((239,)*3,(241,)*3)),(239,)*3)
        rounded[1]['active'][0]['bounds']['height'] -= 2
        self.assertIsNone(verified_blend(bound,2,163,1,rounded,((239,)*3,(241,)*3)))
        proof['popup_backdrop']['sha256'] = '0'*64
        unbound = bind_blends((web,native),1,Path.cwd(),mock,cache,split_coverage=True,outline_controls=ctrl)
        self.assertIsNone(verified_blend(unbound,2,163,1,sides,((239,)*3,(241,)*3)))
        shared = proof.pop('popup_backdrop')
        shared.update(sha256=white, rgb=base64.b64encode(bytes([236])*(3*260*34)).decode('ascii'))
        proof['shared_backdrop'] = shared
        web[1]['source']['actual']['clips'] = []
        for side in rounded:
            side['active'][0].update(radii=0,bounds=dict(x=-4,y=129,width=268,height=42),source=dict(backend_node_id=81))
        bound = bind_blends((web,native),1,Path.cwd(),mock,cache,split_coverage=True,outline_controls=ctrl)
        self.assertEqual(verified_blend(bound,2,163,1,rounded,((236,)*3,(241,)*3)),(236,)*3)
        self.assertIsNone(verified_blend(bound,2,163,1,sides,((236,)*3,(241,)*3)))
        rounded[0]['active'][0]['source']['backend_node_id'] = 80
        self.assertIsNone(verified_blend(bound,2,163,1,rounded,((236,)*3,(241,)*3)))

    def test_fractional_focus_requires_the_same_bounded_native_coverage_mask(self):
        for logical_width in (332,340):
            web, native = [hard_shadow_stack(side) for side in ('web','native')]
            for rows in (web,native):
                rows[0]['color'] = (5/255,145/255,1)
                rows[2]['color'] = (22/255,119/255,1)
                for row in rows:
                    row['bounds'] = dict(row['bounds'],width=row['bounds']['width']+logical_width-260)
            web[0]['source']['focus_halo'] = {'focus_prefix': {}}
            for side, rows in (('web',web),('native',native)):
                with self.subTest(width=logical_width,side=side):
                    requests = [key[0] for key,_ in _stacks(rows,side,1.5,fractional_outline=True)]
                    self.assertEqual([spec[2] for spec in requests if spec[23:]==(True,)],
                                     [498] if logical_width==332 else [])

    def test_wide_fractional_focus_requires_native_gpu_readback(self):
        web, native = [hard_shadow_stack(side) for side in ('web','native')]
        for rows in (web,native):
            rows[0]['color'] = (5/255,145/255,1)
            rows[2]['color'] = (22/255,119/255,1)
            for row in rows:
                row['bounds'] = dict(row['bounds'],width=row['bounds']['width']+80)
                row['clips'] = []
        bounds = web[0]['bounds']
        width, height = 516, 54
        white = bytes((255,))*(3*width*height)
        expected = ((133,186,255),(134,186,255))
        halo = bytes((234,245,255))+white[3:]
        layer = dict(x=bounds['x']-2,y=bounds['y']-2,width=bounds['width']+4,height=bounds['height']+4)
        packet = dict(source='independent Chromium composited focus control',last_command=28,width=width,height=height,
                      transparent_backdrop=True,backdrop_command=24,
                      backdrop_sha256=hashlib.sha256(bytes(4*width*height)).hexdigest(),
                      rgb=base64.b64encode(bytes(expected[0])+white[3:]).decode('ascii'),
                      compositor_bounds=dict(layer))
        web[0]['source'].update(actual=dict(bounds=bounds),focus_halo=dict(
            source='Chromium LayerTree.replaySnapshot',layer_id='9',command=25,bounds=bounds,radius=6,
            width=width,height=height,rgb=base64.b64encode(halo).decode('ascii'),focus_prefix=packet,
            compositor_bounds=layer))
        root, mock = Path.cwd(), Path('out/mock')

        def readback(rows):
            self.assertEqual(rows,native)
            return bytes(expected[1])+white[3:],width,height

        with patch('demo_differential.shape_blend_witness._batch') as cpu:
            self.assertFalse(bind_blends((web,native),1.5,root,mock,{},fractional_outline=True))
            self.assertFalse(bind_blends((web,native),1.5,root,mock,{},fractional_outline=True,
                                         read_native_outline=lambda _: None))
            pixels = bind_blends((web,native),1.5,root,mock,{},fractional_outline=True,read_native_outline=readback)
            cpu.assert_not_called()
        point = (-3,195)
        sides = tuple(dict(active=rows) for rows in (web,native))
        self.assertEqual(verified_blend(pixels,*point,1.5,sides,expected),expected[0])
        self.assertIsNone(verified_blend(pixels,*point,1.5,sides,((255,)*3,expected[1])))
        self.assertIsNone(verified_blend(pixels,*point,1.5,sides,(expected[0],(255,)*3)))
        with self.assertRaisesRegex(ProtocolError,'apertures differ'):
            bind_blends((web,native),1.5,root,mock,{},fractional_outline=True,
                        read_native_outline=lambda _: (white,width-1,height))
        packet['compositor_bounds']['x'] -= 2
        with self.assertRaisesRegex(ProtocolError,'differs from the observed compositing layer'):
            bind_blends((web,native),1.5,root,mock,{},fractional_outline=True,read_native_outline=readback)

    def test_half_pixel_popup_focus_requires_the_actual_opaque_clipped_owner(self):
        web, native = [hard_shadow_stack(side) for side in ('web','native')]
        for rows in (web,native):
            rows[0]['color'] = (5/255,145/255,1)
            rows[2]['color'] = (22/255,119/255,1)
        bounds = web[0]['bounds']
        clip = dict(x=-4,y=124,width=340,height=44)
        for row in (*web,*native):
            row['clips'] = [clip]
        point, expected = (7,199), ((133,186,255),(134,186,255))
        width,height = 396,54
        index = 3*(4*width+10)
        raw = b'\xff'*index+bytes(expected[0])+b'\xff'*(3*width*height-index-3)
        packet = dict(source='independent Chromium clipped focus control',last_command=54,width=width,height=height,
                      popup_backdrop=31,popup_clip=dict(bounds=clip,radius=8),layer_origin=[-4,123],backdrop_command=50,
                      backdrop_sha256=hashlib.sha256(b'\xff'*(4*390*49)).hexdigest(),
                      rgb=base64.b64encode(raw).decode('ascii'))
        web[0]['source'].update(ancestry=[31],actual=dict(bounds=bounds,tag='INPUT',editor=dict(focused=True),
                                                        clips=[dict(bounds=clip)]),
                               focus_halo=dict(source='Chromium LayerTree.replaySnapshot',layer_id='34',command=51,
                                               bounds=bounds,radius=6,focus_prefix=packet))
        cache = {}
        for (spec,dx,dy),_ in _stacks(web,'web',1.5,fractional_outline=True):
            cache[spec] = {(point[0]-dx,point[1]-dy):expected} if spec[23:]==(True,) else {}
        bind = lambda: bind_blends((web,native),1.5,Path.cwd(),Path('out/mock'),cache,fractional_outline=True)
        base = dict(kind='fill',bounds=clip,radii=8,clips=[],color=(1,)*3,alpha=1,opacity=1,groups=web[0]['groups'],
                    source=dict(backend_node_id=31,actual=dict(bounds=clip)))
        sides = [dict(active=[base,*web],coverages=[1]*4),
                 dict(active=[dict(base,groups=[]),*native],coverages=[1]*4)]
        pixels = bind()
        self.assertEqual(verified_blend(pixels,*point,1.5,sides,expected),expected[0])
        self.assertIsNone(verified_blend(pixels,*point,1.5,sides,((255,)*3,expected[1])))
        self.assertIsNone(verified_blend(pixels,*point,1.5,sides,(expected[0],(255,)*3)))
        earlier = dict(kind='glyph',color=(0,)*3)
        covered = [dict(active=[earlier,*side['active']],coverages=[.65,*side['coverages']]) for side in sides]
        self.assertEqual(verified_blend(pixels,*point,1.5,covered,expected),expected[0])
        covered[0]['active'][:2] = base,earlier
        self.assertIsNone(verified_blend(pixels,*point,1.5,covered,expected))
        covered[0]['active'][:2] = earlier,base
        base['alpha'] = .99
        self.assertIsNone(verified_blend(pixels,*point,1.5,covered,expected))
        base['alpha'] = 1
        base['source']['backend_node_id'] = 32
        self.assertIsNone(verified_blend(pixels,*point,1.5,sides,expected))
        packet['layer_origin'] = [-4,124]
        with self.assertRaisesRegex(ProtocolError,'requires the measured half-pixel origin'):
            bind()

    def test_focus_readback_uses_only_the_verified_popup_clip_aperture(self):
        colors = ((158,201,255),(159,201,255))
        web,native = (bytes(rgb)*25 for rgb in colors)
        pixels = {}
        layers = object()
        _bind_focus_outline_readback(pixels,layers,(web,5,5,2),(native,5,5),4,20,1)
        self.assertEqual(pixels,{(4,20):[(layers,colors)]})
        focus = dict(kind='border')
        shadow = dict(bound_shadow_pair=(object(),1,(bytes([0]),1,1,(4,20)),(bytes([2]),1,1,(4,20))))
        covered = _overlapping_popup_shadow_pixels([focus,shadow],(focus,),(2,18,5,5))
        self.assertEqual(covered,{(4,20)})
        pixels.clear()
        _bind_focus_outline_readback(pixels,layers,(web,5,5,2),(native,5,5),4,20,1,shadowed=covered)
        self.assertFalse(pixels)

    def test_popup_shadow_requires_the_ordered_focus_and_shadow_sources(self):
        point = (15,15)
        shadow_plane = bytes([1]),1,1,point
        border = (22,119,255)
        expected = (21,118,254),border
        profiles = ((1,'bound_shadow_pair',(object(),2,shadow_plane,shadow_plane)),
                    (1.5,'d3d12_shadow_backdrop',(2,shadow_plane,None)))
        for dpr,group_key,group in profiles:
            with self.subTest(dpr=dpr):
                x,y = (value/dpr+2 for value in point)
                focus = tuple((dict(kind='border',bounds=dict(x=x,y=y),source=dict(owner_targets=['select'])),)
                              for _ in range(2))
                shadow_source = dict(kind='shadow',source=dict(owner_targets=['select.popup']),**{group_key:group})
                if dpr == 1.5:
                    shadow_source['d3d12_shadow_domain'] = shadow_plane
                shadows = tuple(tuple(dict(shadow_source) for _ in range(2)) for _ in range(2))
                layers = tuple([*under,*over] for under,over in zip(focus,shadows,strict=True))

                for color, pair in ((border,expected),((255,)*3,((254,)*3,(253,)*3))):
                    def read_native(rows, *, popup):
                        self.assertIs(rows,focus[1])
                        self.assertEqual(popup,shadows[1])
                        return bytes(pair[1]),1,1

                    pixels = {}
                    prefix = bytes(color),1,1,0
                    self.assertEqual(_bind_focus_popup_shadow(pixels,layers,focus,prefix,read_native,dpr=dpr),{point})
                    sides = tuple(dict(active=rows) for rows in layers)
                    self.assertEqual(verified_blend(pixels,*point,dpr,sides,pair),pair[0])
                    self.assertIsNone(verified_blend(pixels,*point,dpr,(sides[0],dict(active=list(focus[1]))),pair))
                    self.assertIsNone(verified_blend(pixels,*point,dpr,(dict(active=list(shadows[0])),sides[1]),pair))
                    for i in range(2):
                        erased = list(pair)
                        erased[i] = (255,)*3
                        self.assertIsNone(verified_blend(pixels,*point,dpr,sides,tuple(erased)))

                    if dpr == 1.5:
                        last_shadow = shadows[0][-1]
                        last_shadow['d3d12_shadow_domain'] = bytes([0]), 1, 1, point
                        self.assertIsNone(verified_blend(pixels,*point,dpr,sides,pair))
                        last_shadow['d3d12_shadow_domain'] = shadow_plane

                    self.assertFalse(_bind_focus_popup_shadow(
                        {},(layers[0][::-1],layers[1]),focus,prefix,read_native,dpr=dpr))

    def test_grouped_popup_shadow_composites_each_measured_focus_pixel_once(self):
        left,top = 15,18
        origin = left,top
        bounds = {'x': left/1.5+2, 'y': top/1.5+2}
        prefix_rgb = bytes([22,119,255,255,255,255])
        shadow = bytes([13,13]),2,1,origin
        native_white = bytes([242,242,242,255])*2,2,1,origin

        def read_shadow(rgb):
            self.assertEqual(rgb,(255,255,255))
            return native_white

        group = (2,shadow,read_shadow)
        domain = bytes([1,1]),2,1,origin
        focus = tuple((dict(kind='border',bounds=bounds,source=dict(owner_targets=['control'])),)
                      for _ in range(2))
        shadows = tuple(tuple(dict(kind='shadow',source=dict(owner_targets=['control.popup']),
                                   d3d12_shadow_backdrop=group,d3d12_shadow_domain=domain,native_shadow_grouped=grouped)
                              for _ in range(2)) for grouped in (False,True))
        inventories = tuple([*under,*over] for under,over in zip(focus,shadows,strict=True))
        sides = tuple(dict(active=rows) for rows in inventories)

        def read_native(rows, *, popup):
            self.assertIs(rows,focus[1])
            self.assertEqual(popup,())
            return prefix_rgb,2,1

        pixels = {}
        prefix = prefix_rgb,2,1,0
        self.assertEqual(_bind_focus_popup_shadow(pixels,inventories,focus,prefix,read_native,dpr=1.5),
                         {origin,(left+1,top)})
        pair = (20,112,242),(21,113,242)
        self.assertEqual(verified_blend(pixels,*origin,1.5,sides,pair),pair[0])
        self.assertIsNone(verified_blend(pixels,*origin,1.5,sides,(pair[0],(21,112,241))))
        self.assertIsNone(verified_blend(pixels,*origin,1.5,(sides[0],dict(active=inventories[1][::-1])),pair))
        self.assertEqual(verified_blend(pixels,left+1,top,1.5,sides,((242,)*3,)*2),(242,)*3)
        self.assertIsNone(verified_blend(pixels,left+1,top,1.5,sides,((241,)*3,)*2))

    def test_same_chromium_layer_shadow_requires_the_bound_outline_and_unmodified_backdrop(self):
        point = (2,4)
        bounds = dict(x=2,y=4,width=2,height=1)
        encode = lambda data: base64.b64encode(bytes(data)).decode()
        receipt = dict(source='Chromium LayerTree.replaySnapshot',popup=20,width=2,height=1,
                       outline_command=4,before_command=17,last_command=31,mask=encode([1,0]),gray=encode([221,0]))
        outline = dict(layer_id='28',command=4,shadowed=receipt)
        lower = tuple((dict(kind='fill',bounds=bounds,source=dict(owner_targets=['select'],
                       opaque_outline_surface=outline)),dict(kind=kind)) for kind in ('border','outline'))
        popup = dict(layer_id='28',clip_command=18,white_fill_command=32)
        group = (object(),2)
        shadow = dict(kind='shadow',bound_shadow_pair=group,source=dict(owner_targets=['select.popup'],
                      backend_node_id=20,isolated_shadow_group=popup))
        shadows = tuple((shadow.copy(),shadow.copy()) for _ in range(2))
        layers = tuple([*front,*back] for front,back in zip(lower,shadows,strict=True))
        expected = (221,)*3,(223,)*3

        def read_native(rows, *, popup):
            self.assertIs(rows,lower[1])
            self.assertEqual(popup,shadows[1])
            return bytes(expected[1])*2,2,1

        pixels = {}
        _bind_shadowed_outline(pixels,layers,lower,read_native)
        sides = [dict(active=rows) for rows in layers]
        self.assertEqual(verified_blend(pixels,*point,1,sides,expected),expected[0])
        self.assertIsNone(verified_blend(pixels,point[0]+1,point[1],1,sides,expected))
        self.assertIsNone(verified_blend(pixels,*point,1,sides,((255,)*3,expected[1])))
        self.assertIsNone(verified_blend(pixels,*point,1,sides,(expected[0],(255,)*3)))
        self.assertIsNone(verified_blend(pixels,*point,1,(sides[0],dict(active=list(shadows[1]))),expected))
        receipt['last_command'] = 30
        with self.assertRaisesRegex(ProtocolError,'bound paint commands'):
            _bind_shadowed_outline({},layers,lower,read_native)

    def test_soft_shadow_replays_the_independently_matched_hard_edge_below_it(self):
        from demo_differential.comparison import _encoded_shadow_pair
        from demo_differential.shape_blend_witness import bind_hard_shadow_backdrops

        point = (3,130)
        spec = (6,6,260,32,6,0,1,2,.1,(5,145,255),(0,0,0),(255,255,255),0,0,0,
                False,False,0,1,False,False,False,True)
        hard = [hard_shadow_stack(side)[0] for side in ('web','native')]
        for row in hard:
            row['color'] = (5/255,145/255,1)
            row['source'] = {'owner_targets':['select']}
        hard[0]['source']['actual'] = {'bounds':hard[0]['bounds']}
        hard[0]['source']['hard_shadow_backdrop'] = dict(source='Chromium LayerTree.snapshotCommandLog',
            layer_id='7',command=5,bounds=hard[0]['bounds'],radius=6)
        backing = (250,253,255)
        bind_hard_shadow_backdrops(hard[:1],hard[1:],Path.cwd(),Path('out/bin/mock'),
                                  {spec:{(9,4):(backing,backing)}})
        web_coverage = bytes([14]),1,1,point
        native_coverage = bytes([16]),1,1,point
        soft_pair = object(),3,web_coverage,native_coverage
        web_row = {'bound_shadow_pair':soft_pair,'isolated_shadow_witness':web_coverage}
        native_row = {'bound_shadow_pair':soft_pair,'native_shadow_witness':native_coverage,
                      'native_shadow_sources':((bytes([4]),bytes([5]),bytes([7])),1,1,point)}
        sides = [dict(active=[bottom,*[row.copy() for _ in range(3)]],coverages=[0,1,1,1],variable=[0,1,2,3])
                 for bottom,row in zip(hard,(web_row,native_row),strict=True)]
        observed = ((236,239,241),(234,237,239))
        self.assertEqual(_encoded_shadow_pair(sides,observed,*point),observed[0])
        self.assertIsNone(_encoded_shadow_pair(sides,((237,239,241),observed[1]),*point))
        self.assertIsNone(_encoded_shadow_pair(sides,(observed[0],(235,237,239)),*point))
        colors,_,_,_=hard[0]['hard_shadow_backdrop']
        colors.clear()
        self.assertEqual(_encoded_shadow_pair(sides,((241,)*3,(239,)*3),*point),(241,)*3)
        hard[1].pop('hard_shadow_backdrop')
        self.assertIsNone(_encoded_shadow_pair(sides,observed,*point))

    def test_root_layer_halo_keeps_the_independent_native_pixel_and_checks_its_clip(self):
        from demo_differential.shape_blend_witness import bind_hard_shadow_backdrops

        spec = (6,6,260,32,6,0,1,2,.1,(5,145,255),(0,0,0),(255,255,255),0,0,0,
                False,False,0,1,False,False,False,True)
        web,native = (hard_shadow_stack(side)[0] for side in ('web','native'))
        color = 5/255,145/255,1
        owners = {'owner_targets':['select']}
        web.update(color=color,clips=[],source=dict(owners,actual={'bounds':web['bounds']}))
        native.update(color=color,clips=[],source=owners)
        raw = bytearray(b'\xff'*(264*36*3))
        point = 3,164
        at = 3*(34*264+5)
        raw[at:at+3] = bytes([230,244,255])
        web['source']['focus_halo'] = dict(source='Chromium LayerTree.replaySnapshot',layer_id='10',command=25,
            bounds=web['bounds'],radius=6,width=264,height=36,rgb=base64.b64encode(raw).decode('ascii'))
        independent = (231,245,255)
        cache = {spec:{(9,38):((235,247,255),independent)}}
        bind_hard_shadow_backdrops([web],[native],Path.cwd(),Path('out/bin/mock'),cache)
        colors,(x,y),_,_ = web['hard_shadow_backdrop']
        self.assertIs(web['hard_shadow_backdrop'],native['hard_shadow_backdrop'])
        self.assertEqual(colors[(point[0]-x,point[1]-y)],((230,244,255),independent))
        self.assertEqual(cache[spec][(9,38)][0],(235,247,255))
        del web['hard_shadow_backdrop'],native['hard_shadow_backdrop']
        native['clips'] = [dict(x=0,y=132,width=260,height=32)]
        bind_hard_shadow_backdrops([web],[native],Path.cwd(),Path('out/bin/mock'),cache)
        self.assertNotIn('hard_shadow_backdrop',web)

    def test_isolated_soft_shadow_replays_native_sources_in_order_over_known_backdrop(self):
        from demo_differential.comparison import _encoded_shadow_pair

        bottom = dict(kind='shadow', color=(5/255,145/255,1), alpha=.1, opacity=1, groups=[], blur=0)
        browser = (bytes([22]), 1, 1, (3, 4))
        opaque = (bytes([23]), 1, 1, (3, 4))
        binding = object(), 3, browser, opaque
        layers = tuple(bytes([value]) for value in (1,7,16))
        web = dict(kind='shadow', bound_shadow_pair=binding, isolated_shadow_witness=browser)
        native = dict(kind='shadow', bound_shadow_pair=binding, native_shadow_witness=opaque,
                      native_shadow_sources=(layers, 1, 1, (3, 4)))
        sides = [dict(active=[dict(bottom), *[row.copy() for _ in range(3)]], coverages=[1]*4, variable=[1,2,3])
                 for row in (web,native)]
        observed = ((210,223,233),(209,221,232))
        self.assertEqual(_encoded_shadow_pair(sides, observed, 3, 4), observed[0])
        self.assertIsNone(_encoded_shadow_pair(sides, (observed[0],(209,222,232)), 3, 4))
        self.assertIsNone(_encoded_shadow_pair(sides, observed, 4, 4))
        sides[1]['active'][1]['native_shadow_sources'] = (layers[::-1], 1, 1, (3, 4))
        self.assertIsNone(_encoded_shadow_pair(sides, observed, 3, 4))
        sides[1]['active'][1]['native_shadow_sources'] = (layers, 1, 1, (3, 4))
        sides[0]['coverages'][0] = .9
        self.assertIsNone(_encoded_shadow_pair(sides, observed, 3, 4))

    def test_d3d12_popup_shadow_matches_only_the_two_opaque_white_readbacks(self):
        from demo_differential.comparison import _encoded_d3d12_white_shadow, _native_d3d12_white_shadow_matches

        origin = 3,4
        web = bytes([13]),1,1,origin
        native = bytes([239,239,239,255]),1,1,origin
        group = (3,web,lambda color: native if color==(255,)*3 else None)
        row = dict(kind='shadow',d3d12_shadow_backdrop=group,
                   d3d12_shadow_domain=(bytes([1]), 1, 1, origin))
        fill = dict(kind='fill',color=(1,)*3,alpha=1,opacity=1,groups=[],clips=[],radii=2,
                    bounds=dict(x=0,y=0,width=10,height=10))
        sides = [dict(active=[fill,row,row],coverages=[1,.2,.3],variable=[1,2]) for _ in range(2)]
        observed = (242,)*3,(239,)*3
        self.assertEqual(_encoded_d3d12_white_shadow(sides,observed,*origin),observed[0])
        self.assertTrue(_native_d3d12_white_shadow_matches([fill,row,row],[1,.2,.3],[1,2],observed[1],*origin))
        self.assertFalse(_native_d3d12_white_shadow_matches([fill,row,row],[1,.2,.3],[1,2],observed[0],*origin))
        self.assertIsNone(_encoded_d3d12_white_shadow(sides,((243,242,242),observed[1]),*origin))
        self.assertIsNone(_encoded_d3d12_white_shadow(sides,(observed[0],(240,239,239)),*origin))
        self.assertIsNone(_encoded_d3d12_white_shadow(sides,observed,4,4))
        sides[1]['active'][0] = dict(fill,color=(0,)*3)
        self.assertIsNone(_encoded_d3d12_white_shadow(sides,observed,*origin))
        sides[1]['active'][0] = fill
        sides[1]['active'][-1] = dict(row,d3d12_shadow_backdrop=(3,web,None))
        self.assertIsNone(_encoded_d3d12_white_shadow(sides,observed,*origin))

        hidden = dict(kind='shadow',alpha=.1,opacity=1,color=(0,)*3,groups=[])
        sides[1] = dict(active=[hidden,fill,row,row],coverages=[.5,1,.2,.3],variable=[0,2,3])
        self.assertEqual(_encoded_d3d12_white_shadow(sides,observed,*origin),observed[0])
        self.assertIsNone(_encoded_d3d12_white_shadow(sides,(observed[0],(240,)*3),*origin))
        for visible in (dict(fill,opacity=.9),dict(fill,clips=[dict(x=2.25,y=0,width=6,height=6)]),
                        dict(fill,bounds=dict(x=1.8,y=2.5,width=6,height=6),radii=3)):
            with self.subTest(visible=visible):
                sides[1]['active'][1] = visible
                self.assertIsNone(_encoded_d3d12_white_shadow(sides,observed,*origin))
        sides[1]['active'][:2] = [fill,hidden]
        self.assertIsNone(_encoded_d3d12_white_shadow(sides,observed,*origin))

    def test_d3d12_chip_shadow_requires_a_clear_web_prefix_and_full_tint(self):
        from demo_differential.comparison import _d3d12_chip_shadow

        origin = (3,4)
        web = bytes([5]),1,1,origin
        native = bytes([233,233,233,255]),1,1,origin
        group = (3,web,lambda color: native if color==(240,)*3 else None)
        tint = dict(kind='fill',color=(0,)*3,alpha=.06,opacity=1,groups=[],clips=[],radii=0,
                    bounds=dict(x=0,y=0,width=10,height=10))
        shadow = dict(kind='shadow',d3d12_shadow_backdrop=group,d3d12_clear_shadow_prefix_bottom=6,
                      d3d12_shadow_domain=(bytes([1]), 1, 1, origin))
        active = [tint,shadow]
        self.assertEqual(_d3d12_chip_shadow(active,[1,1],[1],*origin,web=True),(group,(235,)*3))
        self.assertEqual(_d3d12_chip_shadow(active,[1,1],[1],*origin,web=False),(group,(233,)*3))
        self.assertIsNone(_d3d12_chip_shadow(active,[.9,1],[1],*origin,web=True))
        shadow['d3d12_clear_shadow_prefix_bottom'] = 5.5
        self.assertIsNone(_d3d12_chip_shadow(active,[1,1],[1],*origin,web=True))
        del shadow['d3d12_clear_shadow_prefix_bottom']
        self.assertIsNone(_d3d12_chip_shadow(active,[1,1],[1],*origin,web=False))

    def test_d3d12_popup_corner_requires_both_independent_caster_readbacks(self):
        from demo_differential.comparison import _encoded_d3d12_popup_corner
        from demo_differential.shape_witness import _shadow_clear_corner_mask

        origin = (3,4)
        browser = bytes([5]),1,1,origin
        native = bytes([248,248,248,255]),1,1,origin
        group = (4,lambda: browser,lambda: native,(0,0,30,20),6,6,2)
        white = dict(kind='fill',color=(1,)*3,alpha=1,opacity=1,groups=[])
        shadow = dict(kind='shadow',d3d12_popup_surface=group)
        fill = dict(white,d3d12_popup_surface=group)
        sides = [dict(active=[white,shadow,fill],coverages=[1,.2,.3],variable=[1,2]),
                 dict(active=[white,shadow],coverages=[1,.2],variable=[1])]
        observed = (250,)*3,(248,)*3
        self.assertEqual(_encoded_d3d12_popup_corner(sides,observed,*origin),observed[0])
        self.assertIsNone(_encoded_d3d12_popup_corner(sides,((255,)*3,observed[1]),*origin))
        self.assertIsNone(_encoded_d3d12_popup_corner(sides,(observed[0],(255,)*3),*origin))
        normal = native
        native = bytes([255,255,255,255]),1,1,origin
        self.assertIsNone(_encoded_d3d12_popup_corner(sides,(observed[0],(255,)*3),*origin))
        native = normal
        self.assertIsNone(_encoded_d3d12_popup_corner(sides,observed,6,4))
        unknown_prefix = (*group[:-2],None,group[-1])
        shadow['d3d12_popup_surface'] = fill['d3d12_popup_surface'] = unknown_prefix
        self.assertIsNone(_encoded_d3d12_popup_corner(sides,observed,*origin))
        mask = bytearray(4*6**2)
        mask[4*6+3] = 1
        space = dict(source='Chromium LayerTree.replaySnapshot',before_command=11,scale=3,radius_px=6,
                     mask=base64.b64encode(mask).decode('ascii'),sha256=hashlib.sha256(mask).hexdigest())
        source = dict(radius=4,clip_command=12,clear_corner_prefix=space)
        fill['d3d12_clear_corner_prefix'] = _shadow_clear_corner_mask(source,1.5)
        self.assertEqual(_encoded_d3d12_popup_corner(sides,observed,*origin),observed[0])
        self.assertIsNone(_encoded_d3d12_popup_corner(sides,((255,)*3,observed[1]),*origin))
        self.assertIsNone(_encoded_d3d12_popup_corner(sides,observed,24,4))
        space['before_command'] = 10
        with self.assertRaises(ProtocolError):
            _shadow_clear_corner_mask(source,1.5)
        del fill['d3d12_clear_corner_prefix']
        shadow['d3d12_popup_surface'] = fill['d3d12_popup_surface'] = group
        sides[0]['active'][0] = dict(white,color=(0,)*3,alpha=.06)
        self.assertIsNone(_encoded_d3d12_popup_corner(sides,observed,*origin))

        tinted = bytes((235,235,235,255)),1,1,origin

        def read_native(backdrop=(255,)*3):
            self.assertIn(backdrop,((255,)*3,(240,)*3))
            return native if backdrop==(255,)*3 else tinted

        group = (4,lambda: browser,read_native,(0,0,30,20),6,6,2)
        box = dict(x=0,y=0,width=30,height=20)
        shadow['d3d12_popup_surface'] = group
        fill.update(d3d12_popup_surface=group,clips=[],locked_edge_witness=({origin:15/255},(0,0)))
        backing = dict(white,bounds=box,radii=0,clips=[])
        tint = dict(backing,color=(0,)*3,alpha=.06)
        sides = [dict(active=[backing,tint,shadow,fill],coverages=[1,1,.2,.3],variable=[2,3]),
                 dict(active=[backing,tint.copy(),shadow],coverages=[1,1,.2],variable=[2])]
        observed = (236,)*3,(235,)*3
        self.assertEqual(_encoded_d3d12_popup_corner(sides,observed,*origin),observed[0])
        self.assertIsNone(_encoded_d3d12_popup_corner(sides,(observed[0],(255,)*3),*origin))
        fill['locked_edge_witness'] = ({},(0,0))
        self.assertIsNone(_encoded_d3d12_popup_corner(sides,observed,*origin))
        fill['locked_edge_witness'] = ({origin:15/255},(0,0))
        sides[1]['active'][1]['alpha'] = .05
        self.assertIsNone(_encoded_d3d12_popup_corner(sides,observed,*origin))

    def test_d3d12_uses_shared_halo_proof_only_above_the_actual_focus_box(self):
        from demo_differential.comparison import _encoded_d3d12_halo_shadow

        origin = 3,4
        browser = bytes([22,22,22,22]),1,4,origin
        group = 3,browser,None
        captured = bytes([210,222,233,255])*4,1,4,origin
        proof = group,(bytes([230,244,255])*4,1,4,origin),lambda: captured
        halo = dict(kind='shadow',d3d12_focus_halos={id(group):proof})
        popup = dict(kind='shadow',d3d12_shadow_backdrop=group,
                     d3d12_shadow_domain=(bytes([1])*4, 1, 4, origin))
        sides = [dict(active=[halo,popup],coverages=[.5,.5],variable=[0,1]) for _ in range(2)]
        actual = (210,223,233),(210,222,233)
        self.assertEqual(_encoded_d3d12_halo_shadow(sides,actual,*origin),actual[0])
        self.assertIsNone(_encoded_d3d12_halo_shadow(sides,actual,3,7))
        self.assertIsNone(_encoded_d3d12_halo_shadow(sides,((211,223,233),actual[1]),*origin))
        self.assertIsNone(_encoded_d3d12_halo_shadow(sides,(actual[0],(211,222,233)),*origin))
        sides[1]['active'][0] = dict(kind='shadow')
        self.assertIsNone(_encoded_d3d12_halo_shadow(sides,actual,*origin))

    def test_translucent_rounded_fill_requires_matching_physical_branches(self):
        web, native = [hard_shadow_stack(side)[1:] for side in ('web', 'native')]
        for fill, _ in (web, native):
            fill.update(bounds=web[0]['bounds'], radii=6, alpha=.04, color=(0., 0., 0.))
        (request, x, y), _ = next(_stacks(web, 'web', 1, True))
        self.assertEqual((request, x, y), next(_stacks(native, 'native', 1, True))[0])
        self.assertEqual(request[15:17], (True, True))
        self.assertEqual(struct.pack('<f', request[18]), struct.pack('<f', .04))
        self.assertFalse(list(_stacks(web, 'web', 1.5, True)))
        self.assertFalse(list(_stacks(web, 'web', 1, False)))
        colors = ((241, 241, 241), (239, 239, 239))
        cache = {request: _samples([[7, 4, *colors[0], *colors[1]]])}
        pixels = bind_blends((web, native), 1, Path.cwd(), Path('out/bin/mock'), cache, split_coverage=True)
        sides = tuple({'active': rows} for rows in (web, native))
        self.assertEqual(verified_blend(pixels, x + 7, y + 4, 1, sides, colors), colors[0])
        self.assertIsNone(verified_blend(pixels, x + 7, y + 4, 1, sides, (colors[0], (240, 240, 240))))
        native[0]['bounds'] = dict(native[0]['bounds'], x=.5)
        self.assertFalse(list(_stacks(native, 'native', 1, True)))
        native[0].update(bounds=dict(x=.5, y=132.5, width=259, height=31), radii=5.5)
        centerline = (request + (True,), x, y)
        self.assertEqual(list(_stacks(native, 'native', 1, True)), [(centerline, native)])
        self.assertEqual([key for key, _ in _stacks(web, 'web', 1, True)], [(request, x, y), centerline])
        centered_colors = ((241, 241, 241), (242, 242, 242))
        cache[centerline[0]] = _samples([[7, 4, *centered_colors[0], *centered_colors[1]]])
        pixels = bind_blends((web, native), 1, Path.cwd(), Path('out/bin/mock'), cache, split_coverage=True)
        self.assertEqual(verified_blend(pixels, x + 7, y + 4, 1, sides, centered_colors), centered_colors[0])
        self.assertIsNone(verified_blend(pixels, x + 7, y + 4, 1, sides, colors))

    def test_translucent_fractional_stroke_requires_captured_d3d12_domain(self):
        web, native = [hard_shadow_stack(side)[1:] for side in ('web', 'native')]
        for fill, _ in (web, native):
            fill.update(bounds=web[0]['bounds'], radii=6, alpha=.04, color=(0., 0., 0.))
        self.assertFalse(list(_stacks(web, 'web', 1.5)))
        self.assertFalse(list(_stacks(web, 'web', 1.25, fractional_outline=True)))
        (request, x, y), _ = next(_stacks(web, 'web', 1.5, fractional_outline=True))
        self.assertEqual(request[5], 1.5)
        self.assertEqual(request[15:17], (False, False))
        self.assertEqual((request, x, y), next(_stacks(native, 'native', 1.5, fractional_outline=True))[0])
        centered_web = list(_stacks(web, 'web', 1.5, fractional_outline=True))[-1][0]
        cache = {request: _samples([[1, 4, 238, 238, 238, 235, 235, 235]]), centered_web[0]: {}}
        bound = bind_blends((web, native), 1.5, Path.cwd(), Path('out/bin/mock'), cache, fractional_outline=True)
        sides = tuple({'active': rows} for rows in (web, native))
        observed = ((238,)*3, (235,)*3)
        self.assertEqual(verified_blend(bound, x+1, y+4, 1.5, sides, observed), observed[0])
        self.assertIsNone(verified_blend(bound, x+1, y+4, 1.5, sides, (observed[0], (236,)*3)))

    def test_opaque_stroke_uses_the_independent_chromium_control(self):
        web, native = [hard_shadow_stack(side)[1:] for side in ('web', 'native')]
        for _, border in (web, native):
            border['color'] = (217/255,)*3
        source = web[0]['source']
        source['actual'] = {'bounds': web[0]['bounds']}
        source['opaque_outline_surface'] = dict(source='Chromium LayerTree.snapshotCommandLog',
            bounds=web[0]['bounds'], command=4, layer_id='10',
            geometry=dict(width=260,height=32,radius=6,stroke=1,color=[217]*3))
        controls = {(260,32,6): (bytes([237])*(390*48*3),390,48)}
        (request, x, y), _ = next(_stacks(web,'web',1.5,outline_controls=controls))
        self.assertEqual(request[-1], True)
        self.assertEqual((request,x,y), next(_stacks(native,'native',1.5,outline_controls=controls))[0])
        cache = {request: _samples([[5,4,236,236,236,236,236,236]],allow_equal=True)}
        pixels = bind_blends((web,native),1.5,Path.cwd(),Path('out/bin/mock'),cache,outline_controls=controls)
        sides = tuple({'active':rows} for rows in (web,native))
        self.assertEqual(verified_blend(pixels,x+5,y+4,1.5,sides,((237,)*3,(236,)*3)),(237,)*3)
        self.assertIsNone(verified_blend(pixels,x+5,y+4,1.5,sides,((237,)*3,(235,)*3)))
        source['opaque_outline_surface']['geometry']['stroke'] = 2
        self.assertFalse(bind_blends((web,native),1.5,Path.cwd(),Path('out/bin/mock'),cache,outline_controls=controls))

    def test_blue_button_outline_witness_keeps_opaque_source_order(self):
        from demo_differential.shape_blend_witness import bind_button_outlines

        key = 260,24,4,True
        bounds = dict(x=0,y=132,width=260,height=24)
        web,native = (hard_shadow_stack(side) for side in ('web','native'))
        for rows,side in ((web,'web'),(native,'native')):
            shadow,fill,border = rows
            shadow.update(bounds=bounds,radii=4,color=(0,)*3,offset=[0,2],spread=0,alpha=.02,knockout=side=='web')
            fill.update(bounds=bounds,radii=4)
            border.update(color=(64/255,150/255,1))
            for row in rows:
                row['clips']=[]
        web[-1].update(bounds=bounds,radii=(4,)*4)
        web[0]['source'].update(actual={'bounds':bounds},opaque_outline_surface={
            'source':'Chromium LayerTree.snapshotCommandLog','layer_id':'10','command':44,'bounds':bounds,
            'geometry':dict(width=260,height=24,radius=4,stroke=1,color=[64,150,255],shadow=True)})
        native[-1].update(bounds=dict(x=1,y=133,width=258,height=22),radii=3)
        native[0]['source'].update(owner={'index':1},actual={'effect_kind':0},kind=0)
        colors = (198,222,251),(200,224,253)
        planes = [bytearray(b'\xff'*(390*39*3)) for _ in range(2)]
        at = 3*(32*390+389)
        for i,rgb in enumerate(colors):
            planes[i][at:at+3] = bytes(rgb)
            planes[i][0:3] = bytes([252+i]*3)
        capture = lambda *args:(planes[1],390,39)
        controls = {key:(planes[0],390,39)}
        pixels = {}
        bind_button_outlines(pixels,(web,native),controls,capture)
        self.assertEqual(set(pixels),{(389,230)})
        sides = tuple({'active':rows} for rows in (web,native))
        self.assertEqual(verified_blend(pixels,389,230,1.5,sides,colors),colors[0])
        self.assertIsNone(verified_blend(pixels,389,230,1.5,sides,(colors[0],(199,224,253))))
        native[0]['clips']=[dict(bounds,height=24)]
        pixels.clear()
        bind_button_outlines(pixels,(web,native),controls,capture)
        self.assertFalse(pixels)

    def test_gray_button_keeps_fractional_edges_and_checks_stroke_and_opaque_white(self):
        from demo_differential.shape_blend_witness import bind_button_outlines

        web,native = (hard_shadow_stack(side) for side in ('web','native'))
        box = dict(x=0,y=132,width=113,height=33)
        color = (217,)*3
        for rows in (web,native):
            shadow,fill,border = rows
            shadow.update(bounds=box,offset=[0,2],spread=0,color=(0,)*3,alpha=.02,knockout=rows is web)
            fill.update(bounds=box,radii=(6,)*4 if rows is web else 6)
            border['color'] = (217/255,)*3
            for row in rows:
                row['clips'] = []
        web[-1]['bounds'] = box
        dom_box = dict(box,width=113.328125)
        web[0]['source'].update(actual={'bounds':dom_box},opaque_outline_surface={
            'source':'Chromium LayerTree.snapshotCommandLog','layer_id':'12','command':179,'bounds':dom_box,
            'geometry':dict(width=113,height=33,radius=6,stroke=1,color=list(color),shadow=True)})
        native[-1]['bounds'] = dict(x=1,y=133,width=111,height=31)
        native[0]['source'].update(owner={'index':1},actual={'effect_kind':0},kind=0)
        point = (169,248)
        expected = (250,)*3,(251,)*3
        stroke = (218,)*3,(224,)*3
        planes = [bytearray(b'\xff'*(170*53*3)) for _ in range(2)]
        for plane,rgb in zip(planes,expected,strict=True):
            for at in (3*(49*170+169),3*(50*170+169)):
                plane[at:at+3] = bytes(rgb)
        for plane,rgb in zip(planes,stroke,strict=True):
            at = 3*(45*170+3)
            plane[at:at+3] = bytes(rgb)
        pixels = {}

        def capture(*args, layout_offset=None):
            self.assertEqual(args,(113,33,6,color))
            self.assertIn(layout_offset,(None,(0,0)))
            return planes[1],170,53

        controls = {(113,33,6,True,color):(planes[0],170,53)}
        bind_button_outlines(pixels,(web,native),controls,capture)
        body = (3,243)
        self.assertEqual(set(pixels),{point,body})
        matte = [dict(rows[1],bounds=dict(x=0,y=0,width=1280,height=900),radii=0)
                 for rows in (web,native)]
        sides = [dict(active=[back,rows[0]],coverages=[1,.75])
                 for back,rows in zip(matte,(web,native),strict=True)]
        self.assertEqual(verified_blend(pixels,*point,1.5,sides,expected),expected[0])
        for altered in (((255,)*3,expected[1]),(expected[0],(255,)*3)):
            self.assertIsNone(verified_blend(pixels,*point,1.5,sides,altered))
        matte[0]['color'] = (.9,)*3
        self.assertIsNone(verified_blend(pixels,*point,1.5,sides,expected))
        sides = [dict(active=rows,coverages=[.2,.8,.95]) for rows in (web,native)]
        self.assertEqual(verified_blend(pixels,*body,1.5,sides,stroke),stroke[0])
        for erased in (((255,)*3,stroke[1]),(stroke[0],(255,)*3)):
            self.assertIsNone(verified_blend(pixels,*body,1.5,sides,erased))

        source = web[0]['source']
        source['ancestry'] = [81]
        outline = source['opaque_outline_surface']
        outline['geometry']['layout_offset'] = [0,0]
        size = 113*35
        outline['shared_backdrop'] = dict(node=81,last_command=170,
            sha256=hashlib.sha256(b'\xff'*(4*size)).hexdigest(),rgb='/'*(4*size))
        pixels.clear()
        placed_controls = {(*next(iter(controls)),(0,0)):(planes[0],170,53)}
        bind_button_outlines(pixels,(web,native),placed_controls,capture)
        corner = (169,247)
        self.assertEqual(set(pixels),{point,body,corner})
        matte[0] = dict(matte[0],color=(1.,)*3,source={'backend_node_id':81})
        sides = [dict(active=[back,rows[0]],coverages=[1,.4])
                 for back,rows in zip(matte,(web,native),strict=True)]
        self.assertEqual(verified_blend(pixels,*corner,1.5,sides,expected),expected[0])
        for erased in (((255,)*3,expected[1]),(expected[0],(255,)*3)):
            self.assertIsNone(verified_blend(pixels,*corner,1.5,sides,erased))
        matte[0]['source']['backend_node_id'] = 82
        self.assertIsNone(verified_blend(pixels,*corner,1.5,sides,expected))

    def test_composited_outline_uses_the_observed_layer_and_leading_paint(self):
        from demo_differential.shape_blend_witness import _clear_outline_control_key,_outline_control_key

        geometry = 133,32,6,True
        gray = (217,)*3
        placement = dict(x=0,y=990,width=260,height=1024,leading=[260,32,6])
        key = _outline_control_key(geometry,gray,1.5,placement)
        self.assertNotEqual(key,_outline_control_key(geometry,gray,1.5))
        root_key = _outline_control_key(geometry,gray,1.5,root_surface=True)
        self.assertNotEqual(root_key,_outline_control_key(geometry,gray,1.5))
        self.assertNotEqual(root_key,_outline_control_key(geometry,(64,150,255),1.5,root_surface=True))
        with self.assertRaises(ProtocolError):
            _outline_control_key(geometry,gray,1.5,placement,root_surface=True)
        self.assertNotEqual(key,_outline_control_key(geometry,gray,1.5,dict(placement,leading=[122,32,6])))
        shifted = dict(placement,x=2,width=264,leading_offset=[2,0])
        self.assertNotEqual(_outline_control_key(geometry,gray,1.5,shifted),
                            _outline_control_key(geometry,gray,1.5,dict(shifted,leading_offset=[0,0])))
        for wrong in (dict(placement,x=1),dict(placement,height=1026),dict(placement,leading=[262,32,6]),
                      dict(placement,leading=[260,990,6]),dict(shifted,leading_offset=[6,0]),
                      dict(shifted,leading_offset=[2,970])):
            with self.subTest(wrong=wrong),self.assertRaises(ProtocolError):
                _outline_control_key(geometry,gray,1.5,wrong)
        clear_shape = 340,34,6
        clear = dict(x=2,y=0,width=344,height=122)
        self.assertNotEqual(_clear_outline_control_key(clear_shape,clear),
                            _clear_outline_control_key(clear_shape,dict(clear,width=346)))
        with self.assertRaises(ProtocolError):
            _clear_outline_control_key(clear_shape,dict(clear,width=340))

    def test_isolated_shadow_requires_actual_zero_origin_layer_extent(self):
        web,native=[hard_shadow_stack(side)[:2] for side in ('web','native')]
        for source,side in ((web,'web'),(native,'native')):
            shadow,fill=source
            shadow.update(offset=[0,2],spread=0,knockout=side=='web',groups=[(side,.65)])
            fill.update(bounds=shadow['bounds'],radii=shadow['radii'],groups=shadow['groups'])
        native[1]['color']=(.2,.3,.4)
        web[1]['opacity_surface_extent']=[260,34]
        spec,layers=next(_isolated_opacity_stacks(web,'web',1.5))
        self.assertEqual(layers,web)
        self.assertEqual(spec,next(_isolated_opacity_stacks(native,'native',1.5))[0])
        self.assertEqual(spec[0][:4],(0,0,390,48))
        self.assertEqual(spec[0][13],3)
        split, _ = next(_isolated_opacity_stacks(web,'web',1,True))
        self.assertEqual(split[0][-3:-1],(False,True))
        self.assertEqual(split,next(_isolated_opacity_stacks(native,'native',1,True))[0])
        colors = ((244,250,255),(243,249,255))
        request, x, y = split
        cache = {request: _samples([[0,29,*colors[0],*colors[1]]])}
        pixels = bind_blends((web,native),1,Path.cwd(),Path('out/bin/mock'),cache,
                             split_coverage=True,isolated_opacity=True)
        sides = tuple({'active': rows[:1]} for rows in (web,native))
        self.assertEqual(verified_blend(pixels,x,y+29,1,sides,colors),colors[0])
        self.assertIsNone(verified_blend(pixels,x,y+29,1,sides,(colors[0],(243,250,255))))
        shadow, fill = web
        shadow['radii'] = fill['radii'] = 4.25
        self.assertFalse(list(_isolated_opacity_stacks(web,'web',1.5)))
        shadow['radii'] = fill['radii'] = 6
        web[1]['opacity_surface_extent']=[260,33]
        self.assertFalse(list(_isolated_opacity_stacks(web,'web',1.5)))
        web[1]['opacity_surface_extent']=None
        self.assertFalse(list(_isolated_opacity_stacks(web,'web',1.5)))

    def test_isolated_solid_reconstruction_requires_the_same_observed_fill(self):
        web, native = (hard_shadow_stack(side)[:2] for side in ('web', 'native'))
        for rows, side in ((web, 'web'), (native, 'native')):
            shadow, fill = rows
            shadow.update(offset=[0, 2], spread=0, knockout=side == 'web', groups=[(side, .65)])
            fill.update(bounds=shadow['bounds'], radii=shadow['radii'], groups=shadow['groups'],
                        color=(64/255, 150/255, 1))
        web[1]['opacity_surface_extent'] = [260, 34]
        (shadow_only, x, y), (complete, _, _) = [spec for spec, _ in _isolated_opacity_stacks(web, 'web', 1, True)]
        self.assertEqual(complete[11], (64, 150, 255))
        self.assertEqual(complete[18:], (1, False, True))
        self.assertEqual(complete, list(_isolated_opacity_stacks(native, 'native', 1, True))[-1][0][0])
        colors = ((181, 214, 255), (180, 213, 255))
        cache = {spec: _samples([[2, 27, *colors[0], *colors[1]]]) for spec in (shadow_only, complete)}
        sides = tuple({'active': rows} for rows in (web, native))
        bound = bind_blends((web, native), 1, Path.cwd(), Path('out/bin/mock'), cache,
                            split_coverage=True, isolated_opacity=True)
        self.assertEqual(len(bound[x + 2, y + 27]), 1)
        self.assertEqual(verified_blend(bound, x + 2, y + 27, 1, sides, colors), colors[0])
        self.assertIsNone(verified_blend(bound, x + 2, y + 27, 1, sides, (colors[0], (181, 213, 255))))
        native[1]['color'] = (63/255, 150/255, 1)
        fallback = bind_blends((web, native), 1, Path.cwd(), Path('out/bin/mock'), {shadow_only: {}},
                               split_coverage=True, isolated_opacity=True)
        self.assertFalse(fallback)

    def test_fractional_clipped_opacity_body_replaces_only_the_web_prediction(self):
        web,native = (hard_shadow_stack(side)[:2] for side in ('web','native'))
        for rows,side in ((web,'web'),(native,'native')):
            shadow,fill = rows
            shadow.update(color=(5/255,145/255,1),offset=[0,2],spread=0,knockout=side=='web',groups=[(side,.65)])
            fill.update(bounds=shadow['bounds'],radii=shadow['radii'],groups=shadow['groups'],color=(64/255,150/255,1))
        web[1]['opacity_surface_extent'] = [260,34]
        source = bytearray(390*51*4)
        at = 4*42*390
        source[at:at+4] = bytes([44,149,255,58])
        body = dict(source='Chromium LayerTree.replaySnapshot',last_command=12,width=390,height=51,radius=6,
                    rgba=base64.b64encode(source).decode('ascii'))
        web[1]['source']['opacity_surface'] = dict(clipped_body=body)
        keys = [key for key,layers in _isolated_opacity_stacks(web,'web',1.5,d3d12_rounded_rgb8=True)]
        (spec,x,y) = keys[-1]
        cache = {key[0]:_samples([[0,42,223,239,255,223,238,255]]) for key in keys}
        pixels = bind_blends((web,native),1.5,Path.cwd(),Path('out/bin/mock'),cache,
                             isolated_opacity=True,fractional_outline=True)
        sides = tuple({'active':rows} for rows in (web,native))
        self.assertEqual(verified_blend(pixels,x,y+42,1.5,sides,((224,240,255),(223,238,255))),(224,240,255))
        self.assertIsNone(verified_blend(pixels,x,y+42,1.5,sides,((223,239,255),(223,238,255))))
        self.assertEqual(cache[spec][(0,42)][0],(223,239,255))
        # The reconstructed Web and native codes sometimes agree. A fresh
        # replay of the clipped Web fill can independently separate that pair.
        sample=[[0,42,223,238,255,223,238,255]]
        with self.assertRaises(ProtocolError):
            _samples(sample)
        cache[spec]=_samples(sample,allow_equal=True)
        pixels=bind_blends((web,native),1.5,Path.cwd(),Path('out/bin/mock'),cache,
                           isolated_opacity=True,fractional_outline=True)
        expected=((224,240,255),(223,238,255))
        self.assertEqual(verified_blend(pixels,x,y+42,1.5,sides,expected),expected[0])
        self.assertIsNone(verified_blend(pixels,x,y+42,1.5,sides,(expected[0],(223,239,255))))
        del web[1]['source']['opacity_surface']
        unobserved=bind_blends((web,native),1.5,Path.cwd(),Path('out/bin/mock'),cache,
                               isolated_opacity=True,fractional_outline=True)
        self.assertIsNone(verified_blend(unobserved,x,y+42,1.5,sides,expected))
        web[1]['source']['opacity_surface']=dict(clipped_body=body)
        body['height'] -= 1
        with self.assertRaises(ProtocolError):
            bind_blends((web,native),1.5,Path.cwd(),Path('out/bin/mock'),cache,
                        isolated_opacity=True,fractional_outline=True)

    def test_combined_opacity_group_requires_the_observed_coverage_and_opacity_domain(self):
        web, native = (hard_shadow_stack(side)[:2] for side in ('web', 'native'))
        for rows, side in ((web, 'web'), (native, 'native')):
            shadow, fill = rows
            shadow.update(offset=[0, 2], spread=0, knockout=side == 'web', groups=[(side, .65)])
            fill.update(bounds=shadow['bounds'], radii=shadow['radii'], groups=shadow['groups'],
                        color=(64/255, 150/255, 1))
        web[1]['opacity_surface_extent'] = [260, 34]
        self.assertEqual(len(list(_isolated_opacity_stacks(web, 'web', 1.5))), 1)
        full = list(_isolated_opacity_stacks(web, 'web', 1.5, d3d12_rounded_rgb8=True))[-1][0][0]
        self.assertEqual(full[2:7], (390, 48, 9, 0, 1.5))
        self.assertEqual(full[15:17], (False, False))
        self.assertEqual(full[18:], (1, False, True))
        self.assertEqual(full, list(_isolated_opacity_stacks(native, 'native', 1.5, d3d12_rounded_rgb8=True))[-1][0][0])
        web[0]['groups'] = web[1]['groups'] = [('web', .75)]
        self.assertEqual(len(list(_isolated_opacity_stacks(web, 'web', 1.5, d3d12_rounded_rgb8=True))), 1)

    def test_focus_blend_requires_the_observed_order_on_each_side(self):
        def focused(side):
            shadow, fill, line = hard_shadow_stack(side)
            shadow.update(offset=[0, 2], spread=0, color=(5/255, 145/255, 1.), knockout=side == 'web')
            fill.update(bounds=shadow['bounds'], radii=shadow['radii'], color=(22/255, 119/255, 1.))
            line.update(kind='outline', bounds=shadow['bounds'], radii=shadow['radii'], width=3, offset_width=1,
                        color=(145/255, 202/255, 1.))
            return (shadow, fill, line) if side == 'web' else (shadow, line, fill)

        web, native = (focused(side) for side in ('web', 'native'))
        spec, dx, dy = list(_stacks(web, 'web', 1.5))[-1][0]
        self.assertEqual(list(_stacks(native, 'native', 1.5))[-1][0], (spec, dx, dy))
        observed = ((235, 245, 255), (236, 246, 255))
        pair_spec = next(_stacks(web, 'web', 1.5))[0][0]
        cache = {spec: _samples([[0-dx, 198-dy, *observed[0], *observed[1]]]), pair_spec: {}}
        pixels = bind_blends((web, native), 1.5, Path.cwd(), Path('out/bin/mock'), cache)
        self.assertEqual(verified_blend(pixels, 0, 198, 1.5, ({'active':web},{'active':native}), observed), observed[0])
        self.assertIsNone(verified_blend(pixels, 0, 198, 1.5, ({'active':web},{'active':native[::-1]}), observed))

        (split_spec, dx, dy), _ = list(_stacks(web, 'web', 1, True))[-1]
        self.assertEqual(list(_stacks(native, 'native', 1, True))[-1][0], (split_spec, dx, dy))
        self.assertEqual(split_spec[-2:], (True, True))
        self.assertEqual(list(_stacks(native, 'native', 1.5, True))[-1][0][0][-2:], (False, False))
        observed = ((158, 209, 255), (157, 208, 255))
        ((fill_spec, fx, fy), _) = next(_stacks(web, 'web', 1, True))
        cache = {fill_spec: _samples([[1-fx, 164-fy, *observed[0], *observed[1]]]),
                 split_spec: _samples([[1-dx, 164-dy, *observed[0], *observed[1]]])}
        pixels = bind_blends((web, native), 1, Path.cwd(), Path('out/bin/mock'), cache, split_coverage=True)
        self.assertEqual(verified_blend(pixels, 1, 164, 1, ({'active':web},{'active':native}), observed), observed[0])
        self.assertEqual(verified_blend(pixels, 1, 164, 1, ({'active':web[:2]},{'active':native[::2]}), observed),
                         observed[0])
        self.assertIsNone(verified_blend(pixels, 1, 164, 1, ({'active':web},{'active':native}),
                                         (observed[0], (158, 208, 255))))

    def test_integer_blend_requires_complete_opaque_white_backing(self):
        web, native = (hard_shadow_stack(side) for side in ('web','native'))
        web_groups = [('popup',1)]
        for row in web:
            row['groups'] = web_groups
        observed = ((226,)*3,(228,)*3)
        pixel = (4,43)
        pixels = {pixel: [((web,native),observed)]}
        backing = dict(kind='fill',color=(1,)*3,alpha=1,opacity=1,groups=web_groups,clips=[],
                       bounds=dict(x=0,y=0,width=340,height=76),radii=(8,)*4)
        sides = [dict(active=[backing,*web],coverages=[1]*4),dict(active=native)]
        self.assertEqual(verified_blend(pixels,*pixel,1,sides,observed),observed[0])
        for other in (dict(backing,color=(.99,)*3),dict(backing,alpha=.99),
                      dict(backing,clips=[dict(x=4.25,y=0,width=9,height=76)]),
                      dict(backing,groups=[]),dict(backing,bounds=dict(x=0,y=42,width=340,height=32))):
            mismatch = dict(sides[0],active=[other,*web])
            self.assertIsNone(verified_blend(pixels,*pixel,1,(mismatch,sides[1]),observed))
        self.assertIsNone(verified_blend(pixels,*pixel,1,sides,((255,)*3,observed[1])))
        self.assertIsNone(verified_blend(pixels,*pixel,1,sides,(observed[0],(255,)*3)))

    def test_llvmpipe_integer_shadow_stroke_has_separate_encoding(self):
        web, native = (hard_shadow_stack(side) for side in ('web', 'native'))
        expected, _ = next(_stacks(web, 'web', 1, True))
        actual, _ = next(_stacks(native, 'native', 1, True))
        self.assertEqual(actual, expected)
        self.assertEqual(actual[0][-2:], (True, False))
        self.assertEqual(next(_stacks(native, 'native', 1, False))[0][0][-2:], (False, False))
        self.assertEqual(next(_stacks(native, 'native', 1.5, True))[0][0][-2:], (False, False))

    def test_translated_integer_stroke_requires_outer_fill_and_exact_offset(self):
        web, native = (hard_shadow_stack(side) for side in ('web', 'native'))
        for side, (shadow, fill, _) in enumerate((web, native)):
            shadow.update(offset=[0, 2], spread=0, knockout=side == 0)
            fill.update(bounds=shadow['bounds'], radii=shadow['radii'])
        (spec, dx, dy), layers = next(_stacks(web, 'web', 1, True))
        self.assertEqual(layers, web)
        self.assertEqual(next(_stacks(native, 'native', 1, True)), ((spec, dx, dy), native))
        self.assertEqual(spec[-5:], (0, 2, 0, True, False))
        for dpr, split in ((1, False), (1.5, True)):
            self.assertFalse(any(len(rows) == 3 for _, rows in _stacks(web, 'web', dpr, split)))
        colors = ((233,)*3, (236,)*3)
        cache = {spec: _samples([[259-dx, 161-dy, *colors[0], *colors[1]]])}
        pixels = bind_blends((web, native), 1, Path.cwd(), Path('out/bin/mock'), cache, split_coverage=True)
        sides = tuple({'active': rows} for rows in (web, native))
        self.assertEqual(verified_blend(pixels, 259, 161, 1, sides, colors), colors[0])
        self.assertIsNone(verified_blend(pixels, 259, 161, 1, sides, (colors[0], (235,)*3)))
        native[0]['offset'] = [0, 3]
        self.assertFalse(bind_blends((web, native), 1, Path.cwd(), Path('out/bin/mock'), cache,
                                    split_coverage=True))

    def test_split_fill_is_only_admitted_on_proven_integer_llvmpipe_path(self):
        def source(side, left=268):
            shadow, fill, _ = hard_shadow_stack(side)
            bounds = dict(x=left, y=0, width=260, height=24)
            shadow.update(bounds=bounds, radii=4, offset=[0, 2], spread=0, knockout=side == 'web')
            fill.update(bounds=bounds, radii=4, color=(22/255, 119/255, 1))
            return shadow, fill

        web, native = source('web'), source('native')
        actual = next(_stacks(web, 'web', 1, True))[0]
        self.assertEqual(actual, next(_stacks(native, 'native', 1, True))[0])
        self.assertEqual(actual[0][-2:], (False, True))
        self.assertEqual(next(_stacks(native, 'native', 1, False))[0][0][-2:], (False, False))
        self.assertEqual(next(_stacks(native, 'native', 1.5, True))[0][0][-2:], (False, False))
        self.assertEqual(next(_stacks(source('native', 268.25), 'native', 1, True))[0][0][-2:], (False, False))

    def test_integer_opaque_stroke_requires_exact_box_and_both_encoded_colors(self):
        web, native = (hard_shadow_stack(side)[1:] for side in ('web', 'native'))
        for rows in (web, native):
            rows[1]['color'] = (217/255,)*3
        spec, dx, dy = next(_stacks(web, 'web', 1))[0]
        self.assertEqual(next(_stacks(native, 'native', 1))[0], (spec, dx, dy))
        colors = ((241,)*3, (242,)*3)
        cache = {spec: _samples([[3-dx, 132-dy, *colors[0], *colors[1]]])}
        pixels = bind_blends((web, native), 1, Path.cwd(), Path('out/bin/mock'), cache)
        sides = tuple({'active': rows} for rows in (web, native))
        self.assertEqual(verified_blend(pixels, 3, 132, 1, sides, colors), colors[0])
        self.assertIsNone(verified_blend(pixels, 3, 132, 1, sides, (colors[0], (243,)*3)))
        self.assertFalse(list(_stacks(web, 'web', 1.5)))
        native[0]['bounds'] = dict(native[0]['bounds'], x=.75)
        self.assertFalse(bind_blends((web, native), 1, Path.cwd(), Path('out/bin/mock'), cache))

    def test_translated_hard_shadow_requires_same_offset_and_opaque_colored_fill(self):
        def translated(side):
            shadow, fill, _ = hard_shadow_stack(side)
            shadow.update(offset=[0, 2], spread=0, color=(5/255, 145/255, 1.), knockout=side == 'web')
            fill.update(bounds=shadow['bounds'], radii=shadow['radii'], color=(22/255, 119/255, 1.))
            return shadow, fill

        web, native = translated('web'), translated('native')
        spec, dx, dy = next(_stacks(web, 'web', 1.5))[0]
        self.assertEqual(next(_stacks(native, 'native', 1.5))[0], (spec, dx, dy))
        colors = ((79, 153, 255), (80, 154, 255))
        cache = {spec: _samples([[0-dx, 229-dy, *colors[0], *colors[1]]])}
        pixels = bind_blends((web, native), 1.5, Path.cwd(), Path('out/bin/mock'), cache)
        sides = tuple({'active': rows} for rows in (web, native))
        self.assertEqual(verified_blend(pixels, 0, 229, 1.5, sides, colors), colors[0])
        self.assertIsNone(verified_blend(pixels, 0, 229, 1.5, sides, (colors[0], (79, 154, 255))))

        native[0]['offset'] = [0, 1]
        self.assertFalse(bind_blends((web, native), 1.5, Path.cwd(), Path('out/bin/mock'), cache))
        native = translated('native')
        native[1]['alpha'] = .9
        self.assertFalse(bind_blends((web, native), 1.5, Path.cwd(), Path('out/bin/mock'), cache))

    def test_only_exact_paired_readback_can_use_the_shared_encoding(self):
        web = hard_shadow_stack('web')
        native = hard_shadow_stack('native')
        (spec, dx, dy), _ = next(_stacks(web, 'web', 1.5))
        self.assertEqual(next(_stacks(native, 'native', 1.5))[0], (spec, dx, dy))
        colors = ((254, 236, 191), (254, 237, 192))
        cache = {spec: _samples([[5-dx, 198-dy, *colors[0], *colors[1]]])}
        pixels = bind_blends((web, native), 1.5, Path.cwd(), Path('out/bin/mock'), cache)
        sides = ({'active': web}, {'active': native[::2]})
        self.assertEqual(verified_blend(pixels, 5, 198, 1.5, sides, colors), colors[0])
        for wrong in (((255, 236, 191), colors[1]), (colors[0], (254, 237, 193)), (colors[0], colors[0])):
            self.assertIsNone(verified_blend(pixels, 5, 198, 1.5, sides, wrong))
        other = dict(native[0], kind='glyph')
        self.assertIsNone(verified_blend(pixels, 5, 198, 1.5, (sides[0], {'active': [other]}), colors))
        native[1]['clips'] = [dict(x=4, y=132, width=255, height=32)]
        self.assertIsNone(verified_blend(pixels, 5, 198, 1.5, sides, colors))

    def test_moved_or_translucent_sources_have_no_shared_encoding(self):
        web = hard_shadow_stack('web')
        native = hard_shadow_stack('native')
        native[1]['bounds'] = dict(native[1]['bounds'], y=133)
        self.assertFalse(bind_blends((web, native), 1.5, Path.cwd(), Path('out/bin/mock'), {}))
        native = hard_shadow_stack('native')
        native[0]['groups'] = [('faded', .65)]
        self.assertFalse(bind_blends((web, native), 1.5, Path.cwd(), Path('out/bin/mock'), {}))
        with self.assertRaises(ProtocolError):
            _samples([[3, 4, 0, 0, 0, 0, 0, 0]])


class RoundedWitnessEntryTests(unittest.TestCase):
    def test_pinned_comparison_initializes_witnesses_at_the_repository_root(self):
        manifest = dict(environment=dict(native_capture=dict(shape_rasterizer='skia-rounded-coverage')),
                        tools=dict(control_binary='out/bin/control'))
        case = dict(identity='test', profile={}, fixture={})
        native = dict(hello=dict(provenance=dict(binary_sha256='test')))
        profile = dict(scope=dict(cases=[]))
        proof = SimpleNamespace(manifest=lambda: manifest)
        with (patch.object(comparison, 'binding', return_value={}),
              patch.object(comparison, 'profile_thresholds', return_value={}),
              patch.object(comparison, '_glyph_priors_for_run', return_value={}),
              self.assertRaisesRegex(RunError, 'outside the finite independent pilot scope')):
            comparison.compare(case, native, {}, {}, profile, None, profile_proof=proof)

    def test_profile_hash_reads_both_rounded_witness_modules(self):
        current = comparison.algorithm_hash()
        read = Path.read_bytes
        for name in ('shape_witness.py', 'shape_blend_witness.py'):
            with patch.object(Path, 'read_bytes', lambda path: read(path) + (b'x' if path.name == name else b'')):
                self.assertNotEqual(comparison.algorithm_hash(), current)


if __name__ == '__main__':
    unittest.main()
