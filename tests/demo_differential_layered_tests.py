"""Synthetic CPU stratum controls; these are not GPU calibration evidence."""
from copy import deepcopy
import base64
import hashlib
import math
import struct
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from demo_differential.comparison import (_layered_context,_actual_material,css_shadows,_composite_point,
                                          _layer_coverage,_native_paint_inventory,_paint_bins,_layered_pixels,_contains,_inset,
                                          _support,_glyph_witness_gate,
                                          _joint_paint_output_basis,_paint_coordinates,_palette_basis,_bounded_paint_basis,
                                          _web_paint_inventory,_hard_shadow_box_domain,_paint_endpoints,_status_input_caret,
                                          _web_glyph_source,_web_glyph_support,_web_shaped_layers,_witnessed_glyph_rounding,
                                          _tinted_raster_ink_codes,_shadow_tail,_text_advance_error,
                                          _matches_soft_shadow_rgb,_empty_select_compositor_caret,_rtl_editor_caret,_hard_paint_gates,
                                          _clip_intersection,_is_window_paint,_tiled_target_clips,_glyph_in_sampled_region,
                                          _glyph_fully_occluded,_sampled_glyph_ink_occluded,
                                          _witnessed_black_glyph_over_tint,_opaque_fill_encoding,_flat_opacity_fill,
                                          _opacity_fill_under_svg_guard,_white_ink_opacity_rgb8,_glyph_witness_endpoints,
                                          _possibly_solid_glyph_ink,_opaque_backdrop_glyph_codes,_observed_opaque_border_core,
                                          _encoded_plain_tint_edge,_quarter_opacity_black_ink,_encoded_d3d12_opacity_ink)
from demo_differential.calibration import CAPS
from demo_differential.adapters import RunError
from demo_differential.color_metrics import in_contribution_domain
from demo_differential.glyph_witness import (GlyphWitness,mask_identity,encoded_coverage,browser_placements,
                                               browser_shaped_clusters,scenario_masks)
from demo_differential.protocol import ProtocolError,_plain_json
from demo_differential.shape_witness import ShapeWitnesses


def box(x=10,y=10,width=40,height=30):
    return dict(x=x,y=y,width=width,height=height)


def opacity_palettes_fixture():
    opacity = struct.unpack('<f',struct.pack('<f',.65))[0]
    codes = [(min(255,round(code*opacity)+89),)*3 for code in range(256)]
    codes[247] = (249,)*3
    return {struct.pack('<f',opacity): tuple(codes)}


def synthetic():
    target=dict(identity='control',bounds=box(),text=[],icons=[],tokens={
        'backgroundColor':'rgb(255, 255, 255)','borderColor':'rgb(0, 0, 0)',
        'borderWidth':'1px','borderRadius':'0px','boxShadow':'none'})
    web={'targets':[dict(identity='sample',bounds=box(),tokens={},text=[],icons=[]),target]}
    native=deepcopy(web)
    native['targets'][1]['tokens']['paint']=dict(source='published-retained-input-fragment',status='published',branch_active=True,
        owner=dict(index=0,generation=1),layers=[dict(role=role,exists=True,hidden=False,clipped=False,
        in_fragment=True,primitive=dict(index=index,generation=1),actual=dict(paint_present=False,translation=[0,0],
        color=color,opacity=1,kind=0,offset=[0,0],blur=0,spread=0,bounds=box(),radius=0))
        for index,(role,color) in enumerate((('background',[1,1,1,1]),('border',[0,0,0,1])))])
    for side in (native,web):
        side.update(nonce='run',step='synthetic',captures=[dict(nonce='capture',scene_revision=1,sha256='capture-hash')])
        side['resources']={}
    raw=dict(run_nonce='run',nonce='capture',checkpoint='synthetic',scene_revision=1,readback_id=1,fence_id=2,renderer_owner=3,device_epoch=4)
    native['resources']['readback']=raw
    commands=[dict(ordinal=i,kind=0,first=i,count=1,atlas_page=4294967295) for i in range(2)]
    layers=[]
    for i,(bounds,color) in enumerate(((box(),[0,0,0,1]),(box(11,11,38,28),[1,1,1,1]))):
        layers.append(dict(source_material_id='quad:'+str(i),owner=dict(index=0,generation=1),
            fragment=dict(index=0,generation=1),publication_revision=1,in_fragment=True,in_submitted_scene=True,
            packed_index=i,kind=0,atlas_page=4294967295,submitted_membership=[dict(command=i,instance=0)],
            actual=dict(bounds=bounds,color=color,opacity=1,translation=[0,0],radius=0),role='fill'))
    native['resources']['paint_stack']=dict(status='published',source='actual-submitter-visible',scene_revision=1,
        capture_binding=raw,commands=commands,layers=layers,glyph_inventory=[],composition_requests=[],snapshot_digest='native')
    style={'background-color':'rgb(255, 255, 255)',**{'border-'+e+'-width':'1px' for e in ('top','right','bottom','left')},
        **{'border-'+e+'-style':'solid' for e in ('top','right','bottom','left')},
        **{'border-'+e+'-color':'rgb(0, 0, 0)' for e in ('top','right','bottom','left')}}
    web['resources']['paint_stack']=dict(status='published',scene_revision=1,snapshot_digest='web',
        capture_binding=dict(run_nonce='run',capture_nonce='capture',checkpoint='synthetic',scene_revision=1,capture_sha256='capture-hash'),
        layers=[dict(source_material_id='node:1',backend_node_id=1,node_type=1,node_name='INPUT',style=style,actual=dict(bounds=box(),clips=[]),
                     paint_order=1,layout_ordinal=0,composition_group_path=[],bounds=box())])
    case=dict(identity='antd665.input.controlled-edit.v1',native=dict(sample_id='sample'),
              fixture=dict(viewport=dict(dpr=1)))
    declaration=dict(step='synthetic',targets=['sample','control'],rois=[dict(kind='sample-context',guard_px=2)])
    border={(x,y) for x in range(10,50) for y in (10,39)}|{(x,y) for y in range(10,40) for x in (10,49)}
    def pixels(ink):
        return b''.join(bytes((0,0,0,255) if (x,y) in ink else (255,255,255,255)) for y in range(60) for x in range(80))
    images=[(pixels(border),(80,60)),(pixels(border),(80,60))]
    origins=(box(),box())
    return case,declaration,native,web,images,dict(CAPS),origins


class LayeredTests(unittest.TestCase):
    def test_paired_text_color_core_uses_solid_coverage_not_composited_brightness(self):
        web_mask = (GlyphWitness(0, 0, 3, 1, bytes((250, 255, 249))), 3, 7)
        native_mask = (GlyphWitness(0, 0, 3, 1, bytes((250, 255, 255))), 3, 7)
        web = dict(web_glyph_mask=web_mask)
        native = dict(native_glyph_mask=native_mask)
        sides = [dict(variable=[0], active=[row]) for row in (web, native)]
        self.assertFalse(_possibly_solid_glyph_ink(sides, 3, 7))
        self.assertTrue(_possibly_solid_glyph_ink(sides, 4, 7))
        self.assertFalse(_possibly_solid_glyph_ink(sides, 5, 7))
        web['web_glyph_alternates'] = [(GlyphWitness(0, 0, 1, 1, bytes((255,))), 5, 7)]
        self.assertTrue(_possibly_solid_glyph_ink(sides, 5, 7))
        del native['native_glyph_mask']
        self.assertTrue(_possibly_solid_glyph_ink(sides, 3, 7))

    def test_glyph_witness_tracks_a_fixed_overlay_and_rejects_an_unknown_foreground(self):
        fill = dict(kind='fill', groups=[], color=(1, 1, 1), alpha=1, opacity=1)
        glyph = dict(kind='glyph', groups=[], color=(0, 0, 0), alpha=.22, opacity=1)
        caret = dict(glyph, kind='caret')
        lower, upper = _glyph_witness_endpoints([fill, glyph, caret], [1., 1., 1.], [1], 1)
        for channel in lower:
            self.assertAlmostEqual(channel, .78)
        for channel in upper:
            self.assertAlmostEqual(channel, .78 * .78)
        self.assertIsNone(_glyph_witness_endpoints([fill, glyph, caret], [1., 1., 1.], [1, 2], 1))
        self.assertEqual(_glyph_witness_endpoints([fill, glyph], [1., 1.], [1], 1), ((1., 1., 1.), None))

    def test_grouped_glyph_witness_uses_group_opacity_over_external_backing(self):
        fill = dict(kind='fill', groups=[], color=(1, 1, 1), alpha=1, opacity=1)
        glyph = dict(kind='glyph', groups=[('preview', .25)], color=(0, 0, 0), alpha=.88, opacity=1)
        lower, upper = _glyph_witness_endpoints([fill, glyph], [1., 1.], [1], 1)
        self.assertEqual(lower, (1., 1., 1.))
        for channel in upper:
            self.assertAlmostEqual(channel, .78)
        glyph['groups'].insert(0, ('outer', .5))
        _, upper = _glyph_witness_endpoints([fill, glyph], [1., 1.], [1], 1)
        for channel in upper:
            self.assertAlmostEqual(channel, .89)

    def test_opaque_later_fill_can_hide_all_glyph_ink_but_not_its_exposed_edge(self):
        glyph = dict(bounds=box(24,11,16,17),clips=[],groups=[])
        popup = dict(kind='fill',bounds=box(0,10,80,40),radii=8,clips=[],groups=[],alpha=1,opacity=1)
        self.assertTrue(_glyph_fully_occluded(glyph,[popup],1))
        self.assertFalse(_glyph_fully_occluded(glyph,[],1))
        self.assertFalse(_glyph_fully_occluded(glyph,[dict(popup,opacity=.95)],1))
        self.assertFalse(_glyph_fully_occluded(glyph,[dict(popup,clips=[box(0,12,80,30)])],1))
        self.assertFalse(_glyph_fully_occluded(dict(glyph,bounds=box(1,11,16,17)),[popup],1))
        self.assertTrue(_glyph_fully_occluded(dict(glyph,clips=[box(24,12,16,16)]),
                                             [dict(popup,clips=[box(0,12,80,30)])],1))

    def test_stationary_white_svg_encodes_both_blends_at_actual_mask_coverage(self):
        encoding = ((22, 119, 255), struct.pack('<f', .65))
        support = (GlyphWitness(0, 0, 2, 1, bytes((21, 0))), 3, 7)
        web_group = ('web', .65)
        native_group = ('native', struct.unpack('<f', encoding[1])[0])
        web_fill = dict(groups=[web_group], opacity_fill_encoding=(encoding, (104, 167, 255)))
        native_fill = dict(groups=[native_group], opacity_fill_encoding=(encoding, (103, 166, 255)),
                           kind='fill',color=(22/255,119/255,1),alpha=1,opacity=1)
        path = dict(color=(1, 1, 1), alpha=1, opacity=1, formal_svg=True, web_svg_support=support,
                    groups=[web_group, ('layer', 1)])
        glyph = dict(color=(1, 1, 1), alpha=1, opacity=1, native_glyph_mask=support, groups=[native_group])
        sides = [dict(active=[fill, ink], variable=[1], coverages=[1., 1.])
                 for fill, ink in ((web_fill, path), (native_fill, glyph))]
        self.assertEqual(_white_ink_opacity_rgb8(sides, 3, 7), ((116, 174, 255), (116, 173, 255)))
        self.assertIsNone(_white_ink_opacity_rgb8(sides, 3, 7, 'directwrite-3x1',
                                                opacity_palettes=opacity_palettes_fixture()))
        path['verified_svg_paint_viewport'] = True
        self.assertEqual(_white_ink_opacity_rgb8(sides, 3, 7, 'directwrite-3x1',
                                               opacity_palettes=opacity_palettes_fixture()),
                         ((116, 174, 255), (116, 173, 255)))
        self.assertIsNone(_white_ink_opacity_rgb8(sides, 4, 7))
        glyph['groups'] = [('other-group', native_group[1])]
        self.assertIsNone(_white_ink_opacity_rgb8(sides, 3, 7))
        glyph['groups'] = [native_group]
        glyph['native_glyph_mask'] = (support[0], 4, 7)
        self.assertIsNone(_white_ink_opacity_rgb8(sides, 3, 7))
        text_support = (GlyphWitness(0, 0, 1, 1, bytes((251,))), 3, 7)
        path.update(formal_svg=False, web_glyph_mask=text_support,
                    outline_source={'actual_font_sha256': 'face', 'content': '加'})
        glyph.update(native_glyph_mask=text_support,
                     glyph_source=({'content': '加载'}, {'byte_begin': 0, 'byte_end': 3,
                                   'atlas_source': {'font': {'sha256': 'face'}}}))
        rasterizer = 'fontations-skia-a8'
        self.assertEqual(_white_ink_opacity_rgb8(sides, 3, 7, rasterizer), ((253, 254, 255), (253, 253, 255)))
        self.assertIsNone(_white_ink_opacity_rgb8(sides, 3, 7))
        path['outline_source']['actual_font_sha256'] = 'different-face'
        self.assertIsNone(_white_ink_opacity_rgb8(sides, 3, 7, rasterizer))

    def test_quarter_opacity_black_glyph_uses_the_same_positioned_mask(self):
        support = (GlyphWitness(0,0,2,1,bytes((176,0))),3,7)
        white = dict(kind='fill',color=(1,)*3,alpha=1,opacity=1,radii=0,clips=[],groups=[],bounds=box(0,0,10,10))
        ink = dict(kind='glyph',color=(0,)*3,alpha=.88,opacity=1)
        web = dict(ink,web_glyph_mask=support,outline_source=dict(actual_font_sha256='face',content='桌'),
                   groups=[('web',.25)])
        native = dict(ink,native_glyph_mask=support,groups=[('native',.25)],
                      source={'actual': {'coverage_transfer': 2}},
                      glyph_source=(dict(content='桌面'),dict(byte_begin=0,byte_end=3,
                                                           atlas_source=dict(font=dict(sha256='face')))))
        sides = [dict(active=[white,glyph],coverages=[1,1],variable=[1]) for glyph in (web,native)]
        self.assertEqual(_quarter_opacity_black_ink(sides,3,7),((218,)*3,(217,)*3))
        native['source']['actual']['coverage_transfer'] = 0
        self.assertIsNone(_quarter_opacity_black_ink(sides,3,7))
        native['source']['actual']['coverage_transfer'] = 2
        self.assertIsNone(_quarter_opacity_black_ink(sides,4,7))
        native['groups'] = [('native',.5)]
        self.assertIsNone(_quarter_opacity_black_ink(sides,3,7))
        native['groups'] = [('native',.25)]
        white['clips'] = [box(0,0,3.5,10)]
        self.assertIsNone(_quarter_opacity_black_ink(sides,3,7))
        white['clips'].clear()
        web['outline_source']['actual_font_sha256'] = 'different-face'
        self.assertIsNone(_quarter_opacity_black_ink(sides,3,7))

    def test_quarter_opacity_caret_blends_above_the_same_positioned_glyph(self):
        point = (3,7)
        mask = (GlyphWitness(0,0,1,1,bytes([64])),*point)
        white = dict(kind='fill',color=(1,)*3,alpha=1,opacity=1,radii=0,clips=[],groups=[],bounds=box(0,0,10,10))
        ink = dict(kind='glyph',color=(0,)*3,alpha=.88,opacity=1,clips=[])
        web = dict(ink,web_glyph_mask=mask,outline_source=dict(actual_font_sha256='face',content='桌'),
                   groups=[('web',.25)])
        native = dict(ink,native_glyph_mask=mask,groups=[('native',.25)],source=dict(actual=dict(coverage_transfer=2)),
                      glyph_source=(dict(content='桌'),dict(byte_begin=0,byte_end=3,
                                                          atlas_source=dict(font=dict(sha256='face')))))
        carets = [dict(ink,kind='caret',bounds=box(3,7,1,1),groups=glyph['groups'],
                       caret_paint_bounds=True,alpha=alpha)
                  for glyph,alpha in ((web,224/255),(native,.88))]
        sides = [dict(active=[white,glyph,caret],coverages=[1,.25,1],variable=[1])
                 for glyph,caret in zip((web,native),carets,strict=True)]
        expected = ((198,)*3,(197,)*3)
        self.assertEqual(_quarter_opacity_black_ink(sides,*point),expected)
        carets[1]['groups'] = [('different-owner',.25)]
        self.assertIsNone(_quarter_opacity_black_ink(sides,*point))
        carets[1].update(groups=native['groups'],bounds=box(3.5,7,1,1))
        self.assertIsNone(_quarter_opacity_black_ink(sides,*point))

    def test_directwrite_white_ink_replays_the_admitted_d3d12_opacity_group(self):
        material = ((64,150,255),struct.pack('<f',.65))
        web_group = [('web',.65)]
        native_group = [('native',struct.unpack('<f',material[1])[0])]
        source = dict(kind='fill',color=(64/255,150/255,1.),alpha=1,opacity=1)
        web_fill = dict(source,groups=web_group,opacity_fill_encoding=(material,(131,186,255)))
        native_fill = dict(source,groups=native_group)
        mask = (GlyphWitness(0,0,1,1,b'\x03'),3,7)
        ink = dict(color=(1,1,1),alpha=1,opacity=1)
        web = dict(ink,groups=web_group,web_glyph_mask=mask,
                   outline_source={'actual_font_sha256':'face','content':'加'})
        native = dict(ink,groups=native_group,native_glyph_mask=mask,
                      glyph_source=({'content':'加'}, {'byte_begin':0,'byte_end':3,
                          'atlas_source':{'font':{'sha256':'face'}}}))
        sides = [dict(active=[fill,row],variable=[1],coverages=[1,1])
                 for fill,row in ((web_fill,web),(native_fill,native))]
        palette = opacity_palettes_fixture()
        self.assertIsNone(_white_ink_opacity_rgb8(sides,3,7,'directwrite-3x1'))
        self.assertEqual(_white_ink_opacity_rgb8(sides,3,7,'directwrite-3x1',opacity_palettes=palette),
                         ((145,194,255),(144,194,255)))
        bright_mask = (GlyphWitness(0,0,1,1,bytes([231])),3,7)
        web['web_glyph_mask'] = bright_mask
        native['native_glyph_mask'] = bright_mask
        self.assertEqual(_white_ink_opacity_rgb8(sides,3,7,'directwrite-3x1',opacity_palettes=palette)[1],
                         (249,251,255))
        native_fill['groups'] = [('native',.66)]
        self.assertIsNone(_white_ink_opacity_rgb8(sides,3,7,'directwrite-3x1',opacity_palettes=palette))

    def test_transparent_ink_receipt_binds_the_owner_and_the_full_clip(self):
        from demo_differential.comparison import _web_isolated_opacity_ink

        bounds = box(10,20,14,12)
        receipt = dict(source='Chromium LayerTree.snapshotCommandLog',owner=5,layer_id='7',command=5,alpha=224,
                       bounds=bounds)
        node = dict(actual=dict(bounds=bounds),ancestry=[6,5],isolated_opacity_ink=receipt)
        origin = box(10,20)
        groups = [('5',.25)]
        self.assertEqual(_web_isolated_opacity_ink(node,groups,origin),(box(0,0,14,12),224))
        for group_path in ([('6',.25)],[('5',.25),('4',.5)]):
            with self.assertRaises(ProtocolError):
                _web_isolated_opacity_ink(node,group_path,origin)
        receipt['bounds'] = box(11,20,13,12)
        with self.assertRaises(ProtocolError):
            _web_isolated_opacity_ink(node,groups,origin)

    def test_directwrite_transparent_ink_uses_the_actual_group_activation(self):
        point = (3,7)
        mask = (GlyphWitness(0,0,1,1,b'\x08'),*point)
        white = dict(kind='fill',color=(1,)*3,alpha=1,opacity=1,radii=0,clips=[],groups=[],bounds=box(0,0,10,10))
        ink = dict(kind='glyph',color=(0,)*3,alpha=.88,opacity=1,clips=[])
        surface = (box(0,0,10,10),224)
        web = dict(ink,web_glyph_mask=mask,outline_source=dict(actual_font_sha256='face',content='桌'),
                   isolated_opacity_ink=surface)
        native = dict(ink,native_glyph_mask=mask,source=dict(actual=dict(coverage_transfer=1)),
                      glyph_source=(dict(content='桌'),dict(byte_begin=0,byte_end=3,
                                                          atlas_source=dict(font=dict(sha256='face')))))
        sides = [dict(active=[white,glyph],coverages=[1,1],variable=[1]) for glyph in (web,native)]

        def palette(key, *, transparent_ink):
            self.assertTrue(transparent_ink)
            self.assertEqual(key,struct.pack('<f',activity))
            return tuple((255-round((255-code)*activity),)*3 for code in range(256))

        def encoded(pair):
            return _encoded_d3d12_opacity_ink(sides,pair,*point,palette,dpr=1.5)

        for activity,web_code,native_code in ((.25,254,253),(.65,251,250)):
            with self.subTest(activity=activity):
                web['groups'],native['groups'] = [('web',activity)],[('native',activity)]
                pair = (web_code,)*3,(native_code,)*3
                self.assertEqual(encoded(pair),pair[0])
                self.assertIsNone(encoded(((255,)*3,pair[1])))
                self.assertIsNone(encoded((pair[0],(255,)*3)))
                web.pop('isolated_opacity_ink')
                self.assertIsNone(encoded(pair))
                web['isolated_opacity_ink'] = surface
                native['clips'] = [box(2.25,0,8,12)]
                self.assertIsNone(encoded(pair))
                native['clips'] = []
                native['groups'] = [('native',.5)]
                self.assertIsNone(encoded(pair))
                native['groups'] = [('native',activity)]
                web['outline_source']['actual_font_sha256'] = 'different-face'
                self.assertIsNone(encoded(pair))
                web['outline_source']['actual_font_sha256'] = 'face'

    def test_fractional_svg_inline_clip_preserves_unrounded_web_contribution(self):
        from demo_differential.comparison import _web_svg_inline_clip_source

        material = ((22,119,255),struct.pack('<f',.65))
        web_group,native_group = [('web',.65)],[('native',struct.unpack('<f',material[1])[0])]
        body = dict(kind='fill',color=(22/255,119/255,1.),alpha=1,opacity=1)
        web_fill = dict(body,groups=web_group,opacity_fill_encoding=(material,(104,167,255)))
        native_fill = dict(body,groups=native_group)
        mask = (GlyphWitness(0,0,1,1,bytes([9])),3,7)
        ink = dict(color=(1,1,1),alpha=1,opacity=1)
        web = dict(ink,groups=web_group,formal_svg=True,verified_svg_paint_viewport=True,web_svg_support=mask)
        native = dict(ink,groups=native_group,native_glyph_mask=mask)
        sides = [dict(active=[fill,glyph],variable=[1],coverages=[1.,1.])
                 for fill,glyph in ((web_fill,web),(native_fill,native))]
        viewport = (3.5,7.5,21,21)
        receipt = dict(source='Chromium Canvas Path2D',phase_x=.5,phase_y=.5,width=22,height=22,
                       alpha=[17]+[0]*483)
        web['web_svg_inline_clip_source'] = _web_svg_inline_clip_source(viewport,receipt)
        palette = opacity_palettes_fixture()
        self.assertEqual(_white_ink_opacity_rgb8(sides,3,7,'directwrite-3x1',opacity_palettes=palette),
                         ((108,169,255),(108,170,255)))
        with self.assertRaises(ProtocolError):
            _web_svg_inline_clip_source(viewport,dict(receipt,phase_x=.25))
        receipt['alpha'][0] = 21
        web['web_svg_inline_clip_source'] = _web_svg_inline_clip_source(viewport,receipt)
        self.assertIsNone(_white_ink_opacity_rgb8(sides,3,7,'directwrite-3x1',opacity_palettes=palette))

    def test_opacity_palette_is_keyed_to_the_composition_activation(self):
        opacity = struct.unpack('<f',struct.pack('<f',.65))[0]
        fill = dict(kind='fill',color=(64/255,150/255,1),alpha=1,opacity=1,groups=[('paint:0',opacity)])
        self.assertIsNone(_opaque_fill_encoding(fill))
        palette = opacity_palettes_fixture()
        self.assertEqual(_opaque_fill_encoding(fill,opacity_palettes=palette),
                         (((64,150,255),struct.pack('<f',.65)),(131,186,255)))
        self.assertEqual(_opaque_fill_encoding(dict(fill,color=(64/255,150/255,220/255)),
                                               opacity_palettes=palette),
                         (((64,150,220),struct.pack('<f',.65)),(131,186,232)))
        alternate = dict(fill,groups=[('paint:0',.5)])
        self.assertIsNone(_opaque_fill_encoding(alternate,opacity_palettes=palette))
        alternate_key=struct.pack('<f',.5)
        palette[alternate_key]=tuple((128+code//2,)*3 for code in range(256))
        self.assertEqual(_opaque_fill_encoding(alternate,opacity_palettes=palette),
                         (((64,150,255),alternate_key),(160,203,255)))

    def test_opacity_fill_guard_requires_zero_stationary_svg_and_exact_web_rgb8(self):
        encoding = ((22, 119, 255), struct.pack('<f', .65)), (104, 167, 255)
        fill = dict(groups=[('group', .65)], opacity_fill_encoding=encoding)
        path = dict(formal_svg=True, web_svg_support=(GlyphWitness(0, 0, 2, 1, b'\x00\x01'), 3, 7))
        side = dict(active=[fill, path], variable=[1], coverages=[1., 1.])
        self.assertEqual(_opacity_fill_under_svg_guard(side, 3, 7, (104, 167, 255)), encoding)
        self.assertIsNone(_opacity_fill_under_svg_guard(side, 4, 7, (104, 167, 255)))
        self.assertIsNone(_opacity_fill_under_svg_guard(side, 3, 7, (103, 166, 255)))
        path.pop('web_svg_support')
        self.assertIsNone(_opacity_fill_under_svg_guard(side, 3, 7, (104, 167, 255)))

    def test_opaque_black_overdraw_checks_both_framebuffer_encodings(self):
        case, declaration, native, web, _, caps, origins = synthetic()
        native_stack = native['resources']['paint_stack']
        web_stack = web['resources']['paint_stack']
        native_stack['layers'][1]['actual']['bounds'] = box()
        for index, (alpha, bounds, radius) in enumerate([
                (.04, box(12, 12, 30, 16), 4), (.5, box(16, 16, 8, 12), 4)], 2):
            layer = deepcopy(native_stack['layers'][1])
            layer.update(source_material_id=f'quad:{index}', packed_index=index,
                         submitted_membership=[dict(command=index, instance=0)])
            layer['actual'].update(bounds=bounds, color=[0, 0, 0, alpha], radius=radius)
            native_stack['layers'].append(layer)
            native_stack['commands'].append(dict(ordinal=index, kind=0, first=index, count=1, atlas_page=4294967295))
            css_radius = radius if alpha == .04 else 99
            style = {'background-color': f'rgba(0, 0, 0, {alpha})',
                     **{f'border-{c}-radius': f'{css_radius}px' for c in
                        ('top-left', 'top-right', 'bottom-right', 'bottom-left')}}
            web_stack['layers'].append(dict(source_material_id=f'node:{index}', backend_node_id=index,
                node_type=1, node_name='DIV', style=style, actual=dict(bounds=bounds, clips=[]), bounds=bounds,
                paint_order=index, layout_ordinal=index, composition_group_path=[]))
        caps['color.flat_delta_e00'] = .354613
        environment = {
            'native': {'backend': 'direct3d12'},
            'native_capture': {'framebuffer_format': 'BGRA8_UNORM'},
            'web': {'version': '141.0.7390.37', 'actual_gpu': {'feature_status': {'rasterization': 'disabled_software'}}}}

        def compare(web_code, native_code, source=environment):
            witness = ShapeWitnesses({'environment': source, 'tools': {'control_binary': 'ignored'}}, ROOT)
            images = [(bytes((code, code, code, 255)) * (80 * 60), (80, 60)) for code in (web_code, native_code)]
            return _layered_context(case, declaration, native, web, images, caps, origins,
                                    physical_region=(10, 10, 11, 11), shape_witnesses=witness)[0]

        self.assertEqual(compare(122, 123), [])
        for web_code, native_code in ((123, 123), (122, 122), (122, 245), (121, 124)):
            with self.subTest(web=web_code, native=native_code):
                self.assertTrue(any('differ from their RGB8 encoding' in result['message']
                                    for result in compare(web_code, native_code)))
        wrong_driver = {**environment, 'native': {'backend': 'vulkan'}}
        self.assertTrue(compare(122, 123, wrong_driver))
        # A different alpha or raster position must continue through the
        # calibrated comparison, even if the two pixels match the formulas.
        thumb = native_stack['layers'][-1]['actual']
        thumb['bounds'] = box(17, 16, 8, 12)
        self.assertTrue(compare(122, 123))
        thumb['bounds'] = box(16, 16, 8, 12)
        thumb['color'][3] = .49
        self.assertTrue(compare(122, 123))
        thumb['color'][3] = .5
        native_stack['layers'][2]['actual']['color'][3] = 0
        web_stack['layers'][1]['style']['background-color'] = 'rgba(0, 0, 0, 0)'
        self.assertEqual(compare(127, 128), [])

    def test_low_contrast_underpaint_needs_exact_replay_when_unmix_cannot_identify_it(self):
        case, declaration, native, web, _, caps, origins = synthetic()
        common = dict(kind='fill', radii=0, clips=[], groups=[], opacity=1., alpha=1., source={})
        backdrop = dict(common, identity='base', bounds=box(0,0,20,20), color=(1.,0.,0.))
        edge = dict(common, identity='edge', bounds=box(5.5,0,14.5,20), color=(0.,0.,1.))
        face = dict(common, identity='face', bounds=box(0,0,20,20), color=(0.,.5,0.))
        native_rows = [backdrop, edge, dict(face, locked_edge_witness=({(5,5):254/255},(0,0)))]
        web_rows = [dict(backdrop),dict(edge),face]
        witness = ShapeWitnesses({'tools':{'control_binary':'unused'}},ROOT)
        web_pixel, native_pixel = (0,128,0), (1,128,0)
        blends = {(5,5):[((web_rows,native_rows),(web_pixel,native_pixel))]}

        def failures(actual, replay):
            images = [(bytes((*rgb,255))*(80*60),(80,60)) for rgb in (web_pixel,actual)]
            with patch('demo_differential.comparison._web_paint_inventory',return_value=(web_rows,{'layers':[]})), \
                    patch('demo_differential.comparison._native_paint_inventory',
                          return_value=(native_rows,native['resources']['paint_stack'])), \
                    patch.object(witness,'bind'),patch.object(witness,'blend_pixels',return_value=replay):
                return _layered_context(case,declaration,native,web,images,caps,origins,
                                        physical_region=(5,5,6,6),shape_witnesses=witness)[0]

        self.assertEqual(failures(native_pixel,blends),[])
        self.assertEqual(failures((1,127,0),{}),[])
        for actual,replay in ((native_pixel,{}),((0,127,2),blends),((255,255,255),blends)):
            self.assertTrue(any(report['message']=='known local material pixel differs'
                                for report in failures(actual,replay)))

    def test_native_glyph_presence_is_checked_only_where_sampled(self):
        glyph=dict(bounds=box(0,9,4,2),clips=[box(0,10,4,2)])
        self.assertFalse(_glyph_in_sampled_region(glyph,(0,0,6,15),1.5))
        self.assertTrue(_glyph_in_sampled_region(glyph,(0,15,6,17),1.5))
        glyph['clips']=[box(0,10,4,.25)]
        self.assertFalse(_glyph_in_sampled_region(glyph,(0,15,6,17),1.5))
        glyph['clips']=[box(0,10,4,1/2)]
        self.assertTrue(_glyph_in_sampled_region(glyph,(0,15,6,17),1.5))
        self.assertFalse(_glyph_in_sampled_region(glyph,(6,15,12,17),1.5))
        glyph=dict(bounds=box(0,8,4,4),clips=[box(0,8,4,4)],
                   native_glyph_mask=(GlyphWitness(0,0,2,2,bytes((255,0,0,0))),1,9))
        self.assertTrue(_glyph_in_sampled_region(glyph,(0,8,4,10),1))
        self.assertFalse(_glyph_in_sampled_region(glyph,(0,10,4,12),1))
        glyph['clips']=[box(2,8,2,4)]
        self.assertFalse(_glyph_in_sampled_region(glyph,(0,8,4,12),1))
        glyph.pop('native_glyph_mask')
        self.assertTrue(_glyph_in_sampled_region(glyph,(0,8,4,12),1))

    def test_web_button_paint_snaps_without_changing_actual_layout(self):
        _,_,_,web,_,_,origins=synthetic()
        node=web['resources']['paint_stack']['layers'][0]
        node['node_name']='BUTTON'
        actual=box(10.25,10,40.125,30)
        node['actual']['bounds']=actual
        node['style'].update({f'border-{corner}-radius':'6px' for corner in
                              ('top-left','top-right','bottom-left','bottom-right')})
        rows,_=_web_paint_inventory(web,origins[0],1.5)
        self.assertEqual([(r['kind'],r['bounds']['x'],r['bounds']['width']) for r in rows],
                         [('fill',0,40),('border',0,40)])
        self.assertEqual(node['actual']['bounds'],actual)
        node['style']['background-color']='rgba(0, 0, 0, 0)'
        rows,_=_web_paint_inventory(web,origins[0],1.5)
        self.assertEqual(rows[-1]['bounds']['width'],40.125)

    def test_web_button_line_origin_precedes_device_glyph_placement(self):
        _,_,_,web,_,_,_=synthetic()
        bounds=box(16,16.5,8,19)
        group=dict(byte_begin=0,byte_end=1,boxes=[bounds],color='rgb(0, 0, 0)',
                   inline_ink=dict(x=16,right=24,top=21.5,bottom=36.5,baseline=31.5))
        text=dict(content='F',boxes=[bounds],semantic_groups=[group],block_line_top=16.5)
        stack=web['resources']['paint_stack']
        stack['layers']=[dict(source_material_id='node:2',backend_node_id=2,node_type=3,layout_text='F',
                              actual=dict(bounds=bounds,tag='SPAN',text=text),style={},paint_order=1,
                              layout_ordinal=0,composition_group_path=[],bounds=bounds)]

        def glyph():
            return _web_paint_inventory(web,box(0,0),1.5)[0][0]

        row=glyph()
        self.assertEqual(row['outline_origin'],(16,32))
        self.assertEqual({y for _,y,_ in browser_placements('directwrite-3x1', row['outline_origin'],1.5)}, {48})
        self.assertEqual(row['bounds'],box(16,16.5,8,20.5))
        self.assertEqual(group['boxes'],[bounds])
        self.assertEqual(group['inline_ink']['baseline'],31.5)
        text['block_line_top']=16.25
        with self.assertRaisesRegex(ProtocolError,'single-line block origin'):
            glyph()
        del text['block_line_top']
        self.assertEqual(glyph()['outline_origin'],(16,31.5))
        self.assertEqual({y for _,y,_ in browser_placements('directwrite-3x1', glyph()['outline_origin'],1.5)}, {47})

    def test_selected_label_preserves_declaration_order_and_actual_active_layer(self):
        from demo_differential.comparison import _text_rows
        label=dict(content='Desktop',kind='editor-placeholder',semantic_role='selector-caption')
        base=dict(content='Desktop',kind='editor-base',semantic_role='unused-base')
        query=dict(content='desk',kind='editor-base')
        literal=dict(content='Choose a device',kind='text')
        hint=dict(content='Enter a name',kind='editor-placeholder',semantic_role='editor-hint')
        target={'text':[label,base,hint,query,literal]}
        self.assertEqual(_text_rows(target,'native'),[label,literal,hint,query])
        target={'text':[literal,query,label,base,hint]}
        self.assertEqual(_text_rows(target,'native'),[literal,label,query,hint])

    def test_web_text_requires_a_proven_zero_paint_axis_or_invisibility(self):
        from demo_differential.comparison import _text_rows
        hidden=dict(content='A',actual_ancestor_opacity=0)
        a11y=dict(content='B',zero_clip=dict(bounds=box(0,0,0,20),overflow_x='hidden',overflow_y='visible'))
        partial=dict(content='C',zero_clip=dict(bounds=box(0,0,.25,20),overflow_x='hidden',overflow_y='visible'))
        open_axis=dict(content='D',zero_clip=dict(bounds=box(0,0,0,20),overflow_x='visible',overflow_y='hidden'))
        hint=dict(content='Enter a name',editable=True,editor_text_role='placeholder')
        self.assertEqual(_text_rows({'text':[hidden,a11y,partial,hint,open_axis]},'web'),[partial,open_axis,hint])

    def test_opaque_rounded_border_admits_its_actual_background_centerline(self):
        owner=dict(owner_targets=['input'])
        white=dict(kind='fill',color=(1,1,1),bounds=box(),radii=(6,)*4,alpha=1,source=owner)
        border=dict(white,kind='border',color=(0,0,0),widths=[1]*4)
        native=dict(white,identity='rounded-background',bounds=box(10.5,10.5,39,29),radii=5.5)
        self.assertFalse(_hard_paint_gates([native],[white,border],'actual'))
        self.assertTrue(_hard_paint_gates([native],[white,dict(border,alpha=.5)],'actual'))
        self.assertTrue(_hard_paint_gates([dict(native,bounds=box(10.5,10.5,38,29))],[white,border],'actual'))
        self.assertTrue(_hard_paint_gates([dict(native,radii=4.5)],[white,border],'actual'))

    def test_tiled_window_paint_uses_observed_source_ancestry(self):
        sample = 10
        root = dict(side='web', source=dict(backend_node_id=sample, ancestry=[sample, 2]))
        inline = dict(side='web', source=dict(backend_node_id=11, ancestry=[11, sample, 2],
                                              owner_targets=['inline.popup']))
        portal = dict(side='web', source=dict(backend_node_id=12, ancestry=[12, 7, 2],
                                              owner_targets=['external.menu']))
        self.assertFalse(_is_window_paint(root, sample))
        self.assertFalse(_is_window_paint(inline, sample))
        self.assertTrue(_is_window_paint(portal, sample))
        for window_layer in (False, True):
            self.assertEqual(_is_window_paint(dict(side='native', source=dict(window_layer=window_layer)), sample),
                             window_layer)

    def test_tiled_checkpoint_compares_clip_inside_both_actual_cameras(self):
        origins=(box(10,30,300,1000),box(40,-10,300,1000))
        visible=(box(0,0,300,550),box(0,160,300,600))
        camera=_clip_intersection(*visible)
        w=dict(bounds=box(18,230,140,32),clip=box(10,30,300,550))
        n=dict(bounds=box(48,190,140,32),clip=box(40,150,300,600))
        self.assertEqual(_tiled_target_clips(w,n,origins,camera),(box(8,200,140,32),)*2)
        n['clip']=box(40,205,300,600)
        a,b=_tiled_target_clips(w,n,origins,camera)
        self.assertEqual(a,box(8,200,140,32))
        self.assertEqual(b,box(8,215,140,17))

    def test_empty_select_caret_binds_compositor_paint_to_the_focused_editor(self):
        viewport=box(0,0,80,60)
        editor=dict(focused=True,value='',selection_start=0,selection_end=0,caret_animation='manual',
                    caret_color='rgba(0, 0, 0, 0.88)')
        node=dict(actual=dict(editor=editor,attributes={'role':'combobox'},bounds=box(10,10,45,22)),
                  style={'direction':'ltr'},composition_group_path=[dict(opacity='0.25')])
        with self.assertRaises(RunError):
            _empty_select_compositor_caret(node,viewport)
        source=box(10,12,1,19)
        node['compositor_caret']=dict(source='Chromium LayerTree.snapshotCommandLog',compositor_layer_id='7',
                                      bounds=source,argb='#E0000000')
        observed,rgba=_empty_select_compositor_caret(node,viewport)
        self.assertEqual((observed,rgba),(source,(0.,0.,0.,224/255)))
        coverage,edge=_layer_coverage(dict(bounds=source,kind='caret',caret_paint_bounds=True),(11,13),1.5)
        self.assertAlmostEqual(coverage,.5)
        self.assertTrue(edge)
        node['compositor_caret']['argb']='#E0000010'
        with self.assertRaises(ProtocolError):
            _empty_select_compositor_caret(node,viewport)
        node['compositor_caret']['argb']='#E0000000'
        node['composition_group_path']=[]
        self.assertEqual(_empty_select_compositor_caret(node,viewport),(source,(0.,0.,0.,224/255)))
        editor['focused']=False
        with self.assertRaises(ProtocolError):
            _empty_select_compositor_caret(node,viewport)
        editor['focused']=True
        del node['compositor_caret']
        self.assertIsNone(_empty_select_compositor_caret(node,viewport))
        node['composition_group_path']=[dict(opacity='0.25')]
        editor['caret_color']='rgba(17, 19, 23, 0)'
        self.assertIsNone(_empty_select_compositor_caret(node,viewport))
        node['compositor_caret']=dict(source='Chromium LayerTree.snapshotCommandLog',compositor_layer_id='7',
                                     bounds=source,argb='#E0000000')
        with self.assertRaises(ProtocolError):
            _empty_select_compositor_caret(node,viewport)

    def test_rtl_editor_caret_binds_actual_paint_when_range_reports_the_other_edge(self):
        viewport=box(0,0,100,60)
        editor=dict(focused=True,value='draft',selection_start=5,selection_end=5,caret_animation='manual',
                    caret_color='rgba(0, 0, 0, 0.88)')
        owner=dict(actual=dict(editor=editor,tag='INPUT'),style={'direction':'rtl'},backend_node_id=9)
        fragment=box(10,10,50,22)
        node=dict(actual=dict(bounds=fragment,text=dict(content='draft',boxes=[box(30,11,30,19)],
                  caret=dict(edge=box(60,11,0,19)))),node_type=3,ancestry=[16,12,9])
        with self.assertRaises(RunError):
            _rtl_editor_caret(node,owner,viewport)
        area=box(30,11,1,19)
        fact=dict(source='Chromium LayerTree.snapshotCommandLog',compositing_reason='Caret',
                  owner=9,compositor_layer_id='7',bounds=area,argb='#E0000000')
        node['rtl_compositor_caret']=fact
        self.assertEqual(_rtl_editor_caret(node,owner,viewport),(area,(0.,0.,0.,224/255)))
        for changes in (dict(owner=8),dict(compositing_reason='Overlap'),dict(bounds=box(5,11,1,19)),
                        dict(argb='#E0100000')):
            with self.subTest(changes=changes):
                node['rtl_compositor_caret']=dict(fact,**changes)
                with self.assertRaises(ProtocolError):
                    _rtl_editor_caret(node,owner,viewport)
        node['rtl_compositor_caret']=fact
        editor['selection_start']=3
        with self.assertRaises(ProtocolError):
            _rtl_editor_caret(node,owner,viewport)

    def test_gapped_focus_ring_compares_fixed_output_under_near_parallel_colors(self):
        common=dict(bounds=box(),alpha=1.,opacity=1.,groups=[])
        fill=dict(common,kind='fill',color=(22/255,119/255,1.))
        outline=dict(common,kind='outline',color=(145/255,202/255,1.),offset_width=1.)
        basis=_bounded_paint_basis([fill,outline],[0.,0.],[0,1])
        self.assertEqual(basis['mode'],'joint-paint-output')
        self.assertEqual(basis['rounding'],1/255)
        self.assertTrue(_paint_coordinates((248,252,255),basis)[0])
        self.assertFalse(_paint_coordinates((248,246,255),basis)[0])
        self.assertFalse(_paint_coordinates((248,252,230),basis)[0])
        inverse=_bounded_paint_basis([outline,fill],[0.,0.],[0,1])
        self.assertTrue(_paint_coordinates((248,252,255),inverse)[0])
        self.assertFalse(_paint_coordinates((248,252,230),inverse)[0])
        with self.assertRaises(RunError):
            _bounded_paint_basis([fill,dict(outline,offset_width=0)],[0.,0.],[0,1])

    def test_repeated_source_over_retains_coverage_order_and_group_opacity(self):
        red=dict(color=(1.,0.,0.),alpha=1.,opacity=1.,groups=[('group',.5)])
        blue=dict(red,color=(0.,0.,1.))
        layers=[red,blue]
        coverages=[1.,.5]
        self.assertEqual(_composite_point(layers,coverages),(.75,.5,.75))
        self.assertEqual(_composite_point(layers,[1.,1.]),(.5,.5,1.))
        self.assertEqual(_composite_point(list(reversed(layers)),coverages),(.75,.5,.75))
        self.assertEqual(_composite_point(list(reversed(layers)),[1.,1.]),(1.,.5,.5))
        self.assertEqual(_composite_point([dict(row,groups=[('group',.25)]) for row in layers],
                                         coverages),(.875,.75,.875))
        self.assertEqual(_composite_point(layers,coverages),(.75,.5,.75))

    def test_soft_shadow_reference_allows_only_the_open_hard_edge(self):
        hard=dict(kind='shadow',blur=0,alpha=.1,opacity=1,groups=[],color=(5/255,145/255,1))
        soft=dict(kind='shadow',blur=16,alpha=.2,opacity=1,groups=[],color=(0,0,0))
        layers=[hard,soft]
        coverages=[0.,.12]

        def pixel(hard_coverage, soft_coverage):
            return tuple(round(channel*255) for channel in
                         _composite_point(layers,[hard_coverage,soft_coverage]))

        self.assertTrue(_matches_soft_shadow_rgb(layers,coverages,[0,1],pixel(.4,.12)))
        self.assertFalse(_matches_soft_shadow_rgb(layers,coverages,[0,1],pixel(.4,0)))
        self.assertFalse(_matches_soft_shadow_rgb(layers,coverages,[1],pixel(.4,.12)))

    def test_chromium_range_floor_exposes_only_admitted_horizontal_glyph_phases(self):
        directwrite='directwrite-3x1'
        self.assertEqual(list(browser_placements(directwrite,(121.078125,50),1.5)),
                         [(181,75,2),(181,75,3)])
        self.assertEqual(list(browser_placements(directwrite,(.125-1/64,0),1)),[(0,0,0)])
        self.assertEqual(list(browser_placements('fontations-skia-a8',(.5,19),1)),[(1,19,0)])
        first=GlyphWitness(0,0,2,1,bytes((255,0)))
        second=GlyphWitness(0,0,2,1,bytes((255,128)))
        glyph=dict(kind='glyph',bounds=box(0,0,2,1),web_glyph_mask=(first,0,0),
                   web_glyph_alternates=((second,0,0),))
        self.assertEqual(_layer_coverage(glyph,(1.5,.5),1),(1,True))
        self.assertEqual(_layer_coverage(glyph,(2.5,.5),1),(0,False))

    def test_shaped_run_bounds_resolve_a_phase_without_using_pixel_colors(self):
        from demo_differential.glyph_witness import _nominal_horizontal_intervals

        text = 'Home/End/'
        lefts = [229.5,239.859375,248.34375,261.421875,269.328125,274.53125,282.3125,290.96875,299.578125]
        advances = [741,605,935,564,372,556,618,615,372]
        groups = {i:dict(byte_end=i+1,font_size='14px',boxes=[dict(x=left,y=1691)]) for i,left in enumerate(lefts)}
        glyphs = [(i,ord(char),advance,0,0) for i,(char,advance) in enumerate(zip(text,advances,strict=True))]
        priors = {f'face:{char}':dict(glyph_id=ord(char)) for char in text}
        origin = lefts[-1]-80,1690

        self.assertEqual(list(browser_placements('directwrite-3x1',origin,1.5)),[(329,2535,1),(329,2535,2)])
        intervals = _nominal_horizontal_intervals(text.encode(),groups,glyphs,'face',1000,priors)
        self.assertEqual(list(browser_placements('directwrite-3x1',origin,1.5,origin_interval=intervals[8])),
                         [(329,2535,2)])
        groups[1]['boxes'][0]['x'] -= 1/32
        self.assertEqual(_nominal_horizontal_intervals(text.encode(),groups,glyphs,'face',1000,priors),{})

    def test_opaque_glyph_interior_checks_both_rgb8_writes_exactly(self):
        white=dict(kind='fill',color=(1,1,1),alpha=1,opacity=1,groups=[])
        tint=dict(white,color=(0,0,0),alpha=.06)
        glyph=dict(tint,kind='glyph',alpha=.88)
        sides=[dict(active=[white,tint,glyph],variable=[2],coverages=[1,1,1]) for _ in range(2)]
        mask=GlyphWitness(0,0,1,1,bytes([255]))
        key=('font','桌',mask,10,20,(0,0,0))
        materials=([(key,.88)],[(key,.88)])
        check=lambda observations,point=(10.5,20.5),sources=materials: _witnessed_black_glyph_over_tint(
            sides,sources,observations,point,1)
        rows=((30,)*3,(29,)*3)
        self.assertEqual(check(rows),(29,)*3)
        self.assertIsNone(check(((31,)*3,(29,)*3)))
        self.assertIsNone(check(((30,)*3,(240,)*3)))
        self.assertIsNone(check(rows,point=(11.5,20.5)))
        self.assertIsNone(check(rows,sources=([(key,.88)],[(('font','面',*key[2:]),.88)])))
        sides[1]['active'][1]=dict(tint,alpha=.07)
        self.assertIsNone(check(rows))

    def test_disabled_glyph_can_use_the_framebuffer_without_a_white_quad(self):
        tint=dict(kind='fill',color=(0,0,0),alpha=.04,opacity=1,groups=[])
        glyph=dict(tint,kind='glyph',alpha=.25)
        sides=[dict(active=[tint,glyph],variable=[1],coverages=[1,1]) for _ in range(2)]
        mask=GlyphWitness(0,0,1,1,bytes([255]))
        sample=(('font','禁',mask,10,20,(0,0,0)),.25)
        exact=lambda a,b: _witnessed_black_glyph_over_tint(
            sides,([sample],[sample]),((a,)*3,(b,)*3),(10.5,20.5),1)
        self.assertEqual(exact(183,184),(184,)*3)
        self.assertIsNone(exact(184,184))
        self.assertIsNone(exact(183,245))
        sides[0]['active']=[dict(tint,color=(1,1,1),alpha=.5),tint,glyph]
        sides[0]['variable']=[2]
        sides[0]['coverages']=[1,1,1]
        self.assertIsNone(exact(183,184))

    def test_directwrite_partial_black_ink_requires_an_exact_encoded_pair(self):
        phase=dict(font=dict(sha256='font',face_index=0,logical_pixel_size=14),display_scale=1,
                   phase=0,padding=0,bearing_x=0,bearing_y=0,coverage_width=1,coverage_height=1)
        mask=GlyphWitness(0,0,1,1,bytes([92]))
        priors={'scenario_masks':('directwrite-3x1',{mask_identity('桌',phase):mask})}
        tint=dict(kind='fill',color=(0,0,0),alpha=.04,opacity=1,groups=[])
        ink=dict(tint,kind='glyph',alpha=.25,bounds=box(0,0,1,1))
        web=dict(ink,web_glyph_mask=(mask,0,0),outline_source=dict(actual_font_sha256='font',content='桌'))
        native=dict(ink,glyph_source=(dict(content='桌'),dict(atlas_source=phase,byte_begin=0,byte_end=3)))
        sides=[dict(active=[tint,glyph],variable=[1],coverages=[1,1]) for glyph in (web,native)]
        expected=_tinted_raster_ink_codes(sides,priors,(.5,.5),1,'directwrite-3x1')
        self.assertEqual(expected,((224,)*3,(225,)*3))
        self.assertIsNone(_tinted_raster_ink_codes(sides,priors,(.5,.5),1,'fontations-skia-a8'))
        fontations={'scenario_masks':('fontations-skia-a8',priors['scenario_masks'][1])}
        self.assertEqual(_tinted_raster_ink_codes(sides,fontations,(.5,.5),1,'fontations-skia-a8'),
                         ((222,)*3,(223,)*3))
        web['alpha'] = native['alpha'] = .88
        self.assertIsNone(_tinted_raster_ink_codes(sides, priors, (.5,.5), 1, 'directwrite-3x1'))
        self.assertIsNone(_tinted_raster_ink_codes(sides, fontations, (.5,.5), 1, 'fontations-skia-a8'))
        web['alpha'] = native['alpha'] = .25
        other=GlyphWitness(0,0,1,1,bytes([93]))
        web['web_glyph_alternates']=((other,0,0),)
        self.assertIsNone(_tinted_raster_ink_codes(sides,priors,(.5,.5),1,'directwrite-3x1'))

    def test_translucent_fill_replays_two_bound_glyph_writes_in_order(self):
        from demo_differential.comparison import _encoded_d3d12_overlapping_tinted_ink

        phase = dict(font=dict(sha256='font',face_index=0,logical_pixel_size=14),display_scale=1.5,
                     phase=0,padding=0,bearing_x=0,bearing_y=0,coverage_width=1,coverage_height=1)
        opaque = dict(kind='fill',color=(1,)*3,alpha=1,opacity=1,bounds=box(0,0,40,32),radii=4,clips=[],groups=[])
        tint = dict(opaque,color=(0,)*3,alpha=.04)
        x,y = 10,20
        web,native = [],[]
        masks = {}
        for letter,coverage in (('r',25),('y',19)):
            mask = GlyphWitness(0,0,1,1,bytes([coverage]))
            masks[mask_identity(letter,phase)] = mask
            ink = dict(tint,kind='glyph',alpha=.88,bounds=box(x/1.5,y/1.5,1,1))
            web.append(dict(ink,web_glyph_mask=(mask,x,y),outline_source=dict(actual_font_sha256='font',content=letter)))
            native.append(dict(ink,source=dict(actual=dict(coverage_transfer=1)),
                               glyph_source=(dict(content=letter),dict(atlas_source=phase,byte_begin=0,byte_end=1))))
        sides = [dict(active=[opaque,tint,*inks],variable=[2,3],coverages=[1]*4) for inks in (web,native)]
        priors = dict(scenario_masks=('directwrite-3x1',masks))
        observed = (211,)*3,(213,)*3

        def compare(actual=observed):
            return _encoded_d3d12_overlapping_tinted_ink(sides,actual,priors,x,y,1.5)

        self.assertEqual(compare(),observed[0])
        self.assertIsNone(compare(((225,)*3,observed[1])))
        self.assertIsNone(compare((observed[0],(226,)*3)))
        native[1]['clips'] = [box(7,13,4,2)]
        self.assertIsNone(compare())
        native[1]['clips'] = []
        sides[1]['active'][2:] = native[::-1]
        self.assertIsNone(compare())

    def test_popup_option_ink_requires_an_opaque_same_group_fill_under_the_tint(self):
        phase=dict(font=dict(sha256='font',face_index=0,logical_pixel_size=14),display_scale=1,
                   phase=0,padding=0,bearing_x=0,bearing_y=0,coverage_width=1,coverage_height=1)
        mask=GlyphWitness(0,0,1,1,bytes([223]))
        priors={'scenario_masks':('fontations-skia-a8',{mask_identity('桌',phase):mask})}
        point=(8.5,7.5)
        opaque=dict(kind='fill',color=(1,)*3,alpha=1,opacity=1,bounds=box(0,0,48,32),radii=(8,)*4,clips=[])
        ink=dict(kind='glyph',color=(0,)*3,alpha=.88,opacity=1,bounds=box(8,7,1,1))
        web=dict(ink,web_glyph_mask=(mask,8,7),outline_source=dict(actual_font_sha256='font',content='桌'))
        native=dict(ink,glyph_source=(dict(content='桌'),dict(atlas_source=phase,byte_begin=0,byte_end=3)))
        sides=[]
        for glyph,groups in ((web,[('popup',1)]),(native,[])):
            backdrop=dict(opaque,groups=groups)
            tint=dict(backdrop,color=(0,)*3,alpha=.04,bounds=box(4,4,40,24),radii=(4,)*4)
            hidden=dict(opaque,groups=[],color=(1,0,0))
            sides.append(dict(active=[hidden,backdrop,tint,dict(glyph,groups=groups)],variable=[3],coverages=[1]*4))
        def observed():
            return _tinted_raster_ink_codes(sides,priors,point,1,'fontations-skia-a8')
        self.assertEqual(observed(),((63,)*3,(62,)*3))

        backdrop,tint,ink = sides[0]['active'][-3:]
        for tail in ([dict(backdrop,alpha=.99),tint,ink],
                     [backdrop,dict(tint,clips=[box(8.25,4,24,16)]),ink],
                     [backdrop,tint,dict(ink,groups=[('outer',1)])],
                     [backdrop,tint,dict(ink,web_glyph_alternates=((GlyphWitness(0,0,1,1,bytes([224])),8,7),))]):
            sides[0]['active'][-3:] = tail
            self.assertIsNone(observed())
        proof = dict(option=41,text=42,tint_command=29,ink_command=32,
                     option_bounds=tint['bounds'],text_clip=box(6,6,16,16))
        group = dict(source='Chromium LayerTree.snapshotCommandLog',layer_id='47',bounds=backdrop['bounds'],
                     white_fill_command=22,opaque_option_ink=proof)
        backdrop['source'] = dict(backend_node_id=40,actual=dict(bounds=backdrop['bounds']),isolated_shadow_group=group)
        nested = [('popup',1),('list',1)]
        tint.update(groups=nested,source=dict(backend_node_id=41,ancestry=[41,40],actual=dict(bounds=tint['bounds'])))
        ink.update(groups=nested,source=dict(backend_node_id=42,ancestry=[42,41,40]))
        sides[0]['active'][-3:] = [backdrop,tint,ink]
        self.assertEqual(observed(),((63,)*3,(62,)*3))
        for bad in (dict(ink_command=31),dict(text=99),dict(text_clip=box(9,6,16,16))):
            group['opaque_option_ink']=dict(proof,**bad)
            self.assertIsNone(observed())

    def test_d3d12_popup_option_preserves_the_directwrite_raster_encoding(self):
        dpr=1.5
        phase=dict(font=dict(sha256='font',face_index=0,logical_pixel_size=14),display_scale=dpr,
                   phase=0,padding=0,bearing_x=0,bearing_y=0,coverage_width=1,coverage_height=1)
        mask=GlyphWitness(0,0,1,1,bytes([81]))
        priors={'scenario_masks':('directwrite-3x1',{mask_identity('桌',phase):mask})}
        bounds=box(8/dpr,7/dpr,1/dpr,1/dpr)
        base=dict(kind='fill',color=(1,)*3,alpha=1,opacity=1,bounds=box(0,0,40,32),radii=(4,)*4,clips=[])
        web=dict(kind='glyph',color=(0,)*3,alpha=.88,opacity=1,bounds=bounds,web_glyph_mask=(mask,8,7),
                 outline_source=dict(actual_font_sha256='font',content='桌'))
        native=dict(web,web_glyph_mask=None,glyph_source=(dict(content='桌'),dict(atlas_source=phase,byte_begin=0,byte_end=3)))
        sides=[]
        for glyph,groups in ((web,[('popup',1)]),(native,[])):
            fill=dict(base,groups=groups)
            tint=dict(fill,color=(0,)*3,alpha=.04)
            sides.append(dict(active=[fill,tint,dict(glyph,groups=groups)],variable=[2],coverages=[1]*3))
        point=(8.5/dpr,7.5/dpr)
        self.assertEqual(_tinted_raster_ink_codes(sides,priors,point,dpr,'directwrite-3x1'),((183,)*3,(184,)*3))
        sides[1]['active'][1]['clips']=[box(8.2/dpr,0,9,22)]
        self.assertIsNone(_tinted_raster_ink_codes(sides,priors,point,dpr,'directwrite-3x1'))

    def test_color_coverage_uses_the_observed_canonical_a8_luminance(self):
        color=tuple(channel/255 for channel in (250,173,20))
        self.assertEqual(encoded_coverage(128,color,'directwrite-3x1'),164/255)
        self.assertEqual(encoded_coverage(128,color,'fontations-skia-a8'),136/255)
        self.assertEqual(encoded_coverage(128,(0.,0.,0.),'directwrite-3x1'),119/255)
        self.assertEqual(encoded_coverage(128,(1.,1.,1.),'fontations-skia-a8'),143/255)
        # Frozen Chromium grayscale samples expose the fixed-point gamma step.
        self.assertEqual(encoded_coverage(131,(0.,0.,0.),'fontations-skia-a8'),128/255)
        self.assertEqual(encoded_coverage(74,(1.,0.,0.),'fontations-skia-a8'),76/255)

    def test_light_tint_composites_as_one_surface_only_with_actual_ink_membership(self):
        from demo_differential.comparison import _black_glyph_over_tint_codes

        bounds = box(12, 20, 160, 32)
        receipt = dict(source='Chromium LayerTree.snapshotCommandLog', layer_id='101', command=5, bounds=bounds,
                       members=[72])
        tint = dict(kind='fill', color=(0,0,0), alpha=.04, opacity=1, groups=[],
                    source=dict(backend_node_id=8, actual=dict(bounds=bounds), isolated_tint=receipt))
        glyph = dict(tint, kind='glyph', alpha=.88, source=dict(backend_node_id=72, ancestry=[72,10,8]))
        sides = [dict(active=[tint,glyph], variable=[1], coverages=[1,1]) for _ in range(2)]
        self.assertEqual(_black_glyph_over_tint_codes(sides, 17), ((231,)*3, (231,)*3))
        receipt['members'] = [73]
        self.assertEqual(_black_glyph_over_tint_codes(sides, 17), ((230,)*3, (231,)*3))
        receipt['members'] = [72]
        receipt['bounds'] = box(12, 20, 161, 32)
        self.assertEqual(_black_glyph_over_tint_codes(sides, 17), ((230,)*3, (231,)*3))
        receipt['bounds'] = bounds
        receipt.pop('command')
        self.assertEqual(_black_glyph_over_tint_codes(sides, 17), ((230,)*3, (231,)*3))

    def test_glyph_sampled_ink_requires_a_complete_later_opaque_write(self):
        glyph=dict(bounds=box(-1,2,4,1),clips=[],groups=[],
                   native_glyph_mask=(GlyphWitness(0,0,4,1,bytes((0,255,111,0))),-1,2))
        popup=dict(kind='fill',alpha=1,opacity=1,groups=[('popup',1)],bounds=box(0,0,2,5),radii=0,clips=[])
        region=(-2,0,4,5)
        self.assertFalse(_glyph_fully_occluded(glyph,[popup],1))
        self.assertTrue(_sampled_glyph_ink_occluded(glyph,[popup],region,1))
        self.assertFalse(_sampled_glyph_ink_occluded(glyph,[],region,1))
        self.assertFalse(_sampled_glyph_ink_occluded(glyph,[dict(popup,groups=[('popup',.95)])],region,1))
        self.assertFalse(_sampled_glyph_ink_occluded(glyph,[dict(popup,clips=[box(.25,0,2,5)])],region,1))
        mask=GlyphWitness(0,0,4,1,bytes((0,255,111,2)))
        self.assertFalse(_sampled_glyph_ink_occluded(dict(glyph,native_glyph_mask=(mask,-1,2)),[popup],region,1))
        self.assertFalse(_sampled_glyph_ink_occluded(glyph,[popup],(2,0,4,5),1))

    def test_glyph_sampled_ink_respects_signed_bitmap_bearings(self):
        fill = dict(kind='fill', alpha=1, opacity=1, groups=[], radii=0, clips=[])
        for offset in (-2, 2):
            with self.subTest(offset=offset):
                mask = GlyphWitness(offset, -2, 2, 2, bytes((255, 0, 0, 128)))
                glyph = dict(bounds=box(7, 7, 8, 6), clips=[], native_glyph_mask=(mask, 10, 10))
                first_x = 10 + offset
                first = (first_x, 8, first_x + 1, 9)
                both = (first_x, 8, first_x + 2, 10)
                padding = (first_x + 1, 8, first_x + 2, 9)
                popup = dict(fill, bounds=box(first_x, 8, 1, 1))

                self.assertTrue(_glyph_in_sampled_region(glyph, first, 1))
                self.assertFalse(_glyph_in_sampled_region(glyph, padding, 1))
                self.assertTrue(_sampled_glyph_ink_occluded(glyph, [popup], first, 1))
                self.assertFalse(_sampled_glyph_ink_occluded(glyph, [popup], both, 1))
                glyph['clips'] = [box(first_x, 9, 2, 1)]
                self.assertFalse(_glyph_in_sampled_region(glyph, first, 1))
                self.assertTrue(_glyph_in_sampled_region(glyph, both, 1))

    def test_integral_straight_stroke_has_no_transition_at_a_touching_aperture(self):
        from demo_differential.comparison import _layer_coverage

        border = dict(kind='border',bounds=box(0,0,260,32),radii=(6,)*4,widths=(1,)*4)
        outline = dict(kind='outline',bounds=box(1,1,258,30),radii=5,width=1,offset_width=0)
        for row in (border,outline):
            self.assertEqual(_layer_coverage(row,(.5,20.5),1),(1,True))
            self.assertEqual(_layer_coverage(row,(1.5,20.5),1),(0,False))
            self.assertTrue(_layer_coverage(row,(2.5,2.5),1)[1])
            row['bounds']['x'] += .25
            self.assertTrue(_layer_coverage(row,(1.5,20.5),1)[1])

    def test_d3d12_tint_edge_requires_full_physical_clip_and_exact_bytes(self):
        pixel=(6,9)
        mask=({(0,0):92/255},pixel)
        white=dict(color=(1,)*3)
        tint=dict(alpha=.06,clips=[box(4,6,1,1)],locked_tint_edge_witness=mask)
        sides=[dict(active=[white,dict(tint)],variable=[1]) for _ in range(2)]
        observed=((250,)*3,(249,)*3)
        self.assertEqual(_encoded_plain_tint_edge(sides,observed,*pixel,dpr=1.5),observed[0])
        self.assertIsNone(_encoded_plain_tint_edge(sides,observed,*pixel))
        self.assertIsNone(_encoded_plain_tint_edge(sides,((255,)*3,observed[1]),*pixel,dpr=1.5))
        self.assertIsNone(_encoded_plain_tint_edge(sides,(observed[0],(255,)*3),*pixel,dpr=1.5))
        sides[1]['active'][-1]['clips']=[box(4.1,6,1,1)]
        self.assertIsNone(_encoded_plain_tint_edge(sides,observed,*pixel,dpr=1.5))

    def test_packed_solid_fill_uses_same_byte_grid_as_exact_css_color(self):
        white=dict(kind='fill',color=(1.,)*3,alpha=1,opacity=1,groups=[])
        def gray_fill(code):
            native=struct.unpack('<f',struct.pack('<f',code/255))[0]
            return dict(white,color=(native,)*3)
        def basis(code):
            return _bounded_paint_basis([white,gray_fill(code)],[1,0],[1])
        def layered(code):
            return _bounded_paint_basis([white,gray_fill(code),white],[1,0,1],[1,2])
        self.assertEqual(basis(245)['quantization_bounds'],(.05,))
        self.assertEqual(layered(245)['quantization_bounds'],(.05,))
        self.assertTrue(_paint_coordinates((250,250,250),basis(245))[0])
        self.assertTrue(_paint_coordinates((250,250,250),layered(245))[0])
        self.assertFalse(_paint_coordinates((250,246,251),basis(245))[0])
        self.assertFalse(_paint_coordinates((250,246,251),layered(245))[0])
        with self.assertRaises(RunError):
            basis(246)
        with self.assertRaises(RunError):
            layered(246)

    def test_dom_range_advance_charges_only_bounded_endpoint_quantization(self):
        web=dict(content='n',advance=5.,boxes=[box(10+1/64,0,5,22)])
        self.assertEqual(_text_advance_error(web,{'advance':5.02},layered=True),0.)
        self.assertAlmostEqual(_text_advance_error(web,{'advance':5.05},layered=True),.05-2/64)
        self.assertAlmostEqual(_text_advance_error(web,{'advance':5.51},layered=True),.51)
        self.assertAlmostEqual(_text_advance_error(web,{'advance':5.02},layered=False),.02)
        self.assertAlmostEqual(_text_advance_error(dict(web,boxes=[box(10.01,0,5,22)]),
                                                  {'advance':5.02},layered=True),.02)

    def test_opaque_css_border_uses_a_bounded_two_step_rgb8_domain(self):
        source=object()
        common=dict(source=source,alpha=1.,opacity=1.,groups=[])
        fill=dict(common,kind='fill',color=(1.,1.,1.))
        border=dict(common,kind='border',color=tuple(channel/255 for channel in (250,173,20)))
        observed=(252,226,173)
        basis=_bounded_paint_basis([fill,border],[0.,0.],[1])
        self.assertTrue(_paint_coordinates(observed,basis)[0])
        self.assertFalse(_paint_coordinates((250,226,173),basis)[0])
        wrong_owner=_bounded_paint_basis([fill,dict(border,source=object())],[0.,0.],[1])
        self.assertFalse(_paint_coordinates(observed,wrong_owner)[0])

    def test_shadow_tail_starts_after_spread_and_offset(self):
        row=dict(bounds=box(0,132,260,32),kind='shadow',offset=[0,0],spread=2,blur=0,radii=6)
        self.assertFalse(_shadow_tail(row,(261,133+2/3),1.5))
        self.assertTrue(_shadow_tail(row,(263,148),1.5))
        self.assertFalse(_shadow_tail(dict(row,offset=[3,0]),(263,148),1.5))
        self.assertFalse(_shadow_tail(dict(row,blur=2),(263,148),1.5))
        inset=dict(row,kind='inset-shadow',offset=[3,0],blur=2)
        self.assertTrue(_shadow_tail(inset,(130,148),1.5))
        self.assertFalse(_shadow_tail(inset,(5.25,148),1.5))

    def test_solid_glyph_over_an_identical_opaque_colored_backdrop(self):
        fill=dict(kind='fill',alpha=1,opacity=1,groups=[],color=(186/255,224/255,1.))
        source=dict(actual_font_sha256='fixed-face',content='桌')
        mask=GlyphWitness(0,0,1,1,bytes([255]))
        ink=dict(kind='glyph',alpha=.88,opacity=1,groups=[],color=(0.,0.,0.),
                 web_glyph_mask=(mask,0,0),outline_source=source)
        side=lambda fill,ink:dict(active=[fill,ink],coverages=[1,1],variable=[1])
        priors={'scenario_masks':('fontations-skia-a8',{})}
        sample=lambda native: _opaque_backdrop_glyph_codes((side(fill,ink),native),priors,(.5,.5),1)
        self.assertEqual(sample(side(fill,ink)),((23,28,31),(23,27,31)))
        self.assertIsNone(sample(side(dict(fill,alpha=.99),ink)))
        self.assertIsNone(sample(side(fill,dict(ink,alpha=.87))))
        self.assertIsNone(sample(side(fill,dict(ink,outline_source=dict(source,actual_font_sha256='other')))))
        partial=GlyphWitness(0,0,1,1,bytes([254]))
        self.assertIsNone(sample(side(fill,dict(ink,web_glyph_mask=(partial,0,0)))))
        self.assertIsNone(sample(side(dict(fill,color=(186/255,223/255,1.)),ink)))

    def test_d3d12_backdrops_require_a_matched_unclipped_glyph(self):
        fill = dict(kind='fill',alpha=1,opacity=1,groups=[],clips=[],radii=0,
                    bounds=box(-1,-1,3,3),color=(186/255,224/255,1.))
        outline = dict(actual_font_sha256='fixed-face',content='桌')
        mask = GlyphWitness(0,0,1,1,b'\xff'),0,0
        ink = dict(kind='glyph',alpha=.88,opacity=1,groups=[],clips=[],color=(0.,0.,0.),
                   web_glyph_mask=mask,outline_source=outline,source=dict(actual=dict(coverage_transfer=1)))
        priors = {'scenario_masks':('directwrite-3x1',{})}

        def sample(web, native):
            sides = [dict(active=[fill,glyph],coverages=[1,1],variable=[1]) for glyph in (web,native)]
            return _opaque_backdrop_glyph_codes(sides,priors,(1/3,1/3),1.5,rasterizer='directwrite-3x1')

        self.assertEqual(sample(ink,ink),((23,28,31),(23,27,31)))
        self.assertIsNone(sample(ink,dict(ink,source=dict(actual=dict(coverage_transfer=2)))))
        partial = dict(ink,web_glyph_mask=(GlyphWitness(0,0,1,1,bytes([197])),0,0))
        self.assertEqual(sample(partial,partial),((63,77,87),(63,76,87)))
        self.assertIsNone(sample(ink,partial))
        self.assertIsNone(sample(ink,dict(ink,clips=[box(.25,0,2,2)])))

        from demo_differential.comparison import _paired_black_glyph_alpha

        def on_clear(web, native, *, white_backing=True):
            sides = [dict(active=[glyph],coverages=[1],variable=[0]) for glyph in (web,native)]
            return _paired_black_glyph_alpha(sides,priors,(1/3,1/3),1.5,
                                            white_backing=white_backing,rasterizer='directwrite-3x1')

        self.assertEqual(on_clear(ink,ink),((255,)*3,224))
        self.assertIsNone(on_clear(ink,ink,white_backing=False))
        self.assertIsNone(on_clear(ink,partial))
        self.assertIsNone(on_clear(ink,dict(ink,clips=[box(.25,0,2,2)])))

    def test_border_contour_can_use_independently_observed_opaque_interior(self):
        geometry=box(3,9,20,1)
        polygon=((4,9),(22,9),(23,10),(3,10))
        border=dict(kind='border-side',alpha=1,opacity=1,groups=[],color=(217/255,)*3,
                    bounds=geometry,polygon=polygon,identity='underline')
        side=lambda row:dict(active=[row],coverages=[1],variable=[])
        observed=((217,)*3,)*2
        original=side(border)
        self.assertEqual(_observed_opaque_border_core((original,original),observed),'underline')
        self.assertIsNone(_observed_opaque_border_core((original,original),(observed[0],(255,)*3)))
        self.assertIsNone(_observed_opaque_border_core((original,dict(original,variable=[0])),observed))
        self.assertIsNone(_observed_opaque_border_core((original,side(dict(border,groups=[('owner',.5)]))),observed))
        self.assertIsNone(_observed_opaque_border_core((original,side(dict(border,polygon=polygon[1:]))),observed))

    def test_plain_rounded_tint_requires_two_exact_independent_edge_outputs(self):
        white=dict(color=(1.,1.,1.))
        tint=dict(alpha=.04,clips=[],locked_tint_edge_witness=({(3,4):89/255},(0,0)))
        side=dict(active=[white,tint],variable=[1])
        expected=((252,)*3,(251,)*3)
        self.assertEqual(_encoded_plain_tint_edge((side,side),expected,3,4),expected[0])
        self.assertIsNone(_encoded_plain_tint_edge((side,side),(expected[0],(250,)*3),3,4))
        self.assertIsNone(_encoded_plain_tint_edge((side,side),expected,3,5))
        self.assertIsNone(_encoded_plain_tint_edge(
            (side,dict(side,active=[white,dict(tint,alpha=.06)])),expected,3,4))
        self.assertIsNone(_encoded_plain_tint_edge((side,dict(side,variable=[0,1])),expected,3,4))

    def test_select_tag_tint_edge_uses_shared_mask_at_integral_dpr(self):
        white = dict(color=(1.,)*3)
        tint = dict(alpha=.06, clips=[], locked_tint_edge_witness=({(3,4):201/255},(0,0)))
        sides = tuple(dict(active=[white,dict(tint)], variable=[1]) for _ in range(2))
        observed = ((244,)*3,(243,)*3)
        self.assertEqual(_encoded_plain_tint_edge(sides,observed,3,4),observed[0])
        for i in range(2):
            erased = list(observed)
            erased[i] = (255,)*3
            self.assertIsNone(_encoded_plain_tint_edge(sides,tuple(erased),3,4))

    def test_glyph_rounding_requires_identical_witnesses_and_exposed_ink(self):
        source=dict(font=dict(sha256='font',face_index=0,logical_pixel_size=14),display_scale=1,
                    phase=0,padding=0,bearing_x=0,bearing_y=0,coverage_width=1,coverage_height=1)
        masks={mask_identity(scalar,source):GlyphWitness(0,0,1,1,bytes([byte]))
               for scalar,byte in [('A',5),('B',4)]}
        priors={'scenario_masks':('directwrite-3x1',masks)}
        ink=dict(color=(0,0,0),kind='glyph',groups=[],alpha=.88,opacity=1)
        web=[dict(ink,web_glyph_mask=(masks[mask_identity(scalar,source)],0,0),
                  outline_source=dict(actual_font_sha256='font',content=scalar)) for scalar in 'AB']
        native=[dict(ink,bounds=box(0,0,1,1),glyph_source=(dict(content=scalar),
                     dict(atlas_source=source,byte_begin=0,byte_end=1))) for scalar in 'AB']
        sides=[dict(variable=[0,1],active=rows,coverages=[1,1]) for rows in (web,native)]
        basis={'mode':'visible-contribution','rank':1}
        rgb=((247,)*3,(249,)*3)
        self.assertEqual(_witnessed_glyph_rounding(sides,basis,rgb,priors,(.5,.5),1),(248,)*3)
        self.assertIsNone(_witnessed_glyph_rounding(sides,dict(basis,rank=2),rgb,priors,(.5,.5),1))
        self.assertIsNone(_witnessed_glyph_rounding(sides,basis,(rgb[0],(252,)*3),priors,(.5,.5),1))
        self.assertIsNone(_witnessed_glyph_rounding(sides,basis,((255,)*3,(255,)*3),priors,(.5,.5),1))
        native[1]=dict(native[1],bounds=box(1,0,1,1))
        self.assertIsNone(_witnessed_glyph_rounding(sides,basis,rgb,priors,(.5,.5),1))

        masks[mask_identity('A',source)]=GlyphWitness(0,0,1,1,bytes([255]))
        web[0]['web_glyph_mask']=(masks[mask_identity('A',source)],0,0)
        sides=[dict(variable=[0],active=rows[:1],coverages=[1]) for rows in (web,native)]
        core=((30,)*3,(31,)*3)
        self.assertEqual(_witnessed_glyph_rounding(sides,basis,core,priors,(.5,.5),1),(31,)*3)
        self.assertIsNone(_witnessed_glyph_rounding(sides,basis,(core[0],(34,)*3),priors,(.5,.5),1))

        masks[mask_identity('A',source)]=GlyphWitness(0,0,1,1,bytes([252]))
        web[0]['web_glyph_mask']=(masks[mask_identity('A',source)],0,0)
        color=tuple(channel/255 for channel in (250,173,20))
        web[0].update(color=color,alpha=1.,groups=[('identity',1.)])
        native[0].update(color=struct.unpack('<3f',struct.pack('<3f',*color)),alpha=1.)
        tint=((250,173,21),(250,174,22))
        self.assertEqual(_witnessed_glyph_rounding(sides,basis,tint,priors,(.5,.5),1),(250,174,22))
        native[0]['color']=(250/255,172/255,20/255)
        self.assertIsNone(_witnessed_glyph_rounding(sides,basis,tint,priors,(.5,.5),1))

    def test_web_outline_admits_a_subpixel_stroke_and_rejects_a_disconnected_halo(self):
        row=dict(content='I',outline_origin=(0,1),text_group=dict(font_size='1px',font_weight='400'),
                 source={'style':{'font-family':'ReferenceFont0'}})
        priors={'web_fonts':{('ReferenceFont0',400):'font'},'font:I':dict(glyph_id=1,units=1,bounds=[1,0,1.3,1],
                  contours=[[(1,0),(1.3,0),(1.3,1),(1,1),(1,0)]])}
        common=([.004]*4,(4,1),(0,0))
        self.assertTrue(_web_glyph_support(row,priors,1,[0,.3,0,0],*common))
        self.assertFalse(_web_glyph_support(row,priors,1,[0,.3,0,.05],*common))
        row['text_group']['font_weight']='600'
        with self.assertRaises(RunError):
            _web_glyph_support(row,priors,1,[0,.3,0,0],*common)

    def test_web_device_witness_groups_actual_ranges_for_a_shaped_glyph(self):
        groups = [dict(byte_begin=i, byte_end=i+1, line=0, boxes=[box(i*3,0,3,10)], advance=3,
                       font_size='10px', font_weight='400') for i in range(3)]
        node = dict(style={'font-family': 'ReferenceFont0', 'font-weight': '400'},
                    actual={'text': {'content': 'ffi', 'semantic_groups': groups}},
                    inline_text_nodes=[dict(startCharacterIndex=0, numCharacters=3)])
        glyphs = [dict(identity='text:'+str(i), source=node, kind='glyph', text_group=group, content=content,
                       outline_origin=(i*3, 8), bounds=group['boxes'][0], groups=[], clips=[],
                       color=(0,0,0), alpha=1, opacity=1)
                  for i, (group, content) in enumerate(zip(groups, 'ffi', strict=True))]
        font = {'sha256': 'font', 'face_index': 0, 'path': 'out/font.ttf'}
        priors = {'web_fonts': {('ReferenceFont0',400): 'font'}, 'font:f': {'glyph_id': 8}, 'font:i': {'glyph_id': 9}}
        with patch('demo_differential.glyph_witness._witness_receipt',
                   return_value={'runs': [{'units':1000, 'glyphs': [[0,45,900,0,0]]}]}) as proof:
            plan = browser_shaped_clusters({'fonts': [font]}, ROOT, glyphs, priors)
            self.assertEqual(proof.call_args.args[-1]['runs'],
                             [dict(font=0, text='ffi', byte_start=0, byte_end=3, right_to_left=False)])
        selection = dict(source=node, kind='fill')
        underlay, shaped = _web_shaped_layers([*glyphs[:2], selection, glyphs[2]], plan)
        self.assertIs(underlay, selection)
        self.assertEqual(shaped['content'], 'ffi')
        self.assertEqual(shaped['text_group']['byte_end'], 3)
        self.assertEqual(shaped['text_group']['advance'], 9)
        self.assertEqual(_web_glyph_source(shaped, priors)[-1], {'glyph_id': 45})
        with self.assertRaisesRegex(RunError, 'complete shaped span'):
            _web_shaped_layers(glyphs[::2], plan)
        with self.assertRaisesRegex(RunError, 'contiguous selection paint'):
            _web_shaped_layers([glyphs[0], dict(glyphs[1], color=(1,1,1)), glyphs[2]], plan)
        selected = dict(glyphs[0], color=(1,1,1), selected_text=True, selection_boxes=[box(0,0,3,10)])
        ordinary, selected = _web_shaped_layers([selected, *glyphs[1:]], plan)
        self.assertEqual(ordinary['outline_origin'], selected['outline_origin'])
        self.assertEqual(_layer_coverage(ordinary,(1.5,1.5),1), (0,False))
        self.assertEqual(_layer_coverage(selected,(1.5,1.5),1), (1,True))
        self.assertEqual(_layer_coverage(ordinary,(3.5,1.5),1), (1,True))
        self.assertEqual(_layer_coverage(selected,(3.5,1.5),1), (0,False))
        base, mark = _web_shaped_layers(glyphs, {id(node):[(0,3,'font',[(45,0,0),(46,.25,.125)])]})
        self.assertEqual(base['outline_origin'], (0,8))
        self.assertEqual(mark['outline_origin'], (2.5,6.75))
        self.assertNotEqual(base['identity'], mark['identity'])

    def test_independent_shaped_ink_rejects_erasure_from_either_side(self):
        values = synthetic()
        native, web = values[2:4]
        groups = [dict(byte_begin=i, byte_end=i+1, line=0, boxes=[box(20+i,20,1,5)], advance=1,
                       color='rgb(0, 0, 0)', font_size='14px', font_weight='400',
                       inline_ink=dict(x=20+i, right=21+i, top=20, bottom=25, baseline=25))
                  for i in range(3)]
        source = dict(font=dict(sha256='font', face_index=0, logical_pixel_size=14),
                      glyph_id=44, display_scale=1, phase=0, padding=0, bearing_x=0, bearing_y=5,
                      coverage_width=3, coverage_height=5)
        ink = dict(instance_index=2, atlas_page=0, atlas_uv=[0,0,1,1], atlas_source=source,
                   byte_begin=0, byte_end=3, line=0, color=[0,0,0,1], opacity=1, rotation_degrees=0,
                   translation=[0,0], clip=[10,10,50,40], bounds=box(20,20,3,5))
        stack = native['resources']['paint_stack']
        stack['glyph_inventory'] = [dict(content='ffi', scene_identity=dict(index=1,generation=1),
                                         ink_instances=[ink])]
        stack['commands'].append(dict(ordinal=2,kind=1,first=2,count=1,atlas_page=0))
        stack['layers'].append(dict(source_material_id='glyph:0',owner=dict(index=1,generation=1),
             fragment=dict(index=1,generation=1),publication_revision=1,in_fragment=True,in_submitted_scene=True,
             packed_index=2,kind=1,atlas_page=0,submitted_membership=[dict(command=2,instance=0)],
             actual=dict(bounds=ink['bounds'],color=ink['color'],opacity=1,translation=[0,0],clip_bounds=ink['clip']),
             role='glyph'))
        node = dict(source_material_id='text:1',node_type=3,node_name='#text',style={},
                    actual=dict(clips=[],text=dict(content='ffi',semantic_groups=groups)),
                    paint_order=1,layout_ordinal=1,composition_group_path=[],bounds=ink['bounds'],layout_text='ffi')
        web['resources']['paint_stack']['layers'].append(node)
        mask = GlyphWitness(0,-5,3,5,b'\xff'*15)
        priors = dict(web_shaped_clusters={id(node):[(0,3,'font',[(44,0,0)])]},
                      web_masks=('fontations-skia-a8',{('font','ffi',44,14,0):mask}),
                      scenario_masks=('fontations-skia-a8',{mask_identity('ffi',source):mask}))
        image = bytearray(values[4][0][0])
        for y in range(20,25):
            start = (y*80+20)*4
            image[start:start+12] = bytes((0,0,0,255))*3
        values[4][:] = [(bytes(image),(80,60))]*2
        self.assertEqual(_layered_context(*values,glyph_priors=priors)[0], [])
        erased = bytearray(image)
        start = (22*80+21)*4
        erased[start:start+4] = b'\xff'*4
        for side in (0,1):
            values[4][side] = (bytes(erased),(80,60))
            failures,_ = _layered_context(*values,glyph_priors=priors)
            self.assertTrue(any(row['category']=='typography' for row in failures), failures)
            values[4][side] = (bytes(image),(80,60))
        for group in groups:
            group['inline_ink']['baseline'] += 1
        failures,_ = _layered_context(*values,glyph_priors=priors)
        self.assertTrue(any(row.get('side') == 0 and 'pixel' in row for row in failures), failures)

    def test_web_svg_transition_uses_pinned_path_and_observed_phase(self):
        from demo_differential.comparison import _stationary_web_svg, _web_svg_aa_is_bounded
        from demo_differential.formal_icon_source import resource, single_path_for_glyph

        entry,_,_,cmap=resource('DownOutlined')
        glyph=cmap[entry['layers'][0]['codepoint']]
        path,rule,view_box=single_path_for_glyph(glyph,include_view_box=True)
        source=dict(node_name='path',ancestry=[1,2,3],style={'fill-rule':rule},actual={'attributes':{'d':path}})
        svg=dict(node_name='svg',style={},actual={'attributes':{'viewBox':view_box}})
        owner=dict(node_name='SPAN',style={},actual={'attributes':{'role':'img','aria-label':'down'}})
        nodes={1:source,2:svg,3:owner}
        web=dict(formal_svg=True,svg_viewport=box(5,7,12,12),svg_view_box=view_box,source=source)
        self.assertEqual(_stationary_web_svg(web,nodes,1.5),((glyph,18,2,2),7,10))
        self.assertIsNone(_stationary_web_svg(dict(web,svg_viewport=box(5.1,7,12,12)),nodes,1.5))
        source['actual']['attributes']['d']='M0 0H10V10Z'
        self.assertIsNone(_stationary_web_svg(web,nodes,1.5))
        source['actual']['attributes']['d']=path
        svg['style']['clip-path']='inset(1px)'
        self.assertIsNone(_stationary_web_svg(web,nodes,1.5))

        # Independent thin ink remains valid with no 50 percent contour in the crop.
        outline=(GlyphWitness(0,0,4,1,bytes((3,1,0,0))),20,30)
        extent=([.01]*4,(4,1),(20,30))
        self.assertTrue(_web_svg_aa_is_bounded(outline,[.2,.1,.2,0],*extent))
        self.assertFalse(_web_svg_aa_is_bounded(outline,[.2,.1,.2,.2],*extent))

    def test_stationary_official_svg_uses_independent_ink_instead_of_atlas_padding(self):
        from demo_differential.comparison import _bind_stationary_svg_support
        from demo_differential.formal_icon_source import resource, single_path_for_glyph
        from demo_differential.glyph_witness import layout_icon_key, place_layout_icon

        entry,_,manifest,cmap=resource('LoadingOutlined')
        glyph=cmap[entry['layers'][0]['codepoint']]
        face=dict(logical_pixel_size=2,sha256=manifest['outline_container_sha256'],face_index=0,
                  source='bundled-icon',raster_policy={'rasterizer':'skia-svg-a8'})
        source=dict(font=face,glyph_id=glyph,display_scale=1,svg_viewport_origin=True,svg_layout_snap=True,
                    phase=0,phase_y=0,padding=1,bearing_x=0,bearing_y=0,coverage_width=2,coverage_height=2)
        ink=dict(atlas_source=source,rotation_degrees=0)
        key=layout_icon_key(ink)
        self.assertEqual(key,(glyph,2,0,0))
        masks={key:GlyphWitness(0,0,2,2,bytes((0,255,0,0)))}
        bounds=box(4,6,4,4)
        placement=place_layout_icon(masks,ink,bounds,1)
        self.assertEqual(placement,(masks[key],5,7))
        row=dict(bounds=bounds,kind='glyph',native_glyph_mask=placement)
        self.assertEqual(_layer_coverage(row,(4.5,6.5),1),(0,False))
        self.assertEqual(_layer_coverage(row,(5.5,7.5),1),(0,False))
        self.assertEqual(_layer_coverage(row,(6.5,7.5),1),(1,True))
        path,fill,view_box=single_path_for_glyph(glyph,include_view_box=True)
        row['glyph_source']=(dict(kind='icon-font'),ink)
        web=dict(kind='glyph',formal_svg=True,bounds=bounds,svg_viewport=box(5,7,2,2),svg_view_box=view_box,
                 source=dict(actual=dict(attributes=dict(d=path)),style={'fill-rule':fill},ancestry=[25]))
        nodes={25:{'style':{'transform':'matrix(1, 0, 0, 1, 0, 0)'}}}
        _bind_stationary_svg_support([web],[row],nodes,1)
        self.assertEqual(_layer_coverage(web,(5.5,7.5),1),(1,True))
        self.assertEqual(_layer_coverage(web,(4.5,9.5),1),(0,False))
        web.pop('web_svg_support')
        nodes[25]['style']['transform']='matrix(0, 1, -1, 0, 0, 0)'
        _bind_stationary_svg_support([web],[row],nodes,1)
        self.assertNotIn('web_svg_support',web)
        self.assertIsNone(place_layout_icon(masks,ink,box(4.25,6,4,4),1))
        self.assertIsNone(place_layout_icon(masks,ink,box(4,6,4,5),1))
        ink['rotation_degrees']=90
        self.assertIsNone(place_layout_icon(masks,ink,bounds,1))
        ink['rotation_degrees']=0
        source['svg_layout_snap']=False
        self.assertIsNone(place_layout_icon(masks,ink,bounds,1))

    def test_fractional_svg_mask_origin_requires_the_actual_opacity_layer_member(self):
        from demo_differential.comparison import _observed_svg_viewport

        bounds = box(451.171875,121,14,14)
        svg = dict(actual=dict(bounds=bounds))
        member = dict(actual=dict(attributes={'role':'img','aria-label':'loading'}))
        proof = dict(source='Chromium LayerTree.snapshotCommandLog',path=70,layer_id='12',command=8,
                     bounds=bounds,viewport=box(451,121,14,14))
        surface = dict(source='Chromium LayerTree',owner=65,member=31,member_layer='12',extent=[260,34],svg_paint=proof)
        nodes = {69:svg,31:member,65:{'opacity_surface':surface}}
        row = dict(source=dict(ancestry=[70,69,31,66,65]),svg_view_box='0 0 1024 1024',
                   svg_viewport=box(371.171875,105,14,14))
        self.assertEqual(_observed_svg_viewport(row,nodes),(box(371,105,14,14),None))
        self.assertEqual(row['svg_viewport']['x'],371.171875)
        proof['layer_id'] = '11'
        self.assertIsNone(_observed_svg_viewport(row,nodes))
        proof['layer_id'] = '12'
        proof['viewport'] = box(452,121,14,14)
        self.assertIsNone(_observed_svg_viewport(row,nodes))

    def test_svg_subpixel_phases_keep_the_submitted_raster_mode(self):
        from demo_differential.formal_icon_source import resource
        from demo_differential.glyph_witness import layout_icon_key, place_layout_icon

        entry, _, manifest, cmap = resource('SearchOutlined')
        glyph = cmap[entry['layers'][0]['codepoint']]
        face = dict(logical_pixel_size=2, sha256=manifest['outline_container_sha256'], face_index=0,
                    source='bundled-icon', raster_policy={'rasterizer':'skia-svg-a8'})
        source = dict(font=face, glyph_id=glyph, display_scale=1, svg_viewport_origin=True,
                      svg_layout_snap=False, phase=0, phase_y=0, padding=1, bearing_x=0, bearing_y=0,
                      coverage_width=2, coverage_height=2)
        ink = dict(atlas_source=source, rotation_degrees=0)
        key = layout_icon_key(ink)
        self.assertEqual(key, (glyph, 2, 0, 0, False))
        mask = GlyphWitness(0, 0, 2, 2, bytes((0, 252, 0, 0)))
        masks = {key: mask}
        self.assertEqual(place_layout_icon(masks, ink, box(4, 6, 4, 4), 1), (mask, 5, 7))
        source.update(phase=1, phase_y=2, coverage_width=3, coverage_height=3)
        fractional_key = layout_icon_key(ink)
        self.assertEqual(fractional_key, (glyph, 2, 1, 2, False))
        fractional_mask = GlyphWitness(0, 0, 3, 3, bytes((0, 252, 0, 0, 0, 0, 0, 0, 0)))
        masks[fractional_key] = fractional_mask
        self.assertEqual(place_layout_icon(masks, ink, box(4, 6, 5, 5), 1), (fractional_mask, 5, 7))
        self.assertIsNone(place_layout_icon(masks, ink, box(4, 6, 4, 5), 1))
        source['phase'] = 4
        self.assertIsNone(layout_icon_key(ink))
        source['phase'] = 0
        source.pop('svg_layout_snap')
        self.assertIsNone(layout_icon_key(ink))

    def test_white_backing_svg_compares_both_raster_encodings(self):
        from demo_differential.comparison import _white_backing_svg_codes

        web_shape = GlyphWitness(0, 0, 2, 1, bytes((252, 0))), 12, 7
        native_shape = GlyphWitness(0, 0, 2, 1, bytes((252, 0))), 12, 7
        fill = dict(kind='fill', color=(1, 1, 1), alpha=1, opacity=1, groups=[])
        ink = dict(kind='glyph', color=(0, 0, 0), alpha=.88, opacity=1, groups=[])
        web = dict(ink, web_svg_outline=web_shape, web_svg_support=native_shape)
        native = dict(ink, native_glyph_mask=native_shape)
        sides = [dict(active=[fill, row], variable=[1], coverages=[1, 1]) for row in (web, native)]
        self.assertEqual(_white_backing_svg_codes(sides, 12, 7), ((34,)*3, (33,)*3))
        self.assertIsNone(_white_backing_svg_codes(sides, 13, 7))
        covered = dict(fill, kind='shadow', color=(0, 0, 0), alpha=.02)
        sides[1] = dict(active=[covered, fill, native], variable=[2], coverages=[1, 1, 1])
        self.assertEqual(_white_backing_svg_codes(sides, 12, 7), ((34,)*3, (33,)*3))
        sides[0]['coverages'][0] = .5
        self.assertIsNone(_white_backing_svg_codes(sides, 12, 7))
        sides[0]['coverages'][0] = 1
        native['alpha'] = .87
        self.assertIsNone(_white_backing_svg_codes(sides, 12, 7))
        native['alpha'] = .88
        native['native_glyph_mask'] = GlyphWitness(0, 0, 2, 1, bytes((251, 0))), 12, 7
        self.assertIsNone(_white_backing_svg_codes(sides, 12, 7))

    def test_inline_svg_codes_require_the_formal_viewport_and_white_backing(self):
        from demo_differential.comparison import _inline_svg_codes

        placement = GlyphWitness(0, 0, 19, 18, bytes((100,))*19*18), 12, 7
        white = dict(kind='fill',color=(1,)*3,alpha=1,opacity=1,groups=[])
        material = dict(kind='glyph',color=(0,)*3,alpha=.32,opacity=1,groups=[])
        source = dict(glyph_id=3, phase=2, phase_y=0, svg_layout_snap=False,
                      font={'logical_pixel_size': 12}, display_scale=1.5)
        web = dict(material,formal_svg=True,web_svg_support=placement)
        native = dict(material,native_glyph_mask=placement,glyph_source=({},dict(atlas_source=source)))
        sides = [dict(active=[white,row],variable=[1],coverages=[1,.4]) for row in (web,native)]
        shades = bytearray([255]*21*18)
        shades[1] = 211
        def palette(alpha):
            self.assertEqual(alpha, .32)
            return {100: 223}
        control = {(3, 18, (2, 0), struct.pack('<f', .32)): (bytes(shades), 21, 18, (1, 0))}
        self.assertEqual(_inline_svg_codes(sides, control, palette, 12, 7), ((211,)*3, (223,)*3))
        self.assertIsNone(_inline_svg_codes(sides, control, palette, 33, 7))
        sides[0]['coverages'][0] = .5
        self.assertIsNone(_inline_svg_codes(sides, control, palette, 12, 7))
        sides[0]['coverages'][0] = 1
        source['phase_y'] = 1
        self.assertIsNone(_inline_svg_codes(sides, control, palette, 12, 7))
        source['phase_y'] = 0
        native['alpha'] = .3
        self.assertIsNone(_inline_svg_codes(sides, control, palette, 12, 7))

        native['alpha'] = .32
        svg_box = box(8,4,12,12)
        receipt = dict(source='Chromium LayerTree.snapshotCommandLog',layer_id='5',owner=45,
                       command=8,alpha=82,viewport=svg_box)
        web['source'] = dict(actual={'bounds':svg_box},ancestry=[46,45],isolated_svg_surface=receipt)
        web['groups'] = [('45',1)]
        self.assertIsNone(_inline_svg_codes(sides,control,palette,12,7))
        shades[1] = 212
        control[(*next(iter(control)),True)] = bytes(shades),21,18,(1,0)
        self.assertEqual(_inline_svg_codes(sides,control,palette,12,7),((212,)*3,(223,)*3))
        web['groups'] = [('45',.7)]
        self.assertIsNone(_inline_svg_codes(sides,control,palette,12,7))
        web['groups'] = [('45',1)]
        receipt['owner'] = 44
        self.assertIsNone(_inline_svg_codes(sides,control,palette,12,7))

    def test_chip_backing_svg_requires_same_placed_mask_and_full_tint(self):
        from demo_differential.comparison import _chip_backing_svg_codes

        web_mask = GlyphWitness(0, 0, 2, 1, bytes((20, 255))), 12, 7
        native_mask = GlyphWitness(0, 0, 2, 1, bytes((20, 254))), 12, 7
        white = dict(kind='fill', color=(1, 1, 1), alpha=1, opacity=1, groups=[])
        tint = dict(white, color=(0, 0, 0), alpha=.06)
        ink = dict(kind='glyph', color=(0, 0, 0), opacity=1, groups=[])
        web = dict(ink, alpha=.45, web_svg_outline=web_mask, web_svg_support=native_mask)
        native = dict(ink, alpha=.44999998807907104, native_glyph_mask=native_mask)
        sides = [dict(active=[white, dict(tint), row], variable=[2], coverages=[1, 1, .04])
                 for row in (web, native)]
        self.assertEqual(_chip_backing_svg_codes(sides, 12, 7), ((231,)*3, (232,)*3))
        self.assertIsNone(_chip_backing_svg_codes(sides, 13, 7))
        sides[1]['coverages'][1] = .5
        self.assertIsNone(_chip_backing_svg_codes(sides, 12, 7))
        sides[1]['coverages'][1] = 1
        sides[1]['active'][1]['alpha'] = .04
        self.assertIsNone(_chip_backing_svg_codes(sides, 12, 7))
        sides[1]['active'][1]['alpha'] = .06
        native['groups'] = [('parent', .5)]
        self.assertIsNone(_chip_backing_svg_codes(sides, 12, 7))

    def test_shadow_over_svg_replays_both_masks_and_each_native_shadow_in_order(self):
        from demo_differential.comparison import _encoded_shadow_over_svg

        web_mask = GlyphWitness(0, 0, 1, 1, bytes((222,))), 12, 7
        native_mask = GlyphWitness(0, 0, 1, 1, bytes((222,))), 12, 7
        white = dict(kind='fill', color=(1, 1, 1), alpha=1, opacity=1, groups=[])
        ink = dict(kind='glyph', color=(0, 0, 0), alpha=.25, opacity=1, groups=[])
        web = dict(ink, web_svg_outline=web_mask, web_svg_support=native_mask)
        native = dict(ink, identity='submitted-icon', native_glyph_mask=native_mask)
        web_alpha = bytes((12,)), 1, 1, (12, 7)
        group = (object(), 2, web_alpha)
        native_source = (bytes((5,)), bytes((10,))), 1, 1, (12, 7)
        web_shadow = dict(kind='shadow', bound_shadow_pair=group)
        native_shadow = dict(web_shadow, native_shadow_sources=native_source,
                             native_shadow_clip_chain=[box(11, 6, 3, 3)])
        sides = [dict(active=[white, row, dict(shadow), shadow], variable=[1, 2, 3], coverages=[1, .8, .5, .5])
                 for row, shadow in ((web, web_shadow), (native, native_shadow))]
        observed = ((190,)*3, (187,)*3)
        self.assertEqual(_encoded_shadow_over_svg(sides, observed, 12, 7), (observed[0], 'submitted-icon'))
        self.assertIsNone(_encoded_shadow_over_svg(sides, ((191,)*3, observed[1]), 12, 7))
        self.assertIsNone(_encoded_shadow_over_svg(sides, (observed[0], (188,)*3), 12, 7))
        shadow_only = ((243,)*3, (240,)*3)
        self.assertIsNone(_encoded_shadow_over_svg(sides, shadow_only, 12, 7))
        weak = GlyphWitness(0, 0, 1, 1, bytes((1,))), 12, 7
        web.update(web_svg_outline=weak,web_svg_support=weak)
        native['native_glyph_mask'] = weak
        self.assertEqual(_encoded_shadow_over_svg(sides, shadow_only, 12, 7), (shadow_only[0], None))
        native['native_glyph_mask'] = native_mask
        web.update(web_svg_outline=web_mask,web_svg_support=native_mask)
        native_shadow['native_shadow_clip_chain'] = [box(12.5, 7, 2, 2)]
        self.assertIsNone(_encoded_shadow_over_svg(sides, observed, 12, 7))

    def test_zero_ink_svg_guard_requires_both_masks_and_exact_shadow_replay(self):
        from demo_differential.comparison import _encoded_shadow_over_svg

        point = (12,7)
        zero_mask = GlyphWitness(0,0,1,1,b'\x00'),*point
        ink_mask = GlyphWitness(0,0,1,1,b'\x08'),*point
        white = dict(kind='fill',color=(1,)*3,alpha=1,opacity=1,groups=[],clips=[],radii=0,
                     bounds=box(8,4,14,16))
        svg = dict(kind='glyph',clips=[],web_svg_outline=zero_mask,web_svg_support=zero_mask)
        group = object(),2,(bytes([12]),1,1,point)
        shadow = dict(kind='shadow',bound_shadow_pair=group)
        native_shadow = dict(shadow,native_shadow_sources=((bytes([5]),bytes([10])),1,1,point),
                             native_shadow_clip_chain=[])
        sides = (dict(active=[white,svg,shadow,shadow],variable=[1,2,3],coverages=[1,0,.5,.5]),
                 dict(active=[white,native_shadow,native_shadow],variable=[1,2],coverages=[1,.5,.5]))
        observed = (243,)*3,(240,)*3
        self.assertEqual(_encoded_shadow_over_svg(sides,observed,*point),(observed[0],None))
        self.assertIsNone(_encoded_shadow_over_svg(sides,((225,)*3,observed[1]),*point))
        self.assertIsNone(_encoded_shadow_over_svg(sides,(observed[0],(225,)*3),*point))
        svg['web_svg_support'] = ink_mask
        self.assertIsNone(_encoded_shadow_over_svg(sides,observed,*point))
        del svg['web_svg_support']
        self.assertIsNone(_encoded_shadow_over_svg(sides,observed,*point))

    def test_d3d12_overlapping_black_fills_require_both_measured_edges(self):
        from demo_differential.comparison import _encoded_d3d12_black_fills

        point = (0,0)
        shape = dict(kind='fill',opacity=1,groups=[],clips=[],bounds=box(0,0,8,20))
        backing = dict(shape,alpha=1,radii=0,color=(1,)*3)
        mask = ({point:185/255},point)
        tints = [dict(shape,alpha=alpha,radii=4,color=(0,)*3,locked_tint_edge_witness=mask)
                 for alpha in (.04,.5)]
        other = [dict(row) for row in tints]
        sides = [dict(active=[backing,*rows],coverages=[1,.75,.75]) for rows in (tints,other)]
        observed = (157,)*3,(159,)*3
        self.assertEqual(_encoded_d3d12_black_fills(sides,observed,*point),observed[0])
        self.assertIsNone(_encoded_d3d12_black_fills(sides,(observed[0],(255,)*3),*point))
        other[1]['clips'] = [box(.25,0,8,20)]
        self.assertIsNone(_encoded_d3d12_black_fills(sides,observed,*point))
        other[1]['clips'] = []
        other[0]['locked_tint_edge_witness'] = ({point:184/255},point)
        self.assertIsNone(_encoded_d3d12_black_fills(sides,observed,*point))

    def test_placeholder_caret_compares_the_two_actual_source_orders(self):
        from demo_differential.comparison import _placeholder_caret_rgb8

        support = GlyphWitness(0, -1, 1, 1, bytes((6,))), 12, 8
        common = dict(opacity=1, groups=[], clips=[])
        fill = dict(common, kind='fill', color=(1,)*3, alpha=1, bounds=box(8, 4, 14, 16), radii=0)
        caret = dict(common, kind='caret', color=(0,)*3, bounds=box(12, 4, 1, 10), caret_paint_bounds=True)
        web_caret = dict(caret, alpha=224/255)
        native_caret = dict(caret, alpha=.88)
        glyph = dict(common, kind='glyph', color=(0,)*3, alpha=.25)
        web_ink = dict(glyph, web_glyph_mask=support, outline_source=dict(content='输', actual_font_sha256='font'))
        native_ink = dict(glyph, native_glyph_mask=support,
                          source=dict(actual=dict(coverage_transfer=2)),
                          glyph_source=(dict(content='输'), dict(byte_begin=0, byte_end=3,
                                             atlas_source=dict(font=dict(sha256='font')))))
        sides = [dict(active=[fill, web_caret, web_ink], coverages=[1, 1, 1]),
                 dict(active=[fill, native_ink, native_caret], coverages=[1, 1, 1])]
        self.assertEqual(_placeholder_caret_rgb8(sides, 12, 7), ((30,)*3, (31,)*3))
        self.assertIsNone(_placeholder_caret_rgb8(sides, 13, 7))
        native_ink['source']['actual']['coverage_transfer'] = 0
        self.assertIsNone(_placeholder_caret_rgb8(sides, 12, 7))
        native_ink['source']['actual']['coverage_transfer'] = 2
        native_caret['clips'] = [box(12.5, 4, 2, 10)]
        self.assertIsNone(_placeholder_caret_rgb8(sides, 12, 7))
        native_caret['clips'] = []
        sides[1]['active'][1:] = [native_caret, native_ink]
        self.assertIsNone(_placeholder_caret_rgb8(sides, 12, 7))

        support = GlyphWitness(0,0,2,1,bytes((10,226))),18,8
        web_ink['web_glyph_mask'] = native_ink['native_glyph_mask'] = support
        native_ink['source']['actual']['coverage_transfer'] = 1
        sides[1]['active'][1:] = [native_ink, native_caret]
        self.assertEqual(_placeholder_caret_rgb8(sides,18,8,dpr=1.5),((30,)*3,(31,)*3))
        self.assertEqual(_placeholder_caret_rgb8(sides,19,8,dpr=1.5),((111,)*3,(112,)*3))
        web_caret['alpha'] = 128/255
        native_caret['alpha'] = .5
        self.assertEqual(_placeholder_caret_rgb8(sides,18,8,dpr=1.5),((126,)*3,(127,)*3))
        self.assertIsNone(_placeholder_caret_rgb8(sides,20,8,dpr=1.5))
        native_caret['clips'] = [box(12,4,1,10)]
        self.assertIsNone(_placeholder_caret_rgb8(sides,19,8,dpr=1.5))
        native_caret['clips'] = []
        native_ink['native_glyph_mask'] = GlyphWitness(0,0,2,1,b'\x00\x00'),18,8
        self.assertIsNone(_placeholder_caret_rgb8(sides,19,8,dpr=1.5))

    def test_shadow_over_root_glyph_requires_matching_placed_ink_and_encoded_pixels(self):
        from demo_differential.comparison import _encoded_shadow_over_root_glyph

        support = GlyphWitness(0, -1, 1, 1, bytes((255,))), 12, 8
        glyph = dict(kind='glyph', color=(0, 0, 0), alpha=.88, opacity=1, groups=[], clips=[])
        web = dict(glyph, web_glyph_mask=support, outline_source=dict(content='可', actual_font_sha256='font'))
        native = dict(glyph, identity='submitted-glyph', native_glyph_mask=support,
                      source=dict(actual=dict(coverage_transfer=2)),
                      glyph_source=(dict(content='可'), dict(byte_begin=0, byte_end=3,
                                         atlas_source=dict(font=dict(sha256='font')))))
        group = (object(), 2, (bytes((8,)), 1, 1, (12, 7)))
        web_shadow = dict(kind='shadow', bound_shadow_pair=group)
        native_shadow = dict(web_shadow, native_shadow_sources=((bytes((5,)), bytes((10,))), 1, 1, (12, 7)),
                             native_shadow_clip_chain=[box(11, 6, 3, 3)])
        sides = [dict(active=[row, dict(shadow), shadow], variable=[0, 1, 2], coverages=[1, .2, .5])
                 for row, shadow in ((web, web_shadow), (native, native_shadow))]
        observed = (30,)*3, (29,)*3
        witness = _encoded_shadow_over_root_glyph

        self.assertEqual(witness(sides, observed, 12, 7), (observed[0], 'submitted-glyph'))
        native['source']['actual']['coverage_transfer'] = 0
        self.assertIsNone(witness(sides, observed, 12, 7))
        native['source']['actual']['coverage_transfer'] = 2
        self.assertIsNone(witness(sides, ((247,)*3, observed[1]), 12, 7))
        self.assertIsNone(witness(sides, (observed[0], (240,)*3), 12, 7))
        self.assertIsNone(witness(sides, observed, 12, 8))
        native['clips'] = [box(12.25, 7, 1, 1)]
        self.assertIsNone(witness(sides, observed, 12, 7))
        native['clips'] = []
        web['outline_source']['content'] = '前'
        self.assertIsNone(witness(sides, observed, 12, 7))
        web['outline_source']['content'] = '可'
        web['groups'] = [('parent', .5)]
        self.assertIsNone(witness(sides, observed, 12, 7))

    def test_d3d12_ordered_shadow_requires_each_encoding_and_the_whole_readback(self):
        from demo_differential.comparison import _witnessed_d3d12_ordered_shadows

        def pixel(gray):
            return bytes((gray, gray, gray, 255))

        full = [252]
        combined = (2, (bytes([6]),1,1,(0,0)), lambda background: (pixel(full[0]), 1, 1, (0, 0)))
        ordered = (lambda: (bytes([3]), bytes([1])), lambda: (pixel(253), pixel(254)), 1, 1, (0, 0))
        shadow = dict(d3d12_shadow_backdrop=combined, d3d12_ordered_shadow_sources=ordered,
                      d3d12_shadow_domain=(bytes([1]), 1, 1, (0, 0)))
        sides = [dict(active=[shadow, shadow], variable=[0, 1], coverages=[.1, .2]) for _ in range(2)]
        observed = ((251,)*3, (252,)*3)
        self.assertEqual(_witnessed_d3d12_ordered_shadows(sides, observed, 0, 0, 1.5, None), ((251,)*3, None))
        self.assertIsNone(_witnessed_d3d12_ordered_shadows(sides, ((252,)*3, observed[1]), 0, 0, 1.5, None))
        shadow['d3d12_clear_shadow_prefix_bottom'] = 2
        composited = (249,)*3,observed[1]
        self.assertEqual(_witnessed_d3d12_ordered_shadows(sides, composited, 0, 0, 1.5, None), (composited[0],None))
        self.assertIsNone(_witnessed_d3d12_ordered_shadows(sides, observed, 0, 0, 1.5, None))
        shadow['d3d12_clear_shadow_prefix_bottom'] = 1
        self.assertEqual(_witnessed_d3d12_ordered_shadows(sides, observed, 0, 0, 1.5, None), (observed[0],None))
        full[0] = 253
        self.assertIsNone(_witnessed_d3d12_ordered_shadows(sides, observed, 0, 0, 1.5, None))

    def test_d3d12_shadow_over_verified_ink_outside_the_prefix_clips(self):
        from demo_differential.comparison import _witnessed_d3d12_ordered_shadows

        transmission = bytes([247,247,247,255])
        group = (3, (bytes([8]),1,1,(0,0)), lambda backdrop: (transmission,1,1,(0,0)))
        ordered = (lambda: (bytes([7]),bytes([0]),bytes([2])), lambda: (transmission,), 1, 1, (0,0))
        shadow = dict(d3d12_shadow_backdrop=group,d3d12_ordered_shadow_sources=ordered,
                      d3d12_shadow_domain=(bytes([1]),1,1,(0,0)),
                      d3d12_clear_shadow_prefix_bottom=-1,d3d12_shadow_prefix_clips=((-20,-1,-1,5),))
        fill = dict(kind='fill',color=(1,)*3,alpha=1,opacity=1,groups=[],clips=[],bounds=box(0,0,2,2),radii=0)
        support = (GlyphWitness(0,0,21,21,bytes([34])*441),0,0)
        glyph = dict(kind='glyph',color=(0,)*3,alpha=.88,opacity=1,groups=[],clips=[])
        web = dict(glyph,formal_svg=True,web_svg_support=support,web_svg_outline=support)
        native = dict(glyph,identity='verified-ink',native_glyph_mask=support,
                      glyph_source=({}, dict(atlas_source=dict(phase=0, phase_y=0, glyph_id=5, svg_layout_snap=False,
                                                              font={'logical_pixel_size': 14}, display_scale=1.5))))
        control = (bytes((95,))*441, 21, 21, (0, 0))
        priors = dict(inline_svg_controls={(5, 21, (0, 0), struct.pack('<f', .88)): control})
        sides = [dict(active=[fill,ink,shadow,shadow,shadow],variable=[1,2,3,4],coverages=[1,1,.5,.5,.5])
                 for ink in (web,native)]
        observed = (92,)*3,(37,)*3
        def witness(sides, observed, x, y, dpr, priors):
            return _witnessed_d3d12_ordered_shadows(sides, observed, x, y, dpr, priors, svg_palette=lambda opacity: {34: 38})
        self.assertEqual(witness(sides, observed, 0, 0, 1.5, priors), (observed[0], 'verified-ink'))
        self.assertIsNone(witness(sides,((91,)*3,observed[1]),0,0,1.5,priors))
        self.assertIsNone(witness(sides,(observed[0],(38,)*3),0,0,1.5,priors))
        self.assertIsNone(witness(sides,observed,0,0,1.5,None))
        native['clips'] = [box(.25,0,2,2)]
        self.assertIsNone(witness(sides,observed,0,0,1.5,priors))
        native['clips'] = []
        shadow['d3d12_shadow_prefix_clips'] = ((-20,-1,-.5,5),)
        self.assertIsNone(witness(sides,observed,0,0,1.5,priors))
        del shadow['d3d12_shadow_prefix_clips']
        self.assertIsNone(witness(sides,observed,0,0,1.5,priors))

    def test_d3d12_shadow_composites_only_submitted_transparent_prefix_ink(self):
        from demo_differential.comparison import _witnessed_d3d12_ordered_shadows as witness
        from demo_differential.shape_witness import _shadow_prefix_text_members

        transmission = bytes([247,247,247,255])
        combined = (3,(bytes([8]),1,1,(0,0)),lambda backdrop:(transmission,1,1,(0,0)))
        sources = (lambda:(bytes([7]),bytes([0]),bytes([2])),lambda:(transmission,),1,1,(0,0))
        shadow = dict(d3d12_shadow_backdrop=combined,d3d12_ordered_shadow_sources=sources,
                      d3d12_shadow_domain=(bytes([1]),1,1,(0,0)))
        fill = dict(kind='fill',color=(1,)*3,alpha=1,opacity=1,groups=[])
        glyph = dict(kind='glyph',color=(0,)*3,alpha=.25,opacity=1,groups=[])
        web = dict(glyph,source={'backend_node_id':42})
        native = dict(glyph,identity='verified-ink')
        sides = [dict(active=[fill,ink,shadow,shadow,shadow],variable=[1,2,3,4],coverages=[1,.25,.5,.5,.5])
                 for ink in (web,native)]
        observed = (238,)*3,(237,)*3
        clip = (0,0,2,2)
        member = dict(node=42,command=5,alpha=64)
        with patch('demo_differential.comparison._paired_black_glyph_alpha',return_value=((255,)*3,10)):
            self.assertIsNone(witness(sides,observed,0,0,1.5,None))
            shadow['d3d12_shadow_prefix_text'] = _shadow_prefix_text_members({'prefix_text_members':[member]},(clip,))
            self.assertEqual(witness(sides,observed,0,0,1.5,None),(observed[0],'verified-ink'))
            for changed in (((239,)*3,observed[1]),(observed[0],(238,)*3)):
                self.assertIsNone(witness(sides,changed,0,0,1.5,None))
            shadow['d3d12_shadow_backdrop'] = (3,(bytes([7]),1,1,(0,0)),combined[2])
            self.assertIsNone(witness(sides,observed,0,0,1.5,None))
            shadow['d3d12_shadow_backdrop'] = combined
            for clips in (((clip,dict(member,node=43)),),((clip,dict(member,alpha=63)),),
                          (((.5,0,2,2),member),),((clip,member),(clip,None))):
                shadow['d3d12_shadow_prefix_text'] = clips
                self.assertIsNone(witness(sides,observed,0,0,1.5,None))
        with self.assertRaisesRegex(ProtocolError,'shadow prefix text command'):
            _shadow_prefix_text_members({'prefix_text_members':[dict(member,command=9)]},(clip,))

    def test_d3d12_shadow_over_svg_uses_the_observed_surface_and_checks_each_pixel(self):
        from demo_differential.comparison import _witnessed_d3d12_ordered_shadows as witness

        transmission = bytes((247, 247, 247, 255))
        group = (3, (bytes((8,)), 1, 1, (0, 0)), lambda backdrop: (transmission, 1, 1, (0, 0)))
        ordered = (lambda: (bytes((7,)), bytes((0,)), bytes((2,))), lambda: (transmission,), 1, 1, (0, 0))
        shadow = dict(d3d12_shadow_backdrop=group, d3d12_ordered_shadow_sources=ordered,
                      d3d12_shadow_domain=(bytes((1,)), 1, 1, (0, 0)))
        fill = dict(kind='fill', color=(1,)*3, alpha=1, opacity=1, groups=[], clips=[],
                    bounds=box(0, 0, 2, 2), radii=0, source={'backend_node_id': 5})
        mask = (GlyphWitness(0, 0, 1, 1, bytes((128,))), 0, 0)
        glyph = dict(kind='glyph', color=(0,)*3, alpha=.3, opacity=1, groups=[], clips=[])
        web = dict(glyph, formal_svg=True, web_svg_outline=mask, web_svg_support=mask, source={'backend_node_id': 7})
        native = dict(glyph, identity='actual-svg', native_glyph_mask=mask)
        sides = [dict(active=[fill, ink, shadow, shadow, shadow], variable=[1, 2, 3, 4],
                      coverages=[1, .5, .5, .5, .5]) for ink in (web, native)]

        def palette(opacity):
            self.assertEqual(opacity, .3)
            return {128: 218}

        separate = (210,)*3, (211,)*3
        same_layer = (209,)*3, (211,)*3
        shadow['d3d12_clear_shadow_prefix_bottom'] = 2
        self.assertEqual(witness(sides, separate, 0, 0, 1.5, None, svg_palette=palette), (separate[0], 'actual-svg'))
        self.assertIsNone(witness(sides, same_layer, 0, 0, 1.5, None, svg_palette=palette))
        del shadow['d3d12_clear_shadow_prefix_bottom']
        self.assertIsNone(witness(sides, same_layer, 0, 0, 1.5, None, svg_palette=palette))
        for member in ((6, 77, box(0, 0, 2, 2)), (5, 76, box(0, 0, 2, 2)), (5, 77, box(.2, 0, 2, 2))):
            shadow['d3d12_shadow_svg_prefix'] = {7: member}
            self.assertIsNone(witness(sides, same_layer, 0, 0, 1.5, None, svg_palette=palette))
        shadow['d3d12_shadow_svg_prefix'] = {7: (5, 77, box(0, 0, 2, 2))}
        self.assertEqual(witness(sides, same_layer, 0, 0, 1.5, None, svg_palette=palette),
                         (same_layer[0], 'actual-svg'))
        for erased in (((247,)*3, same_layer[1]), (same_layer[0], (247,)*3)):
            self.assertIsNone(witness(sides, erased, 0, 0, 1.5, None, svg_palette=palette))
        native['clips'] = [box(.2, 0, 2, 2)]
        self.assertIsNone(witness(sides, same_layer, 0, 0, 1.5, None, svg_palette=palette))

    def test_ordered_shadow_requires_independent_blank_svg_before_using_white_backing(self):
        from demo_differential.comparison import _witnessed_d3d12_ordered_shadows

        transmission = bytes((247,247,247,255))
        group = (3,(b'\x08',1,1,(0,0)),lambda backdrop:(transmission,1,1,(0,0)))
        ordered = (lambda:(b'\x07',b'\x00',b'\x02'),lambda:(transmission,),1,1,(0,0))
        viewport = box(0,0,2,2)
        shadow = dict(d3d12_shadow_backdrop=group,d3d12_ordered_shadow_sources=ordered,
                      d3d12_shadow_domain=(b'\x01',1,1,(0,0)),d3d12_shadow_svg_prefix={7:(5,64,viewport)})
        white = dict(kind='fill',color=(1,)*3,alpha=1,opacity=1,groups=[],clips=[],bounds=viewport,radii=0,
                     source={'backend_node_id':5})
        mask = GlyphWitness(0,0,1,1,b'\x00'),0,0
        atlas = dict(glyph_id=9,font={'logical_pixel_size':12},display_scale=1.5,
                     phase=0,phase_y=0,svg_layout_snap=False)
        glyph = dict(kind='glyph',color=(0,)*3,alpha=.25,opacity=1,groups=[],clips=[viewport])
        native = dict(glyph,native_glyph_mask=mask,glyph_source=(None,{'atlas_source':atlas}))
        web = dict(glyph,formal_svg=True,source={'backend_node_id':7},web_svg_outline=mask,
                   web_svg_support=mask,bound_native_svg=native)
        sides = [dict(active=[white,web,shadow,shadow,shadow],variable=[1,2,3,4],coverages=[1,0,.5,.5,.5]),
                 dict(active=[white,shadow,shadow,shadow],variable=[1,2,3],coverages=[1,.5,.5,.5])]
        key = 9,18,(0,0),struct.pack('<f',.25)
        controls = {key:(b'\xff',1,1,(0,0))}
        priors = {'inline_svg_controls':controls}
        observed = (246,)*3,(247,)*3

        def replay(actual=observed):
            return _witnessed_d3d12_ordered_shadows(sides,actual,0,0,1.5,priors,svg_palette=lambda opacity: None)

        self.assertEqual(replay(),(observed[0],None))
        self.assertIsNone(replay(((245,)*3,observed[1])))
        self.assertIsNone(replay((observed[0],(248,)*3)))
        controls[key] = (b'\xf8',1,1,(0,0))
        self.assertIsNone(replay())
        controls[key] = (b'\xff',1,1,(0,0))
        web['web_svg_outline'] = GlyphWitness(0,0,1,1,b'\x01'),0,0
        self.assertIsNone(replay())
        web['web_svg_outline'] = mask
        shadow['d3d12_shadow_svg_prefix'][7] = (5,64,box(.2,0,2,2))
        self.assertIsNone(replay())

    def test_shadow_over_leading_text_requires_the_submitted_text_node_and_baseline(self):
        from demo_differential.comparison import _encoded_shadow_over_leading_text
        from demo_differential.glyph_witness import encoded_coverage

        mask = GlyphWitness(0, 0, 1, 1, bytes((42,)))
        clip = box(112, 207, 2, 1)
        glyph = dict(kind='glyph', identity='submitted-text', alpha=.25, opacity=1, groups=[], color=(0, 0, 0),
                     source=dict(backend_node_id=40, actual=dict(bounds=clip,
                                 text=dict(content='合 ', semantic_groups=[
                                     dict(inline_ink=dict(baseline=208)),
                                     dict(byte_begin=3, byte_end=4, inline_ink=None),
                                 ]))),
                     web_glyph_mask=(mask,12,7), outline_source=dict(content='合', actual_font_sha256='font'))
        leading = dict(node=40, command=5, bounds=clip, baseline=208)
        fact = dict(leading_text=leading, clip_command=8, bounds=box(110,200,100,7))
        white = dict(kind='fill', color=(1, 1, 1), alpha=1, opacity=1, groups=[],clips=[],radii=0,
                     bounds=box(8,4,24,12))
        web_alpha = bytes((8,)), 1, 1, (12, 7)
        group = (object(), 2, web_alpha)
        web_shadow = dict(kind='shadow', source=dict(isolated_shadow_group=fact), bounds=box(10,0,100,7),
                          bound_shadow_pair=group)
        native_shadow = dict(web_shadow, native_shadow_sources=((bytes((3,)),bytes((6,))),1,1,(12,7)),
                             native_shadow_clip_chain=[box(11,6,3,3)])
        sides = [dict(active=[white, dict(glyph), dict(shadow), shadow], variable=[1,2,3], coverages=[1,.2,.5,.5])
                 for shadow in (web_shadow,native_shadow)]
        priors = {'scenario_masks':('fontations-skia-a8',{})}
        observed = ((238,)*3,(236,)*3)
        self.assertEqual(_encoded_shadow_over_leading_text(sides,observed,12,7,priors),(observed[0],'submitted-text'))
        self.assertIsNone(_encoded_shadow_over_leading_text(sides, ((237,)*3,observed[1]),12,7,priors))
        leading['baseline'] = 207
        self.assertIsNone(_encoded_shadow_over_leading_text(sides, observed, 12, 7, priors))
        leading.update(baseline=208, node=41)
        self.assertIsNone(_encoded_shadow_over_leading_text(sides, observed, 12, 7, priors))
        leading['node'] = 40
        coverage = round(255*encoded_coverage(42,(0,0,0),'fontations-skia-a8'))
        to_plane = lambda value: base64.b64encode(bytes((value,)*3+(255,)*3)).decode('ascii')
        before = 255 - 64*(coverage+1)//256
        fact.update(source='Chromium LayerTree.snapshotCommandLog',layer_id='52',white_fill_command=22)
        actual_replay = dict(body_command=21,ink_rgb=to_plane(before),shadowed_rgb=to_plane(237),
                             backdrop_sha256=hashlib.sha256(b'\x00'*8).hexdigest())
        leading.update(actual_replay)
        replayed = (237,)*3,observed[1]
        self.assertEqual(_encoded_shadow_over_leading_text(sides,replayed,12,7,priors),(replayed[0],'submitted-text'))
        self.assertIsNone(_encoded_shadow_over_leading_text(sides,observed,12,7,priors))
        leading['backdrop_sha256'] = hashlib.sha256(b'\xff'*8).hexdigest()
        self.assertIsNone(_encoded_shadow_over_leading_text(sides,replayed,12,7,priors))
        leading.update(actual_replay,ink_rgb=to_plane(before+1))
        self.assertIsNone(_encoded_shadow_over_leading_text(sides,replayed,12,7,priors))
        for key in actual_replay:
            del leading[key]
        text = glyph['source']['actual']['text']
        layer_text = dict(leading,command=33,layer_id='27',parent_layer_id='7',paint_order=[17,19])
        fact.update(layer_id='48',parent_layer_id='7',clip_command=4,separate_text=layer_text)
        separate_codes = (237,)*3, observed[1]
        self.assertEqual(_encoded_shadow_over_leading_text(sides,separate_codes,12,7,priors),
                         (separate_codes[0],'submitted-text'))
        self.assertIsNone(_encoded_shadow_over_leading_text(sides, observed, 12, 7, priors))
        layer_text['paint_order'] = [19,17]
        self.assertIsNone(_encoded_shadow_over_leading_text(sides, separate_codes, 12, 7, priors))
        layer_text.update(paint_order=[17,19],parent_layer_id='8')
        self.assertIsNone(_encoded_shadow_over_leading_text(sides, separate_codes, 12, 7, priors))
        fact['clip_command'] = 8
        for content in ('合X', '合\N{NO-BREAK SPACE}'):
            with self.subTest(content=content):
                text['content'] = content
                self.assertIsNone(_encoded_shadow_over_leading_text(sides, observed, 12, 7, priors))
        text['content'] = '合 '
        text['semantic_groups'].pop(0)
        self.assertIsNone(_encoded_shadow_over_leading_text(sides, observed, 12, 7, priors))

        text['semantic_groups'].insert(0,dict(inline_ink=dict(baseline=208)))
        glyph['source']['ancestry'] = [44]
        white['source'] = dict(backend_node_id=44)
        for side in sides:
            side['active'][1]['alpha'] = .88
        before = 255 - 224*(coverage+1)//256
        native = ((before*252+127)//255*249+127)//255
        opaque = dict(leading,trigger=44,command=15,body_command=31,ink_rgb=to_plane(before),
                      shadowed_rgb=to_plane(native-1),backdrop_sha256=hashlib.sha256(b'\xff'*8).hexdigest())
        fact.update(source='Chromium LayerTree.snapshotCommandLog',clip_command=18,white_fill_command=32,
                    opaque_leading_text=opaque)
        colors = (native-1,)*3,(native,)*3
        self.assertEqual(_encoded_shadow_over_leading_text(sides,colors,12,7,priors),(colors[0],'submitted-text'))
        self.assertIsNone(_encoded_shadow_over_leading_text(sides,((255,)*3,colors[1]),12,7,priors))
        self.assertIsNone(_encoded_shadow_over_leading_text(sides,(colors[0],(255,)*3),12,7,priors))
        opaque['ink_rgb'] = to_plane(before+1)
        self.assertIsNone(_encoded_shadow_over_leading_text(sides,colors,12,7,priors))
        opaque.update(ink_rgb=to_plane(before),trigger=45)
        self.assertIsNone(_encoded_shadow_over_leading_text(sides,colors,12,7,priors))

    def test_svg_tie_requires_matching_official_path_white_backdrop_and_exact_codes(self):
        from demo_differential.comparison import _tinted_svg_ink_codes,_witnessed_svg_rounding
        from demo_differential.formal_icon_source import resource

        entry,svg,manifest,cmap=resource('CloseCircleFilled')
        glyph=cmap[entry['layers'][0]['codepoint']]
        face=dict(logical_pixel_size=12,sha256=manifest['outline_container_sha256'],face_index=0,source='bundled-icon',
                  raster_policy=dict(rasterizer='skia-svg-a8'))
        source=dict(font=face,glyph_id=glyph,display_scale=1,svg_viewport_origin=True,
                    phase=0,padding=1,bearing_x=0,bearing_y=0,coverage_width=12,coverage_height=12)
        ink=bytes((222,))+bytes(12*12-1)
        masks={(glyph,12):GlyphWitness(0,0,12,12,ink)}
        shared=dict(kind='glyph',color=(0,0,0),alpha=.25,opacity=1,groups=[])
        web=dict(shared,identity='vector',formal_svg=True,bounds=box(0,0,12,12),
                 source=dict(actual=dict(attributes={'d':svg[0].attrib['d']}),style={'fill-rule':'evenodd'}))
        native=dict(shared,identity='glyph',bounds=box(-1.,-1.,14,14),
                    glyph_source=(dict(kind='icon-font'),dict(atlas_source=source,color=[0,0,0,.25],paint_opacity=1)))
        white=dict(kind='fill',color=(1,1,1),alpha=1,opacity=1,groups=[])
        sides=[dict(active=[white,row],variable=[1],coverages=[1,.5]) for row in (web,native)]
        observed=((200,)*3,(199,)*3)
        self.assertEqual(_witnessed_svg_rounding(sides,observed,masks,(.5,.5),1,{}),observed[0])
        self.assertIsNone(_witnessed_svg_rounding(sides,observed[::-1],masks,(.5,.5),1,{}))
        self.assertIsNone(_witnessed_svg_rounding(sides,observed,masks,(1.5,.5),1,{}))
        web['bounds']=box(1,0,12,12)
        self.assertIsNone(_witnessed_svg_rounding(sides,observed,masks,(.5,.5),1,{}))
        web['bounds']=box(0,0,12,12)
        white['color']=(.9,.9,.9)
        self.assertIsNone(_witnessed_svg_rounding(sides,observed,masks,(.5,.5),1,{}))
        white['color']=(1,1,1)
        face['sha256']='foreign-outline'
        self.assertIsNone(_witnessed_svg_rounding(sides,observed,masks,(.5,.5),1,{}))
        face['sha256']=manifest['outline_container_sha256']
        web['source']['actual']['attributes']['d']='M 0 0 L 1 1 Z'
        self.assertIsNone(_witnessed_svg_rounding(sides,observed,masks,(.5,.5),1,{}))

        web['source']['actual']['attributes']['d']=svg[0].attrib['d']
        web['svg_viewport']=box(0,0,12,12)
        web['svg_view_box']=svg.attrib['viewBox']
        web['bounds']=box(0,0,10,10)
        masks[(glyph,12)]=GlyphWitness(0,0,12,12,bytes((255,))+bytes(12*12-1))
        white.update(color=(0,0,0),alpha=.04)
        observed=((183,)*3,(184,)*3)
        self.assertEqual(_witnessed_svg_rounding(sides,observed,masks,(.5,.5),1,{},tinted_framebuffer=True),
                         observed[1])
        self.assertIsNone(_witnessed_svg_rounding(sides,observed[::-1],masks,(.5,.5),1,{},tinted_framebuffer=True))
        self.assertIsNone(_witnessed_svg_rounding(sides,observed,masks,(1.5,.5),1,{},tinted_framebuffer=True))
        masks[(glyph,12)]=GlyphWitness(0,0,12,12,bytes((64,))+bytes(12*12-1))
        self.assertEqual(_tinted_svg_ink_codes(sides,masks,(.5,.5),1,{}),((229,)*3,(230,)*3))
        self.assertIsNone(_tinted_svg_ink_codes(sides,masks,(1.5,.5),1,{}))
        masks[(glyph,12)]=GlyphWitness(0,0,12,12,bytes((134,2))+bytes(12*12-2))
        self.assertEqual(_tinted_svg_ink_codes(sides,masks,(.5,.5),1,{},vulkan_svg=True),((213,)*3,(212,)*3))
        self.assertEqual(_tinted_svg_ink_codes(sides,masks,(1.5,.5),1,{},vulkan_svg=True),((245,)*3,(245,)*3))
        web['svg_view_box']='0 0 1 1'
        self.assertIsNone(_witnessed_svg_rounding(sides,observed,masks,(.5,.5),1,{},tinted_framebuffer=True))
        self.assertIsNone(_tinted_svg_ink_codes(sides,masks,(.5,.5),1,{}))

    def test_status_caret_requires_the_focused_owner_source_and_location(self):
        case=dict(features=['native-status-caret'],fixture={'props':{'controls':{
            'editor':dict(component='Input',status='warning')}}})
        target=dict(state=dict(focused=True),tokens=dict(editor_clip=box(12,14,36,22)))
        targets=({'editor':target},{'editor':target})
        source=dict(owner_targets=['editor'],style={'color':'rgba(0,0,0,.88)'})
        web=dict(kind='caret',source=source,groups=[],color=(0,0,0),alpha=.88,opacity=1,
                 caret_edge=box(18,15,0,20))
        border=dict(kind='border',source=source,color=(1,.7,.1),alpha=1,opacity=1)
        native=dict(kind='caret',source=source,groups=[],color=border['color'],alpha=1,opacity=1,
                    bounds=box(18,14,1,22))
        self.assertEqual(_status_input_caret(case,targets,([web,border],[native]),(box(0,0),box(0,0)),1),
                         (web,native))
        bad_cases=([],[dict(native,color=(0,0,0))],[dict(native,bounds=box(20,14,1,22))],
                   [dict(native,bounds=box(18,14,2,22))],[dict(native,source={'owner_targets':['other']})])
        for bad in bad_cases:
            with self.assertRaises(ProtocolError):
                _status_input_caret(case,targets,([web,border],bad),(box(0,0),box(0,0)),1)
        diverged = tuple({'editor': dict(target, state=dict(focused=True,value=value))}
                         for value in ('accepted','acceptedx'))
        moved = dict(native,bounds=box(20,14,1,22))
        self.assertIsNone(_status_input_caret(case,diverged,([web,border],[moved]),(box(0,0),box(0,0)),1))
        with self.assertRaises(ProtocolError):
            _status_input_caret(case,diverged,([web,border],[dict(moved,bounds=box(20,14,2,22))]),
                                (box(0,0),box(0,0)),1)

    def test_status_caret_pixels_have_independent_stroke_and_guard_checks(self):
        args=synthetic();case,_,native,web,images,_,_=args
        case['features']=['native-status-caret']
        case['fixture']['props']={'controls':{'control':dict(component='Input',status='warning')}}
        for view in (native,web):
            view['targets'][1]['state']={'focused':True}
        native['targets'][1]['tokens']['editor_clip']=box(14,14,30,10)
        ws=web['resources']['paint_stack']['layers']
        ws[0]['owner_targets']=['control']
        edge=box(20,14,0,10)
        ws.append(dict(source_material_id='ua-text',node_type=3,node_name='#text',layout_text='x',
                       bounds=box(19,14,10,10),owner_targets=['control'],composition_group_path=[],
                       style={'color':'rgba(0,0,0,.88)'},paint_order=2,layout_ordinal=1,
                       actual=dict(clips=[],text=dict(content='x',semantic_groups=[],
                                   caret=dict(edge=edge,color='rgba(0,0,0,.88)',animation='manual')))))
        ns=native['resources']['paint_stack']
        ns['commands'].append(dict(ordinal=2,kind=0,first=2,count=1,atlas_page=4294967295))
        ns['layers'].append(dict(ns['layers'][0],source_material_id='native-caret',owner_targets=['control'],
                                 packed_index=2,submitted_membership=[dict(command=2,instance=0)],role='caret',
                                 actual=dict(bounds=box(20,14,1,10),color=[0,0,0,1],opacity=1,
                                             translation=[0,0],radius=0)))
        def pixel(image,x,y,value):
            data,width=bytearray(image[0]),image[1][0]
            offset=(y*width+x)*4
            data[offset:offset+4]=bytes((value,value,value,255))
            return bytes(data),image[1]
        for y in range(14,24):
            images[0]=pixel(images[0],20,y,31)
            images[1]=pixel(images[1],20,y,0)
        self.assertEqual(_layered_context(*args)[0],[])
        images[0]=pixel(images[0],20,18,255)
        self.assertTrue(any(f['message']=='browser caret has a missing exposed physical stroke row'
                            for f in _layered_context(*args)[0]))
        images[0]=pixel(images[0],20,18,31)
        images[1]=pixel(images[1],23,18,0)
        self.assertTrue(any(f['message']=='independent flat/material/guard color differs'
                            for f in _layered_context(*args)[0]))

    def test_hard_shadow_box_bounds_rounding_in_physical_rgb8(self):
        layers=[dict(kind='shadow',blur=0,groups=[],color=(1,215/255,5/255),alpha=.1,opacity=1),
                dict(kind='fill',groups=[],color=(1,1,1),alpha=1,opacity=1),
                dict(kind='border',groups=[],color=(250/255,173/255,20/255),alpha=1,opacity=1)]
        source={}
        for row in layers:
            row['source']=source
            row['groups']=[('framed-input',1.)]
        geometry=tuple(_paint_endpoints(layers,[1.,0.,0.],[0,1,2]))
        domain=_hard_shadow_box_domain(layers,geometry)
        rgb=tuple(c/255 for c in (255,249,222))
        self.assertFalse(in_contribution_domain(rgb,domain,(.5/255,)*3))
        self.assertTrue(in_contribution_domain(rgb,domain,(1/255,)*3))
        self.assertFalse(in_contribution_domain((1,249/255,210/255),domain,(1/255,)*3))
        self.assertIsNone(_hard_shadow_box_domain(layers[::-1],geometry))
        self.assertIsNone(_hard_shadow_box_domain([dict(layers[0],blur=2),*layers[1:]],geometry))
        self.assertIsNone(_hard_shadow_box_domain([dict(layers[0],source={}),*layers[1:]],geometry))
        self.assertIsNone(_hard_shadow_box_domain([dict(layers[0],groups=[('a',.5)]),*layers[1:]],geometry))

    def test_only_provably_hidden_dom_nodes_can_omit_paint_order(self):
        _,_,_,web,_,_,origins=synthetic()
        node=web['resources']['paint_stack']['layers'][0]
        node['paint_order']=None
        node['style']['visibility']='hidden'
        self.assertEqual(_web_paint_inventory(web,origins[0],1)[0],[])
        node['style']['visibility']='visible'
        node['composition_group_path']=[dict(backend_node_id=5,opacity='0')]
        self.assertEqual(_web_paint_inventory(web,origins[0],1)[0],[])
        node['composition_group_path'][0]['opacity']='1'
        with self.assertRaises(RunError):
            _web_paint_inventory(web,origins[0],1)

    def test_empty_actual_web_clip_never_contributes_paint(self):
        _,_,_,web,_,_,origins=synthetic()
        layer=web['resources']['paint_stack']['layers'][0]
        layer['actual']['clips']=[dict(clip_path='none',transform='none',bounds=box(height=0))]
        self.assertEqual(_web_paint_inventory(web,origins[0],1)[0],[])

    def test_square_css_underline_owns_only_the_visible_bottom_miters(self):
        _,_,_,web,_,_,origins=synthetic()
        node=web['resources']['paint_stack']['layers'][0]
        for edge in ('top','left','right'):
            node['style']['border-'+edge+'-color']='rgba(0, 0, 0, 0)'
        paint,_=_web_paint_inventory(web,origins[0],1)
        fill,underline=paint
        self.assertEqual((fill['kind'],underline['kind']),('fill','border-side'))
        self.assertEqual(_support(underline),box(0,29,40,1))
        self.assertEqual(_layer_coverage(underline,(.5,29.5),1),(.5,True))
        self.assertEqual(_layer_coverage(underline,(39.5,29.5),1),(.5,True))
        self.assertEqual(_layer_coverage(underline,(20.5,29.5),1),(1,False))
        self.assertEqual(_layer_coverage(underline,(.5,.5),1),(0,False))
        self.assertEqual(_layer_coverage(underline,(20.5,28.5),1),(0,False))
        node['style']['border-top-left-radius']='5px'
        with self.assertRaises(RunError):
            _web_paint_inventory(web,origins[0],1)

    def test_formal_svg_subpixel_path_can_paint_outside_its_center_bounds(self):
        svg=dict(bounds=box(4.6,6.2,3,3),kind='glyph',formal_svg=True)
        self.assertEqual(_layer_coverage(svg,(4.5,6.5),1.5),(0,True))
        self.assertEqual(_layer_coverage(svg,(4.1,6.5),1.5),(0,False))
        self.assertEqual(_layer_coverage(svg,(4.5,5.7),1.5),(0,False))
        self.assertEqual(_layer_coverage(svg,(6.5,8.5),1.5),(1,True))
        clipped=dict(svg,clips=[box(4.6,6,3,4)])
        self.assertEqual(_layer_coverage(clipped,(4.5,6.5),1.5),(0,False))

    def test_rgb8_paint_writes_allow_fixed_rounding_without_accepting_wrong_material(self):
        group=[('body',.65)]
        body=dict(kind='fill',color=(22/255,119/255,1.),alpha=1,opacity=1,groups=group)
        self.assertTrue(_paint_coordinates((103,166,255),_bounded_paint_basis([body],[1.],[0]))[0])
        self.assertFalse(_paint_coordinates((103,162,241),_bounded_paint_basis([body],[1.],[0]))[0])
        cast=dict(kind='shadow',blur=0,color=(5/255,145/255,1.),alpha=.1,opacity=1,groups=group)
        self.assertTrue(_paint_coordinates((103,166,255),_bounded_paint_basis([cast,body],[1.,1.],[1]))[0])
        ink=dict(kind='glyph',color=(1.,1.,1.),alpha=1,opacity=1,groups=group)
        self.assertTrue(_paint_coordinates((103,166,255),_bounded_paint_basis([body,ink],[1.,0.],[1]))[0])
        self.assertFalse(_paint_coordinates((95,165,255),_bounded_paint_basis([body,ink],[1.,0.],[1]))[0])
        disabled=[dict(body,color=(0.,0.,0.),alpha=.04,groups=[]),
                  dict(ink,color=(0.,0.,0.),alpha=.25,groups=[])]
        basis=_bounded_paint_basis(disabled,[1.,1.],[1])
        self.assertTrue(_paint_coordinates((183,183,183),basis)[0])
        self.assertTrue(_paint_coordinates((184,184,184),basis)[0])
        self.assertFalse(_paint_coordinates((181,181,181),basis)[0])

    def test_near_parallel_hard_shadow_and_outline_keep_a_physical_output_gate(self):
        layers=[dict(kind='shadow',blur=0,groups=[],color=(5/255,145/255,1),alpha=.1,opacity=1),
                dict(kind='outline',groups=[],color=(145/255,202/255,1),alpha=1,opacity=1)]
        with self.assertRaises(RunError):
            _palette_basis(layers,(1,1,1))
        basis=_joint_paint_output_basis(layers,[0.,0.],[0,1])
        original=tuple(round(value*255) for value in _composite_point(layers,[1.,.2]))
        missing=tuple(round(value*255) for value in _composite_point(layers,[0.,.2]))
        visible,a=_paint_coordinates(original,basis)
        self.assertTrue(visible)
        visible,b=_paint_coordinates(missing,basis)
        self.assertTrue(visible)
        self.assertGreater(max(abs(x-y) for x,y in zip(a,b,strict=True)),CAPS['overlap.contribution_max_error'])
        self.assertFalse(_paint_coordinates((220,239,240),basis)[0])
        self.assertIsNone(_joint_paint_output_basis(layers[::-1],[0.,0.],[0,1]))
        fixed=_bounded_paint_basis(layers,[1.,0.],[1])
        self.assertEqual(fixed['rank'],1)
        self.assertTrue(_paint_coordinates(original,fixed)[0])

    def test_shared_opacity_group_preserves_joint_color_and_material_gates(self):
        bounds=dict(x=4,y=7,width=20,height=16)
        group=[('paint:0',.65)]
        layers=[dict(kind='shadow',blur=0,groups=group,bounds=bounds,
                     color=(5/255,145/255,1),alpha=.1,opacity=1),
                dict(kind='fill',groups=group,bounds=bounds,
                     color=(64/255,150/255,1),alpha=1,opacity=1)]
        variable=[0,1]
        coverage=[1.,1.]
        basis=_bounded_paint_basis(layers,coverage,variable)
        self.assertEqual(basis['mode'],'joint-paint-output')
        self.assertTrue(_paint_coordinates((131,186,255),basis)[0])
        self.assertTrue(_paint_coordinates((157,202,255),basis)[0])
        self.assertFalse(_paint_coordinates((131,186,245),basis)[0])
        expected=tuple(round(channel*255) for channel in _composite_point(layers,[1.,.2]))
        no_shadow=tuple(round(channel*255) for channel in _composite_point(layers,[0.,.2]))
        a=_paint_coordinates(expected,basis)[1]
        b=_paint_coordinates(no_shadow,basis)[1]
        self.assertGreater(max(abs(x-y) for x,y in zip(a,b,strict=True)),
                           CAPS['overlap.contribution_max_error'])
        self.assertIsNone(_joint_paint_output_basis(layers[::-1],coverage,variable))
        self.assertIsNone(_joint_paint_output_basis(
            [layers[0],dict(layers[1],groups=[('paint:1',.65)])],coverage,variable))

    def test_flat_opacity_encodings_require_the_observed_surface_and_opaque_fill(self):
        source=dict(backend_node_id=65,opacity_surface=dict(source='Chromium LayerTree',owner=65,member=31,
                    owner_layer='11',member_layer='12',parent_layer='7'))
        nodes={31:dict(ancestry=[31,65],composition_group_path=[dict(backend_node_id=65,opacity='0.65')])}
        row=dict(kind='fill',groups=[('65',.65)],color=(22/255,119/255,1),alpha=1,opacity=1,source=source)
        web=_opaque_fill_encoding(row,nodes)
        native=_opaque_fill_encoding(dict(row,groups=[('paint:0',struct.unpack('<f',struct.pack('<f',.65))[0])]))
        self.assertEqual(web[0],native[0])
        self.assertEqual(web[1],(104,167,255))
        self.assertEqual(native[1],(103,166,255))
        native_tie=dict(row,color=(64/255,150/255,1),groups=[('paint:0',struct.unpack('<f',struct.pack('<f',.65))[0])])
        self.assertIsNone(_opaque_fill_encoding(native_tie))
        self.assertEqual(_opaque_fill_encoding(native_tie,split_coverage=True)[1],(131,187,255))
        self.assertIsNone(_opaque_fill_encoding(dict(row,alpha=.9),nodes))
        self.assertIsNone(_opaque_fill_encoding(dict(row,groups=[('paint:0',.5)])))
        self.assertIsNone(_opaque_fill_encoding(row,{31:dict(nodes[31],ancestry=[31,64])}))
        self.assertIsNone(_opaque_fill_encoding(row,{}))
        row['opacity_fill_encoding']=web
        self.assertEqual(_flat_opacity_fill([row],[1.]),web)
        self.assertIsNone(_flat_opacity_fill([row],[.99]))
        under=dict(row,kind='shadow')
        self.assertEqual(_flat_opacity_fill([under,row],[.2,1.]),web)
        self.assertIsNone(_flat_opacity_fill([dict(under,groups=[]),row],[.2,1.]))

    def test_opaque_focus_outline_overlapped_by_floating_shadow_keeps_joint_gate(self):
        layers=[dict(kind='shadow',blur=0,groups=[],color=(145/255,202/255,1),alpha=1,opacity=1),
                dict(kind='fill',groups=[],color=(1,1,1),alpha=1,opacity=1),
                dict(kind='outline',groups=[],color=(22/255,119/255,1),alpha=1,opacity=1),
                dict(kind='shadow',blur=12,groups=[],color=(0,0,0),alpha=.05,opacity=1)]
        variable=[0,1,2,3]
        with self.assertRaises(RunError):
            _palette_basis(layers,(1,1,1))
        coverage=[1.,0.,.25,.17]
        basis=_bounded_paint_basis(layers,coverage,variable)
        self.assertEqual(basis['mode'],'joint-paint-output')
        raw=lambda values:tuple(round(x*255) for x in _composite_point(layers,values))
        accepted,output=_paint_coordinates(raw(coverage),basis)
        self.assertTrue(accepted)
        accepted,missing=_paint_coordinates(raw([0.,0.,0.,.17]),basis)
        self.assertTrue(accepted)
        self.assertGreater(max(abs(x-y) for x,y in zip(output,missing,strict=True)),
                           CAPS['overlap.contribution_max_error'])
        self.assertFalse(_paint_coordinates((137,185,205),basis)[0])
        self.assertIsNone(_joint_paint_output_basis(
            [dict(row,color=(254/255,254/255,254/255)) for row in layers],coverage,variable))
        layers.append(dict(layers[-1],blur=20,alpha=.08))
        basis=_bounded_paint_basis(layers,coverage+[0.001],variable+[4])
        self.assertEqual(basis['mode'],'joint-paint-output')
        self.assertTrue(_paint_coordinates(raw(coverage+[0.001]),basis)[0])

    def test_submitted_degenerate_quad_validates_membership_without_paint(self):
        _,_,native,_,_,_,origins=synthetic()
        layer=native['resources']['paint_stack']['layers'][0]
        layer['actual']['bounds']['width']=0
        layers,_=_native_paint_inventory(native,origins[1])
        self.assertEqual([part['identity'] for part in layers],['quad:1'])
        layer['submitted_membership']=[]
        with self.assertRaises(RunError):
            _native_paint_inventory(native,origins[1])

    def test_shaped_cluster_checks_atlas_identity_and_independent_device_ink(self):
        policy = {'rasterizer': 'directwrite-3x1'}
        font = dict(sha256='font', face_index=0, logical_pixel_size=14, raster_policy=policy)
        manifest = dict(fonts=[dict(sha256='font', face_index=0, path='out/font.ttf')],
                        environment={'native_capture': {'font_raster_policies': [policy]}})
        source = dict(font=font, glyph_id=44, display_scale=1, phase=0, padding=0,
                      bearing_x=0, bearing_y=0, coverage_width=1, coverage_height=1)
        ink = dict(byte_begin=0, byte_end=3, clip=[0, 0, 20, 20], paint_opacity=1, color=[0, 0, 0, 1],
                   atlas_source=source)
        text = dict(content='ffi', display_content='ffi', font_runs=[dict(font=font, byte_start=0,
                    byte_end=3, right_to_left=False)], glyphs=[dict(font=font, cluster=0, glyph_id=44)],
                    ink_instances=[ink])
        key = mask_identity('ffi', source)
        mask = GlyphWitness(0, 0, 1, 1, b'\xff')
        with patch('demo_differential.glyph_witness._witness_receipt',
                   return_value={'runs': [{'units':1000, 'glyphs': [[0,44,900,0,0]]}]}) as shape, \
             patch('demo_differential.glyph_witness.read_masks', return_value={key: mask}) as raster:
            witnesses = scenario_masks(manifest, ROOT, [text, text])
            self.assertEqual(len(shape.call_args.args[-1]['runs']), 1)
            raster.assert_called_once()
            layer = dict(kind='glyph', bounds=box(0, 0, 1, 1), color=(0, 0, 0), alpha=1, opacity=1,
                         glyph_source=(text, ink))
            self.assertTrue(_glyph_witness_gate(layer, (.5, .5), 1, {'scenario_masks': witnesses}, (1, 1, 1), (0, 0, 0)))
            self.assertFalse(_glyph_witness_gate(layer, (.5, .5), 1, {'scenario_masks': witnesses},
                                                 (1, 1, 1), (255, 255, 255)))
            source['glyph_id'] = 45
            with self.assertRaisesRegex(ProtocolError, 'submitted atlas glyph'):
                scenario_masks(manifest, ROOT, [text])
            text['glyphs'][0]['glyph_id'] = 45
            with self.assertRaisesRegex(ProtocolError, 'actual shaped glyph IDs'):
                scenario_masks(manifest, ROOT, [text])
            with self.assertRaisesRegex(ProtocolError, 'runs do not cover'):
                scenario_masks(manifest, ROOT, [dict(text, font_runs=[], glyphs=[], ink_instances=[])])

    def test_device_glyph_witness_uses_fixed_hinting_and_rejects_missing_ink(self):
        source=dict(glyph_id=44,display_scale=1.5,padding=1,bearing_x=-2,bearing_y=3,
                    coverage_width=2,coverage_height=2,phase=0,
                    font=dict(sha256='font',logical_pixel_size=14,face_index=0))
        layer=dict(kind='glyph',bounds=box(4,6,8/3,8/3),color=(0,0,0),alpha=1,opacity=1,
                   glyph_source=(dict(content='I'),dict(atlas_source=source,byte_begin=0,byte_end=1)))
        rasterizer='directwrite-3x1'
        key=mask_identity('I',source)
        priors={'font:I':dict(glyph_id=44,units=1000),
                'scenario_masks':(rasterizer,{key:GlyphWitness(-2,-3,2,2,bytes((255,0,192,0)))})}
        gate=lambda point,pixel: _glyph_witness_gate(layer,point,1.5,priors,(1,1,1),pixel)
        self.assertTrue(gate((7.5/1.5,10.5/1.5),(0,0,0)))
        self.assertFalse(gate((7.5/1.5,10.5/1.5),(255,255,255)))
        from demo_differential.glyph_witness import scenario_origin
        mask=priors['scenario_masks'][1][key]
        layer['native_glyph_mask']=(mask,*scenario_origin(mask,source,layer['bounds'],1.5))
        self.assertEqual(_layer_coverage(layer,(7.5/1.5,10.5/1.5),1.5),(1,True))
        self.assertEqual(_layer_coverage(layer,(8.5/1.5,10.5/1.5),1.5),(0,False))
        disabled=dict(layer,alpha=.25)
        priors['scenario_masks'][1][key]=GlyphWitness(-2,-3,2,2,bytes((60,0,192,0)))
        self.assertTrue(_glyph_witness_gate(disabled,(5,7),1.5,priors,(245/255,)*3,(233,)*3))
        self.assertFalse(_glyph_witness_gate(disabled,(5,7),1.5,priors,(245/255,)*3,(245,)*3))
        translucent=dict(layer,alpha=.88)
        priors['scenario_masks'][1][key]=GlyphWitness(-2,-3,2,2,bytes((198,246,192,0)))
        self.assertTrue(_glyph_witness_gate(translucent,(5,7),1.5,priors,(1,1,1),(87,87,87)))
        self.assertTrue(_glyph_witness_gate(translucent,(8.5/1.5,7),1.5,priors,(1,1,1),(35,35,35)))
        self.assertFalse(_glyph_witness_gate(translucent,(5,7),1.5,priors,(1,1,1),(255,255,255)))
        priors['scenario_masks']=('fontations-skia-a8',priors['scenario_masks'][1])
        self.assertTrue(_glyph_witness_gate(translucent,(8.5/1.5,7),1.5,priors,(1,1,1),(43,43,43)))
        self.assertFalse(_glyph_witness_gate(translucent,(5,7),1.5,priors,(1,1,1),(255,255,255)))
        priors['scenario_masks']=(rasterizer,priors['scenario_masks'][1])
        priors['scenario_masks'][1][key]=mask
        self.assertIsNone(gate((8.5/1.5,10.5/1.5),(255,255,255)))
        level=round(255*(1-encoded_coverage(192,(0,0,0),rasterizer)))
        self.assertTrue(gate((7.5/1.5,11.5/1.5),(level,)*3))
        source['bearing_x']=0
        with self.assertRaises(ProtocolError):
            gate((7.5/1.5,10.5/1.5),(0,0,0))

    def test_fractional_dpi_keeps_a_gapped_focus_outline_separate(self):
        fill=dict(kind='fill',bounds=box(10,10,40,24),radii=4)
        focus=dict(fill,kind='outline',offset_width=1,width=3)
        # At 150% DPI the distinct shape edges are 1.5 physical px apart.
        self.assertEqual(_layer_coverage(fill,(30,9.5),1.5),(0,False))
        self.assertEqual(_layer_coverage(focus,(30,9.5),1.5),(0,False))
        self.assertEqual(_layer_coverage(fill,(30,9.75),1.5),(0,True))
        self.assertEqual(_layer_coverage(focus,(30,9.25),1.5),(0,True))

    def test_zero_shadow_cannot_paint_through_its_identical_knockout(self):
        shadow=dict(kind='shadow',bounds=box(10,10,40,24),radii=4,knockout=True,blur=0,spread=0,offset=(0,0))
        for point in ((10,22),(10.25,10.5),(30,22),(25,34.25)):
            self.assertEqual(_layer_coverage(shadow,point,1.5),(0,False))

    def test_rounded_shapes_only_enter_overlapping_physical_pixel_apertures(self):
        fill=dict(kind='fill',bounds=box(0,0,340,32),radii=6)
        border=dict(fill,kind='border',radii=(6,)*4,widths=(1,)*4)
        outline=dict(fill,kind='outline',bounds=box(1,1,338,30),radii=5,offset_width=0,width=1)
        for row in (fill,border,outline):
            for point in ((-.5,12.5),(340.5,12.5)):
                self.assertEqual(_layer_coverage(row,point,1),(0,False))
            self.assertEqual(_layer_coverage(row,(-.25,12.5),1),(0,True))

    def test_sparse_physical_bins_preserve_guard_shadow_and_paint_order(self):
        layers=[dict(identity='fill',kind='fill',bounds=box(-34.25,0,57,51)),
                dict(identity='shadow',kind='shadow',bounds=box(5.5,9.5,40,24),offset=(1,4),spread=2,blur=6),
                dict(identity='outline',kind='outline',bounds=box(21,37,10,20),offset_width=3,width=1)]
        frame=(-60,-12,100,96)
        width,height=frame[2]-frame[0],frame[3]-frame[1]
        opaque=b'\xff'*4*width*height
        altered=b'\x00'+opaque[1:]
        for dpr in (1,1.5):
            index=_paint_bins(layers,frame,dpr)
            counts={'guard':0}
            visited={}
            for _,x,y,logical_y,candidates in _layered_pixels((altered,opaque),(width,height),frame,
                                                           (index,index),counts,dpr):
                self.assertEqual(logical_y,(y+.5)/dpr)
                logical_x=(x+.5)/dpr
                visited[x,y]=[row['identity'] for row,left,right in candidates[0] if left<=logical_x<right]
            self.assertEqual(counts['guard']+len(visited),width*height)
            self.assertIn(frame[:2],visited)
            for y in range(frame[1],frame[3]):
                for x in range(frame[0],frame[2]):
                    point=((x+.5)/dpr,(y+.5)/dpr)
                    expected=[row['identity'] for row in layers if _contains(_inset(_support(row),-1/dpr),point)]
                    self.assertEqual(visited.get((x,y),[]),expected)

    def test_identical_known_white_fill_is_flat_and_visible_border_still_present(self):
        failures,measurements=_layered_context(*synthetic())
        self.assertEqual(failures,[])
        summary=next(m for m in measurements if m['category']=='paint-strata')
        self.assertEqual(sum(summary['counts'].values()),summary['classified_pixels'])
        self.assertGreater(summary['counts']['edge'],0)

    def test_input_material_cannot_fall_back_to_theme_colors(self):
        target=dict(tokens=dict(background=[1,1,1,1]))
        with self.assertRaises(RunError):
            _actual_material(target,'background',(1,1,1,1),require_input_paint=True)
        values=synthetic()
        values[2]['resources']['paint_stack']['status']='unsynchronized'
        with self.assertRaises(RunError):_layered_context(*values)
        values=synthetic()
        values[2]['resources']['paint_stack']['status']='absent'
        with self.assertRaises(RunError):_layered_context(*values)

    def test_observed_wrong_material_is_a_visual_difference_not_missing_environment(self):
        values=synthetic()
        values[2]['resources']['paint_stack']['layers'][0]['actual']['color']=[1,0,0,1]
        failures,measurements=_layered_context(*values)
        self.assertTrue(any(f['category']=='visual' for f in failures))
        self.assertGreater(next(m for m in measurements if m['category']=='paint-strata')['classified_pixels'],40*30)

    def test_paint_failure_counts_include_pixels_after_the_example_limit(self):
        values = synthetic()
        _, dimensions = values[4][1]
        values[4][1] = (bytes((64, 64, 64, 255)) * math.prod(dimensions), dimensions)
        failures, measurements = _layered_context(*values)
        strata = next(row for row in measurements if row['category'] == 'paint-strata')
        self.assertEqual(strata['retained_failure_examples'], len(failures))
        self.assertEqual(len(failures), 64)
        total = sum(row['count'] for row in strata['failure_counts'])
        self.assertGreaterEqual(total, strata['classified_pixels'])
        self.assertTrue(all(row['category'] == 'visual' for row in strata['failure_counts']))

    def test_preserved_control_border_cannot_supply_two_missing_glyphs(self):
        values=synthetic()
        for side in (values[2],values[3]):
            groups=[dict(byte_begin=i,byte_end=i+1,line=0,advance=4,content=char,
                         boxes=[box(20+i*8,20,3,5)],color='rgb(0, 0, 0)',opacity=1)
                    for i,char in enumerate('HI')]
            row=dict(content='HI',semantic_groups=groups,scene_identity=dict(index=1,generation=1),
                     ink_instances=[dict(byte_begin=i,byte_end=i+1,line=0,color=[0,0,0,1],opacity=1,
                         rotation_degrees=0,translation=[0,0],clip=[10,10,50,40],bounds=box(20+i*8,20,3,5))
                                    for i in range(2)])
            side['targets'][1]['text']=[row]
        native,web=values[2:4];text=native['targets'][1]['text'][0]
        for i,ink in enumerate(text['ink_instances']):
            ink.update(instance_index=2+i,atlas_page=0,atlas_uv=[0,0,1,1],
                atlas_source=dict(glyph_id=i+1,font=dict(sha256='font',logical_pixel_size=1),display_scale=1,padding=0,bearing_x=0,bearing_y=5,phase=0))
            native['resources']['paint_stack']['commands'].append(dict(ordinal=2+i,kind=1,first=2+i,count=1,atlas_page=0))
            native['resources']['paint_stack']['layers'].append(dict(source_material_id='glyph:'+str(i),owner=dict(index=1,generation=1),
                fragment=dict(index=1,generation=1),publication_revision=1,in_fragment=True,in_submitted_scene=True,
                packed_index=2+i,kind=1,atlas_page=0,submitted_membership=[dict(command=2+i,instance=0)],
                actual=dict(bounds=ink['bounds'],color=ink['color'],opacity=1,translation=[0,0],clip_bounds=ink['clip']),role='glyph'))
        native['resources']['paint_stack']['glyph_inventory']=[text]
        web['resources']['paint_stack']['layers'].append(dict(source_material_id='text:1',node_type=3,node_name='#text',style={},
            actual=dict(clips=[],text=dict(content='HI',semantic_groups=web['targets'][1]['text'][0]['semantic_groups'])),
            paint_order=1,layout_ordinal=1,composition_group_path=[],bounds=box(20,20,11,5),layout_text='HI'))
        priors={'font:'+char:dict(glyph_id=i+1,units=1,contours=[[(0,0),(3,0),(3,5),(0,5),(0,0)]]) for i,char in enumerate('HI')}
        failures,_=_layered_context(*values,glyph_priors=priors)
        missing={f['source'] for f in failures if f['message']=='independent SFNT interior glyph witness has no ink'}
        self.assertEqual(missing,{'glyph:0','glyph:1'})

    def test_nested_rgba_shadow_list_preserves_all_lengths_and_order(self):
        shadows=css_shadows('rgba(1, 2, 3, 0.2) 1px 2px 3px -1px, inset rgb(4, 5, 6) -2px 0px 0px 1px')
        self.assertEqual(len(shadows),2)
        self.assertEqual((shadows[0]['offset'],shadows[0]['blur'],shadows[0]['spread']),([1,2],3,-1))
        self.assertTrue(shadows[1]['inset'])
        self.assertEqual(shadows[1]['ordinal'],1)

    def test_opacity_group_is_composited_once_after_children(self):
        rows=[dict(groups=[('group',.5)],color=color,alpha=1,opacity=1) for color in ((1,0,0),(0,0,1))]
        self.assertEqual(_composite_point(rows,[1,1]),(.5,.5,1))

    def test_wrong_capture_or_command_membership_cannot_claim_publication(self):
        values=synthetic();values[2]['resources']['paint_stack']['capture_binding']['fence_id']=99
        values[2]['resources']['readback']=dict(values[2]['resources']['readback'],fence_id=2)
        with self.assertRaises(RunError) as caught:_layered_context(*values)
        self.assertEqual(caught.exception.code,4)
        values=synthetic();values[2]['resources']['paint_stack']['layers'][0]['submitted_membership']=[]
        with self.assertRaises(RunError) as caught:_layered_context(*values)
        self.assertEqual(caught.exception.code,4)

    def test_one_wrong_known_flat_or_guard_pixel_is_a_difference(self):
        for x,y in ((20,20),(8,8)):
            values=synthetic();pixels=bytearray(values[4][1][0]);i=(y*80+x)*4;pixels[i:i+4]=bytes((255,0,0,255))
            values[4][1]=(bytes(pixels),(80,60))
            failures,_=_layered_context(*values)
            self.assertTrue(any(f['category']=='visual' for f in failures))
            self.assertTrue(_plain_json(failures),failures)
            self.assertTrue(any(type(f.get('pixel')) is list for f in failures))

    def test_white_guard_spans_still_check_a_shared_stray_pixel(self):
        values=synthetic()
        region=(-10,-10,70,50)
        clean,clean_measurements=_layered_context(*values,physical_region=region)
        self.assertEqual(clean,[])
        x,y=73,44
        index=(y*80+x)*4
        for side,(source,size) in enumerate(values[4]):
            pixels=bytearray(source)
            pixels[index:index+4]=bytes((255,0,0,255))
            values[4][side]=(bytes(pixels),size)
        failures,measurements=_layered_context(*values,physical_region=region)
        self.assertEqual([(f.get('side'),f.get('pixel')) for f in failures],
                         [(0,[x-9.5,y-9.5]),(1,[x-9.5,y-9.5])])
        self.assertEqual([m['counts'] for m in clean_measurements if m['category']=='paint-strata'],
                         [m['counts'] for m in measurements if m['category']=='paint-strata'])

    def test_actual_order_change_does_not_become_unknown_environment(self):
        values=synthetic();stack=values[2]['resources']['paint_stack'];stack['commands'].reverse()
        for i,command in enumerate(stack['commands']):command['ordinal']=i
        for layer in stack['layers']:layer['submitted_membership'][0]['command']=1-layer['packed_index']
        failures,_=_layered_context(*values)
        self.assertTrue(any(f['category']=='visual' for f in failures))

    def test_focus_outline_and_zero_blur_shadow_are_supported(self):
        for focus in (True,False):
            values=synthetic();native,web=values[2:4];stack=native['resources']['paint_stack']
            for layer in stack['layers']:layer['submitted_membership'][0]['command']+=1
            stack['commands'].insert(0,dict(ordinal=0,kind=2,first=0,count=1,atlas_page=4294967295))
            actual=dict(bounds=box(),color=[0,0,1,1 if focus else .2],opacity=1,translation=[0,0],radius=0,
                        effect_kind=2 if focus else 0,outline_width=1,outline_offset=1,offset=[0,0],blur=0,spread=2)
            stack['layers'].append(dict(source_material_id='effect:1',owner=dict(index=0,generation=1),fragment=dict(index=0,generation=1),
                publication_revision=1,in_fragment=True,in_submitted_scene=True,packed_index=0,kind=2,atlas_page=4294967295,
                submitted_membership=[dict(command=0,instance=0)],primitive=dict(index=0,generation=1),actual=actual,role='focus' if focus else 'shadow'))
            style=web['resources']['paint_stack']['layers'][0]['style']
            if focus:style.update({'outline-color':'rgb(0, 0, 255)','outline-style':'solid','outline-width':'1px','outline-offset':'1px'})
            else:style['box-shadow']='rgba(0, 0, 255, 0.2) 0px 0px 0px 2px'
            for side in range(2):
                pixels=bytearray(values[4][side][0])
                for y in range(60):
                    for x in range(80):
                        ring=8<=x<52 and 8<=y<42 and not ((9<=x<51 and 9<=y<41) if focus else (10<=x<50 and 10<=y<40))
                        if ring:pixels[(y*80+x)*4:(y*80+x+1)*4]=bytes((0,0,255,255) if focus else (204,204,255,255))
                values[4][side]=(bytes(pixels),(80,60))
            failures,_=_layered_context(*values)
            self.assertEqual(failures,[])

    def test_uncaptured_shadow_support_is_incomplete_without_clamping(self):
        values=synthetic();values[3]['resources']['paint_stack']['layers'][0]['style']['box-shadow']='rgb(0, 0, 0) 0px 0px 80px 0px'
        with self.assertRaises(RunError) as caught:_layered_context(*values)
        self.assertEqual(caught.exception.code,4)

    def test_soft_shadow_uses_independent_rect_gaussian_and_tail_metrics(self):
        values=synthetic();native,web=values[2:4];stack=native['resources']['paint_stack']
        for layer in stack['layers']:layer['submitted_membership'][0]['command']+=1
        stack['commands'].insert(0,dict(ordinal=0,kind=2,first=0,count=1,atlas_page=4294967295))
        actual=dict(bounds=box(),color=[0,0,0,.2],opacity=1,translation=[0,0],radius=0,
                    effect_kind=6,outline_width=0,outline_offset=0,offset=[0,0],blur=2,spread=0,
                    shadow_caster_inset=0)
        stack['layers'].append(dict(source_material_id='effect:1',owner=dict(index=0,generation=1),fragment=dict(index=0,generation=1),
            publication_revision=1,in_fragment=True,in_submitted_scene=True,packed_index=0,kind=2,atlas_page=4294967295,
            submitted_membership=[dict(command=0,instance=0)],primitive=dict(index=0,generation=1),actual=actual,role='shadow'))
        web['resources']['paint_stack']['layers'][0]['style']['box-shadow']='rgba(0, 0, 0, 0.2) 0px 0px 2px 0px'
        values[5].update({'shadow.coverage_mass_relative_error':.05,'shadow.projection_relative_error':.05,
                          'shadow.profile_max_error':.02,'shadow.tail_max_error':2/255,'overlap.contribution_max_error':.05})
        for side in range(2):
            pixels=bytearray(values[4][side][0])
            for y in range(60):
                for x in range(80):
                    if 10<=x<50 and 10<=y<40:continue
                    px,py=x+.5,y+.5;root2=math.sqrt(2)
                    # Closed-form separable Gaussian for a rectangle; no call
                    # to the consumer's midpoint-rounded-box integration.
                    alpha=.2/4*(math.erf((50-px)/root2)-math.erf((10-px)/root2))*(math.erf((40-py)/root2)-math.erf((10-py)/root2))
                    byte=round(255*(1-alpha));pixels[(y*80+x)*4:(y*80+x+1)*4]=bytes((byte,byte,byte,255))
            values[4][side]=(bytes(pixels),(80,60))
        failures,measured=_layered_context(*values)
        self.assertEqual(failures,[])
        self.assertTrue(any(row['category']=='shadow' for row in measured))
        for side, (rgba, size) in enumerate(values[4]):
            pixels = bytearray(rgba)
            offset = (20 * size[0] + 10) * 4
            pixels[offset:offset+4] = bytes((255,255,255,255))
            values[4][side] = (bytes(pixels), size)
        failures,_ = _layered_context(*values)
        self.assertTrue(any(failure['message'] == 'independent flat/material/guard color differs'
                            for failure in failures))
        shifted_origin=box(0,0)
        rows,_=_native_paint_inventory(native,shifted_origin)
        shadow=next(row for row in rows if row['kind']=='shadow')
        self.assertTrue(shadow['knockout'])
        self.assertEqual(_layer_coverage(shadow,(12,20),1),(0,False))
        self.assertEqual(_layer_coverage(shadow,(10.5,20),1),(0,False))
        actual['shadow_caster_inset'] = 1
        rows,_ = _native_paint_inventory(native,shifted_origin)
        inset_shadow = next(row for row in rows if row['kind'] == 'shadow')
        web_rows,_ = _web_paint_inventory(web,shifted_origin,dpr=1.5)
        web_shadow = next(row for row in web_rows if row['kind'] == 'shadow')
        self.assertEqual(inset_shadow['caster_inset'], web_shadow['caster_inset'])
        self.assertEqual(web_shadow['caster_inset'], 1)
        for row in (web_shadow, inset_shadow):
            self.assertGreater(_layer_coverage(row,(10.5,20),1.5)[0], .5)
            self.assertEqual(_layer_coverage(row,(12,20),1.5),(0,False))
        del actual['shadow_caster_inset']
        with self.assertRaises(ProtocolError):
            _native_paint_inventory(native,shifted_origin)
        actual['effect_kind']=0
        rows,_=_native_paint_inventory(native,shifted_origin)
        legacy=next(row for row in rows if row['kind']=='shadow')
        self.assertFalse(legacy['knockout'])
        self.assertGreater(_layer_coverage(legacy,(12,20),1)[0],.9)


if __name__=='__main__':unittest.main()
