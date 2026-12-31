'use strict'
// January 2027 is a frozen comparison. Only user-entered, sourced, fixed
// fees after the cut-off qualify for the primary result.
const January=(()=>{
 const key='tl2.deals.2027-01'
 const kinds=['fixed','reported','free','loan','unknown']
 const labels={fixed:'Подтверждённая сумма',reported:'По сообщениям СМИ',free:'Свободный агент',loan:'Аренда',unknown:'Сумма не раскрыта'}
 const source={model:'Модель TL',archive:'Архив рынка',peers:'Медиана группы'}
 const gradeLabel={'TL':'TL Index',peers:'Индекс группы','GK archive':'Вратарь · архив'}
 const quality={past:'Нет минут за текущий сезон',provisional:'Предварительная оценка',full:'Основная оценка',reference:'Только ориентир'}
 const today=()=>new Date(Date.now()+10800000).toISOString().slice(0,10)
 function numeric(value,unit=''){
   const input=String(value??'').trim()
   if(unit&&/[^\d\s.,]/u.test(input))return null
   return TLRanking.amount(input+unit)
 }
 function safeURL(s){try{const u=new URL(s);return u.protocol==='https:'&&!u.username&&!u.password&&!!u.hostname}catch{return false}}
 function valid(d){
   if(!d||typeof d!=='object'||!kinds.includes(d.kind)||typeof d.link!=='string'||(d.link&&!safeURL(d.link)))return false
   if(typeof d.to!=='string'||!d.to.trim()||d.to.length>80)return false
   if(!/^(2026-12|2027-01)-\d\d$/.test(d.date)||d.date>today()||!(Date.parse(d.date)>0)||new Date(d.date).toISOString().slice(0,10)!==d.date)return false
   if(['fixed','reported'].includes(d.kind))return typeof d.fee==='number'&&numeric(d.fee)===d.fee&&safeURL(d.link)
   return d.kind==='free'?d.fee===0:d.fee===null
 }
 function diff(p,d,cutoff){
   const paid=d&&['fixed','reported'].includes(d.kind)
   const eligible=!!(paid&&p.basis==='model'&&d.kind==='fixed'&&d.date>cutoff&&valid(d))
   const delta=paid?d.fee-p.value:null
   return {eligible,delta,percent:paid?100*delta/p.value:null}
 }
 function gap(x){
   if(x.delta==null)return 'Без сравнения'
   const plus=x.delta>=0?'+':'−'
   return plus+money(Math.abs(x.delta))+' · '+plus+fmt(Math.abs(x.percent))+'%'
 }
 const csvSafe=s=>{
   let v=String(s??'')
   if(typeof s==='string'&&/^[\s]*[=+\-@]/.test(v))v="'"+v
   return '"'+v.replaceAll('"','""')+'"'
 }
 function dump(w,entries,only){
   const records=[['snapshot','cutoff','id','player','club','league','role','index','index_basis','price_eur','price_basis','price_date','quality','season','minutes','first_public_date','destination','deal_type','fee_eur','difference_eur','difference_pct','eligible','source']]
   for(const [id,p] of Object.entries(w.players)){
     const d=entries.get(id)
     if(only&&!d)continue
     const r=diff(p,d,w.cutoff)
     records.push([w.version,w.cutoff,id,p.name,p.club,p.league,p.role,p.index,p.gradeType,Math.round(p.value*1e6),p.basis,p.date,p.quality,p.season,p.minutes,d?.date,d?.to,d?.kind,d?.fee==null?null:Math.round(d.fee*1e6),r.delta==null?null:Math.round(r.delta*1e6),r.percent==null?null:+r.percent.toFixed(3),r.eligible?1:0,d?.link])
   }
   return '\uFEFF'+records.map(row=>row.map(csvSafe).join(';')).join('\r\n')
 }
 function download(text,name){
   const href=URL.createObjectURL(new Blob([text],{type:'text/csv;charset=utf-8'}))
   const a=document.createElement('a')
   a.download=name;a.href=href;document.body.append(a);a.click();a.remove()
   setTimeout(()=>URL.revokeObjectURL(href),30000)
 }
 function ratingsCsv(rows,stamp){
   const data=[['as_of','id','player','club','league','role','age','basis','index','value_eur','latest_estimation_season','estimation_minutes','peer_median_index','peer_median_eur','tl_31_provisional']]
   for(const r of rows){
     const t=TLRanking.type(r),reference=t==='group'
     data.push([stamp,...r.slice(0,6),t,r[6],r[7]==null?null:Math.round(r[7]*1e6),r[13]?.season,r[13]?.total,reference?r[13].grade:null,reference?Math.round(r[13].value*1e6):null,t==='model'?Number(!r[11]):null])
   }
   return '\uFEFF'+data.map(row=>row.map(csvSafe).join(';')).join('\r\n')
 }
 function exportRatings(rows,stamp){
   download(ratingsCsv(rows,stamp),'TransferLab-Value-2-'+stamp+'.csv')
 }
 function card(id,p,row){
    return `<a class="win-hit" href="#january/${encodeURIComponent(id)}"><span><b>${esc(p.name)}</b><small>${esc(p.club)} · ${esc(p.role)}</small></span><span><b>${money(TLRanking.price(row))}</b><small>${kindName(row)}</small></span></a>`
 }
 function render(w,id,rows){
   const current=new Map(rows.map(row=>[row[0],row]))
   let entries=new Map(),warning=''
   try{
     const raw=JSON.parse(localStorage.getItem(key)||'{}')
     for(const [i,d] of Object.entries(raw))if(Object.hasOwn(w.players,i)&&valid(d))entries.set(i,d)
   }catch{warning='Хранилище браузера недоступно. Сохранение может не работать.'}
   const p=Object.hasOwn(w.players,id)?w.players[id]:null
   const all=rows.slice().sort(TLRanking.compare()).map(r=>[r[0],w.players[r[0]]])
   const records=[...entries].sort((a,b)=>b[1].date.localeCompare(a[1].date))
   const metrics=records.map(([i,d])=>diff(w.players[i],d,w.cutoff)).filter(r=>r.eligible)
   const error=metrics.length?metrics.reduce((n,r)=>n+Math.abs(r.delta),0)/metrics.length:null
   const c=w.counts
   const tally=type=>fmt(all.filter(([,x])=>x.quality===type).length)
   const clean=records.filter(([i,d])=>w.players[i].quality==='full'&&diff(w.players[i],d,w.cutoff).eligible).map(([i,d])=>Math.abs(w.players[i].value-d.fee))
   const cleanError=clean.length?clean.reduce((a,b)=>a+b,0)/clean.length:null
   app.innerHTML=`<div class="winter" lang="ru">
    <div class="line win-head"><div><div class="eyebrow">Январь 2027</div><h1>Трансферное окно</h1></div>
    <div class="win-downloads"><button id="export-now">Latest prices · CSV</button><button id="export-window">Forecast · CSV</button></div></div>
    <div class="window-info"><div><b>${fmt(meta.rated)}</b><span>Individual prices</span></div><div><b>${fmt(meta.breakdown.group)}</b><span>Peer group only</span></div><a href="#players/!800k" class="more"><span>Budget</span> ≤ €800k</a></div>
    <h2 class="freeze-heading">Forecast archive</h2>
    <p class="win-date">Оценки зафиксированы 29 декабря 2026 года. Данные сборки от 28 декабря. Составы и статистика могут быть старше.</p>
    <section class="win-counts">${[[fmt(c.estimates),'Оценка TransferLab'],[fmt(c.archivePrice),'Цена из архива'],[fmt(c.comparable),'Только по аналогам']].map(([value,n])=>`<div><strong>${value}</strong><small>${n}</small></div>`).join('')}</section>
    <div class="win-segments" aria-label="Фильтр по качеству данных"><button data-quality="full">Основные · ${tally('full')}</button><button data-quality="provisional">Предварительные · ${tally('provisional')}</button><button data-quality="past">Без минут в сезоне · ${tally('past')}</button></div>
    <div class="grid"><section class="pad"><h2>Выбрать игрока</h2><small class="win-help">The list shows the latest TL prices. Filters refer to the frozen forecast.</small>
      <div class="win-find"><input type="search" placeholder="Фамилия или клуб" autocomplete="off" id="win-q" aria-label="Поиск игрока"><select id="win-type" aria-label="Тип оценки"><option value="">Все оценки</option><option value="model">Модель TL</option><option value="full">Основные</option><option value="provisional">Предварительные</option><option value="past">Прошлые сезоны</option><option value="archive">Архив рынка</option><option value="peers">По аналогам</option><option value="saved">Избранное</option></select></div>
      <div id="win-results"></div><div class="line win-next"><button id="w-prev">Назад</button><small id="win-total"></small><button id="w-next">Далее</button></div>
    </section><section class="pad" id="win-detail">${p?editor(id,p,entries.get(id),current.get(id)):`<h2>Сравнение с суммой сделки</h2>
      <p>Выбери игрока, чтобы проверить сумму. Цена фиксируется до сделки и сохраняется при изменении данных профиля.</p>
      <p>В расчёт точности входят постоянные переходы с подтверждённой фиксированной суммой, известной после 29 декабря. Введи дату первой публичной информации о сделке.</p>
      <p>Для игрока из архива видна последняя доступная цена. При нехватке данных показывается медиана 21 похожего игрока. Обе категории исключены из проверки точности.</p>
      <a class="more" href="#method">Как считаются оценки</a>`}</section></div>
    <section class="pad win-log"><div class="line win-head"><h2>Мои сделки · ${records.length}</h2><button id="export-deals" ${records.length?'':'disabled'}>Выгрузить сделки</button></div>
     <p>В зачёте ${metrics.length} · Средняя абсолютная ошибка ${money(error)}</p>
     <small>Из них с основной оценкой · ${clean.length} · Средняя абсолютная ошибка ${money(cleanError)}</small>
     ${records.map(([i,d])=>{
        const player=w.players[i],x=diff(player,d,w.cutoff)
        return `<div class="win-entry"><a class="more" href="#january/${encodeURIComponent(i)}">${esc(player.name)}<small>${esc(d.to)} · ${esc(d.date)}</small></a><span>${money(player.value)} / ${money(d.fee)}<small>${labels[d.kind]}${d.link?` · <a class="more" target="_blank" rel="noreferrer" href="${esc(d.link)}">Источник</a>`:''}</small></span><span>${gap(x)}<small>${x.eligible?'В зачёте':'Вне зачёта'}</small></span></div>`
     }).join('')}
     <small>Сделки вводятся вручную и хранятся только в этом браузере. Суммы в евро без бонусов. Разница равна сумме сделки за вычетом оценки. Процент рассчитан от оценки.</small>
     <small>${warning}</small></section>
    </div>`
   let page=0
   app.querySelectorAll('[data-quality]').forEach(b=>b.onclick=()=>{const menu=$('win-type');menu.value=menu.value===b.dataset.quality?'':b.dataset.quality;menu.onchange()})
   const show=()=>{
     app.querySelectorAll('[data-quality]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.quality===$('win-type').value)))
     const q=TLRanking.query($('win-q').value),kind=$('win-type').value
     const matches=all.filter(([i,r])=>(!kind||kind===r.basis||kind===r.quality||kind==='saved'&&saved.includes(i))&&(!q||TLRanking.hit(q,TLRanking.fold(r.name),TLRanking.fold(r.club))||i===q))
     $('win-results').innerHTML=matches.slice(6*page,6*page+6).map(([i,r])=>card(i,r,current.get(i))).join('')||'<p>Нет совпадений</p>'
     $('win-total').textContent=matches.length?(page*6+1)+'–'+Math.min(matches.length,page*6+6)+' / '+fmt(matches.length):'0'
     $('w-prev').disabled=page===0;$('w-next').disabled=6*(page+1)>=matches.length
   }
   $('win-type').onchange=$('win-q').oninput=()=>{page=0;show()}
   $('w-prev').onclick=()=>{page--;show()};$('w-next').onclick=()=>{page++;show()}
   $('export-now').onclick=()=>exportRatings(all.map(([i])=>current.get(i)),meta.stamp.slice(0,10))
   $('export-window').onclick=()=>download(dump(w,new Map(),false),'TransferLab-2026-12-29.csv')
   $('export-deals').onclick=()=>download(dump(w,entries,true),'TransferLab-Deals-2027-01.csv')
   show()
   if(!p)return
   const form=$('fee-entry'),output=$('fee-result')
   const amount=()=>numeric($('fee-eur').value,$('fee-unit').value)
   const change=()=>{
      const k=$('fee-kind').value,paid=['fixed','reported'].includes(k)
      const v=amount()
      $('fee-unit').disabled=!paid
      $('fee-eur').required=paid;$('fee-eur').disabled=!paid;$('fee-link').required=paid
      if(!paid||v==null){
        output.textContent=paid?'Enter 0.8, 800k or 800000 for €800,000':'Вне расчёта точности'
        return
      }
      const row=current.get(id),price=row[7]
      const line=(title,text)=>`<span><span>${title}</span><b>${text}</b></span>`
      output.innerHTML=line('Fee',money(v))+(price==null?'':line('Fee minus latest estimate',gap(diff({value:price},{fee:v,kind:k},w.cutoff))))+line(p.basis==='model'?'Fee minus frozen forecast':'Fee minus archived reference',gap(diff(p,{fee:v,kind:k},w.cutoff)))
   }
   change()
   form.oninput=change
   form.onsubmit=e=>{
     e.preventDefault()
     const kind=$('fee-kind').value
     const d={to:$('fee-to').value.trim(),kind,date:$('fee-date').value,link:$('fee-link').value.trim(),fee:['fixed','reported'].includes(kind)?amount():kind==='free'?0:null}
     if(!valid(d)){output.textContent='Проверь клуб, дату, сумму и HTTPS-ссылку на источник.';return}
     entries.set(id,d);save()
   }
   function save(){
     try{localStorage.setItem(key,JSON.stringify(Object.fromEntries(entries)))}
     catch{output.textContent='Не удалось сохранить. Проверь настройки хранилища браузера.';return}
     render(w,id,rows);notify('Журнал обновлён')
   }
   if($('fee-delete'))$('fee-delete').onclick=e=>{
      const btn=e.currentTarget
      if(btn.dataset.confirm!=='yes'){btn.dataset.confirm='yes';btn.textContent='Подтвердить удаление';return}
      entries.delete(id);save()
   }
   if(matchMedia('(max-width: 900px)').matches)$('win-detail').scrollIntoView({block:'start'})
 }
 function editor(id,p,d,row){
    return `<div class="line win-head"><h2>${esc(p.name)}</h2><a href="${url(id)}" class="more">Профиль</a></div>
    <small>${esc(p.club)} · ${esc(p.role)} · ${esc(p.league)}</small>
    <div class="price-pair">
     <div><small>${byGroup(row)?'Peer group only':'Latest estimate'}</small><strong>${money(TLRanking.price(row))}</strong><small><span>${kindName(row)}</span> · ${row[13]?'≈':''}${fmt(TLRanking.grade(row))}</small></div>
     <div><small>${p.basis==='model'?'Forecast · 29 Dec':'Reference · 29 Dec'}</small><strong>${money(p.value)}</strong><small><span>${gradeLabel[p.gradeType]}</span> · ${fmt(p.index)}</small></div>
    </div>
    <small class="win-help">${p.basis==='model'?'The accuracy test uses only the forecast saved on 29 December.':'Only a reference was available on 29 December. This deal is excluded from the accuracy test.'}</small>
    <small>${quality[p.quality]}${p.date?' · '+esc(p.date):''}${p.basis!=='model'?' · вне зачёта':''}</small>
    <form id="fee-entry">
      <div><label for="fee-eur">Fee without add-ons</label><div class="fee-units"><input id="fee-eur" inputmode="decimal" maxlength="24" placeholder="800 000" value="${d?.fee?Math.round(d.fee*1e6)+' €':''}"><select id="fee-unit" aria-label="Fee units"><option value="">Auto</option><option value="€">€</option><option value="k">€k</option><option value="m">€m</option></select></div></div>
      <label>Тип сделки<select id="fee-kind">${kinds.map(k=>`<option value="${k}" ${d?.kind===k?'selected':''}>${labels[k]}</option>`).join('')}</select></label>
      <output id="fee-result" aria-live="polite"></output>
      <label>Новый клуб<input id="fee-to" required maxlength="80" value="${esc(d?.to||'')}"></label>
      <label>Первая публикация<input id="fee-date" type="date" required min="2026-12-01" max="${today()<'2027-01-31'?today():'2027-01-31'}" value="${esc(d?.date||'')}"></label>
      <label class="fee-wide">Источник суммы<input id="fee-link" type="url" placeholder="https://" maxlength="1600" value="${esc(d?.link||'')}"></label>
      <div class="actions fee-wide"><button class="primary">${d?'Обновить':'Сохранить сделку'}</button>${d?'<button type="button" id="fee-delete">Удалить</button>':''}</div>
    </form><small>Плюс означает, что сделка дороже оценки. Сообщения СМИ, аренды, бесплатные переходы, закрытые суммы и ранние объявления остаются вне зачёта.</small>`
 }
 return {render,valid,diff,dump,numeric,ratingsCsv,exportRatings}
})()
// Backups only contain local choices and the deal log. They never contain the
// rating database and cannot replace the dated forecast or an existing entry.
const LocalTransfer=(()=>{
 const format='TransferLab-local-1',dealsKey='tl2.deals.2027-01'
 function prepared(input,known){
   if(!input||input.format!==format||!Array.isArray(input.favorites)||!Array.isArray(input.compare)||
      !input.deals||typeof input.deals!=='object'||Array.isArray(input.deals))throw Error('format')
   const ids=values=>[...new Set(values.filter(i=>known.has(i)))]
   const deals=Object.create(null)
   for(const [id,d] of Object.entries(input.deals)){
     if(!known.has(id))continue
     if(!January.valid(d)||d.link.length>1600)throw Error('entry')
     const {to,link,kind,fee,date}=d
     deals[id]={to,link,kind,fee,date}
   }
   return {format,favorites:ids(input.favorites),compare:ids(input.compare).slice(0,2),deals}
 }
 function snapshot(){
   return {format,favorites:saved,compare:pair,deals:JSON.parse(localStorage.getItem(dealsKey)||'{}')}
 }
 function merge(current,input){
   return {format,favorites:[...new Set([...current.favorites,...input.favorites])],
     compare:current.compare.length?current.compare:input.compare,deals:{...input.deals,...current.deals}}
 }
 function storeLocal(x){
   const writes=[['tl2.saved',x.favorites],['tl2.compare',x.compare],[dealsKey,x.deals]]
   const original=writes.map(([k])=>localStorage.getItem(k))
   let success=0
   try{
     for(const [k,v] of writes){localStorage.setItem(k,JSON.stringify(v));success++}
   }catch(e){
     for(let i=0;i<success;i++){
       if(original[i]==null)localStorage.removeItem(writes[i][0])
       else localStorage.setItem(writes[i][0],original[i])
     }
     throw e
   }
   saved=x.favorites;pair=x.compare;$('count').textContent=saved.length||''
 }
 function bind(){
   app.insertAdjacentHTML('beforeend',`<details class="tl-value local-transfer"><summary><span class="tl3-brand">Move your data</span><span>JSON</span><span class="tl3-chevron" aria-hidden="true"></span></summary>
    <div><p>Export favorites, your comparison and your January deals. On the other device open Favorites, choose the file and confirm. Existing deals and comparisons are kept. The file stays on your device.</p>
    <div class="actions"><button id="back-up" class="primary">Save backup</button><button id="import-local">Choose file</button><input type="file" id="local-file" accept=".json,application/json" hidden></div>
    <div id="local-preview" aria-live="polite"></div><button hidden id="local-merge">Add data</button></div></details>`)
   const feedback=$('local-preview'),pick=$('local-file'),confirm=$('local-merge')
   let candidate
   $('back-up').onclick=()=>{
     try{
       const local=snapshot()
       const href=URL.createObjectURL(new Blob([JSON.stringify(local)],{type:'application/json'}))
       const a=document.createElement('a');a.href=href;a.download='TransferLab-backup.json';document.body.append(a);a.click();a.remove()
       setTimeout(()=>URL.revokeObjectURL(href),30000)
       feedback.textContent='Backup prepared'
     }catch{feedback.textContent='Browser storage unavailable'}
   }
   $('import-local').onclick=()=>{pick.value='';pick.click()}
   pick.onchange=async()=>{
     const file=pick.files?.[0]
     confirm.hidden=true;candidate=null
     if(!file)return
     try{
       if(file.size>8e6)throw Error('size')
       const known=new Set((await get('index')).map(r=>r[0]))
       const checked=prepared(JSON.parse(await file.text()),known)
       const old=snapshot(),next=merge(old,checked)
       const n=next.favorites.length-old.favorites.length,m=Object.keys(next.deals).length-Object.keys(old.deals).length,k=next.compare.length-old.compare.length
       feedback.innerHTML=n+m+k?`<span>Favorites</span> +${n} · <span>Compare</span> +${k} · <span>Deals</span> +${m}`:'No new records'
       candidate=checked;confirm.hidden=!n&&!m&&!k
     }catch{feedback.textContent='Invalid backup or unavailable storage'}
   }
   confirm.onclick=()=>{
     if(!candidate)return
     try{
       storeLocal(merge(snapshot(),candidate))
       route();notify('Data imported')
     }catch{feedback.textContent='Import failed. Check browser storage.'}
   }
 }
 return {bind,prepared,merge}
})()
