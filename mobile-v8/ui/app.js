'use strict'
const $=id=>document.getElementById(id), app=$('app')
const esc=v=>String(v??'—').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';')
const fmt=n=>Number.isFinite(n)?n.toLocaleString('en-US',{maximumFractionDigits:2}):'—'
const money=n=>!Number.isFinite(n)?'—':n===0?'€0':n<.001?'€'+fmt(Math.round(n*1e6)):n<1?'€'+fmt(n>=.1?Math.round(n*1000):Math.round(n*100000)/100)+'k':'€'+n.toFixed(1)+'m'
const label=k=>({xg:'xG',xa:'xA',Index:'TL Index',Model:'Model value',minutes:'Minutes',matches:'Appearances'}[k]||k.replaceAll('_',' ').replace(/^./,s=>s.toUpperCase()))
const url=id=>'#player/'+encodeURIComponent(id)
const cache=new Map()
function get(file){
 if(!cache.has(file)){
 if(cache.size>=14)cache.delete(cache.keys().next().value)
 const read=globalThis.TLBundle?TLBundle.read(file):fetch(file+'.json').then(r=>{if(!r.ok)throw Error(file);return r.json()})
 cache.set(file,read.catch(e=>{cache.delete(file);throw e}))
 }
 return cache.get(file)
}
async function detail(id){
 const n=[...id].reduce((a,c)=>(a*31+c.codePointAt(0))%512,0)
 const x=(await get('p'+n))[id]
 if(x?.item?.[0]!==id)throw Error('Missing profile')
 return x
}
let worker,seq=0,view=0,meta,toastTimer
const pending=new Map()
let index,inline=!!globalThis.TLBundle || typeof Worker==='undefined' || location.protocol==='file:'
async function localSearch(args){
 try{
   index??=get('index').then(TLRanking.engine)
   return (await index)(args)
 }catch{index=null;return {error:true}}
}
function recoverSearch(){
 inline=true
 worker?.terminate()
 worker=null
 for(const {resolve,args} of pending.values())resolve(localSearch(args))
 pending.clear()
}
function search(args){
 if(inline)return localSearch(args)
 if(!worker){
   try{worker=new Worker('search.js')}catch{inline=true;return localSearch(args)}
   worker.onmessage=({data})=>{
     if(data.error)return recoverSearch()
     pending.get(data.id)?.resolve(data)
     pending.delete(data.id)
   }
   worker.onerror=e=>{e.preventDefault();recoverSearch()}
   worker.onmessageerror=recoverSearch
 }
 return new Promise(resolve=>{
   pending.set(++seq,{resolve,args})
   try{worker.postMessage({...args,id:seq})}catch{recoverSearch()}
 })
}
function notify(msg){clearTimeout(toastTimer);$('toast').textContent=msg;toastTimer=setTimeout(()=>$('toast').textContent='',2500)}
const read=k=>{try{const v=JSON.parse(localStorage.getItem('tl2.'+k));return Array.isArray(v)?[...new Set(v.filter(x=>typeof x==='string' && x.length<150))]:[]}catch{return []}}
let saved=read('saved'),pair=read('compare').slice(0,2)
function persist(initial=false){
 $('count').textContent=saved.length||''
 try{localStorage.setItem('tl2.saved',JSON.stringify(saved));localStorage.setItem('tl2.compare',JSON.stringify(pair))}catch{if(!initial)notify('Changes available for this session only')}
}
persist(true)
function face(row,large=false){
 const initials=row[1].split(/\s+/).filter((_,i,a)=>i===0||i===a.length-1).map(s=>s[0]).join('')
 return `<span class="${large?'portrait':'face'}" aria-hidden="true" data-portrait="${esc(row[0])}" data-club="${esc(row[2])}" data-urls="${esc(JSON.stringify(Portraits.sources(row)))}">${esc(initials)}</span>`
}
const archival=r=>r[0].startsWith('mls26-')
function name(r,sub=r[2],extra=''){return `<a href="${url(r[0])}" class="who">${face(r)}<span>${esc(r[1])}<small>${esc(sub)}${archival(r)?' · Jun 2026':''}</small>${extra}</span></a>`}
const levelNames={model:'TL Index 3.1',limited:'Partial stats',minutes:'Limited evidence',archive:'Archive 2023/24',group:'Peer group'}
const kindName=r=>levelNames[TLRanking.type(r)]
const byGroup=r=>TLRanking.type(r)==='group'
function score(r){
 const group=byGroup(r),projection=!!r[13]&&!group
 return `<b class="score ${group?'score-group':projection?'score-projected':r[6]<75?'mild':''}" title="${r[13]?kindName(r):r[11]?'Model index':'Provisional index'}">${r[13]?'≈':''}${fmt(TLRanking.grade(r))}${!r[13]&&!r[11]?'*':''}</b>`
}
function estimateLabel(r){
 if(!r[13])return ''
 return `<span class="estimate-tag ${byGroup(r)?'group-tag':''}">${kindName(r)}</span>`
}
function supplement(d){
 const r=d.item,s=d.projection
 if(!r[13])return ''
 if(byGroup(r))return `<section class="group-message"><strong>Peer group only</strong><p>No verified playing time. Both figures are medians of 21 TL players with comparable roles, leagues and available ages. They are excluded from the individual ranking and accuracy test.</p></section>`
 const row=(key,val)=>`<div class="tl3-line"><span>${key}</span><b>${val}</b></div>`
 const quote=s.type==='archive'?'Only 2023/24 is available. The estimate may be out of date.':d.archive?'Partial MLS season through 9 June 2026. Age and contract are unknown.':d.archiveKeeper?'The keeper adjustment uses a prior shot report.':r[4]==='GK'?'There is no complete shot-stopping report. Playing time and measured goalkeeper actions provide a rough estimate.':s.type==='minutes'?'Few minutes or few relevant events. Most of this estimate comes from playing time and comparable roles.':'Some role statistics are missing. Only recorded actions affect the adjustment.'
 return `<details class="tl-value tl-estimate">
 <summary><span class="tl3-brand">${kindName(r)}</span><span class="value-preview">≈${r[6]} / 100</span><span>Index breakdown</span><span class="tl3-chevron" aria-hidden="true"></span></summary>
 <div class="value-body"><div><h3>Evidence used</h3><p>${quote}</p>
 ${s.years.map(([year,mins])=>row(esc(year),fmt(mins)+' min')).join('')}
 ${row('Recorded minutes',fmt(s.total))}<small>Separate from the primary TL Index 3.1. The price applies TL Value 2.0 to this estimate.</small>
 <p><a href="#method/estimates" class="more">How estimates work</a></p></div>
 <div><h3>Index breakdown</h3>${row('Median of 31 similar players',fmt(s.center))}${row('After league adjustment',fmt(s.base))}
 ${s.metrics.map(([k,rate,mins,impact])=>row(`<span>${label(k)}</span><small class="est-rate">${fmt(rate*(k==='save_rate'?100:1))}${k==='save_rate'?'%':' /90'} · ${fmt(mins)} min</small>`,signed(impact))).join('')}
 ${row(d.archiveKeeper?'Archive goalkeeper adjustment':'Total impact of actions',signed(s.shift))}
 ${row('Weight relative to 61','×'+fmt(s.reliability))}
 ${row('Estimated index',s.score+' / 100')}</div></div></details>`
}
const coverageText=`<h3 id="estimates">How estimates work</h3>
<p>≈ marks a secondary estimate. For up to three club seasons we take the median TL Index of the 31 closest rated players by role, competition strength, minutes and regularity. Only the primary model supplies these neighbours. A lower league level reduces the part above 55.</p>
<p>Each available role metric is compared per 90 with at least 12 players with 450 measured minutes. The weights by season are 50%, 32% and 18%. Each difference is capped at 2.5 standard deviations and scaled by 11.25, role weight and minutes divided by minutes plus 450. A goalkeeper with a historical shot report uses it instead of repeated event adjustments.</p>
<p>We move the result towards 61 by keeping the square root of minutes divided by 900, up to 100%. For 2023/24 alone we keep 45%. These are archive estimates. Missing age or contract has a neutral multiplier. Broad MLS positions use the average price base of the relevant roles.</p>
<p>Without recorded minutes we display the median index and median TL price of 21 comparable players. These group values do not enter the ranking or the transfer test.</p>`
function star(id){return `<button class="star" data-save="${esc(id)}" aria-label="Toggle favorites" aria-pressed="${saved.includes(id)}"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l2.8 5.9 6.5.9-4.7 4.5 1.1 6.5L12 17.7l-5.7 3.1 1.1-6.5-4.7-4.5 6.5-.9Z"/></svg></button>`}
function rowName(r,compact,gems){
 if(compact)return name(r)
 const sub=[r[4],r[5]==null?'':r[5]+' yrs',r[8]==null?'':fmt(r[8])+' min'].filter(Boolean)
 return name(r,r[2],`${estimateLabel(r)}<span class="row-info">${esc(sub.join(' · '))}</span>`)
}
function table(rows,compact=false,gems=false,start=0,sort=null){
 if(!rows.length)return '<p class="empty">No matching players. Try a wider range.</p>'
 const col=(i,text)=>{
   const active=sort&&Number(sort.sort)===i
   const order=active?sort.direction==='asc'?'ascending':'descending':'none'
   return `<th class="col-${i}" ${active?'aria-sort="'+order+'"':''}>${sort?`<button data-order="${i}">${text} <span aria-hidden="true">${active?order==='ascending'?'↑':'↓':'↕'}</span></button>`:text}</th>`
 }
 return `<div class="scroll ${compact?'compact':'full'}"><table>
 <thead><tr><th>#</th><th>Player</th><th class="role">Role</th>${compact?'':'<th class="league">League</th>'+col(5,'Age')+col(8,'Min')}${col(6,'Index')}${gems?col(9,'Peer P'):''}${col(7,'Model')}${compact?'':'<th class="save-label"><span>Save</span><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m12 3 2.8 5.9 6.5.9-4.7 4.5 1.1 6.5L12 17.7l-5.7 3.1 1.1-6.5-4.7-4.5 6.5-.9Z"/></svg></th>'}</tr></thead>
 <tbody>${rows.map((r,i)=>`<tr><td>${byGroup(r)?'—':i+1+start}</td><td>${rowName(r,compact,gems)}</td><td class="role">${esc(r[4])}</td>${compact?'':`<td class="league">${esc(r[3])}</td><td class="col-5">${fmt(r[5])}</td><td class="col-8">${fmt(r[8])}</td>`}<td class="col-6">${score(r)}${gems&&!compact?`<small class="row-peer">P${r[9]}</small>`:''}</td>${gems?`<td class="col-9" title="Percentile among young players in the same role">P${r[9]}</td>`:''}<td class="col-7"><strong class="${byGroup(r)?'by-group':''}">${money(TLRanking.price(r))}</strong></td>${compact?'':`<td>${star(r[0])}</td>`}</tr>`).join('')}</tbody></table></div>`
}
const note='<p class="muted">* Limited TL Index 3.1 evidence. ≈ marks a secondary estimate. Group figures are medians, excluded from ranking. <a class="more" href="#method/estimates">How estimates work</a></p>'
function forecastBanner(r,forecast){
 const n=meta.window
 return r?`<a class="january-link player-window" href="#january/${encodeURIComponent(r[0])}"><span><b>January 2027</b><small>${!forecast?'Reference only · no TL forecast':'Pre-window forecast · 29 Dec 2026'}</small></span><strong>Сравнить с трансфером</strong></a>`:`<a class="january-link" href="#january"><span><b>January 2027</b><small><span>${fmt(meta.rated)} individual prices</span> · <span>${fmt(n.estimates)} forecasts · 29 Dec 2026</span></small></span><strong>Трансферное окно</strong></a>`
}
function hero(r,history,details){
 const feature=!details
 const id=esc(r[0])
 const archive=archival(r)
 const caption=feature?'Player spotlight':archive?'MLS · June 2026':esc(r[3])
 return `<section class="hero ${feature?'spotlight':'profile-card'} ${r[12]?.l?'has-cutout':''}">
 <div class="identity">
 <div class="bio"><div class="eyebrow"><i></i>${caption}</div>
 <h2>${esc(r[1])}</h2>
 <p>${esc(r[2])} &nbsp;·&nbsp; ${esc(r[4])}${r[5]!=null?' &nbsp;·&nbsp; '+r[5]+' years':''}</p>
 <div class="metrics ${r[13]?'is-reference':''}"><div><small>${kindName(r)}</small>${r[13]?'≈':''}${fmt(TLRanking.grade(r))}${!r[13]&&!r[11]?'*':''}<em> / 100</em></div>
 <div><small>${byGroup(r)?'Peer value':r[13]?'Estimated value':'Model value'}</small>${money(TLRanking.price(r))}</div></div>
 ${feature?`<a class="btn primary" href="${url(r[0])}">Explore profile</a>`:`<div class="actions">${star(r[0])}<button class="primary" data-add="${id}">${pair.includes(r[0])?'Compare':'Compare +'}</button></div>`}
 </div>${face(r,true)}</div>
 ${archive?`<div class="chart archive-stats"><small>MLS regular season · through 9 June 2026</small><div class="metrics">${(r[4]==='GK'?['saves','clean_sheets','goals_conceded']:['goals','assists','key_passes']).map(k=>`<div><small>${label(k)}</small>${fmt(details.seasons[details.season][k])}</div>`).join('')}</div><small>Archived squad and statistics · <a href="#players/!mls26" class="more">Browse archive</a></small></div>`:MarketChart.render(history)}</section>`
}
function home(){
 const r=meta.hero
 const date=new Date(meta.stamp).toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'})
 return `<div class="title"><h1>Scouting overview</h1><span class="stamp">${fmt(meta.count)} players <i></i> ${meta.leagues} leagues <i></i> ${date}</span></div>
 ${hero(r,meta.history)}${forecastBanner()}
 <div class="grid">${[['Top rated','players',meta.top,'TL Index · highest first'],['Hidden Gems','gems',meta.gems,'Ages 16–23 · TL Index']].map(([t,l,rows,sub])=>`<section><div class="line pad"><div><h2>${t}</h2><small>${sub}</small></div><a class="more" href="#${l}">View all</a></div>${table(rows,true)}</section>`).join('')}</div>${note}`
}
function options(values){return values.map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join('')}
function pager(rows,total,page,gems,sort,inlineProfile=false){
 const end=Math.ceil(total/25)
 const controls=`<div class="actions"><button aria-label="Previous page" data-page="${page-1}" ${page?'':'disabled'}>Prev</button> ${page+1} / ${end||1} <button aria-label="Next page" data-page="${page+1}" ${page+1<end?'':'disabled'}>Next</button></div>`
 return `<div class="line pad pages"><div><b>${fmt(total)} players</b> <span class="sort-note">${({5:'Age',6:'TL Index',7:'Model value',8:'Minutes',9:'Peer percentile'})[sort.sort]} ${sort.direction==='asc'?'↑':'↓'}</span></div>
 ${controls}</div>${table(rows,false,gems,page*25,sort)}${end>1?`<div class="line pad pages bottom"><a href="${inlineProfile?'#inline-rankings':'#filters'}" data-top>${inlineProfile?'Back to top':'Back to filters'}</a>${controls}</div>`:''}`
}
function coverageTools(){
 const c=meta.breakdown
 const filters=[['','All profiles',meta.count],['model','TL Index 3.1',c.model],['limited','Partial stats',c.limited],['minutes','Limited evidence',c.minutes],['archive','Archive 2023/24',c.archive],['group','Peer group',c.group]]
 return `<div class="coverage-tools">
 <div class="grade-filters" role="group" aria-label="Rating basis">
 ${filters.map(([key,label,n])=>`<button type="button" data-tier="${key}" aria-pressed="${!key}"><span>${label}</span><b>${fmt(n)}</b></button>`).join('')}</div>
 <div class="budget-bar"><span>Budget</span>${[.8,1,5,10].map(v=>`<button type="button" data-cap="${v}" aria-pressed="false">≤ ${v<1?'€800k':'€'+v+'m'}</button>`).join('')}
 <button class="active-season" id="played" aria-pressed="false" type="button" title="Recorded minutes in 2026/27 or calendar 2026. Excludes the June MLS archive."><i aria-hidden="true"></i><span>Played this season</span></button>
 <button class="export-ratings" type="button" id="export-ratings"><svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/></svg><span>Export results</span> CSV</button></div>
 <small class="cap-hint" id="budget-message" role="status"></small></div>`
}
const lastFilters=new Map()
async function catalog(gems,q,token){
 const mls=!gems&&q==='!mls26'
 const fresh=!gems&&q==='!800k-now'
 const bargain=!gems&&(q==='!800k'||fresh)
 if(mls||bargain)q=''
 const data=gems?await get('gems'):null
 const opts=gems?{roles:[...new Set(data.map(x=>x[4]))].sort(),leagues:[...new Set(data.map(x=>x[3]))].sort()}:await search({type:'options'})
 if(token!==view)return
 if(opts.error)throw Error()
 app.innerHTML=`<div class="line catalog-head"><h1>${gems?'Hidden Gems':'Player explorer'}</h1><button id="refine" aria-expanded="false" aria-controls="extra"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true"><path d="M3 7h3m6 0h9M3 17h9m6 0h3"/><circle cx="9" cy="7" r="3"/><circle cx="15" cy="17" r="3"/></svg>Filters<span id="filter-count"></span></button></div>
 ${gems?'<p class="gem-note">Ages 16–23 · Peer P ranks players of similar age in the same role.</p>':'<p class="gem-note"><a class="more" href="#players/!mls26" id="open-archive">MLS archive · '+fmt(meta.archived)+' players</a> · 9 June 2026</p>'}
 ${!gems&&lastPlayer?`<a class="more reopen" href="${url(lastPlayer[0])}"><span>Reopen profile</span> · ${esc(lastPlayer[1])}</a>`:''}
 <form id="filters"><label class="filter-query">Filter list<input name="q" type="search" enterkeyhint="done" autocomplete="off" value="${esc(q)}" placeholder="Name or club"></label>
 <div id="extra"><label>Role<select name="role"><option value="">All roles</option>${options(opts.roles)}</select></label>
 <label>League<select name="league"><option value="">All leagues</option>${gems?'':'<option value="@MLS">MLS · June archive</option>'}${options(opts.leagues)}</select></label>
 <label>Max age<input name="age" type="number" inputmode="numeric" min="1" placeholder="Any"></label><label>Max price<input name="price" type="text" maxlength="26" inputmode="decimal" placeholder="0.8 / 800k" title="Enter 0.8, 800k or 800000 for €800,000"></label>
 <label>Min minutes<input name="minutes" type="number" inputmode="numeric" min="0" placeholder="Any"></label></div>
 <label class="filter-sort">Sort by<select name="sort"><option value="6">TL Index</option>${gems?'<option value="9">Peer P</option>':''}<option value="7">Value</option><option value="5">Age</option><option value="8">Minutes</option></select></label>
 <button type="button" id="direction" aria-label="Reverse order"></button><button type="button" id="clear">${gems?'Reset':'All ratings'}</button></form>
 ${gems?'':coverageTools()}<div id="chips"></div><section id="results" aria-live="polite"></section>${note}`
 const form=$('filters'),target=$('results'),direction=$('direction')
 const key=location.hash,prev=lastFilters.get(key)
 const toggle=$('refine')
 const setOpen=value=>{
   toggle.setAttribute('aria-expanded',String(value))
   form.classList.toggle('expanded',value)
 }
 toggle.onclick=()=>setOpen(!form.classList.contains('expanded'))
 if(mls&&!prev){form.elements.league.value='@MLS';form.elements.sort.value='8'}
 if(bargain&&!prev)form.elements.price.value='800000'
 let tier=prev?.f.coverage||'',played=prev?.f.played??fresh
 if(prev)for(const [name,value] of Object.entries(prev.f))if(form.elements.namedItem(name))form.elements.namedItem(name).value=value
 let rev=0,dir=prev?.f.direction||'desc'
 async function render(page=0){
   const n=++rev,f={...Object.fromEntries(new FormData(form)),direction:dir},start=page*25
   f.coverage=tier
   f.played=played
   f.budget=TLRanking.amount(f.price)
   const invalid=f.price&&f.budget==null
   form.elements.price.setAttribute('aria-invalid',String(!!invalid))
   if(!gems){
     $('played').setAttribute('aria-pressed',String(played))
     app.querySelectorAll('[data-tier]').forEach(b=>b.setAttribute('aria-pressed',String(tier===b.dataset.tier)))
     app.querySelectorAll('[data-cap]').forEach(b=>b.setAttribute('aria-pressed',String(+b.dataset.cap===f.budget)))
     $('budget-message').textContent=invalid?'Enter 0.8, 800k or 800000 for €800,000':tier==='group'?'Group medians only. No individual ratings.':played?'Recorded minutes in 2026/27 or calendar 2026. Excludes the June MLS archive.':f.budget&&!['0.8','1','5','10'].includes(String(f.budget))?'≤ '+money(f.budget):''
   }
   direction.textContent=dir==='desc'?'↓':'↑'
   direction.title=dir==='desc'?'Highest first':'Lowest first'
   direction.setAttribute('aria-label','Reverse order. '+direction.title)
   const active=[['role',f.role],['league',f.league==='@MLS'?'MLS · June archive':f.league],['age','Age ≤ '+f.age],['minutes',fmt(+f.minutes)+'+ min'],['price',invalid?'Invalid budget':'≤ '+money(f.budget)]].filter(([key])=>f[key])
   $('filter-count').textContent=active.length||''
   $('chips').innerHTML=active.filter(([k])=>k!=='price'||gems||!['0.8','1','5','10'].includes(String(f.budget))).map(([key,label])=>`<button type="button" data-unset="${key}" aria-label="Clear ${esc(label)}">${esc(label)} <span aria-hidden="true">×</span></button>`).join('')
   lastFilters.set(key,{f,page})
   if(lastFilters.size>16)lastFilters.delete(lastFilters.keys().next().value)
   if(data){
     const query=TLRanking.query(f.q)
     const rows=data.filter(r=>TLRanking.matches(r,query,f)).sort(TLRanking.compare(f.sort,dir))
     target.innerHTML=pager(rows.slice(start,start+25),rows.length,page,true,f)
   }else{
     const res=await search({filters:f,q:f.q,start,limit:25})
     if(n===rev&&view===token)target.innerHTML=res.error?'Catalog unavailable':pager(res.rows,res.total,page,false,f)
   }
 }
 if(!gems){
   $('played').onclick=()=>{
     played=!played
     if(played&&['group','archive'].includes(tier))tier=''
     if(played&&form.elements.league.value==='@MLS')form.elements.league.value=''
     render()
   }
   app.querySelectorAll('[data-tier]').forEach(b=>b.onclick=()=>{
     tier=b.dataset.tier
     if(['group','archive'].includes(tier))played=false
     if(tier==='group')form.elements.price.value=''
     render()
   })
   app.querySelectorAll('[data-cap]').forEach(b=>b.onclick=()=>{
     const input=form.elements.price
     input.value=TLRanking.amount(input.value)===+b.dataset.cap?'':String(Math.round(+b.dataset.cap*1e6))
     render()
   })
   $('export-ratings').onclick=async()=>{
     const filters=lastFilters.get(key)?.f
     const result=await search({filters,q:filters.q,limit:meta.count})
     if(result.error||!result.rows.length){notify('No matching players');return}
     January.exportRatings(result.rows,meta.stamp.slice(0,10))
   }
 }
 if(!gems)$('open-archive').onclick=e=>{
   tier='';played=false
   e.preventDefault()
   form.reset()
   form.elements.q.value=''
   form.elements.league.value='@MLS'
   form.elements.sort.value='8'
   dir='desc'
   setOpen(false)
   render()
 }
 $('chips').onclick=e=>{
   const field=e.target.closest('[data-unset]')?.dataset.unset
   if(field){form.elements.namedItem(field).value='';render()}
 }
 const initial=i=>i==='5'?'asc':'desc'
 form.oninput=e=>{if(e.target.name==='league'&&e.target.value==='@MLS')played=false;if(e.target.name==='sort')dir=initial(e.target.value);render()}
 form.onsubmit=e=>{e.preventDefault();document.activeElement?.blur();setOpen(false);form.scrollIntoView({block:'nearest'})}
 direction.onclick=()=>{dir=dir==='asc'?'desc':'asc';render()}
 $('clear').onclick=()=>{tier='';played=false;form.reset();form.elements.q.value='';dir='desc';setOpen(false);render()}
 target.onclick=async e=>{
   if(e.target.closest('[data-top]')){e.preventDefault();form.scrollIntoView({block:'start'});return}
   const b=e.target.closest('button')
   if(!b)return
   const {page,order}=b.dataset
   if(page!=null){await render(+page);target.scrollIntoView({block:'start'})}
   if(order){
     dir=order===form.elements.sort.value?(dir==='asc'?'desc':'asc'):initial(order)
     form.elements.sort.value=order
     await render()
     target.querySelector('[data-order="'+order+'"]')?.focus({preventScroll:true})
   }
 }
 await render(prev?.page||0)
}
const fields=['goals','assists','xg','xa','shots','shots_on_target','key_passes','passes','touches','progressive_carries','progressive_passes','dribbles','tackles','interceptions','recoveries','clearances','blocks','saves','clean_sheets','goals_conceded','goals_prevented','high_claims','runs_out','errors_to_goal','yellow_cards','red_cards']
function denom(s,k,c){
 const basic=['goals','assists'].includes(k)
 if(!c)return s.metricMinutes?.[k]??(basic&&!s.metricMinutes?s.minutes:null)
 if(!basic&&c.advanced_partial_source)return null
 const d=basic?(c.basic_aggregate_metric_minutes??c.basic_metric_minutes):c.advanced_metric_minutes
 return d?.[k]??(c.source==='pl_catalogue'||basic&&!d?s.minutes:null)
}
function rate(s,k,c){
 const n=denom(s,k,c)
 return Number.isFinite(s[k])&&n>0&&n<=s.minutes+.01?s[k]*90/n:null
}
const source=s=>esc(({competition_rollup:'Competition totals',ss_archive:'Sofascore archive',pl_catalogue:'PL Catalogue',pl_catalogue_plus_pitch:'PL Catalogue + PitchAPI',pitchapi_partial:'PitchAPI',fbref_match_log:'FBref',official_club_match_report:'Official club report',verified_multi_source_partial:'Combined sources',historical_appearances:'Transfermarkt archive',asa_mls:'American Soccer Analysis',mls_archive:'MLS · June 2026 archive'})[s]||s?.replaceAll('_',' '))
function stats(d,season,i){
 const c=d.cups[season]?.[i],s=i===-3?d.previous?.[season]:i===-2?d.curated[season]:c?c.stats:d.seasons[season]
 if(c?.source==='pl_catalogue_plus_pitch'&&d.keeper&&season===d.keeper.season&&c.base_as_of?.slice(0,10)===d.keeper.asOf){
   c.advanced_metric_minutes={...c.advanced_metric_minutes,saves:d.keeper.minutes,clean_sheets:d.keeper.minutes}
 }
 if(!s)return '<p>No aggregate for this season. Select a competition.</p>'
 return `<div class="metrics"><div><small>Minutes</small>${fmt(s.minutes)}</div><div><small>Appearances</small>${fmt(s.matches)}</div><div><small>Starting XI</small>${fmt(s.starts)}</div></div>
 <small>${source(c?.source||s.source)} · ${esc((c?.as_of||c?.source_as_of||s.as_of||season)?.slice(0,10))} · ${c?c.is_complete?'Complete':'Limited coverage':s.partial?'Partial coverage':'Season aggregate'} ${c?.reported_clubs?' · '+esc(c.reported_clubs.join(', ')):''}</small>
 ${i===-3?'<p class="scope-summary">Separate league record · '+esc(s.club)+' · '+esc(s.league)+'. This is another view of the same league games. Never add it to season totals.</p>':''}
 ${s.extraFields?.length?'<details class="read-stats"><summary>Additional league statistics</summary><p>Previously missing metrics from the separate league archive use their own minutes. '+s.extraFields.map(label).map(esc).join(', ')+'.</p></details>':''}
 ${s.recovered?'<small>Reconstructed from the listed competitions with recorded minutes. Missing matches or metrics are excluded.</small>':''}
 ${d.keeper&&season===d.season&&i!==-2&&i!==-3&&(!c||c.id===d.domestic)?`<small class="gk-vs">The goalkeeper report above uses its own league snapshot (${fmt(d.keeper.optaMinutes)} minutes). This table uses the selected match feed. Do not add the two totals.</small>`:''}
 ${cupNote(d,season,c,i)}
 ${i===-1&&d.cups[season]?.length>1?`<div class="competition-list">
 <div class="competition-row"><small>Competition</small><small>Min</small><small>G</small><small>A</small></div>
 ${d.cups[season].map((r,i)=>`<button class="competition-row" data-select-cup="${i}"><span>${esc(cupName(r))}</span><b>${fmt(r.stats.minutes)}</b><b>${fmt(r.stats.goals)}</b><b>${fmt(r.stats.assists)}</b></button>`).join('')}</div>`:''}
 ${i!==-2&&i!==-3?fixtureList(d,season,c):''}
 <details class="read-stats"><summary>How to read these totals</summary>
 <p>${Number.isFinite(s.starts)&&s.matches>=s.starts?`Started ${s.starts} of ${s.matches} games. ${s.matches-s.starts} substitute appearances. `:''}Covered minutes count only games where a metric was measured. Per 90 = total × 90 ÷ covered minutes. A dash means the data is missing.</p>
 <p>xG measures the quality of shots. xA measures the chance that a pass leads to a goal. A key pass creates a shot. Starting XI counts games the player began on the pitch.</p></details>
 <table class="stats"><thead><tr><th>Metric</th><th>Total</th><th>Covered min</th><th>Per 90</th></tr></thead><tbody>${fields.filter(k=>s[k]!=null||['goals','assists','xg','xa'].includes(k)).map(k=>`<tr><td>${label(k)}</td><td>${fmt(s[k])}</td><td>${fmt(s[k]==null?null:denom(s,k,c))}</td><td>${fmt(rate(s,k,c))}</td></tr>`).join('')}</tbody></table>`
}
const cupName=c=>({'tm-FIWC':'FIFA World Cup','tm-CGB':'EFL Cup','tm-FAC':'FA Cup','tm-GBCS':'FA Community Shield','tm-CL':'UEFA Champions League','tm-EL':'UEFA Europa League','tm-ECL':'UEFA Conference League','tm-KLUB':'FIFA Club World Cup','tm-DFB':'DFB-Pokal','tm-L1':'Bundesliga','tm-GB1':'Premier League','tm-IT1':'Serie A','tm-FR1':'Ligue 1','tm-ES1':'La Liga'}[c.id]||c.name?.replaceAll('-',' ')||'Competition')
const isWorld=(d,y)=>d.cups[y]?.length>0&&d.cups[y].every(c=>c.id==='tm-FIWC'||/^world[- ]cup$/i.test(c.name))
const seasonLabel=(d,y)=>isWorld(d,y)?'World Cup '+y:d.archive?'Jun 2026':y
function cupNote(d,y,c,i){
 const cups=d.cups[y]||[],extra=cups.find(x=>x.games)
 if(d.archive)return '<p class="scope-summary">MLS through 9 June 2026. Assists count the final pass only. The club shown is the one recorded at that date.</p>'
 if(i===-2||i===-3)return ''
 const common=isWorld(d,y)?'National team · archived matches only.':i===-1&&cups.length?cups.map(x=>esc(cupName(x))).join(' · '):''
 const coverage=i===-1&&!isWorld(d,y)?'Only recorded matches are included. Some cup appearances may be missing.':''
 const log=extra&&(!c||c===extra)?`<details class="cup-log"><summary>EFL Cup · ${extra.games.length} matches</summary>
 ${extra.games.map(([date,opp,min,start,g,a])=>`<div class="line row"><span>${esc(opp)}<small>${esc(date)} · ${start?'Start':'Sub'}</small></span><b>${min} min · ${g} G · ${a} A</b></div>`).join('')}
 <a class="more" target="_blank" rel="noreferrer" href="${esc(extra.source_url)}">FBref match log</a></details>`:''
 const link=c?.minutes_url?`<a class="more" target="_blank" rel="noreferrer" href="${esc(c.minutes_url)}">Minutes provided by FBref</a>`:''
 return `${common?`<div class="scope-summary">${common}</div>`:''}${coverage?`<small>${coverage}</small>`:''}${log}${link}`
}
function fixtureList(d,year,c){
 const games=(c?[c]:(d.cups[year]||[])).flatMap(q=>(q.log||[]).map(entry=>[...entry,cupName(q)]))
 if(!games.length)return ''
 const rows=games.sort(([a],[b])=>b.localeCompare(a))
 return `<details class="games"><summary>Match log · ${rows.length} reports</summary>
 <small>PitchAPI · individual reports only. Season totals can include more games. An unknown opponent is shown by date and competition.</small>
 <div class="fixture"><small>Match</small><small>Min</small><small>G</small><small>A</small><small>xG</small></div>
 ${rows.map(([day,opp,n,g,a,xg,tag])=>`<div class="fixture"><span>${esc(opp||tag)}<small>${esc(day)}${opp?' · '+esc(tag):''}</small></span><b>${fmt(n)}</b><b>${fmt(g)}</b><b>${fmt(a)}</b><b>${fmt(xg)}</b></div>`).join('')}</details>`
}
function benchmarks(d){
 if(!d.reports)return ''
 return `<section class="pad benchmarks">
 <div class="line bench-heading"><h2>Role benchmarks</h2><span>${esc(d.item[4])} · ${d.season}</span></div>
 <label class="scope-field">Compare with<select aria-label="Benchmark group" id="group">${['league','five','cup2','cup3','cup848','all'].filter(k=>d.reports[k]).map(k=>`<option value="${k}" ${k===d.benchScope?'selected':''}>${esc(d.reports[k].caption)}</option>`).join('')}</select></label>
 <div id="group-body">${benchResult(d,d.benchScope)}</div></section>`
}
function benchResult(d,key){
 const view=d.reports[key]
 const best=[...view.rows].sort((a,b)=>b[2]-a[2])
 const top=best[0],pctl=q=>'P'+Math.round(100*q)
 const text=d.archive?'June snapshot only. Players are grouped by broad position.':key==='five'?'Domestic leagues in England, Spain, Germany, Italy and France. Providers can differ.':key==='all'?'Recorded club games for players in '+esc(d.item[3])+'. Competition coverage varies.':key==='league'?'Domestic league only.':'Players in this competition, across all clubs.'
 return `<p class="scope-tip">${text} ${view.cutoff}+ measured minutes per metric.</p>
 <div class="standout"><span>${label(top[0])} / 90</span><strong>${top[6]>1?'Joint ':''}#${top[4]} <small>of ${top[3]} players</small></strong><span>${pctl(top[2])} is the percentile for this metric.</span></div>
 <div class="bar scale-label"><span>Metric · rank</span><b>Per 90</b><span>Percentile</span><b></b></div>
 ${best.map(([k,v,q,n,rank,min,tied])=>`<details class="metric-row"><summary class="bar"><span>${label(k)}<small>${tied>1?'Joint ':''}#${rank} of ${n}</small></span><b>${fmt(v)}</b><meter aria-label="${label(k)} percentile" value="${q}" max="1"></meter><b>${pctl(q)}</b></summary><p>${fmt(min)} measured minutes · ${n-rank-tied+1} below · ${rank-1} above${tied>1?' · '+(tied-1)+' tied':''}. ${pctl(q)} uses the middle of the tied group, including the player.</p></details>`).join('')}
 <small>Tap any row for sample size and minutes. A longer bar means more actions per 90. Rankings require at least 12 players in the same role. ${['all','five'].includes(key)?'Multiple sources':source(view.feed)}${view.at?' · '+esc(view.at):''}</small>`
}
function twins(d){
 const t=d.peer
 if(!t){
   const why={league:'No supported domestic league record for this season.',minutes:'Fewer than 450 minutes recorded in the domestic league.',source:'The league feed lacks comparable individual event data.',pool:'Too few comparable players share six measured metrics.'}
   return `<p>${why[d.peerStatus]||why.pool}</p><small>Requires 450 league minutes, six shared metrics and 12 other players in the same role and source.</small>`
 }
 return `<p>${esc(t.league)} · ${fmt(t.minutes)} min · ${source(t.source)} · ${esc(t.period)}${t.mixed?' · current 2026 and 2026/27 campaigns':''}<br>${t.n} players · ${t.profile.length} shared metrics per 90</p>
 <small>Style similarity · 100% indicates matching statistical profiles.</small>
 ${t.twins.slice(0,5).map(([r,n])=>`<div class="line row twin">${name(r)}<b>${fmt(Math.max(0,100-10*n))}%</b></div>`).join('')}
 <details><summary>Metrics behind the match</summary><small>We compare percentile ranks within the same role. Closer values produce a higher similarity percentage. Overall ratings may differ.</small>
 ${t.profile.slice().sort((a,b)=>b[2]-a[2]).map(([k,v,q])=>`<div class="bar"><span>${label(k)}</span><b>${fmt(v)}</b><meter aria-label="${label(k)} percentile" value="${q}" max="1"></meter><b>P${Math.round(q*100)}</b></div>`).join('')}</details>`
}
// Dated quotes are used only for comparison, separate from the TL calculation.
function asDate(day){
 return new Date(day+'T00:00:00Z').toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'})
}
function priceCitation(d,day){
 const href=d.marketSources?.[day]||'https://github.com/dcaribou/transfermarkt-datasets'
 return `<a class="more" href="${esc(href)}" target="_blank" rel="noreferrer">Price source</a>`
}
function priceNotes(d){
 const v=d.valuation
 if(!v)return ''
 const r=d.item, latest=d.history.at(-1)
 const detail=[
   ['base','Role',esc(r[4])],
   ['league','League',esc(r[3])],
   ['club','Club',esc(r[2])],
   ['performance','TL Index',fmt(r[6])],
   ['age','Age',r[5]==null?'—':fmt(r[5])],
   ['contract','Contract end',esc(v.expiry)],
   ['sample','Minutes',fmt(d.projection?.total??d.adjustment?.total??d.weighted)],
   ['premium','Elite premium',r[4]==='GK'?'GK':null]
 ]
 let total=1
 const breakdown=detail.map(([key,title,hint])=>{
   const n=v.factors[key]
   total*=n
   return `<div class="value-step" role="row"><span role="cell"><span>${title}</span>${hint?`<small>${hint}</small>`:''}</span><span role="cell">${key==='base'?'—':'×'+Number(n.toFixed(4))}</span><b role="cell">${money(total)}</b></div>`
 }).join('')
 const diff=latest?v.amount-latest[1]:null
 const gap=diff===null?'':Math.abs(diff)<.0005?'€0':(diff>0?'+':'−')+money(Math.abs(diff))
 return `<details class="tl-value">
 <summary><span class="tl3-brand">TL Value 2.0</span><span class="value-preview">${money(v.amount)}</span><span>Price breakdown</span><span class="tl3-chevron" aria-hidden="true"></span></summary>
 <div class="value-body">
 <div class="value-context">
 <div class="value-quotes">
 <div><span>Model value</span><strong>${money(v.amount)}</strong><time datetime="${v.asOf}">${asDate(v.asOf)}</time></div>
 ${latest?`<div><span>Transfermarkt</span><strong>${money(latest[1])}</strong><time datetime="${latest[0]}">${asDate(latest[0])}</time></div>`:''}
 </div>
 ${latest?`<div class="value-gap"><span>TL minus Transfermarkt</span><b>${gap}</b></div>`:'<p>No dated valuations available for this player.</p>'}
 <p>Transfermarkt has zero weight in TL Value. The chart shows dated market observations.</p>
 ${v.factors.sample<1?'<p>Under 2,700 recorded minutes, the model reduces the estimate to account for a small sample.</p>':''}
 ${!v.expiry?'<p>Contract length unknown. The contract factor is neutral.</p>':''}
 <div class="value-links"><a class="more" href="#method/value">Valuation formula</a>${latest?priceCitation(d,latest[0]):''}</div>
 </div>
 <div class="value-steps" role="table" aria-label="Price breakdown">
 <div class="value-step value-head" role="row"><span role="columnheader">Input</span><span role="columnheader">Factor</span><span role="columnheader">Subtotal</span></div>
 ${breakdown}
 <div class="value-step value-final" role="row"><strong role="cell">Model value</strong><strong role="cell">${money(v.amount)}</strong></div>
 <small>Displayed amounts and factors are rounded after calculation.</small></div>
 </div></details>`
}
function valueMethod(){
 const curves=meta.priceCurves
 const series=rows=>rows.map(([k,n])=>`<span><b>${esc(k)}</b> ×${n}</span>`).join('')
 return `<h2 id="value-method">TL Value 2.0</h2>
 <p>TL Value multiplies the position base by league, club, performance, age, contract, minutes and elite factors. Transfermarkt prices are displayed separately and carry zero weight. There is no fixed price ceiling.</p>
 <p>These coefficients are modelling assumptions. A transfer fee can differ. The January 2027 forecasts retain the original calculation from 29 December.</p>
 <details class="tl3-levels price-settings" open><summary>Calculation details</summary>
 <h3>Performance factor</h3><p>For index I, the performance factor is (0.65 + (I / 55)^1.9) × min(1, (I / 80)⁴). The additional minutes factor is min(1, √(minutes / 2700)). Minutes cover the same seasons as the index.</p>
 <p>Outfield players gain a smooth premium from ×1 at index 80 to ×2.25 at 95. With t = (I − 80) / 15 limited to the interval from 0 to 1, the factor is 1 + 1.25 × t² × (3 − 2t). Goalkeepers use ×1.</p>
 <h3>Position base in €m</h3><div class="price-chips">${Object.entries(curves.bases).map(([role,n])=>`<span><b>${esc(role)}</b> ${n}</span>`).join('')}</div>
 <h3>League multiplier</h3><div class="price-chips">${series(Object.entries(curves.leagues))}<span>Other leagues · ×1</span></div>
 <h3>Club multiplier</h3><div class="price-chips">${series(Object.entries(curves.clubs))}</div>
 <h3>Age and contract</h3><p>Factors change linearly between these points. Values outside the range use the nearest endpoint. Missing age or contract information has a neutral factor of 1. A contract with only a year is measured to 30 June.</p>
 ${[['field','Outfield age'],['keeper','Goalkeeper age'],['deal','Contract years left']].map(([key,label])=>`<h4>${label}</h4><div class="price-chips">${series(curves[key])}</div>`).join('')}
 </details>`
}

function ratingNotes(d){
 const c=d.adjustment
 if(!c)return ''
 const g=d.keeper,role=d.item[4]
 const row=(title,value,cls='')=>`<div class="tl3-line ${cls}"><span>${title}</span><b>${value}</b></div>`
 const count=k=>c.years.reduce((s,a)=>s+(a[k]||0),0)
 const f=c.finishing
 const output=f?`<div class="tl31-output"><h4>Centre-forward output</h4>
 <div class="tl31-rates">
 <div><span>Recorded tournaments</span><b>${f.goals} <span>G</span> · ${f.assists} <span>A</span></b><small>${fmt(f.minutes)} <span>min played</span></small></div>
 ${f.clMin?`<div><span>Champions League</span><b>${f.clGoals} <span>G</span> · ${f.clAssists} <span>A</span></b><small>${fmt(f.clMin)} <span>min played</span></small></div>`:''}</div>
 <details class="tl3-weights"><summary><span>Output comparison</span></summary>
 <small>Goals + one third of assists per 90, adjusted by competition. Champions League games also count in the three-season sample.</small>
 <div class="tl31-steps"><span></span><span>Recorded tournaments</span>${f.clMin?'<span>Champions League</span>':''}</div>
 ${[['Rate per 90',f.rate.toFixed(3),f.clRate?.toFixed(3)],['Output grade',fmt(f.longScore),fmt(f.clScore)],['Second season by minutes',fmt(f.second),fmt(f.secondCL)],['Weight in this step',fmt(f.longWeight*100)+'%',fmt(f.clWeight*100)+'%']].map(([t,a,b])=>`<div class="tl31-steps"><span>${t}</span><b>${a}</b>${f.clMin?`<b>${b}</b>`:''}</div>`).join('')}
 ${row('Centre-forwards in the reference group',fmt(f.pool))}
 ${row('Average rate per 90',f.mean.toFixed(3))}
 <small>Scoring weights increase with minutes over at least two seasons.</small>
 ${f.clMin?'':'<small>No eligible Champions League minutes. The second adjustment is skipped.</small>'}
 </details></div>`:''
 const seasonRows=c.years.map(a=>{
   const k=g?.history.find(h=>h.season===a.season)
   return `<button type="button" class="tl3-season" data-period="${esc(a.season)}"><b>${esc(a.season)}</b><span>${fmt(a.minutes)}</span>${k?
   `<span>${fmt(k.onTarget)}</span><span>${signed(k.prevented)}</span>`:
   `<span>${fmt(Math.round(a.weight*1000)/10)}%</span><span>${fmt(a.level)}</span><span>${fmt(a.matches)}</span><strong class="tl31-grade" style="--tl-value:${a.grade}%">${a.grade.toFixed(1)}</strong>`}</button>`
 }).join('')
 const drivers=c.drivers?.map(k=>`<span>${esc(label(k))}</span>`).join('')
 const weights=Object.entries(meta.roles[role]||{}).sort((a,b)=>b[1]-a[1]).map(([k,w])=>row(esc(label(k)),w+'%')).join('')
 return `<details class="tl3"><summary><span class="tl3-brand">TL Index 3.1</span>
 <span class="tl3-explain">Why ${c.score}${d.item[11]?'':'*'}?</span><span class="tl3-chevron" aria-hidden="true"></span></summary>
 <div class="tl3-body"><div>
 <h3>${g?'Goalkeeping':'Season breakdown'}</h3>
 <div class="tl3-years ${g?'tl3-gk':'tl31-field'}">
 <div class="tl3-season tl3-label"><span>Season</span><span>Min</span>${g?'<span>Faced</span><span>Prevented</span>':'<span>Weight</span><span>Factor</span><span>Logs</span><span>Grade</span>'}</div>
 ${seasonRows}</div>
 ${g?`<small>Shots on target and goals prevented. Each skill is weighted by its own sample.</small>`:
 `<small>Choose a season to see its statistics. Grade is the role score before adjustments. Logs count matched reports.</small>
 <div class="tl3-facts"><div><b>${fmt(count('opponents'))}</b><span>Rated opponents · games</span></div><div><b>${fmt(count('euro'))}</b><span>UEFA minutes</span></div><div><b>${fmt(count('repeats'))}</b><span>Actions downweighted</span></div></div>`}
 ${c.years.some(a=>a.mixed)?'<small>A small comparison group uses the same position and period across both season calendars.</small>':''}
 ${output}
 ${drivers?`<h4>Strongest signals</h4><div class="tl3-drivers">${drivers}</div>`:''}
 </div><div><h3>From performance to TL Index</h3>
 ${g?row('Keeper score before league factor',fmt(c.base)):row('Weighted season average',fmt(c.seasonal))+row('Variation between seasons',signed(-c.stability))}
 ${!g?row('Minutes and data coverage',signed(-c.reliability)):''}
 ${role==='LB/RB'?row('Attack and defence balance',signed(-c.twoWay)):''}
 ${row('Competition strength',signed(-c.levelDiscount))}
 ${!g?row('Opponent adjustment',signed(c.opponent)):''}
 ${role==='CB'?row('Defensive sample depth',signed(-c.depthCost)):''}
 ${f?row('Scoring across seasons',signed(f.longChange)):''}
 ${f?.clMin?row('Champions League scoring',signed(f.clChange)):''}
 ${row('TL Index · rounded',c.score,'tl3-final')}
 ${d.reasons?.length?`<div class="provisional">* Preliminary rating · ${d.reasons.map(esc).join(' · ')}</div>`:''}
 ${g?'<small>* Keeper ratings are provisional. Skill coverage varies by league.</small>':''}
 ${weights?`<details class="tl3-weights"><summary><span>Role weights</span><b>${esc(role)}</b></summary>${weights}<small>Missing metrics reduce confidence. We use only measured minutes.</small></details>`:''}
 <a href="#method" class="more">Rating method</a>
 </div></div></details>`
}
function seasonTrend(d,seasons){
 const group=(title,keys)=>keys.length?`<section class="pad season-trend"><h2>${title}</h2><small>Recorded matches · some seasons are partial</small>${keys.map(y=>{
   const s=d.seasons[y]||{}
   return `<button type="button" data-period="${esc(y)}"><span>${esc(seasonLabel(d,y))}</span><span>${fmt(s.minutes)} min</span><b>${fmt(s.goals)} G · ${fmt(s.assists)} A</b></button>`
 }).join('')}</section>`:''
 return group('Club seasons',seasons.filter(y=>!isWorld(d,y)))+group('National team',seasons.filter(y=>isWorld(d,y)))
}
const keeperLabels={stopping:'Shot stopping',claiming:'High claims',sweeping:'Sweeping',passing:'Passing',sheets:'Clean sheets',errors:'Error control'}
const signed=n=>Number.isFinite(n)?n===0?'0':(n>0?'+':'')+fmt(n):'—'
const pct=n=>Number.isFinite(n)?fmt(n)+'%':'—'
const measured=(r,key,value)=>r.measured.includes(key)?value:null
function keeperYears(k){
 const lines=[
  ['Minutes',r=>fmt(r.minutes)],
  ['Clean sheets',r=>r.clean+' / '+r.apps],
  ['Goals prevented',r=>signed(measured(r,'stopping',r.prevented))],
  ['Shots faced¹',r=>fmt(measured(r,'stopping',r.onTarget))],
  ['High claims',r=>fmt(measured(r,'claiming',r.claims))],
  ['Sweeper actions',r=>fmt(measured(r,'sweeping',r.sweeps))],
  ['Pass accuracy²',r=>pct(measured(r,'passing',r.passPct))],
  ['Errors to goals',r=>fmt(measured(r,'errors',r.errors))]
 ]
 const tr=(title,render)=>`<div class="gk-row"><span>${title}</span>${k.history.map(r=>`<b>${render(r)}</b>`).join('')}</div>`
 const partial=k.history.flatMap(r=>{
   const missing=[['shotMin','shots'],['actionMin','claims & sweeps'],['passMin','passing']]
     .filter(([key])=>r[key]>0&&r[key]<r.minutes).map(([key,name])=>name+' '+fmt(r[key])+' min')
   return missing.length?[r.season+' · '+missing.join(' · ')]:[]
 })
 return `<section class="pad gk-years"><h2>League seasons</h2>
 <small>${esc(k.league)} only · 450+ minutes per season</small>
 <div class="gk-table" style="--seasons:${k.history.length}">
 ${tr('Season',r=>r.season)}${lines.map(([title,render])=>tr(title,render)).join('')}
 </div>
 <small>¹ ${k.league!=='Premier League'?'Saves plus goals conceded.':'On target, excluding own goals.'} ² Match percentages weighted by minutes. A dash marks missing or insufficient data.</small>
 ${partial.map(p=>`<small>Partial coverage · ${p}</small>`).join('')}
 ${k.minutes!==k.optaMinutes?`<small>${k.season} · ${fmt(k.optaMinutes)} event minutes and ${fmt(k.minutes)} FPL minutes. The sources differ by one minute.</small>`:''}
 </section>`
}
function shotReport(k){
 if(!k)return ''
 const n=k.history.length
 return `<section class="pad goalkeeping">
 <div class="line gk-head"><h2>Goalkeeping</h2><span>#${k.rank} / ${k.peers}</span></div>
 <small>${esc(k.league)} · ${n} ${n===1?'season':'seasons'} · ${fmt(k.totalMinutes)} min · ${esc(k.asOf)}</small>
 <div class="keeper-grid"><div><small>TL Index</small><b>${k.score}*</b></div>
 <div><small>Form / 100</small><b>${k.form}</b></div>
 <div><small>Save rate</small><b>${pct(k.savePct)}</b></div></div>
 <small>Form covers one league season. TL Index uses up to three.</small>
 <small>${k.season} · ${fmt(k.optaMinutes)} min · ${k.saves} saves · ${k.conceded} conceded${k.xgot==null?'':` · ${fmt(k.xgot)} xG on target`}</small>
 <p>${signed(k.prevented)} goals prevented · ${k.clean} clean sheets in ${k.matches} games</p>
 <small>Goals prevented compare shot quality with goals conceded. A positive value means fewer goals conceded than expected.</small>
 ${k.links?`<small><a class="more" rel="noreferrer" target="_blank" href="${esc(k.links[0])}">StatMuse</a> · <a class="more" rel="noreferrer" target="_blank" href="${esc(k.links[1])}">FotMob</a></small>`:''}
 <details><summary>Why ${k.score}*?</summary>
 <div class="line gk-base"><span>Weighted performance</span><b>${signed(k.signal)}</b></div>
 ${Object.entries(k.parts).map(([key,p])=>`<div class="gk-part">
 <span>${keeperLabels[key]} <em>${Math.round(p.weight*100)}%</em></span>
 <i aria-hidden="true"><u class="${p.points<0?'minus':'plus'}" style="width:${Math.min(50,Math.abs(p.points)*1.25)}%"></u></i>
 <b class="${p.points<0?'minus':'plus'}">${p.years?signed(p.points):'—'}</b>
 </div>`).join('')}
 <div class="line gk-result"><span>Keeper rank · #${k.rank} of ${k.peers}</span><b>${k.score}*</b></div>
 <small>This rank places the keeper above roughly ${Math.round(k.percentile)}% of the group. Rank uses the unrounded index after the league adjustment.</small>
 <p>${n===1?'Only one season qualifies. ':''}${k.league!=='Premier League'?'High claims, sweeping and passing lack comparable coverage.':'Pass accuracy is unavailable for '+k.season+'.'} Missing data reduces the weight of the evidence.</p>
 <p>Season form (${k.form}) tracks this season’s shot results and clean sheets. The index and valuation use up to three seasons.</p>
 <small>${k.league!=='Premier League'?'FotMob':'PL Catalogue · FPL Core Insights'} · StatMuse · ${k.asOf}</small>
 <a class="more" href="#method">View calculation &amp; sources</a></details></section>`
}
function pictureMenu(row){
 const owners=[...new Set(Portraits.choices(row).map(t=>t[1]))]
 if(!owners.length)return `<small>ID ${esc(row[0])}</small>`
 const pref=Portraits.preference(row)
 return `<label class="picture-menu"><svg viewBox="0 0 24 24" width="17" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M8 6l1.5-2h5L16 6h4q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V8q0-2 2-2Z"/><circle cx="12" cy="13" r="4"/></svg><select id="photo-choice" aria-label="Player photo">${['',...owners,'none'].map(key=>`<option value="${esc(key)}" ${pref===key?'selected':''}>${key==='none'?'Initials':esc(({'Club portrait':'Club','Local portrait':'Offline','Premier League':'PL online','Wikimedia Commons':'Commons'})[key]||key||'Auto')}</option>`).join('')}</select></label>`
}
function photoCredit(d){
 const p=d.p,parts=[]
 if(d.item[12]?.h)parts.push('<a class="more" href="https://resources.premierleague.com/premierleague25/photos/players/110x140/'+esc(d.item[0])+'.png" rel="noreferrer">Portrait · Premier League 2026/27</a>')
 if(d.credit){
   const [repo,file]=d.credit
   parts.push(`<a class="more" href="https://github.com/${esc(repo)}/blob/HEAD/${esc(file.split('/').map(encodeURIComponent).join('/'))}" rel="noreferrer">Portrait · ${esc(repo)}</a>`)
 }
 if(p.commonsSourcePage?.startsWith('https://commons.wikimedia.org/')&&p.commonsLicenseUrl?.startsWith('https://')){
   parts.push(`<a href="${esc(p.commonsSourcePage)}" rel="noreferrer">Wikimedia Commons · ${esc(p.commonsArtist)}</a> · <a href="${esc(p.commonsLicenseUrl)}" rel="noreferrer">${esc(p.commonsLicense)}</a>`)
 }
 return parts.map(v=>'<small class="credit">'+v+'</small>').join('')
}
let lastPlayer
function bindProfile(r){
 lastPlayer=r
 const toggle=$('toggle-stats'),stats=$('player-statistics'),ratings=$('inline-rankings')
 const sort={sort:'6',direction:'desc'}
 let revision=0
 async function loadPage(page=0){
   const key=++revision
   const res=await search({filters:sort,q:'',start:page*25,limit:25})
   if(!ratings.isConnected||key!==revision)return
   ratings.innerHTML=res.error?'<p class="pad">Catalog unavailable</p>':
     pager(res.rows,res.total,page,false,sort,true)
 }
 ratings.onclick=async e=>{
   const action=e.target.closest('[data-page],[data-order],[data-top]')
   if(!action)return
   e.preventDefault()
   const {order,page}=action.dataset
   if(order){
     sort.direction=order===sort.sort?(sort.direction==='asc'?'desc':'asc'):order==='5'?'asc':'desc'
     sort.sort=order
   }
   if(order||page!=null)await loadPage(+page||0)
   if(!ratings.isConnected||ratings.hidden)return
   ratings.scrollIntoView({block:'start'})
   if(order)ratings.querySelector('[data-order="'+order+'"]')?.focus({preventScroll:true})
 }
 toggle.onclick=()=>{
   const expanded=stats.hidden
   stats.hidden=!expanded
   toggle.setAttribute('aria-expanded',String(expanded))
   toggle.querySelector('span').textContent=expanded?'Collapse stats':'Show stats'
   ratings.hidden=expanded
   if(!expanded&&!ratings.childElementCount)loadPage()
   if(!expanded||stats.getBoundingClientRect().top<60)(expanded?stats:ratings).scrollIntoView({block:'start'})
 }
}
function profile(d){
 const r=d.item,p=d.p,id=r[0],seasons=[...new Set([...Object.keys(d.seasons),...Object.keys(d.cups),...Object.keys(d.curated),...Object.keys(d.previous||{})])].sort().reverse()
 const status=p.status||p.careerStatus||(/^(free agent|without club)$/i.test(p.team)?'Free agent':/^retired$/i.test(p.team)?'Retired':p.clubSource&&p.clubSourceAsOf&&Date.parse(meta.stamp)-Date.parse(p.clubSourceAsOf)>=0&&Date.parse(meta.stamp)-Date.parse(p.clubSourceAsOf)<46*86400000?'Recent club evidence':'Unconfirmed')
 const crumb=backTo?.label||'Player explorer'
 app.innerHTML=`<div class="line breadcrumb"><a class="more" data-return href="${esc(backTo?.hash||'#players')}">Back to ${esc(crumb)}</a>${pictureMenu(r)}</div>${hero(r,d.history,d)}
 <div class="profile-switch"><button id="toggle-stats" aria-expanded="true" aria-controls="player-statistics inline-rankings"><svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="m6 15 6-6 6 6"/></svg><span>Collapse stats</span></button>
 <a href="#players" data-all-ratings class="more">All ratings<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 17h4M3 12h9M3 7h16M17 12l4 4-4 4"/></svg></a></div>
 <section id="inline-rankings" aria-label="All ratings" aria-live="polite" hidden>Loading…</section>
 <div id="player-statistics">${supplement(d)}${ratingNotes(d)}${priceNotes(d)}${forecastBanner(r,d.forecast)}
 <div class="grid"><div>${shotReport(d.keeper)}<section class="pad"><h2>Performance</h2><div class="selectors"><select id="season" aria-label="Season">${seasons.map(y=>`<option value="${esc(y)}">${esc(seasonLabel(d,y))}</option>`).join('')}</select><select id="cup" aria-label="Competition"></select></div><div id="stats"></div></section></div>
 <div><section class="pad"><h2>Evidence</h2>
 <p>${r[13]?kindName(r):d.keeper?`Provisional goalkeeper index · ${fmt(d.keeper.totalMinutes)} ${esc(d.keeper.league)} minutes · ${d.keeper.asOf}`:`${r[11]?'Measured index':'Provisional index'} · ${fmt(d.coverage)}% metric coverage<br>${fmt(d.weighted)} minutes in the rating`}</p>
 ${d.archiveKeeper?`<p>Archive goalkeeper grade · ${fmt(d.archiveKeeper.minutes)} minutes in the last two completed league seasons. Based on goals prevented per shot, errors and clean sheets. ${d.archiveKeeper.peers} keepers in the latest league comparison.</p>`:''}
 ${r[13]?'<small>See the data basis above. Market prices do not enter the index or the estimate.</small>':''}
 <p>${esc(status)}${p.height?' · '+esc(p.height)+' cm':''}${p.foot?' · '+esc(p.foot)+' foot':''}</p>
 ${d.gem?`<p class="peer-summary"><b>P${d.gem[0]}</b> · Scouting percentile among ${fmt(d.gem[1])} young players in the same role.<small>A higher percentile means a stronger position within this group. ${r[6]!=null?'The separate TL Index is '+r[6]+' out of 100.':''}</small></p>`:''}
 ${d.archive?`<a class="more" href="https://github.com/Leomgama/mls-2026-scout-report" rel="noreferrer">MLS season archive</a>`:`<p>Club · ${source(p.clubSource||p.origin)} · ${esc(p.clubSourceAsOf||p.teamArchiveAsOf||p.archive_as_of)}<br>Contract · ${esc(p.contractUntilCurrent||p.contractThroughYear||d.valuation?.expiry)} · ${source(p.contractSource)} · ${esc(p.contractSourceAsOf?.slice(0,10))}</p>`}
 <small class="credit" id="portrait-source" aria-live="polite"></small>
 ${photoCredit(d)}<small class="credit">ID ${esc(id)}</small>
 ${d.history.length?`<details class="price-archive"><summary>Dated market observations</summary>${[...d.history].reverse().map(([day,v])=>`<div class="line row"><time datetime="${day}">${asDate(day)}</time>${d.marketSources?.[day]?priceCitation(d,day):''}<b>${money(v)}</b></div>`).join('')}<a class="more" href="https://github.com/dcaribou/transfermarkt-datasets" target="_blank" rel="noreferrer">Transfermarkt archive · dcaribou</a></details>`:''}</section>
 ${d.keeper?keeperYears(d.keeper):''}${benchmarks(d)}
 ${d.transfers.length?`<section class="pad"><h2>Verified transfers</h2>${d.transfers.map(t=>`<p>${esc(t.date)} · ${esc(t.from_club)} → ${esc(t.to_club)}<br>${t.official_source?.startsWith('https://')?`<a class="more" rel="noreferrer" href="${esc(t.official_source)}">Club announcement</a>`:''}</p>`).join('')}</section>`:''}
 ${(d.keeper||d.archive&&r[4]==='GK')&&!d.peer?'':`<section class="pad"><h2>Statistical Twins</h2>${twins(d)}</section>`}
 ${d.keeper||d.archive?'':seasonTrend(d,seasons)}</div></div>${note}</div>`
 bindProfile(r)
 const photo=$('photo-choice')
 if(photo)photo.onchange=()=>{
    const ok=Portraits.choose(r,photo.value)
    $('portrait-source').textContent=photo.value==='none'?'Initials': 'No image available yet'
    app.querySelector('.portrait').outerHTML=face(r,true)
    notify(ok?'Photo preference saved':'Photo changed for this session')
 }
 if(!seasons.length){app.querySelector('.selectors').hidden=true;$('stats').innerHTML='<p>No verified appearances in this snapshot. The absence of match records does not establish zero minutes.</p>';return}
 const season=$('season'),cup=$('cup')
 const latest=seasons.find(y=>d.seasons[y]?.minutes>0&&!isWorld(d,y))
 if(latest)season.value=latest
 else if(seasons.includes(d.season))season.value=d.season
 const group=$('group')
 $('stats').onclick=e=>{const el=e.target.closest('[data-select-cup]');if(el){cup.value=el.dataset.selectCup;cup.onchange()}}
 if(group)group.onchange=()=>$('group-body').innerHTML=benchResult(d,group.value)
 cup.onchange=()=>{
   $('stats').innerHTML=stats(d,season.value,+cup.value)
   if(!group)return
   if(+cup.value===-3){$('group-body').innerHTML='<p>League benchmarks on this page cover the current season. Pick a group above to view those results.</p>';return}
   const c=d.cups[season.value]?.[+cup.value]
   const key=c&&c.id===d.domestic?'league':c?'cup'+c.id:'all'
   const next=season.value===d.season&&d.reports[key]?key:d.benchScope
   group.value=next
   group.onchange()
   if(season.value!==d.season||c&&!d.reports[key])$('group-body').insertAdjacentHTML('afterbegin','<small class="not-sampled">No like-for-like group for that selection. Showing the labelled current group.</small>')
 }
 season.onchange=()=>{
 cup.innerHTML='<option value="-1">All competitions</option>'+(d.cups[season.value]||[]).map((c,i)=>`<option value="${i}">${esc(cupName(c))}</option>`).join('')
 if(d.previous?.[season.value])cup.insertAdjacentHTML('beforeend','<option value="-3">'+esc(d.previous[season.value].league)+' · Sofa archive</option>')
 if(d.curated[season.value])cup.insertAdjacentHTML('beforeend','<option value="-2">Curated archive · separate</option>')
 if(!d.seasons[season.value]||isWorld(d,season.value)){cup.options[0].remove();cup.selectedIndex=0}
 if(d.archive){cup.options[0].remove();season.disabled=true;cup.disabled=true}
 cup.onchange()
 }
 season.onchange()
 if(group&&season.value===d.season){group.value=d.benchScope;group.onchange()}
 app.querySelectorAll('[data-period]').forEach(b=>b.onclick=()=>{
   season.value=b.dataset.period
   season.onchange()
   season.closest('section').scrollIntoView({block:'start'})
   season.focus({preventScroll:true})
 })
}
function picker(input,box,compare){
 let rev=0,highlight=-1
 const choices=()=>[...box.querySelectorAll(compare?'[data-add]':'a.who')]
 input.oninput=async()=>{
   const q=input.value.trim(),n=++rev
   highlight=-1
   box.hidden=!q
   box.replaceChildren()
   if(!q)return
   box.textContent='Searching…'
   const res=await search({q})
   if(n!==rev||!input.isConnected)return
   box.innerHTML=res.error?'Search unavailable':res.rows.map(r=>`<div class="line row">${name(r,r[2]+' · '+r[4],byGroup(r)?estimateLabel(r):'')}${compare?`<button data-add="${esc(r[0])}">Add</button>`:`<span class="quick-price">${score(r)}<small>${money(TLRanking.price(r))}</small></span>`}</div>`).join('')||'No matches'
   if(!compare&&res.total>res.rows?.length)box.insertAdjacentHTML('beforeend',`<a class="more all-hits" href="#players/${esc(encodeURIComponent(q))}">All ${fmt(res.total)} players</a>`)
 }
 input.onfocus=()=>{if(input.value.trim())input.oninput()}
 input.onkeydown=e=>{
   if(e.isComposing)return
   if(e.key==='Escape'){box.hidden=true;input.blur();closeQuick();return}
   if(box.hidden)return
   const links=choices()
   if(!links.length)return
   if(e.key==='ArrowDown'||e.key==='ArrowUp'){
     e.preventDefault()
     const step=e.key==='ArrowDown'?1:-1
     highlight=highlight<0?(step===1?0:links.length-1):(highlight+step+links.length)%links.length
     links.forEach((l,i)=>l.closest('.row').classList.toggle('highlight',i===highlight))
     links[highlight].scrollIntoView({block:'nearest'})
   }else if(e.key==='Enter'&&(highlight>=0||compare||links.length===1)){
     e.preventDefault()
     links[Math.max(0,highlight)]?.click()
   }
 }
}

function keeperDuel(a,b){
 const pair=[a,b]
 const row=(title,read,render=fmt)=>{
   const [x,y]=pair.map(read).map(v=>Number.isFinite(v)?v:null)
   if(x==null&&y==null)return ''
   const w=Math.max(Math.abs(x||0),Math.abs(y||0))
   const bar=v=>`<i style="width:${v==null||w===0?0:Math.abs(v)*100/w}%"></i>`
   return `<div class="duel"><b>${render(x)}</b><span>${title}</span><b>${render(y)}</b>${x>=0&&y>=0&&x!=null&&y!=null&&render!==signed&&title!=='Keeper rank'?bar(x)+bar(y):''}</div>`
 }
 const names=title=>`<div class="duel gk-names"><b>${esc(a.item[1])}</b><small>${title}</small><b>${esc(b.item[1])}</b></div>`
 return `<section class="pad keeper-duel"><h2>Goalkeepers</h2>
 <p>${[...new Set(pair.map(d=>d.keeper.league))].map(esc).join(' / ')} · Up to three seasons · Provisional ratings</p>
 ${barInfo}
 ${names('Overall')}
 ${row('TL Index',d=>d.keeper.score)}
 ${row('Model value',d=>d.estimate,money)}
 ${row('Seasons',d=>d.keeper.history.length)}
 ${row('Minutes',d=>d.keeper.totalMinutes)}
 ${row('Keeper rank',d=>d.keeper.rank,v=>'#'+v)}
 ${names('Performance')}
 ${Object.entries(keeperLabels).map(([key,label])=>row(label,d=>{
    const part=d.keeper.parts[key]
    return part.years?part.points:null
 },signed)).join('')}
 ${row('Weighted total',d=>d.keeper.signal,signed)}
 <small>We rank ${a.keeper.peers} keepers by the unrounded index after the league adjustment. A dash means insufficient data.</small>
 ${names(a.keeper.season)}
 ${row('Season form',d=>d.keeper.form)}
 ${row('Event minutes',d=>d.keeper.optaMinutes)}
 ${row('Save rate',d=>d.keeper.savePct,pct)}
 ${row('Goals prevented',d=>d.keeper.prevented,signed)}
 ${row('Clean sheets',d=>d.keeper.clean)}
 ${row('Errors to goals',d=>d.keeper.history[0].errors)}
 ${row('High claims /90',d=>90*d.keeper.history[0].claims/d.keeper.history[0].actionMin)}
 ${row('Sweeping /90',d=>90*d.keeper.history[0].sweeps/d.keeper.history[0].actionMin)}
 </section>`
}
const barInfo='<small class="bar-help">Each row has its own scale. The larger value fills the bar. Half its value fills half the bar. Missing data (—) hides both bars. A zero is a measured result.</small>'
function duelStats(ds,scope){
 const pair=ds.map(d=>{
   const c=scope==='all'?null:d.cups[d.season]?.find(c=>String(c.id)===scope)
   return {d,c,s:c?.stats||d.seasons[d.season]||{}}
 })
 return ['Index','Model','Minutes',...fields].map(k=>{
   const per90=fields.includes(k)
   const vals=pair.map(({d,c,s})=>k==='Index'?TLRanking.grade(d.item):k==='Model'?TLRanking.price(d.item):k==='Minutes'?s.minutes:rate(s,k,c))
   if(vals.every(v=>v==null))return ''
   const max=Math.max(...vals)
   const both=vals.every(Number.isFinite)&&max>0&&(!['Index','Model'].includes(k)||ds.every(d=>!byGroup(d.item)))
   const render=k==='Model'?money:fmt
   const cell=i=>{
     const {s,c}=pair[i]
     if(!per90)return `<b>${k!=='Minutes'&&pair[i].d.item[13]?'≈':''}${render(vals[i])}${k!=='Minutes'&&pair[i].d.item[13]?`<small>${kindName(pair[i].d.item)}</small>`:''}</b>`
     const desc=vals[i]!=null?fmt(s[k])+' in '+fmt(denom(s,k,c))+' min':Number.isFinite(s[k])?fmt(s[k])+' · minutes missing':'No data'
     return `<b>${render(vals[i])}<small>${desc}</small></b>`
   }
   const bars=both?vals.map(v=>`<i style="width:${100*v/max}%"></i>`).join(''):''
   return `<div class="duel" data-metric="${esc(k)}">${cell(0)}<span>${label(k)}${per90?' /90':''}</span>${cell(1)}${bars}</div>`
 }).join('')
}
function fieldDuel(ds){
 const [a,b]=ds,shared=(a.cups[a.season]||[]).filter(c=>b.cups[b.season]?.some(other=>other.id===c.id))
 return `<section class="pad field-duel"><div class="line compare-heading"><h2>Head to head</h2>
 ${shared.length?`<select id="compare-cup" aria-label="Compare by competition"><option value="all">All recorded matches</option>${shared.map(c=>`<option value="${esc(c.id)}">${esc(cupName(c))}</option>`).join('')}</select>`:''}</div>
 <p>${esc(seasonLabel(a,a.season))} vs ${esc(seasonLabel(b,b.season))} · ${a.item[4]===b.item[4]?'Same role':'Different roles'}</p>
 ${barInfo}<small>Rates use measured minutes for each metric. Index and value cover the full profile.</small>
 <div class="duel gk-names"><b>${esc(a.item[1])}</b><small>${ds.some(d=>d.archive)?'Partial periods':'Current season'}</small><b>${esc(b.item[1])}</b></div>
 <div id="duel-data">${duelStats(ds,'all')}</div></section>`
}
function compare(ds){
 const [a,b]=ds
 app.innerHTML=`<h1>Compare players</h1><div class="pick"><input type="search" autocomplete="off" enterkeyhint="done" id="find" aria-label="Add a player" placeholder="Search for a player to add…"><div id="list" hidden></div></div>
 <div class="grid compare-picks">${[0,1].map(i=>ds[i]?`<section class="pad line">${name(ds[i].item)}<button data-remove="${i}">Remove</button></section>`: ('<button class="pick-empty" data-pick>＋ Add '+(i?'second':'first')+' player</button>')).join('')}</div>
 ${a?.keeper&&b?.keeper?keeperDuel(a,b):b?fieldDuel(ds):'<p>Select two profiles to compare their current season rates.</p>'}`
 if($('compare-cup'))$('compare-cup').onchange=e=>$('duel-data').innerHTML=duelStats(ds,e.target.value)
 picker($('find'),$('list'),true)
 app.querySelectorAll('[data-pick]').forEach(b=>b.onclick=()=>$('find').focus())
}
const method=`<h1>About the data</h1><section class="pad prose"><h2>TL Index 3.1</h2>
<p>The index measures sporting performance on a common scale. A player’s name, salary and market price do not enter the score. An asterisk means limited evidence or an estimated role. Peer estimates stay outside the rankings.</p>
<h3>Three seasons</h3>
<p>The starting weights are 50% for 2026/27, 32% for 2025/26 and 18% for 2024/25. Calendar leagues use 2026, 2025 and 2024. Outfield weights are multiplied by the square root of the share of 1,200 minutes this season or 2,400 in a previous one, capped at 100%. We rescale the available seasons to 100%. Small samples and missing seasons pull the rating towards 61.</p>
<p>Outfield players need at least 180 minutes with usable role data across the window. We use the minutes recorded for each metric. Missing statistics are left out. A small or incomplete sample can still produce a provisional index.</p>
<h3>Different roles, one scale</h3>
<p>Each season gets its own role grade before the seasons are combined. We compare rates per 90 against at least 12 players in the same role with 450 measured minutes per metric. With at least 15 players in the league we also use the local comparison. A small calendar group can use both calendars for the same period.</p>
<p>Each season starts at 67 for average performance. A standard deviation is worth 11.25 points. Above 87 the curve gradually flattens towards 99. We average the season grades using their minute-adjusted weights, then subtract 22% of their weighted standard deviation. This limits the effect of one exceptional year.</p>
<p>Centre-backs and defensive midfielders get limited credit for high action counts. Full-backs need both defensive and attacking contributions. The Champions League participation coefficient for centre-backs fell from 0.52 to 0.25. Forwards and attacking midfielders no longer receive this automatic credit for minutes. Their match actions still count.</p>
<p>For centre-backs up to 35% of the points above 65 depend on the depth of the evidence. Depth combines minutes in each of the three seasons, capped at 1,200 per season, with the share of role metrics available, capped at 85%. Missing seasons reduce confidence. There are no position quotas.</p>
<h3>How centre-forwards are rated</h3>
<p>Two comparisons refine the role grade. First we measure sustained output across the three seasons. In each competition we multiply goals plus one third of assists by its strength factor, then divide the sum by measured minutes and multiply by 90. We use competition totals only when goals and assists cover the same minutes.</p>
<p>Then we compare Champions League output separately. The same games also contribute to the overall record. This gives scoring in the Champions League extra weight. Both rates use the same reference distribution of centre-forwards with at least 1,800 minutes and the same grading curve.</p>
<p>Each step moves the previous score towards the new grade by up to 30% of the difference. The weight grows from zero at 1,800 minutes to full at 3,600 overall, and from 450 to 2,160 in the Champions League. Full weight also requires at least 900 minutes in a second season overall or 450 in a second Champions League season. Limited samples reduce the weights. A single season produces no extra adjustment.</p>
<p>The two comparisons only apply across multiple seasons. Without Champions League minutes, the second adjustment is zero. The January forecasts remain fixed as of 29 December 2026.</p>
<h3>Leagues and opponents</h3>
<p>The competition factor applies to the part of the role grade above 55. Competition factors are weighted by minutes within a season. We use 1.00 for the Champions League, 0.90 for the Europa League, 0.78 for the Conference League and 0.76 for remaining cup minutes. If no split is available we use the listed league. These are model assumptions.</p>
<details class="tl3-levels"><summary>League factors</summary><div id="tl3-level-list"></div></details>
<p>A verified opponent can raise the factor by up to 0.07 for those minutes only. We use the five-year UEFA club coefficient dated 3 July 2026 for games on or after that date. Earlier games and unverified opponents receive only the tournament factor.</p>
<p>In the role calculation, from six verified reports covering at least 75% of tournament minutes, each goal after the first in a match and each repeat assist count at 65%. With complete matching logs, the same rule applies above 11 recoveries, 4 interceptions, 10 clearances, 6 shots, 5 key passes, 6 tackles, 6 dribbles or 4 blocks in one game. The statistics tab keeps the original totals.</p>
<h2>Goalkeepers</h2>
<p>Keepers are compared within each domestic league and season. A metric needs at least 450 measured minutes and 12 peers. We use shot stopping (32%), high claims (16%), sweeping (10%), passing (20%), clean sheets (12%) and error control (10%). Only the English data supplies comparable claims, sweeping and passing.</p>
<p>We measure goals prevented per shot on target. The same 50%, 32% and 18% starting weights depend on shots faced up to 120 per season for shot stopping, and minutes up to 2,700 for other skills. Limited samples reduce confidence. The weighted total divided by 21 enters the common scale before the league adjustment. Season form is shown separately.</p>
<h3>Keeper sources</h3><p>English shot data through gameweek 15 comes from <a class="more" href="https://github.com/oladeeayo/pl-catalogue" rel="noreferrer">PL Catalogue</a> for non-commercial use. Additional match data comes from <a class="more" href="https://github.com/olbauday/FPL-Core-Insights" rel="noreferrer">FPL Core Insights</a>. <a class="more" href="https://www.statmuse.com/fc/ask/most-saves-made-by-goalkeepers?l=laliga" rel="noreferrer">StatMuse</a> provides error counts in both leagues and Spanish league totals. Spanish goals prevented come from <a class="more" href="https://www.fotmob.com/leagues/87/stats/season/38843/players/_goals_prevented/laliga" rel="noreferrer">FotMob</a>. The Spanish snapshot includes 2024/25, 2025/26 and partial 2026/27 records checked on 22 December. For the three additional leagues the tables were checked on 26 December. Records use matching goals conceded between StatMuse and FotMob before entering a league cohort. The profile links to both sources. Provider totals can update at different times.</p>
<h2>January 2027</h2><p><a class="more" href="#january">Transfer window</a> keeps the 29 December snapshot. The model is experimental. A score can rely on earlier seasons when current minutes are missing. A transfer fee can also reflect contractual circumstances, timing and bonuses. Enter fixed fees only in euros. The mean absolute error counts only sourced, confirmed permanent fees first announced after the snapshot. Reports and reference estimates are excluded.</p><p>In the December forecast archive, profiles without a TL estimate display a dated market observation when available. Otherwise the value is the median archived price of the 21 nearest available players. A peer index is the median TL Index of 21 rated players. Candidates share a position group and are ranked by competition strength, league, specific role and available age and minutes. These figures are group references. A separate GK archive grade uses the three available keeper components and requires 450 minutes in 2025/26.</p>
<h3>Historical league coverage</h3><p>For 2024/25 and 2025/26, <a class="more" href="https://github.com/m-mahadi/top5-football-dataset" rel="noreferrer">Sofascore records via the top-five dataset</a> use a matching provider ID and birth year. Single-club records must agree on goals and appearances within one match. They can supply missing event fields with their own minute counts, without adding appearances or changing existing totals. The competition selector keeps the separate record available.</p>
${coverageText}<div id="value-method-host"></div>
<h2>Coverage</h2><p>Current data may be partial. Rates use measured minutes for each metric. Season totals include verified additions for the English League Cup and Community Shield. Individual match logs appear in Performance. Advanced metrics keep their original measured minutes. Competition rows are separate views and must not be added to the aggregate. Calendar leagues use 2026, others 2026/27. An observed club does not prove current registration.</p>
<h3>MLS archive</h3><p>The <a class="more" href="#players/!mls26">June archive</a> covers the 2026 regular season through 9 June. Data from MLS and Opta via the <a class="more" href="https://github.com/Leomgama/mls-2026-scout-report" rel="noreferrer">Leomgama educational dataset</a>. Assists are primary assists. We exclude potential duplicate names and keep a separate comparison group for the archive. FW, MF and DF denote forwards, midfielders and defenders. The archive does not affect the ratings of existing players.</p>
<h2>Scouting</h2><p>Hidden Gems uses the original young-player percentile among reliable players aged up to 25 within four years of age and the same role. The list covers ages 16–23 and opens in descending TL Index order. At equal scores, minutes come first, then name and ID. Use Peer P to rank prospects against their own age and role groups. For Statistical Twins we use the same domestic data source and role. For PL Catalogue we use the common provider snapshot before later match updates. A small pool can include current campaigns from both calendars, marked in the profile. Statistical Twins shows 100 × (1 − the root mean square difference in percentile ranks). Similarity does not predict future performance.</p>
<h2>Sources & privacy</h2><p>Research snapshot including PitchAPI, PL Catalogue, American Soccer Analysis and historical Transfermarkt data via dcaribou. Commercial permissions have not been established. Online photos may send your IP and the requested image ID to Premier League, FotMob, ESPN, Sofascore, PitchAPI, Wikimedia or club image providers (Liverpool, PSG, Bayern, Real Madrid). For known transfers a face-only archive crop is used while a current portrait loads. Provider photos may be older than the team listing. External requests omit the referring page. Player ID links use the CC0 <a class="more" href="https://github.com/MaTriXy/reep-football-entity-register" rel="noreferrer">Wikidata register</a>. Credits for local and Commons images are on player profiles. Favorites, comparison and photo preferences stay in this browser.</p><label class="privacy"><input type="checkbox" id="photos"> Load external player photos</label><p>Local portraits stay available offline.</p><button id="erase">Clear saved IDs</button></section>`
const sections={january:'January 2027',home:'Overview',players:'Player explorer',gems:'Hidden Gems',saved:'Favorites',compare:'Compare',method:'About the data'}
let currentHash='',backTo,topBeforeRoute=0
// Keep query, page and reading position when returning from a profile.
if('scrollRestoration' in history)history.scrollRestoration='manual'
window.addEventListener('scroll',()=>{if(app.dataset.ready)topBeforeRoute=scrollY},{passive:true})
function closeQuick(){
 $('hits').hidden=true
 $('quick').classList.remove('open')
 $('cancel').hidden=true
 $('query').blur()
}
async function route(){
 const token=++view
 clearTimeout(toastTimer);$('toast').textContent=''
 delete app.dataset.ready
 closeQuick();$('query').value=''
 const [page,arg='']=(location.hash.slice(1)||'home').split('/')
 $('query').placeholder=['players','gems','compare'].includes(page)?'Quick search':'Player or club'
 const hash=location.hash||'#home',from=currentHash.slice(1).split('/')[0]
 let restore=0
 if(page==='player'&&sections[from]){
   try{history.replaceState({returnHash:currentHash},'')}catch{}
   backTo={hash:currentHash,label:sections[from],top:topBeforeRoute,expanded:$('filters')?.classList.contains('expanded')}
 }else if(page!=='player' && from==='player' && backTo?.hash===hash){
   restore=backTo.top
 }else if(hash===currentHash&&['saved','method'].includes(page))restore=topBeforeRoute
 currentHash=hash
 topBeforeRoute=0
 document.querySelectorAll('nav a').forEach(a=>{
   const active=a.hash==='#'+(page==='player'?'players':page)
   a.classList.toggle('active',active)
   if(active)a.setAttribute('aria-current','page')
   else a.removeAttribute('aria-current')
 })
 app.innerHTML='<p>Loading…</p>';window.scrollTo(0,0)
 try{
 const id=decodeURIComponent(arg)
 const [overview,result]=await Promise.all([get('overview'),page==='january'?Promise.all([get('window'),get('index')]):page==='player'?detail(id):page==='compare'?Promise.all(pair.map(detail)):page==='saved'?(saved.length?(await get('index')).filter(r=>saved.includes(r[0])).sort(TLRanking.compare()):[]):null])
 if(view!==token)return
 meta=overview
 if(page==='january')January.render(result[0],id,result[1])
 else if(page==='player')profile(result)
 else if(page==='players'||page==='gems')await catalog(page==='gems',id,token)
 else if(page==='compare')compare(result)
 else if(page==='saved'){app.innerHTML='<h1>Favorites</h1><section>'+(result.length?table(result):'<p class="empty">Use ☆ to save players on this device. <a class="more" href="#players">Explore players</a></p>')+'</section>';LocalTransfer.bind()}
 else if(page==='method'){
   app.innerHTML=method
   $('value-method-host').innerHTML=valueMethod()
   if(id==='estimates')requestAnimationFrame(()=>$('estimates')?.scrollIntoView({block:'start'}))
   if(id==='value')requestAnimationFrame(()=>$('value-method')?.scrollIntoView({block:'start'}))
   $('tl3-level-list').innerHTML=Object.entries(meta.strength).sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0])).map(([l,w])=>`<div class="tl3-line"><span>${esc(l)}</span><b>${w.toFixed(2)}</b></div>`).join('')
   $('photos').checked=Portraits.enabled
   $('photos').onchange=e=>{Portraits.enabled=e.target.checked;notify('Photo preference saved')}
 }
 else app.innerHTML=home()
 if(token===view){
   if(from==='player'&&backTo?.hash===hash&&backTo?.expanded)$('refine')?.click()
   if(page!=='player')backTo=null
   MarketChart.bind(app)
   app.dataset.ready=page
   TLLanguage.title(page==='player'?result.item[1]:sections[page]||'Overview')
   if(restore)window.scrollTo(0,restore)
   topBeforeRoute=scrollY
   performance.mark('ready-'+page)
 }
 }catch(e){if(token===view)app.innerHTML='<p>Unable to load this view. <a href="#home">Back to overview</a></p>';console.error(e)}
}
document.addEventListener('click',e=>{
 if(!e.target.closest('#quick')||e.target.closest('#hits a'))closeQuick()
 if(!e.target.closest('.pick')&&!e.target.closest('[data-pick]')&&$('list'))$('list').hidden=true
 const link=e.target.closest('a')
 if(link?.hasAttribute('data-all-ratings')&&!e.ctrlKey&&!e.metaKey){
   lastFilters.delete('#players')
   backTo=null
 }
 if(link?.matches('#hits a.who')&&link.hash===location.hash){
   if($('player-statistics')?.hidden)$('toggle-stats').click()
   $('query').value=''
   window.scrollTo(0,0)
 }
 if(link?.hasAttribute('data-return')&&backTo&&!e.metaKey&&!e.ctrlKey){
   // Several related profiles can be explored in sequence.
   if(history.state?.returnHash===link.hash){e.preventDefault();history.back();return}
 }
 if(link?.matches('nav a,.brand')&&link.hash===location.hash)window.scrollTo(0,0)
 const b=e.target.closest('button')
 if(!b)return
 const {save,add,remove}=b.dataset
 if(save){
 saved=saved.includes(save)?saved.filter(x=>x!==save):[...saved,save];persist()
 b.setAttribute('aria-pressed',String(saved.includes(save)))
 notify(saved.includes(save)?'Added to favorites':'Removed from favorites')
 if(location.hash==='#saved')route()
 }else if(add){
 if(pair.includes(add)){
   if(location.hash!=='#compare')location.hash='compare'
   else notify('Already selected')
   return
 }
 if(pair.length===2){notify('Remove a player to change this comparison');location.hash='compare';return}
 pair.push(add);persist()
 if(location.hash==='#compare')route();else location.hash='compare'
 }else if(remove!=null){pair.splice(+remove,1);persist();route()}
 else if(b.id==='erase'){saved=[];pair=[];persist();notify('Saved IDs cleared')}
})
picker($('query'),$('hits'),false)
$('query').addEventListener('focus',()=>{$('quick').classList.add('open');$('cancel').hidden=false})
$('cancel').onclick=()=>{$('query').value='';closeQuick()}
$('quick').onsubmit=e=>{
 e.preventDefault()
 const hash='#players/'+encodeURIComponent($('query').value.trim())
 closeQuick()
 lastFilters.delete(hash)
 if(location.hash===hash)route()
 else location.hash=hash
}
document.onkeydown=e=>{
 if(e.key==='Escape'&&!e.defaultPrevented&&!e.target.closest('input,select,textarea')&&$('toggle-stats')&&!$('player-statistics').hidden){
   $('toggle-stats').click()
   $('toggle-stats').focus()
   $('inline-rankings').scrollIntoView({block:'start'})
 }
 if(e.key==='/'&&!e.target.matches('input,select')){e.preventDefault();$('query').focus()}}
window.onhashchange=route
if(globalThis.TLBundle && typeof DecompressionStream==='undefined'){
 app.innerHTML='<p>Open the downloaded file in an up-to-date version of Chrome. Открой скачанный файл в обновлённом Chrome.</p>'
}else route()
