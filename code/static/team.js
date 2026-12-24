const manager=(()=>{
 let expanded=false
 let person='', category='', query='', criteria={}, departmentCriteria={}, listed=[], version=0
 const scopeText=d=>!d.months.length?'暂无扣罚账期':(criteria.period?'单月':criteria.start?'自选区间':'全部月份')+' · '+spanLabel(d.start,d.end)
 const select=(id,label,months,value,blocked)=>`<select id="${id}" aria-label="${label}">${months.map(m=>
   `<option value="${m}" ${m===value?'selected':''} ${blocked?.(m)?'disabled':''}>${month(m)}</option>`).join('')}</select>`
 function filters(d){
   if(!d.months.length)return '<div class="teamFilter muted">本部门暂无已归属扣罚记录</div>'
   const mode=criteria.period?'single':criteria.start?'range':'all'
   return `<div class="teamFilter row mb">
    <div class="periodSwitch">${[['all','全部月份'],['single','单月'],['range','自选区间']].map(([id,title])=>
     `<button data-team="mode" data-id="${id}" aria-pressed="${id===mode}">${title}</button>`).join('')}</div>
    ${mode==='single'?select("teamMonth","扣罚月份",d.months,d.start):
      mode==='range'?`<div class="monthBounds">${select('teamStart','起始月份',d.months,d.start,m=>m>d.end)} 至
      ${select('teamEnd','结束月份',d.months,d.end,m=>m<d.start)}</div>`:
      `<span class="muted">${spanLabel(d.start,d.end)} · 共 ${d.months.length} 个账期</span>`}
   </div>`
 }
 const teamButton=(action,text,id='',style='')=>`<button class="${style}" data-team="${action}" data-id="${id}">${esc(text)}</button>`
 const display=v=>esc(v||'原表未提供')
 const nameOf=p=>esc(p.name||p.hint)
 function dashboard(d){
   const colors=['#42dcff','#8e84ff','#ffb45b']
   const pct=x=>d.total?100*x/d.total:0
   let offset=0
   const arcs=d.groups.map((g,i)=>{
     const share=pct(g.points), start=offset
     offset+=share
     const len=share===100?100:share-Math.min(1.35,share*.18)
     return share?`<circle cx="100" cy="100" r="76" fill="none" pathLength="100" stroke="${colors[i]}" stroke-width="21" stroke-dasharray="${len} 100" stroke-dashoffset="-${start}"><title>${g.label} · ${num(g.points)} 分</title></circle>`:''
   }).join('')
   const peak=Math.max(.01,...d.people.map(p=>p.total))
   const waves=Array.from({length:24},(_,i)=>`<path d="M-10 ${73+i*2} Q105 ${-42+i*6} 220 ${70+i} T480 ${20+i*3}"/>`).join('')
   return `<div class="viewBoard">
    <section class="scoreGlow">
      <h2>本部门有效扣分</h2>
      <strong>${num(d.total)} <em>分</em></strong>
      <div class="ledger" ${d.original==null?"hidden":""}>原扣 ${num(d.original??d.total)} <span>−</span> 复核返还 <b>${num(d.refund??0)}</b></div>
      <svg viewBox="0 0 440 135" preserveAspectRatio="none" aria-hidden="true">${waves}</svg>
      <div class="scoreStats"><div>有效扣罚<b>${d.count} 笔</b></div><div>有记录<b>${d.withRecords} 人</b></div><div>部门人数<b>${d.headcount} 人</b></div></div>
    </section>
    <section class="vizPanel composition"><h2>扣罚分布 <small>按有效分值</small></h2>
     <div class="compositionBody"><div class="orbit">
      <svg viewBox="0 0 200 200"><circle cx="100" cy="100" r="96" stroke="#547093" stroke-width="4" stroke-dasharray="1 5" fill="none"/><circle cx="100" cy="100" r="76" fill="none" stroke="#203550" stroke-width="21"/>${arcs}</svg>
      <div><b>${d.count}</b>有效笔数</div></div>
      <div class="vizLegend">${d.groups.map((g,i)=>`<div style="--c:${colors[i]}"><i></i>${g.label}<b>${num(g.points)} 分</b><span>${pct(g.points).toFixed(1)}%</span></div>`).join('')}</div>
     </div>
    </section>
    <section class="vizPanel comparison"><h2>人员扣分对比 <small>点击柱图查看明细</small></h2>
     <div class="columns">${d.people.map(p=>`<button data-team="person" data-id="${p.person}" title="${nameOf(p)} · ${p.groups.map(g=>g.label+' '+num(g.points)+' 分').join(' / ')}">
       <span class="plot"><b>${num(p.total)}</b>${p.groups.map((g,i)=>`<i style="height:${g.points/peak*76}%;--c:${colors[i]}"></i>`).join('')}</span>
       ${nameOf(p)}<small>${esc(p.person)}${p.refund?' · 已返 '+num(p.refund):''}</small></button>`).join('')||'未找到匹配人员'}</div>
    </section>
    <section class="vizPanel scenarios"><h2>高频场景 <small>有效扣罚笔数</small></h2>
    ${d.scenes.map(([title,n])=>`<div class="scenario"><span>${esc(title)}</span><b>${n} 笔</b><div><i style="width:${n/d.scenes[0][1]*100}%"></i></div></div>`).join('')||'暂无有效扣罚'}</section>
   </div>`
 }
 function directory(d){
   listed=d.people
   const rows=d.people.map(p=>`<tr data-team="person" data-id="${p.person}">
    <td><button class="link nameLink" data-team="person" data-id="${p.person}">${nameOf(p)} <span>›</span></button>
     <small>${esc(p.person)} · ${esc(p.teams.join('、')||'岗位未提供')}</small>
     ${p.source==='排名表及扣罚汇总'?'':'<small>'+esc(p.source)+'</small>'}</td>
    <td class="teamItems">${p.records?p.items.map(display).join('、')+'<span class="recordCount">'+p.records+' 笔</span>':'<span class="muted">所选账期无记录</span>'}</td>
    ${p.groups.map(g=>`<td>${num(g.points)}</td>`).join('')}
    <td><b>${num(p.total)}</b></td>
    <td>${teamButton('person','查看明细',p.person,'link')}</td></tr>`).join('')
   return `${dashboard(d)}<details class="card teamDirectory" ${expanded?"open":""}><summary>人员查询与明细</summary>
    <div class="row mb"><h2>部门全员列表</h2><span class="muted">共 ${d.headcount} 人</span>
     <div class="space"></div>
     <form id="teamSearch" class="row"><label for="teamName">人员明细查询</label>
      <input id="teamName" type="search" aria-label="按姓名搜索" placeholder="输入姓名或部分文字" maxlength="40" value="${esc(query)}">
      <button class="primary">搜索</button>${query?'<button data-team="clear" type="button">清空</button>':''}</form>
    </div>
    <div class="row mb"><span>本部门有效扣分 <b>${num(d.total)} 分</b></span>
     <span class="muted">${d.count} 笔有效扣罚　·　${d.withRecords} 人有记录，${d.headcount-d.withRecords} 人无记录</span>
     ${query?tag('姓名匹配 '+d.people.length+' 人','green'):''}</div>
    <p class="muted rosterNote">名单按本部门排名表与已归属扣罚汇总去重。按批次编号区分同名人员，点击姓名查看个人明细。扣分已扣除正式返还。</p>
    <div class="scroll"><table><thead><tr><th>姓名 / 编号及队伍</th><th>违规事项</th><th>社会渠道</th><th>自有渠道</th><th>稽核处罚</th><th>有效扣分</th><th>操作</th></tr></thead>
     <tbody>${rows}</tbody></table></div>
    ${rows?'':'<div class="empty">该范围内未找到匹配人员</div>'}
   </details>
   <div class="mt"><section class="card ai"><h2>部门考核问答</h2><small>仅查询本部门汇总 · ${scopeText(d)}</small>
    <div class="chips">${['本部门扣罚分布如何？','哪些场景最常见？'].map(q=>teamButton('prompt',q)).join('')}</div>
    <form id="teamQA"><textarea id="question" aria-label="问题" maxlength="200" placeholder="输入部门汇总问题"></textarea>
    <button class="primary mt">提问</button></form><div id="answer" aria-live="polite"></div></section></div>`
 }
 function member(d){
   return `<section class="myDeductions">
    <div class="row mb"><h2>${nameOf(d)} · ${esc(d.person)}</h2>
      <span class="muted">${scopeText(d)}</span><div class="space"></div>
      <span class="deductionTotal">有效扣分合计 <b id="teamTotal">${num(d.total)} 分</b></span>
    </div>
    <p class="muted mb">${esc(d.source)}　·　${display(d.teams.join('、'))}　·　${d.records?d.records+' 笔记录，点击类别查看扣罚及依据':'所选账期无已归属扣罚记录'}</p>
    <div class="grid kinds">${d.groups.map(g=>categoryCard(g).replace('data-act="category"','data-team="category"')
      .replace('aria-expanded="false"','aria-expanded="'+(category===g.key)+'"')).join('')}</div>
    <section id="categoryDetail" class="card mb" aria-live="polite" hidden></section>
    </section>`
 }
 function recordView(r){
   const source=r.category==='社会渠道违规'?'社会渠道明细「信誉分值」':r.category==='自有人员违规'?'扣罚汇总「扣分分值」与户数核对':'扣罚汇总「总扣分」'
   const reviews=r.reviews.map(c=>`<span>${c.count?c.count+' 条明细 · ':''}${esc(c.status)}${c.refund?' · 已返还 '+num(c.refund)+' 分':''}</span>`).join('　')
   const evidence=r.category==='稽核处罚'?'<small>稽核按通报核对，原表无号码列。</small>':
     r.lines.length?`<div class="row mt"><h3>脱敏号码明细</h3>${tag(r.status,'green')}<small>${display(r.phoneField)} · ${source}</small></div>
     <div class="scroll mt">${table(['脱敏号码','业务类型 / 渠道','原扣分','有效扣分','状态','来源表及行号'],r.lines.map(line=>[
       esc(line.phone),display(line.business)+'<br>'+display(line.channel)+(line.channelType?' · '+esc(line.channelType):'')+(line.factor!=null?' · 折算系数 '+num(line.factor):''),
       linePoints(line.points),linePoints(line.effective),esc(line.status),
       display(line.sheet)+' · 第 '+line.row+' 行'
     ]))}</div>`:numberEvidence(r)
   return `<article class="deductionItem">
     <div class="row"><h3>${display(r.item)}</h3>${tag(month(r.period),'gray')}<div class="space"></div>
      <span>原扣 ${num(r.points)} 分　正式返还 ${num(r.returned)} 分</span><b class="orange">有效扣分 ${num(r.effective)} 分</b></div>
     <p class="muted mt">${display(r.company)} · ${esc(r.dept)} · ${display(r.team)}　/　涉及 ${r.units} 户</p>
     <p>原表分类　${display(r.originalCategory)}　·　记录 #${r.id} / ${esc(r.sheet)} / 第 ${r.row} 行</p>
     <p>扣罚依据　${display(r.file)}　${tag(r.notice,r.uploaded?'green':'gray')} ${r.uploaded?'<small>'+esc(r.uploaded)+'</small>':''}</p>
     <p>计分依据　汇总「总扣分」按记录计一次。${r.unit!=null?'原表单户 '+num(r.unit)+' 分。':''}</p>
     ${reviews?'<div class="note mt">'+reviews+'</div>':''}
     ${evidence}</article>`
 }
 async function draw(){
  const roster=document.querySelector('details.teamDirectory')
  if(roster)expanded=roster.open
  const current=++version, session=token, batchId=state.active
  const valid=()=>version===current && token===session && role==='manager' && state?.active===batchId
  const body={...criteria,...(person?{person}:query?{query}:{})}
  $('main').innerHTML='<p class="empty">正在核对部门名单和原表依据，首次读取可能需要几秒钟…</p>'
  try{
   const d=await batch('team',body)
   if(!valid())return
   const tools=(person?teamButton('back','返回人员列表'):'')+teamButton('refresh','刷新')
   $('main').innerHTML=heading(esc(d.dept)+(person?' · 个人扣罚明细':' · 部门考核看板'),
    '批次 #'+batchId+'　/　仅限授权部门 · 只读',tools)+
    filters(d)+(person?member(d):directory(d))
   if(person)window.scrollTo(0,0)
   const filter=$('main').querySelector('.teamFilter')
   filter.onchange=e=>{
    if(e.target.id==='teamMonth')criteria={period:e.target.value}
    else criteria={start:$('teamStart').value,end:$('teamEnd').value}
    draw()
   }
   filter.querySelectorAll('[data-team=mode]').forEach(b=>b.onclick=()=>{
    criteria=b.dataset.id==='range'?{start:d.months[0],end:d.months.at(-1)}:
      b.dataset.id==='single'?{period:d.months.includes('202607')?'202607':d.months[0]}:{}
    draw()
   })
   if(!person){
    $('teamSearch').onsubmit=e=>{e.preventDefault();query=e.target.querySelector('input').value.trim();draw()}
    $('teamQA').onsubmit=async e=>{
     e.preventDefault()
     const question=$('question').value.trim()
     if(!question)return
     const answer=$('answer')
     try{const result=await batch('team',{...criteria,question});answer.textContent=result.text}
     catch(error){answer.textContent=error.message}
    }
   }else if(category){
    const panel=$('categoryDetail')
    panel.hidden=false
    panel.textContent='正在核对明细…'
    const details=await batch('team',{...body,category})
    if(!valid())return
    const group=d.groups.find(g=>g.key===category)
    panel.innerHTML='<div class="row"><h2>'+group.label+'扣罚明细</h2><small>'+details.rows.length+' 笔</small><div class="space"></div>'+teamButton('category','收起',category,'link')+'</div>'+
        (details.rows.map(recordView).join('')||'<div class="empty">所选范围暂无本类扣罚</div>')
   }
  }catch(error){
    if(valid() && error.message.includes('批次已更新'))return refresh().catch(fail)
    if(valid())$('main').innerHTML='<div class="card">'+esc(error.message)+' '+teamButton('back','返回人员列表')+'</div>'
  }
 }
 document.addEventListener('click',e=>{
   const b=e.target.closest('[data-team]')
   if(role!=='manager'||!b)return
   const id=b.dataset.id
   switch(b.dataset.team){
    case 'mode':return
    case 'prompt':$('question').value=b.textContent;$('teamQA').requestSubmit();return
    case 'clear':query='';break
    case 'person':{
      const entry=listed.find(r=>r.person===id)
      if(!entry)return
      departmentCriteria=criteria
      person=id
      category=''
      break
    }
    case 'category':category=category===id?'':id;break
    case 'back':if(person)criteria=departmentCriteria;person=category='';break
   }
   draw()
 })
 return ()=>{expanded=false;person=category=query='';criteria=departmentCriteria={};return draw()}
})()
