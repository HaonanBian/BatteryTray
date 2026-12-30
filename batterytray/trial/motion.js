const reduced = matchMedia('(prefers-reduced-motion: reduce)');
const rails = new Map();
let pointer = null, releasedPointer = null, frame = 0, lastTime = 0;
const clamp = (v,lo,hi)=>Math.max(lo,Math.min(hi,v));
const axis = x=>({x,v:0,goal:x});
function step(a,h,rate,damping,cap=Infinity) {
 a.v+=(rate*rate*(a.goal-a.x)-2*damping*rate*a.v)*h;
 a.v=clamp(a.v,-cap,cap);
 a.x+=a.v*h;
 if(Math.abs(a.goal-a.x)<.0005 && Math.abs(a.v)<.012){a.x=a.goal; a.v=0;}
}
function snap(r){
 r.at.x=r.at.goal;
 r.at.v=r.hit=0;
 for(const a of [r.zoom,r.lift,r.pinch])a.goal=a.v=a.x=0;
}
function land(r,strength){
 // Transfer momentum once, when the centre crosses the destination.
 r.pinch.v=clamp(r.pinch.v+23*strength,-23,23);
 r.zoom.v=clamp(r.zoom.v+4*strength,-8,8);
 r.hit=0;
}
function advanceRail(r,dt){
 if(reduced.matches){snap(r);return;}
 const drag=pointer?.rail===r && pointer.drag;
 // Coupled springs must see the same substeps, including a crossing between frames.
 while(dt>0){
  const h=Math.min(1/240,dt);
  const before=r.at.goal-r.at.x;
  step(r.at,h,drag?76:26,drag?1:.645,drag?36:16.5);
  if(r.hit && before*(r.at.goal-r.at.x)<=0) land(r,r.hit);
  step(r.lift,h,42,.82);
  step(r.pinch,h,34,.48);
  r.zoom.goal=r.hit ? .86 : (drag ? .68 : .56)*r.lift.goal;
  step(r.zoom,h,r.zoom.goal ? 34 : 22,r.zoom.goal ? .72 : .64);
  dt-=h;
 }
}
function wake(){
 if(!frame){lastTime=performance.now(); frame=requestAnimationFrame(tickMotion);}
}
function tickMotion(now){
 const dt=clamp((now-lastTime)/1000,0,.06);
 lastTime=now; frame=0;

 let moving=false;
 for(const r of rails.values()){
  advanceRail(r,dt);
  drawLens(r);
  moving ||= [r.at,r.lift,r.zoom,r.pinch].some(a=>a.x!==a.goal||a.v!==0);
 }
 if(moving&&!frame){frame=requestAnimationFrame(tickMotion);}
}

function setGoal(r,index,animate=true){
 if(!animate)r.hit=0;
 else if(index!==r.at.goal){
  const distance=Math.abs(index-r.at.x);
  r.hit=clamp(distance*1.5,.5,1);
  if(distance<.035)land(r,.52);
 }
 r.at.goal=index;
 if(reduced.matches)snap(r);
 drawLens(r); wake();
}

// The springs use segment units. Interpolate
// the measured centres instead of assuming a fixed bar width or equal gutters.
function measure(r) {
 const box=r.node.getBoundingClientRect();
 r.cells=r.buttons.map(b=>{
  const rect=b.getBoundingClientRect();
  return {x:rect.x-box.x+rect.width/2,w:rect.width,y:rect.top-box.top,h:rect.height};
 });
 r.width=box.width;
 r.height=box.height;
}
function position(r,e){
 const x=e.clientX-r.node.getBoundingClientRect().left;
 for(let i=1;i<r.count;i++){
  const low=r.cells[i-1].x,high=r.cells[i].x;
  if(x<=high)return i-1+clamp((x-low)/(high-low),0,1);
 }
 return r.count-1;
}
// Keep the live controls, glass and spring velocity when switching icons.
// Click, keyboard and pointer release all commit through the same handler.
function selectIconStyle(index){
 const r=rails.get('style');
 if(!r)return;
 if(index!==s.style){
  s.style=r.index=index;
  r.buttons.forEach((button,i)=>button.setAttribute('aria-pressed',String(i===index)));
  if(r.at.goal!==index)setGoal(r,index);
  el.querySelector('.taskline').outerHTML=taskline();
  notice='';
  el.querySelector('.bt-notice').textContent='';
 }
 r.buttons[index].focus({preventScroll:true});
}
function installGlass(){
 if(pointer && !pointer.rail.node.isConnected)cancelGesture();
 for(const [key,selector,index] of [['tab','.bt-nav',tab],['mode','.modes',s.mode],
                                   ['style','.styles',s.style],['slot','.edittargets',slot]]){
  const node=el.querySelector(selector);
  let r=rails.get(key);
  if(r&&r.node!==node)resizeGlass.unobserve(r.node);
  if(!node || el.hidden){
   if(r)resizeGlass.unobserve(r.node);
   rails.delete(key);continue;
  }
  if(!r){
   r={key,at:axis(index),lift:axis(0),zoom:axis(0),pinch:axis(0),light:0,hit:0};
   rails.set(key,r);
  }
  const fresh=r.node!==node;
  r.node=node;
  node.dataset.rail=key;
  r.buttons=[...node.querySelectorAll(':scope > button')];
  r.count=r.buttons.length;
  r.index=index;
  measure(r);
  createLens(r);
  if(fresh)resizeGlass.observe(node);
  if(r.at.goal!==index)setGoal(r,index);
  else drawLens(r);
 }
}
const resizeGlass=new ResizeObserver(entries=>requestAnimationFrame(()=>{
 for(const {target} of entries){
  const r=rails.get(target.dataset.rail);
  if(!r || target!==r.node)continue;
  measure(r);
  createLens(r);drawLens(r);
 }
}));
function createLens(r){
 // Project the current artwork through the same glass, even after settling.
 const layer=r.overlay||r.node.querySelector(':scope > .bt-lens')||document.createElement('span');
 layer.className='bt-lens';
 layer.setAttribute('aria-hidden','true');
 const glass=layer.querySelector('.glass')||document.createElement('span');
 const rim=layer.querySelector('.rim')||document.createElement('span');
 glass.className='glass';
 rim.className='rim';
 const active=r.buttons[r.index];
 r.node.classList.remove('has-lens');
 const style=getComputedStyle(active);
 layer.style.setProperty('--bt-shadow',style.boxShadow==='none'?'0 0 0 transparent':style.boxShadow);
 layer.style.setProperty('--bt-round',style.borderTopLeftRadius);
 glass.replaceChildren();
 for(const [i,b] of r.buttons.entries()){
  const v=r.cells[i],face=document.createElement('span'),css=getComputedStyle(b);
  face.className='face';
  face.innerHTML=b.innerHTML;
  Object.assign(face.style,{left:(v.x-v.w/2)+'px',top:v.y+'px',width:v.w+'px',height:v.h+'px',
   fontSize:css.fontSize,fontWeight:r.key==='style'?'650':style.fontWeight,lineHeight:css.lineHeight,
   gap:css.gap,flexDirection:css.flexDirection,padding:css.padding});
  const icon=face.querySelector(':scope > svg');
  if(icon && getComputedStyle(b.querySelector('svg')).display==='none')icon.style.display='none';
  glass.append(face);
 }
 if(!layer.hasChildNodes())layer.append(glass,rim);
 if(layer.parentElement!==r.node)r.node.append(layer);
 r.node.classList.add('has-lens');
 r.overlay=layer;
}
function drawLens(r){
 if(!r.width)return;
 const nav=r.key==='tab',icons=r.key==='style';
 const gain=nav ? 1 : .54;
 const v=clamp(r.at.v/14,-1,1),run=clamp((Math.abs(r.at.v)-1.4)/12,0,1);
 const press=clamp(r.lift.x,0,1),pinch=clamp(r.pinch.x,-.3,.8);
 const zoom=clamp(r.zoom.x,-.21,1.04);
 const energy=clamp(Math.max(press,run,Math.abs(zoom),Math.abs(pinch),Math.abs(r.at.goal-r.at.x)),0,1);
 const stretch=1+gain*(.33*run+.075*press*(1-run)-.21*pinch);
 const u=clamp(r.at.x,0,r.count-1);
 const i=Math.min(Math.floor(u),r.count-2),a=r.cells[i],b=r.cells[i+1];
 const centre=a.x+(b.x-a.x)*(u-i),baseWidth=a.w+(b.w-a.w)*(u-i);
 const width=baseWidth*stretch;
 const edge=Math.max(0,r.cells[0].x-r.cells[0].w/2-1.6*energy);
 const left=clamp(centre-width/2,edge,r.width-edge-width);
 // B's recessed icon track leaves 4.5px around the resting lens.
 const gap=icons ? 4.5-2.3*energy : 0;
 const gy=icons ? 4.5-gain*(3.3*energy+4.5*pinch) : a.y-gain*(1.8*energy+2.4*pinch);
 const carry=clamp((left+width/2-r.cells[Math.round(r.at.goal)].x)/baseWidth,-.17,.17)*clamp(pinch,0,.75)*gain;
 const put=(k,value)=>r.overlay.style.setProperty('--'+k,value);
 put('x',(left+gap)+'px');put('end',(r.width-left-width+gap)+'px');
 put('gy',gy+'px');put('cx',(left+width/2)+'px');
 put('glare',clamp(39+29*v+15*r.light,9,91)+'%');
 put('light',icons ? .22+.75*energy : .46+.52*energy);
 put('depth',((icons ? 1.5+6*energy : 1.75+5.6*energy))+'px');
 put('lift',energy);
 put('power',1+zoom*(nav||icons ? .35 : .10));
 put('lead',(carry*baseWidth-1.45*v*gain)+'px');
 put('rise',((icons ? -2.3 : -1.15)*zoom*gain)+'px');
}
function feedback(control){
 if(!control || reduced.matches)return;
 if(control.type==='checkbox'){
  control.classList.add('bt-switching');
 }else if(control.matches('button') && !control.closest('[data-rail]')){
  control.animate([{transform:'scale(.955)'},{transform:'scale(1.018)',offset:.45},
                   {transform:'scale(.997)',offset:.76},{transform:'none'}],
                   {duration:265,easing:'ease-out'});
 }
}
window.addEventListener('blur',cancelGesture);
document.addEventListener('visibilitychange',()=>{if(document.hidden)cancelGesture()});
reduced.addEventListener('change',()=>{
 if(reduced.matches)root.getAnimations({subtree:true}).forEach(a=>a.finish());
 wake();
});

function railAt(e){return rails.get(e.target.closest('[data-rail]')?.dataset.rail);}

function outside(r,e){
 const b=r.node.getBoundingClientRect();
 return e.clientX<b.left-5||e.clientX>b.right+5||e.clientY<b.top-8||e.clientY>b.bottom+8;
}
function cancelGesture(){
 const g=pointer;
 if(!g)return;
 pointer=null;
 const r=g.rail;
 if(r.node.hasPointerCapture(g.id))r.node.releasePointerCapture(g.id);
 r.lift.goal=0; r.light=0;
 setGoal(r,r.index,false);
}
el.addEventListener('pointerdown',e=>{
 releasedPointer=null;
 const r=railAt(e);
 if(!r||pointer||e.button!==0||!e.isPrimary)return;
 const u=position(r,e), index=Math.round(u);
 pointer={rail:r,id:e.pointerId,start:e.clientX,index,drag:false};
 r.node.setPointerCapture(e.pointerId);
 r.light=clamp((u-index)*2,-1,1);
 r.lift.goal=1;
 setGoal(r,index);
});
el.addEventListener('pointermove',e=>{
 const r=railAt(e);
 if(!pointer){
  if(r){ const u=position(r,e);r.light=clamp((u-r.at.x)*2,-1,1);drawLens(r); }
  return;
 }
 if(e.pointerId!==pointer.id)return;
 const g=pointer, a=g.rail;
 if(Math.abs(e.clientX-g.start)>4)g.drag=true;
 const u=position(a,e);
 a.light=clamp((u-a.at.x)*2,-1,1);
 const away=outside(a,e);
 a.lift.goal=away?0:1;
 setGoal(a,away?a.index:g.drag?u:g.index,!away&&!g.drag);
});
el.addEventListener('pointerup',e=>{
 if(!pointer||pointer.id!==e.pointerId)return;
 const g=pointer, r=g.rail;
 releasedPointer=e.pointerId;
 if(outside(r,e)){cancelGesture();return;}
 pointer=null;
 if(r.node.hasPointerCapture(e.pointerId))r.node.releasePointerCapture(e.pointerId);
 const next=g.drag?Math.round(position(r,e)):g.index;
 r.lift.goal=0; r.light=0;
 if(g.drag){
  // A fast swipe may already be at the nearest stop when the finger lifts.
  // Preserve direction, but only carry full speed if there is room to brake.
  const remaining=next-r.at.x;
  const limit=remaining*r.at.v>0 ? 4+17*Math.abs(remaining) : 4;
  r.at.v=clamp(r.at.v,-limit,limit);
 }
 if(!reduced.matches && !r.hit && next===r.at.goal){
  if(g.drag && Math.abs(next-r.at.x)>=.035)r.hit=.85;
  else if((g.drag || next===r.index) && Math.abs(r.at.v)<.6 && Math.abs(r.pinch.x)<.08)land(r,.52);
 }
 setGoal(r,next);
 // WebView2 can ignore a nested click() during a UI Automation activation.
 activateButton(r.buttons[next]);
});
for (const name of ['pointercancel','lostpointercapture']){
 el.addEventListener(name,e=>{if(pointer?.id===e.pointerId)cancelGesture();});
}
// Only suppress the native click for the pointer-up we already handled.
el.addEventListener('click',e=>{
 if(e.detail && releasedPointer!==null && e.pointerId===releasedPointer && railAt(e)){
  releasedPointer=null;
  e.stopImmediatePropagation();e.preventDefault();
 }
},true);
el.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&pointer){e.preventDefault();cancelGesture();return;}
 const r=railAt(e);
 if(!r||e.altKey||e.ctrlKey||e.metaKey)return;
 const next={ArrowLeft:r.index-1,ArrowRight:r.index+1,Home:0,End:r.count-1}[e.key];
 if(next==null)return;
 e.preventDefault();
 cancelGesture();
 activateButton(r.buttons[(next+r.count)%r.count]);
});
