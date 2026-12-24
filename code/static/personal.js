// Employee navigation is local to this tab. Never retain records between sessions.
const mobile = {page:'home', query:'', kind:'all', progress:'all', index:null, version:0, batch:null}
const palette={social:'#147aff',own:'#13bba9',audit:'#ff9a47'}
const screenTitles={home:'概览',records:'明细',assistant:'助手',review:'复核'}
const glyphs={
 home:'<path d="M3.5 10.8 12 3l8.5 7.8v8.6a1.6 1.6 0 0 1-1.6 1.6H15v-6.2H9V21H5.1a1.6 1.6 0 0 1-1.6-1.6Z"/>',
 records:'<rect x="4.5" y="2.8" width="15" height="18.4" rx="3"/><path d="M8.5 8h7M8.5 12h7M8.5 16H13"/>',
 assistant:'<path d="M20 13.5a8.7 8.7 0 0 1-8.6 7.5 10 10 0 0 1-3.6-.7L3 21.5l1.2-4.7A8.7 8.7 0 0 1 12 3.5"/><path d="M17.5 1.8Q18 7.1 23 7.5q-5 .5-5.5 5.6Q17 8 12 7.5q5-.4 5.5-5.7Z"/><path d="M8.2 13.3h.1m3.4 0h.1" stroke-width="2.7"/>',
 review:'<path d="M3.1 10A9 9 0 1 1 5 18M2.5 4.5v6h6M8.8 12.6l2.4 2.4 4.6-5"/>',
 bell:'<path d="M18.5 9a6.5 6.5 0 0 0-13 0v2.4c0 3-2.5 3.7-2.5 5.3 0 .7.5 1.1 1.3 1.1h15.4c.8 0 1.3-.4 1.3-1.1 0-1.6-2.5-2.3-2.5-5.3ZM10 20.8q2 2 4 0"/>',
 refresh:'<path d="M20 4v6h-6M20 10a8 8 0 1 0-.5 5"/>',
 export:'<path d="M12 15V2m-4.5 4.5L12 2l4.5 4.5M7 10H5a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7a2 2 0 0 0-2-2h-2"/>',
 right:'<path d="m9 5 7 7-7 7"/>',back:'<path d="m15 5-7 7 7 7"/>',
 down:'<path d="m6 9 6 6 6-6"/>',send:'<path d="M12 20V4m-6.5 6.5L12 4l6.5 6.5" stroke-width="2.6"/>',
 star:'<path fill="currentColor" stroke="none" d="M10 3Q11.2 11.5 19 13Q11 14 10 23Q9 14.5.5 13Q9 11.5 10 3M19 0Q19.4 4 24 5Q19.4 5.5 19 10Q18.4 5.6 14 5Q18.5 4.4 19 0"/>',
 search:'<circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/>',
 person:'<circle cx="12" cy="7" r="4"/><path d="M4 21v-2a8 6 0 0 1 16 0v2"/>',
 clear:'<path d="M6 6l12 12M6 18 18 6"/>',
 check:'<path d="m4 12 5 5 11-11"/>'
}
function glyph(key){
 return `<svg class="symbol" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${glyphs[key]||categoryIcons[key]}</svg>`
}
const shortMonth=m=>m.slice(0,4)+'年'+Number(m.slice(4))+'月'
const monthSpan=()=>shortMonth(view.startPeriod)+(view.startPeriod===view.endPeriod?'':' – '+shortMonth(view.endPeriod))
const scopeName=()=>allMonths()?'全部月份':monthSpan()
function iconButton(act,icon,label,id=''){
 return `<button type="button" class="iconButton" data-act="${act}" data-id="${id}" aria-label="${label}" title="${label}">${glyph(icon)}</button>`
}
function navigation(){
 return `<nav class="dock" aria-label="员工导航">${Object.entries(screenTitles).map(([page,title])=>
  `<button data-app-page="${page}">${glyph(page)}<span>${title}</span>${page==='review'&&view.outstanding?`<i>${view.outstanding}</i>`:''}</button>`).join('')}</nav>`
}
function waves(){
 const threads=Array.from({length:25},(_,i)=>
  `<path d="M-10 ${162+i*2}C96 ${60+i*5} 207 ${271-i*3} 423 ${58+i*3}"/>`).join('')
 return `<svg class="silk" viewBox="0 0 400 225" preserveAspectRatio="none" aria-hidden="true">
  <defs>
   <linearGradient id="silkLight" x1=".05" y1=".75" x2="1" y2=".32"><stop stop-color="#0068ff" stop-opacity="0"/><stop offset=".57" stop-color="#71e2ff" stop-opacity=".55"/><stop offset="1" stop-color="#fff" stop-opacity=".72"/></linearGradient>
   <linearGradient id="silkDark" x1=".2" x2=".83" y2=".22"><stop stop-color="#0352c7" stop-opacity=".3"/><stop offset="1" stop-color="#2743ed" stop-opacity=".7"/></linearGradient>
  </defs>
  <circle cx="370" cy="-22" r="180" stroke="#fff" stroke-opacity=".13" fill="none"/>
  <path fill="url(#silkLight)" d="M0 157C136 8 168 278 400 51V225H0Z"/>
  <path fill="url(#silkDark)" d="M0 185C102 53 222 247 400 78V225H0Z"/>
  <path fill="url(#silkLight)" opacity=".68" d="M122 218C220 184 249 169 400 88V225H122Z"/>
  <g stroke="#ecffff" stroke-opacity=".25" stroke-width=".55" fill="none">${threads}</g>
 </svg>`
}
function scoreCard(){
 const {score,low,refund,monthCount,monthlyTotal,initial}=view
 const has=score!=null
 const statusText=low?'低于 60 分':refund&&initial<60?'提醒已解除':'未触发提醒'
 return `<section class="hero wallet" aria-label="我的信誉分">
  ${waves()}<img class="crystal" alt="" src="./static/crest.svg">
  <div class="walletTop">
   <label class="scoreDate">${shortMonth(period)}${glyph('down')}
    <select aria-label="账期" id="period">${state.months.map(m=>`<option value="${m}" ${m===period?'selected':''}>${shortMonth(m)}</option>`).join('')}</select>
   </label>
   <span class="sampleLabel">${has?'模拟月分':'未提供月分'}</span>
  </div>
  <div class="walletScore"><strong class="value">${has?num(score):'—'}</strong><span>分</span></div>
  <div class="walletLabel">当月信誉分<span class="srOnly">当月得分</span>${has?`<span class="${low?'warning':initial<60?'recovered':'srOnly'}">${statusText}</span>`:''}</div>
  <div class="walletFoot"><div>当月有效扣分<h2>${num(monthlyTotal)} 分</h2></div><div>复核返还<b>${num(refund)} 分</b></div><div>有效记录<b>${monthCount} 笔</b></div></div>
 </section>`
}
function shareOf(n){return view.total?n/view.total*100:0}
function personalRing(){
 let at=0
 const arcs=view.groups.map(g=>{
  const pct=shareOf(g.points), offset=at
  at+=pct
  const gap=pct===100?0:Math.min(.85,pct*.12)
  return pct?`<circle cx="80" cy="80" r="67" pathLength="100" stroke="${palette[g.key]}" stroke-dasharray="${pct-gap} 100" stroke-dashoffset="-${offset}" data-jump="${g.key}"><title>${g.label} · ${num(g.points)} 分</title></circle>`:''
 }).join('')
 return `<div class="pointRing"><svg viewBox="0 0 160 160" fill="none" stroke-width="16" aria-hidden="true">
 <circle cx="80" cy="80" r="67" stroke="var(--track)"/>${arcs}</svg>
 <span><b id="deductionTotal">${num(view.total)} <small>分</small></b>${allMonths()?'累计有效扣分':startMonth?'区间有效扣分':'当月有效扣分'}</span></div>`
}
function categoryRows(){
 return view.groups.map(g=>`<button class="deductionCard" data-act="category" data-id="${g.key}" aria-expanded="false" aria-controls="categoryDetail">
  <i style="background:${palette[g.key]}"></i>
  <span class="kindName">${g.label}</span><span class="portion">${shareOf(g.points).toFixed(1)}%</span>
  <strong>${num(g.points)} <small>分</small></strong>${glyph('right')}
  ${g.reviewed?'<span class="srOnly">有复核结果</span>':''}</button>`).join('')
}
// A point represents a supplied accounting period. Never interpolate missing months.
function historyPlot(){
 const items=view.series
 if(!items.length)return '<div class="empty">所选账期暂无记录</div>'
 const count=items.length, peak=Math.max(.001,...items.map(m=>m.effective))
 const ys=items.map(m=>89-m.effective/peak*62)
 const dots=items.map((m,i)=>`<button data-act="inspectMonth" data-id="${m.month}" style="--pos:${ys[i]}%" title="${shortMonth(m.month)} · 原扣 ${num(m.original)} 分 · 返还 ${num(m.refund)} 分" aria-label="${shortMonth(m.month)}有效扣分 ${num(m.effective)} 分">
  <b>${num(m.effective)}</b><i></i><span>${i===0||items[i-1].month.slice(0,4)!==m.month.slice(0,4)?m.month.slice(2,4)+'年':''}${+m.month.slice(4)}月</span></button>`).join('')
 const path=ys.map((y,i)=>(i?'L':'M')+(i+.5)*60+' '+y).join('')
 return `<div class="plotScroll"><div class="timeline" style="min-width:${count*47}px">
  <svg viewBox="0 0 ${count*60} 100" preserveAspectRatio="none" aria-hidden="true">
   <defs><linearGradient id="fillArea" x1="0" y1="0" x2="0" y2="1">
    <stop stop-color="#2186ff" stop-opacity=".26"/><stop offset="1" stop-color="#2186ff" stop-opacity=".015"/>
   </linearGradient></defs>
   <path d="${path} V100 H30 Z" fill="url(#fillArea)"/>
   <path d="${path}" stroke="#2284ff" stroke-width="2.7" vector-effect="non-scaling-stroke" stroke-linejoin="round" fill="none"/>
  </svg>${dots}</div></div>`
}
function personalOverview(){
 return `<section class="myDeductions analysisPane" aria-label="本人扣罚总览">
 <div class="analysisHead"><h2>扣分分析</h2>${iconButton('exportDetails','export',allMonths()?'导出全部月份':startMonth?'导出区间全部':'导出当月全部','all')}</div>
 ${deductionFilter()}
 <div class="breakdown">${personalRing()}<div class="categoryChoices">${categoryRows()}</div></div>
 <section id="categoryDetail" aria-live="polite" hidden></section>
 <div class="monthPlot"><div class="row"><h3>月度趋势</h3><small>${monthSpan()}</small></div>${historyPlot()}</div>
 </section>`
}
function personalQA(){
 const examples=['我为什么被扣分？',view.has39?'为什么扣了我 3.9 分？':'哪笔扣得最多？','返还了多少分？','怎么申诉？']
 return `<section class="employeeQA" aria-label="誉见助手">
 <div class="chatGreeting"><div class="sparkOrb">${glyph('star')}</div>
  <h2>想了解哪一笔扣分？</h2>
  <p>仅查本人 · ${scopeName()} · 本地核验</p>
 </div>
 <form id="askMe">
  <span class="askIcon">${glyph('star')}</span>
  <input id="question" type="text" enterkeyhint="send" maxlength="500" autocomplete="off" placeholder="问誉见助手，哪里扣了分？" aria-label="问题">
  <button type="submit" class="sendAsk" aria-label="提问">${glyph('send')}</button>
 </form>
 <div class="askIdeas">${examples.map(v=>btn(v,'prompt')).join('')}</div>
 <div id="answer" aria-live="polite"></div></section>`
}
function receipt(data){
 const s=data.stats
 if(!s||!data.links.length)return ''
 return `<div class="mathReceipt"><span>原扣<b>${num(s.original)}</b></span> − <span>已返还<b>${num(s.refund)}</b></span> = <span>有效扣分<b>${num(s.effective)}</b></span></div>`
}
function personalHeader(){
 return `<div class="heading personalTitle">
 <img src="./static/mark.svg" width="32" height="32" alt=""><h1>联通<span>·</span>誉见</h1>
 <span class="sampleMode">演示</span><span class="srOnly">我的信誉分 · 批次 #${state.active}</span>
 <div class="space"></div>
 ${iconButton('refresh','refresh','刷新')}
 <button class="iconButton inboxBadge" data-app-page="mail" aria-label="站内通知">${glyph('bell')}</button>
 </div>`
}
function subPageTitle(title){
 return `<div class="pageTitle"><button data-app-page="home" aria-label="返回概览">${glyph('back')}</button>
 <h2 tabindex="-1">${title}</h2><span class="space"></span><button data-app-page="home" class="changeRange">${scopeName()}${glyph('down')}</button></div>`
}
function personalExtras(){
 const p=view.profile
 return `<section class="accountInfo">
  <div class="accountMeta"><div>${glyph('person')}</div>
   <div><h3>${esc(p.team||'员工')}</h3><small>${esc(p.dept)} · 批次 #${state.active}</small></div>
   <button data-app-page="mail">通知 ${glyph('right')}</button>
  </div>
  <div class="snapshot">
   <div><small>历史排名快照 · 2026 年 9 月</small><b class="value">${p.score??'—'}</b></div>
   <div><small>队伍排名</small><b class="value">${p.rank??'—'}</b></div>
  </div>
  <small>${view.initial==null?'所选月份未提供信誉分。':'模拟月分由初始 '+num(view.initial)+' 分加上当月正式返还计算。'}历史排名单独统计。</small>
 </section>`
}
function journalPage(){
 return `<section class="journal">
 <div id="recordTools">
  <label class="recordSearch">${glyph('search')}<input id="findRecord" type="search" maxlength="60" placeholder="搜事项、账期或记录号" aria-label="搜索明细" value="${esc(mobile.query)}"></label>
  <div class="segmented" id="kindsFilter">${[{key:'all',label:'全部'},...view.groups].map(g=>`<button data-kind="${g.key}">${g.label}</button>`).join('')}</div>
 </div>
 <div id="reviewTools">
  <div class="reviewStats"><div>已返还分值<strong>${num(view.ledger.refund)} <small>分</small></strong></div>
   <div>等待复核<strong>${view.outstanding} <small>项</small></strong></div></div>
  <div class="segmented">${[['all','全部申请'],['pending','复核中'],['published','已发布']].map(([k,v])=>`<button data-progress="${k}">${v}</button>`).join('')}</div>
 </div>
 <div id="entries" aria-live="polite"></div></section>`
}
function renderJournal(){
 const reviewing=mobile.page==='review'
 $('recordTools').hidden=reviewing
 $('reviewTools').hidden=!reviewing
 document.querySelectorAll('[data-kind]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.kind===mobile.kind)))
 document.querySelectorAll('[data-progress]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.progress===mobile.progress)))
 const entries=$('entries')
 if(!mobile.index){entries.innerHTML='<div class="empty">正在查询本人记录…</div>';return}
 const query=mobile.query.trim().toLocaleLowerCase().replace(/\s/g,'')
 const labels=Object.fromEntries(view.groups.map(g=>[g.key,g.label]))
 const rows=mobile.index.filter(r=>reviewing?
    (mobile.progress==='all'?r.pending+r.published:r[mobile.progress]):
    (mobile.kind==='all'||mobile.kind===r.kind)&&
    [r.item,r.period,shortMonth(r.period),'#'+r.id,labels[r.kind]].join(' ').toLocaleLowerCase().includes(query))
 rows.sort((a,b)=>reviewing?(b.reviewedAt||'').localeCompare(a.reviewedAt||''):b.period.localeCompare(a.period)||a.id-b.id)
 if(!rows.length){
   entries.innerHTML=`<div class="journalEmpty">${glyph(reviewing?'review':'search')}<h3>${reviewing?'暂无符合条件的复核记录':'没有匹配的扣分记录'}</h3>
   <p>${reviewing?'如对扣分有异议，请从明细打开对应依据。':'可以清空搜索或切换类别。'}</p>
   ${reviewing?'<button data-app-page="records">查扣分明细</button>':'<button data-reset>清空筛选</button>'}</div>`
   return
 }
 let last=''
 entries.innerHTML=`<div class="journalMeta"><span>${rows.length} 笔记录</span><b>${reviewing?'点开查看复核意见':'有效扣分 '+num(rows.reduce((s,r)=>s+r.effective,0))+' 分'}</b></div>`+
 rows.map(r=>{
   const newMonth=!reviewing&&last!==r.period
   last=r.period
   const refund=r.points-r.effective
   const stage=[r.pending?r.pending+' 项复核中':'',r.published?(refund?'已返还 '+num(refund)+' 分':'维持扣罚'):'',r.confirmed?'已确认':''].filter(Boolean).join(' · ')
   return `${newMonth?'<h3 class="monthTitle">'+shortMonth(last)+'</h3>':''}
   <button class="entry" data-act="detail" data-id="${r.id}">
    <span class="entryIcon" style="--tone:${palette[r.kind]}">${glyph(r.kind)}</span>
    <span><b>${esc(r.item)}</b><small>${reviewing?shortMonth(last)+' · ':''}${labels[r.kind]} · ${r.units} 户 · #${r.id}</small>
    ${stage?'<small class="'+(r.pending?'waiting':'resolved')+'">'+stage+'</small>':''}</span>
    <span class="entryValue">${refund?'<s>'+num(r.points)+'</s>':''}<b>${num(r.effective)} 分</b></span>${glyph('right')}
   </button>`
 }).join('')
}
async function fetchJournal(){
 const owner=$('entries')
 renderJournal()
 if(mobile.index)return
 const version=++mobile.version
 try{
  const d=await batch('journal?'+periodQuery())
  if(version!==mobile.version||owner!==$('entries'))return
  mobile.index=d.records
  renderJournal()
 }catch(e){
  if(owner.isConnected)owner.innerHTML='<div class="empty">'+esc(e.message)+' '+btn('重试','refresh','link')+'</div>'
 }
}
function showScreen(name,move=true){
 const root=$('personalHome')
 if(!root||(!Object.hasOwn(screenTitles,name)&&name!=='mail'))return
 mobile.page=name
 root.dataset.screen=name
 const title={records:'扣分明细',review:'申诉与复核',assistant:'誉见助手',mail:'消息中心'}[name]
 $('subHeader').innerHTML=title?subPageTitle(title):''
 root.querySelectorAll('.dock button').forEach(b=>{
  if(name===b.dataset.appPage)b.setAttribute('aria-current','page')
  else b.removeAttribute('aria-current')
 })
 if(name==='records'||name==='review')fetchJournal()
 if(name==='mail')loadInbox().catch(fail)
 if(move)window.scrollTo({top:0,behavior:'instant'})
}
function employee(){
 if(mobile.batch!==state.active){
  Object.assign(mobile,{page:'home',batch:state.active,query:'',kind:'all',progress:'all'})
 }
 mobile.index=null
 $('main').innerHTML=`<div id="personalHome" class="personalHome" data-screen="${mobile.page}">
  ${personalHeader()}${navigation()}<div id="subHeader"></div>
  <div class="homeLayout">
   ${scoreCard()}${personalQA()}${personalOverview()}${personalExtras()}
  </div>
  ${journalPage()}<div id="inbox" class="card">正在读取站内通知…</div>
 </div>`
 const root=$('personalHome')
 root.addEventListener('click',e=>{
   const b=e.target.closest('button,[data-jump]')
   if(!b)return
   const {appPage,kind,progress,jump}=b.dataset
   if(appPage){
     showScreen(appPage)
     if(b.classList.contains('changeRange'))root.querySelector('.analysisPane').scrollIntoView({block:'start'})
   }
   if(kind||progress||b.hasAttribute('data-reset')){
     if(kind)mobile.kind=kind
     if(progress)mobile.progress=progress
     if(b.hasAttribute('data-reset')){mobile.query=$('findRecord').value='';mobile.kind='all'}
     renderJournal()
   }
   if(jump)root.querySelector('.deductionCard[data-id="'+jump+'"]').click()
 })
 $('findRecord').oninput=e=>{mobile.query=e.target.value;renderJournal()}
 $('askMe').onsubmit=e=>{e.preventDefault();ask()}
 showScreen(mobile.page,false)
 if(activeCategory)openCategory(activeCategory)
 loadInbox().catch(fail)
}

