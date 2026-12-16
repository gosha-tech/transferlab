"""Resolve verified club labels into persistent IDs before applying model tiers."""
from collections import Counter, defaultdict
import re
import unicodedata


ASSOCIATIONS = {
    'Premier League':'ENG', 'Championship':'ENG', 'EFL Championship':'ENG',
    'League One':'ENG', 'League Two':'ENG',
    'Bundesliga':'GER', '2. Bundesliga':'GER', '3. Liga':'GER', 'Austrian Bundesliga':'AUT',
    'La Liga':'ESP', 'Segunda División':'ESP', 'Ligue 1':'FRA', 'Ligue 2':'FRA',
    'Serie A':'ITA', 'Serie B':'ITA', 'Primeira Liga':'POR', 'Liga Portugal 2':'POR',
    'Eredivisie':'NED', 'Eerste Divisie':'NED', 'Belgian Pro League':'BEL',
    'Süper Lig':'TUR', 'Saudi Pro League':'KSA', 'MLS':'MLS', 'Brasileirão':'BRA',
    'Argentine Primera División':'ARG', 'A-League Men':'AUS-NZ', 'K League 1':'KOR',
    'J1 League':'JPN', 'Liga MX':'MEX', 'Allsvenskan':'SWE', 'Eliteserien':'NOR',
    'Scottish Premiership':'SCO', 'Danish Superliga':'DEN', 'Greek Super League':'GRE',
    'Czech First League':'CZE', 'Ekstraklasa':'POL', 'Croatian HNL':'CRO',
    'Romanian SuperLiga':'ROU', 'Russian Premier League':'RUS', 'Serbian SuperLiga':'SRB',
    'Swiss Super League':'SUI', 'Ukrainian Premier League':'UKR', 'Egyptian Premier League':'EGY',
}
TIERS = {'elite', 'strong', 'upper', 'standard'}


def club_label(value):
    text = unicodedata.normalize('NFKD', str(value or '').casefold())
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return ' '.join(''.join(c if c.isalnum() else ' ' for c in text).split())


class ClubIdentities:
    def __init__(self, manifest):
        if manifest.get('version') != '2026-12-14.v1':
            raise ValueError('Unsupported club identity version')
        self.clubs = {}
        self.labels = defaultdict(set)
        self.providers = defaultdict(set)
        self.version = manifest['version']
        self.tiers = dict(manifest['tiers'])
        for club in manifest['clubs']:
            pid = club['id']
            association = club['association']
            if (not re.fullmatch(r'tl:club:[a-z0-9:-]+', pid) or pid in self.clubs
                    or association not in ASSOCIATIONS.values() or not club['source'].startswith('https://')):
                raise ValueError('Invalid or duplicate club reference ' + pid)
            self.clubs[pid] = club
            for alias in (club['name'], *club['aliases']):
                label = club_label(alias)
                if label:
                    self.labels[association, label].add(pid)
            for key, value in club.get('provider_ids', {}).items():
                self.providers[key, str(value)].add(pid)
        if self.tiers.keys() - self.clubs.keys() or set(self.tiers.values()) - TIERS:
            raise ValueError('Club tier references an invalid ID or tier')

    def resolve(self, association, team, provider=None, external_id=None):
        # A unique provider ID can resolve a label collision. An explicit
        # provider/association conflict always needs review.
        if provider and external_id is not None:
            ids = self.providers.get((provider, str(external_id)), set())
            if ids:
                if len(ids) == 1:
                    pid = next(iter(ids))
                    if self.clubs[pid]['association'] == association:
                        return pid, 'provider_id'
                return None, 'provider_conflict'
        ids = self.labels.get((association, club_label(team)), set())
        if len(ids) == 1:
            return next(iter(ids)), 'verified_alias'
        return None, 'ambiguous_alias' if ids else 'unresolved_club'

    def attach(self, players):
        counts = Counter()
        for player in players:
            association = player.get('clubAssociation') or ASSOCIATIONS.get(player.get('league'))
            pid, status = self.resolve(association, player.get('team'),
                                       player.get('clubProvider'), player.get('clubExternalId'))
            player['clubId'] = pid
            counts[status] += 1
        return dict(sorted(counts.items()))
