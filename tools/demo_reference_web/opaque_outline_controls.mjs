import crypto from 'node:crypto';

const MAX_CONTROLS=16;

async function readCompositedBounds(cdp,layers,selector) {
  const {root}=await cdp.send('DOM.getDocument');
  const {nodeId}=await cdp.send('DOM.querySelector',{nodeId:root.nodeId,selector});
  const {node}=await cdp.send('DOM.describeNode',{nodeId});
  const matches=layers.filter(layer=>layer.backendNodeId===node.backendNodeId && layer.drawsContent &&
    layer.transform?.length===16 && layer.transform.every((value,index)=>index===12 || index===13 || value===(index%5===0?1:0)));
  if (matches.length!==1) return null;
  const layer=matches[0];
  return {x:layer.transform[12],y:layer.transform[13],width:layer.width,height:layer.height};
}

export function collectInlineSearchSources(layers, sources) {
  const nodes=new Map(layers.map(row=>[row.backend_node_id,row]));
  for (const row of layers) {
    if (row.node_name.toLowerCase()!=='path' || row.style.color!=='rgba(0, 0, 0, 0.88)') continue;
    const svg=nodes.get(row.ancestry[1]);
    const icon=nodes.get(row.ancestry[2]);
    const bounds=svg?.actual?.bounds,path=row.actual?.attributes?.d;
    if (svg?.node_name.toLowerCase()==='svg' && svg.actual.attributes?.viewBox==='64 64 896 896' &&
        icon?.actual?.attributes?.role==='img' && icon.actual.attributes['aria-label']==='search' &&
        bounds?.width===14 && bounds.height===14 && typeof path==='string' && path.length>0 && path.length<=4096) {
      const phase=[bounds.x,bounds.y].map(value=>Math.abs(value*1.5%1)*4);
      if ((phase[0]===0 && phase[1]===2) || (phase[0]===2 && phase[1]===0)) {
        const key=phase.join(',');
        if (!sources.has(key)) sources.set(key,{phase,path});
      }
    }
  }
}

export async function renderInlineSearchControls(browser, viewport, sources) {
  if (sources.size===0 || viewport.dpr!==1.5) return [];
  const context=await browser.newContext({viewport:{width:viewport.width,height:viewport.height},deviceScaleFactor:1.5,
    serviceWorkers:'block',acceptDownloads:false,colorScheme:'light'});
  try {
    await context.route('**/*',route=>route.abort());
    const page=await context.newPage();
    const controls=[];
    for (const {phase,path} of sources.values()) {
      const left=92+phase[0]/2,top=50+phase[1]/2;
      const width=14+phase[0],height=14+phase[1];
      await page.setContent(`<style>html,body{margin:0;background:white}svg{position:absolute;left:${left}px;top:${top}px;color:rgba(0,0,0,.88)}</style>`+
        '<svg width="14" height="14" viewBox="64 64 896 896"><path fill="currentColor"/></svg>');
      await page.locator('path').evaluate((node,d)=>node.setAttribute('d',d),path);
      const bounds=await page.locator('svg').boundingBox();
      if (bounds?.x!==left || bounds.y!==top || bounds.width!==14 || bounds.height!==14) {
        throw new Error('independent inline SVG has different geometry');
      }
      const png=await page.screenshot({clip:{x:92,y:50,width,height},scale:'device',
        animations:'disabled',caret:'hide',timeout:5000});
      if (png[24]!==8 || png[25]!==2 || png.readUInt32BE(16)!==width*1.5 ||
          png.readUInt32BE(20)!==height*1.5 || png.length>8192) {
        throw new Error('independent inline SVG aperture differs');
      }
      controls.push({source:'independent Chromium inline SVG',path,phase,png:png.toString('base64'),
        sha256:crypto.createHash('sha256').update(png).digest('hex')});
    }
    return controls;
  } finally {
    await context.close();
  }
}

export async function renderFocusControl(browser,viewport,{bounds,paint,popup,compositorBounds}) {
  const {x,y,width,height}=bounds;
  const surface=popup?.bounds??compositorBounds;
  const aperture={x:x-2,y:y-2,width:width+4,height:height+4};
  const {dpr}=viewport;
  if (dpr!==1.5 || ![...Object.values(bounds),...Object.values(surface)].every(Number.isInteger) ||
      !Object.values(aperture).every(value=>Number.isInteger(value*dpr)) ||
      aperture.x<0 || aperture.y<0 || aperture.x+aperture.width>viewport.width ||
      aperture.y+aperture.height>viewport.height || aperture.width*dpr>544 || aperture.height*dpr>80 ||
      x<surface.x || y<surface.y || x+width>surface.x+surface.width || y+height>surface.y+surface.height) return null;
  if (popup && (!Number.isInteger(popup.radius) || popup.radius<=1)) return null;
  const context=await browser.newContext({viewport:{width:viewport.width,height:viewport.height},deviceScaleFactor:dpr,
    serviceWorkers:'block',acceptDownloads:false,colorScheme:'light'});
  try {
    await context.route('**/*',route=>route.abort());
    const page=await context.newPage();
    let layers=[];
    const cdp=compositorBounds?await context.newCDPSession(page):null;
    if (cdp) {
      cdp.on('LayerTree.layerTreeDidChange',event=>{if (event.layers) layers=event.layers;});
      await cdp.send('LayerTree.enable');
    }
    const placement=popup?`background:white;overflow:hidden;border-radius:${popup.radius}px`:'transform:translateZ(0)';
    await page.setContent(`<style>html,body{margin:0;background:white}#surface,#focus{position:absolute;box-sizing:border-box}
      #surface{left:${surface.x}px;top:${surface.y}px;width:${surface.width}px;height:${surface.height}px;${placement}}
      #focus{left:${x-surface.x}px;top:${y-surface.y}px;width:${width}px;height:${height}px}
      </style><div id="surface"><div id="focus"></div></div>`);
    const focus=page.locator('#focus');
    const samePaint=await focus.evaluate((element,properties)=>{
      for (const [name,value] of Object.entries(properties)) element.style.setProperty(name,value);
      const style=getComputedStyle(element);
      return Object.entries(properties).every(([name,value])=>style.getPropertyValue(name)===value);
    },paint);
    const [surfaceBox,focusBox]=await Promise.all([page.locator('#surface').boundingBox(),focus.boundingBox()]);
    const same=(actual,expected)=>actual && Object.keys(expected).every(key=>actual[key]===expected[key]);
    if (!samePaint || !same(surfaceBox,surface) || !same(focusBox,bounds)) {
      throw new Error('independent focus control material or geometry differs');
    }
    const png=await page.screenshot({...(popup?{clip:aperture}:{}),scale:'device',
      animations:'disabled',caret:'hide',timeout:5000});
    const capture=popup?aperture:viewport;
    if (png[24]!==8 || png[25]!==2 || png.readUInt32BE(16)!==capture.width*dpr ||
        png.readUInt32BE(20)!==capture.height*dpr || png.length>65536) {
      throw new Error('independent focus RGB8 capture differs');
    }
    if (cdp) {
      const measured=await readCompositedBounds(cdp,layers,'#surface');
      if (!same(measured,compositorBounds)) return null;
      return {png:png.toString('base64'),compositorBounds:measured,width:capture.width*dpr,height:capture.height*dpr};
    }
    return {png:png.toString('base64')};
  } finally {
    await context.close();
  }
}

// Run after the official action stream, in an empty browser context. The only
// inputs are the independently observed solid colors and scalar geometry.
export async function renderOpaqueOutlineControls(browser,viewport,sources) {
  if (sources.size===0 || sources.size>2*MAX_CONTROLS || ![1,1.5].includes(viewport.dpr)) return [];
  const {dpr,width,height}=viewport;
  const anchorX=80,anchorY=40;
  const context=await browser.newContext({viewport:{width,height},deviceScaleFactor:dpr,
    serviceWorkers:'block',acceptDownloads:false,colorScheme:'light'});
  try {
    await context.route('**/*',route=>route.abort());
    const page=await context.newPage();
    let layers=[];
    const cdp=[...sources.values()].some(source=>source.composited_placement)?await context.newCDPSession(page):null;
    if (cdp) {
      cdp.on('LayerTree.layerTreeDidChange',event=>{if (event.layers) layers=event.layers;});
      await cdp.send('LayerTree.enable');
    }
    const controls=[];
    for (const geometry of sources.values()) {
      const {width:w,height:h,radius,stroke,color,shadow,composited_placement:placement}=geometry;
      const isolated=color[0]!==64 && !placement;
      const boxShadow=shadow?'rgba(0, 0, 0, 0.02) 0px 2px 0px 0px':'none';
      const apertureHeight=h+(shadow?2:0);
      const scroll=placement?Math.max(0,placement.y-anchorY):0;
      const left=placement?anchorX+placement.x:anchorX;
      const top=placement?placement.y-scroll:anchorY;
      if (left+w>=width || top+apertureHeight>=height) continue;
      const edge=`border:${stroke}px solid rgb(${color.join(',')});background:white;`;
      const layer=placement? `<div id="outline-layer" style="left:${anchorX}px;top:0;width:${placement.width}px;
        height:${placement.height}px;transform:translateZ(0)"><div style="left:0;top:0;width:${placement.leading[0]}px;
        height:${placement.leading[1]}px;border-radius:${placement.leading[2]}px;${edge}"></div>`:'';
      await page.setContent(`<style>html,body{margin:0;background:white}body{height:${height+scroll}px}
        div{box-sizing:border-box;position:absolute}#outline{left:${placement?.x??left}px;top:${placement?.y??top}px;
        width:${w}px;height:${h}px;${edge}border-radius:${radius}px;
        ${isolated?'transform:translateZ(0);':''}box-shadow:${boxShadow};}</style>${layer}<div id="outline"></div>${layer?'</div>':''}`);
      await page.evaluate(y=>scrollTo(0,y),scroll);
      const shape=page.locator('#outline');
      const rendered=await shape.boundingBox();
      if (rendered?.x!==left || rendered.y!==top || rendered.width!==w || rendered.height!==h) {
        throw new Error('independent opaque outline source has different geometry');
      }
      const actual=await shape.evaluate(element=>{
        const style=getComputedStyle(element);
        return {boxShadow:style.boxShadow,hasTransform:style.transform!=='none'};
      });
      if (actual.boxShadow!==boxShadow || actual.hasTransform!==isolated) {
        throw new Error('independent opaque outline lost its shadow or compositor transform');
      }
      const capture={scale:'device',animations:'disabled',caret:'hide',timeout:5000};
      if (placement) {
        // Observe the full viewport layer before screenshot clipping changes its transform.
        await page.screenshot(capture);
        const measured=await readCompositedBounds(cdp,layers,'#outline-layer');
        if (measured?.x!==anchorX || measured.y!==-scroll ||
            measured.width!==placement.width || measured.height!==placement.height) continue;
      }
      const png=await page.screenshot({...capture,clip:{x:left,y:top,width:w,height:apertureHeight}});
      if (png[24]!==8 || png[25]!==2 || png.readUInt32BE(16)!==Math.ceil(w*dpr) ||
          png.readUInt32BE(20)!==Math.ceil(apertureHeight*dpr) || png.length>65536) {
        throw new Error('independent opaque outline RGB8 aperture differs');
      }
      controls.push({geometry,dpr,source:'independent Chromium composited outline',png:png.toString('base64'),
        sha256:crypto.createHash('sha256').update(png).digest('hex')});
    }
    return controls;
  } finally {
    await context.close();
  }
}
