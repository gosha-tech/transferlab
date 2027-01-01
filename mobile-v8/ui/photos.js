'use strict'
// Defer network access until an avatar is on screen. A failed portrait must
// never leave a broken-image icon or trigger a lookup by a player's name.
const Portraits=(()=>{
  const cached=new Map()
  let external=true
  try {external=localStorage.getItem('tl2.photos')!=='off'} catch {}
  // For a transfer, a club portrait is eligible only for that club. The
  // local thumbnail supplies a face-only fallback when a shirt is outdated.
  const official={
    ...{"97032":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/3fgCKD486xvUX9dd8ZUCns/77746e0876717bc7180e960506ff17f8/virgil-van-dijk-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"116535":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/5CEGeevZGBvAA5zNQ9cYx5/31b98bde600b3c5db16ad05eea1904cb/alisson-becker-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"158983":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/66VhlPgqVBI7Ho7JSirkaS/d594fda33b3306dd36e72e8f47087015/wataru-endo-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"214285":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/7Euo6BthLKWXoxdnbBnS02/832be66f3f00be3a8fb656a238901d26/kostas-tsimikas-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"216094":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/4A1BUmx2mjvMVcDnzgu0Pr/455a7a20dc5961575568d660c2371d68/jeremie-frimpong-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"219168":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/6n56DZ2jV4O05PR2SpT88s/6be433dcda7804254245edf26af9adb3/alexander-isak-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"223541":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/3TKCd5xw0leF8W7xRXBTOZ/6784ed547ea74386690b15ef8e1fad65/federico-chiesa-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"243016":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/5IVdjUaaUBg1MfVgxlmjq9/87c17312b1744e023922a89769ab6950/alexis-mac-allister-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"243298":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/7n4Md2wu26otpXfTxgrTjV/71e3a32ad8e22553050b552fb214f1e5/cody-gakpo-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"424876":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/6JvBmGKOwg4qOwhJ3dJX5Y/958f996fb1a829a47f97b5a20e4513a5/dominik-szoboszlai-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"441266":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/6fIh1K4tn54ywKzS7Y2pO8/d84c2815a536824b53e69f9d1852398a/ryan-gravenberch-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"494595":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/6085H6wrCRnwjZxgLOWJ04/defc00147d03203321adca8cc53348c2/florian-wirtz-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"510663":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/4iMPlLST60EvV0ksl7jVDF/0a2972cb4bd9ade80d66908d06136a92/hugo-ekitike-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"544877":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/3uKfUVwQbt018xODS8l5Rh/a5756e18d43b28b4dab8506617fbb2d7/milos-kerkez-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"551499":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/6gkWyYBKzrk12t2SzjIaxD/bdcc55d7c741196f449abcab3f09e716/victor-munoz-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"586268":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/7wJ605MNsXvi9BxB0GYLho/b2a507090d6d4fde028b9816d827cc18/armin-pecsi-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"606702":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/1bIjEMcCIGbemaWLuykDEN/3bb46c1b8928e151abebcdbe4accdcff/jeremy-jacquet-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"],"647681":["Liverpool","https://contentfulproxy.stadion.io/rm6ms1yxue4m/5U0DrfKq7IdAmMjoB6xInC/4ccf76850419bd389406d40f190f911a/giovanni-leoni-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400"]},
    '482616':['Liverpool','https://contentfulproxy.stadion.io/rm6ms1yxue4m/70u7khhf7va1ZuXEN1KbGR/32c88ff82e113f7bbc32dcf74b8547bf/bradley-barcola-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400'],
    '445087':['Liverpool','https://contentfulproxy.stadion.io/rm6ms1yxue4m/52uztpMbttbEcicpNPrNnL/ed5f5e9c56319c429c626aeb1c9f685e/ronald-araujo-hero-image.jpg?f=face&fit=fill&fm=webp&h=400&w=400'],
    'tm-player-357119':['Real Madrid','https://assets.realmadrid.com/is/image/realmadrid/KONATE_POSE_1500X2000?$Desktop$=&fit=wrap&wid=420'],
    'seed-0007':['Paris Saint-Germain','https://media.psg.fr/image/upload/w_480/f_avif%2Cq_75/Ferran-Motion-2627_qncvws'],
    'seed-0192':['Bayern München','https://img.fcbayern.com/image/upload/f_auto/q_auto/ar_1%3A1%2Cc_fill%2Cg_custom%3Aface%2Cw_768/v1786621024/cms/public/images/fcbayern-com/players/spielerportraits/ganzkoerper/nathaniel-brown.png']
  }
  // [kit in archive, horizontal centre, crop top, crop width] in percent.
  const kits={
    '98980':['Aston Villa',49,0,48],
    '432720':['Manchester City',54,0,46],
    '445087':['Barcelona',49,0,40],
    '482616':['Paris Saint-Germain',51,6,34],
    'seed-0007':['Barcelona',49,0,45],
    'seed-0192':['Eintracht Frankfurt',52,2,34],
    'verified-salah-2026':['Liverpool',49,2,34],
    'tm-player-357119':['Liverpool',48,0,32],
    'tm-player-589128':['Feyenoord',50,0,41]
  }
  const preferences=new Map()
  const identity=r=>r[0]+'|'+r[2]
  function preference(row){
    const id=identity(row)
    if(!preferences.has(id)){
      try{preferences.set(id,localStorage.getItem('tl2.portrait.'+id)||'')}catch{}
    }
    return preferences.get(id)||''
  }
  function choose(row,key){
    if(key&&key!=='none'&&!choices(row).some(t=>t[1]===key))return false
    const id=identity(row),name='tl2.portrait.'+id
    cached.delete(id)
    preferences.set(id,key)
    try{
      if(key)localStorage.setItem(name,key)
      else localStorage.removeItem(name)
      return true
    }catch{return false}
  }
  function choices([id,,team,league,,,,,,,,,info]){
    if(!info)return []
    const {l,p,f,e,s,c,i,r,h}=info, urls=[]
    if(h)urls.push(['league-'+id+'.png','PL 2026/27'])
    const old=l&&kits[id]&&kits[id][0]!==team
    const pitch=i&&['https://cdn.pitchapi.dev/images/players/'+i+'.webp','PitchAPI']
    if(external){
      if(official[id]?.[0]===team)urls.push([official[id][1],'Club portrait'])
      if(p&&!h&&league==='Premier League'){
        urls.push(['https://resources.premierleague.com/premierleague25/photos/players/110x140/'+p+'.png','Premier League'])
        urls.push(['https://media.premierleague.com/photos/players/250x250/p'+p+'.png','Premier League'])
      }
      if(pitch&&r)urls.push(pitch)
      if(s)urls.push(['https://img.sofascore.com/api/v1/player/'+s+'/image','Sofascore'])
      if(e&&!old)urls.push(['https://a.espncdn.com/i/headshots/soccer/players/full/'+e+'.png','ESPN'])
      if(pitch&&!r&&!old)urls.push(pitch)
      if(f)urls.push(['https://images.fotmob.com/image_resources/playerimages/'+f+'.png','FotMob'])
    }
    if(l)urls.push([id+'.'+l,'Local portrait',...(old?[kits[id].slice(1)]:[])])
    if(external&&!old&&c)urls.push([c,'Wikimedia Commons'])
    return urls
  }
  function sources(row){
    const key=preference(row)
    if(key==='none')return []
    const urls=choices(row)
    // Use the same photo in the overview, results and detailed card.
    // A known old kit is only a cropped fallback, never a hero image.
    const last=cached.get(identity(row))
    const full=urls.find(([url,source,crop])=>source==='Local portrait'&&!crop&&
      (url.endsWith('.png')||['seed-0016','seed-0027','seed-0028'].includes(row[0])))
    const priority=([url,source])=>source===key?0:full?.[0]===url?1:source==='PL 2026/27'?2:
      url===last?3:source==='Premier League'?4:5
    return urls.sort((a,b)=>priority(a)-priority(b))
  }
  const observer=new IntersectionObserver(events=>{
    for(const {target,isIntersecting} of events)if(isIntersecting){
      observer.unobserve(target)
      if(target.isConnected)show(target)
    }
  },{rootMargin:'130px'})
  function show(holder){
    const id=holder.dataset.portrait+'|'+holder.dataset.club
    const urls=JSON.parse(holder.dataset.urls)
    if(!urls.length)return
    const fallback=urls.find(([url])=>!url.startsWith('https:'))
    function display(img,owner,crop){
      if(!holder.isConnected)return
      holder.title=crop?'Archive · face only':owner
      if(holder.classList.contains('portrait')){
        const source=document.getElementById('portrait-source')
        if(source){
          const wanted=preferences.get(id)
          source.textContent=(wanted&&wanted!==owner?'Fallback · ':'')+(owner==='Club portrait'?holder.dataset.club+' · official club photo':owner==='PL 2026/27'?holder.dataset.club+' · Premier League 2026/27':holder.title+' · kit may vary')
        }
      }
      holder.dataset.loaded=owner
      const cutout=!crop&&(owner==='PL 2026/27'||owner==='Premier League'||
        ['ESPN','FotMob'].includes(owner)&&img.naturalWidth>=180||
        owner==='Local portrait'&&img.naturalWidth>250&&!['seed-0153','seed-0013'].includes(holder.dataset.portrait))
      holder.toggleAttribute('data-cutout',cutout)
      delete holder.dataset.crop
      delete holder.dataset.thumbnail
      if(img.naturalWidth<=128)holder.dataset.thumbnail='1'
      if(holder.classList.contains('portrait')&&!crop)holder.style.setProperty('--natural-width',Math.max(62,Math.min(250,img.naturalWidth))+'px')
      if(crop){
        holder.dataset.crop='1'
        const [x,y,size]=crop
        img.style.cssText='transform:none;width:'+10000/size+'%;height:auto;left:'+(50-x*100/size)+'%;top:'+(-y*100/size)+'%'
      }
      holder.replaceChildren(img)
    }
    if(!holder.classList.contains('portrait')&&fallback&&urls[0]!==fallback&&urls[0][0].startsWith('https:')){
      const preview=new Image()
      preview.alt=''
      preview.onload=()=>{if(!holder.dataset.loaded)display(preview,fallback[1],fallback[2])}
      preview.src=globalThis.TLBundle?TLBundle.photo(fallback[0]):fallback[0]
    }
    const img=new Image()
    img.alt=''
    img.referrerPolicy='no-referrer'
    img.decoding='async'
    let attempt=0, timer
    function next(){
      clearTimeout(timer)
      if(!holder.isConnected||attempt>=urls.length)return
      let [url,owner,crop]=urls[attempt++]
      const cacheKey=url
      if(globalThis.TLBundle && !url.startsWith('https:'))url=TLBundle.photo(url)
      if(!url)return next()
      img.onload=()=>{
        clearTimeout(timer)
        if(!holder.isConnected)return
        if(img.naturalWidth<32||img.naturalHeight<32)return next()
        if(!crop)cached.set(id,cacheKey)
        display(img,owner,crop)
      }
      img.onerror=next
      img.src=url
      if(url.startsWith('https:'))timer=setTimeout(()=>{
        if(!img.complete&&attempt<urls.length)next()
      },3100)
    }
    next()
  }
  function connect(root){
    const query='[data-portrait]:not([data-bound])'
    const nodes=root.matches(query)?[root]:root.querySelectorAll(query)
    nodes.forEach(el=>{
      el.dataset.bound='1'
      if(el.classList.contains('portrait'))show(el)
      else observer.observe(el)
    })
  }
  const watcher=new MutationObserver(changes=>{
    for(const change of changes){
      for(const el of change.removedNodes)if(el.nodeType===1){
        if(el.matches('[data-portrait]'))observer.unobserve(el)
        el.querySelectorAll('[data-portrait]').forEach(p=>observer.unobserve(p))
      }
      for(const el of change.addedNodes)if(el.nodeType===1)connect(el)
    }
  })
  watcher.observe(document.body,{childList:true,subtree:true})
  return {sources,choices,choose,preference,get enabled(){return external},set enabled(value){
    external=value
    cached.clear()
    try{localStorage.setItem('tl2.photos',value?'on':'off')}catch{}
  }}
})()
