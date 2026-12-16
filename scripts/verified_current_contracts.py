#!/usr/bin/env python3
"""Attach independently verified current player contracts, without fabricating expiries.

Sources must verify the exact player and current team. The archival contract
field remains separately visible if a live official source is unavailable.
"""
import datetime as dt
import json
import pathlib
import re
from collections import defaultdict
from player_competitions import norm
from player_identity import identity_conflict
from sync_pitchapi import team_norm

ROOT=pathlib.Path(__file__).resolve().parents[1]
MANIFEST=ROOT/'data'/'verified_current_contracts.json'

def apply(players,manifest,as_of=None):
    today=as_of or dt.date.today()
    names=defaultdict(list)
    by_id={}
    for p in players:
        names[norm(p.get('name'))].append(p)
        by_id[str(p.get('id'))]=p
    verified=skipped=provider_reconciled=0
    for entry in manifest.get('players') or []:
        player_id=entry.get('player_id')
        name=norm(entry.get('name'))
        if player_id is None:
            candidates=names.get(name,[])
            p=candidates[0] if len(candidates)==1 else None
        else:
            p=by_id.get(str(player_id))
        if (not p or norm(p.get('name'))!=name or identity_conflict(p,entry) or
            (entry.get('birth') and str(p.get('birth') or '')[:10]!=entry['birth'])):
            skipped+=1
            continue
        source=str(entry.get('source_url') or '')
        club=str(entry.get('club') or '')
        expiry=str(entry.get('expires_on') or '')
        month=str(entry.get('expires_month') or '')
        year=str(entry.get('expires_year') or '')
        verified_as_of=str(entry.get('verified_as_of') or '')
        published=str(entry.get('announced_on') or '')
        if (not source.startswith('https://') or
            not club or team_norm(club)!=team_norm(p.get('team')) or
            sum(bool(value) for value in (expiry,month,year))!=1 or
            not re.fullmatch(r'20\d{2}-\d{2}-\d{2}' if expiry else r'20\d{2}-\d{2}' if month else r'20\d{2}',
                             expiry or month or year)):
            skipped+=1
            continue
        try:
            verified_day=dt.date.fromisoformat(verified_as_of)
            published_day=dt.date.fromisoformat(published) if published else verified_day
            if published_day>verified_day or verified_day>today:
                skipped+=1
                continue
            if (expiry and dt.date.fromisoformat(expiry)<today) or (
                    year and int(year)<=today.year):
                skipped+=1
                continue
            if month and today.replace(day=1)>dt.date.fromisoformat(month+'-01'):
                skipped+=1
                continue
        except ValueError:
            skipped+=1
            continue
        replaces_provider=(entry.get('club_disclosed') is True and
                           p.get('contractSource')=='pl-catalogue')
        if not replaces_provider and (p.get('contractUntilCurrent') or (year and p.get('contractThroughYear'))):
            # A first-party update may supersede an aggregator's carried date.
            # Preserve other club-certified terms already applied to the roster.
            continue
        if replaces_provider:
            p.pop('contractUntilCurrent',None)
            p.pop('contractThroughYear',None)
            p.pop('contractTermLabel',None)
            provider_reconciled+=1
        if expiry:
            p['contractUntilCurrent']=expiry
            p.pop('contractThroughYear',None)
        else:
            p['contractThroughYear']=year or month[:4]
            if entry.get('term_label') or month:
                p['contractTermLabel']=entry.get('term_label') or month
        p['contractSource']=source
        p['contractSourceAsOf']=verified_as_of
        if str(entry.get('term_source_url') or '').startswith('https://'):
            p['contractTermSource']=entry['term_source_url']
        if published:
            p['contractSourcePublishedOn']=published
        p['contractPrecision']='day_verified' if expiry else 'month_verified' if month else 'year_only'
        verified+=1
    return {'added_current_verified':verified,'rejected_or_unmatched':skipped,
            'provider_terms_reconciled':provider_reconciled}

def selftest():
    ppl=[{'id':'a','name':'Nuno Mendes','team':'Paris Saint-Germain'},
         {'id':'b','name':'Another','team':'Arsenal'},
         {'id':'c','name':'Another','team':'AZ Alkmaar','birth':'2000-01-01'}]
    example={'players':[
        {'name':'Nuno Mendes','club':'Paris Saint-Germain','expires_on':'2029-06-30',
         'verified_as_of':'2026-11-22','source_url':'https://www.psg.fr/en/example'},
        {'name':'Another','club':'PSG','expires_on':'2028-06-30',
         'verified_as_of':'2026-11-22','source_url':'https://example.com'},
        {'player_id':'c','name':'Another','birth':'2000-01-01','club':'AZ Alkmaar',
         'expires_year':2030,'announced_on':'2026-08-04','verified_as_of':'2026-11-22',
         'source_url':'https://az.nl/example'}]}
    report=apply(ppl,example,dt.date(2026,12,2))
    assert report['added_current_verified']==2 and report['rejected_or_unmatched']==1
    assert ppl[0]['contractUntilCurrent']=='2029-06-30' and 'contractUntilCurrent' not in ppl[1]
    assert ppl[2]['contractThroughYear']=='2030' and 'contractUntilCurrent' not in ppl[2]
    example['players'][-1]['birth']='2000-01-02'
    assert apply(ppl,example,dt.date(2026,12,2))['rejected_or_unmatched']==2
    monthly={'players':[{'name':'Another','player_id':'c','club':'AZ Alkmaar',
             'expires_month':'2027-06','verified_as_of':'2026-12-02','source_url':'https://az.nl/example'}]}
    three={'id':'c','name':'Another','team':'AZ Alkmaar'}
    assert apply([dict(three)],monthly,dt.date(2027,7,1))['added_current_verified']==0
    assert apply([three],monthly,dt.date(2027,6,30))['added_current_verified']==1
    assert three['contractPrecision']=='month_verified' and 'contractUntilCurrent' not in three
    stale={**three,'contractUntilCurrent':'2027-06-30','contractSource':'pl-catalogue'}
    monthly['players'][0].update(expires_month='2028-06',club_disclosed=True)
    assert apply([stale],monthly,dt.date(2026,12,15))['provider_terms_reconciled']==1
    assert stale['contractPrecision']=='month_verified' and 'contractUntilCurrent' not in stale
    assert stale['contractThroughYear']=='2028'
    print('Unique identity + verified current club contract checks PASS')
if __name__=='__main__':selftest()
