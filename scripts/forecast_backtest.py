#!/usr/bin/env python3
"""Leakage-safe evaluation of real pre-transfer price forecasts.

Only already-archived, dated forecasts made before reported deals qualify.
An August or November evaluation of a July deal does NOT qualify.
Transfer fees differ from market valuations; this is a diagnostic, not a
statistical claim that exact transaction price is predictable.
"""
from __future__ import annotations
from datetime import date
from statistics import mean, median
from math import isfinite
import json
from collections import defaultdict

def date_or_none(value):
    try: return date.fromisoformat(str(value)[:10])
    except (ValueError,TypeError): return None

CONFIRMED_FEES = {'club_disclosed_guaranteed_fee', 'audited_fixed_consideration'}


def positive(value):
    return type(value) in (int,float) and isfinite(value) and value>0


def market_before(series, cutoff, max_age_days=180):
    days={}
    for row in series:
        if not isinstance(row,(tuple,list)) or len(row)!=2:
            continue
        observed,value=row
        published=date_or_none(observed)
        if published and 0<(cutoff-published).days<=max_age_days and positive(value):
            days.setdefault(published,set()).add(float(value))
    for day in sorted(days,reverse=True):
        if len(days[day])==1:
            return {'date':day.isoformat(),'eur_m':next(iter(days[day]))}
    return None


def errors_of(pairs):
    signed=[forecast-fee for forecast,fee in pairs]
    return {'sample':len(pairs),
            'mae_eur_m':round(mean(map(abs,signed)),2) if signed else None,
            'median_absolute_error_eur_m':round(median(map(abs,signed)),2) if signed else None,
            'median_absolute_percentage_error':round(median(abs(forecast-fee)/fee*100
                for forecast,fee in pairs),2) if signed else None,
            'median_signed_error_eur_m':round(median(signed),2) if signed else None}


def evaluate(moves, market=None):
    scored=[]
    paired_market=[]
    market_only=[]
    seen=set()
    total=0
    excluded={'without_historical_snapshot':0,'invalid_amount_or_date':0,
              'snapshot_not_before_transfer':0,'duplicate_deal':0,
              'unknown_or_non_permanent_deal':0,'guaranteed_fee_not_confirmed':0}
    market=market or {}
    for player_id,events in (moves or {}).items():
        if not isinstance(events,list):continue
        for event in events:
            total+=1
            if not isinstance(event,dict):
                excluded['invalid_amount_or_date']+=1;continue
            event_id=str(event.get('event_id') or event.get('date') or '')
            key=(str(player_id),str(event.get('date') or ''),str(event.get('from_club') or ''),
                 str(event.get('to_club') or ''))
            day=date_or_none(event.get('date'))
            fee=event.get('reported_fee_eur_m')
            if not day or not positive(fee):
                excluded['invalid_amount_or_date']+=1;continue
            if event.get('deal_kind')!='permanent':
                excluded['unknown_or_non_permanent_deal']+=1;continue
            if event.get('fee_status') not in CONFIRMED_FEES:
                excluded['guaranteed_fee_not_confirmed']+=1;continue
            if key in seen:
                excluded['duplicate_deal']+=1;continue
            seen.add(key)
            announced=date_or_none(event.get('announcement_date'))
            cutoff=min(day,announced) if announced else day
            series=market.get(str(player_id)) or []
            previous=event.get('pre_transfer_prediction')
            observed=market_before(series,cutoff)
            if observed:
                market_only.append((observed['eur_m'],float(fee)))
            if not previous:
                excluded['without_historical_snapshot']+=1;continue
            historical_day=date_or_none(previous.get('as_of'))
            forecast=previous.get('eur_m')
            if not historical_day or historical_day>=cutoff:
                excluded['snapshot_not_before_transfer']+=1;continue
            if (cutoff-historical_day).days>45:
                excluded['without_historical_snapshot']+=1;continue
            if not positive(forecast):
                excluded['invalid_amount_or_date']+=1;continue
            error=abs(float(forecast)-float(fee))
            paired=market_before(series,historical_day)
            if paired:
                paired_market.append((float(forecast),paired['eur_m'],float(fee)))
            scored.append({'player_id':str(player_id),'event_id':event_id,
               'deal_date':day.isoformat(),'forecast_cutoff':cutoff.isoformat(),'forecast_date':historical_day.isoformat(),
               'forecast_eur_m':round(float(forecast),2),'reported_fee_eur_m':round(float(fee),2),
               'absolute_error_eur_m':round(error,2),
               'absolute_percentage_error':round(error/float(fee)*100,2),
               'independent_market_before_forecast':paired,
               'role_at_forecast':previous.get('role'),'league_at_forecast':previous.get('league'),
               'age_at_forecast':previous.get('age'),
               'snapshot_commit':previous.get('model_commit') or None,
               'source':event.get('fee_source')})
    model=errors_of([(r['forecast_eur_m'],r['reported_fee_eur_m']) for r in scored])
    grouped={}
    for field in ('role_at_forecast','league_at_forecast'):
        groups=defaultdict(list)
        for row in scored:
            groups[row[field] or 'unknown'].append((row['forecast_eur_m'],row['reported_fee_eur_m']))
        grouped[field]={group:errors_of(pairs) for group,pairs in sorted(groups.items())}
    return {'schema_version':2,'deals_reviewed':total,
       'eligible_pre_deal_predictions':len(scored),
       **model,
       'market_only_benchmark':errors_of(market_only),
       'paired_same_cutoff_benchmark':{
           'transferlab':errors_of([(forecast,fee) for forecast,_,fee in paired_market]),
           'independent_market':errors_of([(price,fee) for _,price,fee in paired_market]),
       },
       'model_error_by_forecast_group':grouped,
       'exclusions':excluded,'evaluated_deals':scored,
       'method':'Permanent deals with a confirmed guaranteed EUR fee. Compare both forecasts on identical deals and information dates. Source valuation maximum age is 180 days.'}

def selftest():
    move={'event_id':'a','date':'2026-07-24','reported_fee_eur_m':70,'to_club':'A',
          'deal_kind':'permanent','fee_status':'club_disclosed_guaranteed_fee',
          'pre_transfer_prediction':{'as_of':'2026-07-20','eur_m':55}}
    wrong={**move,'event_id':'b','to_club':'B',
          'pre_transfer_prediction':{'as_of':'2026-11-22','eur_m':65}}
    missing={**move,'event_id':'c','to_club':'C','pre_transfer_prediction':None}
    announced={**move,'event_id':'early','to_club':'Earlier','announcement_date':'2026-07-20'}
    loan={**move,'event_id':'loan','to_club':'D','deal_kind':'loan'}
    reported={**move,'event_id':'reported','to_club':'E','fee_status':'reported_not_club_disclosed'}
    result=evaluate({'p1':[move,wrong,missing,announced,loan,reported]},
                    {'p1':[['2026-07-20',67],['2026-07-19',51],['2026-07-25',100]]})
    assert result['eligible_pre_deal_predictions']==1
    assert result['median_absolute_error_eur_m']==15
    assert result['median_absolute_percentage_error']==21.43
    assert result['exclusions']['snapshot_not_before_transfer']==2
    assert result['exclusions']['without_historical_snapshot']==1
    assert result['exclusions']['unknown_or_non_permanent_deal']==1
    assert result['exclusions']['guaranteed_fee_not_confirmed']==1
    assert result['paired_same_cutoff_benchmark']['independent_market']['mae_eur_m']==19
    assert result['paired_same_cutoff_benchmark']['transferlab']['sample']==1
    assert result['evaluated_deals'][0]['independent_market_before_forecast']['date']=='2026-07-19'
    assert evaluate({'x':[wrong,missing]})['median_absolute_percentage_error'] is None
    print('Leakage-safe transfer valuation backtest PASS')

if __name__=='__main__':
    import sys
    if '--self-test' in sys.argv:selftest()
    else:
        import re,pathlib
        path=pathlib.Path(sys.argv[1] if len(sys.argv)>1 else '_site/index.html')
        match=re.search(r'<script id="embeddedData" type="application/json">(.*?)</script>',path.read_text(encoding='utf-8'),re.S)
        if not match:raise RuntimeError('No embedded player data')
        root=json.loads(match.group(1))
        report=evaluate(root.get('verifiedTransfersByPlayer') or {},root.get('marketHistory5Y') or {})
        outfile=path.parent/'data'/'forecast_backtest.json'
        outfile.parent.mkdir(parents=True,exist_ok=True)
        outfile.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print('Historical price backtest:',report['eligible_pre_deal_predictions'],'eligible deals of',report['deals_reviewed'])
