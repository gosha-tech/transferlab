  const twinsMetricLabels={
    goals:['Голы','Goals'], assists:['Ассисты','Assists'], xg:['xG','xG'], xa:['xA','xA'],
    shots:['Удары','Shots'], shots_on_target:['Удары в створ','Shots on target'],
    touches:['Касания','Touches'], key_passes:['Ключевые передачи','Key passes'],
    passes:['Передачи','Passes'], recoveries:['Возвраты мяча','Recoveries'],
    interceptions:['Перехваты','Interceptions'], clearances:['Выносы','Clearances'],
    tackles:['Отборы','Tackles'], dribbles:['Обводки','Dribbles'],
    progressive_passes:['Продвигающие передачи','Progressive passes'],
    progressive_carries:['Продвигающие ведения','Progressive carries'],
    blocks:['Блокировки','Blocks'], saves:['Сейвы','Saves'],
    clean_sheets:['Сухие матчи','Clean sheets'],
    aerial_duels_won:['Выигранные верховые единоборства','Aerial duels won']
  };
  const twinsRoleMetrics={
    ST:['goals','xg','shots','shots_on_target','assists','xa','touches','recoveries','key_passes','aerial_duels_won'],
    'LW/RW':['xg','xa','goals','assists','shots','touches','dribbles','progressive_carries','recoveries','key_passes','interceptions'],
    AM:['xa','assists','xg','shots','touches','key_passes','progressive_passes','progressive_carries','recoveries','interceptions'],
    CM:['touches','passes','xa','assists','key_passes','recoveries','interceptions','tackles','progressive_passes','progressive_carries','shots'],
    DM:['recoveries','interceptions','tackles','clearances','touches','passes','progressive_passes','blocks','xa','aerial_duels_won'],
    'LB/RB':['touches','recoveries','interceptions','tackles','clearances','xa','assists','progressive_carries','passes','key_passes'],
    CB:['clearances','interceptions','recoveries','tackles','touches','passes','blocks','aerial_duels_won','progressive_passes'],
    GK:['saves','clean_sheets','passes','touches','recoveries','clearances','interceptions']
  };
  const twinsSources={
    pitchapi_partial:'PitchAPI',
    pl_catalogue:'PL Catalogue (Opta)',
    asa_mls:'American Soccer Analysis'
  };
  const twinsPeriods={
    current:['2026/27','2026'],
    previous:['2025/26','2025'],
    older:['2024/25','2024']
  };
  let twinsPlayerId=null;

  function twinsObservedProfile(player,period){
    const pid=String(player.id);
    const samples=twinsPeriods[period].flatMap(season=>
      (ROOT.liveTournamentStats?.[season]?.[pid]||[])
        .filter(r=>twinsDomesticIds.has(String(r.id))&&twinsSources[r.source]&&
          Number.isFinite(r.stats?.minutes)&&r.stats.minutes>=450)
        .map(row=>({row,season,minutes:row.stats.minutes})));
    samples.sort((a,b)=>b.minutes-a.minutes||String(a.row.id).localeCompare(String(b.row.id)));
    return samples[0]||null;
  }

  function twinsRate(sample,metric){
    const {row,minutes}=sample;
    const basic=metric==='goals'||metric==='assists';
    const value=row.stats[metric];
    if(!Number.isFinite(value)||value<0)return null;
    const denominators=basic?row.basic_metric_minutes:row.advanced_metric_minutes;
    if(!basic&&row.advanced_partial_source)return null;
    const measured=denominators?.[metric] ??
      (row.source==='pl_catalogue'||(basic&&denominators==null)?minutes:null);
    if(!Number.isFinite(measured)||measured<180||measured>minutes+.01)return null;
    return {value:value*90/measured,minutes:measured};
  }

  function twinsVerifiedClub(player){
    const built=Date.parse(ROOT.siteBuiltAtUTC||'');
    const observed=Date.parse(player.clubSourceAsOf||'');
    return Boolean(player.team&&player.clubSource&&observed<=built&&built-observed<=45*86400000);
  }

  function statisticalTwins(player,options={}){
    const period=twinsPeriods[options.period]?options.period:'current';
    const role=roleFor(player).role;
    const sample=twinsObservedProfile(player,period);
    if(!sample)return {error:'anchor',role};
    const own={player,sample};
    const source=sample.row.source;
    let pool=[];
    for(const candidate of players){
      if(String(candidate.id)===String(player.id)||roleFor(candidate).role!==role)continue;
      const evidence=twinsObservedProfile(candidate,period);
      if(evidence?.row.source===source)pool.push({player:candidate,sample:evidence});
    }
    const leagues=[...new Set(pool.map(p=>p.sample.row.name))].sort();
    const fields=[];
    for(const metric of twinsRoleMetrics[role]||[]){
      if(!twinsRate(sample,metric))continue;
      const comparable=pool.filter(p=>twinsRate(p.sample,metric)!==null);
      if(comparable.length<12)continue;
      fields.push(metric);
      pool=comparable;
      if(fields.length===8)break;
    }
    if(fields.length<6)return {error:'metrics',role,source,leagues};

    const measured=[own,...pool].map(p=>({
      ...p,values:Object.fromEntries(fields.map(m=>[m,twinsRate(p.sample,m)]))
    }));
    for(const metric of fields){
      const ordered=[...measured].sort((a,b)=>a.values[metric].value-b.values[metric].value);
      for(let start=0;start<ordered.length;){
        let end=start+1;
        while(end<ordered.length&&ordered[end].values[metric].value===ordered[start].values[metric].value)end++;
        const percentile=(start+(end-start)/2)/ordered.length;
        for(let index=start;index<end;index++)ordered[index].values[metric].percentile=percentile;
        start=end;
      }
    }
    const reference=measured[0];
    const destination=options.transfer?player.team:null;
    const ranked=measured.slice(1).filter(p=>(!options.league||p.sample.row.name===options.league)&&
      (!destination||(normalize(p.player.team)!==normalize(destination)&&twinsVerifiedClub(p.player))))
      .map(p=>({...p,distance:10*Math.sqrt(fields.reduce((sum,metric)=>
        sum+(p.values[metric].percentile-reference.values[metric].percentile)**2,0)/fields.length)}))
      .sort((a,b)=>a.distance-b.distance||b.sample.minutes-a.sample.minutes||
        String(a.player.id).localeCompare(String(b.player.id)));
    const budget=Number(options.budget);
    const results=[];
    for(const p of ranked){
      if(budget>0){
        const model=pricedPlayer(p.player);
        if(model.index?.proxy||!Number.isFinite(model.estimate)||model.estimate>budget)continue;
        p.modelValue=model.estimate;
      }
      results.push(p);
      if(results.length===10)break;
    }
    const clubPeers=destination?players.filter(p=>normalize(p.team)===normalize(destination)&&
      twinsVerifiedClub(p)&&roleFor(p).role===role&&twinsObservedProfile(p,period)).length:null;
    return {role,source,leagues,fields,reference,results,cohort:pool.length,clubPeers,
            scope:new Set(pool.map(p=>p.sample.row.name)).size};
  }

  function renderTwinsProfile(player){
    const panel=$('statisticalTwins');
    if(!panel)return;
    const ru=state.language==='ru', tr=(r,e)=>ru?r:e;
    const pid=String(player.id);
    if(twinsPlayerId===pid&&panel.dataset.locale===state.language)return;
    twinsPlayerId=pid;
    panel.dataset.locale=state.language;
    panel.open=false;
    panel.querySelector('summary').textContent=tr('Статистические аналоги','Statistical Twins');
    const area=panel.querySelector('div');
    const transferToggle=twinsVerifiedClub(player)?'<label class="twins-mode"><input type="checkbox" name="transfer"> '+
      tr('Трансферный подбор для ','Transfer shortlist for ')+esc(player.team)+'</label>':'';
    area.innerHTML='<form class="twins-controls"><label>'+tr('Сезон','Season')+
      '<select name="period"><option value="current">2026/27 · 2026</option>'+
      '<option value="previous">2025/26 · 2025</option><option value="older">2024/25 · 2024</option></select></label>'+
      '<label>'+tr('Лига кандидата','Candidate league')+'<select name="league"><option value="">'+
      tr('Все сопоставимые','All comparable')+'</option></select></label>'+
      '<label>'+tr('Стоимость по модели','TransferLab model value')+'<select name="budget"><option value="">'+
      tr('Без ограничения','Any amount')+'</option><option value="5">≤ €5m</option><option value="10">≤ €10m</option>'+
      '<option value="20">≤ €20m</option><option value="50">≤ €50m</option></select></label>'+
      '<button type="submit">'+tr('Найти аналоги','Find twins')+'</button>'+transferToggle+'</form>'+
      '<p class="twins-status" aria-live="polite">'+tr('Национальные чемпионаты, от 450 минут.','Domestic leagues, at least 450 minutes.')+'</p>'+
      '<div class="twins-results"></div><div class="twins-comparison"></div>';
    const form=area.querySelector('form'), status=area.querySelector('.twins-status');
    const results=area.querySelector('.twins-results'), comparison=area.querySelector('.twins-comparison');
    const period=form.elements.namedItem('period'), league=form.elements.namedItem('league');
    const budget=form.elements.namedItem('budget');
    const transfer=form.elements.namedItem('transfer');
    const search=()=>{
      results.replaceChildren();
      comparison.replaceChildren();
      if(transfer?.checked&&!budget.value){
        status.textContent=tr('Укажи предел стоимости по модели для подбора.','Choose a model value limit for the transfer shortlist.');
        budget.focus();
        return;
      }
      const match=statisticalTwins(player,{period:period.value,league:league.value,
        budget:budget.value,transfer:transfer?.checked});
      const selectedLeague=league.value;
      league.replaceChildren(new Option(tr('Все сопоставимые','All comparable'),''));
      for(const name of match.leagues||[])league.add(new Option(name,name,false,name===selectedLeague));
      if(match.error){
        status.textContent=match.error==='anchor'?
          tr('В этом сезоне пока мало подтверждённых минут.','This season has insufficient verified minutes.'):
          tr('Недостаточно сравнимых данных по шести метрикам одной позиции.','Too few comparable observations on six metrics for this role.');
        return;
      }
      const plural=new Intl.PluralRules(ru?'ru-RU':'en-GB');
      const playersLabel=ru?({one:'сопоставимый игрок',few:'сопоставимых игрока',many:'сопоставимых игроков'}[plural.select(match.cohort)]):
        match.cohort===1?'comparable player':'comparable players';
      const leaguesLabel=ru?({one:'лига',few:'лиги',many:'лиг'}[plural.select(match.scope)]):
        match.scope===1?'league':'leagues';
      const stamp=row=>String(row.last_match_date||row.source_as_of||row.as_of||'').slice(0,10);
      const referenceDate=stamp(match.reference.sample.row);
      status.textContent=match.role+' · '+twinsSources[match.source]+' · '+match.cohort+' '+
        playersLabel+' · '+match.scope+' '+leaguesLabel+' · '+
        match.fields.length+' '+tr('метрик на 90 минут','per-90 metrics')+' · '+tr('меньше означает ближе','lower means closer');
      if(/^\d{4}-\d{2}-\d{2}$/.test(referenceDate))
        status.textContent+=' · '+tr('данные профиля на ','profile data through ')+referenceDate;
      if(transfer?.checked)status.textContent+=' · '+player.team+' · '+
        tr('игроков этой роли с данными в клубе — ','players with evidence in this role at the club — ')+match.clubPeers+
        ' · '+tr('стоимость по модели','model value');
      if(!match.results.length){
        results.textContent=tr('По выбранным фильтрам кандидатов нет.','No candidates meet these filters.');
        return;
      }
      window.TransferLabTraffic?.tool(transfer?.checked?'smart_transfers':'statistical_twins');
      const format=new Intl.NumberFormat(ru?'ru-RU':'en-GB',{maximumFractionDigits:2});
      const distance=new Intl.NumberFormat(ru?'ru-RU':'en-GB',{minimumFractionDigits:2,maximumFractionDigits:2});
      function showCandidate(candidate){
        const reference=match.reference;
        const rows=match.fields.map(metric=>{
          const a=reference.values[metric], b=candidate.values[metric];
          return '<tr><th scope="row">'+esc(twinsMetricLabels[metric][ru?0:1])+'</th><td>'+format.format(a.value)+
            '</td><td>'+format.format(b.value)+'</td><td><span class="twins-meter" aria-hidden="true"><i style="width:'+
            Math.round(a.percentile*100)+'%"></i><i style="width:'+Math.round(b.percentile*100)+'%"></i></span></td></tr>';
        }).join('');
        comparison.innerHTML='<table><caption>'+tr('Показатели на 90 минут','Per 90 minutes')+
          '</caption><thead><tr><th scope="col">'+tr('Метрика','Metric')+'</th><th scope="col">'+esc(player.name)+
          '</th><th scope="col">'+esc(candidate.player.name)+'</th><th scope="col">'+tr('Процентили','Percentiles')+
          '</th></tr></thead><tbody>'+rows+'</tbody></table>';
      }
      for(const [index,candidate] of match.results.entries()){
        const button=document.createElement('button');
        button.type='button';
        button.className='twins-candidate';
        const value=transfer?.checked?' · €'+format.format(candidate.modelValue)+'m':'';
        const club=transfer?.checked?esc(candidate.player.team)+' · ':'';
        button.innerHTML='<span><strong>'+esc(candidate.player.name)+'</strong><small>'+
          club+esc(candidate.sample.row.name)+' · '+format.format(candidate.sample.minutes)+' '+tr('мин','min')+value+
          '</small></span><b>'+distance.format(candidate.distance)+' / 10</b>';
        button.setAttribute('aria-pressed',String(index===0));
        button.addEventListener('click',()=>{
          for(const item of results.children)item.setAttribute('aria-pressed',String(item===button));
          showCandidate(candidate);
        });
        results.append(button);
      }
      showCandidate(match.results[0]);
    };
    period.addEventListener('change',()=>{league.value='';search();});
    transfer?.addEventListener('change',()=>{
      period.disabled=transfer.checked;
      if(transfer.checked)period.value='current';
      league.value='';
      if(transfer.checked)budget.focus();
    });
    form.addEventListener('submit',event=>{event.preventDefault();search();});
  }
