"""Finite calibration math/schema/evidence mechanisms, explicitly simulated inputs."""
from copy import deepcopy
import json
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from demo_differential.calibration import (POLICY,CAPS,candidate_rows,control_cells,mutated_cells,
    png_metadata,verify_profile_evidence,evidence_manifest,outline_point,outline_witness,measure_controls,
    weak_fill_pixel_matches,control_icon_outlines,control_text_origin,software_box_source_over,
    hard_clip_matches_device_grid,physical_box_coverage,_ProfileProof,_measure_control_pixels,canvas_guard,sha,
    verify_transparent_probe)
from demo_differential.protocol import ProtocolError,FIXTURES,read,validate
from demo_differential.adapters import RunError
from demo_differential.glyph_witness import GlyphWitness, place
from demo_differential.reporting import write_json


class CalibrationTests(unittest.TestCase):
    def test_canvas_spans_include_the_first_panel_pixel_and_exclude_the_last(self):
        # At this synthetic scale x=12 and x=36 are exact pixel centers.
        dpr=.125
        size=(round(1280*dpr),round(900*dpr))
        panel=dict(x=12,y=4,width=24,height=900,rgb=[17,17,17])
        corpus={'panels':[panel]}
        trial={'board':'train'}
        clears=([0,0,0,1],[1,1,1,1])
        observations=[{'capture':{'dpr':dpr,'clear_rgba':rgba}} for rgba in clears]
        images=[]
        for rgba in clears:
            pixels=bytearray(bytes(round(value*255) for value in rgba)*(size[0]*size[1]))
            for y in range(size[1]):
                for x in (1,2,3):
                    offset=(y*size[0]+x)*4
                    pixels[offset:offset+4]=bytes((17,17,17,255))
            images.append((bytes(pixels),size))
        with patch('demo_differential.calibration.control_cells',return_value=[]):
            self.assertEqual(canvas_guard(corpus,trial,observations,images),({},set()))
            for x in (0,1,3,4):
                damaged=bytearray(images[0][0])
                damaged[x*4]^=255
                self.assertEqual(canvas_guard(corpus,trial,observations,[(bytes(damaged),size),images[1]])[1],
                                 {'guard.complete-canvas'})

    def test_transparent_spans_keep_the_clear_gaps_and_fractional_edges(self):
        dpr = 1.5
        width, height = 32, 16
        source = dict(kind='alpha', rgb=[128, 64, 32], source_alpha=.5)
        cells = [dict(source, rect=dict(x=x, y=2.5, width=4, height=3)) for x in (3, 13)]
        paint = bytes([64, 32, 16, 128])
        raw = bytearray(4 * width * height)
        for y in range(height):
            for x in range(width):
                if any(r['x'] <= (x+.5)/dpr < r['x']+r['width'] and
                       r['y'] <= (y+.5)/dpr < r['y']+r['height'] for r in (cell['rect'] for cell in cells)):
                    offset = 4 * (y * width + x)
                    raw[offset:offset+4] = paint
        edge = 4 * (5 * width + 3)
        raw[edge:edge+4] = paint
        trial = dict(board='train', fault='none')
        prefix = Path('control')

        with tempfile.TemporaryDirectory() as directory, patch(
                'demo_differential.calibration.mutated_cells', return_value=cells):
            data = Path(directory) / 'data.rgba'
            receipt = Path(directory) / 'transparent-probe.json'
            paths = {'control/data.rgba':data, 'control/transparent-probe.json':receipt}

            def verify(pixels):
                data.write_bytes(pixels)
                write_json(receipt, dict(raw=data.name, raw_sha256=sha(data), width=width, height=height, dpr=dpr,
                    readback_id=2, fence_id=2, fence_completed=True, cells=cells, clear_rgba=[0]*4,
                    storage='native-encoded-SDR/premultiplied'))
                verify_transparent_probe(prefix, {}, trial, paths, 1, (width, height, dpr))

            verify(raw)
            for x, y in ((0, 5), (15, 5), (31, 5), (8, 0), (10, 15)):
                with self.subTest(x=x, y=y), self.assertRaisesRegex(RunError, 'guard is not zero RGBA'):
                    damaged = raw.copy()
                    damaged[4 * (y * width + x) + 3] = 1
                    verify(damaged)

    def test_calibration_replay_is_once_per_invocation_with_exact_inputs(self):
        profile={'identity':'pilot','metrics':[{'threshold':.25}]}
        manifest={'fonts':['fixed']}
        evidence=(manifest,{},ROOT)
        decoder=SimpleNamespace(__file__=str(ROOT/'out/decoder/PIL/Image.py'))
        with patch('demo_differential.calibration._verified_thresholds',return_value={'geometry':.25}) as replay:
            proof=_ProfileProof(profile,evidence,decoder,'native')
            self.assertEqual(proof.thresholds_for(profile,decoder,'native'),{'geometry':.25})
            self.assertEqual(proof.thresholds_for(profile,decoder,'native'),{'geometry':.25})
            replay.assert_called_once_with(profile,evidence,decoder,'native')
        manifest['fonts'].clear()
        proof.manifest()['fonts'].clear()
        self.assertEqual(proof.manifest()['fonts'],['fixed'])
        for candidate,library,binary in (({**profile,'identity':'other'},decoder,'native'),
                                         (profile,decoder,'other'),
                                         (profile,SimpleNamespace(__file__='other.py'),'native')):
            with self.assertRaises(RunError):
                proof.thresholds_for(candidate,library,binary)

    def test_clip_boundary_preserves_half_open_device_samples(self):
        requested = dict(x=340.5, y=172.5, width=24, height=24)
        for dpr, left, top in ((1, 340, 172), (1.25, 426, 216), (1.5, 511, 259), (2, 681, 345)):
            aligned = dict(x=left/dpr, y=top/dpr, width=24, height=24)
            self.assertTrue(hard_clip_matches_device_grid(requested, aligned, dpr))
            self.assertFalse(hard_clip_matches_device_grid(requested, {**aligned, 'width': 24+1/dpr}, dpr))
        self.assertFalse(hard_clip_matches_device_grid(requested, requested, 1))

    def test_hinted_witness_uses_physical_origin_and_its_own_phase(self):
        source = dict(actual_font_sha256='face', content='A')
        ink = GlyphWitness(-1, -2, 2, 2, bytes((0, 128, 255, 0)))
        x = 20.5
        y = 40.5
        directwrite = ('directwrite-3x1', {('face','A',12,3): ink})
        fontations = ('fontations-skia-a8', {('face','A',12,0): ink})
        self.assertEqual(place(directwrite,source,12,(x,y),1.5),(ink,30,61))
        self.assertEqual(place(fontations,source,12,(x,y),1.5),(ink,31,61))
        self.assertEqual(ink.at(-1,-1),255)
        self.assertEqual(ink.at(-2,-1),0)
        with self.assertRaises(ProtocolError):
            place(directwrite,{**source,'actual_font_sha256':'other'},12,(x,y),1.5)

    def test_weak_fill_requires_the_independent_raster_bytes(self):
        rect=dict(x=130.5,y=78.5,width=22,height=24)
        corner=physical_box_coverage(rect,228.5,117.5,1.5)
        self.assertEqual(corner,.1875)
        fg,bg=[4]*3,[0]*3
        self.assertTrue(weak_fill_pixel_matches([1]*3,fg,bg,corner,software=False))
        self.assertTrue(weak_fill_pixel_matches([0]*3,fg,bg,corner,software=True))
        self.assertFalse(weak_fill_pixel_matches([0]*3,fg,bg,corner,software=False))
        self.assertFalse(weak_fill_pixel_matches([1]*3,fg,bg,corner,software=True))
        for software in (False,True):
            for foreground,background in (([1]*3,[0]*3),([254]*3,[255]*3)):
                self.assertTrue(weak_fill_pixel_matches(foreground,foreground,background,1,software=software))
                self.assertFalse(weak_fill_pixel_matches(background,foreground,background,1,software=software))
                self.assertTrue(weak_fill_pixel_matches(background,foreground,background,0,software=software))
                self.assertFalse(weak_fill_pixel_matches(foreground,foreground,background,0,software=software))
        self.assertTrue(weak_fill_pixel_matches([1]*3,[2]*3,[0]*3,.75,software=False))
        self.assertTrue(weak_fill_pixel_matches([2]*3,[2]*3,[0]*3,.75,software=False))
        self.assertFalse(weak_fill_pixel_matches([0]*3,[2]*3,[0]*3,.75,software=False))

    def test_independent_outline_winding_hole_and_distance(self):
        outer=[[0,0],[10,0],[10,10],[0,10],[0,0]]
        hole=[[3,3],[3,7],[7,7],[7,3],[3,3]]
        self.assertEqual(outline_point([outer,hole],1,5),(True,1))
        self.assertEqual(outline_point([outer,hole],5,5),(False,2))
        self.assertEqual(outline_point([outer,hole],12,5),(False,2))
        glyph=dict(bounds=[0,0,10,10],contours=[outer,hole])
        self.assertIs(outline_witness(glyph,1,5,.5),True)
        self.assertIs(outline_witness(glyph,5,5,.5),False)
        self.assertIs(outline_witness(glyph,10.5,5,.5),None)
        self.assertIs(outline_witness(glyph,11,5,.5),False)
        self.assertEqual(CAPS['pixels.coverage_local_relative_error'],.05)
        self.assertEqual(CAPS['text.projection_relative_error'],.05)

    def test_bounded_outline_witness_matches_the_full_segment_search(self):
        outer=[[0,0],[9,1],[10,10],[0,9],[0,0]]
        hole=[[3,3],[3,7],[7,7],[7,3],[3,3]]
        prior=dict(bounds=[0,0,10,10],contours=[outer,hole])
        for x in (-1,0,1,2.9,3,3.001,5,8.9,9,9.9,10,11):
            for y in (-1,0,1,2.9,4,5,7,9.1,10,11):
                inside,distance=outline_point(prior['contours'],x,y)
                for tolerance in (0,.001,.125,.5,1,1.5,distance):
                    self.assertIs(outline_witness(prior,x,y,tolerance),inside if distance>tolerance else None)

    def test_actual_control_text_origin_checks_primary_line_and_raster_motion(self):
        rect=dict(x=20,y=40,width=30,height=32)
        line=dict(units=1000,ascent=1069,descent=-293)
        native=dict(layout_origin=[20,60],raster_origin=[20,60])
        reference=dict(layout_origin=[20,60])
        self.assertEqual(control_text_origin(native,rect,line,12,1.5,native=True),native['raster_origin'])
        self.assertEqual(control_text_origin(reference,rect,line,12,1.5,native=False),reference['layout_origin'])
        for fields,native_side in ((dict(layout_origin=[21,60]),False),
                                   (dict(layout_origin=[20,58]),False),
                                   (dict(layout_origin=[20,59],raster_origin=[20,60]),True),
                                   (dict(layout_origin=[20,60],raster_origin=[20,62]),True),
                                   (dict(layout_origin=[20,60],raster_origin=[20,float('nan')]),True)):
            with self.subTest(fields=fields,native=native_side),self.assertRaises(ProtocolError):
                control_text_origin(fields,rect,line,12,1.5,native=native_side)

    def test_formal_icon_checks_viewport_and_atlas_origin_independently(self):
        rect=dict(x=32,y=40,width=12,height=12)
        cell=dict(rect=rect,font_size=12)
        prior=dict(units=1024,ascent=896)
        layer=dict(ink_instances=[dict(raster_origin=[32,51])])
        native=dict(source=dict(icon_layers=[layer]))
        web=dict(source=dict(svg=dict(bounds=rect.copy())))
        outlines=control_icon_outlines(cell,(native,web),(prior,),1)
        self.assertEqual(outlines[0][0][1],[32,51])
        self.assertEqual(outlines[1][0][1],[32,50.5])
        wrong=deepcopy(web)
        wrong['source']['svg']['bounds']['y']+=1
        with self.assertRaises(ProtocolError):
            control_icon_outlines(cell,(native,wrong),(prior,),1)
        layer['ink_instances'][0]['raster_origin'][1]+=1
        with self.assertRaises(ProtocolError):
            control_icon_outlines(cell,(native,web),(prior,),1)
    def test_frozen_candidate_and_holdout_are_independent(self):
        positive={'simulated-train':{name:0 for name in POLICY}}
        holdout={'simulated-holdout':{name:0 for name in POLICY}}
        negative={'simulated-negative':{name:max(values[-1],1) for name,values in POLICY.items()}}
        rows=candidate_rows(positive,holdout,negative)
        self.assertEqual([r['identity'] for r in rows],list(POLICY))
        for row in rows:
            self.assertEqual(row['threshold'],max(row['quantization_floor'],row['positive_max']+row['margin']))
            self.assertLessEqual(row['threshold'],row['hard_cap'])
        for fault in ('positive-over-cap','holdout-over-candidate','negative-no-gap','missing','unknown-nan'):
            p,h,n=deepcopy((positive,holdout,negative))
            name='pixels.coverage_mass_relative_error'
            if fault=='positive-over-cap':p['simulated-train'][name]=.051
            elif fault=='holdout-over-candidate':h['simulated-holdout'][name]=.002
            elif fault=='negative-no-gap':n['simulated-negative'][name]=.001
            elif fault=='missing':n['simulated-negative'].pop(name)
            else:p['simulated-train'][name]=float('nan')
            with self.subTest(fault=fault),self.assertRaises(RunError):candidate_rows(p,h,n)

    def test_failed_candidate_identifies_the_control_and_measured_bound(self):
        train={'train-0':{name:0 for name in POLICY}}
        holdout={'holdout-5':{name:0 for name in POLICY}}
        negatives={'negative-1':{name:1 for name in POLICY}}
        holdout['holdout-5']['pixels.coverage_mass_relative_error']=.038
        with self.assertRaisesRegex(RunError, r'pixels\.coverage_mass_relative_error: holdout holdout-5 measured 0\.038 exceeds 0\.001'):
            candidate_rows(train,holdout,negatives)

    def test_old_handwritten_profile_cannot_validate_or_publish(self):
        template=read(FIXTURES/'profiles/pilot-pinned-font.uncalibrated.json')
        validate('profile',template)
        with self.assertRaises(RunError):verify_profile_evidence(template)
        old=deepcopy(template)
        old.pop('calibration_kind')
        old['calibrated']=True
        with self.assertRaises(ProtocolError):validate('profile',old)
        wrong=deepcopy(template)
        wrong['color']={'profile':'sRGB-SDR','alpha':'opaque','channel_order':'RGBA'}
        with self.assertRaises(ProtocolError):validate('profile',wrong)

    def test_consuming_a_profile_compares_the_reconstructed_rows(self):
        metrics = [{'identity': 'geometry.logical_px', 'threshold': .25}]
        profile = {'calibrated': True, 'metrics': deepcopy(metrics)}
        evidence = ({}, {}, ROOT)
        with patch('demo_differential.calibration.validate'), \
             patch('demo_differential.calibration.evidence_manifest', return_value=evidence), \
             patch('demo_differential.calibration._reconstruct_metrics', return_value=metrics) as reconstruct:
            self.assertEqual(verify_profile_evidence(profile), {'geometry.logical_px': .25})
            reconstruct.assert_called_once_with(evidence, None, None)
            profile['metrics'][0]['threshold'] = .26
            with self.assertRaisesRegex(RunError, 'metrics do not reconstruct'):
                verify_profile_evidence(profile)

    def test_train_holdout_content_and_fault_input_are_frozen(self):
        corpus=read(FIXTURES/'pilot-calibration.json')
        before=deepcopy(corpus)
        a,b=control_cells(corpus,'train'),control_cells(corpus,'holdout')
        self.assertEqual(len(a),384)
        self.assertLessEqual(len(a),384)
        self.assertEqual(len(b),312)
        self.assertTrue(set(corpus['train']['text']).isdisjoint(corpus['holdout']['text']))
        self.assertTrue(set(corpus['train']['phase_text']).isdisjoint(corpus['holdout']['text']))
        holdout_ids={cell['identity'] for cell in b}
        holdout_rects=[cell['rect'] for cell in b]
        for kind in ('clip','icon','sourceover','shadow','text'):
            extra=[cell for cell in a if cell['identity'] not in holdout_ids and cell['kind']==kind]
            self.assertTrue(extra)
            self.assertTrue(all(cell['rect'] not in holdout_rects for cell in extra))
            self.assertTrue(all(any(coordinate%1 for coordinate in (cell['rect']['x'],cell['rect']['y'])) for cell in extra))
        moved=mutated_cells(corpus,'train','translate-all')
        self.assertTrue(all(y['rect']['x']==x['rect']['x']+1 for x,y in zip(a,moved)))
        erased=mutated_cells(corpus,'train','delete-icon')
        self.assertEqual(sum(bool(c.get('omit_draw')) for c in erased),1)
        self.assertEqual(corpus,before)
        self.assertEqual(corpus['masks'],[])

    def test_alpha_and_opacity_are_separate_actual_inputs(self):
        corpus=read(FIXTURES/'pilot-calibration.json')
        cells=control_cells(corpus,'train')
        for fault,changed,stable in [('alpha-squared','source_alpha','paint_opacity'),
                                    ('opacity-squared','paint_opacity','source_alpha')]:
            mutated=mutated_cells(corpus,'train',fault)
            pairs=[(a,b) for a,b in zip(cells,mutated) if a['kind']=='alpha']
            self.assertTrue(any(a[changed]!=b[changed] for a,b in pairs))
            self.assertTrue(all(a[stable]==b[stable] and b[changed]==a[changed]**2 for a,b in pairs))

    def test_chromatic_glyph_controls_preserve_neutral_and_disjoint_source_samples(self):
        corpus=read(FIXTURES/'pilot-calibration.json')
        by_board=[]
        for board in ('train','holdout'):
            rows=[cell for cell in control_cells(corpus,board) if cell['kind']=='text']
            chromatic=[row for row in rows if len(set(row['foreground']))>1]
            self.assertEqual(len(chromatic),48)
            self.assertEqual({row['font_size'] for row in chromatic},set(corpus['font_sizes']))
            self.assertEqual({row['font_weight'] for row in chromatic},set(corpus['font_weights']))
            self.assertTrue(any(row['content'].isascii() for row in chromatic))
            self.assertTrue(any(not row['content'].isascii() for row in chromatic))
            self.assertTrue(any(row['foreground']==[0,0,0] for row in rows))
            self.assertTrue(any(row['foreground']==[255,255,255] for row in rows))
            by_board.append({row['content'] for row in chromatic})
        self.assertTrue(by_board[0].isdisjoint(by_board[1]))

    def test_translucent_shadow_still_checks_dual_background_alpha(self):
        black, white = [0, 0, 0], [255, 255, 255]
        shadow = dict(identity='shadow', kind='shadow', rect=dict(x=24, y=24, width=12, height=12),
                      radius=2, foreground=black, background=white,
                      shadow=dict(rgb=black, alpha=.5, offset=[0, 0], blur=4, spread=0),
                      occluding_fill=dict(rgb=white, alpha=.5))
        cells = [shadow]
        observed = [dict(identity='shadow', kind='shadow', rect=shadow['rect'], source=dict(
            foreground=black, alpha=.5, source_alpha=.5, paint_opacity=1, encoded_rgba=[0, 0, 0, .5], opacity=1,
            radius=2, offset=[0, 0], blur=4, spread=0,
            occluding_fill=dict(foreground=white, source_alpha=.5, paint_opacity=1)))]
        for panel, background in enumerate((black, white)):
            identity = f'p{panel}.alpha0'
            rect = dict(x=4 + 8 * panel, y=4, width=4, height=4)
            cells.append(dict(identity=identity, kind='alpha', rect=rect, foreground=black, background=background,
                              source_alpha=.5, paint_opacity=1))
            observed.append(dict(identity=identity, kind='alpha', rect=rect, source=dict(foreground=black, alpha=.5,
                source_alpha=.5, paint_opacity=1, encoded_rgba=[0, 0, 0, .5], opacity=1)))
        snapshots = [dict(capture={'dpr': 1}, controls=observed)] * 2
        images = [(bytes([255]) * (64 * 64 * 4), (64, 64))] * 2
        with patch('demo_differential.calibration.control_cells', return_value=cells), \
                patch('demo_differential.calibration.canvas_guard', return_value=({}, set())):
            inputs=({'alpha': [.5], 'alpha_rgb': black}, {'board': 'train'}, snapshots, images, {})
            details={}
            values, failures=measure_controls(*inputs,details=details)
            self.assertEqual((values,failures),measure_controls(*inputs))
            pixel_results={}
            cached_details={}
            self.assertEqual(measure_controls(*inputs,details=cached_details,pixel_results=pixel_results),
                             (values,failures))
            self.assertEqual(cached_details,details)
            with patch('demo_differential.calibration._measure_control_pixels',
                       side_effect=AssertionError('identical control pixels measured again')), \
                    patch('demo_differential.calibration.verify_native_control_geometry',
                          side_effect=ProtocolError('wrong submitted command')) as verify:
                repeated_details={}
                self.assertIn('source.geometry-order-membership',
                              measure_controls(*inputs,details=repeated_details,pixel_results=pixel_results)[1])
                self.assertEqual(verify.call_count,len(cells))
                self.assertEqual(repeated_details['metrics'],details['metrics'])

            # A changed raw pixel in just one control must miss even when the
            # input request and actual control sources are otherwise identical.
            changed=bytearray(images[0][0])
            changed[(30*64+30)*4]=0
            different=(inputs[0],inputs[1],inputs[2],[(bytes(changed),(64,64)),images[1]],inputs[4])
            count=len(pixel_results)
            self.assertEqual(measure_controls(*different,pixel_results=pixel_results),
                             measure_controls(*different))
            self.assertEqual(len(pixel_results),count+1)
        self.assertIn('shadow.independent-gaussian-profile', failures)
        self.assertIn('alpha.independent-unmix', failures)
        first=details['first_hard_failures']['shadow.independent-gaussian-profile']
        self.assertEqual((first['control'],first['side']),('shadow','native'))
        self.assertEqual(first['logical_rect'],shadow['rect'])
        self.assertEqual(len(first['physical_pixel']),2)
        self.assertEqual(details['first_hard_failures']['alpha.independent-unmix']['controls'],
                         ['p0.alpha0','p1.alpha0'])
        for name, row in details['metrics'].items():
            self.assertEqual((row['value'],row['hard_cap']),(values[name],CAPS[name]))

    def test_ink_edge_and_solid_color_are_measured_independently(self):
        from demo_differential.pilots import FONTS
        fingerprint=next(face['sha256'] for face in FONTS if face['identity']=='noto-sans' and face['weight']==400)
        rect=dict(x=10,y=10,width=10,height=10)
        white=[255,255,255]
        cell=dict(identity='p0.glyph0',kind='text',rect=rect,content='A',font_size=12,font_weight=400,
                  foreground=white,background=[0,0,0])
        source=dict(foreground=white,alpha=1,source_alpha=1,paint_opacity=1,encoded_rgba=[1,1,1,1],opacity=1,
                    layout_origin=[10,20],actual_font_sha256=fingerprint,primary_font_sha256=fingerprint,
                    content='A',font_size=12,font_weight=400,advance=8,glyph_id=25,ink_boxes=[rect])
        observations=[dict(capture={'dpr':1},controls=[dict(identity=cell['identity'],kind='text',rect=rect,source=source)])]*2
        priors={fingerprint+':line':{},fingerprint+':A':dict(glyph_id=25,units=12,advance=8,bounds=[0,0,8,8],
                    contours=[[[0,0],[8,0],[8,8],[0,8],[0,0]]])}
        web=bytearray((0,0,0,255)*32*32)
        for y in range(12,20):
            for x in range(10,18):
                i=4*(y*32+x)
                web[i:i+3]=bytes(white)
        with patch('demo_differential.calibration.control_cells',return_value=[cell]), \
                patch('demo_differential.calibration.canvas_guard',return_value=({},set())), \
                patch('demo_differential.calibration.control_text_origin',return_value=[10,20]):
            for x,y,is_core in ((10,14,False),(13,15,True)):
                native=web.copy()
                i=4*(y*32+x)
                native[i:i+3]=bytes([128]*3)
                images=[(native,(32,32)),(web,(32,32))]
                details={}
                values,failures=measure_controls({'alpha':[]},{'board':'train'},observations,images,priors,details=details)
                self.assertGreater(values['text.coverage_mass_relative_error'],0)
                self.assertEqual(values['color.text_interior_delta_e00']>1,is_core)
                self.assertEqual('font.independent-outline' in failures,is_core)
                if is_core:
                    self.assertEqual(details['metrics']['color.text_interior_delta_e00']['physical_pixel'],[x,y])

    def test_fractional_box_uses_its_source_geometry_to_bound_antialiasing(self):
        rect=dict(x=10.75,y=10.75,width=8,height=8)
        cell=dict(identity='p0.fill',kind='fill',rect=rect,foreground=[255]*3,background=[0]*3)
        row=dict(identity=cell['identity'],kind='fill',rect=rect,source=dict(foreground=[255]*3,alpha=1,
                 source_alpha=1,paint_opacity=1,encoded_rgba=[1,1,1,1],opacity=1))
        observations=[dict(capture={'dpr':1},controls=[row])]*2
        image=bytearray((0,0,0,255)*32*32)
        for y in range(10,19):
            for x in range(10,19):
                width=min(x+1,18.75)-max(x,10.75)
                height=min(y+1,18.75)-max(y,10.75)
                i=4*(y*32+x)
                image[i:i+3]=bytes([round(255*width*height)]*3)
        with patch('demo_differential.calibration.control_cells',return_value=[cell]), \
                patch('demo_differential.calibration.canvas_guard',return_value=({},set())):
            inputs=({'alpha':[]},{'board':'holdout'},observations,[(image,(32,32))]*2,{})
            self.assertEqual(measure_controls(*inputs)[1],[])
            # Even the same leaked pixel on both sides must fail the source gate.
            i=4*(10*32+8)
            image[i:i+3]=bytes([32]*3)
            details={}
            _,failures=measure_controls(*inputs,details=details)
            name='geometry.independent-shape-or-guard'
            self.assertIn(name,failures)
            self.assertEqual(details['first_hard_failures'][name]['physical_pixel'],[8,10])

    def test_icon_failure_keeps_json_rgb8_and_first_coordinate(self):
        rect=dict(x=2,y=3,width=2,height=2)
        cell=dict(kind='icon',rect=rect,foreground=[255]*3,background=[0]*3)
        actual=[{'source':{'ink_boxes':[rect]}}]*2
        crops=[bytes((128,128,128,255))*4,bytes((255,255,255,255))*4]
        outlines=[[(None,(2,3),1)]]*2
        with patch('demo_differential.glyph_witness.icon_ink_at',return_value=True), \
                patch('demo_differential.calibration.outline_witness',return_value=True):
            for raster,contours in (((),None),(None,outlines)):
                with self.subTest(raster=raster):
                    _,failures=_measure_control_pixels(cell,actual,crops,(2,3,4,5),1,False,
                                                       None,None,contours,raster)
                    witness=failures['icon.independent-outline']
                    self.assertEqual(witness,dict(side='native',physical_pixel=[2,3],
                                                  expected='ink',observed_rgb=[128]*3))
                    self.assertEqual(json.loads(json.dumps(witness)),witness)

    def test_independent_overlap_allows_the_exact_software_edge_byte_encoding(self):
        background=[0,0,0]
        first,second=[17,83,201],[201,17,83]
        rect=dict(x=10.75,y=10.75,width=8,height=8)
        cell=dict(identity='p0.sourceover',kind='sourceover',rect=rect,foreground=first,background=background,
                  rgb=first,source_alpha=.5,second_rgb=second,second_alpha=.5)
        row=dict(identity=cell['identity'],kind='sourceover',rect=rect,source=dict(
            foreground=first,alpha=.5,source_alpha=.5,paint_opacity=1,encoded_rgba=[*[v/255 for v in first],.5],
            opacity=1,second_foreground=second,second_alpha=.5,primitive_index=0,primitive_index_commands=[0],
            second_primitive_index=1,second_primitive_index_commands=[1],clip_kind='viewport',translation=[0,0],
            second_translation=[0,0]))
        prov=dict(browser=dict(version='141.0.7390.37',headless=True,actual_gpu=dict(feature_status=dict(
            rasterization='disabled_software',gpu_compositing='disabled_software'))))
        commands=[dict(kind='quad',first_instance=i,instance_count=1) for i in range(2)]
        observations=[dict(capture={'dpr':1},controls=[row],submitted_commands=commands),
                      dict(capture={'dpr':1},controls=[row],provenance=prov)]
        web=bytearray((0,0,0,255)*32*32)
        native=web.copy()
        for y in range(10,19):
            for x in range(10,19):
                k=(min(x+1,18.75)-max(x,10.75))*(min(y+1,18.75)-max(y,10.75))
                i=4*(y*32+x)
                web[i:i+3]=bytes(software_box_source_over(background,(first,second),(.5,.5),k))
                a=.5*k
                native[i:i+3]=bytes(round(v*a+round(u*a)*(1-a)) for u,v in zip(first,second))
        i=4*(10*32+10)
        self.assertEqual(tuple(web[i:i+3]),(6,1,7))
        with patch('demo_differential.calibration.control_cells',return_value=[cell]), \
                patch('demo_differential.calibration.canvas_guard',return_value=({},set())):
            inputs=({'alpha':[]},{'board':'holdout'},observations,[(native,(32,32)),(web,(32,32))],{})
            values,failures=measure_controls(*inputs)
            self.assertEqual(failures,[])
            self.assertGreater(values['overlap.contribution_max_error'],0)
            observations[1].pop('provenance')
            self.assertIn('overlap.output-material',measure_controls(*inputs)[1])
            observations[1]['provenance']=prov
            web[i+1]=0
            self.assertIn('overlap.output-material',measure_controls(*inputs)[1])

    def test_seven_font_scope_and_fixed_glyph_layout(self):
        from demo_differential.pilots import FONTS
        corpus=read(FIXTURES/'pilot-calibration.json')
        template=read(FIXTURES/'profiles/pilot-pinned-font.uncalibrated.json')
        self.assertEqual(template['font_hashes'],[f['sha256'] for f in FONTS])
        self.assertEqual(len(template['scope']['font_sizes_weights']),12)
        glyphs=[c for c in control_cells(corpus,'holdout') if c['kind']=='text']
        self.assertEqual(len(glyphs),192)
        self.assertTrue(all(c['rect']['y']+c['rect']['height']+4<760 for c in glyphs))

    def test_png_crc_chunks_and_true_rgb_format(self):
        def chunk(kind,data):
            return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
        png=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',1,1,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(b'\0\x11\x53\xc9'))+chunk(b'IEND',b'')
        with tempfile.TemporaryDirectory(dir=ROOT/'out') as directory:
            path=Path(directory)/'simulated.png'
            path.write_bytes(png)
            facts=png_metadata(path)
            self.assertEqual(facts['format'],'PNG RGB8')
            self.assertEqual(facts['color_chunks'],[])
            for broken in (png[:-1],png+b'x',png[:35]+bytes([png[35]^1])+png[36:]):
                path.write_bytes(broken)
                with self.assertRaises(ProtocolError):png_metadata(path)

    def test_summary_without_owned_capture_evidence_is_rejected(self):
        template=read(FIXTURES/'profiles/pilot-pinned-font.uncalibrated.json')
        template['calibrated']=True
        # Explicit mechanism forgery, never a platform-generated profile.
        template['evidence']={'path':'out/absent/'+('0'*64)+'.json','sha256':'0'*64}
        with self.assertRaises(RunError):evidence_manifest(template)


if __name__=='__main__':unittest.main()
