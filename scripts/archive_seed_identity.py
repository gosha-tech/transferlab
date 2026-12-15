"""Reconcile the frozen five-league observations against the player registry."""
from collections import Counter, defaultdict
from hashlib import sha1, sha256
import json
import unicodedata
from player_competitions import archive_competition_id
from player_identity import identity_conflict, same_birth, same_provider_id


SEASON = '2025/26'
# Earliest verifiable copy of the archive in Git, b3aef1205fd0d3308de09b4949f563a55c855b6d.
ARCHIVE_KNOWN_AT = '2026-11-16T20:17:21Z'
REVIEWED_MEMBERSHIPS = {
    ('Akor Adams', 'Sevilla', 'La Liga'): ('seed-0068',
        'https://sevillafc.es/actualidad/noticias/agreement-akor-adams-transfer-venezia'),
    ('David Affengruber', 'Elche', 'La Liga'): ('442299',
        'https://www.fulhamfc.com/news/2026/september/01/david-affengruber-joins-fulham/'),
    ('Giorgi Abuashvili', 'Metz', 'Ligue 1'): ('fbref2526-giorgi-abuashvili',
        'https://www.fcmetz.com/articles/metz-auxerre'),
    ('Karim Adeyemi', 'Dortmund', 'Bundesliga'): ('seed-0164',
        'https://www.bvb.de/de/en/news/news-overview/news.html/2026/7/23/Karim-Adeyemi-is-transferring-to-FC-Barcelona.html'),
    ('Mathieu Acapandié', 'Nantes', 'Ligue 1'): ('fbref2526-mathieu-acapandie',
        'https://hajduk.hr/eng/first-team/mathieu-acapandie/22'),
    ('Michel Aebischer', 'Pisa', 'Serie A'): ('fbref2526-michel-aebischer',
        'https://pisasportingclub.com/michel-aebischer-passa-allunion-berlino/'),
    ('Nayef Aguerd', 'West Ham United', 'Premier League'): ('seed-0233',
        'https://www.whufc.com/en/news/west-ham-united-mens-team-reunited-pre-season-begins'),
    ('Simon Adingra', 'Monaco', 'Ligue 1'): ('535818',
        'https://www.asmonaco.com/en/news/simon-adingra-joins-as-monaco'),
    ('Tay Abed', 'Levante', 'La Liga'): ('fbref2526-tay-abed',
        'https://www.realvalladolid.es/noticias/tay-abed-electricidad-para-las-bandas'),
    ('Matthis Abline', 'Nantes', 'Ligue 1'): ('fbref2526-matthis-abline',
        'https://www.asmonaco.com/fr/news/communique-matthis-abline-est-rouge-et-blanc'),
    ('Dapo Afolayan', 'St Pauli', 'Bundesliga'): ('fbref2526-dapo-afolayan',
        'https://datencenter.dfb.de/datencenter/personen/oladapo-afolayan/spieler'),
    ('Francis Abu', 'Toulouse', 'Ligue 1'): ('fbref2526-francis-abu',
        'https://www.toulousefc.com/play/blog/2025/08/l-international-ghaneen-abu-francis-est-toulousain'),
    ('Abner', 'Lyon', 'Ligue 1'): ('fbref2526-abner',
        'https://www.ol.fr/en/news/abner-i-wanted-this-challenge-for-my-career'),
    ('Brenden Aaronson', 'Leeds United', 'Premier League'): ('427637',
        'https://www.leedsunited.com/en/news/brenden-aaronson-signs-a-new-deal-with-the-whites'),
}
REVIEWED_FALLBACKS={'fbref2526-dapo-afolayan','fbref2526-francis-abu'}

ROSTER_CLUB_LABELS = {
    ('Premier League', 'afc bournemouth'): 'bournemouth',
    ('Premier League', 'man city'): 'manchester city',
    ('Bundesliga', '1. fc koln'): 'koln',
}
FIVE_LEAGUE_IDS={'Premier League':'39','La Liga':'140','Bundesliga':'78','Serie A':'135','Ligue 1':'61'}


def normalize(value):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD', str(value).casefold())
                            if not unicodedata.combining(c)).split())


def identity_fields(row):
    return tuple(row.get(key) or '' for key in ('name', 'team', 'league'))


def roster_key(row):
    name, club, league = identity_fields(row)
    club = normalize(club)
    return normalize(name), ROSTER_CLUB_LABELS.get((league, club), club), league


def has_archive_proof(raw, player, competition_rows):
    # The registered archive-only ID was produced from this exact source tuple.
    name,club,league=identity_fields(raw)
    source_id='archive-'+sha1(f'{league}|{club}|{name}'.encode()).hexdigest()[:14]
    if str(player['id'])==source_id or same_birth(raw,player) or same_provider_id(raw,player):
        return True
    league_id=FIVE_LEAGUE_IDS.get(league)
    if league_id is None:
        return False
    # An independently identified archive already covers this player's league.
    # Link for provenance only when that richer coverage exists.
    return any(row.get('source')=='historical_appearances' and (row.get('stats',{}).get('matches') or 0)>0
               and archive_competition_id(row.get('id'))==archive_competition_id(league_id)
               for row in competition_rows.get(str(player['id']),()))


def reconcile_archive(rows, players, competition_rows):
    """Retain the source rows and assign only reviewed or exact roster identities."""
    registry = {str(player['id']): player for player in players}
    exact = defaultdict(list)
    by_name = defaultdict(list)
    for pid, player in registry.items():
        key = roster_key(player)
        exact[key].append(pid)
        by_name[key[0]].append(pid)
    ledger = []
    hashes = Counter()
    for number, raw in enumerate(rows):
        fields = identity_fields(raw)
        key = roster_key(raw)
        encoded = json.dumps(raw, ensure_ascii=False, sort_keys=True,
                             separators=(',', ':')).encode('utf-8')
        key_hash = sha256(b'cross5\x002025/26\x00' + encoded).hexdigest()
        hashes[key_hash] += 1
        item = {'row_index': number, 'observation_id': key_hash,
                'first_known_at': ARCHIVE_KNOWN_AT}
        reviewed = REVIEWED_MEMBERSHIPS.get(fields)
        matches = exact.get(key, [])
        stable=[pid for pid in matches if same_provider_id(raw,registry[pid])
                and not identity_conflict(raw,registry[pid])] if len(matches)>1 else []
        candidate=reviewed[0] if reviewed else matches[0] if len(matches)==1 else stable[0] if len(stable)==1 else None
        person=registry.get(candidate)
        conflict=identity_conflict(raw,person) if person else None
        if not all(fields):
            item.update(status='rejected', reason='missing_identity_fields')
        elif conflict:
            item.update(status='unresolved',reason=conflict,candidates=[candidate])
        elif reviewed and person and normalize(person['name']) == key[0]:
            item.update(status='linked', player_id=reviewed[0], reason='reviewed_club_membership',
                        evidence_url=reviewed[1], use_for_fallback=(candidate in REVIEWED_FALLBACKS and
                            not any(r.get('stats') for r in competition_rows.get(candidate,()))))
        elif person and not reviewed and has_archive_proof(raw,person,competition_rows):
            pid = candidate
            item.update(status='linked', player_id=pid, reason='corroborated_archive_identity',
                        use_for_fallback=not any(r.get('stats') for r in competition_rows.get(pid, ())))
        else:
            item.update(status='unresolved', candidates=sorted(by_name.get(key[0], ())),
                        reason='multiple_exact_matches' if len(matches) > 1 else 'membership_unverified')
        if fields == ('Nayef Aguerd', 'West Ham United', 'Premier League'):
            item['statistics_note'] = 'Archived aggregate conflicts with competition appearances; retain for review.'
        ledger.append(item)
    # Multiple undated aggregates cannot establish disjoint match coverage.
    by_player = Counter(item['player_id'] for item in ledger if item['status'] == 'linked')
    for item in ledger:
        if item.get('use_for_fallback') and by_player[item['player_id']] > 1:
            item['use_for_fallback'] = False
    return {'provider': 'cross5', 'season': SEASON, 'rows': ledger,
            'duplicate_rows': sum(count - 1 for count in hashes.values())}
