import crypto from 'node:crypto';

const MAX_CONTROLS=16;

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

// Run after the official action stream, in an empty browser context. The only
// inputs are the independently observed solid colors and scalar geometry.
export async function renderOpaqueOutlineControls(browser,viewport,sources) {
  if (sources.size===0 || sources.size>2*MAX_CONTROLS || ![1,1.5].includes(viewport.dpr)) return [];
  const {dpr,width,height}=viewport;
  const left=80;
  const top=40;
  const context=await browser.newContext({viewport:{width,height},deviceScaleFactor:dpr,
    serviceWorkers:'block',acceptDownloads:false,colorScheme:'light'});
  try {
    await context.route('**/*',route=>route.abort());
    const page=await context.newPage();
    const controls=[];
    for (const geometry of sources.values()) {
      const {width:w,height:h,radius,stroke,color,shadow}=geometry;
      const isolated=color[0]!==64;
      const boxShadow=shadow?'rgba(0, 0, 0, 0.02) 0px 2px 0px 0px':'none';
      const apertureHeight=h+(shadow?2:0);
      if (left+w>=width || top+apertureHeight>=height || ![w*dpr,apertureHeight*dpr].every(Number.isInteger)) continue;
      await page.setContent(`<style>html,body{margin:0;background:white} div{box-sizing:border-box;position:absolute;
        left:${left}px;top:${top}px;width:${w}px;height:${h}px;border:${stroke}px solid rgb(${color.join(',')});
        border-radius:${radius}px;background:white;${isolated?'transform:translateZ(0);':''}
        box-shadow:${boxShadow};}</style><div></div>`);
      const shape=page.locator('div');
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
      const png=await page.screenshot({clip:{x:left,y:top,width:w,height:apertureHeight},scale:'device',
        animations:'disabled',caret:'hide',timeout:5000});
      if (png[24]!==8 || png[25]!==2 || png.readUInt32BE(16)!==w*dpr ||
          png.readUInt32BE(20)!==apertureHeight*dpr || png.length>65536) {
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
