import crypto from 'node:crypto';

const MAX_TRACE_BYTES=8*1024*1024;
const MAX_CONTROL_BYTES=65536;
const rectFields=['x','y','width','height'];

function sameRect(left,right) {
  return left && right && rectFields.every(key=>left[key]===right[key]);
}

function rasterPlacement(layer, tiles, bounds, dpr) {
  const x=bounds.x*dpr, y=bounds.y*dpr;
  const screen=[dpr,0,0,x,0,dpr,0,y,0,0,1,0,0,0,0,1];
  if (layer.opacity!==1 || layer.bounds?.width!==bounds.width || layer.bounds?.height!==bounds.height ||
      !Array.isArray(layer.screen_space_transform) || !screen.every((v,i)=>v===layer.screen_space_transform[i]) ||
      tiles.length===0) return null;
  const {scale,translation}=tiles[0].raster_transform ?? {};
  if (!Array.isArray(scale) || !Array.isArray(translation) || scale.length!==2 || translation.length!==2 ||
      !scale.every(value=>value===dpr) || !translation.every(value=>Number.isFinite(value) && value>=0 && value<1) ||
      !tiles.every(tile=>tile.has_resource && tile.raster_transform?.scale?.every(v=>v===dpr) &&
        tile.raster_transform.translation?.every((v,i)=>v===translation[i]))) return null;
  return {bounds,scale,translation};
}

// Trace the actual screenshot operation. The viewport and active raster tiles
// can change while Chromium captures the device-sized image.
export async function captureRasterPlacements(cdp,viewport,sources,capture) {
  if (sources.size===0) return {png:await capture(),placements:new Map()};
  await cdp.send('Tracing.start',{transferMode:'ReturnAsStream',traceConfig:{includedCategories:[
    'cc','disabled-by-default-cc.debug']}});
  let png;
  let trace;
  try {
    png=await capture();
  } finally {
    const ended=new Promise(resolve=>cdp.once('Tracing.tracingComplete',resolve));
    await cdp.send('Tracing.end');
    trace=await ended;
  }
  const placements=new Map();
  if (!trace.stream) return {png,placements};
  try {
    if (trace.dataLossOccurred) return {png,placements};
    const chunks=[];
    let bytes=0;
    while (true) {
      const part=await cdp.send('IO.read',{handle:trace.stream,size:262144});
      const chunk=Buffer.from(part.data,part.base64Encoded?'base64':'utf8');
      bytes+=chunk.length;
      if (bytes>MAX_TRACE_BYTES) return {png,placements};
      chunks.push(chunk);
      if (part.eof) break;
    }
    const frames=JSON.parse(Buffer.concat(chunks)).traceEvents.filter(event=>event.name==='cc::LayerTreeHostImpl')
      .map(event=>event.args.snapshot).filter(frame=>frame.device_viewport_size.width===viewport.width*viewport.dpr &&
        frame.device_viewport_size.height===viewport.height*viewport.dpr);
    for (const [id,bounds] of sources) {
      const samples=frames.filter(frame=>frame.active_tree.layers.some(layer=>String(layer.layer_id)===id)).map(frame=>{
        const subject=frame.active_tree.layers.find(layer=>String(layer.layer_id)===id);
        const tiles=(frame.active_tiles ?? []).filter(tile=>String(tile.layer_id)===id);
        return rasterPlacement(subject,tiles,bounds,viewport.dpr);
      });
      const first=samples[0];
      if (first && samples.every(sample=>sample && sample.translation.every((v,i)=>v===first.translation[i]))) {
        placements.set(id,first);
      }
    }
    return {png,placements};
  } finally {
    await cdp.send('IO.close',{handle:trace.stream});
  }
}

export async function renderCompositedShadowControl(browser,viewport,{caster,radius,shadow,placement,outline}) {
  const surface=placement.bounds;
  const context=await browser.newContext({viewport:{width:viewport.width,height:viewport.height},
    deviceScaleFactor:viewport.dpr,serviceWorkers:'block',acceptDownloads:false,colorScheme:'light'});
  try {
    await context.route('**/*',route=>route.abort());
    const page=await context.newPage();
    const cdp=await context.newCDPSession(page);
    let layers=[];
    cdp.on('LayerTree.layerTreeDidChange',event=>{if (event.layers) layers=event.layers;});
    await cdp.send('LayerTree.enable');
    await page.setContent(`<style>html,body{margin:0;background:white}div{position:absolute;box-sizing:border-box}
      #surface{transform:translateZ(0)}#caster,#outline{background:white}
      #marker{position:absolute;left:45%;top:25%;font:12px sans-serif;color:white}</style>
      <div id="surface"><div id="caster">${outline?'<div id="outline">':''}<span id="marker">H</span>
      ${outline?'</div>':''}</div></div>`);
    const measured=await page.evaluate(({surface,caster,radius,shadow,outline})=>{
      const owner=document.querySelector('#surface');
      const body=document.querySelector('#caster');
      const position=(element,box,origin)=>Object.assign(element.style,{left:`${box.x-origin.x}px`,
        top:`${box.y-origin.y}px`,width:`${box.width}px`,height:`${box.height}px`});
      const actual=element=>{
        const style=getComputedStyle(element);
        return {bounds:element.getBoundingClientRect().toJSON(),shadow:style.boxShadow,radius:style.borderRadius,
          stroke:style.borderTopWidth,color:style.borderTopColor};
      };
      position(owner,surface,{x:0,y:0});
      position(body,caster,surface);
      Object.assign(body.style,{borderRadius:`${radius}px`,boxShadow:shadow});
      let nested=null;
      if (outline) {
        body.style.overflow='hidden';
        const child=document.querySelector('#outline');
        position(child,outline.bounds,caster);
        Object.assign(child.style,{borderRadius:`${outline.radius}px`,boxShadow:outline.shadow,
          border:`${outline.stroke}px solid rgb(${outline.color.join(', ')})`});
        nested=actual(child);
      }
      return {body:actual(body),surface:owner.getBoundingClientRect().toJSON(),nested,
        marker:document.querySelector('#marker').getBoundingClientRect().toJSON()};
    },{surface,caster,radius,shadow,outline});
    const markerBox=outline?.bounds ?? caster;
    const markerInset=(outline?.radius ?? radius)+(outline?.stroke ?? 0);
    if (!sameRect(measured.body.bounds,caster) || !sameRect(measured.surface,surface) ||
        measured.body.shadow!==shadow || measured.body.radius!==`${radius}px` ||
        measured.marker.x<=markerBox.x+markerInset || measured.marker.y<=markerBox.y+markerInset ||
        measured.marker.right>=markerBox.x+markerBox.width-markerInset ||
        measured.marker.bottom>=markerBox.y+markerBox.height-markerInset ||
        (outline && (!sameRect(measured.nested.bounds,outline.bounds) || measured.nested.shadow!==outline.shadow ||
          measured.nested.radius!==`${outline.radius}px` || measured.nested.stroke!==`${outline.stroke}px` ||
          measured.nested.color!==`rgb(${outline.color.join(', ')})`))) return null;
    // A real paint record containing text activates Chromium's tile pixel
    // alignment. The white glyph is fully inside the already-opaque caster.
    const options={type:'png',scale:'device',timeout:5000};
    await page.screenshot(options);
    const {root}=await cdp.send('DOM.getDocument');
    const {nodeId}=await cdp.send('DOM.querySelector',{nodeId:root.nodeId,selector:'#surface'});
    const {node}=await cdp.send('DOM.describeNode',{nodeId});
    const matches=layers.filter(layer=>layer.backendNodeId===node.backendNodeId && layer.drawsContent);
    if (matches.length!==1) return null;
    const id=matches[0].layerId;
    const {png,placements}=await captureRasterPlacements(cdp,viewport,new Map([[id,surface]]),()=>page.screenshot(options));
    if (JSON.stringify(placements.get(id))!==JSON.stringify(placement) || png[24]!==8 || png[25]!==2 ||
        png.readUInt32BE(16)!==viewport.width*viewport.dpr || png.readUInt32BE(20)!==viewport.height*viewport.dpr ||
        png.length>MAX_CONTROL_BYTES) return null;
    return {source:'independent Chromium placed shadow',caster,radius,shadow,placement,...(outline?{outline}:{}),
      png:png.toString('base64'),sha256:crypto.createHash('sha256').update(png).digest('hex')};
  } finally {
    await context.close();
  }
}
