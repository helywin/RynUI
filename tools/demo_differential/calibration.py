"""Finite independent pilot calibration; ordinary run only verifies/consumes it.

Only the fixed control corpus is admissible. All evidence remains under out/.
Saved statistics are never trusted in lieu of their underlying capture streams.
"""
from __future__ import annotations

import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path

from .adapters import RunError
from .protocol import ROOT, FIXTURES, ProtocolError, read, relative_path, output_path, validate, finite
from .color_metrics import rgb8_delta_e00, source_over, unmix_coverage,dual_background,visible_basis,solve_visible_contributions
from .regions import crop_rgba, coverage_metrics,shadow_profile_metrics
from .device_metrics import stable_device_metrics

KIND = 'pilot-independent-v1'
CASES = ['antd665.button.basic-states.v1','antd665.input.controlled-edit.v1','antd665.select.popup-lifecycle.v1']
MAX_CONTROLS = 384
# Fixed before observing a control. No histogram, gamma fit, or adaptive margins.
POLICY = {
    'geometry.logical_px': ('logical-px','relative-fixed-host',.25,0,0,.25),
    'text.geometry_logical_px': ('logical-px','semantic-group',.5,0,0,.25),
    'transport.max_channel_residual': ('byte','opaque-transport-sentinel',0,0,0,1),
    'color.flat_delta_e00': ('delta-e00','srgb-D65-flat',1,0,.01,.1),
    'color.text_interior_delta_e00': ('delta-e00','srgb-D65-ink-core',1,0,.01,.1),
    'pixels.coverage_mass_relative_error': ('relative','per-shape',.05,0,.001,.002),
    'pixels.contour_distance_px': ('physical-px','sampled-coverage-half-isocontour',.5,0,0,.5),
    'pixels.coverage_local_relative_error': ('relative','fixed-2x2-coverage-cells',.05,0,.001,.002),
    'text.coverage_mass_relative_error': ('relative','per-semantic-group',.05,0,.001,.002),
    'text.contour_distance_px': ('physical-px','sampled-coverage-half-isocontour',1,0,0,.5),
    'text.projection_relative_error': ('relative','per-group-row-and-column',.05,0,.001,.002),
    'shadow.coverage_mass_relative_error': ('relative','soft-shadow-visible-support',.05,0,.001,.002),
    'shadow.projection_relative_error': ('relative','soft-shadow-row-and-column',.05,0,.001,.002),
    'shadow.profile_max_error': ('normalized-alpha','soft-shadow-fixed-profile',.02,0,.001,.002),
    'shadow.tail_max_error': ('normalized-alpha','soft-shadow-fixed-tail',2/255,0,0,1/255),
    'overlap.contribution_max_error': ('normalized-alpha','fixed-source-visible-contribution',.05,0,.001,.002),
}
CAPS = {name: values[2] for name,values in POLICY.items()}


def digest(value):
    finite(value)
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def exact_fields(value, names, label):
    if not isinstance(value,dict) or set(value) != set(names.split()):
        raise ProtocolError(label+' has missing or unknown fields')
    return value


def required(value, keys, label):
    for key in keys:
        if key not in value or value[key] is None or value[key] == '' or value[key] == {} or value[key] == []:
            raise RunError(3,'calibration',label+' binding unavailable: '+key)
    finite(value)
    return {key:value[key] for key in keys}


def request_bytes(request):
    finite(request)
    return json.dumps(request,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()+b'\n'


def control_request(manifest, *,side,partition,board,fault,identity,nonce,launch_id,repetitions,restart):
    """Canonical producer input rebuilt solely from the fixed corpus and bindings."""
    import re
    if side not in ('native','web') or partition not in ('train','holdout','negative'):
        raise ProtocolError('unknown canonical control side/partition')
    if not re.fullmatch(r'[0-9a-f]{32}',nonce) or not re.fullmatch(r'[0-9a-f]{32}',launch_id):
        raise ProtocolError('canonical request nonce/launch identity malformed')
    if type(repetitions) is not int or not 1<=repetitions<=15 or type(restart) is not bool:
        raise ProtocolError('canonical request repetition/restart malformed')
    if partition=='negative':
        declaration=next((n for n in manifest['corpus']['negative'] if n['identity']==identity),None)
        if not declaration or fault!=declaration['fault'] or board!='train' or restart or repetitions!=1:
            raise ProtocolError('canonical negative identity differs')
    elif (board!=partition or fault!='none' or identity!=partition+('-restart' if restart else '-repeats') or
            restart and repetitions!=1 or not restart and repetitions<5):
        raise ProtocolError('canonical positive identity differs')
    mutation=fault if side=='native' or identity.startswith('both-') else 'none'
    cells=mutated_cells(manifest['corpus'],board,mutation)
    for cell in cells:
        if cell['kind']=='text' and cell.get('clip_glyph_right_px'):
            descriptor=next(f for f in manifest['fonts'] if f['weight']==cell['font_weight'] and
                f['identity']==('noto-sans' if ord(cell['content'])<128 else 'noto-sans-cjk-sc'))
            prior=manifest['font_priors'][descriptor['sha256']+':'+cell['content']]
            cell['outline_right_logical']=prior['bounds'][2]*cell['font_size']/prior['units']
    request = dict(schema_version=1,calibration_kind=KIND,nonce=nonce,process_launch_id=launch_id,
        side=side,partition=partition,board=board,fault=fault,restart=restart,repetitions=repetitions,
        actual_dpr=manifest['scope']['actual_dpr'],font_files=[{**f,'path':str(output_path(ROOT/relative_path(f['path'])))} for f in manifest['fonts']],
        binding=manifest['binding'],cells=cells,panels=manifest['corpus']['panels'],
        clear_rgba=manifest['environment']['native_capture']['clear_rgba'],
        raster_policy=manifest['environment']['native_capture']['font_raster_policies'][0])
    if side == 'native' and 'icon_rasterizer' in manifest['environment']['native_capture']:
        request['icon_rasterizer'] = manifest['environment']['native_capture']['icon_rasterizer']
    if side == 'native' and 'shape_rasterizer' in manifest['environment']['native_capture']:
        request['shape_rasterizer'] = manifest['environment']['native_capture']['shape_rasterizer']
    return request


def verify_trial_request(manifest,trial,side,record,paths):
    ref=trial[side]
    for role in ('request','launch'):
        if ref[role] not in paths:raise RunError(4,'protocol','missing canonical '+role+' artifact')
    request=read(paths[ref['request']]);launch=read(paths[ref['launch']])
    identity=Path(ref['stream']).parts[0]
    if trial['identity']!=(identity if trial['partition']=='negative' else identity+'.'+str(ref['ordinal'])):
        raise ProtocolError('trial identity differs from canonical request/repetition')
    rebuilt=control_request(manifest,side=side,partition=trial['partition'],board=trial['board'],fault=trial['fault'],
        identity=identity,nonce=request.get('nonce',''),launch_id=request.get('process_launch_id',''),
        repetitions=request.get('repetitions'),restart=trial['restart'])
    if request!=rebuilt or paths[ref['request']].read_bytes()!=request_bytes(rebuilt):
        raise ProtocolError('canonical '+side+' request bytes/semantics differ')
    if record.get('request_sha256')!=sha(paths[ref['request']]) or record.get('sample_ordinal')!=ref['ordinal']:
        raise RunError(4,'protocol','control capture is bound to another request/repetition')
    if (record['nonce']!=request['nonce']+'-'+str(ref['ordinal']) or not 0<=ref['ordinal']<request['repetitions']):
        raise RunError(4,'protocol','control sample ordinal/nonce differs')
    actual=record.get('process',{})
    if (actual.get('launch_id')!=launch.get('launch_id') or launch.get('launch_id')!=request['process_launch_id'] or
            type(actual.get('pid')) is not int or actual['pid']<=0 or type(launch.get('pid')) is not int or launch['pid']<=0 or
            type(launch.get('started_ns')) is not int or launch['started_ns']<=0):
        raise RunError(4,'protocol','actual process launch receipt differs')
    if side=='web' or manifest['environment']['native']['platform']=='windows':
        if actual['pid']!=launch['pid']:raise RunError(4,'protocol','worker PID differs from actual launched process')
    elif launch['pid'] not in actual.get('ancestry',[]):
        raise RunError(4,'protocol','actual worker is outside the private launcher process ancestry')
    if record['process_nonce']!=str(actual['pid'])+':'+str(actual.get('started_ticks')):
        raise RunError(4,'protocol','producer process identity is not actual PID/start')
    snapshot=record.get('snapshot_json')
    if (not isinstance(snapshot,str) or hashlib.sha256(snapshot.encode()).hexdigest()!=record.get('snapshot_sha256') or
            json.loads(snapshot)!=dict(controls=record['controls'],commands=record['submitted_commands'])):
        raise RunError(4,'protocol','per-capture actual source/command snapshot is not bound')
    tools=manifest['tools']
    argv=launch.get('argv',[])
    output=paths[ref['stream']].parent
    if side=='native':
        expected=[str(ROOT/relative_path(tools['control_binary'])),'--request',str(paths[ref['request']]),'--output',str(output)]
        if argv[-5:]!=expected:raise ProtocolError('actual native launch argv/request differs')
    else:
        worker_name=(Path(ref['stream']).parent/'worker.json').as_posix()
        if worker_name not in paths:raise ProtocolError('actual Web worker configuration absent')
        worker=read(paths[worker_name])
        if (worker.get('request_path')!=str(paths[ref['request']]) or worker.get('output')!=str(output) or
                Path(worker.get('build','')).resolve()!=paths[manifest['bootstrap']['control_bundle']['app.js']].parent or
                worker.get('prepared')!=read(paths[manifest['bootstrap']['prepared']])):
            raise ProtocolError('actual Web launch config/request/bundle differs')
        if argv!=[worker['prepared']['node'],str(ROOT/'tools/demo_reference_web/calibration.mjs'),str(paths[worker_name])]:
            raise ProtocolError('actual Web launcher argv differs')
    return request


def validate_control_count(cells):
    if not isinstance(cells,list) or len(cells)>MAX_CONTROLS:
        raise ProtocolError('control cell count exceeds 384')
    return cells


def candidate_rows(positives, holdouts, negatives):
    """Input values must have been recomputed from verified control captures."""
    if any(set(values)-set(POLICY) for vector in (positives,holdouts,negatives) for values in vector.values()):
        raise ProtocolError('unknown calibration metric input')
    rows=[]
    for name,(unit,domain,cap,floor,margin,gap) in POLICY.items():
        vectors=[]
        for label,source in (('positive',positives),('holdout',holdouts),('negative',negatives)):
            vector=[(identity,values[name]) for identity,values in source.items() if name in values]
            if not vector or any(type(v) not in (int,float) or not math.isfinite(v) or v < 0 for _,v in vector):
                raise RunError(3,'calibration',label+' controls missing/non-finite: '+name)
            vectors.append(vector)
        positive_id,positive=max(vectors[0],key=lambda row:row[1])
        holdout_id,holdout=max(vectors[1],key=lambda row:row[1])
        negative_id,negative=min(vectors[2],key=lambda row:row[1])
        candidate=max(floor,positive+margin)
        if candidate > cap:
            raise RunError(3,'calibration',f'{name}: train {positive_id} candidate {candidate:.6g} exceeds cap {cap:.6g}')
        if holdout > candidate:
            raise RunError(3,'calibration',f'{name}: holdout {holdout_id} measured {holdout:.6g} exceeds {candidate:.6g}')
        if negative < candidate+gap:
            raise RunError(3,'calibration',f'{name}: negative {negative_id} measured {negative:.6g} is below {candidate+gap:.6g}')
        rows.append(dict(identity=name,unit=unit,domain=domain,threshold=candidate,hard_cap=cap,
            quantization_floor=floor,positive_max=positive,margin=margin,holdout_max=holdout,
            negative_min=negative,safety_gap=gap,positive_ids=[i for i,_ in vectors[0]],
            holdout_ids=[i for i,_ in vectors[1]],negative_ids=[i for i,_ in vectors[2]]))
    return rows


def checked_artifact(root, artifact):
    exact_fields(artifact,'path sha256 bytes','calibration artifact')
    root=output_path(root)
    path=(root/relative_path(artifact['path'])).resolve()
    if not path.is_relative_to(root) or path == root or not path.is_file():
        raise ProtocolError('calibration artifact escapes or is absent')
    if (type(artifact['bytes']) is not int or artifact['bytes'] < 1 or path.stat().st_size != artifact['bytes'] or
            sha(path) != artifact['sha256']):
        raise ProtocolError('calibration artifact bytes/hash differ: '+artifact['path'])
    return path


def evidence_manifest(profile):
    """Verify the finite envelope before opening any image or executable path."""
    evidence=profile['evidence']
    if not evidence:
        raise RunError(3,'calibration','independent calibration evidence is unavailable')
    path=output_path(ROOT/relative_path(evidence['path']))
    if not path.is_file() or sha(path) != evidence['sha256']:
        raise RunError(3,'calibration','calibration manifest is absent or changed')
    if path.name != evidence['sha256']+'.json':
        raise ProtocolError('calibration manifest must be content addressed')
    manifest=read(path)
    exact_fields(manifest,'schema_version calibration_kind binding source environment tools scope color corpus policy artifacts trials fonts fonttools_library font_priors bootstrap','calibration manifest')
    if manifest['schema_version'] != 1 or manifest['calibration_kind'] != KIND:
        raise ProtocolError('unknown calibration evidence kind')
    if manifest['policy'] != {key:list(value) for key,value in POLICY.items()}:
        raise ProtocolError('calibration policy changed')
    if evidence['policy_sha256'] != digest(manifest['policy']):
        raise ProtocolError('calibration policy hash differs')
    corpus=read(FIXTURES/'pilot-calibration.json')
    if (manifest['corpus'] != corpus or sha(FIXTURES/'pilot-calibration.json') != evidence['control_definition_sha256'] or
            profile['corpus_hash'] != digest(corpus)):
        raise ProtocolError('calibration corpus changed or was replaced by observed pilot output')
    for key in ('algorithm_hash','source_hash','environment_hash','tool_hash','font_hashes','font_policy'):
        if key not in manifest['binding'] or manifest['binding'][key] != profile[key]:
            raise RunError(3,'calibration','calibration manifest binding differs: '+key)
        if manifest['binding'][key] is None:
            raise RunError(3,'calibration','calibration binding is unavailable')
    if digest(manifest['source']) != profile['source_hash'] or digest(manifest['environment']) != profile['environment_hash']:
        raise ProtocolError('source/environment descriptions do not reconstruct binding hashes')
    if digest(manifest['tools']) != profile['tool_hash']:
        raise ProtocolError('tool closure does not reconstruct binding hash')
    exact_fields(manifest['tools'],'python files native_binary control_binary','tool closure')
    from .comparison import algorithm_hash
    from .source_closure import source_manifest
    from .pilots import FONTS
    if (profile['algorithm_hash'] != algorithm_hash() or manifest['source']['native'] != source_manifest(ROOT) or
            profile['font_hashes'] != [f['sha256'] for f in FONTS]):
        raise RunError(3,'calibration','algorithm/full native source/ordered seven fonts changed')
    if [{k:f.get(k) for k in ('identity','sha256','face_index','weight')} for f in manifest['fonts']]!=FONTS:
        raise RunError(3,'calibration','actual ordered font descriptors differ from the frozen seven-file scope')
    for item in manifest['tools']['files']:
        exact_fields(item,'path sha256 bytes','calibration tool closure')
        path_tool=(ROOT/relative_path(item['path'])).resolve()
        if not path_tool.is_relative_to(ROOT) or not path_tool.is_file() or sha(path_tool) != item['sha256'] or path_tool.stat().st_size != item['bytes']:
            raise RunError(3,'calibration','calibration tool/source bytes changed: '+item['path'])
    file_table={item['path']:item for item in manifest['tools']['files']}
    if len(file_table)!=len(manifest['tools']['files']):raise ProtocolError('duplicate tool closure path')
    mandatory={ROOT/'tools/run_demo_differential.py',ROOT/'third_party/ant-design-icons/manifest.json'}
    for area in (ROOT/'tools/demo_differential',ROOT/'tools/demo_reference_web',ROOT/relative_path(manifest['fonttools_library'])):
        mandatory.update(p for p in area.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc')
    mandatory.update(ROOT/relative_path(font['path']) for font in manifest['fonts'])
    if any(p.relative_to(ROOT).as_posix() not in file_table for p in mandatory):
        raise ProtocolError('incomplete actual algorithm/worker/font tool closure')
    for role in ('native_binary','control_binary'):
        if manifest['tools'][role] not in file_table:raise ProtocolError('missing actual binary tool role')
    hashes={item['sha256'] for item in file_table.values()}
    if any(manifest['environment']['libraries'][key] not in hashes for key in ('browser_sha256','node_sha256')):
        raise ProtocolError('missing actual browser/Node executable from tool closure')
    import sys
    if manifest['tools']['python'] != sys.version:
        raise RunError(3,'calibration','actual Python interpreter changed')
    if all_font_priors(manifest['fonts'],corpus=read(FIXTURES/'pilot-calibration.json'),
                   library=output_path(ROOT/relative_path(manifest['fonttools_library']))) != manifest['font_priors']:
        raise RunError(3,'calibration','SFNT cmap/metrics/outline priors do not reconstruct')
    if manifest['scope'] != profile['scope'] or manifest['color'] != profile['color']:
        raise RunError(3,'calibration','calibration scope/color differs')
    if (profile['scope']['cases'] != CASES or profile['scope']['actual_dpr'] is None or
            profile['scope']['origin_phase_px'] != [0,0] or profile['masks']):
        raise RunError(3,'calibration','unsupported or incomplete pilot scope')
    expected_scope=dict(cases=CASES,locale='zh-CN',direction='ltr',theme='default',motion='disabled',
        font_policy='pinned',actual_dpr=profile['scope']['actual_dpr'],origin_phase_px=[0,0],
        materials=corpus['materials'],font_sizes_weights=[dict(size=s,weight=w) for s in corpus['font_sizes'] for w in corpus['font_weights']])
    if profile['scope']!=expected_scope:
        raise RunError(3,'calibration','scope does not reconstruct exactly from the fixed independent corpus')
    artifacts=manifest['artifacts']
    if not artifacts or len({a['path'] for a in artifacts}) != len(artifacts):
        raise ProtocolError('missing or duplicate evidence artifact')
    if digest(artifacts) != evidence['observations_and_captures_manifest_sha256']:
        raise ProtocolError('observation/capture artifact manifest differs')
    if (manifest['color']['control_evidence_sha256']!=digest(artifacts) or
            manifest['color']['web']['launch_args_hash']!=digest(manifest['environment']['web']['launch_args']) or
            '--force-color-profile=srgb' not in manifest['environment']['web']['launch_args']):
        raise ProtocolError('verified opaque domain lacks its actual capture/tool color evidence binding')
    paths={a['path']:checked_artifact(path.parent,a) for a in artifacts}
    for partition,label in (('train','train_ids'),('holdout','holdout_ids'),('negative','negative_ids')):
        if [t['identity'] for t in manifest['trials'] if t['partition']==partition] != evidence[label]:
            raise ProtocolError('profile partition identities differ from actual evidence')
    if any(sum(t['partition']==part and not t['restart'] for t in manifest['trials']) != profile['repetitions']
           for part in ('train','holdout')):
        raise ProtocolError('profile repetition declaration differs from actual controls')
    return manifest,paths,path.parent


def verify_profile_evidence(profile, *, image_module=None,native_binary_sha256=None):
    validate('profile',profile)
    if profile['calibrated'] is not True:
        raise RunError(3,'calibration','uncalibrated profile cannot grant a working domain')
    return _verified_thresholds(profile, evidence_manifest(profile), image_module, native_binary_sha256)


def _reconstruct_metrics(evidence, image_module, binary_sha256=None, *, measurements=None):
    manifest,paths,root=evidence
    if image_module is not None:
        site=Path(image_module.__file__).resolve().parent.parent
        files={f['path'] for f in manifest['tools']['files']}
        if any(p.relative_to(ROOT).as_posix() not in files for p in site.rglob('*')
               if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc'):
            raise ProtocolError('locked decoder installation is missing from the actual tool closure')
    if binary_sha256 is not None:
        files={f['path']:f for f in manifest['tools']['files']}
        if files.get(manifest['tools']['native_binary'],{}).get('sha256')!=binary_sha256:
            raise RunError(3,'calibration','profile was calibrated against another native binary/configuration')
    return evaluate_trials(manifest,paths,root,image_module=image_module,measurements=measurements)


def _verified_thresholds(profile, evidence, image_module, binary_sha256):
    # A supplied profile must reconstruct from actual trials in this invocation.
    recomputed=_reconstruct_metrics(evidence,image_module,binary_sha256)
    if recomputed != profile['metrics']:
        raise RunError(3,'calibration','profile metrics do not reconstruct from actual controls')
    return {row['identity']:row['threshold'] for row in recomputed}


class _ProfileProof:
    """The verified calibration snapshot reused only inside one invocation."""

    def __init__(self, profile, evidence, decoder, binary_sha256):
        self._thresholds = tuple(_verified_thresholds(profile, evidence, decoder, binary_sha256).items())
        self._manifest = request_bytes(evidence[0])
        self._input = digest(profile), Path(decoder.__file__).resolve(), binary_sha256

    def thresholds_for(self, profile, decoder, binary_sha256):
        actual = digest(profile), Path(decoder.__file__).resolve(), binary_sha256
        if actual != self._input:
            raise RunError(3,'calibration','verified profile, decoder or native binary changed within this invocation')
        return dict(self._thresholds)

    def manifest(self):
        return json.loads(self._manifest)


def preflight_profile(options):
    """Supported consumer entry: dependency/source/control recheck before probes."""
    from .comparison_dependencies import image_module
    profile=validate('profile',read(options['profile_file']))
    if profile['calibrated'] is not True:
        raise RunError(3,'calibration','uncalibrated profile cannot grant a working domain')
    evidence=evidence_manifest(profile)
    manifest=evidence[0]
    sites={str((ROOT/relative_path(item['path'])).parent.parent) for item in manifest['tools']['files']
           if item['path'].endswith('/PIL/__init__.py')}
    site=options.get('comparison_site')
    if site is None:
        if len(sites)!=1:raise RunError(3,'calibration','actual locked decoder site cannot be uniquely reconstructed')
        site=next(iter(sites))
    site=output_path(site)
    decoder=image_module(site)
    proof=_ProfileProof(profile,evidence,decoder,sha(Path(options['binary'])))
    return {**options,'comparison_site':str(site),'profile_proof':proof}


def evaluate_trials(manifest, paths, root, *, image_module=None, measurements=None):
    if image_module is None:
        raise RunError(3,'calibration','locked image decoder is required to reconstruct calibration')
    verify_bootstrap(manifest,paths,root)
    corpus=manifest['corpus']
    from .glyph_witness import build as build_glyph_witnesses, build_icons
    source_cells = control_cells(corpus, 'train') + control_cells(corpus, 'holdout')
    witnesses = build_glyph_witnesses(manifest, ROOT, source_cells)
    icon_masks = build_icons(manifest, ROOT, source_cells)
    trials=manifest['trials']
    if not trials or len({t['identity'] for t in trials}) != len(trials):
        raise ProtocolError('missing/duplicate calibration trial')
    positive,holdout,negative={},{},{}
    nonces=set()
    fences={}
    transparent_probes={}
    raster_measurements={}
    control_pixel_results={}
    partitions={'train':[],'holdout':[],'negative':[]}
    for trial in trials:
        exact_fields(trial,'identity partition board fault restart native web','calibration trial')
        partition=trial['partition']
        if partition not in partitions or trial['board'] not in ('train','holdout'):
            raise ProtocolError('unknown calibration partition/board')
        if type(trial['restart']) is not bool:
            raise ProtocolError('restart must be an observed process boundary')
        partitions[partition].append(trial)
        observations=[]
        images=[]
        for side in ('native','web'):
            exact_fields(trial[side],'stream capture request launch ordinal','calibration stream reference')
            stream_name,capture_name=trial[side]['stream'],trial[side]['capture']
            if stream_name not in paths or capture_name not in paths:
                raise RunError(4,'protocol','trial is missing its owned stream/capture artifact')
            record=read(paths[stream_name])
            exact_fields(record,'schema_version calibration_kind side nonce process_nonce process request_sha256 sample_ordinal snapshot_sha256 snapshot_json submitted_commands board fault restart provenance capture controls complete','control stream')
            verify_trial_request(manifest,trial,side,record,paths)
            if (record['schema_version'] != 1 or record['calibration_kind'] != KIND or record['side'] != side or
                    record['board'] != trial['board'] or record['fault'] != trial['fault'] or
                    record['restart'] != trial['restart'] or record['complete'] is not True):
                raise RunError(4,'protocol','control stream identity/completion differs')
            nonce=(side,record['nonce'])
            if not record['nonce'] or nonce in nonces:
                raise RunError(4,'protocol','stale/repeated control capture nonce')
            nonces.add(nonce)
            c=record['capture']
            exact_fields(c,'path sha256 raw raw_sha256 width height dpr clear_rgba readback_id fence_id fence_completed codec_fence_id codec_readback_id codec_raw_match native_receipt raw_alpha_available raw_alpha_min raw_alpha_max raw_opaque_pixels raw_total_pixels source_channel_order framebuffer_format color_profile alpha','control capture')
            prefix=Path(stream_name).parent
            if (prefix/relative_path(c['path'])).as_posix() != capture_name or sha(paths[capture_name]) != c['sha256']:
                raise ProtocolError('control capture is bound to another stream')
            raw_name=(prefix/relative_path(c['raw'])).as_posix()
            if raw_name not in paths or sha(paths[raw_name]) != c['raw_sha256']:
                raise RunError(4,'protocol','control raw RGBA artifact is absent or changed')
            key=(side,record['process_nonce'])
            previous=fences.get(key,0)
            if (not record['process_nonce'] or type(c['fence_id']) is not int or c['fence_id'] <= previous or
                    c['readback_id'] != c['fence_id'] or c['fence_completed'] is not True):
                raise RunError(4,'protocol','control has no fresh completed fence')
            if (c['codec_raw_match'] is not True or c['codec_readback_id'] != c['codec_fence_id'] or
                    type(c['codec_fence_id']) is not int or
                    c['codec_fence_id'] < c['fence_id']+(1 if side=='native' else 0)):
                raise RunError(4,'protocol','opaque codec/raw receipts are incomplete or merged')
            fences[key]=c['codec_fence_id']
            if c['dpr'] != manifest['scope']['actual_dpr']:
                raise RunError(3,'calibration','control actual DPR differs')
            raw=paths[raw_name].read_bytes()
            size=(c['width'],c['height'])
            if (any(type(v) is not int or v <= 0 for v in size) or len(raw) != size[0]*size[1]*4):
                raise RunError(4,'protocol','raw RGBA extent differs')
            pixels = size[0] * size[1]
            if (c['raw_alpha_available'] is not True or raw[3::4].count(255) != pixels or
                    (c['raw_alpha_min'], c['raw_alpha_max'], c['raw_opaque_pixels'], c['raw_total_pixels']) !=
                    (255, 255, pixels, pixels)):
                raise RunError(3,'calibration','opaque control lacks measured all-A255 raw alpha')
            with image_module.open(paths[capture_name]) as image:
                if image.size != size or image.convert('RGBA').tobytes() != raw:
                    raise RunError(3,'calibration','control codec does not preserve opaque raw RGBA')
            expected_color=manifest['color'][side]
            if side=='native':
                receipt=exact_fields(c['native_receipt'],'renderer_owner device_epoch scene_revision pixel_width pixel_height dpr','native scene receipt')
                if (any(type(receipt[k]) is not int or receipt[k]<=0 for k in ('renderer_owner','device_epoch','scene_revision')) or
                        receipt['pixel_width']!=c['width'] or receipt['pixel_height']!=c['height'] or receipt['dpr']!=c['dpr']):
                    raise RunError(4,'protocol','native actual scene owner/epoch/revision/metrics receipt differs')
                if (c['framebuffer_format'] != expected_color['framebuffer_format'] or
                        c['source_channel_order'] != expected_color['source_channel_order'] or
                        c['color_profile'] != 'native-encoded-SDR' or c['alpha'] != 'premultiplied' or
                        c['clear_rgba']!=expected_color['clear_rgba']):
                    raise RunError(3,'calibration','native raw encoding differs')
                actual_capture=manifest['environment']['native_capture']
                if (c['framebuffer_format']!=actual_capture['framebuffer_format'] or
                        c['source_channel_order']!=actual_capture['source_channel_order'] or
                        c['clear_rgba']!=actual_capture['clear_rgba']):
                    raise RunError(3,'calibration','control storage/clear differs from the actual three-pilot probe')
                prior=transparent_probes.get(prefix)
                if prior and (prior[0]['board'],prior[0]['fault'])!=(trial['board'],trial['fault']):
                    raise ProtocolError('one producer output reused across different control inputs')
                transparent_probes[prefix]=(trial,c['codec_fence_id'],(c['width'],c['height'],c['dpr']))
            else:
                if c['color_profile'] != 'sRGB-SDR' or c['alpha'] not in ('straight','opaque'):
                    raise RunError(3,'calibration','Web raw encoding differs')
                png=png_metadata(paths[capture_name])
                if (c['source_channel_order']!='RGBA' or c['native_receipt'] is not None or
                        c['framebuffer_format']!=png['format'] or png['format'] not in expected_color['file_formats'] or
                        png['color_chunks']!=expected_color['png_color_chunks']):
                    raise RunError(3,'calibration','actual Web PNG encoding/chunks differ from the bound domain')
            if record['provenance'].get('binding') != manifest['binding']:
                raise RunError(3,'calibration','control source/environment/font/tool binding differs')
            if side=='native':
                if record['provenance'].get('source') != manifest['source']['native']:
                    raise RunError(3,'calibration','control binary embeds another source closure')
                if record['provenance'].get('backend') != manifest['environment']['native']['backend']:
                    raise RunError(3,'calibration','control actual backend differs')
                rasterizer = actual_capture.get('shape_rasterizer', 'shader')
                if record['provenance'].get('shape_rasterizer', 'shader') != rasterizer:
                    raise RunError(3, 'calibration', 'control actual shape raster policy differs')
                if rasterizer == 'skia-rounded-coverage':
                    mask_draws = record['provenance'].get('locked_coverage_draws')
                    if type(mask_draws) is not int or mask_draws < 1:
                        raise RunError(3, 'calibration', 'control has no submitted locked rounded coverage')
                if record['provenance'].get('gpu') != manifest['environment']['native']['gpu']:
                    raise RunError(3,'calibration','control actual GPU/driver differs')
                for field in ('preset','toolchain','configuration','platform','shader'):
                    if record['provenance'].get(field)!=manifest['environment']['native'][field]:
                        raise RunError(3,'calibration','control actual '+field+' differs')
                if stable_device_metrics(record['provenance'].get('metrics'))!=manifest['environment']['metrics']:
                    raise RunError(3,'calibration','control actual stable window metrics differ')
                tools={t['path']:t for t in manifest['tools']['files']}
                if record['provenance'].get('binary_sha256')!=tools[manifest['tools']['control_binary']]['sha256']:
                    raise RunError(3,'calibration','control binary hash differs')
            else:
                if (record['provenance'].get('browser') != manifest['environment']['web'] or
                        record['provenance'].get('source_closure') != manifest['source']['closure']):
                    raise RunError(3,'calibration','control actual Web source/browser differs')
                verify_served_assets(Path(stream_name).parent,manifest,paths,trial[side]['request'])
            observations.append(record)
            images.append((raw,size))
        for control in observations[0]['controls']:
            if control['kind']=='text' and control['source'].get('raster_policy') not in manifest['environment']['native_capture']['font_raster_policies']:
                raise RunError(3,'calibration','actual native control font raster policy differs')
            if control['kind']=='icon' and icon_masks is not None:
                if control['source'].get('raster_policy', {}).get('rasterizer') != 'skia-svg-a8':
                    raise RunError(3, 'calibration', 'actual native control icon raster policy differs')
        # Every fence, acquisition and producer record was verified above.
        # Pixel-identical repeats with identical submitted sources have the
        # same deterministic measurement within this evidence evaluation.
        raster_key=(trial['board'],trial['fault'],tuple(
            (capture['raw_sha256'],record['snapshot_sha256'],capture['width'],capture['height'],capture['dpr'],
             request_bytes(capture['clear_rgba']))
            for record in observations for capture in (record['capture'],)))
        if raster_key not in raster_measurements:
            details = None if measurements is None else {}
            values,hard_failures=measure_controls(corpus,trial,observations,images,manifest['font_priors'],
                                                  details=details,witnesses=witnesses,icon_masks=icon_masks,
                                                  pixel_results=control_pixel_results)
            raster_measurements[raster_key]=(values,hard_failures,details)
        values,hard_failures,details=raster_measurements[raster_key]
        if measurements is not None:
            measurements.append(dict(identity=trial['identity'],partition=partition,fault=trial['fault'],**details))
        if partition=='negative':
            definition=next((r for r in corpus['negative'] if r['identity']==trial['identity']),None)
            if not definition or definition['fault'] != trial['fault']:
                raise ProtocolError('undeclared negative control')
            expected=set(definition['must_fail'])
            if any(name not in values and name not in hard_failures for name in expected):
                raise RunError(3,'calibration','negative control lacks required detection layer')
            negative[trial['identity']]={name:values[name] for name in expected if name in POLICY and name in values}
            if any(name not in hard_failures for name in expected if name not in POLICY):
                raise RunError(3,'calibration','negative hard gate did not detect actual injected primitive/input fault')
        else:
            if trial['fault'] != 'none' or hard_failures:
                raise RunError(3,'calibration','independent positive failed geometry/material/font/presence: '+','.join(hard_failures))
            (positive if partition=='train' else holdout)[trial['identity']]=values
    for partition in ('train','holdout'):
        rows=partitions[partition]
        repeats=[r for r in rows if not r['restart']]
        restarts=[r for r in rows if r['restart']]
        if len(repeats) < 5 or len(restarts) != 1 or any(r['board'] != partition for r in rows):
            raise RunError(4,'protocol','missing five controls or independent restart: '+partition)
        for side in ('native','web'):
            processes=[read(paths[r[side]['stream']])['process_nonce'] for r in rows]
            restart_index=rows.index(restarts[0])
            if processes[restart_index] in [p for i,p in enumerate(processes) if i!=restart_index]:
                raise RunError(4,'protocol','restart reused the original producer process')
    if [r['identity'] for r in partitions['negative']] != [r['identity'] for r in corpus['negative']]:
        raise RunError(4,'protocol','missing/reordered negative controls')
    for prefix,(trial,fence,actual_metrics) in transparent_probes.items():
        verify_transparent_probe(prefix,corpus,trial,paths,fence,actual_metrics)
    return candidate_rows(positive,holdout,negative)


def verify_served_assets(prefix,manifest,paths,request_name):
    name=(prefix/'served-assets.json').as_posix()
    if name not in paths:raise RunError(4,'protocol','actual served-asset receipt absent')
    receipt=read(paths[name])
    assets=receipt.get('assets',[])
    if len({a['url'] for a in assets})!=len(assets):raise ProtocolError('duplicate served asset role')
    table={a['url']:a for a in assets}
    for url,filename in [('/request.js','served-request.js'),('/','served-index.html')]:
        artifact=(prefix/filename).as_posix()
        if artifact not in paths or table.get(url,{}).get('sha256')!=sha(paths[artifact]) or table[url].get('requests',0)<1:
            raise ProtocolError('actual served document/request bytes are absent or changed')
    javascript=paths[(prefix/'served-request.js').as_posix()].read_text(encoding='utf-8')
    if (not javascript.startswith('window.__controlRequest=') or not javascript.endswith(';') or
            json.loads(javascript[len('window.__controlRequest='):-1])!=read(paths[request_name])):
        raise ProtocolError('actual served input differs from the canonical Web request')
    for url,role in [('/app.js','app.js'),('/app.css','app.css')]:
        artifact=manifest['bootstrap']['control_bundle'].get(role)
        if artifact is None:
            if url in table:raise ProtocolError('undeclared served CSS bundle')
            continue
        a=table.get(url,{})
        if artifact not in paths or a.get('sha256')!=sha(paths[artifact]) or a.get('bytes')!=paths[artifact].stat().st_size or a.get('requests',0)<1:
            raise ProtocolError('actual served '+role+' differs from frozen build output')
    for index,font in enumerate(manifest['fonts']):
        if table.get('/font/'+str(index),{}).get('sha256') not in (None,font['sha256']):
            raise ProtocolError('actual served font differs')
    # Unused fonts need not have a network request; their exact files and actual
    # selected faces remain mandatory in preflight and per-control observations.


def verify_bootstrap(manifest,paths,root):
    """Reopen actual probe streams/build receipts before measuring any controls."""
    from . import comparison,runner_evidence,pilots
    from .runner import _probe
    bootstrap=exact_fields(manifest['bootstrap'],'native_probes browser control_bundle consumer_bundle prepared prepared_directory','bootstrap evidence')
    tools={f['path']:f for f in manifest['tools']['files']}
    binary_sha=tools[manifest['tools']['native_binary']]['sha256']
    definitions=pilots.definitions()
    probes=bootstrap['native_probes']
    if [p['identity'] for p in probes]!=CASES:raise ProtocolError('incomplete environment probe case identities')
    native_env=manifest['environment']['native']
    for name,value in [('frozen-corpus.json',manifest['corpus']),('frozen-policy.json',manifest['policy'])]:
        if name not in paths or read(paths[name])!=value:raise ProtocolError('frozen bootstrap definition/policy differs')
    for definition,probe in zip(definitions,probes):
        if probe['stream'] not in paths or probe['request'] not in paths:raise RunError(4,'protocol','raw environment probe absent')
        case=_probe(definition);request=read(paths[probe['request']])
        if request.get('definition')!=case or request.get('nonce')!=probe['nonce'] or request.get('fault')!='none':
            raise ProtocolError('actual environment probe request differs from canonical pilot source')
        observed=runner_evidence.native(paths[probe['stream']],case,probe['nonce'],manifest['source']['native'],
            binary_sha,native_env['preset'],native_env['configuration'])
        if (stable_device_metrics(runner_evidence.metrics(observed,'native'))!=manifest['environment']['metrics'] or
                comparison.capture_description(observed)!=manifest['environment']['native_capture']):
            raise RunError(3,'calibration','actual environment probe does not reconstruct stable environment')
        if {k:observed['hello']['provenance'].get(k) for k in native_env}!=native_env:
            raise RunError(3,'calibration','actual native probe shader/platform/device/contract differs')
    if bootstrap['browser'] not in paths or read(paths[bootstrap['browser']])!=manifest['environment']['web']:
        raise ProtocolError('actual browser probe receipt differs')
    web_request_name='environment-web-request.json'
    if web_request_name not in paths:raise ProtocolError('actual Web environment probe request absent')
    web_probe=read(paths[web_request_name])
    exact_fields(web_probe,'calibration_kind nonce board fault restart repetitions actual_dpr cells panels font_files binding process_launch_id','Web environment probe request')
    if (web_probe['calibration_kind']!=KIND or web_probe['board']!='train' or web_probe['fault']!='none' or
            web_probe['restart'] is not False or web_probe['repetitions']!=0 or web_probe['binding']!={} or
            web_probe['actual_dpr']!=manifest['scope']['actual_dpr'] or web_probe['cells']!=control_cells(manifest['corpus'],'train') or
            web_probe['panels']!=manifest['corpus']['panels']):
        raise ProtocolError('actual Web environment probe input differs')
    verify_served_assets(Path(bootstrap['browser']).parent,manifest,paths,web_request_name)
    for key in ('control_bundle','consumer_bundle'):
        bundle=bootstrap[key]
        if not {'app.js','closure.json','metafile.json'}<=set(bundle) or any(p not in paths for p in bundle.values()):
            raise ProtocolError('incomplete actual bundle/metafile/closure artifacts')
        if read(paths[bundle['closure.json']])!=manifest['source']['closure']:
            raise ProtocolError('control/consumer official import closures differ')
        meta=read(paths[bundle['metafile.json']])
        for name in ('app.js','app.css'):
            if name in bundle:
                outputs=[v for p,v in meta.get('outputs',{}).items() if Path(p).name==name]
                if len(outputs)!=1 or outputs[0].get('bytes')!=paths[bundle[name]].stat().st_size:
                    raise ProtocolError('bundle bytes do not match actual build metafile')
    if bootstrap['prepared'] not in paths:raise ProtocolError('prepared tool/library receipt missing')
    prepared=read(paths[bootstrap['prepared']])
    from demo_reference_web import bootstrap as web_bootstrap
    current_prepared=web_bootstrap.verify_prepared(output_path(ROOT/relative_path(bootstrap['prepared_directory'])))
    if current_prepared!=prepared:raise ProtocolError('actual locked source/package/browser preparation changed')
    for field in ('browser_sha256','node_sha256','browser_libraries'):
        if prepared.get(field)!=manifest['environment']['libraries'][field]:raise ProtocolError('prepared/library receipt differs')


def png_metadata(path):
    """Strict RGB8/RGBA8 PNG structure/CRC. Color chunks are facts, not assumptions."""
    import struct
    import zlib
    raw=Path(path).read_bytes()
    if not raw.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ProtocolError('Web capture is not PNG')
    offset=8
    chunks=[]
    ihdr=None
    ended=False
    while offset < len(raw):
        if len(raw)-offset < 12:
            raise ProtocolError('truncated PNG chunk')
        length=struct.unpack('>I',raw[offset:offset+4])[0]
        kind=raw[offset+4:offset+8]
        data=raw[offset+8:offset+8+length]
        if len(data) != length or offset+length+12 > len(raw):
            raise ProtocolError('PNG chunk exceeds file')
        crc=struct.unpack('>I',raw[offset+8+length:offset+12+length])[0]
        if zlib.crc32(kind+data)&0xffffffff != crc:
            raise ProtocolError('PNG chunk CRC differs')
        chunks.append({'type':kind.decode('ascii'),'sha256':hashlib.sha256(data).hexdigest(),'bytes':length})
        if kind==b'IHDR':
            if ihdr is not None or len(chunks)!=1 or length!=13:
                raise ProtocolError('invalid PNG IHDR')
            ihdr=struct.unpack('>IIBBBBB',data)
            if ihdr[2] != 8 or ihdr[3] not in (2,6) or ihdr[4:] != (0,0,0):
                raise ProtocolError('unsupported PNG encoding')
        offset+=length+12
        if kind==b'IEND':
            ended=True
            if length or offset!=len(raw):
                raise ProtocolError('PNG trailing content')
            break
    if not ended or ihdr is None or not any(c['type']=='IDAT' for c in chunks):
        raise ProtocolError('PNG is incomplete')
    return {'format':'PNG RGB8' if ihdr[3]==2 else 'PNG RGBA8','chunks':chunks,
            'color_chunks':[c for c in chunks if c['type'] in ('sRGB','gAMA','cHRM','iCCP')]}


def control_cells(corpus, board):
    """Expand only the frozen declarative input, independent of either output."""
    if board not in ('train','holdout'):
        raise ProtocolError('unknown control board')
    cells=[]
    phase=corpus[board]['phase']
    for panel_index,panel in enumerate(corpus['panels']):
        foreground=[255,255,255] if panel_index==0 else [0,0,0]
        color_controls=corpus['glyph_color_controls']
        glyph_colors=dict(zip(color_controls['scalar_indices'],
                              (corpus['rgb_sentinels'][index] for index in
                               color_controls['panel_rgb_sentinel_indices'][panel_index]),strict=True))
        def add(name,kind,x,y,w,h,*,phase_offset=(0,0),ink_color=None,**fields):
            cells.append(dict(identity=f'p{panel_index}.{name}',kind=kind,
                rect=dict(x=panel['x']+x+phase+phase_offset[0],y=panel['y']+y+phase+phase_offset[1],width=w,height=h),
                background=panel['rgb'],foreground=foreground if ink_color is None else ink_color,alpha=1,**fields))
        for i,rgb in enumerate(corpus['rgb_sentinels']):
            add('rgb'+str(i),'fill',12+64*i,16,28,24,rgb=rgb)
        for i,gray in enumerate(corpus['gray_ramp']):
            add('gray'+str(i),'fill',12+34*i,62,22,24,rgb=[gray]*3)
        for i,alpha in enumerate(corpus['alpha']):
            # Distinct factor combinations include alpha-only, opacity-only and both.
            paint_opacity=(1, 1, 1, 1, .5)[i]
            add('alpha'+str(i),'alpha',12+64*i,106,28,24,rgb=corpus['alpha_rgb'],source_alpha=alpha,paint_opacity=paint_opacity)
        add('sourceover','sourceover',400,106,28,24,rgb=corpus['alpha_rgb'],source_alpha=.5,paint_opacity=1,second_rgb=[201,17,83],second_alpha=.5)
        add('alpha-both','alpha',336,106,28,24,rgb=corpus['alpha_rgb'],source_alpha=.5,paint_opacity=.5)
        add('border','border',12,156,40,24,radius=0,border=1)
        add('round4','round',90,156,40,24,radius=4,border=0)
        add('round6','round',168,156,40,24,radius=6,border=0)
        add('outline4','border',246,156,40,24,radius=4,border=1)
        add('clip','clip',324,156,40,24,radius=4,border=0,clip_width=24)
        add('round8','round',402,156,40,24,radius=8,border=0)
        add('outline8','border',480,156,40,24,radius=8,border=1)
        for i,(size,icon) in enumerate((s,n) for s in corpus['icon_sizes'] for n in corpus['icons']):
            add('icon'+str(i),'icon',12+(i%8)*64,220+(i//8)*44,size,size,content=icon,font_size=size,font_weight=400)
        index=0
        for size in corpus['font_sizes']:
            for weight in corpus['font_weights']:
                for scalar_index,char in enumerate(corpus[board]['text']):
                    add('glyph'+str(index),'text',12+(index%12)*44,340+(index//12)*40,30,32,
                        content=char,font_size=size,font_weight=weight,ink_color=glyph_colors.get(scalar_index))
                    index+=1
        add('shadow','shadow',48,760,40,24,radius=6,shadow=corpus['shadow'],
            occluding_fill=dict(rgb=panel['rgb'],alpha=1))
        add('shadow-half-fill','shadow',208,760,40,24,radius=6,shadow=corpus['shadow'],
            occluding_fill=dict(rgb=panel['rgb'],alpha=.5))
        add('shadow-no-fill','shadow',368,760,40,24,radius=6,shadow=corpus['shadow'],
            occluding_fill=dict(rgb=panel['rgb'],alpha=0))
        if board=='train':
            offsets=corpus[board]['phase_offsets']
            for i,position in enumerate(offsets):
                add('phase-clip'+str(i),'clip',12+128*i,191,32+4*i,22,
                    phase_offset=position,radius=3+i,border=0,clip_width=20+i)
            for i,(size,icon) in enumerate(zip(corpus['icon_sizes'],
                    ('LoadingOutlined','CheckOutlined','DownOutlined','CloseCircleFilled'),strict=True)):
                add('phase-icon'+str(i),'icon',12+64*i,810,size,size,
                    phase_offset=(.5,.5),content=icon,font_size=size,font_weight=400)
            add('phase-sourceover','sourceover',470,108,29,25,phase_offset=(.5,.5),
                rgb=[24,112,218],source_alpha=.5,paint_opacity=1,second_rgb=[209,42,105],second_alpha=.5)
            for i,fill in enumerate((.5,0)):
                add('phase-shadow'+str(i),'shadow',345+124*i,820,31+8*i,18+2*i,phase_offset=offsets[i+1],
                    radius=7-i,shadow=corpus['shadow'],occluding_fill=dict(rgb=panel['rgb'],alpha=fill))
            add('phase-shadow-wide','shadow',245,820,38,22,phase_offset=offsets[1],
                radius=4,shadow=corpus['shadow'],occluding_fill=dict(rgb=panel['rgb'],alpha=.5))
            for size in corpus['font_sizes']:
                for weight in corpus['font_weights']:
                    for char in corpus[board]['phase_text']:
                        offset=offsets[index%len(offsets)]
                        add('glyph'+str(index),'text',12+(index%12)*44,340+(index//12)*40,30,32,
                            phase_offset=offset,content=char,font_size=size,font_weight=weight)
                        index+=1
    return validate_control_count(cells)


def verify_native_control_geometry(cell,row,commands):
    """Actual factory geometry and final draw membership, independent of pixels."""
    source=row['source'];r=cell['rect']
    def membership(part,key='primitive_index',kind='quad'):
        index=part.get(key)
        matches=[i for i,c in enumerate(commands) if c['kind']==kind and type(index) is int and
                 c['first_instance']<=index<c['first_instance']+c['instance_count']]
        if len(matches)!=1 or part.get(key+'_commands')!=matches:raise ProtocolError('actual control command membership differs')
        translation=part.get('second_translation' if key=='second_primitive_index' else 'translation')
        if translation!=[0,0]:raise ProtocolError('actual control translation differs')
        if kind=='quad' and part.get('clip_kind')!='viewport':raise ProtocolError('actual control clip kind unavailable')
        return matches[0],index
    if cell['kind']=='border':
        if cell['radius']==0 and 'quad_parts' in source:
            expected=[dict(x=r['x'],y=r['y'],width=r['width'],height=1),
                dict(x=r['x'],y=r['y']+r['height']-1,width=r['width'],height=1),
                dict(x=r['x'],y=r['y']+1,width=1,height=r['height']-2),
                dict(x=r['x']+r['width']-1,y=r['y']+1,width=1,height=r['height']-2)]
            parts=source.get('quad_parts',[])
            if len(parts)!=4 or any(p.get('edge')!=i or p.get('rect')!=shape for i,(p,shape) in enumerate(zip(parts,expected))):
                raise ProtocolError('actual square border four nonoverlapping quads differ')
            for part in parts:
                membership(part)
                if part.get('foreground')!=cell['foreground'] or part.get('source_alpha')!=1 or part.get('paint_opacity')!=1:
                    raise ProtocolError('actual square border material differs')
        else:
            shape={**r,'x':r['x']+1,'y':r['y']+1,'width':r['width']-2,'height':r['height']-2}
            if (source.get('actual_shape')!=shape or source.get('actual_shape_radius')!=max(0,cell['radius']-1) or
                    source.get('outline_width')!=1 or source.get('outline_offset')!=0):
                raise ProtocolError('actual inset outline/canonical border mapping differs')
            membership(source,'packed_index','rounded_effect')
    if cell['kind']=='shadow':
        shadow=membership(source,'packed_index','rounded_effect')
        expected_inset = 1 if cell['occluding_fill']['alpha'] == 1 else 0
        if (source.get('caster_knockout') is not True or source.get('caster_inset') != expected_inset or
                source.get('caster_filter') != 1):
            raise ProtocolError('actual box shadow caster knockout differs from its fill')
        if cell.get('omit_caster_fill'):
            if 'occluding_fill' in source:
                raise ProtocolError('deferred shadow drew its caster too early')
        else:
            fill=membership(source.get('occluding_fill',{}))
            if shadow[0]>=fill[0]:raise ProtocolError('actual shadow must precede its occluding fill')
    if cell['kind']=='sourceover':
        if membership(source)>=membership(source,'second_primitive_index'):
            raise ProtocolError('actual source-over primitive order differs')


def mutated_cells(corpus,board,fault):
    from copy import deepcopy
    cells=deepcopy(control_cells(corpus,board))
    for cell in cells:
        if fault=='translate-all' or fault=='translate-child' and cell['identity']=='p1.border':
            cell['rect']['x']+=1
        if fault=='translate-shape' and cell['identity']=='p1.border' or fault=='translate-glyph' and cell['identity']=='p1.glyph0':
            cell['rect']['x']+=1
        if fault=='flat-color' and cell['identity']=='p1.rgb6':
            cell['rgb']=[90,83,201]
        if fault=='swap-rb' and cell['kind']=='fill':
            cell['rgb']=cell['rgb'][::-1]
        if fault=='linearize-input' and cell['kind']=='fill':
            from .color_metrics import srgb_to_linear
            cell['rgb']=[round(v*255) for v in srgb_to_linear([v/255 for v in cell['rgb']])]
        if fault=='alpha-squared' and cell['kind']=='alpha':
            cell['source_alpha']**=2
        if fault=='opacity-squared' and cell['kind']=='alpha':
            cell['paint_opacity']**=2
        if fault=='glyph-color' and cell['kind']=='text':
            cell['foreground']=[255,0,0]
        if fault=='glyph-size' and cell['kind']=='text':
            cell['font_size']+=1
        if fault=='font-weight' and cell['kind']=='text' and cell['font_weight']==600:
            cell['font_weight']=400
        if fault=='font-face' and cell['kind']=='text':
            cell['replace_font']=True
        if fault=='delete-border' and cell['identity']=='p1.border':
            cell['omit_right_edge']=True
        if fault=='delete-icon' and cell['identity']=='p1.icon0':
            cell['omit_draw']=True
        if fault=='delete-glyphs' and cell['kind']=='text':
            cell['omit_draw']=True
        if fault=='delete-one-glyph' and cell['identity']=='p1.glyph0':
            cell['omit_draw']=True
        if fault=='clip-glyph' and cell['kind']=='text':
            cell['clip_glyph_right_px']=1
        if cell['identity']=='p1.shadow':
            if fault=='shadow-offset':cell['shadow']['offset'][0]+=1
            if fault=='shadow-blur':cell['shadow']['blur']+=2
            if fault=='shadow-spread':cell['shadow']['spread']+=1
            if fault=='shadow-drop':cell['shadow']['alpha']=0
            if fault=='shadow-order':cell['reverse_shadow_order']=True
        if fault=='wrong-icon' and cell['identity']=='p1.icon0':
            cell['render_icon']='DownOutlined'
        if fault=='overlap-order' and cell['kind']=='sourceover':
            cell['reverse_layers']=True
    return cells


def software_box_source_over(background, colors, alphas, coverage):
    """Known opaque RGBA8 box path, with separately quantized source-over draws."""
    dest=tuple(background)
    mask=math.floor(255*coverage+.5)+1
    for color,opacity in zip(colors,alphas):
        alpha=math.floor(255*opacity+.5)
        source=tuple(((channel*alpha+127)//255)*mask//256 for channel in color)
        alpha=alpha*mask//256
        dest=tuple(min(255,src+d*(256-alpha)//256) for src,d in zip(source,dest))
    return dest


def physical_box_coverage(rect,x,y,dpr):
    """Independent area of the declared square fill in one physical pixel."""
    width=max(0,min(x+.5,(rect['x']+rect['width'])*dpr)-max(x-.5,rect['x']*dpr))
    height=max(0,min(y+.5,(rect['y']+rect['height'])*dpr)-max(y-.5,rect['y']*dpr))
    return width*height


def weak_fill_pixel_matches(pixel,foreground,background,coverage,*,software):
    if software:
        return tuple(pixel)==software_box_source_over(background,(foreground,),(1,),coverage)
    # The native normalized GPU blend admits either neighboring byte at an
    # exact half-code tie. Integer interior and guard values remain exact.
    return all(abs(p-(b+(f-b)*coverage))<=.5+1e-8
               for p,f,b in zip(pixel,foreground,background,strict=True))


def hard_clip_matches_device_grid(declared, actual, dpr):
    keys = {'x', 'y', 'width', 'height'}
    if not isinstance(actual, dict) or set(actual) != keys or any(
            type(value) not in (int, float) or not math.isfinite(value) for value in actual.values()):
        return False
    if actual['width'] < 0 or actual['height'] < 0:
        return False
    def edges(box):
        x, y = box['x'], box['y']
        return x, y, x + box['width'], y + box['height']
    # Integer i is admitted iff left <= i + .5 < right. CSSOM serializes
    # control polygon coordinates as decimals, so allow its subpixel precision.
    return all(abs(observed*dpr - math.ceil(logical*dpr-.5)) <= 1/64
               for logical, observed in zip(edges(declared), edges(actual), strict=True))


def measure_controls(corpus,trial,observations,images,priors,*,details=None,witnesses=None,
                     icon_masks=None,pixel_results=None):
    """Recompute from full raw planes and observed control geometry/material/font.

    Every control is checked on its own before entering the positive partition.
    Whole-board background/guard remains a hard independent prior.
    """
    cells=control_cells(corpus,trial['board'])
    values={}
    failures=set()
    if details is not None:
        details['metrics']={}
        details['first_hard_failures']={}
    location={}

    def fail(name,**witness):
        if details is not None and name not in failures:
            details['first_hard_failures'][name]={**location,**witness}
        failures.add(name)

    def collect(name,value,*,pixel=None):
        if value is None or not math.isfinite(value):
            fail(name)
        elif name not in values or value>values[name]:
            values[name]=value
            if details is not None:
                measurement=dict(location,value=value,hard_cap=CAPS[name])
                if pixel is not None:
                    measurement['physical_pixel']=pixel
                details['metrics'][name]=measurement
    dpr=observations[0]['capture']['dpr']
    browser=observations[1].get('provenance',{}).get('browser',{})
    features=browser.get('actual_gpu',{}).get('feature_status',{})
    locked_software_box=(browser.get('version')=='141.0.7390.37' and browser.get('headless') is True and
                         features.get('rasterization')==features.get('gpu_compositing')=='disabled_software')
    for record in observations:
        if [c['identity'] for c in record['controls']] != [c['identity'] for c in cells]:
            raise RunError(4,'protocol','control stream is missing/reordered actual controls')
    for index,cell in enumerate(cells):
        location={'control':cell['identity'],'logical_rect':cell['rect']}
        actual=[record['controls'][index] for record in observations]
        text_origins=[None,None]
        text_outlines=[None,None]
        text_witnesses=[None,None]
        for side,row in enumerate(actual):
            required(row,('identity','rect','kind','source'),'actual control')
            if row['kind'] != cell['kind']:
                fail('source.material',side=('native','web')[side],observed_kind=row['kind'])
            source=row['source']
            if side==0:
                try:verify_native_control_geometry(cell,row,observations[side].get('submitted_commands',[]))
                except ProtocolError:fail('source.geometry-order-membership')
            expected_foreground=cell['shadow']['rgb'] if cell['kind']=='shadow' else cell.get('rgb',cell['foreground'])
            expected_source_alpha=cell['shadow']['alpha'] if cell['kind']=='shadow' else cell.get('source_alpha',1)
            expected_opacity=cell.get('paint_opacity',1)
            expected_alpha=expected_source_alpha*expected_opacity
            if (source.get('foreground') != expected_foreground or type(source.get('alpha')) not in (int,float) or
                    abs(source['alpha']-expected_alpha)>1e-6):
                fail('source.material')
            if (abs(source.get('source_alpha',-1)-expected_source_alpha)>1e-6 or
                    abs(source.get('paint_opacity',-1)-expected_opacity)>1e-6):
                fail('source.alpha-opacity-factors')
            if side==0:
                encoded=source.get('encoded_rgba');opacity=source.get('opacity')
                if (not isinstance(encoded,list) or len(encoded)!=4 or type(opacity) not in (int,float) or
                        any(type(v) not in (int,float) or not 0<=v<=1 for v in encoded) or not 0<=opacity<=1 or
                        any(abs(v-rgb/255)>1e-6 for v,rgb in zip(encoded[:3],expected_foreground)) or
                        abs(encoded[3]*opacity-expected_alpha)>1e-6):
                    fail('source.actual-retained-material')
            if 'radius' in cell and source.get('radius')!=cell['radius']:
                fail('source.material')
            if cell['kind']=='sourceover' and (source.get('second_foreground')!=cell['second_rgb'] or source.get('second_alpha')!=cell['second_alpha']):
                fail('source.material')
            if cell['kind']=='shadow' and (source.get('offset')!=cell['shadow']['offset'] or
                    source.get('blur')!=cell['shadow']['blur'] or source.get('spread')!=cell['shadow']['spread']):
                fail('source.material')
            if cell['kind']=='shadow':
                fill=source.get('occluding_fill',{})
                if (fill.get('foreground')!=cell['occluding_fill']['rgb'] or
                        abs(fill.get('source_alpha',-1)-cell['occluding_fill']['alpha'])>1e-6 or
                        fill.get('paint_opacity')!=1):fail('source.shadow-occlusion')
            if cell['kind']=='border' and source.get('border_width',source.get('outline_width'))!=cell['border']:
                fail('source.material')
            if cell['kind']=='clip':
                declared = {**cell['rect'],'width':cell['clip_width']}
                actual_clip = source.get('clip_rect')
                if side == 0:
                    clip_matches = actual_clip == declared
                else:
                    clip_matches = hard_clip_matches_device_grid(declared, actual_clip, dpr)
                if not clip_matches:
                    fail('source.clip')
            collect('geometry.logical_px',max(abs(row['rect'][k]-cell['rect'][k]) for k in cell['rect']))
            if cell['kind'] in ('text','icon'):
                source=row['source']
                if cell['kind']=='text' and source.get('content') != cell['content'] or source.get('font_size') != cell['font_size']:
                    fail('font.identity')
                if source.get('font_weight') != cell['font_weight']:
                    fail('font.identity')
                if cell['kind']=='icon':
                    from .formal_icon_source import verify_web_icon,verify_native_icon
                    try:
                        if side:
                            position=tuple(cell['rect'][axis] for axis in ('x','y'))
                            verify_web_icon(cell['content'],source.get('svg',{}),
                                            calibration_offset=tuple(value-math.floor(value) for value in position))
                        else:verify_native_icon(cell['content'],source.get('icon_layers'),observations[side].get('submitted_commands'))
                    except ProtocolError:fail('source.formal-icon')
                if cell['kind']=='text':
                    from .pilots import FONTS
                    primary=next(f['sha256'] for f in FONTS if f['identity']=='noto-sans' and
                                 f['weight']==cell['font_weight'])
                    allowed=[f['sha256'] for f in FONTS if f['weight']==cell['font_weight'] and
                             f['identity']==('noto-sans' if ord(cell['content'])<128 else 'noto-sans-cjk-sc')]
                    if source.get('actual_font_sha256') not in allowed:
                        fail('font.identity')
                    prior=priors.get(source.get('actual_font_sha256','')+':'+cell['content'])
                    if prior is None:
                        fail('font.identity')
                    else:
                        advance=prior['advance']*cell['font_size']/prior['units']
                        collect('text.geometry_logical_px',abs(source.get('advance',-1)-advance))
                        if side==0 and source.get('glyph_id')!=prior['glyph_id']:
                            fail('font.cmap')
                    if source.get('primary_font_sha256')!=primary or primary+':line' not in priors:
                        fail('font.primary-line-face')
                    else:
                        try:
                            text_origins[side]=control_text_origin(source,cell['rect'],priors[primary+':line'],
                                                                  cell['font_size'],dpr,native=side==0)
                            if (witnesses is not None and source.get('actual_font_sha256') in allowed and
                                    source.get('content') == cell['content'] and source.get('font_size') == cell['font_size']):
                                from .glyph_witness import place
                                text_witnesses[side] = place(witnesses, source, cell['font_size'], text_origins[side], dpr)
                            elif prior is not None:
                                scale=cell['font_size']/prior['units']
                                text_outlines[side]=(prior,text_origins[side],scale,1/(scale*dpr))
                        except ProtocolError:
                            fail('font.independent-line-placement')
                if not source.get('ink_boxes'):
                    fail('presence.glyph' if cell['kind']=='text' else 'presence.icon')
                if cell['kind']=='text':
                    if type(source.get('advance')) not in (int,float):
                        fail('font.identity')
                    elif side:
                        collect('text.geometry_logical_px',abs(source['advance']-actual[0]['source']['advance']))
        if all(origin is not None for origin in text_origins):
            for native,reference in zip(actual[0]['source']['layout_origin'],actual[1]['source']['layout_origin']):
                collect('text.geometry_logical_px',abs(native-reference))
        icon_outlines=None
        placed_icons=None
        if cell['kind']=='icon':
            from .formal_icon_source import resource
            entry,_,manifest,_=resource(cell['content'])
            icon_priors=[priors.get(manifest['outline_container_sha256']+':'+chr(layer['codepoint']))
                         for layer in entry['layers']]
            try:
                outlines=control_icon_outlines(cell,actual,icon_priors,dpr)
                if icon_masks is None:
                    icon_outlines=outlines
                else:
                    from .glyph_witness import place_icon
                    placed_icons=place_icon(icon_masks,cell,dpr)
            except ProtocolError:
                fail('icon.independent-placement')
        r=cell['rect']
        guard=20 if cell['kind']=='shadow' else 2
        box=(math.floor(r['x']*dpr)-guard,math.floor(r['y']*dpr)-guard,
             math.ceil((r['x']+r['width'])*dpr)+guard,math.ceil((r['y']+r['height'])*dpr)+guard)
        crops=[crop_rgba(data,size,box) for data,size in images]
        # Only the deterministic crop math is shared. Each trial still
        # verifies its own control sources, command membership and canvas.
        # The witnesses and priors are fixed within one evaluate_trials call.
        key = None
        if pixel_results is not None:
            key = (dpr, box, locked_software_box, request_bytes(cell), request_bytes(actual),
                   *(hashlib.sha256(crop).digest() for crop in crops))
        pixel_result = None if key is None else pixel_results.get(key)
        if pixel_result is None:
            pixel_result = _measure_control_pixels(cell, actual, crops, box, dpr, locked_software_box,
                                                  text_outlines, text_witnesses, icon_outlines, placed_icons)
            if key is not None:
                pixel_results[key] = pixel_result
        pixel_values,pixel_failures=pixel_result
        for name,(value,pixel) in pixel_values.items():
            collect(name,value,pixel=pixel)
        for name,witness in pixel_failures.items():
            fail(name,**witness)
    for index,declared_alpha in enumerate(corpus['alpha']):
        pair=[next(c for c in cells if c['identity']==f'p{panel}.alpha{index}') for panel in (0,1)]
        location={'controls':[cell['identity'] for cell in pair]}
        for raw,size in images:
            observed=[]
            for cell in pair:
                r=cell['rect'];x,y=int((r['x']+r['width']/2)*dpr),int((r['y']+r['height']/2)*dpr)
                start=(y*size[0]+x)*4
                observed.append([v/255 for v in raw[start:start+3]])
            try:
                solved=dual_background(*observed,(0,0,0),(1,1,1),tolerance=1/255)
                effective_alpha=pair[0]['source_alpha']*pair[0]['paint_opacity']
                if abs(solved['alpha']-effective_alpha)>2/255:
                    fail('alpha.independent-unmix')
                if declared_alpha and solved['foreground'] is not None and any(abs(a-b/255)>2/(255*declared_alpha) for a,b in zip(solved['foreground'],corpus['alpha_rgb'])):
                    fail('color.independent-unmix')
            except ProtocolError:
                fail('alpha.independent-unmix')
    canvas_values,canvas_failures=canvas_guard(corpus,trial,observations,images)
    location={'scope':'canvas'}
    for name,value in canvas_values.items():collect(name,value)
    for name in sorted(canvas_failures):
        fail(name)
    return values,sorted(failures)


def _measure_control_pixels(cell,actual,crops,box,dpr,locked_software_box,
                            text_outlines,text_witnesses,icon_outlines,placed_icons):
    values={}
    failures={}

    def fail(name,**witness):
        failures.setdefault(name,witness)

    def collect(name,value,*,pixel=None):
        if value is None or not math.isfinite(value):
            fail(name)
        elif name not in values or value>values[name][0]:
            values[name]=(value,pixel)
    r=cell['rect']
    width,height=box[2]-box[0],box[3]-box[1]
    background=cell['background']
    foreground=cell.get('rgb',cell['foreground'])
    alpha=cell.get('source_alpha',1)*cell.get('paint_opacity',1)
    overlap_basis=None
    if cell['kind']=='sourceover':
        second=cell['second_alpha']
        overlap_colors=(foreground,cell['second_rgb'])
        overlap_alphas=(alpha,second)
        overlap_basis=visible_basis([v/255 for v in background],[[v/255 for v in color] for color in overlap_colors])
        if overlap_basis['mode']!='visible-contribution':
            raise ProtocolError('source-over controls require two identifiable colors')
        combined=second+(1-second)*alpha
        if combined<=0:
            raise ProtocolError('source-over controls require visible alpha')
        foreground=[(second*b+(1-second)*alpha*a)/combined for a,b in zip(foreground,cell['second_rgb'])]
        alpha=combined

        @lru_cache(maxsize=1024)
        def overlap_sample(rgb):
            return solve_visible_contributions([v/255 for v in rgb],overlap_basis,alphas=overlap_alphas)

    if cell['kind']=='shadow':
        foreground=cell['shadow']['rgb']
        alpha=cell['shadow']['alpha']
        if foreground==background:
            # Black-on-black is visually unidentifiable; still validate source/order.
            if any(list(data[p:p+3])!=background for data in crops for p in range(0,len(data),4)):
                fail('shadow.unidentifiable-flat-output')
            return values,failures
        shadow_color=tuple(v/255 for v in foreground)
        backing_color=tuple(v/255 for v in background)
        basis=visible_basis(backing_color,[shadow_color])

        @lru_cache(maxsize=1024)
        def shadow_sample(rgb8):
            rgb=tuple(v/255 for v in rgb8)
            result=solve_visible_contributions(rgb,basis,alphas=[alpha])
            return rgb,result['valid'],min(1,max(0,result['contributions'][0]))

        planes=[[],[]]
        for pixel in range(width*height):
            x,y=box[0]+pixel%width,box[1]+pixel//width
            lx,ly=(x+.5)/dpr,(y+.5)/dpr
            distance=rounded_distance(lx,ly,r,cell['radius'])*dpr
            # The border box clips the shadow before the fill composites.
            predicted=None
            if distance < -1:
                predicted=backing_color
            elif distance > 1:
                gaussian=gaussian_rounded_shadow(lx,ly,r,cell['shadow'],cell['radius'])
                predicted=source_over(shadow_color,backing_color,alpha*gaussian)
            for side,data in enumerate(crops):
                rgb,valid,contribution=shadow_sample(data[pixel*4:pixel*4+3])
                if not valid:
                    fail('shadow.output-material',side=('native','web')[side],physical_pixel=[x,y])
                planes[side].append(contribution)
                if predicted is not None and max(abs(a-b) for a,b in zip(rgb,predicted))>2/255:
                    fail('shadow.independent-gaussian-profile',side=('native','web')[side],physical_pixel=[x,y])
        shifted={**r,'x':r['x']+cell['shadow']['offset'][0],'y':r['y']+cell['shadow']['offset'][1]}
        tails=tuple(i for i in range(width*height) if rounded_distance(
            (box[0]+i%width+.5)/dpr,(box[1]+i//width+.5)/dpr,shifted,cell['radius'])>cell['shadow']['blur'])
        measured=shadow_profile_metrics(planes[1],planes[0],(width,height),tail_indices=tails)
        if not measured['required_ink_present']:fail('presence.shadow')
        for key in ('coverage_mass_relative_error','projection_relative_error','profile_max_error','tail_max_error'):
            collect('shadow.'+key,measured[key])
        return values,failures
    is_text=cell['kind'] in ('text','icon')
    if is_text:
        # Semantic ink boxes restrict presence; an enclosing control border
        # cannot stand in for a missing glyph in the interior.
        core_boxes=[]
        for row in actual:
            core_boxes.extend(row['source'].get('ink_boxes',[]))
        if not core_boxes:
            return values,failures
    # If even one code exceeds the complete 2x2 coverage budget, compare
    # the actual bytes to each independently known opaque box raster path.
    # The matching high-contrast controls still enforce the coverage caps.
    contrast=max(abs(f-b) for f,b in zip(foreground,background,strict=True))
    weak_fill=(locked_software_box and cell['kind']=='fill' and alpha==1 and
               0<4*contrast*CAPS['pixels.coverage_local_relative_error']<1)
    front_color=tuple(v/255 for v in foreground)
    backing_color=tuple(v/255 for v in background)
    backing_rgb=bytes(background)
    flat_rgb=bytes(round(v*255) for v in source_over(front_color,backing_color,alpha))
    color_difference=lru_cache(maxsize=1024)(rgb8_delta_e00)

    # The material is fixed for this control. Position, side and masks are
    # still checked per pixel, including on a repeated invalid RGB sample.
    @lru_cache(maxsize=1024)
    def measured_coverage(rgb):
        try:
            k=unmix_coverage([v/255 for v in rgb],front_color,backing_color,alpha,byte_error=1/255)['coverage']
        except ProtocolError:
            return None
        # Bound the mathematical integration value only after validation.
        return min(1,max(0,k))

    planes=[[],[]]
    for pixel in range(width*height):
        x,y=box[0]+pixel%width+.5,box[1]+pixel//width+.5
        lx,ly=x/dpr,y/dpr
        observed=[data[pixel*4:pixel*4+3] for data in crops]
        if weak_fill:
            area=physical_box_coverage(r,x,y,dpr)
            for side,rgb in enumerate(observed):
                if not weak_fill_pixel_matches(rgb,foreground,background,area,software=side==1):
                    fail('color.independent-weak-contrast-fill',side=('native','web')[side],
                         physical_pixel=[int(x),int(y)])
            continue
        if not is_text:
            distance=rounded_distance(lx,ly,r,cell.get('radius',0))*dpr
            if cell['kind']=='clip':distance=max(distance,(lx-r['x']-cell['clip_width'])*dpr)
            border=cell.get('border',0)*dpr
            distance=max(distance,-distance-border) if border else distance
            if abs(distance)>1:
                expected_rgb=backing_rgb if distance>1 else flat_rgb
                for side,rgb in enumerate(observed):
                    if color_difference(rgb,expected_rgb)>1:
                        fail('geometry.independent-shape-or-guard',side=('native','web')[side],
                             physical_pixel=[int(x),int(y)])
        if cell['kind'] in ('fill','alpha','sourceover') and distance<=-1:
            # Keep transport zero only on integer-phase opaque flat sentinels.
            # Per-side correctness is independent of paired agreement.
            collect('color.flat_delta_e00',color_difference(*observed))
            if alpha==1 and cell['kind']=='fill' and cell['identity'].split('.')[1].startswith('rgb'):
                collect('transport.max_channel_residual',max(abs(a-b) for a,b in zip(*observed)))
            for rgb in observed:
                if color_difference(rgb,flat_rgb)>1:
                    fail('color.independent-source-over')
        if overlap_basis is not None:
            vectors=[]
            for side,rgb in enumerate(observed):
                solved=overlap_sample(rgb)
                if not solved['valid']:
                    matches=False
                    if side==1 and locked_software_box:
                        matches=tuple(rgb)==software_box_source_over(background,overlap_colors,overlap_alphas,
                                                                     physical_box_coverage(r,x,y,dpr))
                    if not matches:
                        fail('overlap.output-material',side=('native','web')[side],physical_pixel=[int(x),int(y)])
                weights=solved['contributions']
                vectors.append(weights)
                # The sum is total visible alpha of two draws. A single
                # fixed foreground would imply the wrong edge layer ratio.
                planes[side].append(min(1,max(0,sum(weights)/alpha)))
            collect('overlap.contribution_max_error',max(abs(a-b) for a,b in zip(*vectors)))
            continue
        if foreground==background or alpha==0:
            if any(rgb!=backing_rgb for rgb in observed):fail('guard.unidentifiable-flat-output')
            continue
        for side,rgb in enumerate(observed):
            k=measured_coverage(rgb)
            if k is None:
                fail('material.unmix')
                k=0
            planes[side].append(k)
        ink_core=0
        if cell['kind']=='text':
            for side,outline in enumerate(text_outlines):
                if text_witnesses[side] is not None:
                    witness, ox, oy = text_witnesses[side]
                    byte = witness.at(int(x)-ox, int(y)-oy)
                    ink = True if byte == 255 else False if byte == 0 else None
                elif outline is not None:
                    prior,origin,scale,tolerance=outline
                    px,py=(lx-origin[0])/scale,(origin[1]-ly)/scale
                    ink=outline_witness(prior,px,py,tolerance)
                else:
                    continue
                ink_core+=ink is True
                k=planes[side][-1]
                if ink is True and k<.98 or ink is False and k>1/255:
                    fail('font.independent-outline',side=('native','web')[side],physical_pixel=[int(x),int(y)],
                         expected='ink' if ink else 'clear',observed_rgb=list(observed[side]))
        if placed_icons is not None:
            from .glyph_witness import icon_ink_at
            ink=icon_ink_at(placed_icons,int(x),int(y))
            ink_core+=2*(ink is True)
            for side,k in enumerate((planes[0][-1],planes[1][-1])):
                if ink is True and k<.98 or ink is False and k>1/255:
                    fail('icon.independent-outline',side=('native','web')[side],physical_pixel=[int(x),int(y)],
                         expected='ink' if ink else 'clear',observed_rgb=list(observed[side]))
        elif icon_outlines is not None:
            for side,outlines in enumerate(icon_outlines):
                icon_witnesses=[outline_witness(prior,(lx-origin[0])/scale,(origin[1]-ly)/scale,1/(scale*dpr))
                                for prior,origin,scale in outlines]
                ink_core+=any(witness is True for witness in icon_witnesses)
                if None not in icon_witnesses:
                    k=planes[side][-1]
                    if any(icon_witnesses) and k<.98 or not any(icon_witnesses) and k>1/255:
                        fail('icon.independent-outline',side=('native','web')[side],physical_pixel=[int(x),int(y)],
                             expected='ink' if any(icon_witnesses) else 'clear',observed_rgb=list(observed[side]))
        # Both outlines must prove solid ink before a pixel enters the
        # interior color gate. Edge pixels still participate in coverage.
        if ink_core==2:
            collect('color.text_interior_delta_e00',color_difference(*observed),pixel=[int(x),int(y)])
    if planes[0]:
        # Support was checked against the independent geometry above.
        # A square corner may legitimately touch four partially covered pixels.
        contrast_rgb8=(not is_text and alpha==1 and
                       {tuple(foreground),tuple(background)}=={(0,0,0),(255,255,255)})
        measured=coverage_metrics(planes[1],planes[0],(width,height),full_contrast_rgb8=contrast_rgb8,
                                  thin_ink=cell['kind']=='icon')
        prefix='text' if cell['kind']=='text' else 'pixels'
        if not measured['required_ink_present']:
            fail('presence.glyph' if cell['kind']=='text' else 'presence.icon' if cell['kind']=='icon' else 'presence.shape')
        for key in ('coverage_mass_relative_error','contour_distance_px'):
            collect(prefix+'.'+key,measured[key])
        key='projection_relative_error' if cell['kind']=='text' else 'coverage_local_relative_error'
        collect(prefix+'.'+key,measured[key])
    return values,failures


def canvas_guard(corpus,trial,observations,images):
    """Classify every remaining board pixel, including the retained glyph frames.

    Control rectangles are processed in measure_controls; this routine owns all
    other pixels. These are strata, never exclusion masks or learned crops.
    """
    cells=control_cells(corpus,trial['board']);dpr=observations[0]['capture']['dpr'];size=images[0][1]
    if any(s!=size for _,s in images) or size!=(round(1280*dpr),round(900*dpr)):
        raise RunError(4,'protocol','control board viewport is incomplete or was enlarged')
    rows={};frames={};by_y={}
    for cell in cells:
        r=cell['rect'];guard=20 if cell['kind']=='shadow' else 2
        l,t,rr,b=(math.floor(r['x']*dpr)-guard,math.floor(r['y']*dpr)-guard,
                  math.ceil((r['x']+r['width'])*dpr)+guard,math.ceil((r['y']+r['height'])*dpr)+guard)
        for y in range(max(0,t),min(size[1],b)):rows.setdefault(y,[]).append((l,rr))
        if cell['kind']=='text':
            frame=dict(x=r['x']-4,y=r['y']-4,width=r['width']+8,height=r['height']+8)
            box=(math.floor(frame['x']*dpr)-1,math.floor(frame['y']*dpr)-1,
                 math.ceil((frame['x']+frame['width'])*dpr)+1,math.ceil((frame['y']+frame['height'])*dpr)+1)
            w,h=box[2]-box[0],box[3]-box[1]
            record=dict(rect=frame,box=box,size=(w,h),planes=([0.]*(w*h),[0.]*(w*h)),cell=cell)
            frames[cell['identity']]=record
            for y in range(max(0,box[1]),min(size[1],box[3])):by_y.setdefault(y,[]).append(record)
    failures=set();values={};classified=0
    clear_colors=[]
    for record in observations:
        clear=record['capture']['clear_rgba']
        if len(clear)!=4 or clear[3]!=1:
            raise RunError(3,'calibration','actual opaque control clear unavailable')
        clear_colors.append(bytes(round(v*255) for v in clear))
    def clipped_edge(value):
        return max(0,min(size[0],value))
    def first_pixel_at_or_after(logical):
        offset=math.ceil(logical*dpr-.5)
        if (offset-.5)/dpr>=logical:
            return offset-1
        if (offset+.5)/dpr<logical:
            return offset+1
        return offset
    for y in range(size[1]):
        ly=(y+.5)/dpr
        controls=rows.get(y,[])
        possible_frames=by_y.get(y,[])
        panels=[]
        for panel in corpus['panels']:
            if panel['y']<=ly<panel['y']+panel['height']:
                left=first_pixel_at_or_after(panel['x'])
                right=first_pixel_at_or_after(panel['x']+panel['width'])
                panels.append((left,right,bytes(panel['rgb']+[255])))
        # Every span has constant potential ownership. For the clear spans,
        # compare every original byte with one bulk equality check.
        edges={0,size[0]}
        for left,right in (*controls,*((f['box'][0],f['box'][2]) for f in possible_frames),
                           *((left,right) for left,right,_ in panels)):
            edges.update((clipped_edge(left),clipped_edge(right)))
        ordered=sorted(edges)
        for left,right in zip(ordered,ordered[1:]):
            classified+=right-left
            if any(l<=left<r for l,r in controls):
                continue  # Already classified by the control stratum.
            panel_color=next((color for l,r,color in panels if l<=left<r),None)
            expected=(panel_color,)*len(images) if panel_color else clear_colors
            candidates=[frame for frame in possible_frames if frame['box'][0]<=left<frame['box'][2]]
            start,end=(y*size[0]+left)*4,(y*size[0]+right)*4
            if not candidates:
                if any(raw[start:end]!=color*(right-left) for (raw,_),color in zip(images,expected,strict=True)):
                    failures.add('guard.complete-canvas')
                continue
            for x in range(left,right):
                for frame in candidates:
                    distance=rounded_distance((x+.5)/dpr,ly,frame['rect'],0)
                    if max(distance,-distance-1)*dpr<=1:
                        break
                else:
                    frame=None
                offset=(y*size[0]+x)*4
                for side,(raw,_) in enumerate(images):
                    if frame is None:
                        if raw[offset:offset+4]!=expected[side]:
                            failures.add('guard.complete-canvas')
                        continue
                    pixel=raw[offset:offset+3]
                    background=frame['cell']['background']
                    if len(pixel)!=3 or pixel[0]!=pixel[1] or pixel[0]!=pixel[2]:
                        failures.add('guard.frame-material')
                        k=0
                    else:
                        k=(pixel[0] if background[0]==0 else 255-pixel[0])/255
                    box=frame['box']
                    index=(y-box[1])*frame['size'][0]+x-box[0]
                    frame['planes'][side][index]=k
    if classified!=size[0]*size[1]:raise ProtocolError('control canvas classification is incomplete')
    for frame in frames.values():
        native,reference=frame['planes']
        result=coverage_metrics(reference,native,frame['size'],full_contrast_rgb8=True)
        if not result['required_ink_present']:failures.add('guard.required-frame')
        for key in ('coverage_mass_relative_error','contour_distance_px','coverage_local_relative_error'):
            if result[key] is None:failures.add('guard.frame-contour')
            else:values['pixels.'+key]=max(values.get('pixels.'+key,0),result[key])
    return values,failures


def observed_origin(value):
    if not isinstance(value,list) or len(value)!=2 or any(type(v) not in (int,float) or not math.isfinite(v) for v in value):
        raise ProtocolError('control has no measured raster or layout origin')
    return value


def control_text_origin(source,rect,line,size,dpr,*,native):
    layout=observed_origin(source.get('layout_origin'))
    ascent=line['ascent']*size/line['units']
    descent=-line['descent']*size/line['units']
    leading=(32-ascent-descent)/2
    baseline=rect['y']+ascent+leading
    if native and leading>0:
        integer_ascent=math.floor(ascent+.5)
        integer_descent=math.floor(descent+.5)
        baseline=rect['y']+integer_ascent+math.floor((32-integer_ascent-integer_descent)/2)
    # CSS can round the primary strut before placing the line. Record the real
    # DOM baseline and report any difference in the separate geometry metric.
    if abs(layout[0]-rect['x'])>1/64 or abs(layout[1]-baseline)>(1/64 if native else 1):
        raise ProtocolError('control text origin escapes the declared primary strut')
    if not native:
        return layout
    raster=observed_origin(source.get('raster_origin'))
    snaps_x = source.get('raster_policy', {}).get('rasterizer') == 'fontations-skia-a8'
    max_x = .5 if snaps_x else .125
    if abs(raster[0]-layout[0])*dpr>max_x+1e-4 or abs(raster[1]-layout[1])*dpr>.5+1e-4:
        raise ProtocolError('atlas glyph exceeds source placement quantization')
    return raster


def control_icon_outlines(cell,actual,priors,dpr):
    native,web=[row['source'] for row in actual]
    r=cell['rect']
    size=cell['font_size']
    bounds=web.get('svg',{}).get('bounds',{})
    if any(type(bounds.get(key)) not in (float,int) or not math.isfinite(bounds[key]) or
           abs(bounds[key]-value)>1/64 for key,value in
           (('x',r['x']),('y',r['y']),('width',size),('height',size))):
        raise ProtocolError('actual formal SVG escapes its fixed viewport')
    layers=native.get('icon_layers',[])
    if len(layers)!=len(priors) or any(prior is None for prior in priors):
        raise ProtocolError('actual formal glyph layers lack independent outlines')
    outlines=[[],[]]
    svg_viewport = native.get('raster_policy', {}).get('rasterizer') == 'skia-svg-a8'
    for layer,prior in zip(layers,priors):
        instances=layer.get('ink_instances',[])
        if len(instances)!=1:
            raise ProtocolError('formal layer needs one measured atlas glyph')
        origin=observed_origin(instances[0].get('raster_origin'))
        scale=size/prior['units']
        baseline=r['y']+prior['ascent']*scale
        expected_y = r['y'] if svg_viewport else baseline
        vertical_tolerance = .125 if svg_viewport else .5
        if abs(origin[0]-r['x'])*dpr>.125+1/1024 or abs(origin[1]-expected_y)*dpr>vertical_tolerance+1/1024:
            raise ProtocolError('formal atlas glyph placement exceeds quantization')
        if svg_viewport:
            origin = (origin[0], origin[1] + prior['ascent']*scale)
        outlines[0].append((prior,origin,scale))
        outlines[1].append((prior,[bounds['x'],bounds['y']+prior['ascent']*scale],scale))
    return outlines


def rounded_distance(x,y,rect,radius):
    half_width,half_height=rect['width']/2,rect['height']/2
    radius=min(radius,half_width,half_height)
    qx=abs(x-rect['x']-half_width)-half_width+radius
    qy=abs(y-rect['y']-half_height)-half_height+radius
    distance=math.hypot(qx,qy) if qx>0 and qy>0 else max(qx,qy)
    return distance-radius


def gaussian_rounded_shadow(x,y,rect,shadow,radius):
    """Independent Gaussian integral over a rounded box (fixed midpoint quadrature).

    CSS blur radius is 2 sigma. No production shader/reference function is used.
    256 subdivisions are fixed input, and never selected from captured residuals.
    """
    if shadow['blur']<=0 or shadow['spread'] != 0:
        raise ProtocolError('shadow model is outside finite pilot scope')
    left,top=rect['x']+shadow['offset'][0],rect['y']+shadow['offset'][1]
    return _gaussian_integral(x-left,y-top,rect['width'],rect['height'],shadow['blur'],radius)


@lru_cache(maxsize=100000)
def _gaussian_integral(x,y,width,height,blur,radius):
    dx=width/256
    total=0
    for horizontal,vertical in zip(_gaussian_columns(x,width,blur),
                                   _gaussian_rows(y,width,height,blur,radius),strict=True):
        # Retain the fixed quadrature and its sequential floating-point sum.
        total+=horizontal*vertical*dx
    return total


# A popup can use three Gaussian blurs over the same physical scanline.
# Cache their column weights together so the next row can reuse them.
@lru_cache(maxsize=2048)
def _gaussian_columns(x,width,blur):
    sigma=blur/2
    dx=width/256
    norm=sigma*math.sqrt(2*math.pi)
    return tuple(math.exp(-(((i+.5)*dx-x)/sigma)**2/2)/norm for i in range(256))


@lru_cache(maxsize=1024)
def _gaussian_rows(y,width,height,blur,radius):
    sigma=blur/2
    dx=width/256
    norm=sigma*math.sqrt(2)
    vertical=[]
    for i in range(256):
        u=(i+.5)*dx
        inset=0
        if u<radius:
            inset=radius-math.sqrt(max(0,radius*radius-(u-radius)**2))
        elif u>width-radius:
            inset=radius-math.sqrt(max(0,radius*radius-(u-(width-radius))**2))
        vertical.append((math.erf((height-inset-y)/norm)-math.erf((inset-y)/norm))/2)
    return tuple(vertical)


def calibrate(options):
    """Independent entry: never calls ordinary runner.run or consumes pilot pixels."""
    import os
    import platform
    import sys
    import uuid
    from copy import deepcopy
    from .adapters import RealAdapters,process
    from . import comparison,runner_evidence,pilots
    from .runner import _probe,resolve_preset
    from .source_closure import source_manifest
    from .reporting import write_json
    from .comparison_dependencies import image_module,prepare as prepare_comparison
    from demo_reference_web import bootstrap,reference
    directory=output_path(options['output'])
    if directory.exists():
        raise ProtocolError('calibration output already exists; failed controls cannot be overwritten')
    directory.mkdir(parents=True)
    report={'schema_version':1,'calibration_kind':KIND,'status':'error','exit_code':4,'published':False}
    try:
        if options.get('suite') != 'pilot' or options.get('dpr','native') != 'native':
            raise ProtocolError('finite independent calibration requires --suite pilot --dpr native')
        repetitions=options.get('repetitions',5)
        if type(repetitions) is not int or not 5 <= repetitions <= 15:
            raise ProtocolError('independent repetitions must be between 5 and 15')
        configure,configuration=resolve_preset(options['preset'])
        binary=Path(options['binary']).resolve()
        control_binary=output_path(options['control_binary'])
        if not binary.is_file() or not control_binary.is_file():
            raise RunError(3,'environment','real Gallery/control binary is absent')
        adapters=RealAdapters()
        prepared=adapters.prepare(directory,options)
        definitions=pilots.definitions()
        for definition in definitions:
            adapters.font_preflight(definition,prepared)
        corpus=read(FIXTURES/'pilot-calibration.json')
        # Freeze exact input/policy bytes before producing any raster.
        write_json(directory/'frozen-corpus.json',corpus)
        policy={key:list(value) for key,value in POLICY.items()}
        write_json(directory/'frozen-policy.json',policy)
        native_manifest=source_manifest(ROOT)
        # Verify decoder, pure SFNT tooling, seven pinned files and both build
        # closures before starting a native or browser environment probe.
        site=options.get('comparison_site') or prepare_comparison(directory/'comparison-site',offline=options.get('offline',False))
        site=Path(site).resolve()
        library=image_module(site)
        prepared_directory=output_path(prepared['prepared'])
        prepared_info=bootstrap.verify_prepared(prepared_directory)
        admitted=[reference.admit_font(expected,actual,'pinned') for expected,actual in zip(pilots.FONTS,prepared['fonts'])]
        from demo_reference_web.font_resources import fonttools_library
        font_library=fonttools_library(ROOT/'out/demo-differential/archives','BUNDLED',offline=options.get('offline',False))
        font_descriptors=[{**font,'path':Path(font['path']).resolve().relative_to(ROOT).as_posix()} for font in prepared['fonts']]
        independent_fonts=all_font_priors(font_descriptors,corpus,font_library)
        bundle=directory/'control-bundle';consumer_bundle=directory/'consumer-bundle'
        for build,entry in ((bundle,'calibration.tsx'),(consumer_bundle,'app.tsx')):
            process([prepared_info['node'],ROOT/'tools/demo_reference_web/build.mjs',prepared_directory/'prepared.json',
                     build,ROOT/'tools/demo_reference_web'/entry],directory/('build-'+entry),90,failure_code=3)
        closure=read(bundle/'closure.json')
        if read(consumer_bundle/'closure.json')!=closure:
            raise RunError(3,'calibration','independent controls and ordinary consumer have different official import closures')
        write_json(directory/'prepared-receipt.json',prepared_info)
        probes=[]
        probe_case=_probe(definitions[0])
        probe_nonce=uuid.uuid4().hex
        native_stream=adapters.native(probe_case,probe_nonce,directory/'environment-native',prepared,options)
        native=runner_evidence.native(native_stream,probe_case,probe_nonce,native_manifest,sha(binary),configure,configuration)
        probes.append(dict(identity=definitions[0]['identity'],nonce=probe_nonce,stream='environment-native/observations.jsonl',request='environment-native/request.json'))
        actual_metrics=stable_device_metrics(runner_evidence.metrics(native,'native'))
        dpr=actual_metrics['dpr']
        capture_facts=comparison.capture_description(native)
        for index,other in enumerate(definitions[1:],1):
            other_case=_probe(other);other_nonce=uuid.uuid4().hex
            other_stream=adapters.native(other_case,other_nonce,directory/('environment-native-'+str(index)),prepared,options)
            observed=runner_evidence.native(other_stream,other_case,other_nonce,native_manifest,sha(binary),configure,configuration)
            probes.append(dict(identity=other['identity'],nonce=other_nonce,stream=f'environment-native-{index}/observations.jsonl',request=f'environment-native-{index}/request.json'))
            if stable_device_metrics(runner_evidence.metrics(observed,'native'))!=actual_metrics or comparison.capture_description(observed)!=capture_facts:
                raise RunError(3,'calibration','three pilot identities do not share one observed capture/font environment')
        if len(capture_facts['font_raster_policies'])!=1:
            raise RunError(3,'calibration','finite control font policy cannot uniquely reproduce the observed native policy')
        definition=deepcopy(definitions[0]);definition['fixture']['viewport']['dpr']=dpr
        icon_manifest=read(ROOT/'third_party/ant-design-icons/manifest.json')
        def web_process(request,output):
            output.mkdir(parents=True)
            for name in ('tmp','cache','config'):(output/name).mkdir()
            request_path=output.parent/(output.name+'-request.json')
            request_path.write_bytes(request_bytes(request))
            config={'prepared':prepared_info,'request_path':str(request_path),'output':str(output),'build':str(bundle),
                    'actual_font_sources':admitted}
            config_path=output/'worker.json';write_json(config_path,config)
            process([prepared_info['node'],ROOT/'tools/demo_reference_web/calibration.mjs',config_path],
                    output/'process',options.get('timeout',60)+30,failure_code=4,launch_id=request['process_launch_id'])
        probe_request=dict(calibration_kind=KIND,nonce=uuid.uuid4().hex,board='train',fault='none',restart=False,
            repetitions=0,actual_dpr=dpr,cells=control_cells(corpus,'train'),panels=corpus['panels'],
            font_files=prepared['fonts'],binding={},process_launch_id=uuid.uuid4().hex)
        web_process(probe_request,directory/'environment-web')
        browser=read(directory/'environment-web/browser.json')
        lock=bootstrap.load_lock()
        web_provenance={'source_commit':lock['source']['commit'],'source_tree_sha256':lock['source']['components_tree_sha256'],
            'source_closure':closure,'browser':browser,'environment':{'browser_libraries':prepared_info['browser_libraries'],
                'browser_sha256':prepared_info['browser_sha256'],'node_sha256':prepared_info['node_sha256']}}
        web={'hello':{'provenance':web_provenance}}
        bound=comparison.binding(definition,native,web)
        environment=comparison.environment_description(definition,native['hello']['provenance'],web_provenance,actual_metrics,capture_facts)
        bound['environment_hash']=digest(environment)
        paths={ROOT/'tools/run_demo_differential.py',binary,control_binary,Path(prepared_info['node']),Path(prepared_info['browser'])}
        paths.add(prepared_directory/'prepared.json')
        paths.add(ROOT/'third_party/ant-design-icons/manifest.json')
        paths.update(ROOT/'third_party/ant-design-icons'/r['file'] for r in icon_manifest['icons'] if r['name'] in corpus['icons'])
        paths.update(Path(font['path']).resolve() for font in prepared['fonts'])
        paths.update(p for p in font_library.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc')
        for area in ('tools/demo_differential','tools/demo_reference_web',str(Path(site).relative_to(ROOT))):
            paths.update(p for p in (ROOT/area).rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc')
        tools={'python':sys.version,'native_binary':binary.relative_to(ROOT).as_posix(),
               'control_binary':control_binary.relative_to(ROOT).as_posix(),
               'files':[{'path':p.relative_to(ROOT).as_posix(),'sha256':sha(p),'bytes':p.stat().st_size}
                                           for p in sorted(paths,key=lambda p:p.as_posix())]}
        bound['tool_hash']=digest(tools)
        scope=dict(cases=CASES,locale='zh-CN',direction='ltr',theme='default',motion='disabled',font_policy='pinned',
            actual_dpr=dpr,origin_phase_px=[0,0],materials=corpus['materials'],
            font_sizes_weights=[dict(size=s,weight=w) for s in corpus['font_sizes'] for w in corpus['font_weights']])
        manifest=dict(schema_version=1,calibration_kind=KIND,binding=bound,
            source=comparison.source_description(native['hello']['provenance'],web_provenance),
            environment=environment,
            tools=tools,scope=scope,color=None,corpus=corpus,policy=policy,artifacts=[],trials=[],
            fonts=font_descriptors,fonttools_library=font_library.relative_to(ROOT).as_posix(),font_priors=independent_fonts,
            bootstrap=dict(native_probes=probes,browser='environment-web/browser.json',prepared='prepared-receipt.json',
                prepared_directory=prepared_directory.relative_to(ROOT).as_posix(),
                control_bundle={p.name:p.relative_to(directory).as_posix() for p in bundle.iterdir() if p.is_file()},
                consumer_bundle={p.name:p.relative_to(directory).as_posix() for p in consumer_bundle.iterdir() if p.is_file()}))
        def controls(partition,board,fault,identity,count,restart=False):
            base=directory/identity
            base.mkdir(parents=True)
            request=control_request(manifest,side='native',partition=partition,board=board,fault=fault,identity=identity,
                nonce=uuid.uuid4().hex,launch_id=uuid.uuid4().hex,repetitions=count,restart=restart)
            request_path=base/'native-request.json';request_path.write_bytes(request_bytes(request))
            argv=[control_binary,'--request',request_path,'--output',base/'native']
            if platform.system()=='Linux':
                argv=[sys.executable,'-B',ROOT/'tools/run_background_wayland.py','--log-dir',base/'wayland',
                      '--timeout',str(options.get('timeout',60)),'--',*argv]
            process(argv,base/'native-process',options.get('timeout',60)+20,launch_id=request['process_launch_id'])
            web_request=control_request(manifest,side='web',partition=partition,board=board,fault=fault,identity=identity,
                nonce=uuid.uuid4().hex,launch_id=uuid.uuid4().hex,repetitions=count,restart=restart)
            # fault is the trial identity; the actual per-side input is preserved
            # in worker/request files, never changed after the producer exits.
            web_process(web_request,base/'web')
            for i in range(count):
                manifest['trials'].append(dict(identity=identity if partition=='negative' else identity+'.'+str(i),
                    partition=partition,board=board,fault=fault,restart=restart,
                    native={'stream':f'{identity}/native/stream-{i}.json','capture':f'{identity}/native/capture-{i}.bmp',
                        'request':f'{identity}/native-request.json','launch':f'{identity}/native-process/launch.json','ordinal':i},
                    web={'stream':f'{identity}/web/stream-{i}.json','capture':f'{identity}/web/capture-{i}.png',
                        'request':f'{identity}/web-request.json','launch':f'{identity}/web/process/launch.json','ordinal':i}))
        controls('train','train','none','train-repeats',repetitions)
        controls('train','train','none','train-restart',1,True)
        controls('holdout','holdout','none','holdout-repeats',repetitions)
        controls('holdout','holdout','none','holdout-restart',1,True)
        for negative in corpus['negative']:
            controls('negative','train',negative['fault'],negative['identity'],1)
        first=read(directory/'train-repeats/native/stream-0.json')['capture']
        color={'native':dict(framebuffer_format=first['framebuffer_format'],source_channel_order=first['source_channel_order'],
            decoded_channel_order='RGBA',encoding='native-encoded-SDR',alpha='premultiplied',clear_rgba=manifest['environment']['native_capture']['clear_rgba'],
            opaque_required=True,codec_policy='opaque-BMP-rawRGBA-v1'),
            'web':dict(file_formats=['PNG RGB8','PNG RGBA8'],decoded_channel_order='RGBA',encoding='sRGB-SDR',
                alpha_policy='RGB-opaque-or-verified-RGBA-opaque',launch_args_hash=digest(browser['launch_args']),
                png_color_chunks_policy='record-and-verify-chunks-CRC-v1',
                png_color_chunks=png_metadata(directory/'train-repeats/web/capture-0.png')['color_chunks']),
            'comparison':dict(domain='sRGB-encoded-opaque',conversion='verified-opaque-identity-v1',lab='sRGB-D65-CIEDE2000-v1'),
            'control_evidence_sha256':'0'*64}
        # Freeze actual trial/probe/build roles, not the disposable installation
        # or browser cache. Those dependencies have their independent tool lock.
        artifact_paths={directory/name for name in ('frozen-corpus.json','frozen-policy.json','prepared-receipt.json','environment-web-request.json')}
        roots=[directory/name for name in ('environment-native','environment-native-1','environment-native-2','environment-web','control-bundle','consumer-bundle',
            'train-repeats','train-restart','holdout-repeats','holdout-restart')]
        roots.extend(directory/n['identity'] for n in corpus['negative'])
        for base in roots:
            artifact_paths.update(p for p in base.rglob('*') if p.is_file() and not {'tmp','cache','config'}&set(p.relative_to(base).parts[:-1]))
        for p in sorted(artifact_paths):
            if p.is_file() and p.suffix in ('.rgba','.bmp','.png','.json','.jsonl','.js','.css','.html'):
                manifest['artifacts'].append(dict(path=p.relative_to(directory).as_posix(),sha256=sha(p),bytes=p.stat().st_size))
        color['control_evidence_sha256']=digest(manifest['artifacts'])
        manifest['color']=color
        encoded=json.dumps(manifest,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()+b'\n'
        evidence_sha=hashlib.sha256(encoded).hexdigest();evidence_path=directory/(evidence_sha+'.json')
        evidence_path.write_bytes(encoded)
        report['evidence_manifest']=evidence_path.name
        report['measurements']=[]
        profile=dict(schema_version=1,identity='pilot-pinned-font',**bound,corpus_hash=digest(corpus),repetitions=repetitions,
            calibration_kind=KIND,scope=scope,calibrated=True,masks=[],color=color,
            evidence=dict(path=evidence_path.relative_to(ROOT).as_posix(),sha256=evidence_sha,
                train_ids=[t['identity'] for t in manifest['trials'] if t['partition']=='train'],
                holdout_ids=[t['identity'] for t in manifest['trials'] if t['partition']=='holdout'],
                negative_ids=[t['identity'] for t in manifest['trials'] if t['partition']=='negative'],
                control_definition_sha256=sha(FIXTURES/'pilot-calibration.json'),policy_sha256=digest(policy),
                observations_and_captures_manifest_sha256=digest(manifest['artifacts'])))
        # Derive publication metrics directly from the same checked, on-disk
        # manifest a later consumer opens. Retain the details from that pass.
        profile['metrics']=_reconstruct_metrics(evidence_manifest(profile),library,measurements=report['measurements'])
        validate('profile',profile)
        pending=directory/'.profile.pending';write_json(pending,profile)
        os.replace(pending,directory/'profile.json')
        report.update(status='pass',exit_code=0,published=True,profile='profile.json')
        return 0
    except Exception as error:
        code=(error.code if isinstance(error,RunError) else 3 if isinstance(error,(OSError,ImportError)) else
              2 if isinstance(error,(ProtocolError,ValueError,KeyError,TypeError)) else 4)
        report.update(exit_code=code,message=str(error))
        return code
    finally:
        write_json(directory/'calibration-report.json',report)


def verify_transparent_probe(prefix,corpus,trial,paths,previous_fence,actual_metrics):
    name=(prefix/'transparent-probe.json').as_posix()
    if name not in paths:
        raise RunError(4,'protocol','transparent raw probe is absent')
    probe=read(paths[name])
    exact_fields(probe,'raw raw_sha256 width height dpr readback_id fence_id fence_completed cells clear_rgba storage','transparent probe')
    raw_name=(prefix/relative_path(probe['raw'])).as_posix()
    if raw_name not in paths or sha(paths[raw_name]) != probe['raw_sha256']:
        raise ProtocolError('transparent raw probe bytes differ')
    if (probe['fence_completed'] is not True or probe['readback_id'] != probe['fence_id'] or
            probe['fence_id'] <= previous_fence or probe['clear_rgba'] != [0,0,0,0] or
            probe['storage'] != 'native-encoded-SDR/premultiplied'):
        raise RunError(4,'protocol','transparent probe has a stale or merged fence/storage receipt')
    expected=[c for c in mutated_cells(corpus,trial['board'],trial['fault']) if c['kind']=='alpha']
    if probe['cells'] != expected:
        raise ProtocolError('transparent control input was changed')
    raw=paths[raw_name].read_bytes()
    width,height=probe['width'],probe['height']
    if (width,height,probe['dpr'])!=actual_metrics or len(raw) != width*height*4 or raw[:4] != bytes(4):
        raise RunError(3,'calibration','transparent black clear/raw extent differs')
    for cell in expected:
        r=cell['rect'];dpr=probe['dpr']
        x,y=int((r['x']+r['width']/2)*dpr),int((r['y']+r['height']/2)*dpr)
        if not 0 <= x < width or not 0 <= y < height:
            raise ProtocolError('transparent control is uncaptured')
        observed=raw[(y*width+x)*4:(y*width+x)*4+4]
        alpha=cell['source_alpha']*cell.get('paint_opacity',1)
        expected_rgba=[round(v*alpha) for v in cell['rgb']]+[round(255*alpha)]
        if max(abs(a-b) for a,b in zip(observed,expected_rgba))>1:
            raise RunError(3,'calibration','transparent raw does not satisfy encoded premultiplied/source-over storage')
    # The entire raw plane is checked. Only the independently declared 1 px
    # geometric edge band may vary in coverage; it still obeys premultiplication.
    dpr=probe['dpr'];rows={}
    for cell in expected:
        r = cell['rect']
        low = r['x'] * dpr - 1
        high = (r['x'] + r['width']) * dpr + 1
        if high < 0 or low >= width:
            continue
        for y in range(max(0,math.floor(r['y']*dpr)-1),min(height,math.ceil((r['y']+r['height'])*dpr)+1)):
            rows.setdefault(y, []).append((cell, low, high))
    clear_pixel = bytes(4)
    clear_row = clear_pixel * width
    for y in range(height):
        candidates = rows.get(y, ())
        left = max(0, math.floor(min((low for _, low, _ in candidates), default=0)))
        right = min(width, math.ceil(max((high for _, _, high in candidates), default=0)))
        row = raw[y * width * 4:(y + 1) * width * 4]
        # The entire gap outside conservative source support must be clear.
        # The exact pixel-center and distance predicates still own the span.
        if row[:left * 4] != clear_row[:left * 4] or row[right * 4:] != clear_row[right * 4:]:
            raise RunError(3, 'calibration', 'transparent control guard is not zero RGBA')
        for x in range(left, right):
            observed = row[x * 4:x * 4 + 4]
            near=[(cell,rounded_distance((x+.5)/dpr,(y+.5)/dpr,cell['rect'],0)*dpr)
                  for cell,low,high in candidates if low<=x+.5<=high]
            near=[pair for pair in near if pair[1]<=1]
            if not near:
                if observed!=clear_pixel:raise RunError(3,'calibration','transparent control guard is not zero RGBA')
                continue
            if len(near)!=1:raise ProtocolError('transparent controls overlap')
            cell,distance=near[0];alpha=cell['source_alpha']*cell.get('paint_opacity',1)
            if observed[3]>round(alpha*255)+1 or any(abs(observed[i]-cell['rgb'][i]*observed[3]/255)>1.01 for i in range(3)):
                raise RunError(3,'calibration','transparent edge is not bounded premultiplied source coverage')
            if distance < -1 and abs(observed[3]-round(alpha*255))>1:
                raise RunError(3,'calibration','transparent control interior alpha differs')


def font_priors(fonts,corpus,library):
    """Read-only independent SFNT cmap/hmtx/outlines using the existing locked tool."""
    return _sfnt_priors(fonts,corpus,library)


def scenario_font_priors(fonts,scalars,library):
    """Find the scalar in each pinned face, including shared punctuation."""
    corpus=dict(train=dict(text=scalars),holdout=dict(text=[]))
    return _sfnt_priors(fonts,corpus,library,control_assignment=False)


def all_font_priors(fonts,corpus,library):
    from .formal_icon_source import resource,official_font_bytes
    result=font_priors(fonts,corpus,library)
    codepoints=[layer['codepoint'] for name in corpus['icons'] for layer in resource(name)[0]['layers']]
    result.update(font_priors_from_bytes(official_font_bytes(),codepoints,library))
    return result


def font_priors_from_bytes(data,codepoints,library,face_index=0):
    """Same oracle for immutable official_font_bytes(); no raster input or file write.

    Returns the existing SHA256 + ':' + scalar key and unchanged prior fields
    (glyph_id/units/advance/ascent/descent/bounds/contours). outline_point consumes
    these contours in SFNT coordinates. Caller still verifies the official source.
    """
    if type(data) is not bytes or not data or len(data)>32*1024*1024:
        raise ProtocolError('immutable bounded SFNT bytes required')
    if (not codepoints or len(codepoints)>4096 or any(type(cp) is not int or not 0<=cp<=0x10ffff or
            0xd800<=cp<=0xdfff for cp in codepoints)):
        raise ProtocolError('bounded actual scalar inventory required')
    fingerprint=hashlib.sha256(data).hexdigest()
    descriptor=dict(identity='official-icon',sha256=fingerprint,face_index=face_index,weight=400,path='embedded-official-icon')
    corpus=dict(train=dict(text=[chr(cp) for cp in dict.fromkeys(codepoints)]),holdout=dict(text=[]))
    return _sfnt_priors([descriptor],corpus,library,{fingerprint:data})


def _sfnt_priors(fonts,corpus,library,in_memory=None,*,control_assignment=True):
    import sys
    import io
    library=Path(library).resolve()
    if any(p.suffix in ('.pyc','.pyd','.so','.dll') for p in library.rglob('*') if p.is_file()):
        raise RunError(3,'calibration','font prior tool requires verified pure source without cached/compiled overrides')
    sys.path.insert(0,str(library))
    previous_bytecode=sys.dont_write_bytecode
    sys.dont_write_bytecode=True
    try:
        import fontTools
        if fontTools.__version__!='4.60.1' or not Path(fontTools.__file__).resolve().is_relative_to(library):
            raise RunError(3,'calibration','locked pure-Python fontTools 4.60.1 is required')
        from fontTools.ttLib import TTFont
        from fontTools.pens.basePen import BasePen
        from fontTools.pens.boundsPen import BoundsPen
        result={}
        for descriptor in fonts:
            exact_fields(descriptor,'identity sha256 face_index weight path','font prior source')
            if descriptor['identity']=='noto-emoji':continue
            if in_memory is None:
                path=output_path(ROOT/relative_path(descriptor['path']))
                if sha(path)!=descriptor['sha256']:
                    raise RunError(3,'calibration','SFNT prior font bytes changed')
            else:
                data=in_memory[descriptor['sha256']]
                if hashlib.sha256(data).hexdigest()!=descriptor['sha256']:
                    raise ProtocolError('in-memory SFNT source hash differs')
                path=io.BytesIO(data)
            with TTFont(path,fontNumber=descriptor['face_index'],recalcTimestamp=False) as font:
                if 'fvar' in font or font['OS/2'].usWeightClass!=descriptor['weight']:
                    raise RunError(3,'calibration','font prior is not the pinned static actual weight')
                units=font['head'].unitsPerEm
                if descriptor['identity']=='noto-sans':
                    result[descriptor['sha256']+':line']=dict(units=units,ascent=font['hhea'].ascent,
                                                            descent=font['hhea'].descent)
                glyphset=font.getGlyphSet()
                class OutlinePen(BasePen):
                    def __init__(self):
                        super().__init__(glyphset);self.contours=[];self.points=[];self.point=None
                    def _moveTo(self,point):self.points=[list(point)];self.point=point
                    def _lineTo(self,point):self.points.append(list(point));self.point=point
                    def _curveToOne(self,p1,p2,p3):self.curve((self.point,p1,p2,p3))
                    def _qCurveToOne(self,p1,p2):self.curve((self.point,p1,p2))
                    def _closePath(self):
                        if self.points[-1]!=self.points[0]:self.points.append(self.points[0])
                        self.contours.append(self.points);self.points=[];self.point=None
                    def _endPath(self):raise ProtocolError('open SFNT outline is outside pilot scope')
                    def curve(self,points):
                        degree=len(points)-1
                        curvature=max(math.hypot(*(degree*(degree-1)*(points[i][j]-2*points[i+1][j]+points[i+2][j]) for j in (0,1)))
                                      for i in range(len(points)-2))
                        count=max(8,math.ceil(math.sqrt(curvature*(80/units)*1024/8)))
                        if count>4096:raise ProtocolError('font outline numerical subdivision bound exceeded')
                        for step in range(1,count+1):
                            t=step/count
                            point=tuple(sum(math.comb(degree,i)*(1-t)**(degree-i)*t**i*p[j] for i,p in enumerate(points)) for j in (0,1))
                            self._lineTo(point)
                cmap=font.getBestCmap()
                chars=[*corpus['train']['text'],*corpus['holdout']['text'],*corpus['train'].get('phase_text',())]
                for char in chars:
                    if control_assignment and (ord(char)<128)!=(descriptor['identity']=='noto-sans'):continue
                    name=cmap.get(ord(char))
                    if not name:
                        if control_assignment:
                            raise RunError(3,'calibration','independent SFNT cmap has no control scalar')
                        continue
                    pen=OutlinePen();glyphset[name].draw(pen)
                    bounds=BoundsPen(glyphset);glyphset[name].draw(bounds)
                    if not pen.contours or bounds.bounds is None:
                        raise RunError(3,'calibration','printable control SFNT outline is empty')
                    result[descriptor['sha256']+':'+char]=dict(glyph_id=font.getGlyphID(name),units=units,
                        advance=font['hmtx'].metrics[name][0],ascent=font['hhea'].ascent,descent=font['hhea'].descent,
                        bounds=list(bounds.bounds),contours=pen.contours)
        return result
    except ImportError as error:
        raise RunError(3,'calibration','locked font prior tool cannot be imported') from error
    finally:
        sys.dont_write_bytecode=previous_bytecode
        sys.path.pop(0)


def outline_witness(prior,x,y,tolerance):
    left,bottom,right,top=prior['bounds']
    if math.hypot(max(left-x,0,x-right),max(bottom-y,0,y-top))>tolerance:
        return False
    result=_outline_measure(prior['contours'],x,y,boundary_tolerance=tolerance)
    return result[0] if result is not None else None


def outline_point(contours,x,y):
    """Nonzero winding and nearest segment distance, independent of FT/renderer."""
    return _outline_measure(contours,x,y)


def _outline_measure(contours,x,y,*,boundary_tolerance=None):
    # A witness only needs to determine whether a segment touches the known
    # boundary band. The outward-rounded box conservatively rejects far segments.
    if boundary_tolerance is not None:
        low_x=math.nextafter(x-boundary_tolerance,-math.inf)
        high_x=math.nextafter(x+boundary_tolerance,math.inf)
        low_y=math.nextafter(y-boundary_tolerance,-math.inf)
        high_y=math.nextafter(y+boundary_tolerance,math.inf)
    winding=0
    distance=math.inf
    for contour in contours:
        for (ax,ay),(bx,by) in zip(contour,contour[1:]):
            if ay<=y<by:
                winding+=(bx-ax)*(y-ay)-(by-ay)*(x-ax)>0
            elif by<=y<ay:
                winding-=(bx-ax)*(y-ay)-(by-ay)*(x-ax)<0
            if boundary_tolerance is not None and (
                    ax<low_x and bx<low_x or ax>high_x and bx>high_x or
                    ay<low_y and by<low_y or ay>high_y and by>high_y):
                continue
            dx,dy=bx-ax,by-ay
            norm=dx*dx+dy*dy
            u=max(0,min(1,((x-ax)*dx+(y-ay)*dy)/norm)) if norm else 0
            segment_distance=math.hypot(x-ax-u*dx,y-ay-u*dy)
            if boundary_tolerance is not None and segment_distance<=boundary_tolerance:
                return None
            distance=min(distance,segment_distance)
    return winding!=0,distance
