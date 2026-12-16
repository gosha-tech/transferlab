/* First-party event counts after the visitor opts in. */
(() => {
  const cfg=window.TransferLabAccountConfig||{};
  if(!cfg.trafficEnabled||location.origin!=='https://gosha-tech.github.io'||
     !location.pathname.startsWith('/transferlab/'))return;

  const consentKey='transferlab:traffic-consent:v1';
  const sessionPrefix='transferlab:traffic-session:';
  const sent=new Set(), pending=new Set();
  let consent=load('localStorage',consentKey);
  let controller=new AbortController();
  let activeProfile='';

  function load(storage,key){
    try{return window[storage].getItem(key);}catch{return null;}
  }
  function save(storage,key,value){
    try{window[storage].setItem(key,value);}catch{ /* This tab still honors the current choice. */ }
  }
  function channel(){
    const campaign=new URLSearchParams(location.search).get('utm_source')?.toLowerCase();
    if(campaign==='tiktok'||campaign==='youtube')return campaign;
    if(!document.referrer)return 'direct';
    try{
      const host=new URL(document.referrer).hostname.toLowerCase();
      if(host==='tiktok.com'||host.endsWith('.tiktok.com'))return 'tiktok';
      if(host==='youtube.com'||host.endsWith('.youtube.com')||host==='youtu.be')return 'youtube';
      return host===location.hostname?'direct':'other';
    }catch{return 'other';}
  }

  const source=channel();
  const eventDay=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow'}).format(new Date());
  function send(event,subject=''){
    if(consent!=='yes')return;
    const key=sessionPrefix+eventDay()+':'+event+':'+subject;
    if(sent.has(key)||pending.has(key)||load('sessionStorage',key))return;
    pending.add(key);
    fetch(cfg.supabaseUrl+'/rest/v1/transferlab_traffic_events',{
      method:'POST',credentials:'omit',referrerPolicy:'no-referrer',keepalive:true,
      signal:controller.signal,
      headers:{apikey:cfg.supabasePublishableKey,'Content-Type':'application/json',Prefer:'return=minimal'},
      body:JSON.stringify({event,channel:source,subject})
    }).then(response=>{
      if(response.ok){
        sent.add(key);
        save('sessionStorage',key,'1');
      }
    }).catch(()=>{}).finally(()=>pending.delete(key));
  }

  const profileId=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{1,100}$/.test(value)?value:'';
  document.addEventListener('transferlab:player-opened',event=>{
    activeProfile=profileId(event.detail?.playerId);
    if(activeProfile)send('profile',activeProfile);
  });
  document.getElementById('navGems')?.addEventListener('click',()=>send('tool','hidden_gems'));
  window.TransferLabTraffic=Object.freeze({
    tool(name){if(['statistical_twins','smart_transfers','valuation_comparison'].includes(name))send('tool',name);}
  });

  const dialog=document.createElement('section');
  dialog.id='tlTrafficConsent';
  dialog.className='tl-traffic-consent';
  dialog.setAttribute('aria-labelledby','tlTrafficTitle');
  dialog.hidden=consent==='yes'||consent==='no';
  document.body.append(dialog);

  function showChoices(show){
    const ru=document.documentElement.lang!=='en';
    dialog.innerHTML='<div id="tlTrafficTitle"><strong>'+
      (ru?'Статистика посещений':'Visit analytics')+'</strong></div><p>'+
      (ru?'С вашего согласия мы считаем источники переходов, открытия профилей и использование инструментов.':
        'With your permission we count referral sources, profile views and scouting tool use.')+
      '</p><div class="tl-traffic-actions"><button type="button" data-choice="no">'+
      (ru?'Отключить':'Decline')+'</button><button type="button" data-choice="yes">'+
      (ru?'Разрешить':'Allow')+'</button></div>';
    dialog.hidden=!show;
  }
  const settings=document.getElementById('tlTrafficSettings');
  if(settings){
    settings.hidden=false;
    settings.addEventListener('click',()=>showChoices(true));
  }
  dialog.addEventListener('click',event=>{
    const choice=event.target.closest('button[data-choice]')?.dataset.choice;
    if(choice!=='yes'&&choice!=='no')return;
    consent=choice;
    save('localStorage',consentKey,choice);
    dialog.hidden=true;
    if(choice==='no'){
      controller.abort();
      controller=new AbortController();
    }else{
      send('visit');
      if(activeProfile)send('profile',activeProfile);
    }
  });
  showChoices(consent!=='yes'&&consent!=='no');
  if(consent==='yes')send('visit');
})();
