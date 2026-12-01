/* TransferLab private feedback inbox; explicit visitor submission. */
(() => {
  'use strict';
  const ui={
    ru:{
      trigger:'Нашли ошибку?',title:'Сообщить об ошибке',subtitle:'Помогите проверить TransferLab. Отчёт отправляется напрямую команде.',
      type:'Тип проблемы',player:'Игрок (если ошибка в профиле)',observed:'Что неправильно?',expected:'Как должно быть?',source:'Источник корректных данных (ссылка)',url:'Страница',notes:'Не прикладывайте личные данные. Отчёт доступен команде TransferLab.',
      copy:'Скопировать отчёт',open:'Сообщить об ошибке',close:'Закрыть',
      copied:'Отчёт скопирован. Передайте его организатору тестирования.',
      selected:'Не удалось скопировать автоматически — выделен текст отчёта, нажмите Ctrl+C / ⌘C.',
      invalid:'Заполните поле «Что неправильно?» (минимум 5 символов).',
      required:'Обязательно',longReport:'Отчёт слишком длинный для ссылки. Скопируйте полный текст ниже и вставьте его в открывшуюся форму GitHub.',
      ready:'Форма GitHub откроется в новой вкладке. После входа проверьте отчёт и нажмите Submit new issue.',
      needsLogin:'Регистрация не нужна. Отчёт не публикуется.',
      sending:'Отправляем…',sent:'Спасибо! Отчёт получен командой TransferLab.',offline:'Сервис отправки пока не подключён. Скопируйте отчёт, чтобы не потерять его.',failed:'Отправить не удалось. Попробуйте ещё раз или скопируйте отчёт.',badSource:'Укажите ссылку http:// или https:// либо оставьте поле пустым.',
      guide:'Как участвовать в Bug Hunt',choose:'Выберите',
      types:['Неверная статистика','Неверный клуб или позиция','Индекс или рыночная стоимость','Hidden Gems','Фотография','Интерфейс или скорость','Другое']
    },
    en:{
      trigger:'Report a bug',title:'Report an issue',subtitle:'Help verify TransferLab. Reports are sent directly to the team.',
      type:'Issue type',player:'Player (if applicable)',observed:'What is wrong?',expected:'What should be correct?',source:'Evidence / source URL',url:'Page',notes:'Do not include private information. The report is visible to the TransferLab team.',
      copy:'Copy report',open:'Report bug',close:'Close',
      copied:'Report copied. Share it with the beta-test organizer.',
      selected:'Automatic copy failed — report text selected. Press Ctrl+C / ⌘C.',
      invalid:'Fill in “What is wrong?” (at least 5 characters).',
      required:'Required',longReport:'This report is too long for a link. Copy the full text below and paste it into the GitHub form that opens.',
      ready:'GitHub opens in a new tab. Sign in if needed, review the report, and submit the issue.',
      needsLogin:'No account needed. Your report is not published.',
      sending:'Sending…',sent:'Thanks! The TransferLab team received your report.',offline:'The report service is not connected yet. Copy your report so you do not lose it.',failed:'Could not send. Try again or copy your report.',badSource:'Enter an http:// or https:// URL, or leave it blank.',
      guide:'How to join the Bug Hunt',choose:'Choose',
      types:['Incorrect statistics','Wrong club or position','Index or market valuation','Hidden Gems','Player portrait','UI or performance','Other']
    }
  };
  const labels=()=>{
    const en=document.documentElement.lang.toLowerCase().startsWith('en');
    return en?ui.en:ui.ru;
  };
  const html='<button type="button" id="tlBugTrigger" class="tl-bug-trigger" aria-haspopup="dialog"></button>'+
    '<dialog id="tlBugDialog" class="tl-bug-dialog" aria-labelledby="tlBugTitle">'+
      '<div class="tl-bug-head"><div><strong id="tlBugTitle"></strong><p id="tlBugSubtitle"></p></div>'+
      '<button id="tlBugClose" type="button" class="tl-bug-close" aria-label="Close">×</button></div>'+
      '<form id="tlBugForm" novalidate>'+
       '<label for="tlBugType" id="tlBugTypeLabel"></label>'+
       '<select id="tlBugType" required></select>'+
       '<label for="tlBugPlayer" id="tlBugPlayerLabel"></label>'+
       '<input id="tlBugPlayer" name="player" autocomplete="off" maxlength="160" placeholder="Name / Имя игрока">'+
       '<label for="tlBugObserved" id="tlBugObservedLabel"></label>'+
       '<textarea id="tlBugObserved" required rows="3" minlength="5" maxlength="1300"></textarea>'+
       '<label for="tlBugExpected" id="tlBugExpectedLabel"></label>'+
       '<textarea id="tlBugExpected" rows="2" maxlength="700"></textarea>'+
       '<label for="tlBugEvidence" id="tlBugEvidenceLabel"></label>'+
       '<input id="tlBugEvidence" type="url" inputmode="url" placeholder="https://" maxlength="400">'+
       '<p class="tl-bug-page"><span id="tlBugPageLabel"></span>: <span id="tlBugPage"></span></p>'+
       '<p class="tl-bug-disclosure" id="tlBugDisclosure"></p>'+
       '<p class="tl-bug-status" id="tlBugStatus" role="status" aria-live="polite"></p>'+
       '<div class="tl-bug-actions">'+
       '<button id="tlBugCopy" type="button" class="tl-bug-copy"></button>'+
       '<button id="tlBugOpen" type="submit" class="tl-bug-open"></button>'+
       '</div>'+
       '<p class="tl-bug-login" id="tlBugLogin"></p>'+
       '<a id="tlBugGuide" class="tl-bug-guide" href="bughunt.html"></a>'+
      '</form>'+
    '</dialog>';
  document.body.insertAdjacentHTML('beforeend',html);
  const $=id=>document.getElementById(id);
  const trigger=$('tlBugTrigger'),dialog=$('tlBugDialog'),status=$('tlBugStatus');
  const types=['statistics','club_position','index_value','hidden_gems','portrait','ui_performance','other'];
  function language(){
    const t=labels();
    trigger.textContent='🐞 '+t.trigger;
    trigger.title=t.trigger;
    $('tlBugTitle').textContent=t.title;
    $('tlBugSubtitle').textContent=t.subtitle;
    for(const [id,key] of [
      ['tlBugTypeLabel','type'],['tlBugPlayerLabel','player'],
      ['tlBugObservedLabel','observed'],['tlBugExpectedLabel','expected'],
      ['tlBugEvidenceLabel','source'],['tlBugPageLabel','url'],
      ['tlBugDisclosure','notes'],['tlBugCopy','copy'],['tlBugOpen','open'],
      ['tlBugLogin','needsLogin'],['tlBugGuide','guide'],['tlBugClose','close']
    ]) $(id).textContent=t[key];
    $('tlBugObservedLabel').textContent=t.observed+' · '+t.required;
    $('tlBugObserved').setAttribute('placeholder',t.invalid);
    const previous=$('tlBugType').value;
    $('tlBugType').replaceChildren();
    types.forEach((code,i)=>{
      const opt=document.createElement('option');opt.value=code;opt.textContent=t.types[i];
      $('tlBugType').append(opt);
    });
    $('tlBugType').value=previous||types[0];
    $('tlBugClose').setAttribute('aria-label',t.close);
  }
  function playerName(){
    const view=$('viewProfile');
    if(!view||view.classList.contains('hidden'))return '';
    const v=$('pName')?.textContent?.trim()||'';
    return v==='—'?'':v.slice(0,160);
  }
  function report(){
    const t=labels();
    const category=types.indexOf($('tlBugType').value);
    const type=t.types[Math.max(0,category)];
    const player=$('tlBugPlayer').value.trim();
    const observed=$('tlBugObserved').value.trim();
    const expected=$('tlBugExpected').value.trim();
    const source=$('tlBugEvidence').value.trim();
    const url=location.origin+location.pathname;
    const body=[
      '## '+t.type, type,
      '## '+t.player, player||'—',
      '## '+t.observed, observed||'—',
      '## '+t.expected, expected||'—',
      '## '+t.source, source||'—',
      '## URL',url,
      '## Date (UTC)',new Date().toISOString().slice(0,10),
      '',
      '> Community Beta Bug Hunt. Reported data are claims to verify, not confirmed corrections.'
    ].join('\n\n');
    const title='[Beta] '+type+(player?' — '+player:'');
    return {title,body,observed};
  }
  let sending=false, delivered=false;
  function endpoint(){
    const cfg=window.TransferLabAccountConfig||{};
    const base=String(cfg.supabaseUrl||'');
    const key=String(cfg.supabasePublishableKey||'');
    if(!/^https:\/\/[a-z0-9-]+\.supabase\.co\/?$/i.test(base)||!key)return null;
    return {url:base.replace(/\/$/,'')+'/rest/v1/rpc/submit_bug_report',key};
  }
  function update(){
    $('tlBugOpen').disabled=sending||delivered;
    $('tlBugOpen').textContent=sending?labels().sending:labels().open;
  }
  function open(){
    language();
    if(sending){dialog.showModal();return;}
    delivered=false;
    $('tlBugPlayer').value=playerName();
    $('tlBugObserved').value='';
    $('tlBugExpected').value='';
    $('tlBugEvidence').value='';
    $('tlBugPage').textContent=location.pathname||'/';
    status.textContent='';
    $('tlBugForm').querySelector('.tl-bug-fallback')?.remove();
    $('tlBugObserved').removeAttribute('aria-invalid');
    update();
    dialog.showModal();
    $('tlBugType').focus();
  }
  trigger.addEventListener('click',open);
  $('tlBugClose').addEventListener('click',()=>dialog.close());
  dialog.addEventListener('click',e=>{if(e.target===dialog)dialog.close()});
  $('tlBugForm').addEventListener('submit',sendReport);
  $('tlBugForm').addEventListener('input',e=>{
    if(e.target.classList.contains('tl-bug-fallback'))return;
    delivered=false;
    status.textContent='';
    $('tlBugObserved').removeAttribute('aria-invalid');
    $('tlBugForm').querySelector('.tl-bug-fallback')?.remove();
    update();
  });
  $('tlBugForm').addEventListener('change',update);
  function valid(){
    if(report().observed.length>=5)return true;
    status.textContent=labels().invalid;
    $('tlBugObserved').setAttribute('aria-invalid','true');
    $('tlBugObserved').focus();
    return false;
  }
  function manualCopy(value){
    const form=$('tlBugForm');
    let textarea=form.querySelector('.tl-bug-fallback');
    if(!textarea){
      textarea=document.createElement('textarea');
      textarea.className='tl-bug-fallback';
      textarea.readOnly=true;
      textarea.setAttribute('aria-label',labels().copy);
      form.append(textarea);
    }
    textarea.value=value;
    textarea.focus();
    textarea.select();
  }
  async function sendReport(e){
    e.preventDefault();
    if(sending||delivered||!valid())return;
    const ep=endpoint();
    if(!ep){status.textContent=labels().offline;return;}
    const source=$('tlBugEvidence').value.trim();
    if(source&&!/^https?:\/\//i.test(source)){
      status.textContent=labels().badSource;$('tlBugEvidence').focus();return;
    }
    const payload={
      p_category:$('tlBugType').value,p_player:$('tlBugPlayer').value.trim(),
      p_observed:$('tlBugObserved').value.trim(),p_expected:$('tlBugExpected').value.trim(),
      p_source:source,p_page:location.origin+location.pathname
    };
    const controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),15000);
    sending=true;update();status.textContent=labels().sending;
    const fields=[...$('tlBugForm').querySelectorAll('input,textarea,select')];
    fields.forEach(field=>field.disabled=true);
    try{
      const headers={'Content-Type':'application/json',apikey:ep.key};
      if(ep.key.startsWith('eyJ'))headers.Authorization='Bearer '+ep.key;
      const response=await fetch(ep.url,{method:'POST',headers,body:JSON.stringify(payload),signal:controller.signal});
      if(!response.ok)throw Error('Report request failed');
      const id=await response.json();
      if(typeof id!=='string'||!/^[0-9a-f-]{36}$/i.test(id))throw Error('Invalid confirmation');
      delivered=true;status.textContent=labels().sent+' #'+id.slice(0,8);
    }catch(_){status.textContent=labels().failed;}
    finally{clearTimeout(timeout);sending=false;fields.forEach(field=>field.disabled=false);update();}
  }
  $('tlBugCopy').addEventListener('click',async()=>{
    if(!valid())return;
    const value=report().title+'\n\n'+report().body;
    try {
      if(!navigator.clipboard || !navigator.clipboard.writeText)throw Error('Clipboard unavailable');
      await navigator.clipboard.writeText(value);
      status.textContent=labels().copied;
    } catch (_) {
      manualCopy(value);
      status.textContent=labels().selected;
    }
  });
  // When the site language changes, refresh button and form labels too.
  new MutationObserver(()=>{if(!dialog.open)language()}).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
  language();
  update();
})();
