'use strict'
const MarketChart=(()=>{
  const width=480, left=54, right=464, base=147
  function render(history){
    const h=(history||[]).filter(([day,v])=>Number.isFinite(Date.parse(day))&&Number.isFinite(v)&&v>=0)
      .sort((a,b)=>Date.parse(a[0])-Date.parse(b[0]))
    if(!h.length)return '<div class="chart no-history"><strong>Market history</strong><p>No dated valuations available for this player.</p></div>'
    const dates=h.map(d=>Date.parse(d[0])), peak=Math.max(...h.map(x=>x[1]))
    const start=dates[0], span=dates.at(-1)-start
    const x=day=>span?left+(right-left)*(day-start)/span:(left+right)/2
    const unit=(peak||1)/3, power=10**Math.floor(Math.log10(unit))
    const step=Math.ceil(unit/power*2)*power/2
    const points=h.map((d,i)=>[x(dates[i]),base-125*d[1]/(step*3)])
    const coords=points.map(p=>p.join(',')).join(' ')
    // Keep every year visible on the five-year series. Use the midpoint of
    // each visible calendar year, preserving the true date scale of the dots.
    const end=dates.at(-1),firstYear=new Date(start).getUTCFullYear()
    const years=new Date(end).getUTCFullYear()-firstYear+1
    const annual=years>2
    const ticks=annual?Array.from({length:years},(_,i)=>{
      const year=firstYear+i
      return (Math.max(start,Date.UTC(year,0,1))+Math.min(end,Date.UTC(year+1,0,1)))/2
    }):[...new Set([start,end])]
    const tickLabel=t=>new Date(t).toLocaleDateString('en-GB',annual?{year:'numeric',timeZone:'UTC'}:{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'})
    const axis=v=>v===0?'0':v<1?fmt(v*1000)+'k':fmt(v)+'m'
    return `<div class="chart" data-series="${esc(JSON.stringify(h))}">
      <div class="line chart-heading"><b>Transfermarkt</b><span>Peak <strong>${money(peak)}</strong></span></div>
      <div class="quote"><output></output><span class="delta"></span></div>
      <svg viewBox="0 0 ${width} 176" tabindex="0" role="slider" aria-label="Market value by date" aria-valuemin="1" aria-valuemax="${h.length}" aria-orientation="horizontal">
        <defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop stop-color="currentColor" stop-opacity=".34"/><stop offset="1" stop-color="currentColor" stop-opacity=".01"/></linearGradient></defs>
        ${[0,1,2,3].map(i=>`<path stroke="currentColor" opacity=".19" stroke-dasharray="4 5" d="M${left} ${base-125*i/3}H${right}"/><text x="43" y="${base-125*i/3+4}" text-anchor="end">${axis(step*i)}</text>`).join('')}
        ${ticks.map((t,i)=>`<text y="170" x="${Math.min(458,x(t))}" text-anchor="${annual||!span?'middle':i?'end':'start'}">${tickLabel(t)}</text>`).join('')}
        ${span?`<polygon points="${left},${base} ${coords} ${right},${base}" fill="url(#area)"/><polyline points="${coords}" fill="none" stroke="currentColor" stroke-linejoin="round" stroke-width="3"/>`:''}
        <line class="cursor" stroke="currentColor" stroke-dasharray="3 4" opacity=".8"/>
        ${points.map(([cx,cy],i)=>`<circle class="point" data-point="${i}" cx="${cx}" cy="${cy}" r="4" />`).join('')}
        <circle r="11" class="halo" fill="currentColor" opacity=".2" pointer-events="none"/>
      </svg>
      <div class="line scrub"><button data-step="-1" aria-label="Previous valuation">‹</button>
      <div><time></time><small></small></div>
      <button data-step="1" aria-label="Next valuation">›</button></div>
    </div>`
  }

  function bind(root){
    const box=root.querySelector('[data-series]')
    if(!box)return
    const series=JSON.parse(box.dataset.series)
    const svg=box.querySelector('svg'), dots=[...svg.querySelectorAll('.point')]
    const last=dots.length-1
    let pinned=last, current=-1
    function select(n,pin=false){
      n=Math.max(0,Math.min(n,last))
      if(pin)pinned=n
      if(current===n)return
      const dot=dots[n],x=dot.cx.baseVal.value,y=dot.cy.baseVal.value
      dots[current]?.classList.remove('selected')
      dot.classList.add('selected')
      current=n
      for(const [selector,attrs] of [['.cursor',{x1:x,x2:x,y1:y,y2:base}],['.halo',{cx:x,cy:y}]]){
        for(const [key,val] of Object.entries(attrs))svg.querySelector(selector).setAttribute(key,val)
      }
      const [date,value]=series[n],diff=n?value-series[n-1][1]:0
      const when=new Date(date).toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'})
      box.querySelector('output').textContent=money(value)
      box.querySelector('time').dateTime=date
      box.querySelector('time').textContent=when
      box.querySelector('small').textContent=(n+1)+' / '+series.length
      const delta=box.querySelector('.delta')
      delta.textContent=!n?'First record':diff===0?'Unchanged':(diff>0?'+':'−')+money(Math.abs(diff))
      delta.dataset.trend=Math.sign(diff)
      delta.title='Change since the previous observation'
      svg.setAttribute('aria-valuenow',n+1)
      svg.setAttribute('aria-valuetext',when+' · '+money(value))
      box.querySelector('[data-step="-1"]').disabled=n===0
      box.querySelector('[data-step="1"]').disabled=n===last
    }
    function nearest(e){
      // Touch drags may keep the first dot as the target until release.
      if(e.type==='click'&&e.target.dataset.point!=null)return Number(e.target.dataset.point)
      const pt=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse())
      let best=Infinity, index=0
      dots.forEach((d,i)=>{
        const dist=Math.abs(d.cx.baseVal.value-pt.x)
        if(dist<best){best=dist;index=i}
      })
      return index
    }
    let drag
    svg.onpointerdown=e=>{
      if(e.isPrimary&&e.pointerType!=='mouse')drag={id:e.pointerId,x:e.clientX,y:e.clientY}
    }
    svg.onpointermove=e=>{
      if(e.pointerType==='mouse')select(nearest(e),!!e.buttons)
      else if(drag?.id===e.pointerId&&Math.abs(e.clientX-drag.x)>Math.abs(e.clientY-drag.y))select(nearest(e))
    }
    // A mobile browser can defer or suppress click immediately after a swipe.
    svg.onpointerup=e=>{
      if(drag?.id!==e.pointerId)return
      const tapped=Math.hypot(e.clientX-drag.x,e.clientY-drag.y)<3&&e.target.dataset.point!=null
      drag=null
      select(tapped?Number(e.target.dataset.point):nearest(e),true)
    }
    svg.onpointercancel=()=>{drag=null;select(pinned)}
    svg.onpointerleave=()=>select(pinned)
    svg.onclick=e=>{if(!e.pointerType||e.pointerType==='mouse')select(nearest(e),true)}
    svg.onkeydown=e=>{
      const n={ArrowLeft:current-1,ArrowRight:current+1,ArrowDown:current-1,ArrowUp:current+1,Home:0,End:last}[e.key]
      if(n!=null){e.preventDefault();select(n,true)}
    }
    box.querySelectorAll('[data-step]').forEach(b=>b.onclick=()=>select(pinned+Number(b.dataset.step),true))
    select(last)
  }
  return {render,bind}
})()
