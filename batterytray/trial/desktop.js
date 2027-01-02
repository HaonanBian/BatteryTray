const types = {
 mouse:['鼠标','mouse'], keyboard:['键盘','keyboard'],
 headset:['耳机','phones'], controller:['游戏手柄','pad']
};
const kinds=Object.keys(types);
// Only the icon-style selector uses a sample when there is no live battery.
const sample={kind:'mouse',pct:48,connected:true,charging:true};
const escapeText=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;')
 .replaceAll('>','&gt;').replaceAll('"','&quot;');
const lowest=rows=>rows.filter(d=>d.connected&&d.pct!=null)
 .reduce((a,b)=>!a||a.pct>b.pct?b:a,null);
const amount=d=>d.connected&&d.pct!=null?d.pct+'%':'—';
let editingId=null, refreshing=false;
const expanded=new Set();

function status(d){
 if(!d.connected)return ['未连接',''];
 if(d.pct===100)return ['已充满','full'];
 if(d.charging)return ['正在充电','charging'];
 if(d.pct==null)return ['暂无电量',''];
 if(d.pct<=s.threshold)return ['电量偏低','low'];
 return ['已连接',''];
}

function battery(d,width){
 const level=d.connected?d.pct??0:0;
 const state=status(d)[1];
 const fill=state==='low'?'low-cell':state==='full'?'full-cell':'';
 const text=level===100?'100':amount(d).replace('%','');
 return '<svg class="soft-battery '+fill+'" width="'+width+'" height="'+(width*60/136)+'" role="img" aria-label="电量 '+amount(d)+'" viewBox="0 0 136 60">'+
  '<rect x="2" y="2" width="122" height="56" rx="15" fill="var(--track)" stroke="var(--battery-rim)" stroke-width="4"/>'+
  '<rect x="129" y="20" width="6" height="20" rx="3" fill="var(--battery-rim)"/>'+
  '<rect x="7" y="7" width="'+(112*level/100)+'" height="46" rx="10" fill="var(--fill)"/>'+
  '<text x="63" y="45" fill="currentColor" font-weight="650" text-anchor="middle" font-size="43">'+text+'</text></svg>';
}

function icon(d,size,style,dark,bar=false){
 if(style===2)return battery(d,bar?28:48);
 const pct=d.connected?d.pct??0:0;
 const ink=bar?(dark?'#fafcff':'#20242b'):'var(--ink)';
 const classic=style===0;
 let hue=bar?'var(--tray-accent)':'var(--tone)';
 if(classic)hue=d.charging?'#4285f4':pct>=60?'#2ea043':pct>=20?'#db9a1a':'#d32f2f';
 else if(status(d)[1]==='low')hue=dark?'#ff938b':'#c22d2e';
 else if(pct===100)hue=dark?'#69dfa6':'#008854';
 const pen=classic?3.6:2.6;
 const glyph=types[d.kind]?.[1]??'devices';
 return '<svg width="'+size+'" height="'+size+'" viewBox="0 0 40 40" fill="none" aria-hidden="true" stroke-linecap="round" stroke-linejoin="round">'+
  '<circle cx="20" cy="20" r="17.7" stroke="'+ink+'" stroke-opacity=".16" stroke-width="'+pen+'"/>'+
  (pct?'<circle cx="20" cy="20" r="17.7" stroke="'+hue+'" stroke-width="'+pen+'" pathLength="100" stroke-dasharray="'+pct+' 100" transform="rotate(-90 20 20)"/>':'')+
  '<g transform="translate(9.2 9.2) scale(.9)" color="'+ink+'" stroke="currentColor" stroke-width="'+(classic?3.3:1.9)+'">'+glyphs[glyph]+'</g>'+
  (d.connected&&d.charging?'<circle cx="33" cy="33" r="6" fill="#10a974"/><g transform="translate(28 28) scale(.42)" color="#102033" stroke="currentColor">'+glyphs.bolt+'</g>':'')+'</svg>';
}

function stateIcon(state){
 const glyph={charging:'bolt',full:'check',low:'alert'}[state];
 return glyph?svg(glyph,14):'';
}

function emptyList(){
 const off=!s.on.some(Boolean);
 const waiting=!snapshot.refreshed&&!snapshot.failed&&!off;
 const msg=off?'未选择设备类型':waiting?'正在读取设备电量…':snapshot.failed?'本次读取失败':'未检测到已连接的设备';
 const actions=button('devices',0,'选择设备','text-action')+
   (!off?button('diagnose',0,'设备诊断','text-action'):'');
 return '<div class="empty-list" role="status">'+
   (view==='home'?svg(snapshot.failed?'alert':'devices',28):'')+msg+
   (waiting?'':'<div class="tools">'+actions+'</div>')+'</div>';
}

function homeRow(d,i){
 const [kind,g]=types[d.kind]??['设备','devices'];
 const [text,state]=status(d);
 const name=escapeText(d.name);
 if(editingId===d.id){
  return '<div class="home-row renaming"><input class="name-field" type="text" maxlength="32" aria-label="设备名称" placeholder="'+
   escapeText(d.original)+'" value="'+name+'"><div class="tools">'+
   button('accept',i,svg('check',16),'tool',undefined,'确定改名')+
   button('discard',i,svg('close',15),'tool',undefined,'取消改名')+'</div></div>';
 }
 const controls=(d.kind==='mouse'&&d.connected?button('mouse',i,svg('gear',15),'tool pen',undefined,'鼠标板载设置'):'')+
  button('rename',i,svg('edit',15),'tool pen',undefined,'修改'+kind+'名称');
 const desc='<span class="detail">'+kind+'<span class="sep">·</span><span class="state '+state+'">'+
  stateIcon(state)+text+'</span></span>';
 // The home list always identifies the device. Icon styles apply to the tray.
 const glyph=svg(g,26);
 const value='<b class="'+state+'">'+amount(d)+'</b>';
 const open=expanded.has(d.id);
 const details=open?'<div class="details">'+d.details.map(([k,v])=>
  '<span>'+escapeText(k)+'</span><strong>'+escapeText(v)+'</strong>').join('')+'</div>':'';
 return '<div class="home-row'+(d.connected?'':' offline')+'"><span class="device-symbol">'+glyph+'</span>'+
  '<button type="button" class="nameplate" data-op="details" data-value="'+i+'" aria-expanded="'+open+'" title="'+(open?'收起':'展开')+'设备详情">'+
  '<span class="device-name"><strong class="model">'+name+'</strong>'+svg('up',14)+'</span>'+desc+'</button>'+
  '<div class="tools">'+controls+'</div><span class="level">'+value+'</span>'+details+'</div>';
}

function titleBar(closeLabel,tools=''){
 return '<header class="bar-title">'+brand(snapshot.version?'':channel())+'<div class="tools">'+tools+
  button('hide',0,svg('close',15),'tool',undefined,closeLabel)+'</div></header>';
}

function homeWindow(rows,p){
 const attention=lowest(rows);
 const warning=attention && status(attention)[1]==='low';
 const bg=mix(p.canvas,warning?'#ee5446':p.tone,.105);
 workspace.style.setProperty('--status-bg',bg);
 workspace.style.setProperty('--status-ink',readable(warning?(p.invert?'#FFA496':'#B22D23'):p.tone,bg));
 const connected=rows.filter(d=>d.connected).length;
 const mark=attention&&(rows.length>1||warning)?'<span class="lowest">'+(warning?svg('alert',14):svg('check',13))+'最低 '+attention.pct+'%</span>':'';
 const header=titleBar('隐藏主窗口',button('settings',0,svg('gear',18),'tool',undefined,'打开设置'));
 const roster='<div class="roster">'+(rows.length?rows.map(homeRow).join(''):emptyList())+'</div>';
 const count=rows.length?'<span class="connected-count">'+connected+' 个已连接</span>':'';
 const heading='<div class="bar-heading"><h2>我的设备</h2>'+count+mark+'</div>';
 const label=snapshot.failed?'刷新失败，请查看设备诊断':
   (snapshot.refreshed?'更新于 '+escapeText(snapshot.refreshed):'');
 const check=snapshot.version?button('update',0,(snapshot.updateAvailable?'● 有新版本':'检查更新'),'text-action',undefined,'检查更新'):'';
 const footer='<footer class="window-end"><span role="status">'+label+'</span><div class="tools">'+check+
  button('refresh',0,svg('reload',14)+(refreshing?'刷新中…':'刷新'),'text-action')+'</div></footer>';
 return '<main class="device-home sheet" aria-label="BatteryTray 主窗口">'+header+heading+roster+footer+'</main>';
}

function updateWindow(state){
 const {phase,reason,notes,automatic,setup}=state;
 const current='当前版本 '+escapeText(snapshot.version);
 const version=escapeText(state.version||'');
 const offer=phase==='available'||phase==='installFailed';
 const action=(key,text,cls='text-action')=>button('updateAction',key,text,cls);
 const close=text=>button('hide',0,text,'bt-action');
 const retry=action('check',svg('reload',14)+'重新检查');
 const main='bt-action main-action';
 const external=svg('external',13);
 let icon='reload', title='', detail=current, links='', buttons='', extra='';
 switch(phase){
  case 'checking':
   title='正在检查更新…';
   break;
  case 'current':
   icon='check';title='已是最新版本';
   buttons=close('完成');
   break;
  case 'checkFailed':
   icon='alert';title='检查更新失败';
   detail=escapeText(reason);
   links=action('releases','查看发布页'+external);
   buttons=close('关闭')+action('check','重试',main);
   break;
  case 'available':
  case 'installFailed':
   icon=phase==='available'?'download':'alert';
   title=phase==='available'?'发现新版本 '+version:'更新到 '+version+' 失败';
   detail+=state.size?' · '+escapeText(state.size):'';
   if(reason)detail+='<div class="update-error">'+escapeText(reason)+'</div>';
   if(notes)extra='<div class="update-notes" tabindex="0" aria-label="更新内容">'+escapeText(notes)+'</div>';
   if(automatic)links+=action('notes','发行说明'+external);
   if(setup)links+=action('setup','下载安装包'+external);
   buttons=action('skip','跳过此版本')+close('稍后')+
    (automatic?action('install',phase==='available'?'下载更新':'重试',main):action('notes','前往下载页'+external,main));
   break;
  case 'retrying':
   if(state.operation==='check'){
    title='检查更新失败，正在重试';
    detail='正在尝试第 '+(state.attempt+1)+' 次检查。';
    break;
   }
   title='下载失败，正在重试';
   detail='正在尝试第 '+(state.attempt+1)+' 次下载。';
   buttons=close('在后台继续');
   break;
  case 'downloading':
   icon='download';
   title='正在下载 '+version;
   detail='下载完成后，BatteryTray 将自动重启。';
   extra='<div class="update-progress"><progress max="100" aria-label="下载进度"></progress><div><span></span><b></b></div></div>';
   buttons=close('在后台继续');
   break;
  case 'done':
   icon='check';title='更新完成';detail='正在重启 BatteryTray…';
   break;
 }
 const heading='<div class="bar-heading"><h2>检查更新</h2>'+((offer||phase==='current')?retry:'')+'</div>';
 const card='<div class="roster"><div class="update-summary" role="status">'+
  '<span class="update-icon '+icon+'">'+svg(icon,22)+'</span><div><strong>'+title+'</strong>'+
  '<div class="update-detail">'+detail+'</div></div></div>'+extra+
  (links?'<div class="update-links">'+links+'</div>':'')+'</div>';
 return '<main class="device-home sheet update-window" aria-label="检查更新">'+titleBar('关闭检查更新')+
  heading+card+(buttons?'<footer class="bt-actions">'+buttons+'</footer>':'')+'</main>';
}

function paintProgress({percent,received,size}){
 const progress=workspace.querySelector('.update-progress');
 if(!progress)return;
 const bar=progress.querySelector('progress');
 if(percent==null)bar.removeAttribute('value');else bar.value=percent;
 progress.querySelector('span').textContent=(received||'')+(size?' / '+size:'');
 progress.querySelector('b').textContent=percent==null?'':percent+'%';
}

function flyRow(d,i){
 const [kind,g]=types[d.kind]??['设备','devices'];
 const [text,state]=status(d);
 const mark=s.style===2?svg(g,24):icon(d,40,s.style,palette().invert);
 const pct=stateIcon(state)+(s.style===2?battery(d,48):amount(d));
 const runtime=s.runtime&&d.runtime;
 const estimate=runtime?(state==='low'?text+' · ':'')+escapeText(runtime):text;
 const details='<span class="metadata"><span>'+kind+' · '+escapeText(d.connection)+'</span><span class="estimate">'+
  estimate+'</span></span>';
 return '<button type="button" data-op="home" data-value="'+i+'" class="fly-row"><span class="face">'+mark+
  '</span><strong class="model">'+escapeText(d.name)+'</strong><b class="percent '+state+'" aria-label="电量 '+amount(d)+'">'+pct+'</b>'+details+'</button>';
}

function quickPanel(rows){
 const shortcut=(op,glyph,label)=>'<button type="button" class="tool" data-op="'+op+
  '" title="'+label+'" aria-label="'+label+'">'+svg(glyph,17)+'</button>';
 const links=(s.mainLink?shortcut('home','open','主窗口'):'')+
  (s.settingsLink?shortcut('settings','gear','设置'):'');
 const shortcuts=links?'<div class="fly-shortcuts" role="group" aria-label="快捷入口">'+links+'</div>':'';
 const items=rows.length?rows.map(flyRow):[emptyList()];
 return '<section class="flyout sheet" aria-label="设备电量">'+items.map((item,i)=>
  '<div class="fly-line">'+item+(i===0?shortcuts:'')+'</div>').join('')+'</section>';
}

function paintWorkspace(){
 paint();
 const p=palette();
 workspace.style.setProperty('--green-ink',readable(p.invert?'#69D6A6':'#087750',p.paper));
 workspace.style.setProperty('--low-ink',readable(p.invert?'#FFA398':'#BD342E',p.paper));
 return p;
}

function redraw(){
 if(view==='settings'){render();return}
 const p=paintWorkspace();
 if(view==='mouse'){
  const scroll=workspace.querySelector('.roster')?.scrollTop;
  workspace.innerHTML=mouseWindow(snapshot.mouseState);
  if(scroll)workspace.querySelector('.roster').scrollTop=scroll;
 }else if(view==='update'){
  workspace.innerHTML=updateWindow(snapshot.updateState);
  paintProgress(snapshot.updateState);
 }else{
  const scroll=workspace.querySelector('.roster')?.scrollTop;
  workspace.innerHTML=view==='home'?homeWindow(snapshot.devices,p):quickPanel(snapshot.devices.filter(d=>d.connected));
  if(scroll&&view==='home')workspace.querySelector('.roster').scrollTop=scroll;
 }
}

function rename(){
 const input=workspace.querySelector('.name-field');
 if(input)send('rename',{id:editingId,name:input.value.trim()});
}
workspace.addEventListener('click',event=>{
 const b=event.target.closest('button[data-op]');
 if(!b)return;
 const op=b.dataset.op, d=snapshot.devices[Number(b.dataset.value)];
 if(op==='mouseAction')mouseAction(b.dataset.value);
 else if(op==='mouseConfirm')mouseConfirm(b.dataset.value);
 else if(op==='mouseCancel')b.closest('dialog').close();
 else if(op==='mouseRefresh'){send('hide');send('home');send('refresh')}
 else if(op==='updateAction'){
  send(op,{action:b.dataset.value});
 }else if(op==='refresh'){
  if(!refreshing){refreshing=true;redraw();send('refresh')}
 }else if(op==='rename'){
  editingId=d.id;
  redraw();
  const input=workspace.querySelector('.name-field');
  input.focus();input.select();
 }else if(op==='discard'){
  editingId=null;redraw();
 }else if(op==='accept')rename();
 else if(op==='details'){
  if(expanded.has(d.id))expanded.delete(d.id);else expanded.add(d.id);
  redraw();
  workspace.querySelector('[data-op="details"][data-value="'+b.dataset.value+'"]')?.focus({preventScroll:true});
 }else if(op==='mouse'){if(d?.connected)send('mouse',{id:d.id})}
 else send(op);
});

// The panel can receive Escape before a button has focus.
document.addEventListener('keydown',e=>{
 if(e.defaultPrevented||e.isComposing||workspace.querySelector('dialog[open]'))return;
 if(e.key==='Enter'&&e.target.matches('.name-field')){e.preventDefault();rename()}
 if(e.key==='Escape'){
  if(editingId){editingId=null;redraw()}
  else send('hide');
 }
});
surface.addEventListener('pointerdown',e=>{
 if(e.button===0&&e.target.closest('.topline,.bar-title,.bar-heading')&&!e.target.closest('button,input,select,[data-rail]'))send('move');
});

function resizeGrips(){
 root.querySelector('.resize-grips')?.remove();
 if(view==='panel')return;
 const grips=document.createElement('div');
 grips.className='resize-grips';
 grips.setAttribute('aria-hidden','true');
 for(const edge of ['n','ne','e','se','s','sw','w','nw']){
  const grip=document.createElement('i');
  grip.dataset.edge=edge;
  grips.append(grip);
 }
 grips.addEventListener('pointerdown',e=>{
  if(e.button!==0||!e.isPrimary||!e.target.dataset.edge)return;
  e.preventDefault();
  send('resize',{edge:e.target.dataset.edge});
 });
 root.append(grips);
}

let lastHeight=0;
function measureWindow(){
 // A hidden, manually sized window still needs its first size message to show.
 if(lastHeight&&surface.classList.contains('resized'))return;
 const height=Math.ceil(surface.getBoundingClientRect().height);
 if(!view||!height||height===lastHeight)return;
 lastHeight=height;
 send('size',{height});
}
// Defer subsequent fits until layout settles. The first measurement must also
// work while the native window is hidden and animation frames are suspended.
new ResizeObserver(()=>requestAnimationFrame(measureWindow)).observe(surface);
bridge.addEventListener('message',event=>{
 const data=event.data;
 if(data.cmd==='resized'){
  const scroll=root.scrollTop;
  surface.classList.add('resized');
  if(scroll)surface.querySelector(view==='settings'?'.pagebody':'.roster').scrollTop=scroll;
  return;
 }
 if(data.cmd==='error'){
  // Save and rename errors belong to the other windows.
  if(view==='update'||view==='mouse')return;
  const target=surface.querySelector('[role=status]');
  if(target)target.textContent=data.message;
  return;
 }
 if(data.cmd==='open'){
  lastHeight=0;
  view=data.view;
  surface.classList.toggle('resized',!!data.resized);
  resizeGrips();
  for(const body of surface.querySelectorAll('.pagebody,.roster'))body.scrollTop=0;
  tab=data.tab;
  editing=false;slot=0;draft=null;notice='';editingId=null;
  workspace.hidden=view==='settings';el.hidden=!workspace.hidden;
  root.scrollTop=0;
  window.scrollTo(0,0);
 }else if(view==='mouse'){
  if(data.cmd==='mouseState'&&data.mouseState.openId===snapshot.mouseState.openId){
   snapshot.mouseState=data.mouseState;
   redraw();measureWindow();
  }else if(data.cmd==='saved'){
   snapshot.settings=s=data.settings;
   paintWorkspace();
  }
  return;
 }else if(view==='update'){
  if(data.cmd!=='updateState'){
   // Polls must not reset focus, selected text or the release notes' scroll position.
   if(data.cmd==='saved'){
    snapshot.settings=s=data.settings;
    paintWorkspace();
   }
   return;
  }
  const previous=snapshot.updateState.phase;
  snapshot.updateState=data.updateState;
  if(previous==='downloading'&&data.updateState.phase===previous)paintProgress(data.updateState);
  else{redraw();measureWindow()}
  return;
 }else if(view==='settings'){
  snapshot=data;
  for(const item of el.querySelectorAll('[data-kind]'))item.textContent=kindDescription(item.dataset.kind);
  const bar=el.querySelector('.taskline');
  if(bar)bar.outerHTML=taskline();
  return;
 }else if(editingId&&data.cmd!=='renamed'){
  return;
 }
 editingId=null;refreshing=false;
 snapshot=data;
 s=view==='settings'?structuredClone(data.settings):data.settings;
 redraw();
 measureWindow();
});
media.addEventListener('change',()=>{
 if(s?.mode!==0)return;
 draft=null;
 if(view==='update'||view==='mouse')paintWorkspace();else redraw();
});
send('ready');
