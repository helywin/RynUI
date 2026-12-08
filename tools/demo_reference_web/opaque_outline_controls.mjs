import crypto from 'node:crypto';

const MAX_CONTROLS=16;
const MAX_INLINE_SVG_CONTROLS=32;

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

export function collectInlineSvgSources(layers, sources) {
  const nodes=new Map(layers.map(row=>[row.backend_node_id,row]));
  const pathCount=new Map();
  for (const row of layers) {
    if (row.node_name.toLowerCase()==='path') pathCount.set(row.ancestry[1],(pathCount.get(row.ancestry[1])??0)+1);
  }
  for (const row of layers) {
    if (sources.size>=MAX_INLINE_SVG_CONTROLS) break;
    const fill=row.style.fill?.match(/^rgba\(0, 0, 0, (\d*\.?\d+)\)$/);
    if (row.node_name.toLowerCase()!=='path' || !fill || row.style.stroke!=='none' ||
        row.style.opacity!=='1' || row.style['fill-opacity']!=='1') continue;
    const svg=nodes.get(row.ancestry[1]);
    const icon=nodes.get(row.ancestry[2]);
    const bounds=svg?.actual?.bounds,path=row.actual?.attributes?.d;
    const view_box=svg?.actual.attributes?.viewBox;
    const label=icon?.actual?.attributes?.['aria-label'];
    const fill_rule=row.style['fill-rule'];
    const opacity=Number(fill[1]);
    if (svg?.node_name.toLowerCase()!=='svg' || pathCount.get(svg.backend_node_id)!==1 ||
        icon?.actual?.attributes?.role!=='img' || !/^[a-z0-9-]{1,64}$/.test(label) ||
        !bounds || bounds.width!==bounds.height || !Number.isInteger(bounds.width) ||
        bounds.width<=0 || bounds.width*1.5>128 || ![bounds.x,bounds.y].every(value=>Number.isInteger(value*6)) ||
        typeof path!=='string' || path.length===0 || path.length>4096 || typeof view_box!=='string' || view_box.length>64 ||
        !['nonzero','evenodd'].includes(fill_rule) || !(0<opacity && opacity<1)) continue;
    const transformed=[row,svg,icon].some(node=>node.actual.attributes?.transform ||
      node.style.transform!=='none' || node.style['clip-path']!=='none' || node.style.filter!=='none' ||
      node.composition_group_path.some(group=>group.opacity!=='1'));
    if (transformed) continue;
    // Two CSS pixels are exactly three device pixels at this capture scale.
    const offset=[bounds.x,bounds.y].map(value=>value-2*Math.floor(value/2));
    const source={label,path,view_box,fill_rule,opacity,size:bounds.width,offset,
      ...(row.isolated_svg_surface?{isolated:true}:{})};
    const key=JSON.stringify({...source,offset:offset.map(value=>Math.round(value*6)%4)});
    if (!sources.has(key)) sources.set(key,source);
  }
}

export async function renderInlineSvgControls(browser, viewport, sources) {
  if (sources.size===0 || viewport.dpr!==1.5) return [];
  const {dpr}=viewport;
  const context=await browser.newContext({viewport:{width:viewport.width,height:viewport.height},deviceScaleFactor:dpr,
    serviceWorkers:'block',acceptDownloads:false,colorScheme:'light'});
  try {
    await context.route('**/*',route=>route.abort());
    const page=await context.newPage();
    let layers=[];
    const cdp=[...sources.values()].some(source=>source.isolated)?await context.newCDPSession(page):null;
    if (cdp) {
      cdp.on('LayerTree.layerTreeDidChange',event=>{if (event.layers) layers=event.layers;});
      await cdp.send('LayerTree.enable');
    }
    const controls=[];
    for (const source of sources.values()) {
      const {path,view_box,fill_rule,opacity,size,offset,isolated}=source;
      const anchor={x:92,y:50};
      const left=anchor.x+offset[0],top=anchor.y+offset[1];
      const [width,height]=offset.map(value=>2*Math.ceil((size+value)/2));
      const svgMarkup='<svg><path/></svg>';
      const placement=isolated?`left:${left}px;top:${top}px;width:${size}px;height:${size}px;transform:translateZ(0)`:'';
      await page.setContent(`<style>html,body{margin:0;background:white}svg,#surface{position:absolute}
        #surface{${placement}}</style>${isolated?`<div id="surface">${svgMarkup}</div>`:svgMarkup}`);
      await page.locator('svg').evaluate((svg,values)=>{
        svg.style.left=`${values.left}px`;
        svg.style.top=`${values.top}px`;
        svg.setAttribute('width',values.size);
        svg.setAttribute('height',values.size);
        svg.setAttribute('viewBox',values.view_box);
        const shape=svg.firstElementChild;
        shape.setAttribute('fill',`rgba(0,0,0,${values.opacity})`);
        shape.setAttribute('fill-rule',values.fill_rule);
        shape.setAttribute('d',values.path);
      },{left:isolated?0:left,top:isolated?0:top,size,view_box,fill_rule,opacity,path});
      const bounds=await page.locator('svg').boundingBox();
      const [fill,rule]=await page.locator('path').evaluate(node=>{
        const style=getComputedStyle(node);
        return [style.fill,style.fillRule];
      });
      if (bounds?.x!==left || bounds.y!==top || bounds.width!==size || bounds.height!==size ||
          fill!==`rgba(0, 0, 0, ${opacity})` || rule!==fill_rule) {
        throw new Error('independent inline SVG has different geometry or paint');
      }
      const capture={scale:'device',animations:'disabled',caret:'hide',timeout:5000};
      if (isolated) {
        await page.screenshot(capture);
        const surface=await readCompositedBounds(cdp,layers,'#surface');
        if (surface?.x!==left || surface.y!==top || surface.width!==size || surface.height!==size) {
          throw new Error('independent inline SVG lost its composited surface');
        }
      }
      const png=await page.screenshot({...capture,clip:{...anchor,width,height}});
      if (png[24]!==8 || png[25]!==2 || png.readUInt32BE(16)!==width*dpr ||
          png.readUInt32BE(20)!==height*dpr || png.length>32768) {
        throw new Error('independent inline SVG aperture differs');
      }
      controls.push({...source,source:'independent Chromium inline SVG',png:png.toString('base64'),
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
    const cdp=[...sources.values()].some(source=>source.composited_placement || source.clear_placement)?
      await context.newCDPSession(page):null;
    if (cdp) {
      cdp.on('LayerTree.layerTreeDidChange',event=>{if (event.layers) layers=event.layers;});
      await cdp.send('LayerTree.enable');
    }
    const controls=[];
    for (const {root_surface,opaque_backdrop,clear_surface,clear_placement:clearPlacement,...geometry} of sources.values()) {
      const {width:w,height:h,radius,stroke,color,shadow,composited_placement:placement,
        layout_offset:offset,layout_clip:parentClip}=geometry;
      const isolated=!root_surface && !opaque_backdrop && !placement && !clearPlacement && !offset;
      const boxShadow=shadow?'rgba(0, 0, 0, 0.02) 0px 2px 0px 0px':'none';
      const apertureHeight=h+(shadow?2:0);
      const scroll=placement?Math.max(0,placement.y-anchorY):0;
      const left=placement?anchorX+placement.x:anchorX+(offset?.[0]??0);
      const top=placement?placement.y-scroll:anchorY+(offset?.[1]??0);
      if (left+w>=width || top+apertureHeight>=height) continue;
      const edge=`border:${stroke}px solid rgb(${color.join(',')});background:white;`;
      const [leadingX,leadingY]=placement?.leading_offset??[0,0];
      const clearLeft=clearPlacement?left-clearPlacement.x:0;
      const clearTop=clearPlacement?top-clearPlacement.y:0;
      const layer=placement? `<div id="outline-layer" style="left:${anchorX}px;top:0;width:${placement.width}px;
        height:${placement.height}px;transform:translateZ(0)"><div style="left:${leadingX}px;top:${leadingY}px;width:${placement.leading[0]}px;
        height:${placement.leading[1]}px;border-radius:${placement.leading[2]}px;${edge}"></div>`:clearPlacement?
        `<div id="outline-layer" style="left:${clearLeft}px;top:${clearTop}px;width:${clearPlacement.width}px;
          height:${clearPlacement.height}px;transform:translateZ(0)">`:parentClip?
        `<div style="left:${left+parentClip.x}px;top:${top+parentClip.y}px;width:${parentClip.width}px;
          height:${parentClip.height}px;border-radius:${parentClip.radius}px;background:white;overflow:hidden">`:'';
      const localX=placement?.x??clearPlacement?.x??(parentClip?-parentClip.x:left);
      const localY=placement?.y??clearPlacement?.y??(parentClip?-parentClip.y:top);
      await page.setContent(`<style>html,body{margin:0;background:${clear_surface?'transparent':'white'}}body{height:${height+scroll}px}
        div{box-sizing:border-box;position:absolute}#outline{left:${localX}px;top:${localY}px;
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
      const capture={scale:'device',animations:'disabled',caret:'hide',timeout:5000,omitBackground:!!clear_surface};
      const measuredPlacement=placement??clearPlacement;
      if (measuredPlacement) {
        // Observe the full viewport layer before screenshot clipping changes its transform.
        await page.screenshot(capture);
        const measured=await readCompositedBounds(cdp,layers,'#outline-layer');
        if (measured?.x!==(placement?anchorX:clearLeft) || measured.y!==(placement?-scroll:clearTop) ||
            measured.width!==measuredPlacement.width || measured.height!==measuredPlacement.height) continue;
      }
      const clip=offset ? {x:anchorX,y:anchorY,width:2*Math.ceil((w+offset[0])/2),
        height:2*Math.ceil((apertureHeight+offset[1])/2)} : {x:left,y:top,width:w,height:apertureHeight};
      // Playwright's capture clip may change Blink's raster viewport. Retain
      // the complete independently rasterized frame for this physical crop.
      const fullViewport=offset || clearPlacement;
      const png=await page.screenshot(fullViewport?capture:{...capture,clip});
      const extent=fullViewport?viewport:clip;
      if (png[24]!==8 || png[25]!==(clear_surface?6:2) || png.readUInt32BE(16)!==Math.ceil(extent.width*dpr) ||
          png.readUInt32BE(20)!==Math.ceil(extent.height*dpr) || png.length>65536) {
        throw new Error('independent opaque outline RGB8 aperture differs');
      }
      controls.push({geometry,dpr,source:'independent Chromium composited outline',png:png.toString('base64'),
        ...(root_surface?{root_surface}:{}),
        ...(clear_surface?{clear_surface}:{}),
        ...(clearPlacement?{clear_placement:clearPlacement}:{}),
        ...(fullViewport?{aperture:Object.fromEntries(Object.entries(clip).map(([key,value])=>[key,value*dpr]))}:{}),
        sha256:crypto.createHash('sha256').update(png).digest('hex')});
    }
    return controls;
  } finally {
    await context.close();
  }
}
