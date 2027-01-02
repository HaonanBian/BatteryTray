// Drafts stay in this window. Battery polls and palette changes never re-create the form.
function mouseFields(m){
 const current=m.active>=0?m.active+1:null;
 const field=(name,value,attr)=>'<input type="number" inputmode="numeric" min="'+m.minDpi+
  '" max="'+m.maxDpi+'" step="'+(m.stagedDpi?50:1)+'" required aria-label="'+name+
  '" '+attr+' value="'+value+'">';
 const options=(values,selected,suffix='')=>values.map(v=>'<option value="'+escapeText(v)+'"'+
  (v===selected?' selected':'')+'>'+escapeText(v)+suffix+'</option>').join('');
 const rate=m.rate?'<select data-rate aria-label="回报率">'+
  options([...new Set([...m.rates,m.rate])],m.rate,' Hz')+'</select>':'未读取';
 const dpi=m.stagedDpi?'<strong data-current>'+(m.dpi||'未读取')+'</strong>':
  (m.dpi?field('当前 DPI',m.dpi,'data-dpi'):'未读取');
 const top=block(row('当前 DPI',dpi,m.stagedDpi?(current?'第 '+current+' 挡':'当前挡位未读取'):'')+
  row(m.kerisBle?'蓝牙回报率':'回报率',rate,m.kerisBle?'按设备配置推算，待实测':''));
 const stages=m.stages.map((v,i)=>{
  const title='第 '+(i+1)+' 挡';
  const selected=i===m.active;
  const active=m.stagedDpi?(selected?svg('check',14):''):
   '<input type="radio" name="active" value="'+i+'" aria-label="'+title+'作为起始挡位"'+
   (selected?' checked':'')+'>';
  return '<div class="dpi-stage'+(selected?' selected':'')+'"><label>'+active+title+'</label>'+
   field(title+' DPI',v,'data-stage="'+i+'"')+'</div>';
 }).join('');
 const resetStages=m.editable&&m.defaultStages?.length===m.stages.length?
  button('mouseAction','resetStages','重置','text-action'):'';
 const stageHint=m.stagedDpi?'':'<span class="sub">选择起始挡位</span>';
 const stageBlock=stages?heading('DPI 挡位',block('<div class="dpi-stages">'+stages+'</div>'),
  stageHint+resetStages):'';
 const mappings=m.buttons.map(b=>{
  if(m.kerisBle&&b.id===0x01f0)return row(escapeText(b.name),escapeText(b.label),'保留主键');
  const labels=m.options.includes(b.label)?m.options:[b.label,...m.options];
  return row(escapeText(b.name),'<select data-mapping aria-label="'+escapeText(b.name)+'">'+options(labels,b.label)+'</select>');
 }).join('');
 const reset=m.editable&&m.buttons.length&&!m.kerisBle?button('mouseConfirm','resetButtons','恢复默认按键','text-action'):'';
 const keys=heading('按键映射',block(mappings||'<div class="row sub">未读取到按键映射</div>'),reset);
 return '<fieldset '+(m.editable?'':'disabled')+'>'+top+stageBlock+keys+'</fieldset>';
}

function mouseWindow(m){
 const ready=m.phase==='ready'||m.phase==='writing';
 const writing=m.phase==='writing';
 const title='<div class="bar-heading"><h2>鼠标设置</h2>'+
  (ready&&!writing?button('mouseAction','retry',svg('reload',14)+'重新读取','text-action'):'')+'</div>';
 const heading='<div class="mouse-device">'+svg('mouse',20)+'<strong>'+escapeText(m.name)+
  '</strong><span>'+escapeText(m.connection)+'</span></div>';
 const close=button('hide',0,'关闭','bt-action');
 const primary='bt-action main-action';
 let content='',actions=close;
 if(ready){
  const message=writing?'正在写入，请保持连接…':!m.complete?'未读取到完整配置，请重新读取。':
   m.readOnly?'只读试验版 · 不会写入鼠标':m.notice||'修改后点击「应用」写入鼠标';
  content='<div class="mouse-notice" role="status">'+escapeText(message)+'</div>'+mouseFields(m);
  if(m.editable)actions=(m.kerisBle?'':button('mouseConfirm','factory','恢复出厂设置','text-action'))+
   close+button('mouseAction','apply','应用',primary);
  if(!m.complete)actions+=button('mouseAction','retry','重试',primary);
 }else{
  const failed=m.phase==='failed';
  const icon=failed?(m.bluetooth?'mouse':'alert'):'reload';
  const summary=m.offline?'鼠标已断开':failed?(m.bluetooth?'蓝牙连接仅支持读取电量':'未读到板载设置'):'正在读取板载设置…';
  const reason=m.bluetooth?'请改用 USB 数据线或 2.4 GHz 接收器，刷新设备列表后重新打开鼠标设置。':m.reason;
  content='<div class="block"><div class="update-summary" role="status">'+
   '<span class="update-icon '+icon+'">'+svg(icon,22)+'</span><div><strong>'+summary+'</strong>'+
   (failed?'<div class="update-detail">'+escapeText(reason)+'</div>':'')+'</div></div></div>';
  if(failed)actions+=(m.offline||m.bluetooth)?button('mouseRefresh',0,'刷新设备列表',primary):
   button('mouseAction','retry','重试',primary);
 }
 return '<main class="device-home sheet mouse-window" aria-label="鼠标设置">'+titleBar('关闭鼠标设置')+
  title+'<div class="roster">'+heading+content+'</div><footer class="bt-actions">'+actions+
  '</footer><dialog aria-labelledby="confirm-heading"></dialog></main>';
}

function mouseConfirm(action){
 const factory=action==='factory';
 const dialog=workspace.querySelector('dialog');
 const title=factory?'恢复出厂设置':'恢复默认按键';
 const detail=factory?'DPI、回报率、所有挡位和按键映射都将恢复默认值。':'所有按键映射都将恢复默认值。';
 dialog.innerHTML='<h3 id="confirm-heading">'+title+'？</h3><p>'+escapeText(snapshot.mouseState.name)+
  '</p><p>'+detail+'此操作无法撤销。</p><footer class="bt-actions">'+
  button('mouseCancel',0,'取消','bt-action')+button('mouseAction',action,'确认恢复','bt-action main-action')+'</footer>';
 dialog.showModal();
}

function mouseAction(action){
 const m=snapshot.mouseState;
 if(action==='resetStages'){
  const fields=workspace.querySelectorAll('[data-stage]');
  if(!m.editable||!fields.length||fields.length!==m.defaultStages?.length)return;
  fields.forEach((field,i)=>{field.value=m.defaultStages[i]});
  const current=workspace.querySelector('[data-current]');
  if(current&&m.active>=0)current.textContent=m.defaultStages[m.active];
  workspace.querySelector('.mouse-notice').textContent='已填入默认挡位，点击「应用」写入鼠标';
  return;
 }
 const detail={action,openId:m.openId};
 if(action==='apply'){
  const get=q=>workspace.querySelector(q);
  const all=q=>[...workspace.querySelectorAll(q)];
  for(const field of all('input[type=number]'))if(!field.reportValidity())return;
  const stages=all('[data-stage]').map(e=>e.valueAsNumber);
  const active=Number(get('[name=active]:checked')?.value??m.active);
  if(!m.stagedDpi&&active<0&&stages.some((n,i)=>n!==m.stages[i])){
   get('[role=status]').textContent='请选择起始挡位。';
   return;
  }
  const edits=all('[data-mapping]').map(e=>e.value);
  Object.assign(detail,{rate:Number(get('[data-rate]').value),active,stages,
    dpi:m.stagedDpi?stages[active]??null:get('[data-dpi]').valueAsNumber,
    buttons:m.buttons.map(b=>m.kerisBle&&b.id===0x01f0?b.label:edits.shift())});
 }else if(action!=='retry'){
  const dialog=workspace.querySelector('dialog[open]');
  if(!dialog)return;
  dialog.close();
  detail.confirmed=true;
 }
 send('mouseAction',detail);
}

workspace.addEventListener('input',event=>{
 if(view!=='mouse')return;
 const input=event.target;
 if(input.hasAttribute('data-stage')&&Number(input.dataset.stage)===snapshot.mouseState.active){
  const current=workspace.querySelector('[data-current]');
  if(current)current.textContent=input.value||'—';
 }
 if(input.name==='active'){
  for(const row of workspace.querySelectorAll('.dpi-stage'))row.classList.toggle('selected',row.contains(input));
 }
});
