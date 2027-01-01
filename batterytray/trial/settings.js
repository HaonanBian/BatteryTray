const colors=[
 ['晴空','#0766cf','#84beff','#bde6ff','#608afd','#3452be','#ccd0ff','#ebfcff'],
 ['青瓷','#007369','#65dbbf','#c8f4df','#4cbcab','#145a67','#8fd3df','#f4fff2'],
 ['桃雾','#b43660','#ffa1b7','#ffddd1','#ee8998','#a54168','#ddacd8','#fff4db'],
 ['紫藤','#7250c8','#c2a7ff','#eadfff','#a48ce9','#54409b','#9eb7fc','#ffe7f0'],
 ['砂金','#965419','#ffbd7a','#ffebcd','#e8a856','#a75c3c','#e8b9ac','#fff8e6'],
 ['石墨','#465568','#cfdaef','#d6dee8','#92a1b6','#3b475e','#bec6db','#f5f9ff']
];
const sections=[['外观','paint','#8952dd'],['设备','devices','#1877e9'],['提醒','bell','#ed485e'],['托盘','dock','#008b82']];
const looks=['经典环形','纤细圆环','数字电池'];
const modes=['跟随系统','浅色','深色'];
const taskModes=['跟随系统','黑色图标','白色图标'];
const glyphs={
 paint:'<path d="M12 2a10 10 0 1 0 0 20c2.2 0 2.8-1.5 1.7-3.1-1.7-2.3-.4-4.2 2.1-4.2h1.5c3.2 0 4.7-1.7 4.7-4.2C22 5.7 17.6 2 12 2Z"/><g fill="currentColor" stroke="none"><circle cx="6.3" cy="12" r="1.5"/><circle cx="9" cy="7.5" r="1.5"/><circle cx="14.1" cy="6.8" r="1.5"/><circle cx="17.8" cy="10.1" r="1.5"/></g>',
 devices:'<rect x="2" y="4" width="15" height="12" rx="2"/><path d="M6 20h7m-3-4v4"/><rect x="16" y="9" width="6" height="12" rx="2" fill="var(--icon-bg,none)"/>',
 bell:'<path d="M5.5 9a6.5 6.5 0 1 1 13 0c0 6 2.5 6 2.5 8H3c0-2 2.5-2 2.5-8ZM10 20a2.5 2.5 0 0 0 4 0"/>',
 dock:'<rect x="2" y="4" width="20" height="16" rx="4"/><path d="M3 14h18M6 17h2m3 0h2m3 0h2"/>',
 check:'<path d="m5 12 4.5 4.5L19 7" stroke-width="2.8"/>',
 sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19m0-14-1.5 1.5m-11 11L5 19"/>',
 moon:'<path d="M21 14A9.3 9.3 0 0 1 10 3a9.4 9.4 0 1 0 11 11Z"/>',
 auto:'<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18Z" fill="currentColor"/>',
 pulse:'<path d="M2 12h5l3-8 4 16 3-8h5"/>',
 up:'<path d="m5.5 15 6.5-6.5 6.5 6.5"/>',
 mouse:'<rect x="5.2" y="2" width="13.6" height="20" rx="6.8"/><path d="M12 6v4"/>',
 keyboard:'<rect x="1" y="5" width="22" height="14" rx="3"/><path d="M5 9h.1M8.5 9h.1M12 9h.1M15.5 9h.1M19 9h.1M5 12h.1M8.5 12h.1M12 12h.1M15.5 12h.1M19 12h.1M7 15.3h10"/>',
 phones:'<path d="M3 15v-3a9 9 0 0 1 18 0v3"/><rect x="2.5" y="12" width="5.5" height="9" rx="2.4"/><rect x="16" y="12" width="5.5" height="9" rx="2.4"/>',
 pad:'<path d="M8 6h8c3 0 4 1.5 5 6l1 5a2.6 2.6 0 0 1-4.5 2L14 16h-4l-3.5 3A2.6 2.6 0 0 1 2 17l1-5c1-4.5 2-6 5-6Z"/><path d="M6 11.5h4m-2-2v4m7-1h.2m2.3-2.5h.2"/>',
 reload:'<path d="M21 4v6h-6M3 20v-6h6"/><path d="M21 10A9 9 0 0 0 5 6m-2 8a9 9 0 0 0 16 4"/>',
};
function svg(name,size=16){
 return '<svg aria-hidden="true" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'+glyphs[name]+'</svg>';
}
const media=window.matchMedia('(prefers-color-scheme: dark)');
const darkFor=mode=>mode===2||(mode===0&&media.matches);
function button(op,value,content,cls='',pressed,label=''){
 const hint=label&&(op==='theme'||cls==='dismiss'||cls.startsWith('tool'))?' title="'+label+'"':'';
 return '<button type="button" class="cursor-interaction '+cls+'" data-op="'+op+'" data-value="'+value+'"'+(pressed===undefined?'':' aria-pressed="'+pressed+'"')+(label?' aria-label="'+label+'"':'')+hint+'>'+content+'</button>';
}
function toggle(key,enabled,name,disabled=false){
 return '<input class="bt-switch cursor-interaction" type="checkbox" role="switch" aria-label="'+name+'" data-key="'+key+'"'+(enabled?' checked':'')+(disabled?' disabled':'')+'>';
}
function menu(key,value,choices,name,disabled=false){
 return '<select class="cursor-interaction" data-key="'+key+'" aria-label="'+name+'"'+(disabled?' disabled':'')+'>'+choices.map((t,i)=>'<option value="'+i+'"'+(i===value?' selected':'')+'>'+t+'</option>').join('')+'</select>';
}
const channel=()=>snapshot.version?escapeText(snapshot.version):'试用版';
const brand=(label='')=>'<div class="brand"><img alt="" draggable="false" width="25" height="25" src="'+appIcon+'">BatteryTray'+
 (label?'<small>'+label+'</small>':'')+'</div>';
const row=(title,control,desc='',glyph='')=>'<label class="row"><span class="lead">'+(glyph?svg(glyph,17):'')+'<span>'+title+(desc?'<span class="sub">'+desc+'</span>':'')+'</span></span>'+control+'</label>';
const block=body=>'<div class="block">'+body+'</div>';
const heading=(name,body,other='',glyph='')=>'<section><div class="grouphead"><h3>'+(glyph?svg(glyph,16):'')+name+'</h3>'+other+'</div>'+body+'</section>';
const tick='<span class="tick">'+svg('check',12)+'</span>';
// Keep a custom 2.x value selectable even when it is outside the presets.
function numericMenu(key,presets,format,name,disabled=false){
 const choices=[...new Set([...presets,snapshot.settings[key]])].sort((a,b)=>a-b);
 const options=choices.map(v=>'<option value="'+v+'"'+(v===s[key]?' selected':'')+'>'+format(v)+'</option>');
 return '<select class="cursor-interaction" data-key="'+key+'" aria-label="'+name+'"'+(disabled?' disabled':'')+'>'+options.join('')+'</select>';
}
function modeSwitch(s){
 return '<div class="modes" role="group" aria-label="明暗模式">'+['系统','浅色','深色'].map((m,i)=>button('mode',i,svg(['auto','sun','moon'][i],14)+m,'',i===s.mode,modes[i])).join('')+'</div>';
}
function palettes(){
 return '<div class="themes" role="group" aria-label="主题颜色">'+colors.map((c,i)=>{
 const checked=!s.custom&&s.theme===i;
 const mini='<span class="theme-sample" style="--chip:light-dark('+c[1]+','+c[2]+')">'+
   '<span class="thumb"><span class="miniwin"><span><i></i><i></i><i></i></span><span><i></i><i></i><i></i></span></span>'+(checked?tick:'')+'</span>'+
   '</span>';
 return button('theme',i,mini,'pick',checked,c[0]);
 }).join('')+'</div>';
}
function stylePicks(s){
 return '<div class="styles" role="group" aria-label="设备图标样式">'+looks.map((v,i)=>button('style',i,'<span class="pic">'+icon(sample,34,i,darkFor(s.mode))+'</span>'+v,'pick',s.style===i,v)).join('')+'</div>';
}
const pollRow=()=>row('刷新间隔',numericMenu('poll',[15,60,180,300,600,1800,3600],v=>v%60?v+' 秒':v/60+' 分钟','刷新间隔'));
const hideRow=s=>row('隐藏离线设备',toggle('hide',s.hide,'隐藏离线设备'));
const surface=root.querySelector('.bt-surface');
const el=surface.querySelector('.preferences');
const workspace=surface.querySelector('.workspace');
const slots=['主题色','窗口底色','导航底色'];
const labels=['色相','饱和度','亮度'];
// A draft belongs to this window. Incoming battery readings never replace it.
let s, snapshot, view;
const taskDark=()=>s.task===2 || (s.task===0 && snapshot.taskDark);
let tab=0,editing=false,slot=0,notice='',draft=null,invalid=false;
const side=()=>darkFor(s.mode)?'night':'day';
const rgb=hex=>[1,3,5].map(offset=>parseInt(hex.slice(offset,offset+2),16));
const hex=v=>'#'+v.map(x=>Math.round(Math.max(0,Math.min(255,x))).toString(16).padStart(2,'0')).join('').toUpperCase();
const mix=(a,b,t)=>hex(rgb(a).map((x,i)=>x+(rgb(b)[i]-x)*t));
function luminance(c){
 const v=rgb(c).map(x=>x/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4);
 return .2126*v[0]+.7152*v[1]+.0722*v[2];
}
function contrast(a,b){
 const u=luminance(a),v=luminance(b);
 return (Math.max(u,v)+.05)/(Math.min(u,v)+.05);
}
const strongest=bg=>contrast(bg,'#FFFFFF')>contrast(bg,'#000000')?'#FFFFFF':'#000000';
function readable(c,bg,required=4.55){
 if(contrast(c,bg)>=required)return c;
 const target=strongest(bg);
 for(let i=1;i<=25;i++){
  const v=mix(c,target,i/25);
  if(contrast(v,bg)>=required)return v;
 }
 return target;
}
function getHsl(code){
 const [r,g,b]=rgb(code).map(x=>x/255);
 const a=Math.max(r,g,b),z=Math.min(r,g,b),d=a-z,l=(a+z)/2;
 const hue=d===0?0:a===r?((g-b)/d+6)%6:a===g?(b-r)/d+2:(r-g)/d+4;
 return [Math.round(hue*60),Math.round(100*(d===0?0:d/(1-Math.abs(2*l-1)))),Math.round(l*100)];
}
function fromHsl([h,ss,ll]){
 const l=ll/100,a=ss/100*Math.min(l,1-l);
 return hex([0,8,4].map(n=>{const k=(n+h/30)%12;return 255*(l-a*Math.max(-1,Math.min(k-3,9-k,1)))}));
}
function palette(){
 const dark=darkFor(s.mode);
 const colorset=colors[s.custom?s.seed:s.theme];
 const user=s.custom?s[side()]:[];
 const tone=user[0]||colorset[dark?2:1];
 const canvas=user[1]||mix(dark?'#171B22':'#F6F7FA',tone,.035);
 const invert=strongest(canvas)==='#FFFFFF';
 const ink=readable(invert?'#F5F7FC':'#17202D',canvas);
 const paper=user[1]?mix(canvas,strongest(canvas)==='#FFFFFF'?'#000000':'#FFFFFF',.17):(dark?mix('#242932',tone,.035):'#FFFFFF');
 const navigation=user[2]||mix(canvas,ink,.065);
 return {dark,canvas,ink,tone,paper,navigation,invert,colors:[tone,canvas,navigation]};
}
function batteryColors(prefix,paper,foreground,tone,dark){
 const track=mix(paper,foreground,.065);
 const ink=readable(foreground,track);
 const fill=hue=>readable(mix(paper,hue,dark ? .4 : .27),ink);
 return {
  [prefix+'-track']:track,[prefix+'-ink']:ink,[prefix+'-rim']:mix(paper,foreground,.48),
  [prefix+'-charge']:fill(tone),[prefix+'-full']:fill('#10A974'),[prefix+'-low']:fill('#F04F4E')
 };
}
function paint(){
 const p=palette();
 const group=mix(p.canvas,p.ink,.055);
 const glassBase=mix(p.paper,p.tone,p.invert?.18:.095);
 el.style.setProperty('--bt-base',glassBase);
 el.style.setProperty('--bt-icon-fg',readable(p.tone,glassBase,5));
 el.style.setProperty('--bt-fg',readable(p.tone,glassBase,5.5));
 const activeOutline=readable(p.tone,p.paper,3.1);
 const on=readable(strongest(p.tone)==='#FFFFFF'?'#FFFFFF':'#102033',p.tone);
 const vars={
  tone:p.tone,ink:p.ink,paper:p.paper,canvas:p.canvas,navigation:p.navigation,
  navtext:readable(mix(p.navigation,strongest(p.navigation),.75),p.navigation),
  sub:readable(mix(p.canvas,p.ink,.76),p.canvas),group,
  'accent-ink':readable(p.tone,p.canvas),
  'paper-ink':readable(p.tone,p.paper),
  'body-ink':readable(p.ink,p.paper),
  'select-ink':readable(p.ink,group),
  'paper-sub':readable(mix(p.paper,p.ink,.76),p.paper),
  'edit-keyline':readable(p.tone,group,3.1),
  navedge:s.custom&&contrast(p.navigation,p.paper)<1.4?activeOutline:'transparent',
  'keyline':readable(p.tone,p.canvas,3.1),
  'tray-accent':s.custom?readable(p.tone,taskDark()?'#1D222A':'#FAFBFF',3.1):colors[s.theme][taskDark()?2:1],
  'on':on,veil:p.dark?'.56':'0',
  tint:mix(p.paper,p.tone,.12),
  'selected-ink':readable(p.tone,mix(p.paper,p.tone,.12)),
  'edited':p.colors[slot],
  ...batteryColors('battery',p.paper,p.ink,p.tone,p.invert),
  ...batteryColors('bar',taskDark()?'#303139':'#FFFFFF',taskDark()?'#F5F7FC':'#17202D',
    s.custom?p.tone:colors[s.theme][taskDark()?2:1],taskDark())
 };
 surface.style.colorScheme=p.invert?'dark':'light';
 document.documentElement.style.colorScheme=surface.style.colorScheme;
 document.body.style.backgroundColor=view==='panel'?p.paper:p.canvas;
 Object.entries(vars).forEach(([key,value])=>surface.style.setProperty('--'+key,value));
 el.querySelectorAll('[data-dot]').forEach(point=>point.style.backgroundColor=p.colors[Number(point.dataset.dot)]);
 if(!editing||tab!==0)return;
 const value=p.colors[slot].toUpperCase();
 const [h,sat,l]=draft??getHsl(value);
 const stops=['linear-gradient(90deg,#ff0000,#ffff00,#00ff00,#00ffff,#0000ff,#ff00ff,#ff0000)',
  'linear-gradient(90deg,hsl('+h+' 0% '+l+'%),hsl('+h+' 100% '+l+'%))',
  'linear-gradient(90deg,#000,hsl('+h+' '+sat+'% 50%),#fff)'];
 const field=el.querySelector('.hex');
 if(document.activeElement!==field)field.value=value;
 const picker=el.querySelector('input[type=color]');
 if(picker.value.toUpperCase()!==value)picker.value=value;
 el.querySelectorAll('[data-slider]').forEach((r,i)=>{
  const v=[h,sat,l][i];
  r.value=v;r.style.setProperty('--spectrum',stops[i]);
  r.nextElementSibling.textContent=v+(i===0?'°':'%');
 });
}
function colorEditor(){
 const entries=slots.map((name,i)=>button('slot',i,'<span class="colorpoint" data-dot="'+i+'"></span>'+name,'',i===slot)).join('');
 const range=labels.map((name,i)=>'<label><span>'+name+'</span><input class="cursor-interaction" aria-label="'+name+'" data-slider="'+i+'" type="range" min="0" max="'+(i===0?360:100)+'" step="1"><output></output></label>').join('');
 return '<div class="editbox"><div class="edittargets" role="group" aria-label="要修改的颜色">'+entries+'</div>'+
 '<div class="editline"><input type="color" class="cursor-interaction" aria-label="选取'+slots[slot]+'"><input class="hex" type="text" maxlength="7" autocomplete="off" spellcheck="false" aria-label="十六进制色值" placeholder="#C2A7FF">'+
 button('auto',0,svg('reload',12)+'恢复默认','link',undefined,'恢复'+slots[slot]+'默认值')+'</div><span class="err" role="alert"></span><div class="ranges">'+range+'</div></div>';
}
function taskline(){
 const dark=taskDark();
 let rows=snapshot.devices.filter(d=>d.connected&&s.on[kinds.indexOf(d.kind)]);
 if(!s.every && rows.length) rows=[lowest(rows)??rows[0]];
 const pictures=rows.slice(0,5).map(d=>icon(d,16,s.style,dark,true)).join('');
 return '<div class="taskline" aria-label="任务栏图标预览" style="color-scheme:'+(dark?'dark':'light')+'">'+
   svg('up',15)+'<span class="taskglyph">'+(pictures||icon(sample,16,s.style,dark,true))+'</span></div>';
}
function taskRow(){
 return block('<div class="trayrow"><span>任务栏图标</span>'+taskline()+menu('task',s.task,taskModes,'任务栏图标')+'</div>');
}
function appearance(){
 const customButton=editing?button('presets',0,svg('paint',14)+'预设主题','link'):
 button('custom',0,'<span class="wheel"></span>'+(s.custom?'编辑':'自定义'),'link',s.custom,s.custom?'编辑自定义配色':'自定义配色');
 const customStatus=s.custom?'<span class="sub"><span class="colorpoint" data-dot="0"></span>'+(editing?(darkFor(s.mode)?'深色':'浅色'):'自定义配色')+'</span>':'';
 const info='<div class="customArea">'+customStatus+customButton+'</div>';
 return heading('主题颜色',editing?colorEditor():palettes(),info)+heading('设备图标',stylePicks(s))+taskRow();
}
function deviceSettings(){
 const cards=kinds.map((kind,i)=>{
  const [title,g]=types[kind];
  return '<label class="device-option"><span class="devsymbol">'+svg(g,22)+'</span><span><strong>'+title+'</strong><span class="sub" data-kind="'+kind+'">'+escapeText(kindDescription(kind))+'</span></span>'+toggle('on'+i,s.on[i],title)+'</label>';
 }).join('');
 return heading('设备类型','<div class="device-grid">'+cards+'</div>')+heading('设备列表',block(pollRow(s)+hideRow(s)));
}
function kindDescription(kind){
 if(!s.on[kinds.indexOf(kind)])return '已关闭';
 const names=snapshot.devices.filter(d=>d.kind===kind&&d.connected).map(d=>d.name);
 return names.join('、') || (!snapshot.settings.on[kinds.indexOf(kind)]?'保存后检测':'未检测到已连接设备');
}
function reminderSettings(){
 const rules=row('低电量通知',toggle('low',s.low,'低电量通知'))+
  row('提醒阈值',numericMenu('threshold',[10,15,20,25,30,40,50],v=>v+'%','提醒阈值',!s.low))+
  row('重复提醒',toggle('repeat',s.repeat,'重复提醒',!s.low),'每下降 5 个百分点或每隔 30 分钟提醒一次');
 const text=s.low?'设备电量降到 '+s.threshold+'% 时提醒':'低电量通知已关闭';
 return heading('通知规则',block(rules))+heading('提醒示例',block('<div class="devicepreview">'+
   svg('bell',24)+'<span>'+text+'<span class="sub">点击通知可打开主窗口</span></span></div>'));
}
function traySettings(){
 return heading('显示选项',block(row('显示所有设备',toggle('every',s.every,'显示所有设备'),'关闭后只显示电量最低的设备')+row('显示续航与预计充满时间',toggle('runtime',s.runtime,'显示续航与预计充满时间'))+row('显示「主窗口」入口',toggle('mainLink',s.mainLink,'显示主窗口入口'))+row('显示「设置」入口',toggle('settingsLink',s.settingsLink,'显示设置入口'))));
}
function render(restoreKey){
 const nav='<nav class="bt-nav" aria-label="设置分组">'+sections.map(([name,g],i)=>button('tab',i,svg(g,15)+name,'',tab===i)).join('')+'</nav>';
 const head='<header class="topline">'+brand(channel())+nav+button('cancel',0,svg('close',15),'dismiss',undefined,'关闭设置')+'</header>';
 const right=tab===3?'':tab===0?modeSwitch(s):'<span class="pagesub">'+['',s.on.filter(Boolean).length+' 类设备已启用',s.low?'电量 ≤ '+s.threshold+'% 时提醒':'通知已关闭'][tab]+'</span>';
 const title='<header class="heading"><h2>'+sections[tab][0]+'</h2>'+right+'</header>';
 const footer='<footer class="bt-actions">'+button('diagnose',0,svg('pulse',16)+'诊断','diagnose')+'<span class="bt-notice" role="status">'+escapeText(notice)+'</span>'+button('cancel',0,'取消','bt-action')+button('save',0,'保存','bt-action main-action')+'</footer>';
 const content=[appearance,deviceSettings,reminderSettings,traySettings][tab]();
 if(!el.querySelector('.bt-nav')){
  el.innerHTML='<div class="bt-stage"><main class="window sheet tabs" aria-label="BatteryTray '+channel()+'设置">'+head+'<div class="page"><div class="pagebody">'+title+content+'</div>'+footer+'</div></main></div>';
 }else{
  el.querySelectorAll('.bt-nav button').forEach((b,i)=>b.setAttribute('aria-pressed',String(i===tab)));
  el.querySelector('.pagebody').innerHTML=title+content;
  el.querySelector('.bt-notice').textContent=notice;
 }
 invalid=false;
 paint();
 installGlass();
 if(restoreKey){
 const ref=Array.from(el.querySelectorAll('[data-key],[data-op]')).find(o=>o.dataset.key===restoreKey.key&&o.dataset.op===restoreKey.op&&o.dataset.value===restoreKey.value);
 ref?.focus({preventScroll:true});
 feedback(ref);
 }
}
function showError(bad){
 invalid=bad;
 const field=el.querySelector('.hex');
 if(!field)return;
 field.setAttribute('aria-invalid',String(bad));
 el.querySelector('.err').textContent=bad?'请输入六位十六进制色值，例如 #C2A7FF。':'';
}
function customValue(value){
 s[side()][slot]=value;
 showError(false);
 notice='';
 el.querySelector('.bt-notice').textContent='';
 paint();
}
function applyText(t,finish){
 let code=t.value.trim().replace(/^#/,'').toUpperCase();
 if(finish&&/^[0-9A-F]{3}$/.test(code))code=code.split('').map(x=>x+x).join('');
 if(/^[0-9A-F]{6}$/.test(code)){
  draft=null;customValue('#'+code);
  if(finish)t.value='#'+code;
  return true;
 }
 showError(finish||code.length>=6||/[^0-9A-F]/.test(code));
 return false;
}
el.addEventListener('click',event=>{
 const b=event.target.closest('button[data-op]');
 if(b)activateButton(b);
});
function activateButton(b){
 const op=b.dataset.op,x=Number(b.dataset.value);
 if(op==='cancel'){send('hide');return}
 if(op==='diagnose'){send('diagnose');return}
 if(op==='save'){
  const field=el.querySelector('.hex');
  if(field && !applyText(field,true)){field.focus();return}
  send('save',{settings:s});
  return;
 }
 if(op==='style'){selectIconStyle(x);return}
 draft=null;notice='';
 let focus=b.dataset;
 if(op==='tab'){
  tab=x;
  el.querySelector('.pagebody').scrollTop=0;
 }
 if(op==='theme'){s.theme=x;s.custom=false;editing=false}
 if(op==='mode')s.mode=x;
 if(op==='custom'){
  if(![...s.day,...s.night].some(Boolean))s.seed=s.theme;
  s.custom=true;editing=true;slot=0;
  focus={op:'slot',value:'0'};
 }
 if(op==='slot')slot=x;
 if(op==='auto')s[side()][slot]=null;
 if(op==='presets'){editing=false;focus={op:'custom',value:'0'}}
 render(focus);
}
el.addEventListener('input',e=>{
 const t=e.target;
 if(t.type==='color'){draft=null;customValue(t.value.toUpperCase())}
 if(t.type==='range'){
  draft=draft??getHsl(palette().colors[slot]);
  draft[Number(t.dataset.slider)]=Number(t.value);
  customValue(fromHsl(draft));
 }
 if(t.matches('.hex'))applyText(t,false);
});
el.addEventListener('change',e=>{
 const t=e.target,k=t.dataset.key;
 if(t.matches('.hex')){applyText(t,true);return}
 if(t.type==='color'||t.type==='range'){return}
 if(!k)return;
 if(k.startsWith('on'))s.on[Number(k.slice(2))]=t.checked;
 else s[k]=t.type==='checkbox'?t.checked:Number(t.value);
 notice='';render(t.dataset);
});
el.addEventListener('keydown',e=>{
 if(!e.target.matches('.hex'))return;
 if(e.key==='Enter'){
  e.preventDefault();
  if(applyText(e.target,true)){e.target.blur()}
 }else if(e.key==='Escape'){
  e.preventDefault();e.target.value=palette().colors[slot];showError(false);
 }
});
Object.assign(glyphs,{
 download:'<path d="M12 3v12m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>',
 external:'<path d="M13 4h7v7M20 4 9 15M9 5H5a1 1 0 0 0-1 1v13a1 1 0 0 0 1 1h13a1 1 0 0 0 1-1v-4"/>',
 edit:'<path d="m15 5 4 4M4 20l4.5-1L21 6.5 17.5 3 5 15.5Z"/>',
 gear:'<path d="m10 2-.7 2.7-2 .98-2.7-.85-2 3.5 2 1.96v3.42l-2 1.96 2 3.5 2.7-.85 2 .98L10 22h4l.7-2.7 2-.98 2.7.85 2-3.5-2-1.96v-3.42l2-1.96-2-3.5-2.7.85-2-.98L14 2Z"/><circle cx="12" cy="12" r="3.6"/>',
 bolt:'<path d="M14 2 4 14h7l-1 8 10-13h-7Z" fill="currentColor" stroke-width="1.3"/>',
 close:'<path d="m5 5 14 14M19 5 5 19"/>',
 alert:'<path d="M10 4a2.3 2.3 0 0 1 4 0l8 14a2 2 0 0 1-1.8 3H3.8A2 2 0 0 1 2 18Z"/><path d="M12 9v5m0 3v.1" stroke-width="2.1"/>',
 open:'<rect x="2.5" y="4" width="19" height="16" rx="3"/><path d="M3 9h18m-14 5h3m-3 3h7"/>'
});
