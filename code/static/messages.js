// Employee IDs and recipient lists always belong to a published batch.
const mailTemplates = [
 ['核对提醒','请核对个人信誉分扣罚记录','本期信誉分考核数据已更新。请在「我的信誉分」查看扣罚记录和对应依据。如有异议，请在该笔记录下提交说明。'],
 ['补充说明','请补充扣罚异议说明','请核实涉及的账期、扣罚事项及责任归属。如需补充材料，请联系稽核管理员，并注明扣罚记录号。'],
 ['结果查询','请查看信誉分复核结果','请登录「我的信誉分」，查看相关扣罚记录的复核意见和当月得分。若仍有疑问，请联系稽核管理员。'],
 ['自行填写','','']
]

function mailBody(title,content){
 return `<article class="mailBody"><h3>${esc(title)}</h3><p>${esc(content)}</p></article>`
}

async function loadInbox(){
 const panel=$('inbox')
 if(!panel)return
 const data=await api('inbox')
 if(panel!==$('inbox') || state.active!==data.batch)return
 const bell=document.querySelector('.inboxBadge')
 if(bell)bell.dataset.count=String(data.messages.length)
 panel.innerHTML=`<div class="row"><h2>站内通知</h2>${tag(data.messages.length+' 条',data.messages.length?'':'gray')}
 <div class="space"></div><small>批次 #${data.batch}　·　${esc(data.person)}</small></div>`+
 (data.messages.length?'<div class="mailHistory">'+data.messages.map((m,i)=>`
 <details ${i===0?'open':''}><summary><b>${esc(m.title)}</b><small>稽核管理员　·　${esc(m.time)}</small></summary>
 <p>${esc(m.content)}</p></details>`).join('')+'</div>':'<small>当前批次暂无站内通知</small>')
}

// The same list is used for choosing, reviewing and checking delivered recipients.
function mailDirectory(panel,people,{selection,onSelect,issue}={}){
 panel.innerHTML=`<input type="search" aria-label="搜索收件人" placeholder="搜索员工编号、部门、岗位或 #扣罚记录号">
 <div class="mailList"></div><small class="mailCount"></small>`
 const search=panel.querySelector('input')
 const list=panel.querySelector('.mailList')
 const render=()=>{
  const query=search.value.trim().toLowerCase()
  const filtered=people.filter(p=>query.startsWith('#')?p.records.includes(Number(query.slice(1))):
   [p.id,p.dept,p.team,p.demo?'员工·高效经理 演示账号':''].join(' ').toLowerCase().includes(query))
  list.innerHTML=filtered.map(p=>{
   const text=`<span><b>${esc(p.id)}</b>　${esc(p.dept)} · ${esc(p.team||'岗位未登记')}${p.demo?'　'+tag('员工演示账号'):''}</span>`
   if(selection)return `<label><input type="checkbox" value="${esc(p.id)}" ${selection.has(p.id)?'checked':''}>${text}</label>`
   return `<div>${text}${issue?'<button type="button" class="link" value="'+esc(p.id)+'">获取收件登录码</button>':''}</div>`
  }).join('')||'<div class="muted">没有匹配的员工</div>'
  panel.querySelector('.mailCount').textContent='显示 '+num(filtered.length)+' / '+num(people.length)+' 人'
 }
 search.oninput=render
 if(selection)list.onchange=e=>{
  const box=e.target
  if(box.checked)selection.add(box.value)
  else selection.delete(box.value)
  onSelect()
 }
 if(issue)list.onclick=async e=>{
  const b=e.target.closest('button')
  if(!b)return
  b.disabled=true
  try{await issue(b.value)}catch(err){fail(err)}finally{b.disabled=false}
 }
 render()
}

async function composeMail(){
 const {batch:bid,people}=await batch('recipients')
 if(!people.length)return modal('发送站内通知','<p>本批次暂无有效收件人。待核项核实前不计入收件范围。</p>')
 const chosen=new Set()
 const request_id=crypto.randomUUID()
 modal('发送站内通知',`<div id="composeMail">
 <div class="mailScope">生效批次 #${bid}　·　可收件 ${num(people.length)} 人，已排除待核项并按员工去重</div>
 <div id="mailEdit">
 <div class="mailTools"><label for="mailTemplate">通知模板</label>
 <select id="mailTemplate">${mailTemplates.map(([name],i)=>`<option value="${i}">${name}</option>`).join('')}</select>
 <small>选用后可直接修改</small></div>
 <label for="mailTitle">通知标题</label><input id="mailTitle" maxlength="80" placeholder="请输入通知标题，最多 80 字">
 <label for="mailText">通知内容</label><textarea id="mailText" rows="4" maxlength="2000" placeholder="请输入通知内容，最多 2,000 字"></textarea>
 <div class="mailTools"><label for="mailScope">收件范围</label>
 <select id="mailScope"><option value="selected">指定员工</option><option value="all">本批次涉及员工</option></select>
 <b id="mailTotal" class="blue" aria-live="polite"></b></div>
 <div id="mailChoices" class="mailDirectory"></div>
 <div class="actions"><small>仅站内投递，不发邮件或短信</small><div class="space"></div>${btn('取消','close')}
 <button type="button" class="primary" id="mailPreview">预览通知</button></div></div>
 <div id="mailCheck" hidden></div></div>`)
 const applyTemplate=()=>{
  const [,title,content]=mailTemplates[$('mailTemplate').value]
  $('mailTitle').value=title
  $('mailText').value=content
 }
 $('mailTemplate').onchange=applyTemplate
 applyTemplate()
 const total=()=>{
  const all=$('mailScope').value==='all'
  $('mailTotal').textContent='将发送给 '+num(all?people.length:chosen.size)+' 人'
 }
 const chooseScope=()=>{
  const all=$('mailScope').value==='all'
  mailDirectory($('mailChoices'),people,all?{}:{selection:chosen,onSelect:total})
  total()
 }
 $('mailScope').onchange=chooseScope
 chooseScope()
 $('mailPreview').onclick=()=>{
  const scope=$('mailScope').value
  const targets=people.filter(p=>scope==='all'||chosen.has(p.id))
  const title=$('mailTitle').value.trim(),content=$('mailText').value.trim()
  if(!title||!content)return fail(Error('请填写通知标题和内容。'))
  if(!targets.length)return fail(Error('请至少选择一名收件人。'))
  $('modalError').textContent=''
  $('mailEdit').hidden=true
  $('dialogTitle').textContent='确认站内通知'
  const check=$('mailCheck')
  check.hidden=false
  check.innerHTML=mailBody(title,content)+`
   <div class="mailTools"><b>${scope==='all'?'本批次涉及员工':'指定员工'}　·　实际收件 ${num(targets.length)} 人</b></div>
   <div id="mailTargets" class="mailDirectory"></div>
   <div class="actions"><small>当前仅预览，确认后投递到个人收件箱</small><div class="space"></div>
   <button id="mailBack">返回编辑</button><button class="primary" id="mailSend">确认发送</button></div>`
  mailDirectory($('mailTargets'),targets)
  $('modal').scrollTop=0
  $('mailBack').onclick=()=>{
   check.hidden=true
   $('mailEdit').hidden=false
   $('dialogTitle').textContent='发送站内通知'
   $('modalError').textContent=''
   $('modal').scrollTop=0
  }
  $('mailSend').onclick=async()=>{
   const dialog=$('modal')
   const controls=dialog.querySelectorAll('button')
   controls.forEach(b=>b.disabled=true)
   dialog.oncancel=e=>e.preventDefault()
   $('modalError').textContent=''
   let receipt
   try{
    receipt=await api('b/'+bid+'/notifications',{request_id,title,content,scope,people:scope==='all'?[]:[...chosen]})
   }catch(error){fail(error);return}
   finally{dialog.oncancel=null;controls.forEach(b=>b.disabled=false)}
   updates?.postMessage('mail')
   if(tab==='logs')loadEvents().catch(fail)
   modal('站内通知已发送',`<div class="note ok">已投递到批次 #${receipt.batch} 的 ${num(receipt.count)} 个员工收件箱。</div>
    <p class="muted mt">发送时间　${esc(receipt.time)}<br>可在「业务交互日志」查看收件明细及本机登录方式。</p>
    <div class="actions">${btn('收件明细','sentMail','',receipt.id)}${btn('完成','close','primary')}</div>`)
  }
 }
}

async function showSentMail(id){
 const mail=await api('notifications/'+id)
 modal('收件明细',`<div class="mailScope">批次 #${mail.batch}　·　${mail.scope==='all'?'本批次涉及员工':'指定员工'}　·　已投递 ${num(mail.people.length)} 人</div>
 <small>发送时间　${esc(mail.time)}</small>${mailBody(mail.title,mail.content)}
 <p class="muted mt mb">本机演示可为收件人生成一次性登录码，仅可查看对应批次的个人收件箱。</p>
 <div id="mailAccess" hidden class="note mb"></div><div class="mailDirectory" id="mailDelivered"></div>`)
 const result=$('mailAccess')
 mailDirectory($('mailDelivered'),mail.people,{issue:async person=>{
  const data=await api('notifications/'+id+'/access',{person})
  result.hidden=false
  result.innerHTML=`账号　<b>${esc(data.username)}</b>　　一次性登录码　<b>${esc(data.code)}</b>
   <p>在登录页分别填入账号和密码。10 分钟内有效，使用或重新生成后失效。</p>`
  result.scrollIntoView({block:'nearest'})
 }})
}
