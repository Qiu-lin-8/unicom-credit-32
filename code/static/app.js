const $ = id => document.getElementById(id)
const esc = value => String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const num = n => Number(n||0).toLocaleString('zh-CN',{maximumFractionDigits:5})
const month = p => p.slice(0,4)+' 年 '+Number(p.slice(4))+' 月'
const tag = (v,c='')=>'<span class="tag '+c+'">'+esc(v)+'</span>'
const btn = (v,act,c='',id='')=>'<button type="button" class="'+c+'" data-act="'+act+'" data-id="'+id+'">'+esc(v)+'</button>'
const metric=(name,v,unit,sub,color='')=>`<div class="metric"><div class="muted">${name}</div><strong class="${color}">${num(v)}<small>${unit}</small></strong><small>${sub}</small></div>`
const table=(labels,rows)=>`<div class="scroll"><table><thead><tr>${labels.map(s=>'<th>'+s+'</th>').join('')}</tr></thead><tbody>${rows.map(cells=>'<tr>'+cells.map((s,i)=>'<td class="'+(i===cells.length-1?'wrapcell':'')+'">'+s+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`
let state, view, tab='map', period=sessionStorage.period||'202607', timer
let startMonth=sessionStorage.startMonth, endMonth=sessionStorage.endMonth
const allMonths=()=>role==='employee'&&!startMonth&&sessionStorage.deductionMode!=='single'
const periodQuery=()=>allMonths()?'all=1':startMonth?'from='+startMonth+'&to='+endMonth:'period='+period
const spanLabel=(first,last)=>month(first)+(first!==last?' 至 '+month(last):'')
const periodLabel=()=>allMonths()?'全部月份 · '+spanLabel(state.months[0],state.months.at(-1)):startMonth?spanLabel(startMonth,endMonth):month(period)
function setRange(start,end){
  startMonth=start
  endMonth=end
  if(start){
    sessionStorage.startMonth=start
    sessionStorage.endMonth=end
  }else{
    sessionStorage.removeItem('startMonth')
    sessionStorage.removeItem('endMonth')
  }
}
let role, token
let questionContext, activeCategory, refreshVersion=0
const updates=window.BroadcastChannel ? new BroadcastChannel('credit32-updates') : null
if(updates)updates.onmessage=({data})=>{
 if(!state)return
 if(data==='mail'){
  if(role==='employee')loadInbox().catch(fail)
  if(role==='admin' && tab==='logs')loadEvents().catch(fail)
  return
 }
 if(data==='activity'||data==='review'){
  if(data==='review' && role==='employee' && !state.mailbox && !$('modal').open && !$('question')?.value)refresh().catch(fail)
  if(role==='admin' && tab==='logs')loadEvents().catch(fail)
  else if(role==='admin' && tab!=='notices' && !$('modal').open)refresh().catch(fail)
  return
 }
 if(data==='batch')syncBatch()
}
let checkingBatch=false, waitingBatch=false
async function syncBatch(){
 if(!state || state.mailbox || checkingBatch)return
 checkingBatch=true
 try{
  const {active}=await api('active')
  if(!state || active===state.active)return
  const dialog=$('modal')
  if(dialog.open && $('dialogTitle')?.textContent==='当月得分低于 60 分')dialog.close()
  if(dialog.open){
   waitingBatch=true
   $('modalError').textContent='考核数据已更新，旧批次不能再提交。关闭窗口后将刷新。'
   return
  }
  await refresh(true)
 }catch(e){fail(e)}finally{checkingBatch=false}
}
$('modal').addEventListener('close',()=>{
 if(waitingBatch){waitingBatch=false;syncBatch()}
})
document.addEventListener('visibilitychange',()=>{if(!document.hidden)syncBatch()})
setInterval(()=>{if(!document.hidden)syncBatch()},10000)
const api=async(path,body,binary=false)=>{
  const headers={'X-Demo-Session':token||''}
  const options={headers}
  if(body!==undefined){
    options.method='POST'
    if(body instanceof FormData)options.body=body
    else {headers['Content-Type']='application/json';options.body=JSON.stringify(body)}
  }
  const res=await fetch('./api/'+path,options)
  if(res.status===401 && path!=='login'){
    returnToLogin()
    throw Error('登录已失效，请重新登录。')
  }
  if(binary && res.ok)return res.blob()
  const data=await res.json()
  if(!res.ok)throw Error((data.error||'请求失败')+(data.advice?' '+data.advice.text:''))
  if(options.method==='POST' && /\/(submit|resolve|notice|notices\/shared\/\d+(\/withdraw)?)$/.test(path))updates?.postMessage(path.endsWith('/resolve')?'review':'activity')
  return data
}
const batch=(path,body)=>api('b/'+state.active+'/'+path,body)
const rec=(id,suffix='',body)=>batch('records/'+id+suffix,body)
function toast(text){
  clearTimeout(timer)
  $('toast').textContent=text;$('toast').hidden=false
  timer=setTimeout(()=>$('toast').hidden=true,4000)
}
function modal(title,html){
  $('modal').innerHTML=`<div class="row mb"><h2 id="dialogTitle">${title}</h2><div class="space"></div>${btn('×','close','close')}</div>${html}<p class="orange mt" id="modalError"></p>`
  $('modal').showModal();$('modal').scrollTop=0
}
const choices=[...document.querySelectorAll('.demoList button')]
function clearSession(){
  setRange()
  for(const key of ['token','role','period','deductionMode'])sessionStorage.removeItem(key)
  token=role=state=view=questionContext=activeCategory=undefined
}
function returnToLogin(){
  clearSession()
  $('modal').close()
  $('main').replaceChildren()
  $('accountBar').hidden=true
  location.replace(location.pathname)
}
for(const b of choices)b.onclick=()=>{
  $('username').value=b.dataset.user
  $('password').value=b.dataset.demo
  $('loginError').textContent=''
  for(const item of choices)item.setAttribute('aria-pressed',item===b?'true':'false')
  $('enter').focus()
}
$('loginForm').oninput=()=>{
  for(const item of choices)item.setAttribute('aria-pressed','false')
  $('loginError').textContent=''
}
$('loginForm').onsubmit=async e=>{
  e.preventDefault()
  if(token || $('enter').disabled)return
  $('enter').disabled=true
  try{
    const login=await api('login',{username:$('username').value.trim(),password:$('password').value})
    token=sessionStorage.token=login.token
    period='202607'
    await refresh(true)
    $('loginForm').reset()
  }catch(error){
    if(!state)clearSession()
    $('loginError').textContent=error.message
    if(state)fail(error)
  }finally{$('enter').disabled=false}
}
$('logout').onclick=async()=>{
  $('logout').disabled=true
  try{await api('logout',{})}
  finally{returnToLogin()}
}
async function refresh(alertLow=false){
  const version=++refreshVersion
  questionContext=undefined
  $('main').innerHTML='<div class="empty">正在读取本机数据…</div>'
  const nextState=await api('state')
  if(version!==refreshVersion || !token)return
  state=nextState
  role=state.role
  $('accountName').textContent=state.mailbox?'员工 · '+state.mailbox:choices.find(b=>b.dataset.user===role).textContent
  $('loginPage').hidden=true
  $('accountBar').hidden=false
  $('main').hidden=false
  if(role==='admin'){admin();return}
  if(state.mailbox){
    $('main').innerHTML=heading('我的站内通知','批次 #'+state.active+'　/　'+esc(state.mailbox)+'　·　仅限收件',btn('刷新','refresh'))+'<section id="inbox" class="card">正在读取站内通知…</section>'
    return loadInbox()
  }
  if(!state.active){
    $('main').innerHTML='<div class="empty card">暂无生效的考核数据，请等待管理员导入。</div>';return
  }
  if(role==='manager')return manager()
  if(state.missing){
    $('main').innerHTML=heading('我的信誉分','批次 #'+state.active,btn('刷新','refresh'))+
     '<div class="card empty">本批次暂无本人的有效扣罚记录。</div>'
    return
  }
  if(!state.months.includes(period)){period=state.months[0];activeCategory=undefined}
  sessionStorage.period=period
  if(startMonth && (role!=='employee'||!state.months.includes(startMonth)||!state.months.includes(endMonth)||startMonth>endMonth)){
    setRange()
    activeCategory=undefined
    sessionStorage.removeItem('deductionMode')
    toast('原区间已不可用，已回到全部月份。')
  }
  const overview=await batch('overview?'+periodQuery()+(role==='employee'?'&summary=1':'')+((allMonths()||startMonth)?'&scorePeriod='+period:''))
  if(version!==refreshVersion || !token)return
  view=overview
  employee()
  if(alertLow && view.low)modal('当月得分低于 60 分',`<p class="notice">7 月模拟得分为 <b>${view.score} 分</b>，请核对扣罚依据。如有异议，可在对应记录中提交说明。</p><div class="actions">${btn('查看扣罚记录','close','primary')}</div>`)
}
const heading=(title,sub,buttons)=>`<div class="row heading"><div><h1>${title}</h1><p class="muted">${sub}</p></div><div class="space"></div><div class="actions">${buttons}</div></div>`
const picker=()=>`<select aria-label="账期" id="period">${state.months.map(p=>`<option value="${p}" ${p===period?'selected':''}>${month(p)}</option>`).join('')}</select>${btn('刷新','refresh')}`
function deductionFilter(){
 const options=(selected,first)=>state.months.map(p=>
  `<option value="${p}" ${p===selected?'selected':''} ${(first?p>endMonth:p<startMonth)?'disabled':''}>${month(p)}</option>`).join('')
 return `<div class="deductionFilter row mb">
  <div class="periodSwitch" role="group" aria-label="扣罚账期">
   <button data-act="allMonths" aria-pressed="${allMonths()}">全部月份</button>
   <button data-act="singleMonth" aria-pressed="${!allMonths()&&!startMonth}">单月</button>
   <button data-act="monthRange" aria-pressed="${!!startMonth}">自选区间</button>
  </div>
  ${allMonths()?'<span class="muted">'+spanLabel(view.startPeriod,view.endPeriod)+' · 共 '+state.months.length+' 个账期</span>':startMonth?`<div class="monthBounds">
   <select id="fromMonth" aria-label="起始月份">${options(startMonth,true)}</select> 至
   <select id="toMonth" aria-label="结束月份">${options(endMonth,false)}</select></div>`:
   '<select aria-label="扣罚月份" id="singlePeriod">'+options(period,false)+'</select>'}
  <div class="space"></div><small>${startMonth?'含起止月份 · ':''}点击类别查看明细及依据</small></div>`
}
function admin(){
 const p=state.preview, q=state.queue||[], n=q.filter(a=>!a.published).length
 const imports=btn('载入本机四表','sample')+btn('上传表格','upload','primary')
 if(!p){
  $('main').innerHTML=heading('数据导入与核对','从扣罚汇总开始，可同时导入排名和明细。','')+`
    <div class="card"><div class="drop" id="drop">
    <svg width="54" height="54" viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M7 32v7a2 2 0 0 0 2 2h30a2 2 0 0 0 2-2v-7M24 33V6m-11 11L24 6l11 11"/></svg>
    <h2>将考核表格拖到这里</h2><p class="muted">支持 1 至 4 份 .xlsx，每类一份，合计不超过 20 MB</p><div class="actions">${imports}</div></div>
    <div class="grid four mt">${['扣罚汇总','历史排名','社会渠道明细','自有人员明细'].map((v,i)=>'<div class="note">0'+(i+1)+'　'+v+'</div>').join('')}</div>
    <small>原表在本机解析，成功导入后立即生效。待核记录仅保留汇总。</small></div>`
  return
 }
 const m=p.deductions
 const tabs=[['map','字段映射 · '+p.reports.length],['pending','待核记录 · '+p.pending.length],['queue','申诉复核 · '+n],['logs','业务交互日志']]
 if(state.active)tabs.splice(2,0,['notices','扣罚原件'])
 let body=''
 if(tab==='notices')body=`<div class="row mb">
   <select id="noticeMode" aria-label="查看方式"><option value="groups">按文件名汇总</option><option value="records">按扣罚记录查看</option></select>
   <input id="noticeSearch" type="search" placeholder="搜索文件名，或输入 #记录号" aria-label="搜索扣罚原件">
   <div class="space"></div>
   <input hidden multiple type="file" id="sharedFiles" accept=".pdf,.jpg,.jpeg,.png,.doc,.docx,.xls,.xlsx,.ofd">
   <button id="pickShared" class="primary" disabled>批量上传通用版</button></div>
   <div class="row mb"><span id="noticeCount" class="muted"></span><div class="space"></div>
   <div id="noticePages" hidden><button id="noticePrev">上一页</button> <small id="noticePage"></small> <button id="noticeNext">下一页</button></div></div>
   <div id="noticeRows" class="muted">正在读取扣罚记录…</div>`
 if(tab==='map')body=`${p.change?`<div class="mb"><b>${esc(p.change)}</b><br><small>本批次已对账　社会渠道 ${num(p.metrics.社会渠道违规)} 组，自有人员 ${num(p.metrics.自有人员违规)} 组　·　待核 ${p.pending.length} 组</small></div>`:''}
 <details class="mb files"><summary>查看本批次文件名</summary>${p.names.map(esc).join('<br>')}</details>`+
 table(['表类型','工作表','表头位置','关键字段映射'],p.reports.map(r=>[tag(r.kind),esc(r.name)+(r.filename?'<br><small>'+esc(r.filename)+' · '+r.periods.map(month).join('、')+'</small>':''),'第 '+r.row+' 行 · '+r.columns+' 列',r.maps.map(esc).join('　')]))
 if(tab==='pending')body='<p class="notice mb">待核项仅供稽核管理员核对。原表总分含这些记录，个人扣罚、部门汇总和通知名单暂不计入。请核实原表后上传更正数据。</p>'+table(['账期 / 汇总行','部门','违规事项','汇总户数','扣分','待核原因','操作'],p.pending.map(r=>[month(r.period)+' / '+r.row,esc(r.dept),esc(r.item),r.units,num(r.points),esc(r.reason),btn('核对依据','detail','link',r.id)]))
 if(tab==='queue')body=q.length?'<p class="muted mb">当前生效批次 #'+state.active+'　·　'+n+' 笔待复核</p>'+table(['扣罚记录','申请范围','提交时间','状态','操作'],q.map(a=>[
   '#'+a.rid,a.caseId?esc(a.caseId)+'<br>'+a.count+' 条明细 · '+linePoints(a.amount):'整笔',a.submitted,
   a.published?tag('已发布','green'):tag(a.amount===null?'分值待核':'待复核','orange'),
   btn(a.published?'查看结果':'进入复核',a.caseId?'lineReview':'detail','link',a.caseId?a.rid+'_'+a.caseId:a.rid)])):'<div class="empty">当前生效批次暂无申诉。</div>'
 if(tab==='logs')body='<div class="note mb">记录功能启用后成功提交的业务操作，按最新时间排列。站内通知可查看实际收件名单，预览不记为发送。</div><div id="eventRows">正在读取业务记录…</div>'
 $('main').innerHTML=heading('考核数据管理',`批次 #${p.id}　${tag('当前生效','green')}　${state.published}　·　导入成功后立即生效`,btn('刷新','refresh')+imports)+`
 <div class="grid four">
 ${metric('扣罚汇总 · 总扣分',m.total,'分','原表全部账期　'+btn('查看差异 →','pending','link'),'blue')}
 ${metric('社会渠道扣分',m.social,'分','高质量发展管控（剔除后）')}
 ${metric('自有人员扣分',m.own,'分','高质量发展管控（剔除后）')}
 ${metric('稽核处罚扣分',m.audit,'分','依据见原表「扣罚文件名称」')}
 </div>
 <section class="card"><div class="row mb"><h2>${tab==='notices'?'生效批次 #'+state.active+' · 扣罚原件':tab==='queue'?'申诉处理':tab==='logs'?'业务交互日志':'批次核对'}</h2><div class="space"></div>${btn('发送通知','notify')}${btn('申诉复核（'+n+'）','queue','primary')}</div>
 <nav class="tabs">${tabs.map(([k,v])=>btn(v,k,k===tab?'active':'')).join('')}</nav>${body}</section>`
 if(tab==='notices')loadNotices().catch(fail)
 if(tab==='logs')loadEvents().catch(fail)
}
async function loadEvents(before){
 const panel=$('eventRows')
 const data=await api('events'+(before?'?before='+before:''))
 if(panel!==$('eventRows'))return
 const roles={admin:'稽核管理员',employee:'员工',manager:'部门负责人'}
 const rows=data.events.map(e=>[esc(e.time),esc(roles[e.role]||e.role),esc(e.event),
  '#'+e.batch+(e.rid?' / 扣罚 #'+e.rid:''),esc(e.detail||'—')+(e.event==='发送站内通知'?'　'+btn('收件明细','sentMail','link',e.id):'')])
 const html=rows.length?table(['时间（本机）','操作身份','业务事件','批次 / 记录','说明'],rows):'<div class="empty">暂无业务交互记录</div>'
 if(!before)panel.innerHTML=''
 panel.querySelector('[data-act="older"]')?.remove()
 panel.insertAdjacentHTML('beforeend',html+(data.more?btn('加载更早记录','older','link',data.events.at(-1).id):''))
}

async function loadNotices(){
 const search=$('noticeSearch')
 const {rows,groups}=await batch('notices')
 if(search!==$('noticeSearch'))return
 const mode=$('noticeMode')
 const files=$('sharedFiles')
 const groupById=new Map(groups.map(group=>[String(group.id),group]))
 function pick(group){
   files.multiple=!group
   files.value=''
   files.onchange=()=>{
     if(files.files.length)previewShared([...files.files],groups,group)
   }
   files.click()
 }
 $('pickShared').disabled=false
 $('pickShared').onclick=()=>pick()
 $('noticeRows').onclick=event=>{
   const button=event.target.closest('[data-group]')
   if(!button)return
   const group=groupById.get(button.dataset.group)
   if(button.dataset.period)withdrawShared(group,button.dataset.period)
   else pick(group)
 }
 const pageSize=50
 let page=0
 function render(){
   const query=search.value.replace(/\s/g,'').toLowerCase()
   if(mode.value==='groups' && !query.startsWith('#')){
     const matched=groups.filter(group=>(group.title+group.category).toLowerCase().includes(query))
     $('noticePages').hidden=true
     $('noticeCount').textContent=`${matched.length} 个文件名 · 全批次 ${rows.length} 笔，已关联 ${rows.filter(r=>r.uploaded).length} 笔。个人材料请按记录号补传。`
     $('noticeRows').scrollTop=0
     $('noticeRows').innerHTML=table(['类别','扣罚文件','账期及关联笔数','原件状态','操作'],matched.map(group=>{
       const periods=Object.entries(group.months)
       const counts=periods.map(([p,m])=>Number(p.slice(4))+' 月 · '+m.count+' 笔').join('<br>')
       const coverage=periods.map(([p,m])=>{
         if(m.revision)return tag('通用版','green')+` <button class="link" data-group="${group.id}" data-period="${p}">撤回</button>`
         return m.personal?tag('单笔 '+m.personal+' / '+m.count):tag('未上传','gray')
       }).join('<br>')
       return [esc(group.category),esc(group.title),counts,coverage,`<button class="link" data-group="${group.id}">上传通用版</button>`]
     }))
     return
   }
   const visible=rows.filter(r=>{
     if(query.startsWith('#'))return query==='#'+r.id
     return [r.id,r.title,r.category,r.item,r.dept,r.period].join(' ').replace(/\s/g,'').toLowerCase().includes(query)
   })
   $('noticeCount').textContent=`共 ${visible.length} 笔，已上传 ${visible.filter(r=>r.uploaded).length} 笔`
   const pages=Math.ceil(visible.length/pageSize)
   $('noticePages').hidden=pages<=1
   $('noticePrev').disabled=page===0
   $('noticeNext').disabled=page+1>=pages
   $('noticePage').textContent=pages ? (page+1)+' / '+pages : '无匹配记录'
   const pageRows=visible.slice(page*pageSize,(page+1)*pageSize)
   $('noticeRows').scrollTop=0
   $('noticeRows').innerHTML=table(['记录号','账期 / 部门','扣罚事项 / 文件名','原件状态','操作'],
     pageRows.map(r=>['#'+r.id,month(r.period)+' / '+esc(r.dept),
       esc(r.item)+'<br><small>'+esc(r.title||'原表未提供文件名')+'</small>',
       r.uploaded?tag(r.shared?'通用版':'单笔原件','green'):tag('未上传','gray'),btn(r.uploaded?'查看原件':'补传原件','detail','link',r.id)]))
 }
 mode.onchange=()=>{search.value='';page=0;render()}
 search.oninput=()=>{page=0;render()}
 $('noticePrev').onclick=()=>{page--;render()}
 $('noticeNext').onclick=()=>{page++;render()}
 render()
}
function withdrawShared(group,period){
 const revision=group.months[period].revision
 modal('撤回通用版',`<p>${esc(group.title)}</p>
   <p class="notice mt">${month(period)}关联的员工将无法继续查看此通用版。单笔原件仍可查看。</p>
   <div class="actions">${btn('取消','close')}<button id="withdrawFile" class="primary">确认撤回</button></div>`)
 $('withdrawFile').onclick=async event=>{
   const button=event.currentTarget
   button.disabled=true
   try{
     await batch('notices/shared/'+group.id+'/withdraw',{period,revision})
     $('modal').close()
     await loadNotices()
     toast('已撤回所选账期的通用版')
   }catch(error){fail(error)}
   finally{button.disabled=false}
 }
}

function previewShared(files,groups,preset){
 const normalized=name=>name.normalize('NFKC').replace(/\s+/g,'').toLowerCase()
 const options=groups.map(group=>`<option value="${group.id}">${esc(group.title)} · ${esc(group.category)}</option>`).join('')
 modal('核对通用版关联范围',`<p class="note">生效批次 #${state.active} · 同名跨月请勾选适用账期。已有的单笔原件优先展示。</p>
   <div id="sharedPlan"></div>
   <label><input type="checkbox" id="commonVerified"> 我已核对文件内容，确认所选版本适合全部关联员工查阅，已去除个人信息。</label>
   <div class="actions"><b id="sharedTotal"></b><div class="space"></div>${btn('取消','close')}
   <button class="primary" id="shareSubmit">确认关联</button></div>`)
 const panel=$('sharedPlan')
 const submit=$('shareSubmit')
 const confirm=$('commonVerified')
 const groupById=new Map(groups.map(group=>[String(group.id),group]))
 const entries=files.map(file=>{
   const stem=normalized(file.name.replace(/\.[^.]+$/,''))
   const candidates=groups.filter(group=>normalized(group.title)===stem)
   const matched=preset || (candidates.length===1 ? candidates[0] : null)
   const card=document.createElement('fieldset')
   card.innerHTML=`<strong>${esc(file.name)}</strong>
     <select aria-label="关联文件名"><option value="">未匹配，手动选择或跳过</option>${options}</select>
     <div class="periods"></div><div class="result"></div>`
   panel.append(card)
   const select=card.querySelector('select')
   function showMonths(){
     const group=groupById.get(select.value)
     const periods=group?Object.entries(group.months):[]
     card.querySelector('.periods').innerHTML=periods.map(([period,m])=>{
       const affected=m.count-m.personal
       const checked=periods.length===1 && !m.revision && affected>0
       return `<label><input type="checkbox" value="${period}" ${checked?'checked':''} ${affected?'':'disabled'}>
         ${month(period)} · ${affected} 笔${m.personal?'（另有 '+m.personal+' 笔保留单笔原件）':''}
         ${m.revision?tag('将替换已有通用版','orange'):''}</label>`
     }).join('')
   }
   select.value=matched?String(matched.id):''
   select.onchange=showMonths
   showMonths()
   return {file,card,select,done:false}
 })
 function plan(){
   const jobs=[]
   const used=new Set()
   let count=0,duplicate=false
   for(const entry of entries){
     const group=groupById.get(entry.select.value)
     if(entry.done || !group)continue
     const targets={}
     for(const box of entry.card.querySelectorAll('input:checked')){
       const key=group.id+'-'+box.value
       if(used.has(key))duplicate=true
       used.add(key)
       const scope=group.months[box.value]
       targets[box.value]=scope.revision
       count+=scope.count-scope.personal
     }
     if(Object.keys(targets).length)jobs.push({entry,group,targets})
   }
   $('sharedTotal').textContent=duplicate?'同一账期重复选中，请核对':`选中 ${jobs.length} 份，关联 ${count} 笔`
   submit.disabled=duplicate || !jobs.length || !confirm.checked
   return jobs
 }
 panel.onchange=()=>{confirm.checked=false;plan()}
 confirm.onchange=plan
 plan()
 submit.onclick=async()=>{
   const jobs=plan()
   if(submit.disabled)return
   const dialog=$('modal')
   const blockClose=event=>event.preventDefault()
   dialog.addEventListener('cancel',blockClose)
   dialog.querySelectorAll('button').forEach(button=>button.disabled=true)
   entries.forEach(entry=>entry.card.disabled=true)
   confirm.disabled=true
   let completed=0
   for(const {entry,group,targets} of jobs){
     const form=new FormData()
     form.append('verified','common')
     form.append('months',JSON.stringify(targets))
     form.append('notice',entry.file)
     const result=entry.card.querySelector('.result')
     result.textContent='上传中…'
     try{
       await batch('notices/shared/'+group.id,form)
       entry.done=true
       completed++
       result.innerHTML=tag('关联成功','green')
     }catch(error){
       result.textContent=error.message
       result.className='result orange'
     }
   }
   dialog.removeEventListener('cancel',blockClose)
   dialog.querySelectorAll('button').forEach(button=>button.disabled=false)
   entries.forEach(entry=>entry.card.disabled=entry.done)
   confirm.disabled=false
   confirm.checked=false
   plan()
   if(completed===jobs.length && entries.every(entry=>entry.done)){
     dialog.close()
     toast('已关联 '+completed+' 份通用版')
   }else{
     $('modalError').textContent='本次成功 '+completed+' 份。其余文件可继续核对，或关闭窗口跳过。'
   }
   await loadNotices().catch(fail)
 }
}
function qa(staff){
 const questions=staff?['我为什么被扣分？',view.has39?'为什么扣了我 3.9 分？':'扣分最多的是哪类？','查别人的扣分']:['本部门扣罚分布如何？','哪些场景最常见？','查询其他部门']
 return `<section class="card ai"><h2><span class="spark">✦</span>考核问答</h2><small>${staff?'仅查询本人所选账期的记录，可点击答复中的依据。':'仅查询本部门汇总，不提供个人明细。'}</small>
 <div class="chips">${questions.map((v,i)=>btn(v,'prompt','',i)).join('')}</div>
 <textarea id="question" maxlength="500" placeholder="输入你想了解的问题…" aria-label="问题"></textarea>
 <div class="row mt"><small>当前账期 · ${periodLabel()}</small><div class="space"></div>${btn('提问','ask','primary')}</div><div id="answer" aria-live="polite"></div></section>`
}
const linePoints=v=>v==null?'分值待核':num(v)+' 分'
const caseStatus=a=>a.published?(a.refund?'已撤销':'维持扣罚'):a.amount===null?'分值待核':'复核中'
function status(r){
 if(r.status==='待稽核核对')return tag('待稽核核对','orange')
 if(r.cases?.length){
  const active=r.cases.filter(a=>!a.published)
  if(active.length)return tag(active.some(a=>a.amount===null)?'明细分值待核':'明细复核中','orange')
  return tag(r.effective===0?'已撤销':r.effective<r.points?'部分已撤销':'明细已复核','green')
 }
 return !r.action?tag('待核对','gray'):!r.action.reason?tag('已确认','green'):tag(caseStatus(r.action),r.action.published?'green':'orange')
}
const canSelect=r=>!r.action&&r.lines.length>r.cases.reduce((n,a)=>n+a.items.length,0)
const categoryIcons={
 social:'<circle cx="9" cy="8" r="3.5"/><path d="M2 20v-1a6 6 0 0 1 6-6h2a6 6 0 0 1 6 6v1M16 5a3.5 3.5 0 0 1 0 6.5M18 14a6 6 0 0 1 4 5.5"/>',
 own:'<path d="M3 10l2-6h14l2 6M4 13v7h16v-7M3 10a3 3 0 0 0 6 0 3 3 0 0 0 6 0 3 3 0 0 0 6 0M9 10l1-6m5 6-1-6M10 20v-5h4v5"/>',
 audit:'<rect x="5" y="5" width="14" height="16" rx="2"/><rect x="9" y="3" width="6" height="4" rx="1" fill="white"/><path d="m8.5 14 2.5 2.5 5-5"/>'
}
function categoryCard(g){
 return `<button type="button" class="deductionCard" data-act="category" data-id="${g.key}" aria-expanded="false" aria-controls="categoryDetail">
  <span class="kindIcon"><svg viewBox="0 0 24 24" aria-hidden="true">${categoryIcons[g.key]}</svg></span>
  <span class="kindCaption"><span class="kindName">${esc(g.label)}</span>${g.reviewed?'<small>有复核结果</small>':''}</span>
  <strong>${num(g.points)} <small>分</small></strong>
  <svg class="kindArrow" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
 </button>`
}
function categoryRecord(r){
 const revoked=r.effective<r.points
 const results=(r.action?[r.action]:r.cases).filter(c=>c.published)
 return `<article class="deductionItem">
  <div class="row"><h3>${esc(r.item)}</h3>${status(r)}<div class="space"></div>
   ${revoked?'<small>原扣 '+num(r.points)+' 分</small>':''}
   <b class="${revoked?'green':'orange'}">扣 ${num(r.effective)} 分</b></div>
  <div class="row"><small>${month(r.period)}　·　#${r.id}　·　${r.units} 户　·　扣罚汇总 / ${esc(r.sheet)} / 第 ${r.row} 行</small>
   <div class="space"></div>${btn('查看依据','detail','link',r.id)}
   ${canSelect(r)?btn('按号码申请撤销','detail','',r.id):''}
   ${!r.action&&!r.cases.length?btn('提出异议','object','',r.id):''}</div>
  <p class="fileLabel">扣罚文件　${esc(r.file||'原表未提供文件名')}</p>
  ${r.category==='稽核处罚'?'<small>稽核处罚以通报为依据，原表未提供对应号码。</small>':numberEvidence(r)}
  ${results.map(c=>`<div class="note ok mt"><b>正式结果 · ${c.caseId?c.items.length+' 条明细 · ':''}${c.refund?'撤销 '+num(c.refund)+' 分扣罚':'维持原扣罚'}</b>　${esc(c.opinion)}
   ${c.caseId?btn('查看所选明细','lineReview','link',r.id+'_'+c.caseId):''}</div>`).join('')}
 </article>`
}
async function openCategory(key){
 const panel=$('categoryDetail')
 activeCategory=key
 for(const b of document.querySelectorAll('.deductionCard'))b.setAttribute('aria-expanded',String(b.dataset.id===key))
 panel.hidden=!key
 panel.replaceChildren()
 if(!key)return
 panel.textContent='正在读取本人扣罚明细…'
 try{
  const data=await batch('categories/'+key+'?'+periodQuery())
  if(panel!==$('categoryDetail') || key!==activeCategory || data.startPeriod!==view.startPeriod || data.endPeriod!==view.endPeriod)return
  panel.innerHTML=`<div class="row"><h2>${esc(data.label)}扣罚明细</h2><small>${periodLabel()}　·　${data.rows.length} 笔</small>
   <div class="space"></div>${data.rows.length?btn('明细导出','exportDetails','',key):''}${btn('收起','category','link')}</div>`+
   (data.rows.map(categoryRecord).join('')||'<div class="empty">该账期暂无此类扣罚记录</div>')
 }catch(error){
  if(panel===$('categoryDetail') && activeCategory===key)panel.textContent=error.message
 }
}
function employee(){
 const {score,profile:p,refund,low}=view
 const scoreText=score==null?'待接入':num(score)
 $('main').innerHTML=heading('我的信誉分',esc(p.dept)+'　/　'+esc(p.team)+'　 ·　 批次 #'+state.active,'<label for="period" class="muted">'+(allMonths()||startMonth?'得分月份':'账期')+'</label>'+picker())+`
 <section id="inbox" class="card mb">正在读取站内通知…</section>
 <div class="grid two">
 <section class="card hero"><div class="row"><b>${month(period)} · 当月得分</b>${score!=null?tag('模拟月分'):''}<div class="space"></div>${score==null?'':low?tag('低于 60 分','orange'):tag(refund&&view.initial<60?'提醒已解除':'未触发提醒')}</div>
 <div class="row mt"><strong class="value">${scoreText}</strong>${score==null?'':'分'}<div class="space"></div><div><small>当月有效扣分</small><h2>${num(view.monthlyTotal)} 分</h2></div></div>
 <small>${score==null?'真实月分来源待确认':refund?'初始 '+view.initial+' 分　＋　正式返还 '+num(refund)+' 分':'真实月分来源待确认，严格低于 60 分提醒'}</small></section>
 <section class="card"><div class="row"><h3>历史排名快照</h3>${tag('截至 2026 年 9 月','gray')}</div>
 <div class="snapshot"><div><small>累计得分</small><b class="value">${p.score??'—'}</b></div><div><small>队伍排名</small><b class="value">${p.rank??'—'}</b></div></div>
 <small>原表「是否低于底线分值」为 ${esc(p.baseline||'未标注')}，与当月提醒独立。</small></section></div>
 <section class="myDeductions" aria-label="本人扣罚总览">
 <div class="row mb totalsRow"><h2>扣罚总览</h2><span class="deductionTotal" aria-live="polite">${allMonths()?'累计有效扣分':(startMonth?'区间':'当月')+'有效扣分合计'} <b id="deductionTotal">${num(view.total)} 分</b></span><div class="space"></div>${btn(allMonths()?'导出全部月份':startMonth?'导出区间全部':'导出当月全部','exportDetails','','all')}</div>
 ${deductionFilter()}
 <div class="grid kinds">${view.groups.map(categoryCard).join('')}</div>
 <section id="categoryDetail" class="card mb" aria-live="polite" hidden></section>
 </section>
 <div class="employeeQA">${qa(true)}</div>`
 if(activeCategory)openCategory(activeCategory)
 loadInbox().catch(fail)
}
function bars(entries){
 const max=Math.max(1,...entries.map(e=>e[1]))
 return entries.map(([label,x,text])=>`<div class="row"><span>${esc(label)}</span><div class="space"></div><b>${text}</b></div><div class="track"><i style="width:${x/max*100}%"></i></div>`).join('')||'<p>暂无扣罚</p>'
}
function noticePanel(r,reviewingLines=false){
 const notice=r.notice
 const canOpen=notice && ['.pdf','.png','.jpg','.jpeg'].includes(notice.extension)
 const controls=notice?`<div class="row mt">
   ${tag(notice.shared?'已上传 · 通用版':'已上传','green')}<small>${esc(notice.extension.slice(1).toUpperCase())} · ${esc(notice.uploaded)}</small>
   ${canOpen?btn('打开原件','openNotice','primary',r.id):'<small>下载后用本机应用打开</small>'}
   ${btn('下载原件','downloadNotice','',r.id)}</div>`:tag('未上传','gray')
 const upload=role==='admin'&&!reviewingLines?`<details class="mt" ${notice?'':'open'}>
   <summary>${notice?.shared?'另传仅本笔可见的原件':notice?'替换本笔原件':'上传本笔原件'}</summary>
   <small>支持 PDF、图片（JPG / PNG）、Word、Excel、OFD，单份最大 19 MB。</small>
   <input id="noticeFile" type="file" accept=".pdf,.jpg,.jpeg,.png,.doc,.docx,.xls,.xlsx,.ofd">
   <label><input type="checkbox" id="verified"> 已核对第 ${r.row} 行，文件可供该员工查看，已遮盖其他人的个人信息。</label>
   <div class="actions">${btn(notice&&!notice.shared?'确认替换':'确认上传','saveNotice','primary',r.id)}</div>
 </details>`:''
 return `<section id="notice" class="note mt" data-revision="${notice?.shared?'':esc(notice?.revision)}">
   <b>扣罚文件</b><p>${esc(r.file||'原表未提供文件名')}</p>${controls}${upload}</section>`
}
async function saveNotice(id){
 const file=$('noticeFile').files[0]
 if(!file)throw Error('请选择扣罚依据文件。')
 if(!$('verified').checked)throw Error('请先确认文件和查阅范围。')
 const form=new FormData()
 form.append('verified','yes')
 form.append('revision',$('notice').dataset.revision)
 form.append('notice',file)
 await rec(id,'/notice',form)
 if($('noticeSearch'))await loadNotices()
 await detail(id)
}
async function exportDetails(key,button){
 const bid=state.active, query=periodQuery(), session=token
 const selectedPeriod=view.startPeriod===view.endPeriod?view.startPeriod:view.startPeriod+'-'+view.endPeriod
 const scope=key==='all'?'全部类别':view.groups.find(g=>g.key===key).label
 const original=button.textContent
 button.textContent='生成 Excel…'
 try{
   const blob=await api('b/'+bid+'/export/'+key+'.xlsx?'+query,undefined,true)
   if(token!==session||state?.active!==bid||periodQuery()!==query||!button.isConnected)return
   const link=document.createElement('a')
   link.href=URL.createObjectURL(blob)
   link.download='本人扣罚明细_'+selectedPeriod+'_'+scope+'_批次'+bid+'.xlsx'
   link.click()
   setTimeout(()=>URL.revokeObjectURL(link.href),60000)
 }finally{button.textContent=original}
}
async function readNotice(id,open){
 const viewer=open?window.open('about:blank','_blank'):null
 if(viewer)viewer.opener=null
 try{
   const blob=await api('b/'+state.active+'/records/'+id+'/notice',undefined,true)
   const url=URL.createObjectURL(blob)
   setTimeout(()=>URL.revokeObjectURL(url),60000)
   if(viewer && ['application/pdf','image/jpeg','image/png'].includes(blob.type)){
     viewer.location.replace(url)
     return
   }
   viewer?.close()
   const link=document.createElement('a')
   link.href=url
   link.download=$('notice').dataset.filename
   link.click()
 }catch(error){
   viewer?.close()
   throw error
 }
}
function numberEvidence(r){
 if(r.category==='稽核处罚')return ''
 if(r.status!=='已对账'){
   return '<p class="notice mt">'+esc(r.status)+'，暂无已核验的号码明细。</p>'
 }
 return `<div class="row mt"><h3>脱敏号码明细</h3>${tag(r.evidence.length+' 条 · 已对账','green')}
   ${r.phoneField?'<small>取自'+(r.category==='社会渠道违规'?'社会渠道':'自有人员')+'明细「'+esc(r.phoneField)+'」列</small>':''}</div>
   <div class="phones">${r.evidence.map(s=>'<span>'+esc(s)+'</span>').join('')}</div>`
}
function lineList(r, selected){
 const lines=selected?selected.items:r.lines
 if(!lines.length || r.action)return numberEvidence(r)+(!r.action&&r.evidence.length?'<p class="notice mt">本批次缺少可定位的原表明细行，只能整笔核对。</p>':'')
 const selectable=!selected&&role==='employee'&&canSelect(r)
 const cases=new Map(r.cases.flatMap(a=>a.items.map(v=>[v.id,a])))
 const origin=r.category==='社会渠道违规'?'社会渠道明细「信誉分值」':'汇总「扣分分值」与户数、总扣分交叉核对'
 return `<section class="lineScope mt">
  <div class="row"><h3>${selected?'本次申请明细':'脱敏号码明细'}</h3>${tag(lines.length+' 条 · 已对账','green')}
   ${selected?tag(caseStatus(selected),selected.published?'green':'orange'):''}</div>
  <small>号码取自「${esc(r.phoneField)}」列　·　分值依据为${origin}</small>
  ${selectable?`<p class="mt">可单选、多选或全选本笔号码。同尾号请核对来源行，提交后由稽核复核。</p>
   <div class="row lineSelectBar">
    <label><input type="checkbox" id="selectAllLines">全选可申请号码（${lines.length-cases.size} 条）</label>
    <div class="space"></div>${btn('清空选择','clearLines','link')}
   </div>`:''}
  <div class="phones lineChoices">${lines.map(v=>{
    const a=cases.get(v.id)
    return `<label class="${a?'handled':''}">
     ${selectable?'<input type="checkbox" name="lineId" value="'+esc(v.id)+'" data-points="'+(v.points??'')+'" '+(a?'disabled':'')+'>':''}
     <span>${esc(v.phone)}</span><small>表${v.sheetNo} 第${v.row}行${v.units!==1?' · '+v.units+' 户':''}</small><b>${linePoints(v.points)}</b>
     ${a&&!selected?'<small>'+caseStatus(a)+'</small>':''}</label>`
  }).join('')}</div>
  ${selected?'<p class="note mt">申请 '+esc(selected.caseId)+'　·　仅处理以上 '+lines.length+' 条　·　'+linePoints(selected.amount)+'</p>':''}
  ${selectable?'<div class="row mt"><b id="chosenTotal" aria-live="polite">已选 0 条</b></div>':''}
  </section>`
}
function updateSelection(selectAll){
 const available=[...document.querySelectorAll('#modal input[name=lineId]:enabled')]
 if(selectAll!==undefined)available.forEach(x=>x.checked=selectAll)
 const checks=available.filter(x=>x.checked)
 $('selectAllLines').checked=checks.length===available.length
 $('selectAllLines').indeterminate=checks.length>0&&checks.length<available.length
 const known=checks.every(x=>x.dataset.points!=='')
 $('chosenTotal').textContent=checks.length?'已选 '+checks.length+' 条 · '+(known?'涉及 '+num(checks.reduce((s,x)=>s+Number(x.dataset.points),0))+' 分':'单户分值待核，暂不改分'):'已选 0 条'
 $('selectedForm').hidden=!checks.length
 if($('wholeForm'))$('wholeForm').hidden=!!checks.length
}
async function detail(id,caseId){
 const r=await rec(id), admin=role==='admin'
 const selected=caseId?r.cases.find(a=>a.caseId===caseId):null
 if(caseId&&!selected)throw Error('没有对应的明细申请，请刷新。')
 const a=selected||r.action, amount=selected?selected.amount:r.points
 const pending=admin&&state.preview.pending.find(row=>row.id===r.id)
 const form=admin&&!pending&&a?.reason&&!a.published?(amount==null?'<p class="notice mt">单户分值无法从原表核实，保留待核，未改分。</p>':`
 <div id="summary" class="note mt">正在整理复核摘要…</div>
 <div class="row mt mb"><b>处理方式</b><select id="decision" data-case="${esc(caseId)}"><option value="">选择复核结果</option><option value="cancel">撤销${selected?'所选明细':'扣罚'} · 返还 ${num(amount)} 分</option><option value="keep">维持${selected?'所选明细':'原扣罚'}</option></select></div>
 <textarea maxlength="500" id="opinion" aria-label="处理意见" placeholder="填写员工可见的处理意见（必填）"></textarea>
 <div class="actions">${btn('发布正式结果','resolve','primary',id)}</div>`):!admin&&!a&&!r.cases.length?`
 <section id="wholeForm">${r.lines.length?'<small>以下操作针对整笔扣罚。仅申请部分号码时，请在上方勾选。</small>':''}
 <div class="actions">${btn('确认无误','confirm','',id)}${btn('提出异议','appeal','primary',id)}</div>
 <div id="appealForm" class="mt" hidden><textarea id="reason" aria-label="异议说明" maxlength="500" placeholder="请描述需要复核的原因，无需填写完整号码"></textarea><div class="actions">${btn('提交异议','submit','primary',id)}</div></div></section>`:''
 modal((selected?'明细撤销申请':'扣罚依据')+' · #'+id,`<div class="row"><h2>${esc(r.item)}</h2>${selected?'':status(r)}<div class="space"></div><b class="orange">整笔原扣 ${num(r.points)} 分</b></div>
 <small>${month(r.period)}　·　${esc(r.dept)}　·　${esc(r.category)}　·　${r.units} 户</small>
 <p class="muted">来源　扣罚汇总 / ${esc(r.sheet)} / 第 ${r.row} 行</p>
 ${pending?'<p class="notice mt">待核原因　'+esc(pending.reason)+'。核实后请上传更正表格。</p>':''}
 ${noticePanel(r,!!selected)}${lineList(r,selected)}
 ${!selected&&!admin&&canSelect(r)?`<section id="selectedForm" class="mt" hidden>
 <textarea id="lineReason" aria-label="撤销申请说明" maxlength="500" placeholder="请填写所选明细需要复核的原因，无需填写完整号码"></textarea>
 <div class="actions">${btn('提交撤销申请','submitLines','primary',id)}</div></section>`:''}
 ${!selected?r.cases.map(c=>`<section class="note mt"><b>申请 ${esc(c.caseId)}　·　${caseStatus(c)}</b>
 <p>${c.items.map(v=>esc(v.phone)+'（表'+v.sheetNo+' 第'+v.row+'行）').join('、')}</p>
 <small>${esc(c.submitted)}　·　${linePoints(c.amount)}</small><p>申请说明　${esc(c.reason)}</p>
 ${c.published?'<p>正式返还 '+num(c.refund)+' 分　'+esc(c.opinion)+'</p>':''}</section>`).join(''):''}
 ${a?.reason?'<div class="mt"><b>员工说明</b>　<small>'+a.submitted+'</small><p>'+esc(a.reason)+'</p></div>':''}
 ${a?.published?'<div class="note ok mt"><b>正式结果　'+(a.refund?'撤销扣罚':'维持扣罚')+'</b>　'+a.published+'<p>'+esc(a.opinion)+'</p></div>':''}${form}`)
 if(r.notice)$('notice').dataset.filename=(r.file||'扣罚依据').replace(/\s/g,'').slice(0,80)+'_'+id+r.notice.extension
 if(admin&&!pending&&$('summary')){
   const box=$('summary'),suggestion=await rec(id,'/summary'+(caseId?'?caseId='+encodeURIComponent(caseId):''))
   box.innerHTML=tag(suggestion.source)+'　复核摘要 · '+esc(suggestion.text)
 }
}
async function ask(){
 const answer=$('answer'), input=$('question'), question=input.value.trim()
 if(!question || answer.querySelector('[aria-busy="true"]'))return
 const turn=document.createElement('div')
 turn.className='answer'
 turn.setAttribute('aria-busy','true')
 turn.innerHTML=`<p><b>${esc(question)}</b></p><p class="muted">正在核验扣罚依据…</p>`
 answer.append(turn)
 try{
  const data=await batch('ask?'+periodQuery(),{question, context:questionContext})
  if(!turn.isConnected)return
  questionContext=data.context
  turn.innerHTML=`<p class="mb"><b>${esc(question)}</b></p>${tag(data.source)}<p>${esc(data.text)}</p>
  ${(data.links||[]).map(row=>{
    const id=row.id
    const label=data.follow_up
      ? '#'+id+' · '+row.item+' · '+num(row.effective)+' 分依据'
      : '#'+id+' · '+(row.points!==row.effective?'原扣 '+num(row.points)+' 分，现扣 '+num(row.effective):num(row.points))+' 分依据'
    return btn(((allMonths()&&state.months.length>1)||startMonth?month(row.period)+' · ':'')+label,'detail','link',id)
  }).join('')}`
  if(input.value.trim()===question)input.value=''
 }catch(e){
  turn.innerHTML=`<p><b>${esc(question)}</b></p><p class="orange">${esc(e.message)}</p>`
 }finally{
  turn.removeAttribute('aria-busy')
 }
}
function chooseImport(){
 const modes=state.preview?[
  ['update','按账期更新','汇总和社会渠道按整月替换，自有人员按月和场景替换。未涉及的月份保留。'],
  ['append','仅新增','仅导入未有的月份或自有场景。遇到重叠会停止，不重复累计。'],
  ['replace','整表替换','用本次上传内容替换所选表类型的所有月份。其他类型保留。'],
  ['full','完整导入四表','汇总、历史排名、社会渠道和自有人员各一份，生成独立批次。']
 ]:[['update','初次导入','请至少选择扣罚汇总。其余表可一起导入，也可稍后补充。']]
 modal('上传考核表格',`<p class="muted mb">${state.preview?'基于批次 #'+state.preview.id+' 更新。':''}可选 1 至 4 份 .xlsx，每类一份，合计不超过 20 MB。</p>
 <label>导入方式　<select id="importMode">${modes.map(([v,t])=>`<option value="${v}">${t}</option>`).join('')}</select></label>
 <p class="note mt" id="importHint"></p>
 <p class="mt">按原表表头识别类型。明细文件请注明考核年月，例如「2026年7月」。历史排名单独按整表更新。</p>
 <p class="muted mt">导入成功后立即生效。员工可核对本人记录，负责人可查看授权部门汇总。通知需单独发送。</p>
 <div class="actions">${btn('取消','close')}${btn('选择 Excel 文件','pickFiles','primary')}</div>`)
 const mode=$('importMode')
 mode.onchange=()=>$('importHint').textContent=modes[mode.selectedIndex][2]
 mode.onchange()
}

async function upload(files){
 if(files && (!files.length || files.length>4))return fail(Error('请一次选择 1 至 4 份 Excel。'))
 const base=state.active||0
 const form=new FormData()
 if(files){
  form.append('mode',$('modal').open && $('importMode') ? $('importMode').value : files.length===4?'full':'update')
  form.append('base',base)
  for(const f of files)form.append('files',f)
 }
 const dialog=$('modal')
 modal('正在本机对账','<p>正在读取 Excel、校验账期并重新匹配明细。完成后将显示新批次。</p>')
 dialog.querySelector('button').disabled=true
 dialog.oncancel=e=>e.preventDefault()
 try{
  const result=await api(files?'upload':'samples',files?form:{base})
  tab='map'
  updates?.postMessage('batch')
  try{await refresh()}catch(e){
   dialog.close()
   toast('批次 #'+result.active+' 已生效，页面加载失败，请刷新。')
   return
  }
  dialog.close()
  toast('导入成功，批次 #'+result.active+' 已生效。')
 }catch(e){
  modal('导入未完成','<p class="notice">'+esc(e.message)+'</p><div class="actions">'+btn('关闭','close')+btn('重新选择','upload','primary')+'</div>')
 }finally{dialog.oncancel=null}
}
async function action(b){
 const act=b.dataset.act,id=b.dataset.id
 if(act==='queue'){tab=act;return refresh()}
 if(['map','pending','logs','notices'].includes(act)){tab=act;admin();return}
 switch(act){
 case 'close':$('modal').close();return
 case 'refresh':return refresh()
 case 'allMonths':
   setRange()
   sessionStorage.removeItem('deductionMode')
   return refresh()
 case 'singleMonth':
   setRange()
   sessionStorage.deductionMode='single'
   return refresh()
 case 'monthRange':
   if(!startMonth){setRange(state.months[0],state.months.at(-1));return refresh()}
   return
 case 'upload':return chooseImport()
 case 'pickFiles':$('files').click();return
 case 'older':return loadEvents(id)
 case 'sample':return upload()
 case 'notify':return composeMail()
 case 'sentMail':return showSentMail(id)
 case 'prompt':$('question').value=b.textContent;return ask()
 case 'ask':return ask()
 case 'category':return openCategory(id===activeCategory?'':id)
 case 'exportDetails':return exportDetails(id,b)
 case 'object':
   await detail(id)
   if($('appealForm')){$('appealForm').hidden=false;$('reason').focus()}
   return
 case 'detail':return detail(id)
 case 'lineReview':return detail(...id.split('_'))
 case 'clearLines':updateSelection(false);return
 case 'submitLines':{
   const lineIds=[...document.querySelectorAll('#modal input[name=lineId]:enabled:checked')].map(x=>x.value)
   await rec(id,'/submit',{kind:'lines',lineIds,reason:$('lineReason').value})
   break
 }
 case 'saveNotice':return saveNotice(id)
 case 'openNotice':return readNotice(id,true)
 case 'downloadNotice':return readNotice(id,false)
 case 'appeal':$('appealForm').hidden=false;$('reason').focus();return
 case 'submit':await rec(id,'/submit',{kind:'appeal',reason:$('reason').value});break
 case 'confirm':await rec(id,'/submit',{kind:'confirm'});break
 case 'resolve':
   await rec(id,'/resolve',{decision:$('decision').value,opinion:$('opinion').value,caseId:$('decision').dataset.case||undefined});break
 default:return
 }
 $('modal').close();await refresh()
 toast(({submitLines:'已提交所选明细，等待稽核复核，分数未变',submit:'异议已提交，请等待稽核复核',confirm:'已确认该笔记录',resolve:'正式结果已发布'})[act])
}
function fail(e){
 if($('modal').open)$('modalError').textContent=e.message
 else toast(e.message)
}
document.addEventListener('click',async e=>{
 const b=e.target.closest('button[data-act]')
 if(!b)return
 b.disabled=true
 try{await action(b)}catch(e){fail(e)}finally{b.disabled=false}
})
document.addEventListener('change',e=>{
 if(e.target.id==='selectAllLines')updateSelection(e.target.checked)
 if(e.target.name==='lineId')updateSelection()
 if(['period','singlePeriod'].includes(e.target.id)){if(!startMonth&&!allMonths())activeCategory=undefined;period=sessionStorage.period=e.target.value;refresh(true).catch(fail)}
 if(e.target.id==='fromMonth'||e.target.id==='toMonth'){
   const start=$('fromMonth').value,end=$('toMonth').value
   if(start>end || !state.months.includes(start) || !state.months.includes(end)){
     $('fromMonth').value=startMonth
     $('toMonth').value=endMonth
     return toast('请选择有效账期，起始月份不能晚于结束月份。')
   }
   setRange(start,end)
   refresh().catch(fail)
 }
 if(e.target.id==='files'){upload([...e.target.files]).catch(fail);e.target.value=''}
})
document.addEventListener('dragover',e=>{e.preventDefault();$('drop')?.classList.add('over')})
document.addEventListener('dragleave',()=>$('drop')?.classList.remove('over'))
document.addEventListener('drop',e=>{e.preventDefault();if($('drop'))upload([...e.dataTransfer.files]).catch(fail)})
// A fresh navigation always starts at sign-in. Only refresh resumes this tab's session.
if(location.hash)history.replaceState(null,'',location.pathname)
if(performance.getEntriesByType('navigation')[0]?.type==='reload' && sessionStorage.token){
 token=sessionStorage.token
 refresh(true).catch(()=>returnToLogin())
}else{
 clearSession()
 period='202607'
}
window.addEventListener('pageshow',e=>{if(e.persisted)returnToLogin()})
