"""Actual Chromium contracts. No paired native verdicts or synthetic browser substitutes.

Run prepare and fonts from docs/development/demo-reference-web.md first. Missing tools fail,
not skip. Generated requests, screenshots, reports and negative artifacts stay under out/.
"""
from copy import deepcopy
import base64
import hashlib
import json
import math
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from demo_reference_web import reference as web
from demo_reference_web import bootstrap
from demo_differential.protocol import validate

PREPARED = ROOT / os.environ.get('RYNUI_WEB_PREPARED', 'out/demo-differential/prepared')
FONT_FILE = ROOT / os.environ.get('RYNUI_WEB_FONTS', 'out/demo-differential/fonts/font-files.json')
OUT = ROOT / 'out/demo-differential/web-tests' / uuid.uuid4().hex


def action(step, kind, target='sample', parameters=None, **extra):
    return {'step': step, 'kind': kind, 'target': target, 'time_us': 0,
            'layer': 'observer' if kind == 'checkpoint' else 'external-props' if kind == 'external-props' else 'browser-input',
            'parameters': parameters or {}, 'preconditions': {}, **extra}


def request(demo='components/button/demo/basic.tsx', controls=None, data=None, slots=None, actions=None):
    lock = bootstrap.load_lock()
    fonts = json.loads(FONT_FILE.read_text(encoding='utf-8'))
    fixture = {'props': {'controls': controls} if controls else {}, 'data': data or {}, 'slots': slots or {},
               'parent_policy': 'accept', 'clock_epoch_us': 1760000000000000, 'seed': 1, 'timezone': 'UTC',
               'viewport': {'width': 640, 'height': 420, 'dpr': 1},
               'container': {'width': 580, 'height': 360, 'padding': 12, 'gap': 8, 'layout': 'row'},
               'theme': {'algorithm': 'default'}, 'locale': 'zh-CN', 'format_locale': 'zh-CN',
               'direction': 'ltr', 'fonts': [{k: f[k] for k in ('identity', 'sha256', 'face_index', 'weight')} for f in fonts],
               'font_policy': 'pinned', 'motion': 'disabled'}
    actions = actions or [action('capture', 'checkpoint')]
    checkpoints = [{'step': a['step'], 'targets': ['sample'] + list(controls or {}), 'layers': ['geometry', 'text', 'pixels'],
                    'rois': [{'identity': 'context', 'kind': 'sample-context', 'target': 'sample', 'guard_px': 2}]}
                   for a in actions if a['kind'] == 'checkpoint']
    source_path = 'components/' + demo.split('/')[1] + '/' + {
        'button': 'Button.tsx', 'input': 'Input.tsx', 'select': 'index.tsx'}[demo.split('/')[1]]
    source = Path(json.loads((PREPARED / 'prepared.json').read_text(encoding='utf-8'))['source'])
    definition = {'schema_version': 1, 'identity': 'antd665.' + demo.split('/')[1] + '.web-contract.v1',
                  'revision': 1, 'official': {'repository': lock['source']['repository'], 'commit': lock['source']['commit'],
                    'demo_path': demo, 'demo_sha256': lock['source']['demos'][demo],
                    'source_paths': [{'path': source_path, 'sha256': bootstrap.sha(source / source_path)}],
                    'adapter_id': web.ADAPTER_ID, 'adapter_sha256': web.adapter_sha256(),
                    'mode': 'official-component-adapted' if controls else 'official-demo',
                    'adaptation': [{'field': key, 'value': fixture[key], 'reason': 'Explicit Web contract input from public component API'}
                                   for key in ('props', 'slots', 'data', 'container', 'theme', 'parent_policy')] if controls else []},
                  'native': {'route': demo.split('/')[1], 'family': 'input', 'sample_id': 'sample',
                             'targets': list(controls or {'sample': {}}), 'source_function': 'web_contract',
                             'public_header': 'include/ryn/button.hpp'}, 'mapping': 'web-only', 'fixture': fixture,
                  'profile': 'linux-web-contract-pinned', 'actions': actions, 'checkpoints': checkpoints,
                  'oracle': [{'op': 'equals', 'step': checkpoints[-1]['step'], 'side': 'web',
                              'origin': 'independent-contract', 'path': 'resources.isolated_context', 'value': True}],
                  'features': ['web-contract'], 'dependencies': ['tools/demo_reference_web/app.tsx']}
    validate('case', definition)
    return {'schema_version': 1, 'nonce': uuid.uuid4().hex, 'definition': definition, 'font_files': fonts}


def click(target, prefix='click'):
    return [action(prefix + '-down', 'pointer-down', target, {'button': 'primary', 'x_fraction': .5, 'y_fraction': .5}),
            action(prefix + '-up', 'pointer-up', target, {'button': 'primary', 'x_fraction': .5, 'y_fraction': .5})]


class WebBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bootstrap.verify_prepared(PREPARED)
        OUT.mkdir(parents=True)

    def execute(self, req, name=None):
        output = OUT / (name or uuid.uuid4().hex)
        result = web.execute(req, PREPARED, output)
        records = web.validate_observations(output, req)
        return result, records, output

    def assert_select_tint_surface(self, initial, output):
        first_tile = initial['resources']['context_tiles'][0]
        tile = json.loads((output / first_tile['path']).read_bytes())
        layers = tile['paint_stack']['layers']
        owner, = (row for row in layers if 'gallery.select.filled' in row['owner_targets'] and
                  row['style']['background-color'] == 'rgba(0, 0, 0, 0.04)')
        witness = owner['isolated_tint']
        self.assertEqual(witness['bounds'], owner['actual']['bounds'])
        self.assertGreater(witness['command'], 0)
        members = [row for row in layers if row['backend_node_id'] in witness['members']]
        self.assertCountEqual([row['node_name'] for row in members], ['#text', 'path'])
        self.assertTrue(all(owner['backend_node_id'] in row['ancestry'] for row in members))
        self.assertFalse(any('isolated_tint' in row for row in layers
                             if 'gallery.select.disabled' in row['owner_targets']))

    def assert_select_opaque_outline_controls(self, initial, complete, output):
        tile_path = initial['resources']['context_tiles'][0]['path']
        layers = json.loads((output / tile_path).read_bytes())['paint_stack']['layers']
        geometry = dict(width=260,height=32,radius=6,stroke=1,color=[217]*3)
        for target in ('gallery.select.empty','gallery.select.outlined'):
            source, = (row for row in layers if target in row['owner_targets'] and 'opaque_outline_surface' in row)
            observed = source['opaque_outline_surface']
            self.assertEqual(observed['geometry'], geometry)
            self.assertEqual(observed['bounds'], source['actual']['bounds'])
        controls = complete['resources']['opaque_outline_controls']
        control, = (row for row in controls if row['geometry'] == geometry)
        png = base64.b64decode(control['png'],validate=True)
        self.assertEqual(hashlib.sha256(png).hexdigest(), control['sha256'])
        self.assertEqual((int.from_bytes(png[16:20]), int.from_bytes(png[20:24])),
                         (geometry['width']*control['dpr'], geometry['height']*control['dpr']))

    def test_fractional_calibration_border_and_text_sample_actual_paint_phase(self):
        from demo_differential.adapters import process
        from demo_differential.calibration import KIND, request_bytes
        from demo_differential.pilots import FONTS
        from demo_differential.reporting import write_json

        parent = OUT / uuid.uuid4().hex
        output = parent / 'frame'
        for folder in ('tmp', 'cache', 'config'):
            (output / folder).mkdir(parents=True)
        prepared = json.loads((PREPARED / 'prepared.json').read_bytes())
        tools = ROOT / 'tools/demo_reference_web'
        bundle = parent / 'bundle'
        process([prepared['node'], tools / 'build.mjs', PREPARED / 'prepared.json', bundle,
                 tools / 'calibration.tsx'], parent / 'build-process', 90)
        launch = uuid.uuid4().hex
        rect = dict(x=64.5, y=48.5, width=40, height=24)
        text_rect = dict(x=20.5, y=20.5, width=30, height=32)
        fonts = json.loads(FONT_FILE.read_bytes())
        admitted = [web.admit_font(expected, actual, 'pinned') for expected, actual in zip(FONTS, fonts)]
        request = parent / 'request.json'
        request.write_bytes(request_bytes(dict(calibration_kind=KIND, nonce=uuid.uuid4().hex,
            process_launch_id=launch, board='holdout', fault='none', restart=False, repetitions=1,
            actual_dpr=1.5, binding={}, font_files=fonts,
            panels=[dict(x=0,y=0,width=128,height=96,rgb=[0,0,0])],
            cells=[dict(identity='p0.border',kind='border',rect=rect,radius=0,foreground=[255,255,255]),
                   dict(identity='p0.text',kind='text',rect=text_rect,content='H',font_size=20,font_weight=400,
                        foreground=[255,255,255],background=[0,0,0])])))
        config = output / 'worker.json'
        write_json(config, dict(prepared=prepared,request_path=str(request),output=str(output),
                                build=str(bundle),actual_font_sources=admitted))
        process([prepared['node'], tools / 'calibration.mjs', config], output / 'process', 90, launch_id=launch)
        observation = json.loads((output / 'stream-0.json').read_bytes())
        row, glyph = observation['controls']
        self.assertEqual(row['rect'],rect)
        self.assertEqual(row['source']['paint_origin'],[64,48])
        self.assertEqual(row['source']['paint_translation'],[.5,.5])
        self.assertEqual(glyph['rect'],text_rect)
        self.assertEqual(glyph['source']['paint_origin'],[20,20])
        self.assertEqual(glyph['source']['paint_translation'],[.5,.5])
        self.assertEqual(glyph['source']['layout_origin'][0],text_rect['x'])
        self.assertEqual(glyph['source']['actual_font_sha256'],fonts[0]['sha256'])
        raw = (output / 'capture-0.rgba').read_bytes()
        width = observation['capture']['width']
        rows = [raw[4*(y*width+126)] for y in range(71,76)]
        self.assertEqual([rows[i] for i in (0,2,4)],[0,255,0])
        self.assertTrue(all(rows[i] in (63,64) for i in (1,3)),rows)
        self.assertTrue(any(raw[4*(y*width+x)] == 255 for y in range(39,70) for x in range(36,52)))

    def test_five_official_exports_really_execute(self):
        for demo in bootstrap.load_lock()['source']['demos']:
            with self.subTest(demo=demo):
                _, records, _ = self.execute(request(demo))
                hello = records[0]
                self.assertTrue(any(f['component'] == 'OfficialDemo' for f in hello['provenance']['executed_component_fibers']))
                self.assertTrue(hello['provenance']['clock_canary']['js_timer'])
                self.assertGreater(len(hello['provenance']['source_closure']), 100)
                self.assertEqual(records[-1]['type'], 'complete')

    def test_button_actual_input_disabled_loading_and_fibers(self):
        controls = {'normal': {'component': 'Button', 'size': 'small'},
                    'disabled': {'component': 'Button', 'disabled': True, 'size': 'middle'},
                    'loading': {'component': 'Button', 'loading': True}}
        steps = click('normal') + click('disabled', 'disabled') + click('loading', 'loading') + [action('capture', 'checkpoint')]
        req = request(controls=controls, slots={'normal': {'content': '默认'}, 'disabled': {'content': 'disabled'},
                                               'loading': {'content': 'loading'}}, actions=steps)
        _, records, _ = self.execute(req)
        self.assertEqual(records[0]['effective_inputs']['actual_initial_inputs']['slots']['normal']['content'], '默认')
        normal = next(t for r in records if r['type'] == 'checkpoint' for t in r['targets'] if t['identity'] == 'normal')
        self.assertIn('默 认', ''.join(text['content'] for text in normal['text']))
        stream = records[-1]['callbacks']
        self.assertEqual([(x['target'], x['event']) for x in stream], [('normal', 'activate')])
        self.assertTrue(all(x['receipt']['dispatched'] for x in records if x['type'] == 'receipt'))
        self.assertTrue(all(e['trusted'] for x in records if x['type'] == 'receipt'
                            for e in x['resources'].get('input_events', [])))

    def test_fractional_loading_uses_the_actual_stationary_svg_draw_origin(self):
        from demo_differential import pilots
        from demo_differential.adapters import web_definition

        definition = web_definition(pilots.button())
        definition['fixture']['viewport']['dpr'] = 1.5
        req = {'schema_version': 1, 'nonce': uuid.uuid4().hex, 'definition': definition,
               'font_files': json.loads(FONT_FILE.read_text(encoding='utf-8'))}
        _, rows, _ = self.execute(req)
        checkpoints = [row for row in rows if row['type']=='checkpoint']
        self.assertEqual(len(checkpoints), 4)
        for frame in checkpoints:
            stack = frame['resources']['paint_stack']['layers']
            owner, = (layer for layer in stack if layer['node_name']=='BUTTON' and
                      'gallery.state.loading' in layer['owner_targets'])
            surface = owner['opacity_surface']
            draw = surface['svg_paint']
            self.assertEqual(draw['source'], 'Chromium LayerTree.snapshotCommandLog')
            self.assertEqual(draw['layer_id'], surface['member_layer'])
            path, = (layer for layer in stack if layer['backend_node_id']==draw['path'])
            self.assertIn(surface['member'], path['ancestry'])
            self.assertEqual(draw['viewport']['width'], draw['bounds']['width'])
            self.assertNotEqual(draw['bounds']['x'], draw['viewport']['x'])
            self.assertEqual(draw['viewport']['x'], round(draw['bounds']['x']))
            clip = draw['inline_clip_source']
            self.assertEqual(clip['source'], 'Chromium Canvas Path2D')
            self.assertEqual((clip['phase_x'], clip['phase_y'], clip['width'], clip['height']), (.5, .5, 22, 22))
            self.assertEqual(len(clip['alpha']), 22*22)
            self.assertEqual((clip['alpha'][8*22+21], clip['alpha'][10*22+21]), (17,55))
            if frame['step']=='final':
                body = surface['clipped_body']
                self.assertEqual((body['source'],body['last_command']),('Chromium LayerTree.replaySnapshot',12))
                self.assertEqual((body['width'],body['height'],body['radius']),(390,51,6))
                rgba = base64.b64decode(body['rgba'],validate=True)
                self.assertEqual(len(rgba),390*51*4)
                corner = 4*42*390
                self.assertEqual(tuple(rgba[corner:corner+4]),(44,149,255,58))
        for step,target in (('hovered','gallery.state.hover'),('tabbed','gallery.state.default')):
            checkpoint = next(frame for frame in checkpoints if frame['step']==step)
            owner, = (row for row in checkpoint['resources']['paint_stack']['layers'] if row['node_name']=='BUTTON' and
                      target in row['owner_targets'])
            proof = owner['opaque_outline_surface']
            geometry = dict(width=260,height=24,radius=4,stroke=1,color=[64,150,255],shadow=True)
            self.assertEqual(proof['geometry'],geometry)
            self.assertEqual(proof['bounds'],owner['actual']['bounds'])
            self.assertIs(proof['root_surface'],True)
        control, = (row for row in rows[-1]['resources']['opaque_outline_controls'] if row['geometry']==geometry)
        self.assertIs(control['root_surface'],True)
        png = base64.b64decode(control['png'],validate=True)
        self.assertEqual(hashlib.sha256(png).hexdigest(),control['sha256'])
        self.assertEqual((int.from_bytes(png[16:20]),int.from_bytes(png[20:24])),(390,39))

    def test_input_accept_reject_real_commit_selection_and_affixes(self):
        target = 'editor'
        steps = click(target) + [action('type-accepted', 'text-commit', target, {'text': 'ab'}),
                action('accepted', 'checkpoint'), action('reject-policy', 'external-props', target,
                    {'values': {'parent_policy': 'reject'}}),
                action('type-rejected', 'text-commit', target, {'text': 'x'}), action('rejected', 'checkpoint')]
        req = request('components/input/demo/allowClear.tsx', {target: {'component': 'Input', 'allowClear': True, 'width': 220}},
                      {target: {'value': ''}}, {target: {'prefix': '￥', 'suffix': 'RMB'}}, steps)
        _, records, _ = self.execute(req)
        checkpoints = [r for r in records if r['type'] == 'checkpoint']
        values = [next(t['state']['value'] for t in r['targets'] if t['identity'] == target) for r in checkpoints]
        self.assertEqual(values, ['ab', 'ab'])
        callbacks = [r for r in records[-1]['callbacks'] if r['event'] == 'change']
        self.assertEqual([r['payload'] for r in callbacks], [
            {'proposed': 'ab', 'committed': 'ab', 'accepted': True},
            {'proposed': 'abx', 'committed': 'ab', 'accepted': False}])
        self.assertEqual(records[0]['effective_inputs'], checkpoints[-1]['effective_inputs'])
        state = next(t['state'] for t in checkpoints[-1]['targets'] if t['identity'] == target)
        self.assertEqual(state['selection']['unit'], 'UTF-16')
        repeated = deepcopy(req)
        repeated['nonce'] = uuid.uuid4().hex
        _, replayed, _ = self.execute(repeated)
        self.assertNotEqual(records[0]['nonce'], replayed[0]['nonce'])
        self.assertEqual([[c['sha256'] for c in r['captures']] for r in checkpoints],
                         [[c['sha256'] for c in r['captures']] for r in replayed if r['type'] == 'checkpoint'])
        self.assertEqual(replayed[0]['provenance']['clock_canary']['caret_control'],
                         {'mode': 'manual', 'screenshot': 'initial', 'hidden': False})

    def test_clear_uses_real_affix_target_and_keeps_outer_geometry(self):
        steps = click('editor') + [action('type', 'text-commit', 'editor', {'text': 'abc'})]
        steps += click('editor.clear', 'clear') + [action('capture', 'checkpoint')]
        req = request('components/input/demo/allowClear.tsx', {'editor': {'component': 'Input', 'allowClear': True, 'width': 240}},
                      {'editor': {'value': ''}}, {'editor': {'prefix': 'Prefix', 'suffix': 'Suffix'}}, steps)
        _, records, _ = self.execute(req)
        target = next(t for r in records if r['type'] == 'checkpoint' for t in r['targets'] if t['identity'] == 'editor')
        self.assertEqual(target['state']['value'], '')
        self.assertEqual(target['bounds']['width'], 240)
        self.assertIn('Prefix', ''.join(t['content'] for t in target['text']))
        self.assertTrue(any(c['event'] == 'clear' for c in records[-1]['callbacks']))
        self.assertEqual(next(r['receipt']['hit'] for r in records if r['type'] == 'receipt' and r['step'] == 'clear-down'), 'editor.clear')

    def test_select_real_keyboard_options_open_and_escape(self):
        target = 'selector'
        steps = click(target) + [action('open', 'checkpoint'),
            action('arrow-down', 'key-down', target, {'key': 'ArrowDown', 'modifiers': []}),
            action('arrow-up', 'key-up', target, {'key': 'ArrowDown', 'modifiers': []}),
            action('enter-down', 'key-down', target, {'key': 'Enter', 'modifiers': []}),
            action('enter-up', 'key-up', target, {'key': 'Enter', 'modifiers': []}), action('selected', 'checkpoint')]
        steps += [action('reject-policy', 'external-props', target, {'values': {'parent_policy': 'reject'}})]
        steps += click(target, 'reopen') + [
            action('reject-arrow-down', 'key-down', target, {'key': 'ArrowUp', 'modifiers': []}),
            action('reject-arrow-up', 'key-up', target, {'key': 'ArrowUp', 'modifiers': []}),
            action('reject-enter-down', 'key-down', target, {'key': 'Enter', 'modifiers': []}),
            action('reject-enter-up', 'key-up', target, {'key': 'Enter', 'modifiers': []}), action('rejected', 'checkpoint')]
        req = request('components/select/demo/basic.tsx', {target: {'component': 'Select', 'width': 220, 'virtual': False}},
                      {target: {'value': 'a', 'options': [{'value': 'a', 'label': 'Alpha'}, {'value': 'b', 'label': 'Beta'}]}}, actions=steps)
        _, records, _ = self.execute(req)
        self.assertTrue(any(r['event'] == 'change' and r['payload']['committed'] == 'b' for r in records[-1]['callbacks']))
        self.assertTrue(any(r['event'] == 'open-change' for r in records[-1]['callbacks']))
        self.assertTrue(any(r['event'] == 'change' and r['payload'] == {'proposed': 'a', 'committed': 'b', 'accepted': False}
                            for r in records[-1]['callbacks']))
        final = [r for r in records if r['type'] == 'checkpoint'][-1]
        state = next(t['state'] for t in final['targets'] if t['identity'] == target)
        self.assertEqual(state['value'], 'b')
        self.assertFalse(state['open'])
        read_only = [layer for record in records if record['type'] == 'checkpoint'
                     for layer in record['resources']['paint_stack']['layers']
                     if (editor := layer['actual'].get('editor', {})).get('focused') and editor.get('read_only')]
        self.assertTrue(read_only)
        self.assertFalse(any('compositor_caret' in layer for layer in read_only))

    def test_cache_hit_reexecutes_and_environment_key_changes(self):
        req = request(controls={'button': {'component': 'Button'}}, slots={'button': {'content': 'Fixed'}})
        first, _, _ = self.execute(req)
        req['nonce'] = uuid.uuid4().hex
        second, records, _ = self.execute(req)
        self.assertEqual(first['cache_key'], second['cache_key'])
        self.assertTrue(second['cache_hit'])
        self.assertEqual(records[-1]['nonce'], req['nonce'])
        cache_manifest = ROOT / 'out/demo-differential/reference-cache' / first['cache_key'] / 'manifest.json'
        original = cache_manifest.read_bytes()
        try:
            corrupt = json.loads(original)
            corrupt['browser_environment']['actual_gpu']['devices'] = []
            cache_manifest.chmod(0o644)
            cache_manifest.write_text(json.dumps(corrupt))
            with self.assertRaisesRegex(bootstrap.PreparationError, 'browser/GPU environment mismatch'):
                self.execute(req)
        finally:
            cache_manifest.write_bytes(original)
            cache_manifest.chmod(0o444)
        changed = deepcopy(req)
        changed['definition']['fixture']['viewport']['width'] = 641
        third, _, _ = self.execute(changed)
        self.assertNotEqual(first['cache_key'], third['cache_key'])

    def test_official_composition_preserves_context_geometry_and_text(self):
        controls = {'first': {'component': 'Input', 'width': 200}, 'second': {'component': 'Input', 'width': 200}}
        req = request('components/input/demo/allowClear.tsx', controls,
                      {'first': {'value': 'First editor'}, 'second': {'defaultValue': 'Second editor'}},
                      {'first': {'caption': 'Controlled caption'}, 'second': {'caption': 'Uncontrolled caption'}})
        fixture = req['definition']['fixture']
        fixture['container']['layout'] = 'composition-v1'
        fixture['props']['composition'] = {'component': 'Flex', 'props': {'vertical': True, 'gap': 8}, 'children': [
            {'component': 'Typography.Text', 'content': 'Full sample context'},
            {'component': 'Space', 'props': {'wrap': True, 'align': 'start', 'size': 8}, 'children': [
                {'component': 'Flex', 'props': {'vertical': True, 'gap': 8}, 'children': [
                    {'component': 'Typography.Text', 'target': key, 'slot': 'caption'}, {'component': 'control', 'target': key}]}
                for key in controls]}, {'component': 'Typography.Text', 'content': 'Feedback remains in context'}]}
        for item in req['definition']['official']['adaptation']:
            item['value'] = fixture[item['field']]
        _, records, _ = self.execute(req)
        actual = records[0]['effective_inputs']['actual_composition']
        self.assertEqual(len(actual), 8)
        targets = next(r['targets'] for r in records if r['type'] == 'checkpoint')
        first = next(t for t in targets if t['identity'] == 'first')
        second = next(t for t in targets if t['identity'] == 'second')
        self.assertGreater(second['bounds']['x'], first['bounds']['x'] + first['bounds']['width'])
        self.assertGreater(first['bounds']['y'], 12)
        context_text = ''.join(t['content'] for t in targets[0]['text'])
        self.assertIn('Full sample context', context_text)
        self.assertIn('Feedback remains in context', context_text)
        editor_rows = [row for row in targets[0]['text'] if row.get('editable')]
        self.assertEqual([row['content'] for row in editor_rows], ['First editor', 'Second editor'])
        self.assertEqual([row['editor_ordinal'] for row in editor_rows], [0, 1])
        self.assertTrue(all(row['boxes'] and row['semantic_groups'] for row in editor_rows))
        self.assertNotEqual(editor_rows[0]['boxes'], editor_rows[1]['boxes'])
        for mutation in [lambda x: x.update(component='div'), lambda x: x['props'].update(style={'padding': 1}),
                         lambda x: x['children'].append({'component': 'control', 'target': 'first'})]:
            tree = deepcopy(fixture['props']['composition'])
            mutation(tree)
            with self.assertRaises(bootstrap.PreparationError):
                web.validate_composition(tree, controls, fixture['slots'])
        deep = {'component': 'control', 'target': 'first'}
        for _ in range(26):
            deep = {'component': 'Flex', 'children': [deep]}
        with self.assertRaisesRegex(bootstrap.PreparationError, 'limit'):
            web.validate_composition(deep, controls, fixture['slots'])

    def test_unexpected_font_fallback_fails_actual_browser(self):
        req = request(controls={'button': {'component': 'Button'}}, slots={'button': {'content': '中文测试'}})
        _, records, _ = self.execute(req)
        target = next(t for r in records if r['type'] == 'checkpoint' for t in r['targets'] if t['identity'] == 'button')
        self.assertTrue(any(font['postScriptName'] == 'NotoSansCJKsc-Regular' and font['isCustomFont']
                            for font in target['tokens']['platform_fonts']))
        req['font_files'] = req['font_files'][:1]
        req['definition']['fixture']['fonts'] = req['definition']['fixture']['fonts'][:1]
        with self.assertRaisesRegex(bootstrap.PreparationError, 'execution failed'):
            self.execute(req)

    def test_natural_context_height_and_actual_wheel(self):
        req = request(controls={'button': {'component': 'Button'}}, slots={'button': {'content': 'Last control'}},
                      actions=[action('before', 'checkpoint'), action('scroll', 'wheel', 'sample', {'delta_x': 0, 'delta_y': 220}),
                               action('after', 'checkpoint')])
        fixture = req['definition']['fixture']
        fixture['viewport']['height'] = 200
        fixture['container'].update(height=0, layout='composition-v1')
        fixture['props']['composition'] = {'component': 'Flex', 'props': {'vertical': True, 'gap': 8}, 'children': [
            *[{'component': 'Typography.Text', 'content': 'Full context line ' + str(i)} for i in range(16)],
            {'component': 'control', 'target': 'button'}]}
        for item in req['definition']['official']['adaptation']:
            item['value'] = fixture[item['field']]
        _, records, _ = self.execute(req)
        context = records[0]['effective_inputs']['actual_container']
        self.assertEqual(context['height_policy'], 'natural')
        self.assertEqual(context['declared_height_style'], '')
        self.assertGreater(context['bounds']['height'], 200)
        checkpoints = [r for r in records if r['type'] == 'checkpoint']
        before, after = [r['targets'][0]['bounds'] for r in checkpoints]
        self.assertLess(after['y'], before['y'])
        self.assertEqual(after['height'], before['height'])
        receipt = next(r for r in records if r['type'] == 'receipt' and r['step'] == 'scroll')
        self.assertTrue(receipt['receipt']['dispatched'])
        self.assertTrue(any(e['type'] == 'wheel' and e['trusted'] for e in receipt['resources']['input_events']))

    def test_consumed_inputs_are_read_from_committed_fibers(self):
        req = request('components/input/demo/presuffix.tsx',
                      {'editor': {'component': 'Input', 'status': 'warning', 'width': 210},
                       'button': {'component': 'Button', 'size': 'small'}}, {'editor': {'value': 'initial'}},
                      {'editor': {'prefix': {'icon': 'LockOutlined'}, 'suffix': 'RMB', 'caption': 'Actual caption'},
                       'button': {'content': 'Find', 'prefix': {'icon': 'SearchOutlined'}}})
        _, records, output = self.execute(req)
        controls = records[0]['effective_inputs']['actual_controls']
        self.assertEqual(controls['editor']['data'], {'value': 'initial'})
        self.assertEqual(controls['editor']['slots'], req['definition']['fixture']['slots']['editor'])
        self.assertEqual(controls['editor']['source'], 'committed React component memoizedProps')
        code = """
const declarations = window.__reference.controls();
declarations.editor.publicProps.disabled = true;
declarations.editor.slots = { prefix: 'FAKE wrapper declaration' };
declarations.editor.data = { value: 'FAKE wrapper declaration' };
"""
        result, independent = self.worker_control(output, lambda text: text + code)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        observed = web.validate_observations(independent, req)[0]['effective_inputs']
        self.assertEqual(observed['data'], req['definition']['fixture']['data'])
        self.assertEqual(observed['slots'], req['definition']['fixture']['slots'])
        self.assertNotIn('disabled', observed['props']['controls']['editor'])

    def test_select_focus_halo_can_be_isolated_from_a_shared_layer_at_150_percent(self):
        from demo_differential import pilots
        from demo_differential.adapters import web_definition

        definition = web_definition(pilots.select_case())
        definition['fixture']['viewport']['dpr'] = 1.5
        req = {'schema_version': 1, 'nonce': uuid.uuid4().hex, 'definition': definition,
               'font_files': json.loads(FONT_FILE.read_text(encoding='utf-8'))}
        _, rows, output = self.execute(req)
        checkpoint = next(row for row in rows if row['type']=='checkpoint' and row['step']=='async-mounted')
        reference = checkpoint['resources']['context_tiles'][2]
        tile = json.loads((output/reference['path']).read_bytes())
        owner, = (row for row in tile['paint_stack']['layers'] if 'focus_halo' in row and
                  'gallery.select.async' in row['owner_targets'])
        halo = owner['focus_halo']
        self.assertEqual(halo['source'],'Chromium LayerTree.replaySnapshot')
        self.assertEqual(halo['bounds'],owner['actual']['bounds'])
        self.assertEqual((halo['width'],halo['height'],halo['radius']),(516,54,6))
        self.assertGreater(halo['command'],5)
        rgb = base64.b64decode(halo['rgb'],validate=True)
        self.assertEqual(len(rgb),516*54*3)
        center = 3*258
        inside = center+3*18*516
        self.assertEqual(tuple(rgb[center:center+3]),(230,244,255))
        self.assertEqual(tuple(rgb[inside:inside+3]),(255,255,255))
        for step, identity in (('virtual-mounted','gallery.select.virtual'),('async-mounted','gallery.select.async')):
            checkpoint = next(row for row in rows if row['type']=='checkpoint' and row['step']==step)
            reference = checkpoint['resources']['context_tiles'][2]
            tile = json.loads((output/reference['path']).read_bytes())
            owner, = (row for row in tile['paint_stack']['layers'] if 'focus_halo' in row and
                      identity in row['owner_targets'])
            halo = owner['focus_halo']
            prefix = halo['focus_prefix']
            self.assertEqual(prefix['source'],'independent Chromium composited focus control')
            self.assertEqual(prefix['compositor_bounds'],halo['compositor_bounds'])
            self.assertEqual((prefix['backdrop_command'],prefix['last_command']),(halo['command']-1,halo['command']+3))
            self.assertTrue(prefix['transparent_backdrop'])
            width,height = prefix['width'],prefix['height']
            self.assertEqual((width,height),(halo['width'],halo['height']))
            self.assertEqual(prefix['backdrop_sha256'],hashlib.sha256(bytes(4*width*height)).hexdigest())
            self.assertEqual(len(base64.b64decode(prefix['rgb'],validate=True)),width*height*3)
            nodes = {row['backend_node_id']:row for row in tile['paint_stack']['layers']}
            popup, = (row for row in nodes.values() if identity+'.popup' in row['owner_targets'] and
                      'isolated_shadow_group' in row)
            shadow = popup['isolated_shadow_group']
            members = shadow['prefix_text_members']
            clips = shadow['prefix_text_clips']
            self.assertEqual(len(members),len(clips))
            own_text, = ((index,member) for index,member in enumerate(members) if member and
                         identity in nodes[member['node']]['owner_targets'])
            index,member = own_text
            text = nodes[member['node']]
            self.assertEqual(text['node_type'],3)
            self.assertLess(text['paint_order'],popup['paint_order'])
            self.assertEqual((member['command'],member['alpha']),(5+4*index,64))
        rejected = next(row for row in rows if row['type']=='checkpoint' and row['step']=='rejected')
        reference = rejected['resources']['context_tiles'][0]
        tile = json.loads((output/reference['path']).read_bytes())
        owner, = (row for row in tile['paint_stack']['layers'] if 'focus_halo' in row and
                  'gallery.select.controlled-open' in row['owner_targets'])
        prefix = owner['focus_halo']['focus_prefix']
        self.assertEqual((prefix['width'],prefix['height']),(396,54))
        self.assertTrue(prefix['transparent_backdrop'])
        self.assertEqual(prefix['backdrop_sha256'], hashlib.sha256(bytes(4*396*54)).hexdigest())
        body = base64.b64decode(prefix['rgb'],validate=True)
        self.assertEqual(len(body),396*54*3)
        point = 3*(3*396+10)
        self.assertEqual(tuple(body[point:point+3]),(88,158,255))
        drafted = next(row for row in rows if row['type']=='checkpoint' and row['step']=='virtual-drafted')
        reference = drafted['resources']['context_tiles'][2]
        tile = json.loads((output/reference['path']).read_bytes())
        owner, = (row for row in tile['paint_stack']['layers'] if row['actual'].get('tag')=='INPUT' and
                  row['actual'].get('editor',{}).get('focused') and row['actual'].get('clips'))
        prefix = owner['focus_halo']['focus_prefix']
        self.assertEqual(prefix['source'],'independent Chromium clipped focus control')
        self.assertEqual((prefix['width'],prefix['height']),(504,54))
        self.assertIn(prefix['popup_backdrop'],owner['ancestry'])
        self.assertEqual(prefix['popup_clip']['bounds'],owner['actual']['clips'][0]['bounds'])
        self.assertEqual(prefix['backdrop_sha256'],hashlib.sha256(b'\xff'*(4*498*49)).hexdigest())
        body = base64.b64decode(prefix['rgb'],validate=True)
        self.assertEqual(len(body),504*54*3)
        point = 3*(3*504+9)
        self.assertEqual(tuple(body[point:point+3]),(133,186,255))

    def test_full_select_deferred_children_have_real_portal_instances_and_input_receipts(self):
        from demo_differential import pilots
        from demo_differential.adapters import web_definition
        from demo_differential.actual_inputs import validate_timeline
        from demo_differential.oracle import evaluate
        definition = web_definition(pilots.select_case())
        definition['fixture']['viewport']['dpr'] = 1
        req = {'schema_version': 1, 'nonce': uuid.uuid4().hex, 'definition': definition,
               'font_files': json.loads(FONT_FILE.read_text(encoding='utf-8'))}
        _, rows, output = self.execute(req)
        observed = {'records': rows, 'callbacks': rows[-1]['callbacks'],
            'receipts': {r['step']: r for r in rows if r['type'] == 'receipt'},
            'checkpoints': {r['step']: r for r in rows if r['type'] == 'checkpoint'}}
        validate_timeline(definition, observed, 'web')
        self.assertFalse(evaluate(definition, observed, 'web'))
        self.assert_select_tint_surface(observed['checkpoints']['initial'], output)
        self.assert_select_opaque_outline_controls(observed['checkpoints']['initial'], rows[-1], output)
        linux_paint = sys.platform.startswith('linux')
        if linux_paint:
            initial_ref = observed['checkpoints']['initial']['resources']['context_tiles'][2]
            tile = json.loads((output/initial_ref['path']).read_bytes())
            clear, = (row for row in tile['paint_stack']['layers']
                      if 'gallery.select.virtual' in row['owner_targets'] and
                      row.get('opaque_outline_surface',{}).get('shared_backdrop') and
                      row['actual']['bounds']['width']==24)
            outline = clear['opaque_outline_surface']
            backing = outline['shared_backdrop']
            self.assertIn(backing['node'],clear['ancestry'])
            self.assertEqual((backing['last_command'],outline['command']),(12,21))
            self.assertEqual(backing['sha256'],hashlib.sha256(b'\xff'*(24*26*4)).hexdigest())
            pixel = base64.b64decode(backing['rgb'],validate=True)
            offset = 3*(21*24+23)
            self.assertEqual(tuple(pixel[offset:offset+3]),(233,)*3)
        scrolled_ref = observed['checkpoints']['initial']['resources']['context_tiles'][1]
        scrolled = json.loads((output/scrolled_ref['path']).read_bytes())['paint_stack']
        self.assertGreater(scrolled['viewport']['scroll_y'], 0)
        for target, height, radius in (('middle',32,6),('large',40,8),('component-theme',32,6)):
            owner, = (row for row in scrolled['layers'] if f'gallery.select.{target}' in row['owner_targets'] and
                      'opaque_outline_surface' in row)
            outline = owner['opaque_outline_surface']
            geometry = dict(width=260,height=height,radius=radius,stroke=1,color=[217]*3)
            self.assertEqual((outline['bounds'],outline['geometry'],outline['command']),
                             (owner['actual']['bounds'],geometry,4))
            self.assertTrue(any(row['geometry']==geometry for row in rows[-1]['resources']['opaque_outline_controls']))
        async_tile_ref = observed['checkpoints']['async-mounted']['resources']['context_tiles'][2]
        async_tile = json.loads((output / async_tile_ref['path']).read_bytes())
        for target, width in (('toggle-open', 169), ('dynamic-options', 135), ('authority', 149)):
            owner, = (layer for layer in async_tile['paint_stack']['layers']
                      if f'gallery.select.{target}' in layer['owner_targets'] and layer['node_name']=='BUTTON')
            if sys.platform == 'win32':
                self.assertFalse(float(owner['actual']['bounds']['width']).is_integer())
                self.assertNotIn('opaque_outline_surface', owner)
                continue
            outline = owner['opaque_outline_surface']
            geometry = dict(width=width,height=32,radius=6,stroke=1,color=[217]*3,shadow=True)
            self.assertEqual(outline['geometry'], geometry)
            self.assertEqual(outline['bounds'], owner['actual']['bounds'])
            control, = (row for row in rows[-1]['resources']['opaque_outline_controls'] if row['geometry']==geometry)
            png = base64.b64decode(control['png'],validate=True)
            self.assertEqual(hashlib.sha256(png).hexdigest(), control['sha256'])
            self.assertEqual((int.from_bytes(png[16:20]), int.from_bytes(png[20:24])), (width, 34))
        deliver, = (row for row in async_tile['paint_stack']['layers']
                    if 'gallery.select.deliver' in row['owner_targets'] and 'opaque_outline_surface' in row)
        enclosed = deliver['opaque_outline_surface']
        backdrop = enclosed['popup_backdrop']
        self.assertIn(backdrop['node'],deliver['ancestry'])
        self.assertEqual(backdrop['last_command'],enclosed['command']-9)
        self.assertEqual(backdrop['sha256'],hashlib.sha256(b'\xff'*(4*332*34)).hexdigest())
        body = base64.b64decode(backdrop['rgb'],validate=True)
        self.assertEqual(len(body),3*332*34)
        at = 3*(28*332+331)
        self.assertEqual(tuple(body[at:at+3]),(239,)*3)
        self.assertTrue(any(row['geometry']==enclosed['geometry']
                            for row in rows[-1]['resources']['opaque_outline_controls']))
        mounted = observed['checkpoints']['virtual-mounted']
        tile_ref = mounted['resources']['context_tiles'][2]
        tile = json.loads((output / tile_ref['path']).read_bytes())
        caster, = (row for row in tile['paint_stack']['layers'] if 'hard_shadow_backdrop' in row and
                   'gallery.select.virtual' in row['owner_targets'])
        backdrop = caster['hard_shadow_backdrop']
        self.assertEqual(backdrop['source'], 'Chromium LayerTree.snapshotCommandLog')
        self.assertEqual(backdrop['bounds'], caster['actual']['bounds'])
        self.assertEqual((backdrop['radius'],backdrop['command']), (6,5))
        prefix = backdrop['focus_prefix']
        self.assertEqual((prefix['source'],prefix['last_command']), ('Chromium LayerTree.replaySnapshot',8))
        self.assertEqual((prefix['width'],prefix['height']), (344,38))
        rgb = base64.b64decode(prefix['rgb'],validate=True)
        self.assertEqual(len(rgb),344*38*3)
        pixel = 3*(5*344+2)
        self.assertEqual(tuple(rgb[pixel:pixel+3]), (158,201,255))
        virtual_popup, = (row for row in tile['paint_stack']['layers'] if 'isolated_shadow_group' in row and
                          'gallery.select.virtual.popup' in row['owner_targets'])
        shadow = virtual_popup['isolated_shadow_group']
        self.assertEqual(shadow['clip_command'], 8)
        if linux_paint:
            leading = shadow['leading_text']
            ink, = (row for row in tile['paint_stack']['layers'] if row['backend_node_id'] == leading['node'])
            self.assertEqual((leading['command'], ink['node_type']), (5, 3))
            self.assertIn('gallery.select.virtual', ink['owner_targets'])
            self.assertEqual(leading['bounds'], ink['actual']['bounds'])
            self.assertEqual(ink['style']['color'], 'rgba(0, 0, 0, 0.25)')
            self.assertTrue(all(glyph['inline_ink']['baseline'] == leading['baseline']
                                for glyph in ink['actual']['text']['semantic_groups']))
            option_ink = shadow['opaque_option_ink']
            self.assertEqual((option_ink['tint_command'],option_ink['ink_command']),
                             (shadow['white_fill_command']+7,shadow['white_fill_command']+10))
            option, label = (next(row for row in tile['paint_stack']['layers'] if row['backend_node_id']==option_ink[key])
                             for key in ('option','text'))
            self.assertEqual(option_ink['option_bounds'],option['actual']['bounds'])
            self.assertIn(option['backend_node_id'],label['ancestry'])
            self.assertEqual(option['style']['background-color'],'rgba(0, 0, 0, 0.04)')
            self.assertEqual(label['actual']['text']['content'],'合成选项 0')
        async_popup, = (row for row in async_tile['paint_stack']['layers'] if 'isolated_shadow_group' in row and
                        'gallery.select.async.popup' in row['owner_targets'])
        async_shadow = async_popup['isolated_shadow_group']
        self.assertEqual(async_shadow['clip_command'], 8)
        async_ink, = (row for row in async_tile['paint_stack']['layers'] if row['node_type']==3 and
                      'gallery.select.async' in row['owner_targets'] and row['style']['color']=='rgba(0, 0, 0, 0.25)')
        async_text = async_ink['actual']['text']
        payload = async_text['content'].encode('utf-8')
        self.assertEqual([payload[group['byte_begin']:group['byte_end']] for group in async_text['semantic_groups']
                          if group['inline_ink'] is None], [b' ', b' '])
        if linux_paint:
            leading = async_shadow['leading_text']
            self.assertEqual((leading['command'], leading['node']), (5, async_ink['backend_node_id']))
            self.assertEqual(leading['bounds'], async_ink['actual']['bounds'])
            self.assertTrue(all(group['inline_ink']['baseline'] == leading['baseline']
                                for group in async_text['semantic_groups'] if group['inline_ink'] is not None))
        delivered_ref = observed['checkpoints']['async-delivered']['resources']['context_tiles'][2]
        delivered_tile = json.loads((output / delivered_ref['path']).read_bytes())
        popup, = (row for row in delivered_tile['paint_stack']['layers'] if 'isolated_shadow_group' in row and
                  'gallery.select.async.popup' in row['owner_targets'])
        popup_paint = popup['isolated_shadow_group']
        self.assertEqual(popup_paint['bounds'], popup['actual']['bounds'])
        self.assertEqual(len(popup_paint['shadows']), 3)
        self.assertGreater(popup_paint['white_fill_command'], 0)
        if sys.platform.startswith('linux'):
            proof = popup_paint['opaque_leading_text']
            ink, = (row for row in delivered_tile['paint_stack']['layers'] if row['backend_node_id']==proof['node'])
            self.assertEqual((proof['command'],popup_paint['clip_command'],proof['body_command']),(15,18,31))
            self.assertEqual(ink['actual']['text']['content'],'query')
            self.assertIn(proof['trigger'],ink['ancestry'])
            self.assertEqual(proof['bounds'],ink['actual']['bounds'])
            width,height = (proof['bounds'][name] for name in ('width','height'))
            self.assertEqual(proof['backdrop_sha256'],hashlib.sha256(b'\xff'*(4*width*height)).hexdigest())
            plain,shaded = [base64.b64decode(proof[key],validate=True) for key in ('ink_rgb','shadowed_rgb')]
            self.assertEqual(len(plain),3*width*height)
            self.assertTrue(any(after<before<255 for before,after in zip(plain,shaded,strict=True)))
        self.assertEqual(rows[0]['provenance']['clock_canary']['caret_control'],
                         {'mode': 'manual', 'screenshot': 'initial', 'hidden': False})
        opened = observed['checkpoints']['opened']['resources']['paint_stack']['layers']
        if sys.platform.startswith('linux'):
            opened_ref = observed['checkpoints']['opened']['resources']['context_tiles'][0]
            opened_tile = json.loads((output/opened_ref['path']).read_bytes())
            shared, = (row for row in opened_tile['paint_stack']['layers'] if 'focus_halo' in row and
                       'gallery.select.controlled-search' in row['owner_targets'])
            halo = shared['focus_halo']
            self.assertEqual((halo['width'],halo['height'],halo['radius']),(264,36,6))
            self.assertEqual(halo['bounds'],shared['actual']['bounds'])
            body = base64.b64decode(halo['rgb'],validate=True)
            self.assertEqual(len(body),264*36*3)
            offset = 3*(35*264+132)
            self.assertEqual(tuple(body[offset:offset+3]),(230,244,255))
            focus = halo['focus_prefix']
            self.assertEqual((focus['source'],focus['last_command']),
                             ('Chromium LayerTree.replaySnapshot',halo['command']+3))
            self.assertEqual((focus['width'],focus['height']),(264,36))
            self.assertEqual(focus['backdrop_command'],halo['command']-1)
            self.assertEqual(focus['backdrop_sha256'],hashlib.sha256(b'\xff'*(264*36*4)).hexdigest())
            focus_rgb = base64.b64decode(focus['rgb'],validate=True)
            self.assertEqual(len(focus_rgb),264*36*3)
            offset = 3*(4*264+260)
            self.assertEqual(tuple(focus_rgb[offset:offset+3]),(112,173,255))
        dimmed_text = [row for row in opened if row['node_type'] == 3 and
                       'gallery.select.controlled-search' in row['owner_targets'] and
                       any(group['opacity'] == '0.25' for group in row['composition_group_path'])]
        self.assertTrue(dimmed_text, 'opened Select did not observe its dimmed selected label')
        text_ids = {row['backend_node_id'] for row in opened if row['node_type'] == 3}
        for row in dimmed_text:
            owners = [group['backend_node_id'] for group in row['composition_group_path']]
            self.assertTrue(text_ids.isdisjoint(owners), 'Text layout row established a second opacity group')
        carets = [row for row in opened if 'compositor_caret' in row]
        self.assertEqual(len(carets), 1)
        editor, caret = carets[0]['actual'], carets[0]['compositor_caret']
        self.assertEqual((editor['semantic'], editor['editor']['value']), ('gallery.select.controlled-search', ''))
        self.assertEqual(caret['source'], 'Chromium LayerTree.snapshotCommandLog')
        self.assertEqual((caret['bounds']['width'], caret['argb']), (1, '#E0000000'))
        self.assertLess(caret['bounds']['height'], editor['bounds']['height'])
        accepted = observed['checkpoints']['accepted']['resources']['paint_stack']['layers']
        accepted_carets = [row for row in accepted if 'compositor_caret' in row and
                          row['actual'].get('semantic') == 'gallery.select.controlled-search']
        self.assertEqual(len(accepted_carets), 1, 'settled focused Select caret paint was not observed')
        self.assertFalse(any(.0 < float(group['opacity']) < 1 for group in accepted_carets[0]['composition_group_path']))
        accepted_caret = accepted_carets[0]['compositor_caret']
        self.assertEqual((accepted_caret['bounds']['width'], accepted_caret['bounds']['height'], accepted_caret['argb']),
                         (1, caret['bounds']['height'], caret['argb']))
        mounted = {row['identity']: row for row in observed['checkpoints']['virtual-mounted']['targets']}
        hint, = mounted['gallery.select.popup-note']['text']
        self.assertEqual(hint['editor_text_role'], 'placeholder')
        self.assertTrue(hint['semantic_groups'] and hint['layout_runs'])
        from demo_differential.comparison import _text_rows
        popup = mounted['gallery.select.virtual.popup']
        self.assertTrue(any(row.get('zero_clip') for row in popup['text']))
        self.assertIn(hint, _text_rows(popup, 'web'))
        self.assertFalse(any(row.get('zero_clip') for row in _text_rows(popup, 'web')))
        initial = deepcopy(rows[0]['effective_inputs']['actual_initial_inputs'])
        self.assertEqual(initial['instances']['gallery.select.popup-note']['status'], 'deferred')
        self.assertEqual(initial['instances']['gallery.select.deliver']['status'], 'deferred')
        self.assertEqual(rows[-1]['effective_inputs']['actual_initial_inputs'], initial)
        drafted = observed['checkpoints']['virtual-drafted']['resources']['actual_inputs']
        draft_tile_ref = observed['checkpoints']['virtual-drafted']['resources']['context_tiles'][2]
        draft_tile = json.loads((output / draft_tile_ref['path']).read_bytes())
        draft_paint = draft_tile['paint_stack']['layers']
        draft_popup, = (row for row in draft_paint if 'isolated_shadow_group' in row and
                        'gallery.select.virtual.popup' in row['owner_targets'])
        draft_shadow = draft_popup['isolated_shadow_group']
        self.assertEqual(draft_shadow['clip_command'],4)
        owner, = (row for row in draft_paint if row['actual'].get('editor',{}).get('focused'))
        if linux_paint:
            separate = draft_shadow['separate_text']
            draft_hint, = (row for row in draft_paint if row['backend_node_id']==separate['node'])
            self.assertNotEqual(separate['layer_id'],draft_shadow['layer_id'])
            self.assertEqual(separate['parent_layer_id'],draft_shadow['parent_layer_id'])
            self.assertLess(*separate['paint_order'])
            self.assertEqual(separate['bounds'],draft_hint['actual']['bounds'])
            self.assertIn('gallery.select.virtual',draft_hint['owner_targets'])
            halo = owner['focus_halo']
            prefix = halo['focus_prefix']
            self.assertEqual((halo['layer_id'], prefix['popup_backdrop']),
                             (draft_shadow['layer_id'],draft_popup['backend_node_id']))
            self.assertEqual((halo['command'],prefix['backdrop_command'],prefix['last_command']),(51,50,54))
            self.assertEqual((prefix['width'],prefix['height']),(336,36))
            self.assertEqual(prefix['backdrop_sha256'],hashlib.sha256(b'\xff'*(332*32*4)).hexdigest())
            body = base64.b64decode(prefix['rgb'],validate=True)
            offset = 3*(2*336+5)
            self.assertEqual(tuple(body[offset:offset+3]),(155,200,255))
        fragment, = (row for row in draft_paint if 'rtl_compositor_caret' in row)
        solid = fragment['rtl_compositor_caret']
        actual = fragment['actual']['text']
        self.assertIn(owner['backend_node_id'], fragment['ancestry'])
        self.assertEqual((solid['owner'],solid['compositing_reason'],actual['content']),
                         (owner['backend_node_id'],'Caret','popup draft'))
        self.assertEqual((solid['bounds']['width'],solid['argb']),(1,'#E0000000'))
        self.assertEqual((solid['bounds']['x'],solid['bounds']['height']),
                         (math.floor(actual['boxes'][0]['x']),actual['boxes'][0]['height']))
        self.assertGreater(actual['caret']['edge']['x'],solid['bounds']['x'])
        closed = observed['checkpoints']['async-mounted']['resources']['actual_inputs']
        retained = closed['instances']['gallery.select.popup-note']
        self.assertEqual(retained['instance'], drafted['instances']['gallery.select.popup-note']['instance'])
        self.assertEqual((retained['parent_target'], retained['slot']), ('gallery.select.virtual', 'popup'))
        self.assertFalse(closed['current']['gallery.select.virtual']['open'])
        insertion = 'const props = { ...publicProps, "data-testid": identity };'
        def wrong_placeholder(text):
            self.assertIn(insertion, text)
            return text.replace(insertion, insertion + '\nif (identity === "gallery.select.popup-note") props.placeholder = "wrong actual placeholder";')
        result, negative = self.worker_control(output, wrong_placeholder)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        with self.assertRaisesRegex(ValueError, 'placeholder'):
            web.validate_observations(negative, req)
        def extra_origin_wrapper(text):
            pattern = (r'(\w+\.default\.createElement)\((Flex\w*), \{ vertical: true, gap: 4 \}, '
                       r'((?:/\* @__PURE__ \*/ )?\1\("div", \{ "data-reference-popup-origin": "true" \}, origin\)), '
                       r'slot\(slots\.popup\)\)')
            changed, count = re.subn(pattern, lambda match: (
                f'{match[1]}({match[2]}, {{ vertical: true, gap: 4 }}, '
                f'{match[1]}({match[2]}, {{ vertical: true, gap: 40 }}, {match[3]}), slot(slots.popup))'), text)
            self.assertEqual(count, 1, 'actual popup renderer source was not changed')
            return changed
        result, negative = self.worker_control(output, extra_origin_wrapper)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        with self.assertRaisesRegex(ValueError, 'popup wrapper/origin/order'):
            web.validate_observations(negative, req)
        binding = 'props.popupRender.sourceControl = slots.popup.control;'
        def bound_but_never_consumed(text):
            self.assertIn(binding, text)
            return text.replace(binding, binding + '\nif (identity === "gallery.select.virtual") { const empty = () => null; empty.sourceControl = slots.popup.control; props.popupRender = empty; }')
        result, negative = self.worker_control(output, bound_but_never_consumed)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('missing checkpoint target', (negative / 'error.json').read_text(encoding='utf-8'))

    def test_select_popup_shadow_keeps_the_observed_root_outline_backdrop(self):
        from demo_differential import pilots
        from demo_differential.adapters import web_definition

        definition = web_definition(pilots.select_case())
        definition['fixture']['viewport']['dpr'] = 1
        req = {'schema_version': 1, 'nonce': uuid.uuid4().hex, 'definition': definition,
               'font_files': json.loads(FONT_FILE.read_text(encoding='utf-8'))}
        _, rows, output = self.execute(req)
        opened = next(row for row in rows if row['type']=='checkpoint' and row['step']=='opened')
        initial = next(row for row in rows if row['type']=='checkpoint' and row['step']=='initial')
        scrolled_reference = initial['resources']['context_tiles'][2]
        scrolled = json.loads((output/scrolled_reference['path']).read_bytes())
        wide, = (row for row in scrolled['paint_stack']['layers'] if 'gallery.select.multiple' in row['owner_targets'] and
                 'opaque_outline_surface' in row)
        geometry = dict(width=340,height=32,radius=6,stroke=1,color=[217]*3)
        self.assertEqual(wide['opaque_outline_surface']['geometry'],geometry)
        self.assertTrue(any(ctrl['geometry']==geometry for ctrl in rows[-1]['resources']['opaque_outline_controls']))
        delivered = next(row for row in rows if row['type']=='checkpoint' and row['step']=='async-delivered')
        blue_geometry = dict(width=332,height=32,radius=6,stroke=1,color=[64,150,255],shadow=True)
        blue, = (surface for row in delivered['resources']['paint_stack']['layers']
                 if (surface:=row.get('opaque_outline_surface')) and surface['geometry']==blue_geometry)
        self.assertEqual(blue['popup_backdrop']['last_command'],blue['command']-9)
        self.assertTrue(any(ctrl['geometry']==blue_geometry for ctrl in rows[-1]['resources']['opaque_outline_controls']))
        reference = opened['resources']['context_tiles'][0]
        tile = json.loads((output/reference['path']).read_bytes())
        owner, = (row for row in tile['paint_stack']['layers'] if 'gallery.select.numeric' in row['owner_targets'] and
                  'root_backdrop' in row.get('opaque_outline_surface',{}))
        proof = owner['opaque_outline_surface']
        self.assertEqual(proof['geometry'],dict(width=260,height=32,radius=6,stroke=1,color=[217]*3))
        self.assertEqual(proof['bounds'],owner['actual']['bounds'])
        backdrop = proof['root_backdrop']
        self.assertEqual(backdrop['last_command'],proof['command']-1)
        self.assertEqual(backdrop['sha256'],hashlib.sha256(b'\xff'*(4*260*32)).hexdigest())
        body = base64.b64decode(backdrop['rgb'],validate=True)
        self.assertEqual(len(body),260*32*3)
        self.assertEqual(tuple(body[3*16*260:3*16*260+3]),(217,)*3)

    def test_select_portal_observes_delivered_shadows_and_inherited_direction(self):
        from demo_differential import pilots
        from demo_differential.adapters import web_definition
        from demo_differential.actual_inputs import validate_timeline

        definition = web_definition(pilots.select_case())
        definition['fixture']['viewport']['dpr'] = 1.5
        req = {'schema_version': 1, 'nonce': uuid.uuid4().hex, 'definition': definition,
               'font_files': json.loads(FONT_FILE.read_text(encoding='utf-8'))}
        _, rows, output = self.execute(req)
        validate_timeline(definition, {'records': rows}, 'web')
        initial = next(row for row in rows if row['type'] == 'checkpoint' and row['step'] == 'initial')
        self.assert_select_tint_surface(initial, output)
        if sys.platform == 'win32':
            for step in ('rejected','closed'):
                checkpoint = next(row for row in rows if row['type'] == 'checkpoint' and row['step'] == step)
                self.assert_select_tint_surface(checkpoint, output)
        self.assert_select_opaque_outline_controls(initial, rows[-1], output)
        controls = rows[-1]['resources']['inline_svg_controls']
        placements = {(row['label'], row['size'], row['opacity'], tuple(row['offset'])) for row in controls}
        self.assertIn(('search', 14, .88, (0, 1)), placements)
        self.assertIn(('search', 14, .88, (1, 0)), placements)
        self.assertGreater(len({(row['label'], row['size'], row['opacity']) for row in controls}), 2)
        if sys.platform=='win32':
            opened = next(row for row in rows if row['type']=='checkpoint' and row['step']=='opened')
            stack = opened['resources']['paint_stack']['layers']
            paths = [node for node in stack if node.get('isolated_svg_surface')]
            self.assertTrue(paths)
            for node in paths:
                proof = node['isolated_svg_surface']
                self.assertIn(proof['owner'],node['ancestry'])
                self.assertEqual(proof['viewport'],node['actual']['bounds'])
            self.assertTrue(any(row.get('isolated') and row['label']=='close-circle' for row in controls))
        for control in controls:
            self.assertEqual(control['source'], 'independent Chromium inline SVG')
            png = base64.b64decode(control['png'],validate=True)
            self.assertEqual(hashlib.sha256(png).hexdigest(),control['sha256'])
            self.assertEqual([int.from_bytes(png[pos:pos+4],'big') for pos in (16,20)],
                             [3 * math.ceil((control['size'] + value) / 2) for value in control['offset']])
        drafted = next(row for row in rows if row['type'] == 'checkpoint' and row['step'] == 'virtual-drafted')
        contexts = drafted['resources']['actual_inputs']['contexts']
        popup_context = contexts['gallery.select.popup-note']
        trigger_context = contexts['gallery.select.virtual']
        self.assertEqual((popup_context['direction'], trigger_context['direction']), ('rtl', 'ltr'))
        self.assertNotEqual(popup_context['config_scope'], trigger_context['config_scope'])
        if sys.platform=='win32':
            layers = drafted['resources']['paint_stack']['layers']
            outline, = (row for row in layers if 'gallery.select.prefix' in row['owner_targets'] and
                        row.get('opaque_outline_surface',{}).get('shared_backdrop'))
            popup, = (row for row in layers if 'gallery.select.virtual.popup' in row['owner_targets'] and
                      row.get('isolated_shadow_group'))
            placed = outline['opaque_outline_surface']
            shadow = popup['isolated_shadow_group']
            self.assertIn(placed['shared_backdrop']['node'],outline['ancestry'])
            self.assertEqual(placed['geometry']['layout_offset'],[placed['bounds'][key]%2 for key in ('x','y')])
            self.assertNotEqual(placed['layer_id'],shadow['layer_id'])
            self.assertIn('clear_prefix_bottom',shadow)
        delivered = next(row for row in rows if row['type'] == 'checkpoint' and row['step'] == 'async-delivered')
        stack = delivered['resources']['paint_stack']
        popup_id = next(root['backend_node_id'] for root in stack['roots'] if root['identity'] == 'gallery.select.async.popup')
        popup, = (layer for layer in stack['layers'] if layer['backend_node_id'] == popup_id and layer['node_type'] == 1)
        witness = popup['isolated_shadow_group']
        self.assertEqual(witness['source'], 'Chromium LayerTree.snapshotCommandLog')
        self.assertEqual(witness['bounds'], popup['actual']['bounds'])
        self.assertEqual(witness['radius'], 8)
        self.assertEqual(witness['shadows'], [{'spread': 8, 'offset': [0, 9]},
                                               {'spread': -4, 'offset': [0, 3]},
                                               {'spread': 0, 'offset': [0, 6]}])
        if sys.platform == 'win32':
            ordered = {member['node']: member['command'] for member in witness['outline_prefix_members']}
            viewport = definition['fixture']['viewport']
            frame_size = tuple(round(viewport[axis]*viewport['dpr']) for axis in ('width','height'))
            raster = witness['raster_placement']
            self.assertEqual(raster['bounds'],witness['compositor_bounds'])
            self.assertEqual(raster['scale'],[viewport['dpr']]*2)
            self.assertEqual(raster['translation'],[raster['bounds'][axis]*viewport['dpr']%1 for axis in ('x','y')])
            self.assertTrue(any(raster['translation']))
            for identity, backdrop in (('gallery.select.prefix', 'shared_backdrop'),
                                       ('gallery.select.deliver', 'popup_backdrop')):
                button, = (row for row in stack['layers'] if row['node_name']=='BUTTON' and identity in row['owner_targets'])
                outline = button['opaque_outline_surface']
                geometry = outline['geometry']
                self.assertEqual(geometry['layout_offset'], [int(outline['bounds'][axis])%2 for axis in ('x','y')])
                self.assertEqual(outline['layer_id'], witness['layer_id'])
                self.assertEqual(outline[backdrop]['last_command'], outline['command']-9)
                if backdrop == 'shared_backdrop':
                    self.assertEqual(ordered[button['backend_node_id']],outline['command'])
                else:
                    self.assertEqual(outline[backdrop]['node'],popup_id)
                    for placed in (witness['placed_shadow_control'],outline['placed_shadow_control']):
                        self.assertEqual(placed['placement'],raster)
                        self.assertEqual(placed['caster'],witness['bounds'])
                        placed_png = base64.b64decode(placed['png'],validate=True)
                        self.assertEqual(hashlib.sha256(placed_png).hexdigest(),placed['sha256'])
                        self.assertEqual(tuple(int.from_bytes(placed_png[at:at+4],'big') for at in (16,20)),frame_size)
                    self.assertEqual(outline['placed_shadow_control']['outline']['bounds'],outline['bounds'])
                control, = (row for row in rows[-1]['resources']['opaque_outline_controls'] if row['geometry']==geometry)
                png = base64.b64decode(control['png'], validate=True)
                self.assertEqual(hashlib.sha256(png).hexdigest(),control['sha256'])
                self.assertEqual((int.from_bytes(png[16:20],'big'),int.from_bytes(png[20:24],'big')), frame_size)
                self.assertLess(control['aperture']['width'],frame_size[0])
            ref = initial['resources']['context_tiles'][1]
            tile = json.loads((output/ref['path']).read_bytes())
            focus, = (row for row in tile['paint_stack']['layers']
                      if row['node_name']=='BUTTON' and 'gallery.select.focus' in row['owner_targets'])
            outline = focus['opaque_outline_surface']
            geometry = dict(width=112,height=32,radius=6,stroke=1,color=[217]*3,shadow=True)
            self.assertEqual(outline['geometry'],geometry)
            self.assertEqual(outline['bounds'],focus['actual']['bounds'])
            self.assertNotEqual(outline['bounds']['width'],geometry['width'])
            self.assertEqual(sum(control['geometry']==geometry
                                 for control in rows[-1]['resources']['opaque_outline_controls']),1)
            mounted = next(row for row in rows if row['type']=='checkpoint' and row['step']=='async-mounted')
            ref = mounted['resources']['context_tiles'][2]
            outline_rows = json.loads((output/ref['path']).read_bytes())['paint_stack']['layers']
            for control_id,width,pixel_width in (('dynamic-options',133,200),('toggle-open',165,248),
                                                 ('authority',149,224)):
                owner, = (row for row in outline_rows if row['node_name']=='BUTTON' and
                           f'gallery.select.{control_id}' in row['owner_targets'])
                proof = owner['opaque_outline_surface']
                self.assertEqual(proof['bounds'],owner['actual']['bounds'])
                geometry = dict(width=width,height=32,radius=6,stroke=1,color=[217]*3,shadow=True)
                self.assertEqual(proof['geometry'],geometry)
                if control_id=='dynamic-options':
                    placement=dict(x=0,y=990,width=260,height=1024,leading=[260,32,6])
                    self.assertEqual(proof['composited_placement'],placement)
                    geometry=dict(geometry,composited_placement=placement)
                control, = (row for row in rows[-1]['resources']['opaque_outline_controls']
                            if row['geometry']==geometry)
                png = base64.b64decode(control['png'],validate=True)
                self.assertEqual(hashlib.sha256(png).hexdigest(),control['sha256'])
                self.assertEqual((int.from_bytes(png[16:20],'big'),int.from_bytes(png[20:24],'big')),
                                 (pixel_width,51))
            closed = next(row for row in rows if row['type']=='checkpoint' and row['step']=='closed')
            ref = closed['resources']['context_tiles'][2]
            closed_layers = json.loads((output/ref['path']).read_bytes())['paint_stack']['layers']
            owner, = (row for row in closed_layers if row['node_name']=='BUTTON' and
                      'gallery.select.dynamic-options' in row['owner_targets'])
            outline = owner['opaque_outline_surface']
            placement = dict(x=2,y=990,width=264,height=1024,leading=[260,32,6],leading_offset=[2,0])
            self.assertEqual(outline['composited_placement'],placement)
            geometry = dict(outline['geometry'],composited_placement=placement)
            self.assertEqual(sum(control['geometry']==geometry
                                 for control in rows[-1]['resources']['opaque_outline_controls']),1)
            ref = delivered['resources']['context_tiles'][2]
            delivery_layers = json.loads((output/ref['path']).read_bytes())['paint_stack']['layers']
            shadow = next(layer['isolated_shadow_group'] for layer in delivery_layers
                          if 'gallery.select.async.popup' in layer['owner_targets'] and layer.get('isolated_shadow_group'))
            prefix = shadow['clear_corner_prefix']
            mask = base64.b64decode(prefix['mask'],validate=True)
            self.assertEqual(prefix['before_command'],shadow['clip_command']-1)
            self.assertEqual(prefix['scale'],2*stack['viewport']['dpr'])
            self.assertEqual(len(mask),4*prefix['radius_px']**2)
            self.assertEqual(hashlib.sha256(mask).hexdigest(),prefix['sha256'])
            self.assertEqual(set(mask),{0,1})
            clear_outlines = [outline for layer in delivery_layers
                              if (outline:=layer.get('opaque_outline_surface')) and outline.get('clear_backdrop')
                              and outline['layer_id']==shadow['layer_id']]
            self.assertEqual(len(clear_outlines),2)
            for outline in clear_outlines:
                geometry = outline['geometry']
                backdrop = outline['clear_backdrop']
                self.assertEqual(outline['layer_id'],shadow['layer_id'])
                self.assertLess(outline['command'],shadow['clip_command'])
                self.assertEqual(backdrop['last_command'],outline['command']-2)
                self.assertEqual(backdrop['sha256'],hashlib.sha256(bytes(4*geometry['width']*geometry['height'])).hexdigest())
                control, = (record for record in rows[-1]['resources']['opaque_outline_controls']
                            if record.get('clear_surface') and record['geometry']==geometry
                            and record.get('clear_placement')==backdrop.get('placement'))
                self.assertEqual(base64.b64decode(control['png'],validate=True)[25],6)
            final_popup = next(row for row in rows if row['type']=='checkpoint' and row['step']=='popup-proof-complete')
            ref = final_popup['resources']['context_tiles'][2]
            completed_layers = json.loads((output/ref['path']).read_bytes())['paint_stack']['layers']
            placement = dict(x=2,y=0,width=344,height=122)
            placed, = (entry for row in completed_layers if (entry:=row.get('opaque_outline_surface'))
                       and entry.get('clear_backdrop',{}).get('placement')==placement)
            control, = (record for record in rows[-1]['resources']['opaque_outline_controls']
                        if record.get('clear_placement')==placement and record['geometry']==placed['geometry'])
            self.assertEqual((control['aperture']['width'],control['aperture']['height']),(510,51))
            mounted = next(row for row in rows if row['type']=='checkpoint' and row['step']=='virtual-mounted')
            mounted_tile = mounted['resources']['context_tiles'][2]
            mounted_layers = json.loads((output/mounted_tile['path']).read_bytes())['paint_stack']['layers']
            clear_outlines = [receipt for node in mounted_layers if (receipt:=node.get('opaque_outline_surface'))
                              and receipt.get('clear_backdrop',{}).get('placement',{}).get('y',0)>0]
            self.assertTrue(clear_outlines)
            for receipt in clear_outlines:
                proof = receipt['clear_backdrop']
                self.assertEqual(proof['last_command'],receipt['command']-2)
                self.assertTrue(any(control.get('clear_placement')==proof['placement']
                                    and control['geometry']==receipt['geometry']
                                    for control in rows[-1]['resources']['opaque_outline_controls']))
            for step, identity in (('virtual-mounted', 'virtual'), ('virtual-drafted', 'virtual'), ('async-mounted', 'async'),
                                   ('async-delivered', 'async')):
                checkpoint = next(row for row in rows if row['type']=='checkpoint' and row['step']==step)
                ref = checkpoint['resources']['context_tiles'][2]
                tile = json.loads((output/ref['path']).read_bytes())
                group, = (row['isolated_shadow_group'] for row in tile['paint_stack']['layers']
                          if 'isolated_shadow_group' in row and
                          f'gallery.select.{identity}.popup' in row['owner_targets'])
                if step == 'async-delivered':
                    self.assertNotIn('clear_prefix_bottom', group)
                    self.assertNotIn('prefix_text_clips', group)
                    nodes = {row['backend_node_id']: row for row in tile['paint_stack']['layers']}
                    lower_outline = [member for member in group['outline_prefix_members']
                                     if nodes[member['node']]['actual']['bounds']['y'] >=
                                     group['bounds']['y'] + group['bounds']['height']]
                    self.assertTrue(lower_outline)
                    for member in lower_outline:
                        self.assertLess(member['command'],group['clip_command'])
                    svg, = (member for member in group['svg_prefix_members']
                            if 'gallery.select.async' in nodes[member['node']]['owner_targets'])
                    path = nodes[svg['node']]
                    self.assertEqual(path['node_name'], 'path')
                    self.assertEqual(svg['viewport'], nodes[path['ancestry'][1]]['actual']['bounds'])
                    self.assertEqual(svg['alpha'], 64)
                    self.assertIn(dict(node=svg['backing'], command=svg['command'] - 6), lower_outline)
                    self.assertLess(svg['command'], group['clip_command'])
                else:
                    bounds = group['bounds']
                    self.assertGreaterEqual(group['clear_prefix_bottom'], bounds['y']+bounds['height'])
                    clips = group['prefix_text_clips']
                    self.assertEqual(4+4*len(clips), group['clip_command'])
                    for clip in clips:
                        self.assertGreaterEqual(clip['top'], group['clear_prefix_bottom'])
                        self.assertLess(clip['left'], clip['right'])
                        self.assertLess(clip['top'], clip['bottom'])
                if step == 'virtual-drafted':
                    option = group['opaque_option_ink']
                    white = group['white_fill_command']
                    self.assertEqual((option['tint_command'],option['ink_command']),(white+7,white+10))
                    text, = (row for row in tile['paint_stack']['layers']
                             if row['backend_node_id']==option['text'])
                    self.assertIn(option['option'],text['ancestry'])

    def test_missing_target_fails_real_browser(self):
        req = request()
        req['definition']['checkpoints'][0]['targets'] = ['absent']
        with self.assertRaisesRegex(bootstrap.PreparationError, 'execution failed'):
            self.execute(req)

    def test_external_network_is_rejected_in_execute(self):
        req = request(controls={'button': {'component': 'Button'}}, slots={'button': {'content': 'Network'}})
        # Use a font resource URL via public theme font-family? That cannot issue a network request.
        # Instead append an explicit resource request to a test worker's bundle after its real official build.
        # This validates the worker's network boundary; it is never a product/reference code path.
        _, _, output = self.execute(req)
        config = json.loads((output / 'worker.json').read_text(encoding='utf-8'))
        negative = OUT / uuid.uuid4().hex
        negative.mkdir()
        for name in ('tmp', 'cache', 'config'):
            (negative / name).mkdir()
        bundle = negative / 'bundle'
        shutil.copytree(output / 'bundle', bundle)
        with (bundle / 'app.js').open('a') as stream:
            stream.write("\nfetch('https://example.invalid/undeclared').catch(()=>{});\n")
        config.update(output=str(negative), build=str(bundle))
        (negative / 'worker.json').write_text(json.dumps(config))
        result = bootstrap.subprocess.run([config['prepared']['node'], str(web.HERE / 'execute.mjs'), str(negative / 'worker.json')],
                                          capture_output=True, timeout=40)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('execute network denied', (negative / 'error.json').read_text(encoding='utf-8'))

    def test_protocol_rejects_skipped_input_missing_frame_complete_and_wrong_nonce(self):
        req = request()
        _, records, output = self.execute(req)
        changes = [lambda rows: rows[:-1],
                   lambda rows: [r for r in rows if r['type'] != 'receipt'],
                   lambda rows: [dict(r, captures=[]) if r['type'] == 'checkpoint' else r for r in rows],
                   lambda rows: [dict(r, nonce='old') if r['type'] == 'checkpoint' else r for r in rows],
                   lambda rows: [dict(r, receipt={**r['receipt'], 'dispatched': False}) if r['type'] == 'receipt' else r for r in rows],
                   lambda rows: [dict(r, resources={}) if r['type'] == 'checkpoint' else r for r in rows]]
        for change in changes:
            modified = OUT / uuid.uuid4().hex
            shutil.copytree(output, modified)
            (modified / 'observations.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in change(deepcopy(records))))
            with self.assertRaises((bootstrap.PreparationError, ValueError)):
                web.validate_observations(modified, req)

    def worker_control(self, output, transform, driver_transform=None):
        from demo_differential.adapters import stop_tree

        config = json.loads((output / 'worker.json').read_text(encoding='utf-8'))
        negative = OUT / uuid.uuid4().hex
        negative.mkdir()
        for name in ('tmp', 'cache', 'config'):
            (negative / name).mkdir()
        bundle = negative / 'bundle'
        shutil.copytree(output / 'bundle', bundle)
        app = bundle / 'app.js'
        app.write_text(transform(app.read_text(encoding='utf-8')), encoding='utf-8')
        config.update(output=str(negative), build=str(bundle))
        (negative / 'worker.json').write_text(json.dumps(config))
        driver = web.HERE / 'execute.mjs'
        if driver_transform:
            transformed = negative / 'execute.mjs'
            transformed.write_text(driver_transform(driver.read_text(encoding='utf-8')), encoding='utf-8')
            driver = transformed
        argv = [config['prepared']['node'], str(driver), str(negative / 'worker.json')]
        with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              start_new_session=os.name != 'nt') as worker:
            try:
                stdout, stderr = worker.communicate(timeout=web.EXECUTION_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                stop_tree(worker)
                raise
            result = subprocess.CompletedProcess(argv, worker.returncode, stdout, stderr)
        return result, negative

    def test_actual_component_execution_and_public_prop_negative_controls(self):
        req = request(controls={'button': {'component': 'Button', 'disabled': False}},
                      slots={'button': {'content': 'Identity control'}})
        _, _, output = self.execute(req)
        insertion = 'const props = { ...publicProps, "data-testid": identity };'
        def wrong_props(text):
            self.assertIn(insertion, text)
            return text.replace(insertion, insertion + '\nprops.disabled = true;')
        result, negative = self.worker_control(output, wrong_props)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('effective public prop mismatch', (negative / 'error.json').read_text(encoding='utf-8'))
        result, negative = self.worker_control(output, lambda text: text + '\nwindow.__reference.fibers = () => [];\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('actual official component did not execute', (negative / 'error.json').read_text(encoding='utf-8'))

    def test_real_skipped_mouse_dispatch_is_detected(self):
        req = request(controls={'button': {'component': 'Button'}}, slots={'button': {'content': 'Dispatch negative'}},
                      actions=click('button') + [action('capture', 'checkpoint')])
        _, _, output = self.execute(req)
        def skip_down(text):
            original = "await page.mouse.down({ button: parameters.button === 'primary' ? 'left' : 'right' });"
            self.assertEqual(text.count(original), 1)
            return text.replace(original, 'void 0; // test deliberately omitted actual dispatch')
        result, negative = self.worker_control(output, lambda text: text, skip_down)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('input not executed/trusted', (negative / 'error.json').read_text(encoding='utf-8'))

    def test_actual_options_mismatch_is_detected(self):
        req = request('components/select/demo/basic.tsx', {'selector': {'component': 'Select', 'width': 200}},
                      {'selector': {'value': 'a', 'options': [{'value': 'a', 'label': 'Alpha'}, {'value': 'b', 'label': 'Beta'}]}})
        _, _, output = self.execute(req)
        def wrong_options(text):
            original = 'props.options = options;'
            self.assertEqual(text.count(original), 1)
            return text.replace(original, 'props.options = [...options].reverse();')
        result, negative = self.worker_control(output, wrong_options)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('effective options mismatch', (negative / 'error.json').read_text(encoding='utf-8'))

    def test_hidden_saved_position_still_sends_real_input(self):
        steps = [action('save-position', 'pointer-move', 'button', {'x_fraction': .5, 'y_fraction': .5})]
        steps += click('button', 'hidden') + [action('capture', 'checkpoint')]
        for step in steps:
            if step['step'].startswith('hidden'):
                step['preconditions'] = {'allow_hidden_saved': True}
        req = request(controls={'button': {'component': 'Button'}}, slots={'button': {'content': 'Hide input contract'}}, actions=steps)
        _, _, output = self.execute(req)
        code = """
const originalStep = window.__reference.step;
window.__reference.step = (id, timestamp) => {
  originalStep(id, timestamp);
  if (id === 'hidden-down') window.__reference.element('button').style.visibility = 'hidden';
};
"""
        result, negative = self.worker_control(output, lambda text: text + code)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        records = web.validate_observations(negative, req)
        self.assertFalse(records[-1]['callbacks'])
        sent = [r for r in records if r['type'] == 'receipt' and r['step'].startswith('hidden')]
        self.assertEqual(len(sent), 2)
        self.assertTrue(all(r['receipt']['dispatched'] for r in sent))
        self.assertTrue(all(any(e['trusted'] for e in r['resources']['input_events']) for r in sent))

    def test_wrong_props_data_adapter_font_tag_are_rejected(self):
        req = request(controls={'button': {'component': 'Button'}}, slots={'button': {'content': 'Contract'}})
        prepared = bootstrap.verify_prepared(PREPARED)
        web.validate_request(req, prepared)
        mutations = [lambda x: x['definition']['fixture']['props']['controls']['button'].update(style={'padding': 99}),
                     lambda x: x['definition']['official'].update(adapter_sha256='a' * 64),
                     lambda x: x['font_files'][0].update(sha256='a' * 64),
                     lambda x: x['definition']['official'].update(demo_sha256='a' * 64),
                     lambda x: x['definition']['fixture']['data'].update(unconsumed={'value': 'x'}),
                     lambda x: x['definition']['fixture']['props']['controls']['button'].update(width='calc(100%)'),
                     lambda x: x['definition']['fixture']['slots']['button'].update(content={'dangerouslySetInnerHTML': 'x'}),
                     lambda x: x['definition']['official']['adaptation'][0].update(reason='   ')]
        for mutate in mutations:
            changed = deepcopy(req)
            mutate(changed)
            with self.assertRaises((bootstrap.PreparationError, ValueError)):
                web.validate_request(changed, prepared)


if __name__ == '__main__':
    unittest.main()
