"""Compare positive identity evidence before attaching observations to a profile."""
from datetime import date


BIRTH_FIELDS=('birth','birth_date','date_of_birth','dob','dob_tm','dateOfBirth','birthDate','dateBorn')
PROVIDER_FIELDS=(('tm_player_id','transfermarkt_id','tm_id','idTransferMkt'),('pl_code','fpl_code'),
                 ('api_football_id','api_id'),('pitch_id',),('sofaId',),('sportsdb_id','idPlayer'))


def birth_dates(record):
    dates=set()
    for field in BIRTH_FIELDS:
        value=record.get(field)
        if isinstance(value,dict):
            value=value.get('date')
        try:
            day=str(value or '')[:10]
            if date.fromisoformat(day).isoformat()==day:
                dates.add(day)
        except ValueError:
            pass
    return dates


def provider_ids(record,fields):
    return {str(record[key]) for key in fields if record.get(key) not in (None,'')}


def identity_conflict(left,right):
    if len(birth_dates(left)|birth_dates(right))>1:
        return 'conflicting_birth_dates'
    for fields in PROVIDER_FIELDS:
        old=provider_ids(left,fields)
        new=provider_ids(right,fields)
        if old and new and old!=new:
            return 'conflicting_external_ids'
    return None


def same_birth(left,right):
    dates=birth_dates(left)
    return len(dates)==1 and dates==birth_dates(right)


def same_provider_id(left,right):
    return any(len(ids:=provider_ids(left,fields))==1 and ids==provider_ids(right,fields)
               for fields in PROVIDER_FIELDS)
