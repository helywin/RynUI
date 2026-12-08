// Readonly Chromium layout/paint facts. No style, DOM, input, or screenshot mutation.
import crypto from 'node:crypto';

export const paintStyleNames = [
  'display','visibility','position','z-index','isolation','opacity','transform','transform-origin',
  'mix-blend-mode','filter','backdrop-filter','clip-path','mask-image','overflow-x','overflow-y','contain',
  'background-color','background-image','background-clip','background-origin','box-shadow',
  'border-top-width','border-right-width','border-bottom-width','border-left-width',
  'border-top-style','border-right-style','border-bottom-style','border-left-style',
  'border-top-color','border-right-color','border-bottom-color','border-left-color',
  'border-top-left-radius','border-top-right-radius','border-bottom-right-radius','border-bottom-left-radius',
  'padding-top','padding-right','padding-bottom','padding-left',
  'outline-color','outline-style','outline-width','outline-offset','color','-webkit-text-fill-color',
  'font-family','font-size','font-weight','font-style','line-height','direction','content',
  'font-variant-ligatures','font-feature-settings','letter-spacing',
  'fill','fill-opacity','fill-rule','stroke','stroke-opacity','stroke-width','stroke-linecap','stroke-linejoin',
  'caret-color','caret-animation','text-shadow'
];

// Executed on a resolved real DOM/UA Text node, including a portal-owned popup.
function actualNode() {
  const node = this;
  const element = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
  const rect = b => ({x:b.x,y:b.y,width:b.width,height:b.height});
  if (!element) return {status:'unavailable',reason:'no style-bearing real parent'};
  const clips = [];
  const parentOf=element=>element.parentElement??element.getRootNode()?.host;
  for (let ancestor=parentOf(element);ancestor;ancestor=parentOf(ancestor)) {
    const s=getComputedStyle(ancestor), b=ancestor.getBoundingClientRect();
    if (/(hidden|clip|scroll|auto)/.test(s.overflowX+' '+s.overflowY)) clips.push({
      bounds:{x:b.x+ancestor.clientLeft,y:b.y+ancestor.clientTop,width:ancestor.clientWidth,height:ancestor.clientHeight},
      overflow_x:s.overflowX,overflow_y:s.overflowY,clip_path:s.clipPath,transform:s.transform});
  }
  const result={status:'observed',clips,semantic:window.__reference?.semantic(element)??'',
    bounds:rect(element.getBoundingClientRect()),tag:element.tagName,attributes:Object.fromEntries(
      ['d','viewBox','transform','clip-path','fill-rule','role','aria-label'].map(name=>[name,element.getAttribute(name)]))};
  if(node.nodeType===Node.TEXT_NODE) {
    const range=document.createRange();range.selectNodeContents(node);
    const boxes=[...range.getClientRects()].map(rect);
    result.text={content:node.textContent,boxes,
      semantic_groups:window.__observedTextGroups(node)};
    const button=element.parentElement;
    if (element.tagName==='SPAN' && button?.tagName==='BUTTON' && element.childNodes.length===1 &&
        element.getClientRects().length===1 && boxes.length===1 &&
        Object.keys(result.bounds).every(key=>boxes[0][key]===result.bounds[key])) {
      const style=getComputedStyle(element), buttonStyle=getComputedStyle(button);
      const verticalInsets=[style.paddingTop,style.paddingBottom,style.borderTopWidth,style.borderBottomWidth];
      const generatedContent=['::before','::after'].some(pseudo=>
        !['none','normal'].includes(getComputedStyle(element,pseudo).content));
      let untransformed=Number.isInteger(window.scrollY);
      for (let ancestor=element;ancestor && untransformed;ancestor=ancestor.parentElement) {
        const s=getComputedStyle(ancestor);
        untransformed=s.transform==='none' && s.translate==='none' && s.rotate==='none' &&
          s.scale==='none' && s.zoom==='1' && Number.isInteger(ancestor.scrollTop);
      }
      // The only text fills one line in the blockified flex item. Its top is
      // the line-fragment origin Blink rounds in TextFragmentPainter.
      if (untransformed && !generatedContent && verticalInsets.every(value=>value==='0px') &&
          style.display==='block' && style.writingMode==='horizontal-tb' &&
          ['flex','inline-flex'].includes(buttonStyle.display)) result.text.block_line_top=result.bounds.y;
    }
    const host=node.getRootNode()?.host;
    if(host?.matches('input,textarea') && document.activeElement===host && typeof host.selectionStart==='number') {
      const selected=getComputedStyle(host,'::selection');
      result.text.selection={start:host.selectionStart,end:host.selectionEnd,unit:'UTF-16',
        color:selected.color,background:selected.backgroundColor};
      if (host.selectionStart < host.selectionEnd && node.textContent === host.value) {
        const range = document.createRange();
        range.setStart(node, host.selectionStart);
        range.setEnd(node, host.selectionEnd);
        result.text.selection.boxes = [...range.getClientRects()].map(rect);
      }
      if(host.selectionStart===host.selectionEnd && host.selectionEnd<=node.textContent.length) {
        const caret=document.createRange();caret.setStart(node,host.selectionEnd);caret.collapse(true);
        result.text.caret={edge:rect(caret.getBoundingClientRect()),color:getComputedStyle(host).caretColor,
          animation:getComputedStyle(host).getPropertyValue('caret-animation'),width_source:'UA caret edge; width not exposed by DOM'};
      }
    }
  }
  if(element.matches('input,textarea')) {
    const focused=document.activeElement===element;
    const selection=getComputedStyle(element,'::selection');
    result.editor={focused,read_only:element.readOnly,disabled:element.disabled,value:element.value,placeholder:element.placeholder,
      selection_start:element.selectionStart,selection_end:element.selectionEnd,
      selection_direction:element.selectionDirection,selection_color:selection.color,
      selection_background:selection.backgroundColor,caret_color:getComputedStyle(element).caretColor,
      caret_animation:getComputedStyle(element).getPropertyValue('caret-animation'),
      scroll_left:element.scrollLeft,scroll_top:element.scrollTop};
  }
  return result;
}

async function readActualNodes(cdp, nodes) {
  const records = new Map();
  const batchSize = 64;
  const objectGroup = 'readonly-paint-actual-nodes';
  const declaration = `function (...nodes) {
    const observe = ${actualNode.toString()};
    return nodes.map(node => observe.call(node));
  }`;
  for (let start = 0; start < nodes.length; start += batchSize) {
    try {
      const batch = await Promise.all(nodes.slice(start, start + batchSize).map(async id => {
        const remote = await cdp.send('DOM.resolveNode', {backendNodeId: id, objectGroup});
        return {id, objectId: remote.object.objectId};
      }));
      const resolved = batch.filter(node => node.objectId);
      if (!resolved.length) continue;
      const query = await cdp.send('Runtime.callFunctionOn', {objectId: resolved[0].objectId,
        functionDeclaration: declaration, arguments: resolved.map(({objectId}) => ({objectId})),
        returnByValue: true});
      if (query.exceptionDetails || !Array.isArray(query.result.value)
          || query.result.value.length !== resolved.length) {
        throw new Error('actual paint-bearing node query failed');
      }
      resolved.forEach(({id}, index) => records.set(id, query.result.value[index]));
    } finally {
      await cdp.send('Runtime.releaseObjectGroup', {objectGroup});
    }
  }
  return records;
}

function editorPaintsCaret(layer) {
  const {editor}=layer.actual;
  const style=layer.style;
  const color=editor?.caret_color;
  return editor?.focused && !editor.read_only && !editor.disabled && style.display!=='none' &&
    !['hidden','collapse'].includes(style.visibility) && style.opacity!=='0' &&
    !layer.composition_group_path.some(group=>group.opacity==='0') && color!=='transparent' &&
    !/^rgba\([^,]+,[^,]+,[^,]+,\s*0(?:\.0+)?\s*\)$/.test(color);
}

async function observeEmptySelectCaret(cdp, layer, compositorLayers, viewport) {
  const {editor,attributes,bounds}=layer.actual;
  if (attributes?.role!=='combobox' || !editorPaintsCaret(layer) || editor.value!=='' || editor.selection_end!==0 ||
      editor.selection_start!==0 || editor.caret_animation!=='manual') return;
  const required=layer.composition_group_path.some(group=>Number(group.opacity)>0 && Number(group.opacity)<1);
  const rtl=layer.style.direction==='rtl';
  const edge=rtl?bounds.x+bounds.width:bounds.x;
  if (edge<0 || edge>=viewport.width || bounds.y+bounds.height<=0 || bounds.y>=viewport.height) return;
  const matches=compositorLayers.filter(candidate=>{
    const transform=candidate.transform;
    const identity=[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1];
    if (!candidate.drawsContent || candidate.backendNodeId || candidate.width!==1 || candidate.height<=0 ||
        transform?.length!==identity.length || transform.some((value,i)=>i!==12 && i!==13 && value!==identity[i]))
      return false;
    // The anonymous caret layer must belong to the actual focused editor's
    // inline start and fit vertically in that editor's real layout box.
    return Math.abs(transform[12]+(rtl?candidate.width:0)-edge)<=1 &&
      transform[13]>=bounds.y && transform[13]+candidate.height<=bounds.y+bounds.height;
  });
  if (matches.length!==1) {
    if (required) throw new Error('visible empty Select caret has no unique compositor layer');
    return;
  }
  const candidate=matches[0];
  const {snapshotId}=await cdp.send('LayerTree.makeSnapshot',{layerId:candidate.layerId});
  try {
    const {commandLog}=await cdp.send('LayerTree.snapshotCommandLog',{snapshotId});
    const color=commandLog[0]?.params?.paint?.color;
    if (commandLog.length!==1 || commandLog[0].method!=='drawPaint' || !/^#[0-9A-Fa-f]{8}$/.test(color)) {
      if (required) throw new Error('empty Select caret does not have a single compositor paint');
      return;
    }
    return {source:'Chromium LayerTree.snapshotCommandLog',compositor_layer_id:candidate.layerId,
      bounds:{x:candidate.transform[12],y:candidate.transform[13],width:candidate.width,height:candidate.height},
      argb:color};
  } finally {
    await cdp.send('LayerTree.releaseSnapshot',{snapshotId});
  }
}

async function observeRtlEditorCaret(cdp, owner, layers, compositorLayers, viewport) {
  const {editor,tag}=owner.actual;
  if (tag!=='INPUT' || !editorPaintsCaret(owner) || owner.style.direction!=='rtl' || !editor.value ||
      editor.selection_start!==editor.selection_end || editor.caret_animation!=='manual') return;
  const fragments=layers.filter(node=>node.node_type===3 && node.ancestry.includes(owner.backend_node_id) &&
    node.actual.text?.caret && node.actual.text.content===editor.value && node.actual.text.boxes.length===1);
  if (fragments.length!==1) return;
  const [fragment]=fragments;
  const box=fragment.actual.bounds;
  if (box.x<0 || box.x+box.width>viewport.width || box.y<0 || box.y+box.height>viewport.height) return;
  const identity=[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1];
  const matches=[];
  for (const layer of compositorLayers) {
    const transform=layer.transform;
    if (!layer.drawsContent || layer.backendNodeId || layer.width!==1 || layer.height<=0 ||
        transform?.length!==identity.length || transform.some((value,i)=>i!==12 && i!==13 && value!==identity[i]) ||
        transform[12]<box.x-1 || transform[12]+layer.width>box.x+box.width+1 ||
        transform[13]<box.y || transform[13]+layer.height>box.y+box.height) continue;
    const reasons=await cdp.send('LayerTree.compositingReasons',{layerId:layer.layerId});
    if (reasons.compositingReasonIds?.includes('Caret')) matches.push(layer);
  }
  if (matches.length!==1) throw new Error('focused RTL editor has no unique compositor caret');
  const [layer]=matches;
  const {snapshotId}=await cdp.send('LayerTree.makeSnapshot',{layerId:layer.layerId});
  try {
    const {commandLog}=await cdp.send('LayerTree.snapshotCommandLog',{snapshotId});
    const color=commandLog[0]?.params?.paint?.color;
    if (commandLog.length!==1 || commandLog[0].method!=='drawPaint' || !/^#[0-9A-Fa-f]{8}$/.test(color))
      throw new Error('focused RTL editor caret has unexpected compositor paint');
    fragment.rtl_compositor_caret={source:'Chromium LayerTree.snapshotCommandLog',compositing_reason:'Caret',
      owner:owner.backend_node_id,compositor_layer_id:layer.layerId,argb:color,
      bounds:{x:layer.transform[12],y:layer.transform[13],width:layer.width,height:layer.height}};
  } finally {
    await cdp.send('LayerTree.releaseSnapshot',{snapshotId});
  }
}

function isolatedShadowCommands(log, layer, bounds) {
  if (log[0]?.method!=='drawPaint' || log[0].params?.paint?.color!=='#00000000' ||
      log[0].params?.paint?.blendMode!=='Src') return null;
  let offset=layer.transform.slice(12,14);
  const offsets=[];
  const matches=[];
  const coordinate=(shape,spread)=>shape?.type==='Simple' && offset &&
    shape.left+offset[0]===bounds.x-spread && shape.top+offset[1]===bounds.y-spread &&
    shape.right+offset[0]===bounds.x+bounds.width+spread &&
    shape.bottom+offset[1]===bounds.y+bounds.height+spread;
  const radius=(shape,value)=>['upperLeft','upperRight','lowerRight','lowerLeft'].every(corner=>
    shape[corner+'Radius']?.xRadius===value && shape[corner+'Radius']?.yRadius===value);
  for (let index=1;index<log.length;index++) {
    const {method,params}=log[index];
    if (method==='save' || method==='saveLayer') offsets.push(offset);
    if (method==='restore') offset=offsets.pop()??null;
    if (method==='translate' && offset) offset=[offset[0]+params.dx,offset[1]+params.dy];
    if (['setMatrix','concat44','scale','setM44','concat'].includes(method)) offset=null;
    if (method!=='clipRRect' || params['SkRegion::Op']!=='kDifference_Op' ||
        params.softClipEdgeStyle!==true || !coordinate(params.rrect,-1)) continue;
    const casterRadius=params.rrect.upperLeftRadius?.xRadius+1;
    if (!(casterRadius>1) || !radius(params.rrect,casterRadius-1)) continue;
    const shadows=[];
    let next=index+1;
    for (;next+3<log.length;next+=4) {
      const [save,translate,draw,restore]=log.slice(next,next+4);
      const shape=draw.params?.rrect;
      const spread=shape && bounds.x-shape.left-offset[0];
      if (save.method!=='save' || translate.method!=='translate' || draw.method!=='drawRRect' ||
          restore.method!=='restore' || draw.params?.paint?.color!=='#FF000000' ||
          !coordinate(shape,spread) || !radius(shape,casterRadius+spread)) break;
      shadows.push({spread,offset:[translate.params.dx,translate.params.dy]});
    }
    if (log[next]?.method==='restore' && shadows.length>=2 && shadows.length<=4) {
      const fill=log[next+1];
      const white=fill?.method==='drawRRect' && coordinate(fill.params.rrect,0) &&
        radius(fill.params.rrect,casterRadius) && fill.params.paint?.color==='#FFFFFFFF' &&
        fill.params.paint.styleName==='Fill' && normalSourceOver(fill.params.paint);
      matches.push({radius:casterRadius,shadows,clip_command:index,...(white?{white_fill_command:next+1}:{})});
    }
  }
  return matches.length===1 ? matches[0] : null;
}

function clippedTextRect(log, index) {
  const [save,clip,draw,restore]=log.slice(index,index+4);
  const rect=clip?.params?.rect;
  return save?.method==='save' && clip?.method==='clipRect' && clip.params['SkRegion::Op']==='kIntersect_Op' &&
    draw?.method==='drawTextBlob' && restore?.method==='restore' &&
    [rect?.left,rect?.top,rect?.right,rect?.bottom].every(Number.isFinite) &&
    rect.left<rect.right && rect.top<rect.bottom ? rect : null;
}

function clippedShadowPrefix(log, layer, clipCommand, popup, nodes) {
  const space=paintSpace(log,layer);
  const stop=clipCommand-1;
  if (!space || layer.rootSurface || stop<space.start || log[stop]?.method!=='save' ||
      (stop-space.start)%4!==0) return null;
  const [layerLeft,layerTop]=layer.transform.slice(12,14);
  const left=layerLeft+space.dx, top=layerTop+space.dy;
  let bottom=layerTop+layer.height;
  const clips=[];
  const members=[];
  // Before the shadow, only clipped text may have painted onto this surface.
  for (let index=space.start;index<stop;index+=4) {
    const rect=clippedTextRect(log,index);
    if (!rect) return null;
    clips.push({left:left+rect.left,top:top+rect.top,right:left+rect.right,bottom:top+rect.bottom});
    const owner=clippedBlackTextCommand(log,index+2,layer,space,nodes,
      {before:popup.paint_order,opacity:null,roundedClip:true});
    members.push(owner ? {node:owner.node,command:owner.command,alpha:owner.alpha} : null);
    bottom=Math.min(bottom,top+rect.top);
  }
  return Number.isFinite(bottom)?{clear_prefix_bottom:bottom,prefix_text_clips:clips,
    ...(members.some(Boolean)?{prefix_text_members:members}:{})}:null;
}

async function compositorCommands(cdp, layer, logByLayer) {
  let log=logByLayer.get(layer.layerId);
  if (log===undefined) {
    const {snapshotId}=await cdp.send('LayerTree.makeSnapshot',{layerId:layer.layerId});
    try {
      ({commandLog:log}=await cdp.send('LayerTree.snapshotCommandLog',{snapshotId}));
      logByLayer.set(layer.layerId,log);
    } finally {
      await cdp.send('LayerTree.releaseSnapshot',{snapshotId});
    }
  }
  return log;
}

function firstPaintOnClearSurface(log, viewportBounds, layer, matches) {
  const [clear,save,translate]=log;
  if (clear?.method!=='drawPaint' || clear.params.paint?.color!=='#00000000' ||
      clear.params.paint?.blendMode!=='Src' || save?.method!=='save' || translate?.method!=='translate' ||
      ![translate.params.dx,translate.params.dy].every(Number.isInteger)) return false;
  // LayerTree positions the layer in viewport space, but its display list
  // can still use document-space draw coordinates after scrolling.
  const left=viewportBounds.x-layer.transform[12]-translate.params.dx;
  const top=viewportBounds.y-layer.transform[13]-translate.params.dy;
  const bounds={left,top,right:left+viewportBounds.width,bottom:top+viewportBounds.height};
  const outside=(rect,state,margin)=>rect && [rect.left,rect.top,rect.right,rect.bottom,margin].every(Number.isFinite) &&
    (rect.right+state.x+margin<=bounds.left || rect.left+state.x-margin>=bounds.right ||
     rect.bottom+state.y+margin<=bounds.top || rect.top+state.y-margin>=bounds.bottom);
  let state={x:0,y:0,disjoint:false,clipped:false};
  const saved=[];
  for (let index=3;index<log.length;++index) {
    const {method,params}=log[index];
    const clip=method==='clipRect' || method==='clipRRect';
    const op=clip?params['SkRegion::Op']:null;
    if (!['save','restore','translate','concat44','clipRect','clipRRect','drawRect','drawRRect',
      'drawTextBlob','drawPath'].includes(method) || (clip && !['kIntersect_Op','kDifference_Op'].includes(op))) return false;
    if (!state.clipped && state.x===0 && state.y===0) {
      const command=matches(log,index,bounds);
      if (command!==null) return command;
    }
    if (method==='save') {
      saved.push(state);
      state={...state};
    } else if (method==='restore') {
      if (saved.length===0) return false;
      state=saved.pop();
    } else if (!state.disjoint) {
      if (method==='translate') {
        state.x+=params.dx;
        state.y+=params.dy;
      } else if (clip) {
        const rect=params.rect??params.rrect;
        // Both operations can only reduce paint. A disjoint subtraction
        // leaves the current clip in place, so verify subsequent draw bounds.
        if (op==='kIntersect_Op') state.disjoint=outside(rect,state,1);
        state.clipped=true;
      } else {
        const rect=params?.rect??params?.rrect;
        const stroke=params?.paint?.styleName==='Stroke' ? params.paint.strokeWidth : 0;
        if (!['drawRect','drawRRect'].includes(method) || !params.paint ||
            !normalSourceOver(params.paint) || !outside(rect,state,stroke+1)) return false;
      }
    }
  }
  return false;
}

function rectMatches(rect, expected, inset=0) {
  return rect && rect.left===expected.left+inset && rect.top===expected.top+inset &&
    rect.right===expected.right-inset && rect.bottom===expected.bottom-inset;
}

function normalSourceOver(paint) {
  return (paint.blendMode===undefined || paint.blendMode==='SrcOver') && !paint.imageFilter && !paint.maskFilter &&
    !paint.colorFilter && !paint.shader;
}

function matchTint(log,index,bounds) {
  const [clip,draw]=log.slice(index,index+2);
  return clip.method==='clipRRect' && clip.params.softClipEdgeStyle===true && rectMatches(clip.params.rrect,bounds) &&
    draw?.method==='drawRect' && rectMatches(draw.params.rect,bounds) &&
    draw.params.paint?.color==='#0A000000' && draw.params.paint.styleName==='Fill' && normalSourceOver(draw.params.paint)
    ? index+1 : null;
}

function tintCommandMembers(log, tintOrdinal, nodes) {
  const tail=log.slice(tintOrdinal+1,tintOrdinal+13);
  const methods=['restore','save','translate','clipRect','save','concat44','drawPath','restore','restore',
    'save','clipRect','drawTextBlob'];
  if (tail.length!==methods.length || !tail.every((row,i)=>row.method===methods[i])) return [];
  const {dx,dy}=tail[2].params;
  const pathClip=tail[3].params;
  const pathPaint=tail[6].params.paint;
  const textClip=tail[10].params;
  const text=tail[11].params;
  const sameRect=(bounds,rect,x=0,y=0)=>bounds && rect && bounds.x===rect.left+x && bounds.y===rect.top+y &&
    bounds.width===rect.right-rect.left && bounds.height===rect.bottom-rect.top;
  if ([pathClip,textClip].some(clip=>clip['SkRegion::Op']!=='kIntersect_Op') ||
      pathPaint?.color!=='#40000000' || pathPaint.styleName!=='Fill' || !normalSourceOver(pathPaint) ||
      text.paint?.color!=='#E0000000' || text.paint.styleName!=='Fill' || !normalSourceOver(text.paint)) return [];
  const paths=nodes.filter(node=>node.node_name.toLowerCase()==='path' &&
    node.style.fill==='rgba(0, 0, 0, 0.25)' && node.style['fill-opacity']==='1' &&
    node.actual.clips.some(clip=>sameRect(clip.bounds,pathClip.rect,dx,dy)));
  const texts=nodes.filter(node=>node.node_type===3 && node.style.color==='rgba(0, 0, 0, 0.88)' &&
    sameRect(node.actual.bounds,textClip.rect) && node.actual.text?.boxes[0]?.x===text.x &&
    node.actual.text.semantic_groups[0]?.inline_ink?.baseline===text.y);
  return paths.length===1 && texts.length===1 ? [paths[0].backend_node_id,texts[0].backend_node_id] : [];
}

function compositingLayersForBounds(compositorLayers,bounds) {
  return compositorLayers.filter(layer=>{
    if (!layer.drawsContent || layer.transform?.length!==16) return false;
    const x=layer.transform[12], y=layer.transform[13];
    const identity=[1,0,0,0,0,1,0,0,0,0,1,0,x,y,0,1];
    return layer.transform.every((value,index)=>value===identity[index]) && x<=bounds.x && y<=bounds.y &&
      x+layer.width>=bounds.x+bounds.width && y+layer.height>=bounds.y+bounds.height;
  });
}

async function observeIsolatedTint(cdp, node, layers, compositorLayers, logByLayer) {
  const bounds=node.actual.bounds;
  const matches=[];
  for (const layer of compositingLayersForBounds(compositorLayers,bounds)) {
    const log=await compositorCommands(cdp,layer,logByLayer);
    const command=firstPaintOnClearSurface(log,bounds,layer,matchTint);
    if (!command) continue;
    const foreign=new Set(compositorLayers.filter(other=>other.drawsContent && other.layerId!==layer.layerId)
      .map(other=>other.backendNodeId));
    const liveInk=layers.filter(ink=>{
      const index=ink.ancestry.indexOf(node.backend_node_id);
      return index>0 && ink.ancestry.slice(0,index+1).every(id=>!foreign.has(id)) && ink.style.opacity==='1' &&
        ink.style.display!=='none' && ink.style.visibility==='visible' &&
        ink.composition_group_path.every(group=>group.opacity==='1');
    });
    // LayerTree associates a squashed layer with its first paint owner. Match
    // the actual neighboring clipped ink commands to this node's live ink.
    const members=tintCommandMembers(log,command,liveInk);
    if (members.length) matches.push({source:'Chromium LayerTree.snapshotCommandLog',layer_id:layer.layerId,
      command,bounds,members});
  }
  return matches.length===1 ? matches[0] : null;
}

const sides=['top','right','bottom','left'];
const corners=['top-left','top-right','bottom-right','bottom-left'];
const skCorners=['upperLeftRadius','upperRightRadius','lowerRightRadius','lowerLeftRadius'];

function opaqueOutlineGeometry(node, dpr, enclosed=false, maxExtent, allowLayoutOffset=false) {
  const style=node.style;
  const bounds=node.actual.bounds;
  if (!bounds) return null;
  const borderColor=style['border-left-color'];
  const chromatic=(dpr===1.5 || dpr===1 && enclosed) && borderColor==='rgb(64, 150, 255)';
  const shadow=style['box-shadow']==='rgba(0, 0, 0, 0.02) 0px 2px 0px 0px';
  // Blink can give a fractional layout width an integral paint box.
  // The width candidate must match the actual shadow, fill and stroke commands.
  const width=dpr===1.5 && shadow?Math.round(bounds.width):bounds.width;
  if (node.node_type!==1 || style['background-color']!=='rgb(255, 255, 255)' || style['background-image']!=='none' ||
      (!shadow && style['box-shadow']!=='none') || style.opacity!=='1' || style.transform!=='none' ||
      style['mix-blend-mode']!=='normal' || style.filter!=='none' || (!enclosed && node.actual.clips.length) ||
      node.composition_group_path.some(group=>group.opacity!=='1')) return null;
  if ((chromatic && !shadow) || (!allowLayoutOffset && dpr===1.5 && shadow &&
      ![bounds.x,bounds.y].every(v=>Number.isInteger(v*dpr))) ||
      (!chromatic && borderColor!=='rgb(217, 217, 217)')) return null;
  if (!sides.every(side=>style['border-'+side+'-width']==='1px' && style['border-'+side+'-style']==='solid' &&
    style['border-'+side+'-color']===borderColor)) return null;
  const radiusText=style['border-top-left-radius'];
  if (!/^\d+px$/.test(radiusText) || !corners.every(corner=>style['border-'+corner+'-radius']===radiusText)) return null;
  const radius=Number.parseInt(radiusText,10);
  const controlExtent=dpr===1?340:dpr===1.5 && !shadow?Math.floor(512/dpr):332;
  const limit=allowLayoutOffset && shadow ? Math.min(maxExtent??controlExtent,controlExtent) : maxExtent??controlExtent;
  if (!Number.isInteger(radius) || radius<=1 || radius>16 || ![bounds.x,bounds.y,width,bounds.height].every(Number.isInteger) ||
      radius*2>Math.min(width,bounds.height) || Math.max(width,bounds.height)>limit) return null;
  const color=borderColor.slice(4,-1).split(', ').map(Number);
  return {width,height:bounds.height,radius,stroke:1,color,...(shadow?{shadow}:{})};
}

function rootCompositorSurfaces(layers,viewportWidth) {
  return layers.map(layer=>(!layer.transform && layer.offsetX===0 && layer.offsetY===0 &&
    layer.width===viewportWidth && layer.height<=2048)?{...layer,rootSurface:true,transform:[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]}:layer);
}

function paintSpace(log,layer) {
  const [clear,save,translate]=log;
  if (clear?.method!=='drawPaint' || clear.params.paint?.color!=='#00000000' || clear.params.paint.blendMode!=='Src') return null;
  if (layer.rootSurface) {
    const white=save;
    return (white?.method==='drawRect' && white.params.paint?.color==='#FFFFFFFF' &&
      white.params.paint.blendMode==='Src' && rectMatches(white.params.rect,{left:0,top:0,right:layer.width,bottom:layer.height}))
      ?{start:2,depth:0,dx:0,dy:0}:null;
  }
  return (save?.method==='save' && translate?.method==='translate' &&
    [translate.params.dx,translate.params.dy].every(Number.isInteger))?{start:3,depth:1,...translate.params}:null;
}

function shadowedOutlineAt(log,index,box,radius,matchOutline) {
  const [start,clip,saved,shift,draw,restored,end]=log.slice(index,index+7);
  const roundRect=(rect,inset)=>rectMatches(rect,box,inset) && rect.type==='Simple' &&
    skCorners.every(corner=>rect[corner]?.xRadius===radius-inset && rect[corner]?.yRadius===radius-inset);
  return start?.method==='save' && clip?.method==='clipRRect' && clip.params['SkRegion::Op']==='kDifference_Op' &&
    clip.params.softClipEdgeStyle===true && roundRect(clip.params.rrect,1) &&
    saved?.method==='save' && shift?.method==='translate' && shift.params.dx===0 && shift.params.dy===2 &&
    draw?.method==='drawRRect' && roundRect(draw.params.rrect,0) &&
    draw.params.paint?.color==='#FF000000' && draw.params.paint.styleName==='Fill' &&
    restored?.method==='restore' && end?.method==='restore' ? matchOutline(log,index+7,box) : null;
}

function outlineCommandInPaintSpace(log,layer,bounds,geometry,matchOutline,popup=null) {
  const space=paintSpace(log,layer);
  if (!space) return null;
  const start=popup?popupBodyStart(log,popup):space.start;
  if (start===null) return null;
  const paintDepth=space.depth+(popup?1:0);
  // The first translation can be in document space during a capture tile.
  const left=bounds.x-layer.transform[12]-space.dx;
  const top=bounds.y-layer.transform[13]-space.dy;
  const box={left,top,right:left+bounds.width,bottom:top+bounds.height};
  let depth=paintDepth;
  let match=null;
  for (let index=start;index<log.length;index++) {
    const {method}=log[index];
    if (depth===paintDepth) {
      if (method==='restore') break;
      if (['clipRect','clipRRect','clipPath','translate','setMatrix','scale','concat','concat44','setM44'].includes(method))
        return null;
      const command=geometry.shadow ? (method==='save' ?
        shadowedOutlineAt(log,index,box,geometry.radius,matchOutline):null) : matchOutline(log,index,box);
      if (command!==null) {
        if (match!==null) return null;
        match=command;
      }
    }
    if (method==='save' || method==='saveLayer') depth++;
    if (method==='restore') depth--;
  }
  return match;
}

function outlineDrawMatcher(geometry) {
  const strokeColor='#FF'+geometry.color.map(channel=>channel.toString(16).padStart(2,'0')).join('').toUpperCase();
  return (log,index,expected)=>{
    const centered=geometry.radius-.5;
    const equalRoundRect=(command,color,style,width)=>command?.method==='drawRRect' &&
      rectMatches(command.params.rrect,expected,.5) && command.params.rrect.type==='Simple' &&
      skCorners.every(corner=>command.params.rrect[corner]?.xRadius===centered &&
        command.params.rrect[corner]?.yRadius===centered) && command.params.paint?.color===color &&
      command.params.paint?.styleName===style && command.params.paint?.strokeWidth===width &&
      normalSourceOver(command.params.paint);
    return equalRoundRect(log[index],'#FFFFFFFF','Fill',0) &&
      equalRoundRect(log[index+1],strokeColor,'Stroke',1) ? index+1 : null;
  };
}

function opaqueOutlineControlGeometry(geometry,bounds,dpr,popup) {
  if (dpr!==1.5) return geometry;
  // Retain the position modulo an integral device-pixel translation.
  const layout_offset=[bounds.x,bounds.y].map(value=>value-2*Math.floor(value/2));
  const clip=popup?.bounds;
  const layout_clip=clip?{...clip,x:clip.x-bounds.x,y:clip.y-bounds.y,radius:popup.radius}:null;
  return {...geometry,layout_offset,...(layout_clip?{layout_clip}:{})};
}

async function shadowOutlinePrefixMembers(cdp,log,layer,witness,nodes,dpr) {
  if (!paintSpace(log,layer)) return [];
  const members=[];
  const maxExtent=Math.max(layer.width,layer.height);
  for (const node of nodes) {
    const bounds=node.actual.bounds;
    const geometry=opaqueOutlineGeometry(node,dpr,false,maxExtent,true);
    if (!geometry || !Number.isSafeInteger(node.backend_node_id) ||
        compositingLayersForBounds([layer],bounds).length!==1) continue;
    const command=outlineCommandInPaintSpace(log,layer,bounds,geometry,outlineDrawMatcher(geometry));
    if (command===null || command>=witness.clip_command) continue;
    if (geometry.shadow) {
      const owner=layer.backendNodeId;
      if (!owner || owner===node.backend_node_id || !node.ancestry.includes(owner)) continue;
      if (!node.opaque_outline_surface) {
        const aperture={...bounds,height:bounds.height+2};
        const backdrop=await replayOutlineBackdrop(cdp,layer,log,command,aperture);
        if (!backdrop) continue;
        node.opaque_outline_surface={source:'Chromium LayerTree.snapshotCommandLog',layer_id:layer.layerId,
          command,bounds,geometry:opaqueOutlineControlGeometry(geometry,bounds,dpr),
          shared_backdrop:{node:owner,...backdrop}};
      }
      const outline=node.opaque_outline_surface;
      if (outline.layer_id!==layer.layerId || outline.command!==command || !outline.shared_backdrop) continue;
    } else if (dpr===1.5 && !node.opaque_outline_surface &&
               Object.values(bounds).every(value=>Number.isInteger(value*dpr))) {
      const outline=await observeClearOutline(cdp,layer,log,command,bounds,geometry);
      if (outline) node.opaque_outline_surface=outline;
    }
    members.push({node:node.backend_node_id,command});
  }
  // One actual paint command must identify one outline.
  return members.length<=32 && new Set(members.map(member=>member.command)).size===members.length?members:[];
}

function svgMatchesDraw(path, svg, viewport, matrix, draw, alpha) {
  const attrs=svg?.actual.attributes;
  const viewBox=attrs?.viewBox?.trim().split(/[\s,]+/).map(Number);
  const bounds=svg?.actual.bounds;
  if (svg?.node_name.toLowerCase()!=='svg' || !bounds || !viewBox || viewBox.length!==4 ||
      !viewBox.every(Number.isFinite) || viewBox[2]<=0 || viewBox[2]!==viewBox[3] ||
      Object.keys(viewport).some(key=>viewport[key]!==bounds[key]) ||
      typeof path.actual.attributes?.d!=='string' || attrs.transform || path.actual.attributes.transform ||
      path.style['stroke']!=='none') return false;
  const scale=viewport.width/viewBox[2];
  const expected=[scale,0,0,0,0,scale,0,0,0,0,1,0,-viewBox[0]*scale,-viewBox[1]*scale,0,1];
  const fill=path.style.fill?.match(/^rgba\(0, 0, 0, (\d*\.?\d+)\)$/);
  const effectiveAlpha=Number(fill?.[1])*Number(path.style['fill-opacity']);
  const fillType=({'nonzero':'Winding','evenodd':'EvenOdd'})[path.style['fill-rule']];
  // The display list serializes Skia's float coordinates as decimal values.
  return fillType!==undefined && draw.path?.fillType===fillType &&
    0<effectiveAlpha && effectiveAlpha<1 && Math.round(effectiveAlpha*255)===alpha &&
    matrix?.length===16 && matrix.every((value,index)=>Math.fround(value)===Math.fround(expected[index]));
}

const clippedSvgMethods=['save','translate','clipRect','save','concat44','drawPath','restore','restore'];

function clippedSvgPaint(log,start) {
  const draws=log.slice(start,start+clippedSvgMethods.length);
  if (!clippedSvgMethods.every((method,index)=>draws[index]?.method===method)) return null;
  const {dx,dy}=draws[1].params;
  const clip=draws[2].params;
  const {rect,softClipEdgeStyle}=clip;
  const width=rect?.right,height=rect?.bottom;
  const draw=draws[5].params;
  const color=draw.paint?.color;
  if (![dx,dy,width,height].every(Number.isFinite) || width!==height || width<=0 || width>128 ||
      rect.left!==0 || rect.top!==0 || softClipEdgeStyle!==true || clip['SkRegion::Op']!=='kIntersect_Op' ||
      !/^#[0-9A-F]{2}000000$/.test(color) || draw.paint.styleName!=='Fill' || draw.paint.flags!=='AntiAlias' ||
      !normalSourceOver(draw.paint)) return null;
  return {dx,dy,width,height,draw,matrix:draws[4].params.matrix44,alpha:Number.parseInt(color.slice(1,3),16)};
}

async function observeIsolatedSvg(cdp,path,svg,compositorLayers,logByLayer) {
  const bounds=svg?.actual.bounds;
  if (!bounds || path.style.opacity!=='1' || path.style.transform!=='none' || svg.style.transform!=='none' ||
      path.composition_group_path.some(group=>group.opacity!=='1')) return null;
  const matches=[];
  for (const layer of compositingLayersForBounds(compositorLayers,bounds)) {
    if (!path.ancestry.includes(layer.backendNodeId) || layer.width!==bounds.width || layer.height!==bounds.height ||
        layer.transform[12]!==bounds.x || layer.transform[13]!==bounds.y) continue;
    const log=await compositorCommands(cdp,layer,logByLayer);
    const space=paintSpace(log,layer);
    if (!space || log.length!==space.start+clippedSvgMethods.length+1 || log.at(-1).method!=='restore') continue;
    const paint=clippedSvgPaint(log,space.start);
    if (!paint) continue;
    const {dx,dy,width,height,draw,matrix,alpha}=paint;
    const viewport={x:dx+space.dx+layer.transform[12],y:dy+space.dy+layer.transform[13],width,height};
    if (svgMatchesDraw(path,svg,viewport,matrix,draw,alpha)) {
      matches.push({source:'Chromium LayerTree.snapshotCommandLog',layer_id:layer.layerId,owner:layer.backendNodeId,
        command:space.start+5,alpha,viewport});
    }
  }
  return matches.length===1?matches[0]:null;
}

function shadowSvgPrefixMembers(log,layer,witness,nodes,outlines) {
  const space=paintSpace(log,layer);
  if (!space || !outlines.length) return [];
  const byId=new Map(nodes.map(node=>[node.backend_node_id,node]));
  const paths=nodes.filter(node=>node.node_name.toLowerCase()==='path');
  const members=[];
  const stop=witness.clip_command-1;
  for (const {node:backing,command} of outlines) {
    const start=command+1, end=start+clippedSvgMethods.length;
    const paint=clippedSvgPaint(log,start);
    if (end>stop || (stop-end)%4!==0 || !paint) continue;
    const {dx,dy,width,height,draw,matrix,alpha}=paint;
    const fill=log[command-1].params.rrect;
    if (dx<fill.left+1 || dy<fill.top+1 || dx+width>fill.right-1 || dy+height>fill.bottom-1) continue;
    // Only disjoint clipped ink may follow the icon before the shadow.
    let isolated=true;
    for (let index=end;index<stop;index+=4) {
      const clip=clippedTextRect(log,index);
      if (!clip || !(clip.right+1<=dx || dx+width+1<=clip.left || clip.bottom+1<=dy || dy+height+1<=clip.top)) {
        isolated=false;
        break;
      }
    }
    if (!isolated) continue;
    const viewport={x:dx+space.dx+layer.transform[12],y:dy+space.dy+layer.transform[13],width,height};
    const matches=paths.filter(node=>svgMatchesDraw(node,byId.get(node.ancestry[1]),viewport,matrix,draw,alpha));
    if (matches.length===1) members.push({node:matches[0].backend_node_id,backing,command:start+5,alpha,viewport});
  }
  return members;
}

function outlineCompositorPlacement(log,layer,command,bounds,geometry,dpr) {
  const space=paintSpace(log,layer);
  if (layer.rootSurface || !space || space.start+1>=command-8 ||
      layer.width>768 || layer.height>2048) return null;
  const x=bounds.x-layer.transform[12],y=bounds.y-layer.transform[13];
  if (![x,y].every(Number.isInteger) || x<0 || x+bounds.width>layer.width ||
      y+bounds.height+2!==layer.height ||
      ![x,y,layer.width,layer.height].every(value=>Number.isInteger(value*dpr))) return null;
  const box=log[space.start]?.params?.rrect;
  if (!box) return null;
  const leadingX=box.left+space.dx-.5,leadingY=box.top+space.dy-.5;
  const width=box.right-box.left+1,height=box.bottom-box.top+1;
  const radius=box.upperLeftRadius?.xRadius+.5;
  if (![leadingX,leadingY,width,height,radius].every(Number.isInteger) ||
      leadingX<0 || leadingY<0 || radius<=1 || radius>16 ||
      radius*2>Math.min(width,height) || leadingX+width>layer.width || leadingY+height+2>y) return null;
  const leading=outlineDrawMatcher({radius,color:geometry.color});
  const left=leadingX-space.dx,top=leadingY-space.dy;
  if (leading(log,space.start,{left,top,right:left+width,bottom:top+height})===null) return null;
  return {x,y,width:layer.width,height:layer.height,leading:[width,height,radius],
    ...(leadingX || leadingY?{leading_offset:[leadingX,leadingY]}:{})};
}

async function observeClearOutline(cdp,layer,log,command,bounds,geometry,retainPlacement=false) {
  const clear=await replayOutlineBackdrop(cdp,layer,log,command,bounds,command-2,0);
  if (!clear) return null;
  const space=paintSpace(log,layer);
  if (retainPlacement || space && command===space.start+1) {
    const x=bounds.x-layer.transform[12], y=bounds.y-layer.transform[13];
    clear.placement={x,y,width:layer.width,height:layer.height};
  }
  return {source:'Chromium LayerTree.snapshotCommandLog',layer_id:layer.layerId,
    command,bounds,geometry,clear_backdrop:clear};
}

async function observeOpaqueOutline(cdp,node,compositorLayers,logByLayer,geometry,viewport,laterClear=false) {
  const bounds=node.actual.bounds;
  const {dpr}=viewport;
  const paintBounds={...bounds,width:geometry.width};
  const phased=geometry.shadow && dpr===1.5 && ![bounds.x,bounds.y].every(value=>Number.isInteger(value*dpr));
  const matchShape=outlineDrawMatcher(geometry);
  const matches=[];
  const aperture={...paintBounds,height:bounds.height+(geometry.shadow?2:0)};
  const layers=geometry.shadow && dpr===1.5 ? rootCompositorSurfaces(compositorLayers,viewport.width) : compositorLayers;
  const needsClearReplay=dpr===1.5 && !geometry.shadow && Math.max(geometry.width,geometry.height)>332;
  if (laterClear && !needsClearReplay) return null;
  for (const layer of compositingLayersForBounds(layers,aperture)) {
    const log=await compositorCommands(cdp,layer,logByLayer);
    const command=geometry.shadow || laterClear?outlineCommandInPaintSpace(log,layer,paintBounds,geometry,matchShape):
      firstPaintOnClearSurface(log,bounds,layer,matchShape);
    if (command) matches.push({layer,log,command});
  }
  if (matches.length!==1) return null;
  const {layer,log,command}=matches[0];
  if (needsClearReplay) {
    return Object.values(bounds).every(value=>Number.isInteger(value*dpr)) ?
      observeClearOutline(cdp,layer,log,command,bounds,geometry,laterClear):null;
  }
  const result={source:'Chromium LayerTree.snapshotCommandLog',layer_id:layer.layerId,command,bounds,geometry};
  if (layer.rootSurface && !phased) result.root_surface=true;
  if (dpr===1.5 && geometry.shadow && !layer.rootSurface && !phased) {
    const placement=outlineCompositorPlacement(log,layer,command,paintBounds,geometry,dpr);
    if (placement) result.composited_placement=placement;
  }
  if (geometry.shadow && !layer.rootSurface && layer.backendNodeId && layer.backendNodeId!==node.backend_node_id &&
      node.ancestry.includes(layer.backendNodeId)) {
    const backdrop=await replayOutlineBackdrop(cdp,layer,log,command,aperture);
    if (backdrop) result.shared_backdrop={node:layer.backendNodeId,...backdrop};
  }
  if (phased) {
    if (!result.shared_backdrop) return null;
    result.geometry=opaqueOutlineControlGeometry(geometry,bounds,dpr);
  }
  return result;
}

async function observeRootOutline(cdp,node,compositorLayers,logByLayer,geometry,viewportWidth) {
  const bounds=node.actual.bounds;
  const roots=rootCompositorSurfaces(compositorLayers,viewportWidth).filter(layer=>layer.rootSurface);
  const matchShape=outlineDrawMatcher(geometry);
  const matches=[];
  for (const layer of compositingLayersForBounds(roots,bounds)) {
    const log=await compositorCommands(cdp,layer,logByLayer);
    const command=outlineCommandInPaintSpace(log,layer,bounds,geometry,matchShape);
    if (command!==null) matches.push({layer,log,command});
  }
  if (matches.length!==1) return null;
  const {layer,log,command}=matches[0];
  const rootBackdrop=await replayOutlineBackdrop(cdp,layer,log,command,bounds,command-1);
  return rootBackdrop?{source:'Chromium LayerTree.snapshotCommandLog',layer_id:layer.layerId,
    command,bounds,geometry,root_backdrop:rootBackdrop}:null;
}

async function snapshotColorBytes({png,width,height,crop,opaque=true}) {
  const bytes=Uint8Array.from(atob(png),value=>value.charCodeAt(0));
  const bitmap=await createImageBitmap(new Blob([bytes],{type:'image/png'}),{colorSpaceConversion:'none'});
  if (bitmap.width!==width || bitmap.height!==height) {
    bitmap.close();
    throw new Error('snapshot aperture differs');
  }
  const region=crop??{x:0,y:0,width,height};
  const canvas=document.createElement('canvas');
  canvas.width=region.width;
  canvas.height=region.height;
  const ctx=canvas.getContext('2d',{willReadFrequently:true});
  if (opaque) {
    ctx.fillStyle='white';
    ctx.fillRect(0,0,region.width,region.height);
  }
  ctx.drawImage(bitmap,-region.x,-region.y);
  bitmap.close();
  const rgba=ctx.getImageData(0,0,region.width,region.height).data;
  let bytestr='';
  for (let i=0;i<rgba.length;i+=4) bytestr+=opaque?String.fromCharCode(rgba[i],rgba[i+1],rgba[i+2]):
    String.fromCharCode(rgba[i],rgba[i+1],rgba[i+2],rgba[i+3]);
  return btoa(bytestr);
}

function popupContainsRect(node,receipt,bounds) {
  const [clip]=node.actual.clips;
  if (clip.clip_path!=='none' || clip.transform!=='none' ||
      Object.keys(bounds).some(key=>clip.bounds[key]!==receipt.bounds[key])) return false;
  const clipBox=receipt.bounds,radius=receipt.radius;
  const roundedInside=(xx,yy)=>Math.hypot(Math.max(clipBox.x+radius-xx,xx-(clipBox.x+clipBox.width-radius),0),
    Math.max(clipBox.y+radius-yy,yy-(clipBox.y+clipBox.height-radius),0))<=radius-.5;
  return [bounds.x,bounds.x+bounds.width].every(xx=>
    [bounds.y,bounds.y+bounds.height].every(yy=>roundedInside(xx,yy)));
}

function popupBodyStart(log,receipt) {
  const white=receipt.white_fill_command,body=log[white+2];
  return log[white+1]?.method==='save' && body?.method==='clipRRect' &&
    body.params['SkRegion::Op']==='kIntersect_Op' && body.params.softClipEdgeStyle===true &&
    JSON.stringify(body.params.rrect)===JSON.stringify(log[white].params.rrect) ? white+3 : null;
}

async function replayOutlineBackdrop(cdp,layer,log,command,aperture,last=command-9,backdrop=255) {
  if ((!layer.rootSurface && (layer.width>768 || layer.height>384)) || layer.transform?.length!==16) return null;
  const x=aperture.x-layer.transform[12],y=aperture.y-layer.transform[13];
  const crop={...aperture,x,y};
  if (!Object.values(crop).every(Number.isInteger) || x<0 || y<0 ||
      x+crop.width>layer.width || y+crop.height>layer.height) return null;
  if (last<=0) return null;
  const {snapshotId}=await cdp.send('LayerTree.makeSnapshot',{layerId:layer.layerId});
  try {
    const {commandLog}=await cdp.send('LayerTree.snapshotCommandLog',{snapshotId});
    if (JSON.stringify(commandLog.slice(0,command+1))!==JSON.stringify(log.slice(0,command+1))) return null;
    const replay=async (last,opaque)=>{
      const {dataURL}=await cdp.send('LayerTree.replaySnapshot',{snapshotId,scale:1,toStep:last});
      const prefix='data:image/png;base64,';
      const limit=layer.rootSurface?1048576:131072;
      if (typeof dataURL!=='string' || !dataURL.startsWith(prefix) || dataURL.length>limit) return null;
      const input={png:dataURL.slice(prefix.length),width:layer.width,height:layer.height,crop,opaque};
      const sample=await cdp.send('Runtime.evaluate',{
        expression:`(${snapshotColorBytes.toString()})(${JSON.stringify(input)})`,awaitPromise:true,returnByValue:true});
      return !sample.exceptionDetails && typeof sample.result?.value==='string' ? sample.result.value : null;
    };
    const prior=await replay(last,false);
    if (prior===null) return null;
    const before=Buffer.from(prior,'base64');
    if (before.length!==4*crop.width*crop.height || !before.every(value=>value===backdrop)) return null;
    const prefix={last_command:last,sha256:crypto.createHash('sha256').update(before).digest('hex')};
    if (backdrop===0) return prefix;
    const rgb=await replay(command,true);
    if (rgb===null) return null;
    return {...prefix,rgb};
  } finally {
    await cdp.send('LayerTree.releaseSnapshot',{snapshotId});
  }
}

async function observeShadowedOutline(cdp,node,popup,layer,logByLayer) {
  const outline=node.opaque_outline_surface, shadows=popup.isolated_shadow_group;
  const bounds=outline.bounds, upper=shadows.bounds;
  const gap=bounds.y-upper.y-upper.height;
  if (outline.layer_id!==shadows.layer_id || outline.root_backdrop || outline.shared_backdrop ||
      outline.geometry.shadow || !shadows.white_fill_command || outline.command>=shadows.clip_command ||
      gap<3 || gap>20 || bounds.x!==upper.x || bounds.width!==upper.width ||
      !layer || layer.width>768 || layer.height>384 || compositingLayersForBounds([layer],bounds).length!==1)
    return null;
  const crop={...bounds,x:bounds.x-layer.transform[12],y:bounds.y-layer.transform[13]};
  if (!Object.values(crop).every(Number.isInteger)) return null;
  const last=shadows.white_fill_command-1;
  const log=await compositorCommands(cdp,layer,logByLayer);
  const {snapshotId}=await cdp.send('LayerTree.makeSnapshot',{layerId:layer.layerId});
  try {
    const {commandLog}=await cdp.send('LayerTree.snapshotCommandLog',{snapshotId});
    if (JSON.stringify(commandLog.slice(0,last+1))!==JSON.stringify(log.slice(0,last+1))) return null;
    const replay=async toStep=>{
      const {dataURL}=await cdp.send('LayerTree.replaySnapshot',{snapshotId,scale:1,toStep});
      const prefix='data:image/png;base64,';
      if (typeof dataURL!=='string' || !dataURL.startsWith(prefix) || dataURL.length>131072) return null;
      const input={png:dataURL.slice(prefix.length),width:layer.width,height:layer.height,crop,opaque:false};
      const sample=await cdp.send('Runtime.evaluate',{
        expression:`(${snapshotColorBytes.toString()})(${JSON.stringify(input)})`,awaitPromise:true,returnByValue:true});
      return !sample.exceptionDetails && typeof sample.result?.value==='string' ? Buffer.from(sample.result.value,'base64') : null;
    };
    const count=crop.width*crop.height;
    const face=await replay(outline.command), before=await replay(shadows.clip_command-1), after=await replay(last);
    if ([face,before,after].some(value=>value?.length!==4*count)) return null;
    const mask=Buffer.alloc(count), colors=Buffer.alloc(count);
    for (let index=0;index<count;index++) {
      const at=4*index;
      const prior=before.readUInt32LE(at);
      // Intervening ink or paint makes this pixel an invalid outline-only backdrop.
      if (face.readUInt32LE(at)!==prior || after.readUInt32LE(at)===prior) continue;
      if (after[at]!==after[at+1] || after[at]!==after[at+2]) return null;
      mask[index]=1;
      colors[index]=255-after[at+3]+Math.round(after[at]*after[at+3]/255);
    }
    return mask.some(value=>value===1) ? {
      source:'Chromium LayerTree.replaySnapshot',popup:popup.backend_node_id,width:crop.width,height:crop.height,
      outline_command:outline.command,before_command:shadows.clip_command-1,last_command:last,
      mask:mask.toString('base64'),gray:colors.toString('base64')
    } : null;
  } finally {
    await cdp.send('LayerTree.releaseSnapshot',{snapshotId});
  }
}

async function observePopupOutline(cdp,node,popup,layer,logByLayer,geometry,dpr) {
  const bounds=node.actual.bounds;
  const receipt=popup.isolated_shadow_group;
  const aperture={...bounds,height:bounds.height+2};
  // The parent's AA clip must fully contain the button's source aperture.
  if (layer.transform?.length!==16 || !popupContainsRect(node,receipt,aperture)) return null;
  const log=await compositorCommands(cdp,layer,logByLayer);
  const command=outlineCommandInPaintSpace(log,layer,bounds,geometry,outlineDrawMatcher(geometry),receipt);
  if (command===null) return null;
  const backdrop=await replayOutlineBackdrop(cdp,layer,log,command,aperture);
  return backdrop?{source:'Chromium LayerTree.snapshotCommandLog',layer_id:layer.layerId,command,bounds,
    geometry:opaqueOutlineControlGeometry(geometry,bounds,dpr,receipt),
    popup_backdrop:{node:popup.backend_node_id,...backdrop}}:null;
}

function focusHaloCommand(log,layer,bounds,popup) {
  const space=paintSpace(log,layer);
  if (!space) return null;
  const begin=popup?popupBodyStart(log,popup.isolated_shadow_group):space.start;
  if (begin===null) return null;
  const left=bounds.x-layer.transform[12]-space.dx;
  const top=bounds.y-layer.transform[13]-space.dy;
  const box={left,top,right:left+bounds.width,bottom:top+bounds.height};
  const roundRect=(rect,inset,radius)=>rect?.type==='Simple' && rectMatches(rect,box,inset) &&
    skCorners.every(corner=>rect[corner]?.xRadius===radius-inset && rect[corner]?.yRadius===radius-inset);
  const bodyDepth=space.depth+(popup?1:0);
  let depth=bodyDepth;
  let match=null;
  for (let index=begin;index<log.length;index++) {
    const {method}=log[index];
    if (depth===bodyDepth) {
      if (method==='restore') break;
      if (['clipRect','clipRRect','clipPath','translate','setMatrix','scale','concat','concat44','setM44'].includes(method))
        return null;
      if (method==='save') {
        const [clip,halo,pop,fill,stroke]=log.slice(index+1,index+6);
        const radius=clip?.params?.rrect?.upperLeftRadius?.xRadius+1;
        const shape=(entry,color,style,width,inset)=>entry?.method==='drawRRect' &&
          entry.params.paint?.color===color && entry.params.paint.styleName===style &&
          entry.params.paint.strokeWidth===width && normalSourceOver(entry.params.paint) &&
          roundRect(entry.params.rrect,inset,radius);
        if (radius>1 && clip?.method==='clipRRect' && clip.params['SkRegion::Op']==='kDifference_Op' &&
            clip.params.softClipEdgeStyle===true && roundRect(clip.params.rrect,1,radius) &&
            shape(halo,'#FF000000','Fill',0,-2) && pop?.method==='restore' &&
            shape(fill,'#FFFFFFFF','Fill',0,.5) && shape(stroke,'#FF1677FF','Stroke',1,.5)) {
          if (match!==null) return null;
          match={command:index+2,radius};
        }
      }
    }
    if (method==='save' || method==='saveLayer') depth++;
    if (method==='restore') depth--;
  }
  return match;
}

const focusPaintProperties=['background-color','background-clip','background-origin','box-shadow',
  ...['top','right','bottom','left'].flatMap(side=>['width','style','color'].map(field=>`border-${side}-${field}`)),
  ...['top-left','top-right','bottom-right','bottom-left'].map(corner=>`border-${corner}-radius`)];

function focusControlPaint(node) {
  return Object.fromEntries(focusPaintProperties.map(name=>[name,node.style[name]]));
}

async function observeFocusHalo(cdp,node,compositorLayers,logByLayer,viewport,popup=null,focusControl=null) {
  const bounds=node.actual.bounds;
  const scale=viewport.dpr;
  if (popup && !popupContainsRect(node,popup.isolated_shadow_group,bounds)) return null;
  const fractionalPopup=popup && scale===1.5 && focusControl;
  const aperture={x:bounds.x-2,y:bounds.y-2,width:bounds.width+4,height:bounds.height+4};
  if (!Object.values(aperture).every(value=>Number.isInteger(value*scale)) ||
      aperture.width*scale>544 || aperture.height*scale>80) return null;
  const layers=popup?compositorLayers.filter(layer=>layer.layerId===popup.isolated_shadow_group.layer_id):
    rootCompositorSurfaces(compositorLayers,viewport.width);
  const matches=[];
  for (const layer of compositingLayersForBounds(layers,aperture)) {
    const width=layer.width*scale,height=layer.height*scale;
    const crop={x:(aperture.x-layer.transform[12])*scale,y:(aperture.y-layer.transform[13])*scale,
      width:aperture.width*scale,height:aperture.height*scale};
    const bounded=scale===1 ? (layer.rootSurface || (width<=768 && height<=384)) : width<=1920 && height<=3072;
    const phase=[crop.x,crop.y].map(value=>value-Math.floor(value));
    if (!bounded || ![width,height,crop.width,crop.height].every(Number.isInteger) ||
        (fractionalPopup ? (!phase.includes(.5) || phase.some(value=>value!==0 && value!==.5)) :
          ![crop.x,crop.y].every(Number.isInteger)) ||
        crop.x<0 || crop.y<0 || crop.x+crop.width>width || crop.y+crop.height>height) continue;
    const log=await compositorCommands(cdp,layer,logByLayer);
    const match=focusHaloCommand(log,layer,bounds,popup);
    if (match) matches.push({layer,crop,width,height,log,...match});
  }
  if (matches.length!==1) return null;
  const {layer,crop,width,height,log,command,radius}=matches[0];
  const {snapshotId}=await cdp.send('LayerTree.makeSnapshot',{layerId:layer.layerId});
  try {
    const {commandLog}=await cdp.send('LayerTree.snapshotCommandLog',{snapshotId});
    if (JSON.stringify(commandLog.slice(0,command+4))!==JSON.stringify(log.slice(0,command+4))) return null;
    const decode=async input=>{
      const rgb=await cdp.send('Runtime.evaluate',{
        expression:`(${snapshotColorBytes.toString()})(${JSON.stringify(input)})`,awaitPromise:true,returnByValue:true});
      if (rgb.exceptionDetails || typeof rgb.result?.value!=='string')
        throw new Error('Chromium focus replay could not be decoded');
      return rgb.result.value;
    };
    const replay=async (last,{from,opaque=true,aperture=crop}={})=>{
      const {dataURL}=await cdp.send('LayerTree.replaySnapshot',{snapshotId,scale,toStep:last,
        ...(from===undefined?{}:{fromStep:from})});
      const prefix='data:image/png;base64,';
      const limit=from!==undefined && scale===1?131072:1048576;
      if (typeof dataURL!=='string' || !dataURL.startsWith(prefix) || dataURL.length>limit) return null;
      return decode({png:dataURL.slice(prefix.length),width,height,crop:aperture,opaque});
    };
    const source='Chromium LayerTree.replaySnapshot';
    if (fractionalPopup) {
      // Validate the entire conservative enclosing pixel box of the editor
      // body as white before the halo. Its half-pixel origin cannot be used to
      // crop the shaped replay itself without changing edge coverage.
      const inset=2*scale;
      const x=Math.floor(crop.x+inset),y=Math.floor(crop.y+inset);
      const backing={x,y,width:Math.ceil(crop.x+crop.width-inset)-x,height:Math.ceil(crop.y+crop.height-inset)-y};
      const prior=await replay(command-1,{opaque:false,aperture:backing});
      const before=prior===null?null:Buffer.from(prior,'base64');
      if (before?.length!==4*backing.width*backing.height || !before.every(value=>value===255)) return null;
      const {bounds:clipBounds,radius:clipRadius}=popup.isolated_shadow_group;
      const clip={bounds:clipBounds,radius:clipRadius};
      const control=await focusControl({bounds,paint:focusControlPaint(node),popup:clip});
      if (!control) return null;
      const rgb=await decode({png:control.png,width:crop.width,height:crop.height});
      return {source,layer_id:layer.layerId,command,bounds,radius,
        focus_prefix:{source:'independent Chromium clipped focus control',last_command:command+3,
          width:crop.width,height:crop.height,rgb,backdrop_command:command-1,
          backdrop_sha256:crypto.createHash('sha256').update(before).digest('hex'),
          popup_backdrop:popup.backend_node_id,popup_clip:clip,layer_origin:layer.transform.slice(12,14)}};
    }
    // Keep the transforms/knockout clip but no earlier paint in the shared layer.
    const rgb=await replay(command+1,{from:command});
    if (rgb===null) return null;
    const result={source,layer_id:layer.layerId,command,bounds,radius,width:crop.width,height:crop.height,
      rgb};
    if (width<=1920 && height<=3072) {
      const first=command-1,last=command+3;
      // The actual layer starts on white or, on a separate compositor layer,
      // is transparent before drawing this control. Popup clipping can touch
      // the outer halo, so only prove the editor's body in that case.
      const inset=2*scale;
      const backing=popup?{x:crop.x+inset,y:crop.y+inset,width:crop.width-2*inset,height:crop.height-2*inset}:crop;
      const prior=await replay(first,{opaque:false,aperture:backing});
      const before=prior===null?null:Buffer.from(prior,'base64');
      const opaque=before?.length===4*backing.width*backing.height && before.every(value=>value===255);
      const transparent=scale===1.5 && !popup && !layer.rootSurface &&
        before?.length===4*backing.width*backing.height && before.every(value=>value===0);
      const prefix={last_command:last,width:crop.width,height:crop.height,backdrop_command:first};
      if (transparent && focusControl) {
        // Snapshot playback does not reproduce device-space rasterization of
        // a separately composited layer. Use its measured placement in a
        // clean browser context and crop the resulting full device capture.
        const compositorBounds={x:layer.transform[12],y:layer.transform[13],width:layer.width,height:layer.height};
        const control=await focusControl({bounds,paint:focusControlPaint(node),compositorBounds});
        if (control) {
          const deviceAperture={x:aperture.x*scale,y:aperture.y*scale,width:crop.width,height:crop.height};
          const body=await decode({png:control.png,width:control.width,height:control.height,crop:deviceAperture});
          if (body!==null) {
            result.compositor_bounds=compositorBounds;
            result.focus_prefix={...prefix,source:'independent Chromium composited focus control',rgb:body,
              backdrop_sha256:crypto.createHash('sha256').update(before).digest('hex'),
              transparent_backdrop:true,compositor_bounds:control.compositorBounds};
          }
        }
      } else if (opaque) {
        const body=await replay(last);
        if (body!==null) result.focus_prefix={...prefix,source,rgb:body,
          backdrop_sha256:crypto.createHash('sha256').update(before).digest('hex'),
          ...(popup?{popup_backdrop:popup.backend_node_id}:{})};
      }
    }
    return result;
  } finally {
    await cdp.send('LayerTree.releaseSnapshot',{snapshotId});
  }
}

async function observeHardShadowBackdrop(cdp,node,compositorLayers,logByLayer,dpr) {
  const bounds=node.actual.bounds;
  const candidates=compositingLayersForBounds(compositorLayers,bounds).filter(layer=>
    layer.backendNodeId===node.backend_node_id && layer.transform[12]===bounds.x-2 &&
    layer.transform[13]===bounds.y-2 && layer.width===bounds.width+4 && layer.height===bounds.height+4);
  if (candidates.length!==1) return null;
  const [layer]=candidates;
  const log=await compositorCommands(cdp,layer,logByLayer);
  const [clear,save,translate,push,clip,draw,pop,fill,stroke]=log;
  if (clear?.method!=='drawPaint' || clear.params.paint?.color!=='#00000000' ||
      clear.params.paint.blendMode!=='Src' || save?.method!=='save' || translate?.method!=='translate' ||
      push?.method!=='save' || clip?.method!=='clipRRect' || clip.params['SkRegion::Op']!=='kDifference_Op' ||
      clip.params.softClipEdgeStyle!==true || draw?.method!=='drawRRect' || pop?.method!=='restore' ||
      draw.params.paint?.color!=='#FF000000' || draw.params.paint.styleName!=='Fill') return null;
  const {dx,dy}=translate.params;
  const aperture={left:2-dx,top:2-dy,right:2-dx+bounds.width,bottom:2-dy+bounds.height};
  const inner=clip.params.rrect;
  const outer=draw.params.rrect;
  const radius=inner.upperLeftRadius?.xRadius+1;
  const isRadius=(r,value)=>r.type==='Simple' && skCorners.every(corner=>
    r[corner]?.xRadius===value && r[corner]?.yRadius===value);
  if (radius<=1 || !rectMatches(inner,aperture,1) || !isRadius(inner,radius-1) ||
      !rectMatches(outer,aperture,-2) || !isRadius(outer,radius+2)) return null;
  const result={source:'Chromium LayerTree.snapshotCommandLog',layer_id:layer.layerId,command:5,bounds,radius};
  const focusBox=(entry,color,kind)=>entry?.method==='drawRRect' && entry.params.paint?.color===color &&
    entry.params.paint.styleName===kind && normalSourceOver(entry.params.paint) &&
    rectMatches(entry.params.rrect,aperture,.5) && isRadius(entry.params.rrect,radius-.5);
  if (dpr!==1 || ![bounds.x,bounds.y,layer.width,layer.height].every(Number.isInteger) ||
      layer.width>512 || layer.height>128 ||
      !focusBox(fill,'#FFFFFFFF','Fill') || !focusBox(stroke,'#FF1677FF','Stroke') ||
      stroke.params.paint.strokeWidth!==1) return result;
  const {snapshotId}=await cdp.send('LayerTree.makeSnapshot',{layerId:layer.layerId});
  try {
    const {commandLog}=await cdp.send('LayerTree.snapshotCommandLog',{snapshotId});
    if (JSON.stringify(commandLog.slice(0,9))!==JSON.stringify(log.slice(0,9))) return result;
    const {dataURL}=await cdp.send('LayerTree.replaySnapshot',{snapshotId,scale:1,toStep:8});
    const prefix='data:image/png;base64,';
    if (typeof dataURL!=='string' || !dataURL.startsWith(prefix) || dataURL.length>131072)
      throw new Error('bounded Chromium focus snapshot unavailable');
    const width=layer.width,height=layer.height;
    const input={png:dataURL.slice(prefix.length),width,height};
    const rgb=await cdp.send('Runtime.evaluate',{
      expression:`(${snapshotColorBytes.toString()})(${JSON.stringify(input)})`,
      awaitPromise:true,returnByValue:true});
    if (rgb.exceptionDetails || typeof rgb.result?.value!=='string')
      throw new Error('Chromium focus snapshot could not be decoded');
    result.focus_prefix={source:'Chromium LayerTree.replaySnapshot',last_command:8,
      width,height,rgb:rgb.result.value};
    return result;
  } finally {
    await cdp.send('LayerTree.releaseSnapshot',{snapshotId});
  }
}

function clippedBlackTextCommand(log,index,layer,space,nodes,
  {before=Infinity,opacity=.25,roundedClip=false,opacityOwner=null}={}) {
  const [save,clip,draw,restore]=log.slice(index-2,index+2);
  const rect=clip.params?.rect;
  const paint=draw.params?.paint;
  const channel=/^#([0-9A-F]{2})000000$/.exec(paint?.color);
  const alpha=channel ? Number.parseInt(channel[1],16) : 0;
  if (save.method!=='save' || clip.method!=='clipRect' || clip.params['SkRegion::Op']!=='kIntersect_Op' ||
      clip.params.softClipEdgeStyle!==true || draw.method!=='drawTextBlob' ||
      alpha===0 || paint.styleName!=='Fill' || paint.flags!=='AntiAlias' || !normalSourceOver(paint) ||
      restore.method!=='restore' || !rect || (!roundedClip && draw.params.x!==rect.left)) return null;
  const dx=layer.transform[12]+space.dx,dy=layer.transform[13]+space.dy;
  const bounds={x:rect.left+dx,y:rect.top+dy,width:rect.right-rect.left,height:rect.bottom-rect.top};
  const baseline=draw.params.y+dy;
  if (![...Object.values(bounds),baseline].every(Number.isInteger) || bounds.width<=0 || bounds.height<=0) return null;
  const matches=nodes.filter(node=>{
    const actual=node.actual?.bounds,text=node.actual?.text;
    const groups=node.composition_group_path.filter(group=>group.opacity!=='1');
    if (node.node_type!==3 || !actual || node.paint_order>=before ||
        (opacityOwner===null ? groups.length!==0 :
          groups.length!==1 || groups[0].backend_node_id!==opacityOwner) ||
        typeof text?.content!=='string' || !text.semantic_groups?.length) return false;
    const sameClip=roundedClip
      ? actual.x===draw.params.x+dx && Math.round(actual.x)===bounds.x && actual.y===bounds.y &&
        Math.round(actual.x+actual.width)===bounds.x+bounds.width && actual.height===bounds.height
      : Object.keys(bounds).every(key=>bounds[key]===actual[key]);
    if (!sameClip) return false;
    const color=node.style.color;
    const opacityMatch=/^rgba\(0, 0, 0, (\d*\.?\d+)\)$/.exec(color);
    const actualOpacity=color==='rgb(0, 0, 0)' ? 1 : Number(opacityMatch?.[1]);
    if ((opacity!==null && actualOpacity!==opacity) || Math.round(actualOpacity*255)!==alpha) return false;
    const groupOpacity=opacityOwner===null ? 1 : Number(groups[0].opacity);
    const bytes=new TextEncoder().encode(text.content);
    // A real space has an advance but no outline or baseline receipt.
    return text.semantic_groups.some(group=>group.inline_ink?.baseline===baseline) &&
      text.semantic_groups.every(group=>group.color===color && group.opacity===groupOpacity &&
        (group.inline_ink?.baseline===baseline || (group.inline_ink===null &&
          Number.isInteger(group.byte_begin) && group.byte_end===group.byte_begin+1 &&
          bytes[group.byte_begin]===0x20)));
  });
  return matches.length===1 ? {node:matches[0].backend_node_id,command:index,bounds,baseline,
    ...(roundedClip || opacityOwner!==null ? {alpha} : {})} : null;
}

function leadingShadowText(log,layer,popup,nodes,witness) {
  if (witness.clip_command!==8 || log[7]?.method!=='save') return null;
  const space=paintSpace(log,layer);
  return space?.start===3 ? clippedBlackTextCommand(log,5,layer,space,nodes,{before:popup.paint_order}) : null;
}

async function opaqueLeadingShadowText(cdp,log,layer,popup,nodes,witness) {
  const clip=witness.clip_command, command=clip-3;
  if (command<9 || log[clip-1]?.method!=='save') return null;
  const space=paintSpace(log,layer);
  if (!space) return null;
  const text=clippedBlackTextCommand(log,command,layer,space,nodes,{before:popup.paint_order,opacity:.88});
  if (!text) return null;
  const ink=nodes.find(node=>node.backend_node_id===text.node);
  const trigger=nodes.find(node=>node.backend_node_id===layer.backendNodeId &&
    node.style['background-color']==='rgb(255, 255, 255)' && ink.ancestry.includes(node.backend_node_id));
  if (!trigger || ink.ancestry.includes(popup.backend_node_id) ||
      !nodes.some(node=>node.actual?.tag==='INPUT' && node.actual.editor?.value===ink.actual.text.content &&
                          ink.ancestry.includes(node.backend_node_id))) return null;
  const witnessPixels=await replayLeadingShadowText(cdp,log,layer,text,witness,255);
  return witnessPixels ? {...witnessPixels,trigger:trigger.backend_node_id} : null;
}

async function replayLeadingShadowText(cdp,log,layer,text,witness,backdropByte) {
  const command=text.command, shadowsEnd=witness.white_fill_command-1;
  if (log[shadowsEnd]?.method!=='restore' || shadowsEnd<=witness.clip_command ||
      layer.width>768 || layer.height>384) return null;
  const crop={...text.bounds,x:text.bounds.x-layer.transform[12],y:text.bounds.y-layer.transform[13]};
  if (crop.x<0 || crop.y<0 || crop.width>512 || crop.height>40 ||
      crop.x+crop.width>layer.width || crop.y+crop.height>layer.height) return null;
  const {snapshotId}=await cdp.send('LayerTree.makeSnapshot',{layerId:layer.layerId});
  try {
    const {commandLog}=await cdp.send('LayerTree.snapshotCommandLog',{snapshotId});
    if (JSON.stringify(commandLog.slice(0,shadowsEnd+1))!==JSON.stringify(log.slice(0,shadowsEnd+1))) return null;
    const replay=async (last,opaque)=>{
      const {dataURL}=await cdp.send('LayerTree.replaySnapshot',{snapshotId,scale:1,toStep:last});
      const prefix='data:image/png;base64,';
      if (typeof dataURL!=='string' || !dataURL.startsWith(prefix) || dataURL.length>131072) return null;
      const input={png:dataURL.slice(prefix.length),width:layer.width,height:layer.height,crop,opaque};
      const item=await cdp.send('Runtime.evaluate',{
        expression:`(${snapshotColorBytes.toString()})(${JSON.stringify(input)})`,awaitPromise:true,returnByValue:true});
      return !item.exceptionDetails && typeof item.result?.value==='string'?item.result.value:null;
    };
    const seed=await replay(command-1,false);
    const backdrop=seed===null?null:Buffer.from(seed,'base64');
    if (backdrop?.length!==4*crop.width*crop.height || !backdrop.every(value=>value===backdropByte)) return null;
    const inkRgb=await replay(command,true),shadowedRgb=await replay(shadowsEnd,true);
    if (inkRgb===null || shadowedRgb===null) return null;
    return {...text,body_command:shadowsEnd,
      backdrop_sha256:crypto.createHash('sha256').update(backdrop).digest('hex'),ink_rgb:inkRgb,shadowed_rgb:shadowedRgb};
  } finally {
    await cdp.send('LayerTree.releaseSnapshot',{snapshotId});
  }
}

async function separateShadowText(cdp,layers,popupLayer,popup,witness,nodes,logByLayer) {
  const popupIndex=layers.indexOf(popupLayer);
  const parent=popupLayer.parentLayerId;
  if (witness.clip_command!==4 || !parent || popupIndex<=0) return null;
  const candidates=nodes.filter(node=>node.node_type===3 && node.paint_order<popup.paint_order &&
    node.style.color==='rgba(0, 0, 0, 0.25)');
  const matches=[];
  for (const [index,layer] of layers.slice(0,popupIndex).entries()) {
    if (!layer.drawsContent || layer.parentLayerId!==parent || !layer.backendNodeId ||
        !layer.transform?.every((v,i)=>i===12 || i===13 || v===(i%5===0?1:0)) ||
        layer.transform.length!==16) continue;
    const owners=candidates.filter(node=>node.ancestry.includes(layer.backendNodeId));
    if (!owners.length) continue;
    const log=await compositorCommands(cdp,layer,logByLayer);
    const space=paintSpace(log,layer);
    // With the text last in its own sibling layer, verify the clip and
    // draw occur inside the initial transform, outside other saved clips.
    if (!space || log.length<9 || log.at(-1).method!=='restore') continue;
    const textIndex=log.length-3;
    let depth=space.depth;
    for (const {method} of log.slice(space.start,textIndex-2)) {
      if (depth===space.depth && ['clipRect','clipRRect','clipPath','translate','setMatrix','scale',
        'concat','concat44','setM44','restore'].includes(method)) {
        depth=-1;
        break;
      }
      if (method==='save' || method==='saveLayer') depth++;
      if (method==='restore') depth--;
    }
    if (depth!==space.depth) continue;
    const matched=clippedBlackTextCommand(log,textIndex,layer,space,owners,{before:popup.paint_order});
    if (matched && compositingLayersForBounds([layer,popupLayer],matched.bounds).length===2)
      matches.push({...matched,layer_id:layer.layerId,parent_layer_id:parent,paint_order:[index,popupIndex]});
  }
  return matches.length===1 ? matches[0] : null;
}

function opaquePopupOptionPaint(log,layer,popup,witness,nodes,dpr) {
  const white=witness.white_fill_command;
  const space=paintSpace(log,layer);
  const [body,bodyClip,list,listClip,row,offset,tint,text,textClip,ink,restore]=log.slice(white+1,white+12);
  const isClip=(entry,kind)=>entry?.method===kind && entry.params['SkRegion::Op']==='kIntersect_Op' &&
    entry.params.softClipEdgeStyle===true;
  const shape=(entry,method,color)=>entry?.method===method && entry.params.paint?.color===color &&
    entry.params.paint.styleName==='Fill' && entry.params.paint.flags==='AntiAlias' &&
    normalSourceOver(entry.params.paint);
  if (!space || body?.method!=='save' || !isClip(bodyClip,'clipRRect') ||
      JSON.stringify(bodyClip.params.rrect)!==JSON.stringify(log[white].params.rrect) ||
      list?.method!=='save' || !isClip(listClip,'clipRect') || row?.method!=='save' ||
      offset?.method!=='translate' || !shape(tint,'drawRRect','#0A000000') ||
      text?.method!=='save' || !isClip(textClip,'clipRect') ||
      !shape(ink,'drawTextBlob','#E0000000') || restore?.method!=='restore') return null;
  const dx=layer.transform[12]+space.dx+offset.params.dx;
  const dy=layer.transform[13]+space.dy+offset.params.dy;
  const bounds=rect=>({x:rect.left+dx,y:rect.top+dy,width:rect.right-rect.left,height:rect.bottom-rect.top});
  const optionBounds=bounds(tint.params.rrect),textBounds=bounds(textClip.params.rect);
  const listBounds=bounds({left:listClip.params.rect.left-offset.params.dx,
    top:listClip.params.rect.top-offset.params.dy,right:listClip.params.rect.right-offset.params.dx,
    bottom:listClip.params.rect.bottom-offset.params.dy});
  const contains=(outer,inner)=>outer.x<=inner.x && outer.y<=inner.y &&
    outer.x+outer.width>=inner.x+inner.width && outer.y+outer.height>=inner.y+inner.height;
  const drawX=ink.params.x+dx;
  if (![...Object.values(optionBounds),...Object.values(textBounds),ink.params.y+dy].every(Number.isInteger) ||
      !Number.isInteger(drawX*(dpr===1.5?64:1)) ||
      !contains(listBounds,optionBounds) || !contains(optionBounds,textBounds)) return null;
  const options=nodes.filter(node=>node.ancestry.includes(popup.backend_node_id) &&
    node.paint_order>popup.paint_order && node.style['background-color']==='rgba(0, 0, 0, 0.04)' &&
    Object.keys(optionBounds).every(key=>optionBounds[key]===node.actual?.bounds?.[key]));
  if (options.length!==1) return null;
  const option=options[0];
  const texts=nodes.filter(node=>{
    const glyphs=node.actual?.text?.semantic_groups?.map(group=>group.inline_ink).filter(Boolean);
    return node.node_type===3 && node.ancestry.includes(option.backend_node_id) &&
      node.style.color==='rgba(0, 0, 0, 0.88)' && glyphs?.length>0 &&
      contains(textBounds,node.actual.bounds) && node.actual.bounds.x===drawX &&
      glyphs.every(glyph=>glyph.baseline===ink.params.y+dy);
  });
  if (texts.length!==1) return null;
  return {option:option.backend_node_id,text:texts[0].backend_node_id,
    tint_command:white+7,ink_command:white+10,option_bounds:optionBounds,text_clip:textBounds};
}

async function clearShadowCorners(cdp,log,layer,bounds,witness,dpr) {
  const scale=2*dpr;
  const [left,top,span,lines,radius]=[bounds.x,bounds.y,bounds.width,bounds.height,witness.radius]
    .map(value=>value*dpr);
  const [originX,originY,width,height]=[layer.transform[12],layer.transform[13],layer.width,layer.height]
    .map(value=>value*scale);
  if (!witness.white_fill_command || layer.width>768 || layer.height>384 || radius<1 || radius>32 ||
      2*radius>Math.min(span,lines) ||
      ![left,top,span,lines,radius,originX,originY,width,height].every(Number.isInteger)) return null;
  const size=2*radius+2;
  const corners=[[0,0],[span-radius,0],[0,lines-radius],[span-radius,lines-radius]];
  const crops=corners.map(([x,y])=>({x:2*(left+x)-originX-1,y:2*(top+y)-originY-1,width:size,height:size}));
  if (crops.some(crop=>crop.x<0 || crop.y<0 || crop.x+size>width || crop.y+size>height)) return null;
  const before=witness.clip_command-1;
  const {snapshotId}=await cdp.send('LayerTree.makeSnapshot',{layerId:layer.layerId});
  try {
    const {commandLog}=await cdp.send('LayerTree.snapshotCommandLog',{snapshotId});
    if (JSON.stringify(commandLog.slice(0,before+2))!==JSON.stringify(log.slice(0,before+2))) return null;
    const {dataURL}=await cdp.send('LayerTree.replaySnapshot',{snapshotId,scale,toStep:before});
    const prefix='data:image/png;base64,';
    if (typeof dataURL!=='string' || !dataURL.startsWith(prefix) || dataURL.length>1048576) return null;
    const image={png:dataURL.slice(prefix.length),width,height,opaque:false};
    const sample=await cdp.send('Runtime.evaluate',{
      expression:`Promise.all(${JSON.stringify(crops)}.map(crop=>(
        ${snapshotColorBytes.toString()})({...(${JSON.stringify(image)}),crop})))`,
      awaitPromise:true,returnByValue:true});
    const encoded=sample.result?.value;
    if (sample.exceptionDetails || !Array.isArray(encoded) || encoded.length!==corners.length ||
        encoded.some(value=>typeof value!=='string')) return null;
    const mask=Buffer.alloc(corners.length*radius*radius);
    for (let corner=0;corner<corners.length;++corner) {
      const bytes=Buffer.from(encoded[corner],'base64');
      if (bytes.length!==4*size*size) return null;
      for (let y=0;y<radius;++y) for (let x=0;x<radius;++x) {
        // A physical pixel covers two samples per dimension at this scale.
        // Also require the adjacent samples to be clear on all sides.
        let empty=true;
        for (let dy=0;dy<4;++dy) for (let dx=0;dx<4;++dx) {
          if (bytes[4*((2*y+dy)*size+2*x+dx)+3]!==0) empty=false;
        }
        mask[(corner*radius+y)*radius+x]=Number(empty);
      }
    }
    if (!mask.some(Boolean)) return null;
    return {source:'Chromium LayerTree.replaySnapshot',before_command:before,scale,radius_px:radius,
      mask:mask.toString('base64'),sha256:crypto.createHash('sha256').update(mask).digest('hex')};
  } finally {
    await cdp.send('LayerTree.releaseSnapshot',{snapshotId});
  }
}

async function observeIsolatedShadowGroup(cdp, node, compositorLayers, logByLayer, nodes, dpr) {
  const bounds=node.actual.bounds;
  const matrix=[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1];
  const layers=compositorLayers.filter(layer=>layer.drawsContent && layer.transform?.length===matrix.length &&
    layer.transform.every((value,i)=>i===12 || i===13 || value===matrix[i]) &&
    layer.transform[12]<=bounds.x && layer.transform[13]<=bounds.y &&
    layer.transform[12]+layer.width>=bounds.x+bounds.width && layer.transform[13]+layer.height>=bounds.y+bounds.height);
  const matches=[];
  for (const layer of layers) {
    const log=await compositorCommands(cdp,layer,logByLayer);
    // Hit-test rectangles can change when the popup shares a layer with its
    // trigger. Match the exact rounded knockout and its shadow draws.
    const witness=isolatedShadowCommands(log,layer,bounds);
    if (witness) {
      const leading=dpr===1?leadingShadowText(log,layer,node,nodes,witness):null;
      const text=leading?(await replayLeadingShadowText(cdp,log,layer,leading,witness,0) ?? leading):null;
      const separate=dpr===1 && !text
        ?await separateShadowText(cdp,compositorLayers,layer,node,witness,nodes,logByLayer):null;
      const opaqueText=dpr===1 && !text && !separate?await opaqueLeadingShadowText(cdp,log,layer,node,nodes,witness):null;
      const option=(dpr===1 || dpr===1.5)?opaquePopupOptionPaint(log,layer,node,witness,nodes,dpr):null;
      const prefix=dpr===1.5?clippedShadowPrefix(log,layer,witness.clip_command,node,nodes):null;
      const clearCorners=dpr===1.5 && !prefix?await clearShadowCorners(cdp,log,layer,bounds,witness,dpr):null;
      const outlines=dpr===1.5 && !prefix?await shadowOutlinePrefixMembers(cdp,log,layer,witness,nodes,dpr):[];
      const svgs=shadowSvgPrefixMembers(log,layer,witness,nodes,outlines);
      const compositorBounds={x:layer.transform[12],y:layer.transform[13],width:layer.width,height:layer.height};
      matches.push({source:'Chromium LayerTree.snapshotCommandLog',layer_id:layer.layerId,bounds,...witness,
        compositor_bounds:compositorBounds,
        ...(text?{leading_text:text}:separate?{separate_text:separate,parent_layer_id:layer.parentLayerId}:{}),
        ...(opaqueText?{opaque_leading_text:opaqueText}:{}),
        ...(option?{opaque_option_ink:option}:{}),
        ...(clearCorners?{clear_corner_prefix:clearCorners}:{}),
        ...(outlines.length?{outline_prefix_members:outlines}:{}),
        ...(svgs.length?{svg_prefix_members:svgs}:{}),
        ...(prefix??{})});
    }
  }
  return matches.length===1 ? matches[0] : null;
}

function rasterizeSvgViewport({source,em,phaseX,phaseY,width,height}) {
  const guard=4;
  const canvas=document.createElement('canvas');
  canvas.width=width+2*guard;
  canvas.height=height+2*guard;
  const ctx=canvas.getContext('2d',{willReadFrequently:true});
  ctx.translate(guard+phaseX,guard+phaseY);
  ctx.beginPath();
  ctx.rect(0,0,em,em);
  ctx.clip();
  ctx.scale(em/1024,em/1024);
  ctx.fillStyle='white';
  ctx.fill(new Path2D(source));
  const bytes=ctx.getImageData(guard,guard,width,height).data;
  return Array.from({length:width*height},(_,index)=>bytes[4*index+3]);
}

async function observeStationarySvg(cdp, child, layers, logByLayer, dpr) {
  const member=layers.find(layer=>layer.backend_node_id===child.backendNodeId);
  if (member?.actual.attributes?.role!=='img' || member.actual.attributes['aria-label']!=='loading' ||
      !['none','matrix(1, 0, 0, 1, 0, 0)'].includes(member.style.transform)) return null;
  const paths=layers.filter(layer=>layer.node_name.toLowerCase()==='path' && layer.ancestry.includes(child.backendNodeId));
  if (paths.length!==1) return null;
  const [path]=paths;
  const svg=layers.find(layer=>layer.backend_node_id===path.ancestry[1] && layer.node_name.toLowerCase()==='svg');
  const bounds=svg?.actual.bounds;
  const transform=child.transform;
  if (svg?.actual.attributes?.viewBox!=='0 0 1024 1024' || !bounds || bounds.width!==bounds.height ||
      !Number.isInteger(bounds.width) || bounds.width<=0 || bounds.width!==child.width ||
      path.style.fill!=='rgb(255, 255, 255)' || path.style['fill-opacity']!=='1' || transform?.length!==16 ||
      ![transform[12],transform[13]].every(Number.isInteger) || transform.some((value,index)=>
        index!==12 && index!==13 && value!==([0,5,10,15].includes(index)?1:0))) return null;
  const log=await compositorCommands(cdp,child,logByLayer);
  const [clear,save,translate]=log;
  if (clear?.method!=='drawPaint' || clear.params.paint?.color!=='#00000000' ||
      clear.params.paint.blendMode!=='Src' || save?.method!=='save' || translate?.method!=='translate' ||
      translate.params.dx!==0 || !Number.isInteger(translate.params.dy)) return null;
  const start=log[3]?.method==='drawTextBlob'?4:3;
  const methods=['save','clipRect','save','concat44','drawPath','restore','restore','restore'];
  if (log.length!==start+methods.length || !methods.every((method,index)=>log[start+index].method===method))
    return null;
  const {rect,softClipEdgeStyle}=log[start+1].params;
  const matrix=log[start+3].params.matrix44;
  const scale=bounds.width/1024;
  const x=transform[12],y=transform[13]+translate.params.dy;
  const expected=[scale,0,0,0,0,scale,0,0,0,0,1,0,0,0,0,1];
  const matchesMatrix=(value,index)=>{
    if (index===1 || index===4) return Math.abs(value)<=Number.EPSILON*scale;
    // Matrix serialization retains normalization residues below one
    // representable coordinate of the float raster transform.
    if (index===12) return Math.fround(x+value)===x;
    if (index===13) return Math.fround(y+value)===y;
    return value===expected[index];
  };
  if (!rectMatches(rect,{left:0,top:0,right:bounds.width,bottom:bounds.height}) || softClipEdgeStyle!==true ||
      log[start+1].params['SkRegion::Op']!=='kIntersect_Op' || matrix?.length!==16 ||
      !matrix.every(matchesMatrix)) return null;
  const params=log[start+4].params;
  if (params.path?.fillType!=='Winding' || params.paint?.color!=='#FFFFFFFF' || params.paint.styleName!=='Fill' ||
      !normalSourceOver(params.paint)) return null;
  if (Math.abs(x-bounds.x)>.5 || Math.abs(y-bounds.y)>.5 || translate.params.dy<0 ||
      translate.params.dy+bounds.height>child.height) return null;
  const receipt={source:'Chromium LayerTree.snapshotCommandLog',path:path.backend_node_id,layer_id:child.layerId,
    command:start+4,bounds,viewport:{...bounds,x,y}};
  const source=path.actual.attributes?.d;
  const phaseX=x*dpr-Math.floor(x*dpr),phaseY=y*dpr-Math.floor(y*dpr);
  const em=bounds.width*dpr;
  const width=Math.ceil(em+phaseX),height=Math.ceil(em+phaseY);
  // Replay the observed path and its own viewBox clip in an independent
  // transparent surface. The compositor's inline clip is applied later.
  if (phaseX===.5 && width<=128 && height<=128 && typeof source==='string' && source.length<=65536) {
    const request={source,em,phaseX,phaseY,width,height};
    const {result,exceptionDetails}=await cdp.send('Runtime.evaluate',{
      expression:`(${rasterizeSvgViewport.toString()})(${JSON.stringify(request)})`,returnByValue:true});
    if (exceptionDetails || !Array.isArray(result?.value) || result.value.length!==width*height)
      throw new Error('independent stationary SVG viewport raster unavailable');
    receipt.inline_clip_source={source:'Chromium Canvas Path2D',phase_x:phaseX,phase_y:phaseY,
      width,height,alpha:result.value};
  }
  return receipt;
}

async function observeClippedOpacityBody(cdp,node,layer,logByLayer) {
  const bounds=node.actual.bounds;
  const fillColor={'rgb(22, 119, 255)':'#FF1677FF','rgb(64, 150, 255)':'#FF4096FF'}[node.style['background-color']];
  if (node.style.opacity!=='0.65' || node.style['box-shadow']!=='rgba(5, 145, 255, 0.1) 0px 2px 0px 0px' ||
      node.style['background-image']!=='none' || !fillColor || layer.width!==bounds.width ||
      layer.height!==bounds.height+2 || node.actual.clips.length) return null;
  const width=layer.width*1.5,height=layer.height*1.5;
  if (![width,height,bounds.x*1.5,bounds.y*1.5].every(Number.isInteger) || width>512 || height>128) return null;
  const log=await compositorCommands(cdp,layer,logByLayer);
  const [clear,save,translate,push,cut,shiftSave,shift,shadow,shiftRestore,pop,clipSave,clip,fill,clipRestore]=log;
  if (clear?.method!=='drawPaint' || clear.params.paint?.color!=='#00000000' ||
      clear.params.paint.blendMode!=='Src' || save?.method!=='save' || translate?.method!=='translate' ||
      push?.method!=='save' || shiftSave?.method!=='save' || shift?.method!=='translate' ||
      shift.params.dx!==0 || shift.params.dy!==2 || shiftRestore?.method!=='restore' || pop?.method!=='restore' ||
      clipSave?.method!=='save' || clipRestore?.method!=='restore') return null;
  const box={left:-translate.params.dx,top:-translate.params.dy,
    right:-translate.params.dx+bounds.width,bottom:-translate.params.dy+bounds.height};
  const radius=clip?.params?.rrect?.upperLeftRadius?.xRadius;
  const rounded=(rect,inset)=>rect?.type==='Simple' && rectMatches(rect,box,inset) && skCorners.every(corner=>
    rect[corner]?.xRadius===radius-inset && rect[corner]?.yRadius===radius-inset);
  const roundedClip=(entry,op,inset)=>entry?.method==='clipRRect' && entry.params['SkRegion::Op']===op &&
    entry.params.softClipEdgeStyle===true && rounded(entry.params.rrect,inset);
  if (!(radius>1) || !roundedClip(cut,'kDifference_Op',1) || !roundedClip(clip,'kIntersect_Op',0) ||
      shadow?.method!=='drawRRect' || shadow.params.paint?.color!=='#FF000000' ||
      !rounded(shadow.params.rrect,0) || fill?.method!=='drawRect' || fill.params.paint?.color!==fillColor ||
      fill.params.paint.styleName!=='Fill' || !normalSourceOver(fill.params.paint) || !rectMatches(fill.params.rect,box)) return null;
  const {snapshotId}=await cdp.send('LayerTree.makeSnapshot',{layerId:layer.layerId});
  try {
    const {commandLog}=await cdp.send('LayerTree.snapshotCommandLog',{snapshotId});
    if (JSON.stringify(commandLog.slice(0,14))!==JSON.stringify(log.slice(0,14))) return null;
    const {dataURL}=await cdp.send('LayerTree.replaySnapshot',{snapshotId,scale:1.5,toStep:12});
    const prefix='data:image/png;base64,';
    if (typeof dataURL!=='string' || !dataURL.startsWith(prefix) || dataURL.length>131072)
      throw new Error('bounded Chromium opacity body unavailable');
    const input={png:dataURL.slice(prefix.length),width,height,opaque:false};
    const bytes=await cdp.send('Runtime.evaluate',{
      expression:`(${snapshotColorBytes.toString()})(${JSON.stringify(input)})`,awaitPromise:true,returnByValue:true});
    if (bytes.exceptionDetails || typeof bytes.result?.value!=='string') throw new Error('Chromium opacity body could not be decoded');
    return {source:'Chromium LayerTree.replaySnapshot',last_command:12,width,height,radius,rgba:bytes.result.value};
  } finally {
    await cdp.send('LayerTree.releaseSnapshot',{snapshotId});
  }
}

async function observeOpacitySurface(cdp, node, layers, compositorLayers, logByLayer, dpr) {
  const bounds=node.actual.bounds;
  const owner=compositorLayers.filter(layer=>layer.drawsContent && layer.backendNodeId===node.backend_node_id &&
    layer.scrollRects?.some(({type,rect})=>type==='TouchEventHandler' && rect.x===0 && rect.y===0 &&
      rect.width===bounds.width && rect.height===bounds.height));
  if (owner.length!==1) return null;
  const descendants=new Set(layers.filter(layer=>layer.backend_node_id!==node.backend_node_id &&
    layer.ancestry.includes(node.backend_node_id) &&
    layer.composition_group_path.filter(group=>group.opacity!=='1').length===1).map(layer=>layer.backend_node_id));
  const children=compositorLayers.filter(layer=>layer.drawsContent && descendants.has(layer.backendNodeId) &&
    layer.parentLayerId===owner[0].parentLayerId && layer.width>0 && layer.height>0);
  if (children.length!==1) return null;
  const [child]=children;
  const childReasons=await cdp.send('LayerTree.compositingReasons',{layerId:child.layerId});
  if (!childReasons.compositingReasonIds?.includes('ActiveTransformAnimation')) return null;
  const content=owner[0];
  const identity=[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1];
  const origin=content.transform;
  // The isolated raster uses the compositor aperture, even when its left
  // edge clips the AA support of a path touching the content box.
  const extent=origin?.length===16 && origin[12]===bounds.x && origin[13]===bounds.y &&
    origin.every((value,index)=>index===12 || index===13 || value===identity[index])
    ? [content.width,content.height] : null;
  const svg=dpr===1.5 && extent ? await observeStationarySvg(cdp,child,layers,logByLayer,dpr) : null;
  const body=dpr===1.5 && extent ? await observeClippedOpacityBody(cdp,node,content,logByLayer) : null;
  return {source:'Chromium LayerTree',owner:node.backend_node_id,member:child.backendNodeId,extent,
    owner_layer:owner[0].layerId,member_layer:child.layerId,parent_layer:child.parentLayerId,
    ...(svg?{svg_paint:svg}:{}),...(body?{clipped_body:body}:{})};
}

async function bindIsolatedOpacityInk(cdp, owner, nodes, layers, logByLayer) {
  const candidates=compositingLayersForBounds(layers,owner.actual.bounds).filter(layer=>
    layer.backendNodeId===owner.backend_node_id && layer.parentLayerId);
  if (candidates.length!==1) return;
  const [layer]=candidates;
  const log=await compositorCommands(cdp,layer,logByLayer);
  const space=paintSpace(log,layer);
  if (space?.start!==3 || log.length!==8 || log[7]?.method!=='restore') return;
  // The layer clears to transparent and paints a single clipped text blob
  // with its original ink alpha. Chromium applies the owner's opacity later.
  const match=clippedBlackTextCommand(log,5,layer,space,nodes,{opacity:null,opacityOwner:owner.backend_node_id});
  if (!match) return;
  const text=nodes.find(node=>node.backend_node_id===match.node);
  if (!text.ancestry.includes(owner.backend_node_id)) return;
  text.isolated_opacity_ink={source:'Chromium LayerTree.snapshotCommandLog',owner:owner.backend_node_id,
    layer_id:layer.layerId,command:match.command,alpha:match.alpha,bounds:match.bounds};
}

export async function observePaintStack(cdp, identities, {nonce,step,revision,viewport,compositorLayers=[],focusControl}) {
  const liveViewport=(await cdp.send('Runtime.evaluate',{expression:'({scroll_x:scrollX,scroll_y:scrollY,width:innerWidth,height:innerHeight,dpr:devicePixelRatio})',returnByValue:true})).result.value;
  const objectGroup = 'readonly-paint-roots';
  let roots;
  try {
    const resolved = await Promise.all([...new Set(identities)].map(async identity => {
      const remote = await cdp.send('Runtime.evaluate',{
        expression: 'window.__reference.element(' + JSON.stringify(identity) + ')', objectGroup});
      if (!remote.result.objectId) return null;
      const {node} = await cdp.send('DOM.describeNode',{objectId:remote.result.objectId});
      return {identity,backend_node_id:node.backendNodeId};
    }));
    roots = resolved.filter(Boolean);
  } finally {
    await cdp.send('Runtime.releaseObjectGroup', {objectGroup});
  }
  const snapshot=await cdp.send('DOMSnapshot.getSnapshot',{computedStyleWhitelist:paintStyleNames,
    includeUserAgentShadowTree:true,includePaintOrder:true});
  const parent=new Map();
  for(let i=0;i<snapshot.domNodes.length;i++)for(const child of snapshot.domNodes[i].childNodeIndexes??[])parent.set(child,i);
  const indexByBackend=new Map(snapshot.domNodes.map((n,i)=>[n.backendNodeId,i]));
  const rootIndices=roots.map(r=>({...r,index:indexByBackend.get(r.backend_node_id)}));
  const owners=index=>rootIndices.filter(root=>{
    for(let current=index;current!==undefined;current=parent.get(current))if(current===root.index)return true;
    return false;
  }).map(root=>root.identity);
  const ownedLayouts=[];
  const backendNodes=new Set();
  for(let ordinal=0;ordinal<snapshot.layoutTreeNodes.length;ordinal++) {
    const layout=snapshot.layoutTreeNodes[ordinal], node=snapshot.domNodes[layout.domNodeIndex];
    const owned=owners(layout.domNodeIndex);
    if(!owned.length)continue;
    ownedLayouts.push({ordinal,layout,node,owned});
    if(!node.pseudoType)backendNodes.add(node.backendNodeId);
  }
  // Read each real node once per snapshot, even when it has multiple layout
  // fragments. Keep the final layer and ancestry order from DOMSnapshot.
  const actualNodes=await readActualNodes(cdp,[...backendNodes]);
  const layers=[];
  for(const {ordinal,layout,node,owned} of ownedLayouts) {
    const style=Object.fromEntries((snapshot.computedStyles[layout.styleIndex]?.properties??[]).map(p=>[p.name,p.value]));
    const ancestry=[];
    for(let current=layout.domNodeIndex;current!==undefined;current=parent.get(current))ancestry.push(snapshot.domNodes[current].backendNodeId);
    const actual=actualNodes.get(node.backendNodeId)??{status:'unavailable',reason:node.pseudoType
      ?'pseudo node has snapshot style/geometry only':'real node is unavailable in the current snapshot'};
    layers.push({source_material_id:nonce+'/'+node.backendNodeId+'/'+(node.pseudoType??'node'),
      backend_node_id:node.backendNodeId,owner_targets:owned,ancestry,pseudo:node.pseudoType??null,
      node_name:node.nodeName,node_type:node.nodeType,node_value:node.nodeValue,
      layout_ordinal:ordinal,paint_order:layout.paintOrder??null,stacking_context:layout.isStackingContext===true,
      bounds:{...layout.boundingBox,x:layout.boundingBox.x-liveViewport.scroll_x,y:layout.boundingBox.y-liveViewport.scroll_y},
      raw_document_bounds:layout.boundingBox,layout_text:layout.layoutText??null,inline_text_nodes:layout.inlineTextNodes??[],style,actual});
  }
  // DOMSnapshot can copy an element's opacity and stacking flag to a Text row.
  // Only element boxes establish an opacity group, including generated elements.
  const groupByNode=new Map(layers.filter(l=>l.node_type===1&&l.stacking_context).map(l=>[l.backend_node_id,l]));
  for(const layer of layers)layer.composition_group_path=layer.ancestry.slice().reverse()
    .filter(id=>groupByNode.has(id)).map(id=>({backend_node_id:id,paint_order:groupByNode.get(id).paint_order,
      opacity:groupByNode.get(id).style.opacity}));
  const layerLogs=new Map();
  const svgLayers=new Map(layers.filter(node=>node.node_name.toLowerCase()==='svg')
    .map(node=>[node.backend_node_id,node]));
  const unboundOutlines=[];
  for (const layer of layers) {
    const bounds=layer.actual.bounds;
    const opacity=Number(layer.style.opacity);
    if (bounds && bounds.y<liveViewport.height && bounds.y+bounds.height>0) {
      if (liveViewport.dpr===1.5 && layer.node_name.toLowerCase()==='path') {
        const surface=await observeIsolatedSvg(cdp,layer,svgLayers.get(layer.ancestry[1]),compositorLayers,layerLogs);
        if (surface) layer.isolated_svg_surface=surface;
      }
      const outline=opaqueOutlineGeometry(layer,liveViewport.dpr,false,undefined,true);
      if (outline) {
        const witness=await observeOpaqueOutline(cdp,layer,compositorLayers,layerLogs,outline,liveViewport);
        if (witness) layer.opaque_outline_surface=witness;
        else if (liveViewport.dpr===1.5 && !outline.shadow) unboundOutlines.push([layer,outline]);
      }
      if (layer.node_type===1 && layer.style['box-shadow']==='rgba(5, 145, 255, 0.1) 0px 0px 0px 2px' &&
          layer.style.opacity==='1' && layer.style.transform==='none' && layer.style['mix-blend-mode']==='normal' &&
          layer.composition_group_path.every(group=>group.opacity==='1')) {
        if (liveViewport.dpr===1.5) {
          const witness=await observeFocusHalo(cdp,layer,compositorLayers,layerLogs,liveViewport,null,focusControl);
          if (witness) layer.focus_halo=witness;
        } else {
          const witness=await observeHardShadowBackdrop(cdp,layer,compositorLayers,layerLogs,liveViewport.dpr);
          if (witness) layer.hard_shadow_backdrop=witness;
          else if (liveViewport.dpr===1) {
            const halo=await observeFocusHalo(cdp,layer,compositorLayers,layerLogs,liveViewport);
            if (halo) layer.focus_halo=halo;
          }
        }
      }
    }
    if (layer.node_type===1 && bounds && opacity===1 &&
        bounds.y<liveViewport.height && bounds.y+bounds.height>0 &&
        layer.style['background-color']==='rgba(0, 0, 0, 0.04)' && layer.style.transform==='none' &&
        layer.style['mix-blend-mode']==='normal' && layer.composition_group_path.every(group=>group.opacity==='1')) {
      const witness=await observeIsolatedTint(cdp,layer,layers,compositorLayers,layerLogs);
      if (witness) layer.isolated_tint=witness;
    }
    if (layer.node_type===1 && bounds && layer.stacking_context && opacity>0 && opacity<1 &&
        bounds.y<liveViewport.height && bounds.y+bounds.height>0 &&
        layer.style.transform==='none' && layer.style['mix-blend-mode']==='normal' &&
        layer.composition_group_path.every(group=>group.backend_node_id===layer.backend_node_id || group.opacity==='1')) {
      const witness=await observeOpacitySurface(cdp,layer,layers,compositorLayers,layerLogs,liveViewport.dpr);
      if (witness) layer.opacity_surface=witness;
      if (liveViewport.dpr===1.5) await bindIsolatedOpacityInk(cdp,layer,layers,compositorLayers,layerLogs);
    }
    if (layer.node_type!==1 || !bounds || !layer.stacking_context ||
        !layer.owner_targets.some(identity=>identity.endsWith('.popup')) ||
        !layer.style['box-shadow'] || layer.style['box-shadow']==='none' ||
        bounds.y>=liveViewport.height || bounds.y+bounds.height<=0 ||
        layer.style.transform!=='none' || layer.composition_group_path.some(group=>group.opacity!=='1')) continue;
    const witness=await observeIsolatedShadowGroup(cdp,layer,compositorLayers,layerLogs,layers,liveViewport.dpr);
    if (witness) layer.isolated_shadow_group=witness;
  }
  // The same-layer shadow lookup can bind an outline during the first pass.
  // Replay the viewport before each remaining candidate's own draw command.
  for (const [node,geometry] of unboundOutlines) {
    if (node.opaque_outline_surface) continue;
    const witness=await observeOpaqueOutline(cdp,node,compositorLayers,layerLogs,geometry,liveViewport,true);
    if (witness) node.opaque_outline_surface=witness;
  }
  if (liveViewport.dpr===1 || (liveViewport.dpr===1.5 && focusControl)) {
    const popups=layers.filter(layer=>layer.isolated_shadow_group);
    for (const node of layers) {
      if (liveViewport.dpr===1 && !node.opaque_outline_surface && node.actual.clips?.length===0 &&
          popups.some(popup=>popup.paint_order>node.paint_order)) {
        const geometry=opaqueOutlineGeometry(node,1);
        if (geometry && !geometry.shadow) {
          const root=await observeRootOutline(cdp,node,compositorLayers,layerLogs,geometry,liveViewport.width);
          if (root) node.opaque_outline_surface=root;
        }
      }
      if (liveViewport.dpr===1 && node.opaque_outline_surface?.geometry.color[0]===217 &&
          node.actual.clips?.length===0) {
        const related=popups.filter(popup=>popup.paint_order>node.paint_order &&
          node.owner_targets.some(owner=>popup.owner_targets.includes(owner+'.popup')));
        if (related.length===1) {
          const [popup]=related;
          const layer=compositorLayers.find(layer=>layer.layerId===popup.isolated_shadow_group.layer_id);
          const replay=await observeShadowedOutline(cdp,node,popup,layer,layerLogs);
          if (replay) node.opaque_outline_surface.shadowed=replay;
        }
      }
      if (node.actual.clips?.length!==1) continue;
      const owners=popups.filter(popup=>node.ancestry.includes(popup.backend_node_id) && popup!==node);
      if (owners.length!==1) continue;
      const [popup]=owners;
      if (!node.focus_halo && node.actual.tag==='INPUT' && node.actual.editor?.focused &&
          node.style['box-shadow']==='rgba(5, 145, 255, 0.1) 0px 0px 0px 2px' &&
          node.style.opacity==='1' && node.style.transform==='none' && node.style['mix-blend-mode']==='normal' &&
          node.composition_group_path.every(group=>group.opacity==='1')) {
        const witness=await observeFocusHalo(cdp,node,compositorLayers,layerLogs,liveViewport,popup,focusControl);
        if (witness?.focus_prefix) node.focus_halo=witness;
      }
      if (node.opaque_outline_surface) continue;
      const paintLayer=compositorLayers.find(layer=>layer.layerId===popup.isolated_shadow_group.layer_id);
      const geometry=opaqueOutlineGeometry(node,liveViewport.dpr,true,undefined,true);
      if (!paintLayer || !geometry?.shadow) continue;
      const witness=await observePopupOutline(cdp,node,popup,paintLayer,layerLogs,geometry,liveViewport.dpr);
      if (witness) node.opaque_outline_surface=witness;
    }
  }
  const focused=layers.find(layer=>layer.actual.editor?.focused);
  if(focused) {
    const caret=await observeEmptySelectCaret(cdp,focused,compositorLayers,liveViewport);
    if(caret)focused.compositor_caret=caret;
    await observeRtlEditorCaret(cdp,focused,layers,compositorLayers,liveViewport);
  }
  // Chromium can omit paint order for a retained placeholder hidden by its
  // computed visibility or a zero-opacity group. Keep its DOM evidence and
  // require order for each node that can contribute to the screenshot.
  const complete=layers.every(l=>Number.isInteger(l.paint_order) || l.style.display==='none' ||
    ['hidden','collapse'].includes(l.style.visibility) || l.style.opacity==='0' ||
    l.composition_group_path.some(group=>group.opacity==='0'));
  const stack={status:complete?'published':'unsupported',
    reason:complete?'':'Chromium did not expose actual paint order',
    source:'Chromium DOMSnapshot.getSnapshot actual paintOrder and UA shadow layout',
    scene_revision:revision,viewport:{...viewport,...liveViewport},roots,layers};
  stack.snapshot_digest=crypto.createHash('sha256').update(JSON.stringify(stack)).digest('hex');
  return stack;
}
