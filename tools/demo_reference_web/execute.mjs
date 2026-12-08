// Headless browser worker. No user session, DOM.click(), set-value input, or oracle generation.
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import os from 'node:os';
import crypto from 'node:crypto';
import { createRequire } from 'node:module';

const [configPath] = process.argv.slice(2);
const config = JSON.parse(fs.readFileSync(configPath, 'utf8'));
// Keep copied fault-control workers bound to this frozen font helper closure.
const { fontStyle, platformFontRuns } = await import(config.font_worker);
const { observePaintStack } = await import(new URL('paint_observer.mjs',config.font_worker));
const { renderOpaqueOutlineControls, collectInlineSvgSources, renderInlineSvgControls, renderFocusControl } =
  await import(new URL('opaque_outline_controls.mjs',config.font_worker));
const { captureRasterPlacements, renderCompositedShadowControl } =
  await import(new URL('raster_controls.mjs',config.font_worker));
const { prepared, request, output, build, provenance } = config;
const { definition, nonce, font_files: fonts } = request;
const fixture = definition.fixture;
const outlineSources = new Map();
const inlineSvgSources=new Map();
const clippedFocusControls=new Map();
const compositedFocusControls=new Map();
const compositedShadowControls=new Map();
const require = createRequire(path.join(prepared.install, 'package.json'));
const { chromium } = require('playwright');
const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const fail = message => { throw new Error(message); };
const expect = (condition, message) => { if (!condition) fail(message); };
const records = [];
const errors = [];
const network = [];
const inputEvents = [];
let server, browser, context;
let sequence = 0;
let lastTimestamp = 0;
let pointerPosition;
const pointerButtons = new Set();
const completedSteps = [], completedCheckpoints = [];
const savedRects = new Map();
const outputStream = fs.createWriteStream(path.join(output, 'observations.jsonl'), { flags: 'wx' });

// Runs in the document or against a resolved UA-shadow Text node. No estimated
// input rectangle, equal-width splitting, canvas advance, or image search.
function observedTextGroups(node = this) {
  if (node.nodeType !== Node.TEXT_NODE) throw new Error('semantic glyph source is not a real Text node');
  const content = node.textContent;
  const rect = value => ({ x: value.x, y: value.y, width: value.width, height: value.height });
  const encoder = new TextEncoder();
  const groups = [];
  const lines = [];
  const style = getComputedStyle(node.parentElement);
  const context = (window.__referenceInkMeasure ??= new OffscreenCanvas(1, 1).getContext('2d'));
  context.font = `${style.fontStyle} ${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
  context.direction = style.direction;
  context.textAlign = 'left';
  let opacity=1;
  for(let element=node.parentElement;element;element=element.parentElement)opacity*=Number(getComputedStyle(element).opacity);
  for (const part of new Intl.Segmenter('zh-CN', { granularity: 'grapheme' }).segment(content)) {
    const range = document.createRange();
    range.setStart(node, part.index); range.setEnd(node, part.index + part.segment.length);
    const boxes = [...range.getClientRects()].filter(box => box.width > 0 && box.height > 0).map(rect);
    if (!boxes.length && part.segment.trim()) throw new Error('printable grapheme lacks an actual Range rectangle');
    const top = boxes[0]?.y;
    if (top !== undefined && !lines.includes(top)) lines.push(top);
    // Range boxes provide the layout geometry. Ink metrics supply the
    // observed baseline and overhang for that visible grapheme.
    const ink = boxes.length === 1 && part.segment.trim()
      ? context.measureText(part.segment) : null;
    const baseline = ink ? boxes[0].y + ink.fontBoundingBoxAscent : null;
    const inlineInk = ink ? { x: boxes[0].x - ink.actualBoundingBoxLeft,
      right: boxes[0].x + ink.actualBoundingBoxRight,
      top: baseline - ink.actualBoundingBoxAscent, bottom: baseline + ink.actualBoundingBoxDescent,
      baseline } : null;
    groups.push({ byte_begin: encoder.encode(content.slice(0,part.index)).length,
      byte_end: encoder.encode(content.slice(0,part.index+part.segment.length)).length,
      boxes, advance: boxes.reduce((sum,box) => sum+box.width,0), line: top === undefined ? 0 : lines.indexOf(top),
      color: style.color, opacity, font_size: style.fontSize, font_weight: style.fontWeight,
      inline_ink: inlineInk });
  }
  return groups;
}

function record(type, step = '', values = {}) {
  const result = { schema_version: 1, type, nonce, case: definition.identity, step,
    adapter: definition.official.adapter_id, provenance,
    effective_inputs: {}, receipt: { dispatched: false, hit: '', consumed: false, layer: 'observer' },
    state: {}, callbacks: [], targets: [], captures: [], resources: {},
    completed_steps: [...completedSteps], completed_checkpoints: [...completedCheckpoints], ...values };
  records.push(result);
  outputStream.write(JSON.stringify(result) + '\n');
  return result;
}

// Keep the independently specified sample wrapper inside the capture, with
// room for its real outline, shadow and surrounding guard.
const html = `<!doctype html><html><head><meta charset="utf-8"><style>${fontStyle(fonts)}#root{padding:16px 80px 48px}</style></head><body><div id="root"></div><script src="/request.js"></script><script src="/app.js"></script></body></html>`;
const assets = new Map([
  ['/', [Buffer.from(html), 'text/html; charset=utf-8']],
  ['/app.js', [fs.readFileSync(path.join(build, 'app.js')), 'application/javascript']],
  ['/request.js', [Buffer.from('window.__request=' + JSON.stringify(request).replaceAll('<', '\\u003c') + ';'), 'application/javascript']],
]);
if (fs.existsSync(path.join(build, 'app.css'))) assets.set('/app.css', [fs.readFileSync(path.join(build, 'app.css')), 'text/css']);
for (let i = 0; i < fonts.length; i++) assets.set('/font/' + i, [fs.readFileSync(fonts[i].path), 'font/ttf']);

try {
  server = http.createServer((req, res) => {
    const asset = assets.get(req.url);
    if (!asset) { errors.push('undeclared resource ' + req.url); res.writeHead(404).end(); return; }
    res.writeHead(200, { 'Content-Type': asset[1], 'Cache-Control': 'no-store' }).end(asset[0]);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = 'http://127.0.0.1:' + server.address().port;
  // Read each fresh frame from complete raster tiles. Damage-dependent tile
  // reuse and crossing a tile edge can change coverage of the same curve.
  const launchArgs = ['--force-color-profile=srgb', '--disable-lcd-text', '--disable-partial-raster', '--disable-background-networking',
    '--default-tile-width=2048', '--default-tile-height=2048',
    '--disable-component-update', '--disable-default-apps', '--disable-smooth-scrolling', '--no-first-run', '--lang=' + fixture.locale];
  browser = await chromium.launch({ executablePath: prepared.browser, headless: true,
    args: launchArgs, downloadsPath: path.join(output, 'downloads'),
    env: { ...process.env, TMPDIR: path.join(output, 'tmp'), XDG_CACHE_HOME: path.join(output, 'cache'),
      XDG_CONFIG_HOME: path.join(output, 'config') }, timeout: 20000 });
  expect(browser.version() === '141.0.7390.37', 'runtime browser version mismatch');
  context = await browser.newContext({ viewport: { width: fixture.viewport.width, height: fixture.viewport.height },
    deviceScaleFactor: fixture.viewport.dpr, locale: fixture.locale, timezoneId: fixture.timezone,
    reducedMotion: fixture.motion === 'disabled' ? 'reduce' : 'no-preference', colorScheme: 'light',
    serviceWorkers: 'block', acceptDownloads: false });
  await context.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin || !assets.has(url.pathname) || url.search || url.hash) {
      const message = 'execute network denied: ' + url.href;
      errors.push(message); network.push({ url: url.href, allowed: false });
      await route.abort('blockedbyclient');
    } else { network.push({ path: url.pathname, allowed: true }); await route.continue(); }
  });
  context.on('page', page => { if (context.pages().length > 1) { errors.push('unexpected popup page'); page.close(); } });
  const page = await context.newPage();
  await page.addInitScript({ content: 'window.__observedTextGroups = (' + observedTextGroups.toString() + ');' });
  page.setDefaultTimeout(5000);
  page.on('pageerror', error => errors.push('page error: ' + error.message));
  page.on('console', message => { if (message.type() === 'error') errors.push('console: ' + message.text()); });
  await page.exposeFunction('__recordInput', event => inputEvents.push(event));
  await page.addInitScript(seed => {
    let randomState = seed >>> 0;
    Math.random = () => { randomState = (Math.imul(1664525, randomState) + 1013904223) >>> 0; return randomState / 4294967296; };
    window.__seedProfile = { input: seed, algorithm: 'lcg32-v1' };
    window.__inputLog = [];
    for (const kind of ['pointermove', 'pointerdown', 'pointerup', 'keydown', 'keyup', 'beforeinput', 'input', 'wheel']) {
      window.addEventListener(kind, event => {
        const owner = event.target.closest?.('[data-testid]');
        const input = { type: event.type, trusted: event.isTrusted, target: window.__reference?.semantic(event.target) ?? owner?.getAttribute('data-testid') ?? '',
          key: event.key ?? '', text: event.data ?? null, defaultPrevented: event.defaultPrevented };
        window.__inputLog.push(input);
        queueMicrotask(() => { input.defaultPrevented = event.defaultPrevented; });
      }, true);
    }
  }, fixture.seed);
  await page.clock.install({ time: new Date(fixture.clock_epoch_us / 1000) });
  await page.clock.pauseAt(new Date(fixture.clock_epoch_us / 1000 + 1));
  await page.goto(origin, { waitUntil: 'load' });
  await page.waitForFunction(() => window.__ready === true);
  await page.evaluate(async () => { await document.fonts.ready; });
  const caretClock = await page.evaluate(disabled => {
    if (!disabled) return { mode: 'not-controlled' };
    if (!CSS.supports('caret-animation', 'manual')) throw new Error('disabled-motion caret clock is unavailable');
    // The UA caret is not a Web Animation. Stop its clock while retaining the
    // actual caret, color and selection; screenshot caret:'hide' would remove ink.
    const style = document.createElement('style');
    style.textContent = 'input,textarea,[contenteditable] { caret-animation: manual; }';
    document.head.append(style);
    return { mode: 'manual', screenshot: 'initial', hidden: false };
  }, fixture.motion === 'disabled');
  const cdp = await context.newCDPSession(page);
  await cdp.send('DOM.enable');
  let compositorLayers = [];
  cdp.on('LayerTree.layerTreeDidChange', ({layers}) => { if (layers) compositorLayers = layers; });
  await cdp.send('LayerTree.enable');
  await cdp.send('CSS.enable');
  await cdp.send('Animation.enable');
  await cdp.send('Animation.setPlaybackRate', { playbackRate: 0 });
  const realRAF = await page.evaluate(() => ({ ratio: devicePixelRatio, locale: navigator.language,
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone, seed: window.__seedProfile,
    width: innerWidth, height: innerHeight, reduced_motion: matchMedia('(prefers-reduced-motion: reduce)').matches }));
  expect(realRAF.ratio === fixture.viewport.dpr, 'actual DPR mismatch');
  expect(realRAF.locale === fixture.locale, 'actual locale mismatch');
  expect(realRAF.timezone === fixture.timezone, 'actual timezone mismatch');
  expect(realRAF.seed.input === fixture.seed && realRAF.width === fixture.viewport.width && realRAF.height === fixture.viewport.height, 'actual seed/viewport mismatch');
  expect(realRAF.reduced_motion === (fixture.motion === 'disabled'), 'actual reduced-motion mismatch');

  // Independently exercise JS timers and a compositor-sampled CSS animation. No wall-clock sleep.
  const canary = await page.evaluate(() => {
    const node = document.createElement('div');
    Object.assign(node.style, { position: 'fixed', left: '-20px', top: '-20px', width: '2px', height: '2px' });
    document.body.append(node);
    window.__clockCanary = { timer: false, node,
      animation: node.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 1000, fill: 'both' }) };
    window.__clockCanary.animation.pause();
    window.__clockCanary.animation.currentTime = 500;
    setTimeout(() => window.__clockCanary.timer = true, 10);
    return Number(getComputedStyle(node).opacity);
  });
  expect(Math.abs(canary - 0.5) < 0.001, 'CSS animation time control canary');
  await page.clock.runFor(16);
  expect(await page.evaluate(() => window.__clockCanary.timer), 'JS timer canary did not run');
  await page.evaluate(() => window.__clockCanary.node.remove());
  await cdp.send('Page.enable');

  async function paint() {
    // Screenshot is a fresh browser compositor readback. JS RAF is separately advanced by the installed clock.
    await page.clock.runFor(32);
    await page.evaluate(() => {
      for (const animation of document.getAnimations()) {
        if (window.__request.definition.fixture.motion === 'controlled') throw new Error('active controlled CSS sampling requires the later clock adapter');
        animation.pause();
        animation.currentTime = 0;
        const metadata = animation.effect?.getTiming();
        if (!metadata || typeof metadata.duration !== 'number') throw new Error('unsupported CSS animation timing');
      }
      document.documentElement.getBoundingClientRect();
      const active = document.activeElement;
      if (window.__request.definition.fixture.motion === 'disabled' &&
          active?.matches('input,textarea,[contenteditable]') && getComputedStyle(active).caretAnimation !== 'manual')
        throw new Error('actual focused editor caret clock is not stopped');
    });
  }

  const identity = await page.evaluate(() => ({ imports: window.__officialImports,
    fibers: window.__reference.fibers(), ...window.__reference.consumedInputs('setup', true),
    container: (() => { const element = window.__reference.element(window.__request.definition.native.sample_id);
      const rect = element.getBoundingClientRect(); return { bounds: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
        declared_height_style: element.style.height, overflow: getComputedStyle(element).overflow }; })() }));
  const demoPath = definition.official.demo_path;
  expect(identity.imports.some(item => item.path === demoPath && item.sha256 === definition.official.demo_sha256), 'actual official demo import absent');
  if (definition.official.mode === 'official-demo') {
    expect(identity.fibers.some(fiber => fiber.component === 'OfficialDemo'), 'official demo export did not execute');
  } else {
    if (fixture.container.layout.startsWith('composition-v')) {
      function verifyNode(node, identity = 'composition') {
        if (node.component === 'control') return;
        const actual = identityFibers.find(f => f.component === (node.component === 'source-feedback' ? 'Typography.Text' : node.component) && f.props['data-reference-composition'] === identity);
        expect(Boolean(actual), 'actual official composition did not execute: ' + identity);
        if (node.width !== undefined) expect(actual.props.style?.width === node.width, 'composition external width mismatch: ' + identity);
        for (const [key, value] of Object.entries(node.props ?? {})) {
          expect(JSON.stringify(actual.props[key]) === JSON.stringify(value), 'effective composition prop mismatch: ' + identity + '.' + key);
        }
        if (['Typography.Text', 'source-feedback'].includes(node.component)) {
          const content = node.slot ? fixture.slots[node.target][node.slot] : node.content;
          expect(actual.props.children === content, 'effective context text mismatch: ' + identity);
        } else node.children.forEach((child, index) => verifyNode(child, identity + '.' + index));
      }
      const identityFibers = identity.fibers;
      verifyNode(fixture.props.composition);
    }
    for (const [target, entry] of Object.entries(fixture.props.controls)) {
      const actual = identity.fibers.find(fiber => fiber.component === entry.component && fiber.target === target);
      const deferred = Object.entries(fixture.slots).find(([, slots]) => slots.popup?.control === target);
      if (!actual && deferred) {
        const parent = identity.controls[deferred[0]];
        expect(parent?.slots.popup?.control === target, 'deferred slot has no applied official popupRender');
        expect(identity.actual_inputs.instances[deferred[0]]?.status === 'mounted' &&
          identity.actual_inputs.current[deferred[0]]?.open === false &&
          identity.actual_inputs.instances[target]?.status === 'deferred', 'absent child is not a live closed popup');
        continue; // Dormant content is not claimed as mounted/consumed input.
      }
      expect(Boolean(actual), 'actual official component did not execute: ' + target);
      const { component, width, localTheme, recipe, marginBlock, ...props } = entry;
      for (const [key, expected] of Object.entries(props)) {
        expect(JSON.stringify(actual.props[key]) === JSON.stringify(expected), 'effective public prop mismatch: ' + target + '.' + key);
      }
      if (width !== undefined) expect(actual.props.style?.width === width, 'effective public width mismatch');
      if (marginBlock !== undefined) expect(actual.props.style?.marginBlock === marginBlock, 'effective public marginBlock mismatch');
      const slots = fixture.slots[target] ?? {};
      if (entry.component === 'Button' && slots.content != null) expect(actual.props.children === slots.content, 'effective content mismatch');
      if (entry.component === 'Input') {
        for (const key of ['prefix', 'suffix']) if (typeof slots[key] === 'string') expect(actual.props[key] === slots[key], 'effective affix mismatch');
      }
      const data = fixture.data[target] ?? {};
      if (data.options) expect(JSON.stringify(actual.props.options) === JSON.stringify(data.options), 'effective options mismatch');
      for (const key of ['value', 'defaultValue']) {
        if (Object.hasOwn(data, key)) expect(JSON.stringify(actual.props[key]) === JSON.stringify(data[key]), 'effective initial data mismatch: ' + key);
      }
    }
  }
  const browserSession = await browser.newBrowserCDPSession();
  const systemInfo = await browserSession.send('SystemInfo.getInfo');
  const gpuIdentityKeys = ['glVendor', 'glRenderer', 'glVersion', 'glImplementationParts', 'displayType',
    'glWsVendor', 'glWsVersion', 'skiaBackendType', 'subpixelFontRendering', 'directRenderingVersion', 'sandboxed'];
  const actualGPU = { devices: systemInfo.gpu.devices,
    aux_attributes: Object.fromEntries(gpuIdentityKeys.filter(key => Object.hasOwn(systemInfo.gpu.auxAttributes, key)).map(key => [key, systemInfo.gpu.auxAttributes[key]])),
    feature_status: systemInfo.gpu.featureStatus };
  provenance.browser = { version: browser.version(), executable_sha256: prepared.browser_sha256,
    revision: '1194', headless: true, launch_args: launchArgs, renderer: systemInfo.gpu.auxAttributes?.glRenderer ?? 'Chromium headless backend not reported', actual_gpu: actualGPU,
    os: os.platform(), release: os.release(), arch: os.arch(), strict_mode: false, color_profile: 'sRGB-SDR' };
  provenance.actual_module_identity = identity.imports;
  provenance.executed_component_fibers = identity.fibers;
  provenance.clock_canary = { js_timer: true, css_animation_half_opacity: canary, css_control: 'Web Animations + CDP playbackRate=0',
    paint: 'fresh screenshot compositor readback', js_clock_is_not_css_clock: true, caret_control: caretClock };
  const canonical = value => JSON.stringify(value, (_, item) => item && typeof item === 'object' && !Array.isArray(item)
    ? Object.fromEntries(Object.keys(item).sort().map(key => [key, item[key]])) : item);
  const actualProps = Object.fromEntries(Object.entries(identity.controls).map(([id, control]) => [id,
    { component: control.component, ...control.props, ...(Object.hasOwn(control, 'width') ? { width: control.width } : {}),
      ...(Object.hasOwn(control, 'marginBlock') ? { marginBlock: control.marginBlock } : {}) }]));
  const actualData = Object.fromEntries(Object.entries(identity.controls).filter(([, c]) => Object.keys(c.data).length).map(([id, c]) => [id, c.data]));
  const actualSlots = Object.fromEntries(Object.entries(identity.controls).filter(([, c]) => Object.keys(c.slots).length).map(([id, c]) => [id, c.slots]));
  const deferredControls = Object.entries(identity.actual_inputs.instances).filter(([, value]) => value.status === 'deferred').map(([target]) => target);
  const active = values => Object.fromEntries(Object.entries(values).filter(([target]) => !deferredControls.includes(target)));
  if (definition.official.mode === 'official-component-adapted') {
    expect(canonical(actualProps) === canonical(active(fixture.props.controls)), 'actual consumed props differ from fixture');
    expect(canonical(actualData) === canonical(active(fixture.data)), 'actual consumed data differ from fixture');
    expect(canonical(actualSlots) === canonical(active(fixture.slots)), 'actual consumed slots differ from fixture');
  }
  expect(identity.parent_policy === fixture.parent_policy, 'actual parent policy mismatch');
  expect(identity.provider.direction === fixture.direction, 'actual Provider direction mismatch');
  expect(identity.provider.actual_algorithm === (fixture.theme.algorithm ?? 'default'), 'actual Provider Theme algorithm mismatch');
  if (fixture.container.height === 0) expect(identity.container.declared_height_style === '', 'natural context height was forced');
  const effective = { ...fixture,
    ...(definition.official.mode === 'official-component-adapted' ? {
      props: { ...fixture.props, controls: fixture.props.controls }, data: fixture.data, slots: fixture.slots } : {}),
    actual_initial_inputs: JSON.parse(JSON.stringify(identity.actual_inputs)),
    parent_policy: identity.parent_policy, actual_controls: identity.controls, actual_provider: identity.provider, actual_container: { ...identity.container,
      height_policy: fixture.container.height === 0 ? 'natural' : 'fixed' }, actual_environment: realRAF,
    actual_composition: identity.fibers.filter(f => f.props['data-reference-composition']) };
  let settledInputs = identity.actual_inputs;
  record('hello', '', { effective_inputs: effective, resources: { network, isolated_context: true, desktop_fallback: false,
    actual_inputs: settledInputs } });

  async function targetRect(target, allowSaved = false) {
    const result = await page.evaluate(target => {
      const element = window.__reference.element(target);
      if (!element) return null;
      const rect = element.getBoundingClientRect();
      const style = getComputedStyle(element);
      return { x: rect.x, y: rect.y, width: rect.width, height: rect.height,
        visible: style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0 };
    }, target);
    if (result?.visible) { savedRects.set(target, result); return result; }
    if (allowSaved && savedRects.has(target)) return { ...savedRects.get(target), visible: false };
    fail('missing/hidden semantic target without saved geometry: ' + target);
  }

  async function snapshot(targets) {
    const observed = await page.evaluate(targets => {
      const r = window.__reference;
      const controls = r.controls();
      const rect = value => ({ x: value.x, y: value.y, width: value.width, height: value.height });
      const result = [];
      for (const identity of targets) {
        const element = r.element(identity);
        if (!element) throw new Error('missing checkpoint target: ' + identity);
        const bounds = element.getBoundingClientRect();
        const computed = getComputedStyle(element);
        const paintOwner = element.matches('.ant-select') ? element.querySelector('.ant-select-selector') ?? element : element;
        const paintComputed = getComputedStyle(paintOwner);
        const input = element.matches('input,textarea') ? element : element.querySelector('input,textarea');
        const control = controls[identity];
        const visible = computed.display !== 'none' && computed.visibility !== 'hidden' && bounds.width > 0 && bounds.height > 0;
        const selection = input && typeof input.selectionStart === 'number' ?
          { start: input.selectionStart, end: input.selectionEnd, direction: input.selectionDirection, unit: 'UTF-16' } : null;
        const state = { instance: r.instance(element), value: control?.component === 'Select' ? control.value : input?.value ?? control?.value ?? null,
          query: control?.component === 'Select' ? input?.value ?? '' : null,
          proposed_value: control?.proposed_value ?? null, focused: element === document.activeElement || element.contains(document.activeElement),
          disabled: Boolean(input?.disabled ?? element.disabled ?? element.getAttribute('aria-disabled') === 'true'),
          loading: element.classList.contains('ant-btn-loading') || element.classList.contains('ant-select-loading'),
          open: input?.getAttribute('aria-expanded') === 'true', selection, visible };
        const text = [];
        const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
        while (walker.nextNode()) {
          const node = walker.currentNode;
          if (!node.textContent) continue;
          const range = document.createRange(); range.selectNodeContents(node);
          const boxes = [...range.getClientRects()].map(rect);
          if (!boxes.length) continue;
          const textStyle = getComputedStyle(node.parentElement);
          const visibility = ['hidden', 'collapse'].includes(textStyle.visibility) ? textStyle.visibility : undefined;
          let zeroClip;
          let zeroOpacity = false;
          for (let parent = node.parentElement; parent; parent = parent.parentElement) {
            const style = getComputedStyle(parent);
            if (style.opacity === '0') zeroOpacity = true;
            const bounds = parent.getBoundingClientRect();
            const hides = overflow => /^(hidden|clip|auto|scroll)$/.test(overflow);
            if (!zeroClip && ((bounds.width === 0 && hides(style.overflowX)) ||
              (bounds.height === 0 && hides(style.overflowY)))) {
              zeroClip = { bounds: rect(bounds), overflow_x: style.overflowX, overflow_y: style.overflowY };
            }
          }
          text.push({ content: node.textContent, boxes,
            ...(zeroClip ? { zero_clip: zeroClip } : {}),
            ...(visibility ? { hidden_visibility: visibility } : {}),
            ...(zeroOpacity ? { actual_ancestor_opacity: 0 } : {}),
            semantic_groups: window.__observedTextGroups(node),
            font_family: textStyle.fontFamily, font_size: textStyle.fontSize,
            font_weight: textStyle.fontWeight, direction: textStyle.direction });
        }
        const editors = element.matches('input,textarea') ? [element] : [...element.querySelectorAll('input,textarea')];
        for (const [editorOrdinal, editor] of editors.entries()) {
          const content = editor.value || editor.placeholder;
          if (!content || !editor.getClientRects().length) continue;
          const editorStyle = getComputedStyle(editor);
          text.push({ content, editable: true, editor_ordinal: editorOrdinal, boxes: [],
            editor_text_role: editor.value ? 'value' : 'placeholder',
            bounds_source: 'pending Chromium DOMSnapshot textBoxes, never input bounding box',
            font_family: editorStyle.fontFamily, direction: editorStyle.direction,
            font_size: editorStyle.fontSize, font_weight: editorStyle.fontWeight });
        }
        const icons = [...element.querySelectorAll('[role="img"]')].map(icon => {
          const svg=icon.matches('svg')?icon:icon.querySelector('svg');
          if(!svg)throw new Error('formal icon has no actual SVG');
          return { identity:icon.getAttribute('aria-label') ?? '',source_kind:'svg',bounds:rect(svg.getBoundingClientRect()),markup:svg.outerHTML,
            view_box:svg.getAttribute('viewBox'), paths:[...svg.querySelectorAll('path')].map((part,ordinal)=>{
              let opacity=1;for(let ancestor=part;ancestor;ancestor=ancestor.parentElement)opacity*=Number(getComputedStyle(ancestor).opacity);
              const ancestry=[];for(let ancestor=part;ancestor;ancestor=ancestor.parentElement){
                const style=getComputedStyle(ancestor);ancestry.push({transform_attr:ancestor.getAttribute('transform'),
                  transform_css:style.transform,clip_path:style.clipPath,mask:style.maskImage,filter:style.filter});
                if(ancestor===svg)break;
              }
              return {ordinal,d:part.getAttribute('d'),fill:getComputedStyle(part).fill,opacity,ancestry,
                fill_rule:getComputedStyle(part).fillRule,stroke:getComputedStyle(part).stroke,
                fill_opacity:getComputedStyle(part).fillOpacity,transform:part.getAttribute('transform')};}) };
        });
        const tokens = {};
        if (identity === window.__request.definition.native.sample_id) {
          const padding = { left: parseFloat(computed.paddingLeft), top: parseFloat(computed.paddingTop),
            right: parseFloat(computed.paddingRight), bottom: parseFloat(computed.paddingBottom) };
          if ([computed.borderLeftWidth,computed.borderTopWidth,computed.borderRightWidth,computed.borderBottomWidth]
              .some(width => parseFloat(width) !== 0)) throw new Error('fixed sample wrapper has an undeclared border');
          tokens.sample_anchor = { source: 'fixed-web-wrapper', container: rect(bounds), padding,
            content: { x: bounds.x+padding.left, y: bounds.y+padding.top,
              width: bounds.width-padding.left-padding.right, height: bounds.height-padding.top-padding.bottom } };
          const roots = [...element.children].filter(child => !['STYLE','SCRIPT','LINK'].includes(child.tagName))
            .map(child => child.getBoundingClientRect()).filter(box => box.width > 0 && box.height > 0);
          if (!roots.length) throw new Error('sample has no actual content roots');
        }
        for (const name of ['color', 'backgroundColor', 'borderColor', 'borderWidth', 'borderRadius', 'padding', 'gap',
          'paddingInlineStart', 'paddingInlineEnd', 'fontFamily', 'fontSize', 'fontWeight', 'lineHeight', 'opacity', 'boxShadow', 'direction', 'overflow'])
          tokens[name] = ['backgroundColor','borderColor','borderWidth','borderRadius','boxShadow'].includes(name) ? paintComputed[name] : computed[name];
        tokens.paint_owner = {tag:paintOwner.tagName,class_name:paintOwner.className,bounds:rect(paintOwner.getBoundingClientRect()),source:'actual paint-bearing selector/affix/control'};
        tokens.pseudo_before = { content: getComputedStyle(element, '::before').content,
          background: getComputedStyle(element, '::before').backgroundColor };
        let clip = { x: 0, y: 0, width: innerWidth, height: innerHeight };
        for (let parent = element.parentElement; parent; parent = parent.parentElement) {
          const style = getComputedStyle(parent);
          if (/(hidden|clip|scroll|auto)/.test(style.overflow + style.overflowX + style.overflowY)) {
            const bounds = parent.getBoundingClientRect();
            const x = Math.max(clip.x, bounds.x), y = Math.max(clip.y, bounds.y);
            clip = { x, y, width: Math.max(0, Math.min(clip.x + clip.width, bounds.right) - x),
              height: Math.max(0, Math.min(clip.y + clip.height, bounds.bottom) - y) };
          }
        }
        result.push({ identity, key: '', bounds: rect(bounds), clip,
          scroll: { x: element.scrollLeft, y: element.scrollTop, width: element.scrollWidth, height: element.scrollHeight,
            document_offset: window.scrollY },
          state, text, icons, tokens, owner_generation: r.generation(), scene_revision: r.revision() });
      }
      return { targets: result, callbacks: [...r.callbacks], revision: r.revision(),
        focus: window.__reference.semantic(document.activeElement),
        controls: Object.fromEntries(Object.entries(controls).map(([id, c]) => [id, { value: c.value, proposed_value: c.proposed_value }])) };
    }, targets);
    const documentNode = await cdp.send('DOM.getDocument', { depth: -1, pierce: true });
    async function semanticNode(identity) {
      // Resolve the same real element used by geometry/input, including popup
      // aliases. No synthetic data-testid or detached observation node is made.
      const result = await cdp.send('Runtime.evaluate', {
        expression: 'window.__reference.element(' + JSON.stringify(identity) + ')',
        objectGroup: 'reference-checkpoint-nodes' });
      expect(result.result.objectId, 'semantic font owner is absent: ' + identity);
      try { return await cdp.send('DOM.requestNode', { objectId: result.result.objectId }); }
      finally { await cdp.send('Runtime.releaseObject', { objectId: result.result.objectId }); }
    }
    // DOM Range cannot address an input's UA shadow text. Chromium's layout
    // text boxes are actual shaped runs with UTF-16 ranges; never substitute
    // the input/control rectangle or estimate a canvas advance.
    // The locked Chromium captureSnapshot omits UA-shadow layout text. The
    // explicit UA-shadow snapshot exposes its real inline text boxes instead.
    const layoutSnapshot = await cdp.send('DOMSnapshot.getSnapshot', {
      computedStyleWhitelist: ['visibility'], includeUserAgentShadowTree: true });
    const editorObservations = new Map();
    for (const target of observed.targets) {
      const editable = target.text.filter(t => t.editable && t.content);
      if (editable.length) {
        const owner = await semanticNode(target.identity);
        expect(owner.nodeId, 'editable semantic owner missing');
        const ownerNode = await cdp.send('DOM.describeNode', { nodeId: owner.nodeId });
        const isEditor = ['INPUT', 'TEXTAREA'].includes(ownerNode.node.nodeName);
        const children = isEditor ? [owner.nodeId] :
          (await cdp.send('DOM.querySelectorAll', { nodeId: owner.nodeId, selector: 'input,textarea' })).nodeIds;
        for (const text of editable) {
          const nodeId = children[text.editor_ordinal];
          expect(nodeId, 'editable DOM input missing');
          const editor = isEditor ? ownerNode.node : (await cdp.send('DOM.describeNode', { nodeId })).node;
          const key = editor.backendNodeId;
          if (!editorObservations.has(key)) editorObservations.set(key, await editorSnapshot(editor));
          const { boxes, runs, semanticGroups, fullText } = editorObservations.get(key);
          if (!boxes.length && text.editor_text_role === 'placeholder') {
            // The attribute merely identifies a possible source. A hidden UA
            // placeholder has no text evidence and must not become a row.
            target.text = target.text.filter(row => row !== text);
            continue;
          }
          expect(boxes.length > 0 && fullText === text.content,
            'editable layout text differs from observed editor content: ' + target.identity);
          text.boxes = boxes;
          text.layout_runs = runs;
          text.semantic_groups = semanticGroups;
          text.bounds_source = 'Chromium DOMSnapshot.getSnapshot actual UA-shadow inlineTextNodes';
        }
      }
    }

    async function editorSnapshot(editor) {
        const boxes = [], runs = [], semanticGroups = [];
        const groupedNodes = new Set();
        let byteOffset = 0;
        const rootIndex = layoutSnapshot.domNodes.findIndex(node => node.backendNodeId === editor.backendNodeId);
        expect(rootIndex >= 0, 'editable UA-shadow snapshot owner missing');
        const descendants = new Set();
        const visit = index => {
          expect(!descendants.has(index), 'editable UA-shadow snapshot tree repeats a node');
          descendants.add(index);
          for (const child of layoutSnapshot.domNodes[index].childNodeIndexes ?? []) visit(child);
        };
        visit(rootIndex);
        for (const layout of layoutSnapshot.layoutTreeNodes) {
          if (!descendants.has(layout.domNodeIndex) || !layout.layoutText) continue;
          const style = layoutSnapshot.computedStyles[layout.styleIndex]?.properties ?? [];
          if (style.some(property => property.name === 'visibility' && property.value === 'hidden')) continue;
          if (!groupedNodes.has(layout.domNodeIndex)) {
            groupedNodes.add(layout.domNodeIndex);
            const backendNodeId = layoutSnapshot.domNodes[layout.domNodeIndex].backendNodeId;
            const resolved = await cdp.send('DOM.resolveNode', { backendNodeId });
            expect(resolved.object.objectId, 'actual UA-shadow Text node cannot be resolved');
            try {
              const actual = await cdp.send('Runtime.callFunctionOn', { objectId: resolved.object.objectId,
                functionDeclaration: observedTextGroups.toString(), returnByValue: true });
              expect(!actual.exceptionDetails && Array.isArray(actual.result.value), 'actual UA Range glyph boxes unavailable');
              semanticGroups.push(...actual.result.value.map(group => ({ ...group,
                byte_begin: group.byte_begin+byteOffset, byte_end: group.byte_end+byteOffset })));
              byteOffset += Buffer.byteLength(layout.layoutText,'utf8');
            } finally { await cdp.send('Runtime.releaseObject', { objectId: resolved.object.objectId }); }
          }
          for (const inline of layout.inlineTextNodes ?? []) {
            boxes.push(inline.boundingBox);
            runs.push({ content: layout.layoutText, start: inline.startCharacterIndex,
              length: inline.numCharacters, unit: 'UTF-16' });
          }
        }
        const fullText = [...new Set(runs.map(run => run.content))].join('');
        return { boxes, runs, semanticGroups, fullText };
    }
    for (const target of observed.targets) {
      // Ask Chromium which actual faces painted this target; computed CSS alone is not font provenance.
      const node = await semanticNode(target.identity);
      expect(node.nodeId, 'semantic actual font owner missing: ' + target.identity);
      {
        const runs = await platformFontRuns(cdp, node.nodeId, provenance.actual_font_sources,
          target.text.some(run => !run.zero_clip && !run.hidden_visibility && run.actual_ancestor_opacity !== 0 && run.content.trim()));
        target.tokens.font_runs = runs;
        target.tokens.platform_fonts = runs.flatMap(run => run.sources);
      }
    }
    return observed;
  }

  for (const action of definition.actions) {
    expect(action.time_us >= lastTimestamp, 'action clock regressed');
    if (action.time_us > lastTimestamp) await page.clock.runFor((action.time_us - lastTimestamp) / 1000);
    lastTimestamp = action.time_us;
    await page.evaluate(action => window.__reference.step(action.step, action.time_us), action);
    const before = await page.evaluate(() => window.__inputLog.length);
    const beforeEffects = await page.evaluate(target => {
      const element = window.__reference.element(target);
      return { callbacks: window.__reference.callbacks.length, focused: document.activeElement?.getAttribute('data-testid') ?? '',
        value: element?.value ?? null, scrollX: element?.scrollLeft ?? 0, scrollY: element?.scrollTop ?? 0,
        viewportScrollX: scrollX, viewportScrollY: scrollY };
    }, action.target);
    const parameters = action.parameters;
    let hit = '', consumed = false, sent = false;
    const pointer = ['pointer-move', 'pointer-down', 'pointer-up'].includes(action.kind);
    if (pointer || action.kind === 'wheel') {
      const rect = await targetRect(action.target, Boolean(action.preconditions.allow_hidden_saved));
      const inputRect = action.kind === 'wheel' ? { x: Math.max(0, rect.x), y: Math.max(0, rect.y),
        width: Math.max(0, Math.min(fixture.viewport.width, rect.x + rect.width) - Math.max(0, rect.x)),
        height: Math.max(0, Math.min(fixture.viewport.height, rect.y + rect.height) - Math.max(0, rect.y)) } : rect;
      expect(inputRect.width > 0 && inputRect.height > 0, 'no visible wheel/pointer target intersection');
      const x = inputRect.x + inputRect.width * (parameters.x_fraction ?? 0.5);
      const y = inputRect.y + inputRect.height * (parameters.y_fraction ?? 0.5);
      expect(x >= 0 && y >= 0 && x < fixture.viewport.width && y < fixture.viewport.height,
        'pointer/wheel target is outside the visible viewport');
      await page.mouse.move(x, y);
      pointerPosition = { x, y };
      hit = await page.evaluate(({ x, y }) => window.__reference.semantic(document.elementFromPoint(x, y)), { x, y });
      if (action.kind === 'pointer-down') {
        await page.mouse.down({ button: parameters.button === 'primary' ? 'left' : 'right' });
        pointerButtons.add(parameters.button);
      }
      if (action.kind === 'pointer-up') {
        await page.mouse.up({ button: parameters.button === 'primary' ? 'left' : 'right' });
        pointerButtons.delete(parameters.button);
      }
      if (action.kind === 'wheel') {
        await page.evaluate(() => {
          window.__pendingWheelReceipt = new Promise(resolve => window.addEventListener('wheel', event =>
            resolve({ trusted: event.isTrusted }), { once: true, capture: true }));
        });
        await page.mouse.wheel(parameters.delta_x, parameters.delta_y);
        let timer;
        try {
          await Promise.race([page.evaluate(() => window.__pendingWheelReceipt), new Promise((_, reject) => {
            timer = setTimeout(() => reject(new Error('wheel delivery receipt timeout')), 5000);
          })]);
        } finally { clearTimeout(timer); }
      }
      sent = true;
    } else if (action.kind === 'key-down' || action.kind === 'key-up') {
      await targetRect(action.target, Boolean(action.preconditions.allow_hidden_saved));
      hit = await page.evaluate(() => window.__reference.semantic(document.activeElement));
      const names = { control: 'Control', shift: 'Shift', alt: 'Alt', meta: 'Meta' };
      const key = parameters.key === 'Space' ? ' ' : parameters.key;
      if (action.kind === 'key-down') {
        for (const modifier of parameters.modifiers) await page.keyboard.down(names[modifier]);
        await page.keyboard.down(key);
      } else {
        await page.keyboard.up(key);
        for (const modifier of [...parameters.modifiers].reverse()) await page.keyboard.up(names[modifier]);
      }
      sent = true;
    } else if (action.kind === 'text-commit') {
      await targetRect(action.target);
      hit = await page.evaluate(() => window.__reference.semantic(document.activeElement));
      expect(hit === action.target || hit === action.target.replace(/\.input$/, ''), 'text input target is not focused');
      await page.keyboard.insertText(parameters.text);
      sent = true;
    } else if (action.kind === 'external-props') {
      expect(Object.keys(parameters.values).length === 1 && ['accept', 'reject'].includes(parameters.values.parent_policy), 'unsupported external props');
      await page.evaluate(values => window.__reference.external(values), parameters.values);
      hit = action.target; sent = true; consumed = true;
    } else if (action.kind === 'advance-clock') {
      expect(parameters.to_us >= lastTimestamp, 'clock target regressed');
      await page.clock.runFor((parameters.to_us - lastTimestamp) / 1000);
      lastTimestamp = parameters.to_us; hit = action.target; sent = true; consumed = true;
    } else if (action.kind === 'checkpoint') {
      const declaration = definition.checkpoints.find(item => item.step === action.step);
      expect(Boolean(declaration), 'missing checkpoint declaration');
      await paint();
      settledInputs = await page.evaluate(step => window.__reference.consumedInputs(step).actual_inputs, action.step);
      const observed = await snapshot(declaration.targets);
      const paintIdentities = await page.evaluate(() => {
        const controls=Object.keys(window.__reference.controls());
        return [window.__request.definition.native.sample_id,...controls,...controls.map(id=>id+'.popup')];
      });
      async function captureCurrent(revision, pngPath, captureNonce, captureSequence) {
        const focusControl=async geometry=>{
          const cache=geometry.popup?clippedFocusControls:compositedFocusControls;
          const key=JSON.stringify(geometry);
          if (!cache.has(key)) {
            if (geometry.popup && cache.size>=8) return null;
            cache.set(key,await renderFocusControl(browser,fixture.viewport,geometry));
          }
          return cache.get(key);
        };
        const observePaint = () => observePaintStack(cdp,paintIdentities,{nonce,step:action.step,
          revision,viewport:realRAF,compositorLayers,focusControl});
        const paintStack=await observePaint();
        if (fixture.viewport.dpr===1.5) collectInlineSvgSources(paintStack.layers,inlineSvgSources);
        const {width,height,dpr}=fixture.viewport;
        const shadowSurfaces=paintStack.layers.filter(layer=>{
          const group=layer.isolated_shadow_group;
          if (dpr!==1.5 || !group?.white_fill_command) return false;
          const {x,y,width:w,height:h}=group.bounds;
          const surface=group.compositor_bounds;
          return Object.values(group.bounds).every(v=>Number.isInteger(v*dpr)) && group.radius>0 &&
            2*group.radius<Math.min(w,h) && x>=0 && y>=0 && x+w<=width && y+h<=height &&
            [surface.x,surface.y].some(v=>!Number.isInteger(v*dpr));
        });
        const sources=new Map(shadowSurfaces.map(layer=>[layer.isolated_shadow_group.layer_id,
          layer.isolated_shadow_group.compositor_bounds]));
        const {png:screenshot,placements}=await captureRasterPlacements(cdp,fixture.viewport,sources,
          ()=>page.screenshot({path:path.join(output,pngPath),animations:'allow',caret:'initial',scale:'device',timeout:5000}));
        expect(paintStack.snapshot_digest === (await observePaint()).snapshot_digest,
          'actual DOM paint stack changed across screenshot');
        for (const layer of shadowSurfaces) {
          const group=layer.isolated_shadow_group;
          const placement=placements.get(group.layer_id);
          if (!placement || !placement.translation.some(v=>v!==0)) continue;
          const geometry={caster:group.bounds,radius:group.radius,shadow:layer.style['box-shadow'],placement};
          const bindControl=async (target,input)=>{
            const key=JSON.stringify(input);
            if (!compositedShadowControls.has(key) && compositedShadowControls.size<16) {
              compositedShadowControls.set(key,await renderCompositedShadowControl(browser,fixture.viewport,input));
            }
            if (compositedShadowControls.get(key)) {
              group.raster_placement=placement;
              target.placed_shadow_control=compositedShadowControls.get(key);
            }
          };
          await bindControl(group,geometry);
          for (const child of paintStack.layers) {
            const outline=child.opaque_outline_surface;
            if (outline?.popup_backdrop?.node!==layer.backend_node_id || outline.layer_id!==group.layer_id) continue;
            const {radius,stroke,color}=outline.geometry;
            await bindControl(outline,{...geometry,outline:{bounds:outline.bounds,radius,stroke,color,
              shadow:child.style['box-shadow']}});
          }
        }
        for (const layer of paintStack.layers) {
          const outline=layer.opaque_outline_surface;
          if (!outline || [...outlineSources.values()].filter(value=>value.shadow===outline.geometry.shadow).length>=16)
            continue;
          const input={...outline.geometry,
            ...(outline.composited_placement?{composited_placement:outline.composited_placement}:{}),
            ...(outline.root_surface?{root_surface:true}:{}),
            ...(outline.popup_backdrop?{opaque_backdrop:true}:{}),
            ...(outline.clear_backdrop?{clear_surface:true}:{}),
            ...(outline.clear_backdrop?.placement?{clear_placement:outline.clear_backdrop.placement}:{})};
          outlineSources.set(JSON.stringify(input),input);
        }
        expect(screenshot.readUInt32BE(16) === Math.round(fixture.viewport.width * fixture.viewport.dpr), 'capture width/DPR mismatch');
        expect(screenshot[24] === 8 && [2, 6].includes(screenshot[25]), 'unsupported PNG channel encoding');
        expect(screenshot.readUInt32BE(20) === Math.round(fixture.viewport.height * fixture.viewport.dpr), 'capture height/DPR mismatch');
        const capture = { path: pngPath, sha256: hash(screenshot), nonce: captureNonce, checkpoint: action.step,
          scene_revision: revision, width: screenshot.readUInt32BE(16), height: screenshot.readUInt32BE(20),
          dpr: fixture.viewport.dpr, fence_completed: true, framebuffer_format: screenshot[25] === 2 ? 'PNG RGB8' : 'PNG RGBA8',
          channel_order: 'RGBA', alpha: screenshot[25] === 2 ? 'opaque' : 'straight', color_profile: 'sRGB-SDR' };
        return { capture, paint_stack:{...paintStack,
          capture_binding:{run_nonce:nonce,capture_nonce:captureNonce,checkpoint:action.step,
            scene_revision:revision,sequence:captureSequence,capture_sha256:capture.sha256}},
          paint_receipt: { nonce: captureNonce, step: action.step, sequence: captureSequence, sha256: capture.sha256,
            fresh_readback: true, completion: 'Chromium screenshot Promise resolved; not a native GPU fence' } };
      }
      const prefix = 'capture-' + sequence++;
      const primary = await captureCurrent(observed.revision, prefix + '.png', nonce, sequence);
      const sample = observed.targets.find(t => t.identity === definition.native.sample_id);
      const tiles = [];
      if (sample.bounds.height > fixture.viewport.height * .75) {
        const camera = await page.evaluate(() => ({ offset: window.scrollY, focus: window.__reference.instance(document.activeElement) }));
        const passivePointer = pointerButtons.size === 0 ? pointerPosition : undefined;
        if (passivePointer) {
          // Keep camera-only views free of hover changes caused by scrolling beneath the pointer.
          await page.mouse.move(-1, -1);
        }
        const beginning = camera.offset + sample.bounds.y - 20;
        const stride = 2 * Math.floor(fixture.viewport.height * .625 / 2);
        for (let ordinal = 0; ordinal < 8; ++ordinal) {
          await page.evaluate(top => window.scrollTo({top,behavior:'instant'}), beginning + ordinal*stride);
          await paint();
          const view = await snapshot([definition.native.sample_id]);
          const target = view.targets[0];
          expect(view.callbacks.length === observed.callbacks.length, 'context capture dispatched a browser callback');
          const offset = await page.evaluate(() => window.scrollY);
          const tileNonce = nonce + '-tile-' + sequence + '-' + ordinal;
          const name = prefix + '-tile-' + ordinal;
          const tile = { ordinal, offset, target,
            ...await captureCurrent(view.revision, name + '.png', tileNonce, ordinal+1) };
          const evidencePath = name + '.json';
          const evidence = Buffer.from(JSON.stringify(tile), 'utf8');
          fs.writeFileSync(path.join(output, evidencePath), evidence, { flag: 'wx' });
          tiles.push({ path: evidencePath, sha256: hash(evidence), bytes: evidence.length, capture: tile.capture });
          if (target.bounds.y + target.bounds.height + 6 <= fixture.viewport.height) break;
        }
        await page.evaluate(top => window.scrollTo({top,behavior:'instant'}), camera.offset);
        if (passivePointer) {
          await page.mouse.move(passivePointer.x, passivePointer.y);
        }
        await paint();
        expect(await page.evaluate(cam => window.scrollY === cam.offset &&
          window.__reference.instance(document.activeElement) === cam.focus, camera),
          'context capture did not restore the browser camera and focus');
      }
      completedCheckpoints.push(action.step);
      record('checkpoint', action.step, { effective_inputs: effective, targets: observed.targets, callbacks: observed.callbacks,
        state: { focused: observed.focus, controls: observed.controls }, captures: [primary.capture],
        resources: { actual_inputs: settledInputs, paint_stack: primary.paint_stack, paint_receipt: primary.paint_receipt,
          ...(tiles.length ? {context_tiles:tiles} : {}),
          animations: await page.evaluate(() => document.getAnimations().map(a => ({ currentTime: a.currentTime,
            playState: a.playState, timing: a.effect?.getTiming(), id: a.id }))) } });
      hit = action.target; sent = true; consumed = true;
    } else if (action.kind === 'navigate') {
      expect(parameters.route === 'unmount', 'only explicit unmount navigation is implemented by reference adapter');
      await page.evaluate(() => window.__reference.unmount());
      sent = true; consumed = true; hit = action.target;
    } else fail('unsupported Web action: ' + action.kind);
    await paint();
    if (action.kind !== 'checkpoint') settledInputs = await page.evaluate(step => window.__reference.consumedInputs(step).actual_inputs, action.step);
    const inputs = await page.evaluate(before => window.__inputLog.slice(before), before);
    if (['pointer-move', 'pointer-down', 'pointer-up', 'key-down', 'key-up', 'text-commit', 'wheel'].includes(action.kind)) {
      const eventType = { 'pointer-move': 'pointermove', 'pointer-down': 'pointerdown', 'pointer-up': 'pointerup',
        'key-down': 'keydown', 'key-up': 'keyup', 'text-commit': 'beforeinput', wheel: 'wheel' }[action.kind];
      expect(inputs.some(event => event.type === eventType && event.trusted), 'input not executed/trusted: ' + action.step);
      const after = await page.evaluate(target => {
        const element = window.__reference.element(target);
        return { callbacks: window.__reference.callbacks.length, focused: document.activeElement?.getAttribute('data-testid') ?? '',
          value: element?.value ?? null, scrollX: element?.scrollLeft ?? 0, scrollY: element?.scrollTop ?? 0,
        viewportScrollX: scrollX, viewportScrollY: scrollY };
      }, action.target);
      consumed = inputs.some(event => event.defaultPrevented) || JSON.stringify(beforeEffects) !== JSON.stringify(after);
    }
    completedSteps.push(action.step);
    record('receipt', action.step, { receipt: { dispatched: sent, hit, consumed, layer: action.layer },
      resources: { input_events: inputs, actual_inputs: settledInputs, actual_initial_inputs: effective.actual_initial_inputs }, callbacks: await page.evaluate(() => [...window.__reference.callbacks]) });
    expect(errors.length === 0, errors.join('\n'));
  }
  expect(completedSteps.length === definition.actions.length, 'incomplete action execution');
  expect(completedCheckpoints.length === definition.checkpoints.length, 'incomplete checkpoint execution');
  const finalCallbacks=await page.evaluate(() => [...window.__reference.callbacks]);
  const outlineControls=await renderOpaqueOutlineControls(browser,fixture.viewport,outlineSources);
  const inlineSvgControls=await renderInlineSvgControls(browser,fixture.viewport,inlineSvgSources);
  record('complete', '', { effective_inputs: effective, callbacks: finalCallbacks,
    resources: { network, isolated_context: true, desktop_fallback: false, source_identity_verified: true,
      ...(outlineControls.length ? {opaque_outline_controls:outlineControls} : {}),
      ...(inlineSvgControls.length ? {inline_svg_controls:inlineSvgControls} : {}),
      actual_inputs: settledInputs, actual_initial_inputs: effective.actual_initial_inputs } });
} catch (error) {
  fs.writeFileSync(path.join(output, 'error.json'), JSON.stringify({ error: String(error.stack ?? error), network, errors }, null, 2));
  process.stderr.write(String(error.stack ?? error) + '\n');
  process.exitCode = 4;
} finally {
  await context?.close().catch(() => {});
  await browser?.close().catch(() => {});
  await new Promise(resolve => server ? server.close(resolve) : resolve());
  await new Promise(resolve => outputStream.end(resolve));
}
