// Run after build_trial.py --host-only with Node and Playwright available.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { pathToFileURL } = require('node:url');
const { resolve } = require('node:path');
const { mkdirSync } = require('node:fs');
const out = resolve(__dirname, '../build/trial');
const settings = { on:[true,true,true,true], task:0, theme:0, mode:2, style:2, seed:0,
  custom:false, day:[null,null,null],night:[null,null,null],poll:180,threshold:20,
  low:true,repeat:true,every:true,runtime:true,hide:false,mainLink:true,settingsLink:true };
const devices = ['mouse','keyboard','headset','controller'].map((kind,i)=>({
 id:'device-'+i,name:['无线鼠标','机械键盘','降噪耳机','无线手柄'][i],original:'测试设备 '+i,kind,
 pct:[48,72,100,16][i],charging:i<2,connected:true,connection:['2.4 GHz','USB','蓝牙','蓝牙'][i],
 runtime:['约 1 小时 15 分钟充满','约 50 分钟充满','','约剩 2.5 小时'][i],
 details:[['连接方式','蓝牙'],['状态','已连接']]
}));
const state = { settings, devices, taskDark:true, failed:false, refreshed:'09:16:00', tab:0, version:'3.1.4' };
const widths = [320,360,390,438,480,530,540,560,580,600,640,670,685,686,687,710,736,740,780,1024];
(async()=>{
 const b=await chromium.launch({channel:'msedge',headless:true});
 try {
  mkdirSync(out+'/checks',{recursive:true});
  const p=await b.newPage({offline:true, reducedMotion:'reduce',viewport:{width:740,height:920}});
  p.setDefaultTimeout(3000);
  const errors=[];
  p.on('pageerror',e=>{errors.push(e.message);console.error(e.message)});
  p.on('request',r=>{if(/^https?:/.test(r.url()))errors.push(r.url())});
  await p.addInitScript(()=>{
    window.sent=[];
    window.chrome.webview={
      postMessage:msg=>window.sent.push(structuredClone(msg)),
      addEventListener:(key,fn)=>window.receive=data=>fn({data})
    };
  });
  await p.goto(pathToFileURL(out+'/host/ui.html').href);
  assert.deepEqual(errors,[]);
  const incoming=data=>p.evaluate(data=>window.receive(data),data);
  const open=(view,overrides={})=>incoming({...state,cmd:'open',view,...overrides});
  const posted=op=>p.evaluate(op=>window.sent.filter(e=>e.op===op).at(-1),op);
  const button=(key,i=0)=>p.locator('button[data-op="'+key+'"][data-value="'+i+'"]').first();
  const resize=async (width,height=920)=>{
   await p.setViewportSize({width,height});
   await p.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
  };
  const capture=async name=>{
    await p.mouse.move(0,p.viewportSize().height-1);
    await p.evaluate(()=>document.activeElement?.blur());
    await p.locator('.bt-surface').screenshot({path:out+'/checks/'+name+'.png',animations:'disabled'});
  };
  assert(await posted('ready'));
  await open('settings',{settings:{...settings,on:[true,false,true,true]},devices:[]});
  // UI Automation can deliver clicks with a click count and no pointer events.
  const activate=key=>key.dispatchEvent('click',{detail:1});
  await activate(button('mode',1));
  assert.equal(await button('mode',1).getAttribute('aria-pressed'),'true');
  await activate(button('tab',1));
  await p.locator('[data-key="on1"]').check();
  assert.equal(await p.locator('[data-kind="keyboard"]').innerText(),'保存后检测');
  await open('settings');await capture('settings');
  assert.equal(await p.locator('.preferences .brand small').innerText(),state.version);
  let count=0;
  for (const width of widths){
   await resize(width);
   const result=await p.evaluate(()=>{
    const box=e=>e.getBoundingClientRect(),query=s=>document.querySelector(s);
    const click=(op,v)=>query('[data-op="'+op+'"][data-value="'+v+'"]').click();
    const tests=[];
    for(const mode of [1,2]){
     click('mode',mode);
     for(let k=0;k<6;k++){
      click('theme',k);
      const grid=query('.themes'),cards=[...grid.querySelectorAll('.pick')];
      const cols=[...document.querySelectorAll('.styles .pick')].map(box);
      const wins=cards.map(c=>box(c.querySelector('.miniwin')));
      const chips=cards.map(c=>getComputedStyle(c.querySelector('.theme-sample'),'::after').backgroundColor);
      tests.push(grid.innerText.trim()==='' && !query('.customArea .sub')&&new Set(chips).size===6 &&
       wins.length===6 && wins[3].top>wins[0].bottom && grid.scrollWidth<=grid.clientWidth+1 &&
       cards.every((c,j)=>{
        const a=wins[j],b=cols[j%3];
        return !!c.getAttribute('aria-label')&&!!c.querySelector('.tick')===(k===j)&&
          Math.abs(a.left+a.right-b.left-b.right)<.15 &&
          Math.abs(a.top-wins[j<3?0:3].top)<.1;
       }));
     }
    }
    return tests;
   });
   assert(result.every(Boolean),'layout '+width);count+=result.length;
   for(const tab of [1,2,3,0]){
    await button('tab',tab).click();
    const bad=await p.evaluate(()=>[...document.querySelectorAll('button,select,input,.block,.device-grid,.pagebody,.bt-stage')]
      .filter(n=>n.getBoundingClientRect().right>innerWidth+1||n.getBoundingClientRect().left< -1)
      .map(e=>e.className||e.tagName));
    assert.deepEqual(bad,[],width+' tab '+tab);
   }
  }
  await resize(740);
  await button('theme',3).click();
  await incoming({...state,cmd:'snapshot'});
  assert.equal(await button('theme',3).getAttribute('aria-pressed'),'true');
  await button('custom').click();await p.locator('.hex').fill('xyz');await button('save').click();
  assert.equal(await posted('save'),undefined);
  await p.locator('.hex').fill('#00AA77');await p.locator('.hex').press('Enter');
  await button('presets').click();
  await button('style',2).focus();await p.keyboard.press('Home');
  assert.equal(await button('style',0).getAttribute('aria-pressed'),'true');
  const a=await button('style',0).boundingBox(),z=await button('style',2).boundingBox();
  await p.mouse.move(a.x+a.width/2,a.y+35);await p.mouse.down();
  await p.mouse.move(z.x+z.width/2,z.y+35,{steps:14});await p.mouse.up();
  assert.equal(await button('style',2).getAttribute('aria-pressed'),'true');
  await button('tab',1).click();await p.locator('[data-key="on2"]').uncheck();
  await p.locator('[data-key="poll"]').selectOption('600');
  await button('tab',2).click();await p.locator('[data-key="threshold"]').selectOption('25');
  await button('tab',3).click();await p.locator('[data-key="mainLink"]').uncheck();
  await button('save').click();
  const saved=(await posted('save')).settings;
  assert.equal(saved.night[0],'#00AA77');assert.equal(saved.style,2);
  assert.deepEqual(saved.on,[true,true,false,true]);assert(!saved.mainLink);
  assert.equal(saved.poll,600);assert.equal(saved.threshold,25);
  await open('settings',{tab:1,settings:{...settings,poll:45,threshold:17}});
  assert.equal(await p.locator('[data-key="poll"]').inputValue(),'45');
  await button('tab',2).click();
  assert.equal(await p.locator('[data-key="threshold"]').inputValue(),'17');
  // A mouse has an extra action. It must not displace the reading or the edit button.
  const mixed=[{...devices[0],name:'Razer Viper V3 Pro Wireless'},...devices.slice(1),
    {...devices[0],id:'offline',connected:false,pct:96}];
  let homes=0;
  for(const width of [320,360,410,411,438,740]){
   await resize(width);
   const baseline=new Map();
   for(const style of [0,1,2])for(const mode of [1,2]){
    await open('home',{devices:mixed,settings:{...settings,style,mode}});
    const list=await p.locator('.device-home .roster').innerHTML();
    if(style===0)baseline.set(mode,list);
    else assert.equal(list,baseline.get(mode),'Device icon style changed the home list');
    const aligned=await p.evaluate(()=>{
     const box=e=>e.getBoundingClientRect();
     const rows=[...document.querySelectorAll('.home-row')];
     const column=(selector,key)=>rows.map(row=>box(row.querySelector(selector))[key]);
     const straight=values=>Math.max(...values)-Math.min(...values)<1;
     return straight(column('.level > *','right'))&&straight(column('.model','left'))&&
       straight(column('[data-op=rename]','right'))&&rows.every(row=>{
        const rect=selector=>box(row.querySelector(selector));
        const symbol=rect('.device-symbol'),name=rect('.nameplate'),tools=rect('.tools'),value=rect('.level');
        if(row.querySelector('.soft-battery,.battery-mark')||!row.querySelector('.device-symbol svg'))return false;
        if(row.querySelector('.device-symbol').nextElementSibling!==row.querySelector('.nameplate'))return false;
        return symbol.right<=name.left&&name.right<=tools.left&&tools.right<=value.left&&
          value.right<=box(row).right+1&&row.scrollWidth<=row.clientWidth+1;
       });
    });
    assert(aligned,JSON.stringify({width,style,mode}));
    assert.deepEqual(await p.locator('.home-row .level').allTextContents(),['48%','72%','100%','16%','—']);
    assert.equal(await p.locator('.connected-count').innerText(),'4 个已连接');
    assert.equal(await p.locator('.offline .state').innerText(),'未连接');
    assert.equal(await p.locator('.offline [data-op=mouse]').count(),0);
    assert.equal(await p.locator('.offline [data-op=rename]').count(),1);
    assert.equal((await p.locator('.offline .level').textContent()).trim(),'—');
    assert.equal(await p.locator('.state.low svg,.state.charging svg,.state.full svg').count(),4);
    homes++;
   }
  }
  console.log(homes,'home layouts with mixed actions, states and aligned readings passed.');
  // Replay a settings save while the same home window stays open.
  await resize(438);
  const pair=[{...devices[0],connected:true,charging:false,pct:92},
              {...devices[3],connected:true,charging:false,pct:10}];
  const homeState={...state,devices:pair,settings:{...settings,style:2}};
  const linked={...pair[0],name:'ROG KERIS WIRELESS AIMPOINT',connection:'蓝牙连接',pct:93,runtime:''};
  await open('home',{...homeState,devices:[linked]});
  assert.equal(await button('mouse').count(),1);
  await button('refresh').click();
  assert(await posted('refresh'));
  await incoming({...homeState,cmd:'snapshot',devices:[{...linked,connected:false,connection:'未连接'}]});
  assert.equal(await p.locator('.connected-count').innerText(),'0 个已连接');
  assert.equal(await button('mouse').count(),0);
  assert.doesNotMatch(await p.locator('.roster').innerText(),/93%/);
  await capture('keris-disconnected');
  await incoming({...homeState,cmd:'snapshot',devices:[linked]});
  assert.equal(await button('mouse').count(),1);
  assert.equal(await p.locator('.level').innerText(),'93%');
  await open('home',homeState);
  await button('details').click();
  const homeList=p.locator('.device-home .roster');
  const fixed=await homeList.innerHTML();
  for(const style of [0,1,2]){
   await incoming({...homeState,cmd:'saved',settings:{...settings,style}});
   assert.equal(await homeList.innerHTML(),fixed);
  }
  await incoming({...homeState,cmd:'snapshot',devices:[{...pair[0],pct:91},pair[1]]});
  assert.deepEqual(await p.locator('.home-row .level').allTextContents(),['91%','10%']);
  await button('details').click();
  const trayIcons=new Set();
  for(const style of [0,1,2]){
   await open('panel',{devices:pair,settings:{...settings,style}});
   trayIcons.add(await p.locator('.fly-row .face').first().innerHTML());
  }
  assert.equal(trayIcons.size,3,'Tray icon styles must remain distinct');
  await resize(438);await open('home');await capture('home');
  assert.equal(await p.locator('.workspace .brand').innerText(),'BatteryTray');
  assert.equal(await p.locator('.workspace .brand small').count(),0);
  assert(!(await p.locator('.workspace').innerText()).includes(state.version));
  await button('update').click();assert(await posted('update'));
  await incoming({...state,cmd:'snapshot',updateAvailable:true});
  assert.match(await button('update').innerText(),/有新版本/);
  await open('home',{version:null});
  assert.equal(await p.locator('.workspace .brand small').innerText(),'试用版');
  assert.equal(await button('update').count(),0);
  await open('home');
  assert.equal(await button('details').getAttribute('aria-expanded'),'false');
  await button('details').click();await p.locator('.details').waitFor();
  assert.equal(await button('details').getAttribute('aria-expanded'),'true');
  assert.equal(await button('details').getAttribute('title'),'收起设备详情');
  await button('rename').click();await p.locator('.name-field').fill('左手鼠标');
  await incoming({...state,cmd:'snapshot'});await p.keyboard.press('Enter');
  assert.deepEqual(await posted('rename'),{op:'rename',name:'左手鼠标',id:devices[0].id});
  await incoming({...state,cmd:'renamed'});
  await button('refresh').click();assert(await posted('refresh'));await incoming({...state,cmd:'snapshot'});
  await button('mouse').click();assert.equal((await posted('mouse')).id,devices[0].id);
  await open('home',{devices:[{...devices[0],name:'<b>不渲染标签</b>',pct:0},{...devices[1],pct:null,connected:false}]});
  assert.equal(await p.locator('.model b').count(),0);
  assert.match(await p.locator('.lowest').innerText(),/0%/);
  const keris={openId:12,name:'ROG KERIS WIRELESS AIMPOINT',connection:'蓝牙连接',phase:'loading'};
  const config={...keris,phase:'ready',connection:'2.4G',complete:true,editable:true,stagedDpi:true,
   defaultStages:[400,800,1600,3200],
   active:1,stages:[400,800,1600,3200],dpi:800,rate:500,rates:[125,250,500,1000],minDpi:100,maxDpi:35000,
   options:['默认值','无操作','鼠标按键：前进键'],buttons:['左键','右键','滚轮中键','后退键','前进键','DPI 键','滚轮上','滚轮下']
    .map((name,id)=>({id,name,label:'默认值'}))};
  const mouseState=fields=>incoming({cmd:'mouseState',mouseState:{...keris,...fields}});
  const mouseFrame=p.locator('.mouse-window');
  const setStage=p.locator('[data-stage="1"]');
  const resetStages=button('mouseAction','resetStages');
  async function resetDraft(){
   assert.equal(await resetStages.innerText(),'重置');
   assert(await resetStages.evaluate(b=>{
    const title=b.parentElement.querySelector('h3');
    return title.innerText==='DPI 挡位'&&title.getBoundingClientRect().right<=b.getBoundingClientRect().left;
   }));
   const sent=()=>p.evaluate(()=>window.sent.filter(m=>m.op==='mouseAction').length);
   const before=await sent();
   await resetStages.click();
   assert.equal(await sent(),before);
   assert.equal(await mouseFrame.locator('dialog[open]').count(),0);
   assert.match(await mouseFrame.locator('.mouse-notice').innerText(),/已填入默认挡位.*应用/);
   assert.deepEqual(await mouseFrame.locator('[data-stage]').evaluateAll(xs=>xs.map(x=>x.valueAsNumber)),
    config.defaultStages);
  }
  const inlineError={phase:'failed',reason:'鼠标处于休眠状态，请移动鼠标后重试。'};
  for(const width of [320,360,476,740])for(const mode of [1,2]){
   await resize(width);
   await open('mouse',{settings:{...settings,theme:3,mode},mouseState:keris});
   assert.doesNotMatch(await mouseFrame.innerText(),/1600|1000|出厂|应用/);
   await mouseState({...inlineError,bluetooth:true,reason:'请改用 USB 数据线或 2.4 GHz 接收器，刷新设备列表后重新打开设置。'});
   assert.equal(await mouseFrame.locator('input,select').count(),0);
   assert.match(await mouseFrame.innerText(),/蓝牙连接仅支持读取电量/);
   if(width===476)await capture('mouse-bluetooth-'+mode);
   await button('mouseRefresh').click();
   assert.deepEqual(await p.evaluate(()=>window.sent.slice(-3).map(m=>m.op)),['hide','home','refresh']);
   await mouseState({...inlineError,reason:'<b>无响应</b>'});
   assert.equal(await mouseFrame.locator('.update-detail b').count(),0);
   await button('mouseAction','retry').click();
   assert.deepEqual(await posted('mouseAction'),{op:'mouseAction',openId:12,action:'retry'});
   await mouseState({...inlineError,connection:'未连接',offline:true,reason:'请重新连接鼠标，刷新设备列表后再打开设置。'});
   assert.match(await mouseFrame.innerText(),/鼠标已断开/);
   assert.equal(await mouseFrame.locator('input,select,[data-op=mouseAction]').count(),0);
   assert.equal(await button('mouseRefresh').count(),1);
   if(width===476)await capture('mouse-disconnected-'+mode);
   await mouseState({...config,connection:'蓝牙连接',kerisBle:true,rate:250,rates:[125,250],
    stages:[500,1000,2000,4000],dpi:1000,
    buttons:config.buttons.map((b,i)=>i?b:{...b,id:496})});
   assert.equal(await mouseFrame.locator('[data-mapping]').count(),7);
   assert.equal(await mouseFrame.locator('[data-rate] option').count(),2);
   assert.equal(await mouseFrame.locator('[data-op=mouseConfirm]').count(),0);
   assert.match(await mouseFrame.innerText(),/保留主键/);
   if(width===476)await capture('keris-ble-'+mode);
   await mouseFrame.locator('[data-mapping]').first().selectOption('无操作');
   await mouseFrame.locator('[data-rate]').selectOption('125');
   await setStage.fill('');
   await resetDraft();
   assert.equal(await mouseFrame.locator('[data-current]').innerText(),'800');
   await button('mouseAction','apply').click();
   assert.deepEqual(await posted('mouseAction'),{op:'mouseAction',action:'apply',openId:12,active:1,
    rate:125,dpi:800,stages:config.defaultStages,buttons:['默认值','无操作',...Array(6).fill('默认值')]});
   await mouseState({...config,stages:[350,1200,2000,6400],dpi:1200});
   assert(await mouseFrame.evaluate(e=>[e,...e.querySelectorAll('.roster,.block,footer')].every(
    el=>el.scrollWidth<=el.clientWidth+1)),width+' mouse settings overflow');
   if(width===476)await capture('mouse-settings-'+mode);
   await resetDraft();
   assert.equal(await mouseFrame.locator('[data-current]').innerText(),'800');
   if(width===476)await capture('dpi-reset-'+mode);
   await setStage.fill('1250');
   await incoming({...state,cmd:'snapshot'});
   await mouseState({...inlineError,openId:11});
   assert.equal(await setStage.inputValue(),'1250');
   assert.equal(await mouseFrame.locator('[data-current]').innerText(),'1250');
   await mouseFrame.locator('[data-mapping]').first().selectOption('无操作');
   await button('mouseAction','apply').click();
   assert.deepEqual(await posted('mouseAction'),{op:'mouseAction',action:'apply',openId:12,active:1,
    rate:500,dpi:1250,stages:[400,1250,1600,3200],buttons:['无操作',...Array(7).fill('默认值')]});
  }
  await incoming({...state,cmd:'saved',settings:{...settings,custom:true,night:['#A0C8FF','#18231D',null]}});
  assert.equal(await setStage.inputValue(),'1250');
  assert.equal(await mouseFrame.evaluate(e=>getComputedStyle(e).backgroundColor),'rgb(24, 35, 29)');
  for(const action of ['factory','resetButtons']){
   await button('mouseConfirm',action).click();
   assert(await p.locator('dialog').isVisible());
   await p.keyboard.press('Escape');
   assert.equal((await posted('mouseAction')).action,action==='factory'?'apply':'factory');
   await button('mouseConfirm',action).click();
   await button('mouseAction',action).click();
   assert.deepEqual(await posted('mouseAction'),{op:'mouseAction',action,openId:12,confirmed:true});
  }
  await mouseState({...config,editable:false,readOnly:true});
  assert(await setStage.isDisabled());
  assert.doesNotMatch(await mouseFrame.innerText(),/出厂|应用|恢复默认按键|重置/);
  await mouseState({...config,editable:false,complete:false,rate:null,buttons:[]});
  assert.match(await mouseFrame.innerText(),/未读取到完整配置/);
  assert.equal(await resetStages.count(),0);
  await mouseState({...config,stages:[],defaultStages:[],editable:false,complete:false});
  assert.equal(await resetStages.count(),0);
  await mouseState({...config,connection:'USB',active:-1,dpi:null});
  await resetDraft();
  assert.equal(await mouseFrame.locator('[data-current]').innerText(),'未读取');
  await mouseState({...config,stagedDpi:false,connection:'USB',active:-1,name:'Razer Viper',
   stages:[500,900,1200],defaultStages:[400,800,1600]});
  await p.locator('[data-dpi]').fill('1600');
  await p.locator('[name=active]').nth(2).check();
  await resetStages.click();
  await button('mouseAction','apply').click();
  assert.deepEqual((await posted('mouseAction')).stages,[400,800,1600]);
  assert.equal((await posted('mouseAction')).active,2);
  assert.equal((await posted('mouseAction')).dpi,1600);
  console.log('Mouse settings, DPI reset drafts, read errors, retry, confirmation, read-only mode and theme changes passed.');
  const changeUpdate=updateState=>incoming({cmd:'updateState',updateState});
  const updateAction=async action=>{
   await button('updateAction',action).click();
   assert.deepEqual(await posted('updateAction'),{op:'updateAction',action});
  };
  const release={phase:'available',version:'3.0.3',automatic:true,setup:true,size:'11.7 MB',
   notes:'· 检查更新窗口跟随应用主题和明暗模式。\n· 主窗口标题更简洁，版本号可在设置中查看。'};
  const progress={phase:'downloading',version:release.version,percent:42,received:'4.9 MB',size:release.size};
  const phases=[{phase:'checking'},{phase:'current'},release,{phase:'checkFailed',reason:'GitHub 已限流，12:30:00 后可重试。请查看发布页。'},
    progress,{phase:'retrying',version:release.version,attempt:1,reason:'连接超时'},
    {...release,phase:'installFailed',reason:'下载中断，请重试。'},{phase:'done'},
    {phase:'retrying',operation:'check',attempt:2,reason:'连接超时'}];
  let layouts=0;
  for(const width of [320,438]){
   await resize(width);
   for(const mode of [1,2])for(const theme of [0,1,2,3,4,5]){
    await open('update',{settings:{...settings,mode,theme},updateState:phases[0]});
    for(const updateState of phases){
     await changeUpdate(updateState);
     const fits=await p.evaluate(()=>{
      const frame=document.querySelector('.update-window');
      const body=frame.getBoundingClientRect();
      return getComputedStyle(frame).borderRadius==='16px'&&frame.scrollWidth<=frame.clientWidth&&
       frame.querySelector('.brand').innerText==='BatteryTray'&&
       [...frame.querySelectorAll('button,.roster,.update-notes')].every(item=>{
        const r=item.getBoundingClientRect();
        return r.left>=body.left && r.right<=body.right && r.bottom<=body.bottom &&
         item.scrollWidth<=item.clientWidth;
       });
     });
     assert(fits,JSON.stringify({width,mode,theme,phase:updateState.phase}));
     if(width===438&&theme===0)await capture('update-'+(updateState.operation||'')+updateState.phase+'-'+(mode===1?'light':'dark'));
     layouts++;
    }
   }
  }
  await changeUpdate({phase:'current'});
  assert.match(await p.locator('.update-summary').innerText(),/已是最新版本/);
  assert((await p.locator('.update-summary').innerText()).includes(state.version));
  await updateAction('check');
  await changeUpdate({phase:'checkFailed',reason:'<b>网络超时</b>'});
  assert.equal(await p.locator('.update-detail b').count(),0);
  await updateAction('releases');
  await updateAction('check');
  await changeUpdate({...release,version:'<b>3.0.3</b>',notes:'<img src=x>\n'+'长说明'.repeat(420)});
  const notes=p.locator('.update-notes');
  assert.equal(await p.locator('.roster img,.roster b').count(),0);
  assert(await notes.evaluate(e=>e.scrollHeight>e.clientHeight&&e.scrollWidth===e.clientWidth));
  await notes.focus();await notes.evaluate(e=>e.scrollTop=100);
  await incoming({...state,cmd:'snapshot'});
  await incoming({cmd:'error',message:'无法保存设置'});
  assert.match(await p.locator('.update-summary').innerText(),/发现新版本/);
  assert(await notes.evaluate(e=>e.scrollTop===100&&document.activeElement===e));
  const custom={...settings,custom:true,night:['#B8EDCE','#18231D',null]};
  await incoming({...state,cmd:'saved',settings:custom});
  assert.equal(await p.locator('.update-window').evaluate(e=>getComputedStyle(e).backgroundColor),'rgb(24, 35, 29)');
  assert(await notes.evaluate(e=>e.scrollTop===100));
  await changeUpdate(release);
  for(const action of ['notes','setup','skip','install'])await updateAction(action);
  await changeUpdate({...progress,percent:null,size:''});
  assert(await p.locator('progress').evaluate(e=>e.position===-1));
  await button('hide').first().focus();
  await changeUpdate(progress);
  assert(await p.locator('progress').evaluate(e=>e.value===42&&document.activeElement.dataset.op==='hide'));
  for(const attempt of [1,2,3,4]){
   await changeUpdate({...phases[5],attempt});
   assert.equal(await p.locator('.update-summary strong').innerText(),'下载失败，正在重试');
   assert((await p.locator('.update-detail').innerText()).includes('第 '+(attempt+1)+' 次下载'));
   assert.equal(await p.locator('progress,[data-op=updateAction]').count(),0);
  }
  await changeUpdate(progress);
  assert.equal(await p.locator('progress').evaluate(e=>e.value),42);
  assert.doesNotMatch(await p.locator('.update-summary').innerText(),/重试/);
  await changeUpdate(phases[8]);
  assert.equal(await p.locator('.update-summary strong').innerText(),'检查更新失败，正在重试');
  assert.equal(await p.locator('progress').count(),0);
  await changeUpdate(phases[6]);await updateAction('install');
  await changeUpdate(phases[7]);assert.equal(await p.locator('[data-op=updateAction]').count(),0);
  await changeUpdate({...release,automatic:false,setup:false,notes:''});
  assert.equal(await p.locator('.update-notes,[data-value=install],[data-value=setup]').count(),0);
  await updateAction('notes');
  await p.keyboard.press('Escape');assert(await posted('hide'));
  await p.emulateMedia({colorScheme:'light'});
  await open('update',{settings:{...settings,mode:0},updateState:release});
  const background=()=>p.locator('.update-window').evaluate(e=>getComputedStyle(e).backgroundColor);
  const light=await background();
  await p.emulateMedia({colorScheme:'dark'});
  await p.waitForFunction(bg=>getComputedStyle(document.querySelector('.update-window')).backgroundColor!==bg,light);
  assert.equal(await p.locator('.update-notes').innerText(),release.notes);
  console.log(layouts,'update layouts, actions, progress, polling, plain text and custom colors passed.');
  await resize(386);await open('panel');await capture('panel');
  assert.equal(await p.locator('.fly-row .percent .soft-battery').count(),devices.length);
  assert.equal(await p.locator('.estimate').last().innerText(),'电量偏低 · '+devices[3].runtime);
  assert.equal(await p.locator('.percent.low svg[aria-hidden=true]').count(),1);
  const mouse={...devices[0],name:'Razer Viper V3 Pro Wireless',pct:82,charging:false,runtime:'正在收集电量数据…'};
  await open('panel',{devices:[mouse]});await capture('panel-single');
  const shortcut=op=>p.locator('.fly-shortcuts [data-op="'+op+'"]');
  const hides=()=>p.evaluate(()=>window.sent.filter(e=>e.op==='hide').length);
  const before=await hides();
  await p.keyboard.press('Escape');
  assert.equal(await hides(),before+1);
  await open('panel',{devices:[mouse]});
  for(const target of [p.locator('.fly-row'),shortcut('home'),shortcut('settings')]){
   await p.keyboard.press('Tab');
   assert(await target.evaluate(e=>e.matches(':focus-visible')&&getComputedStyle(e).outlineOffset==='-2px'));
  }
  for(const op of ['home','settings']){
   await shortcut(op).click();
   assert(await posted(op));
  }
  // Moving through either gutter, the reading and the shortcuts should keep
  // the same highlight. No button may paint a darker patch on top of it.
  for(const mode of [1,2]){
   await p.mouse.move(20,300);
   await open('panel',{devices:[mouse,devices[1]],settings:{...settings,mode,style:1}});
   const lines=p.locator('.fly-line');
   const first=await lines.first().boundingBox();
   assert.equal(first.x,0);assert.equal(first.width,386);
   const backgrounds=()=>lines.evaluateAll(rows=>rows.map(row=>getComputedStyle(row).backgroundColor));
   const idle=await backgrounds();
   await p.mouse.move(4,first.y+12);
   const lit=await backgrounds();
   assert.notEqual(lit[0],idle[0]);assert.equal(lit[1],idle[1]);
   for(const target of [p.locator('.fly-row').first(),shortcut('home'),shortcut('settings')]){
    await target.hover();
    assert.deepEqual(await backgrounds(),lit);
    const [fill,filter]=await target.evaluate(el=>{
     const s=getComputedStyle(el);return [s.backgroundColor,s.filter];
    });
    assert.equal(fill,'rgba(0, 0, 0, 0)');assert.equal(filter,'none');
   }
   await p.mouse.move(382,first.y+12);assert.deepEqual(await backgrounds(),lit);
   await lines.last().hover();assert.deepEqual(await backgrounds(),[idle[0],lit[0]]);
   await p.mouse.move(20,300);assert.deepEqual(await backgrounds(),idle);
  }
  for(const mainLink of [true,false])for(const settingsLink of [true,false]){
   await open('panel',{settings:{...settings,mainLink,settingsLink,runtime:false}});
   assert.equal(await shortcut('home').count(),+mainLink);
   assert.equal(await shortcut('settings').count(),+settingsLink);
   assert.equal(await p.locator('.fly-shortcuts').count(),+(mainLink||settingsLink));
   assert.equal(await p.locator('.estimate').first().innerText(),'正在充电');
   for(const width of [320,386,480]){
    await resize(width);
    for(const style of [0,1,2])for(const rows of [[mouse],devices,[]]){
     await open('panel',{devices:rows,settings:{...settings,mainLink,settingsLink,style}});
     const fits=await p.evaluate(()=>{
      const panel=document.querySelector('.flyout');
      const row=panel.querySelector('.fly-row,.empty-list').getBoundingClientRect();
      const actions=[...panel.querySelectorAll('.fly-shortcuts button')];
      const bounds=panel.getBoundingClientRect();
      return !panel.querySelector('footer') && panel.scrollWidth<=panel.clientWidth &&
       Math.abs(bounds.bottom-panel.lastElementChild.getBoundingClientRect().bottom)<1 &&
       [...panel.querySelectorAll('.fly-line')].every(line=>line.offsetWidth===panel.clientWidth) &&
       actions.every(b=>{
        const a=b.getBoundingClientRect();
        return a.left>=row.right && a.right<=bounds.right && a.top>=row.top && a.bottom<=row.bottom &&
         b.title===b.getAttribute('aria-label') && b.title.length>0;
       });
     });
     assert(fits,JSON.stringify({width,style,mainLink,settingsLink,count:rows.length}));
    }
   }
  }
  await resize(386);
  const longList=Array.from({length:12},(_,i)=>({...devices[i%4],name:'长名称'.repeat(32),id:String(i)}));
  for(const view of ['home','panel']){
   await open(view,{devices:[]});await p.locator('.empty-list').waitFor();
   await open(view,{devices:longList});
   assert((await posted('size')).height>920);
  }
  assert.equal(await p.locator('.resize-grips').count(),0);
  // Exercise hit testing at the actual viewport edges, including rounded corners.
  const fitsWindow=()=>p.locator('.sheet:visible').evaluate(sheet=>{
   const frame=sheet.getBoundingClientRect();
   return Math.abs(frame.width-innerWidth)<=1 && Math.abs(frame.height-innerHeight)<=1 &&
    [...sheet.querySelectorAll(':scope>header button,footer button')].every(el=>{
     const r=el.getBoundingClientRect();
     return r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight;
    });
  });
  for(const [view,width,height] of [['home',320,220],['settings',360,300],['update',340,240],['mouse',320,300]]){
   await resize(width,height);
   await open(view,{devices:longList,updateState:release,mouseState:config});
   for(const edge of ['n','ne','e','se','s','sw','w','nw']){
    const inset=edge.length===1?3:8;
    const x=edge.includes('w')?inset:edge.includes('e')?width-inset:width/2;
    const y=edge.includes('n')?inset:edge.includes('s')?height-inset:height/2;
    await p.mouse.click(x,y);
    assert.deepEqual(await posted('resize'),{op:'resize',edge},view+' '+edge);
   }
   await incoming({cmd:'resized'});
   assert(await fitsWindow(),view+' minimum size');
   if(view==='home'){
    const rows=p.locator('.roster');
    await rows.evaluate(e=>e.scrollTop=100);
    await incoming({...state,cmd:'snapshot',devices:longList});
    assert.equal(await rows.evaluate(e=>e.scrollTop),100);
   }else if(view==='settings'){
    const content=p.locator('.pagebody');
    assert(await content.evaluate(e=>{e.scrollTop=100;return e.scrollTop>0}));
    await button('tab',1).click();
    assert.equal(await content.evaluate(e=>e.scrollTop),0);
    assert(await fitsWindow(),'settings tab change');
   }
   await resize(1200,800);
   assert(await fitsWindow(),view+' wide window');
   await open(view,{resized:true,updateState:release,mouseState:config});
   assert(await fitsWindow(),view+' reopen');
  }
  await open('panel');
  assert.equal(await p.locator('.resize-grips').count(),0);
  console.log('Resize handles, small and wide windows, tab changes and device list scrolling passed.');
  assert.deepEqual(errors,[]);assert(!await posted('fatal'));
  console.log(count,'theme layouts, 80 tab layouts, draft, save, drag, rename, details, offline, shortcuts and empty/long lists passed.');
 } finally {await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
