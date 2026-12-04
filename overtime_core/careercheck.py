"""Career check (1.02 plan F6c): read-only findings for the career saves of a player, before Play and in the Logs window.

Be a Pro (`BeAPro*`): the league-shape rules of re/scripts/bap_check.py, ported here (not imported from re/). A career
made by the old Be a Pro start has Seattle (499) at row 31 farming to an NHL club whose own roster sat on no team;
that is the 2026-11-18 crash (docs/notes/unreachable-and-bap-crash.md). Only that named shape says "will crash".
Franchise / Be a GM (`BeAGM*`): the league an older Overtime saved for a new Classic career (expansion32 without
classic32, before 1.00.0: 31 GM rows, Seattle in Utah's place farming to an NHL club; lab r20) is named too; Be a Pro
gets the same rule. Be a GM and Season (`Season*`): rosterupdate.key_problems on whatever roster tables the save holds.

Pure: takes tables (anything with .count and .row(i) -> mapping) or a read save; never writes a file.
"""
import os

from . import modesave, rosterupdate

SEATTLE, COACHELLA, UTAH = 499, 498, 22
MIN_NHL_ROSTER = 20
SEATTLE_ROW, UTAH_ROW = 22, 31
NHL_TEAMS, STOCK_TEAMS = 32, 31

OLD_CRASH = 'This {kind} career was made by an older Overtime and will crash when you sim. Start a new career.'
NAMED_CRASH = OLD_CRASH.format(kind='Be a Pro')
LAYOUT = ("This Be a Pro career's league is not the one a 32-team start makes. "
          'It may crash when you sim. Start a new career if it does.')
KEYS = 'This {kind} career has roster keys out of order. Start a new career if the game crashes.'

KINDS = (('BeAPro', 'bap'), ('BeAGM', 'gm'), ('Season', 'season'))


def kind_of(slot):
    for prefix, kind in KINDS:
        if slot.startswith(prefix):
            return kind
    return None


def _rows(table):
    return [table.row(i) for i in range(table.count)]


def e32_alone(tables):
    """True for the league an older Overtime (expansion32 without classic32, before 1.00.0) saved for a new Classic
    career (lab r20, docs/notes/classic32-sim-crash.md): 31 GM rows, Seattle in an NHL row, no Utah anywhere, and
    Seattle farming to an NHL club. Careers of that start crashed in sims at libc+0x191a5 (lab r2, r19)."""
    nhl = tables['leaguegmdata'].count
    rows = _rows(tables['leagueteams'])
    by_id = {r['teamid']: i for i, r in enumerate(rows)}
    sea = by_id.get(SEATTLE)
    return (nhl == STOCK_TEAMS and UTAH not in by_id and sea is not None and sea < nhl
            and 0 <= rows[sea]['ahlaffiliate'] < nhl)


def gm_findings(tables):
    """League findings for a Franchise (Be a GM) career: only the named older-Overtime shape. Other shapes (Seattle at
    row 31, an Expansion club before its draft, a short roster mid-season) have no crash evidence and say nothing."""
    return [{'crash': True, 'text': OLD_CRASH.format(kind='Franchise')}] if e32_alone(tables) else []


def bap_findings(tables):
    """[{'crash': bool, 'text': str}] for one Be a Pro league. `tables` maps table names to tables with .count and
    .row(i) (leagueteams, leaguerostertable, leaguegmdata). A named crash shape is reported alone."""
    if e32_alone(tables):
        return [{'crash': True, 'text': NAMED_CRASH}]
    rows = _rows(tables['leagueteams'])
    team_of = {}
    for r in _rows(tables['leaguerostertable']):
        team_of[r['team']] = team_of.get(r['team'], 0) + 1
    by_id = {r['teamid']: i for i, r in enumerate(rows)}
    sea = by_id.get(SEATTLE)
    has_sea = sea is not None and sea < NHL_TEAMS     # the 32-team league: Seattle sits in an NHL row
    nhl = NHL_TEAMS if has_sea else STOCK_TEAMS

    def count(row):
        return team_of.get(row, 0)

    if has_sea and sea == 31 and 0 <= rows[sea]['ahlaffiliate'] < nhl \
            and count(rows[sea]['ahlaffiliate']) < MIN_NHL_ROSTER:
        return [{'crash': True, 'text': NAMED_CRASH}]

    out = []
    gm = tables['leaguegmdata'].count
    if gm != nhl:
        out.append(f'{gm} GM rows, not {nhl}')
    if has_sea:
        if sea != SEATTLE_ROW:
            out.append(f'Seattle is row {sea}, not {SEATTLE_ROW}')
        if by_id.get(UTAH) != UTAH_ROW:
            out.append(f'Utah is row {by_id.get(UTAH)}, not {UTAH_ROW}')
        cv = by_id.get(COACHELLA)
        if cv is None or rows[sea]['ahlaffiliate'] != cv:
            out.append('Seattle does not farm to Coachella Valley')
    for i in range(nhl):
        aff = rows[i]['ahlaffiliate']
        if 0 <= aff < nhl:
            out.append(f'{rows[i]["abbrname"]} farms to the NHL club {rows[aff]["abbrname"]}')
        if count(i) < MIN_NHL_ROSTER:
            out.append(f'{rows[i]["abbrname"]} has {count(i)} players')
    farms = {}
    for i in range(nhl):
        if rows[i]['ahlaffiliate'] >= 0:
            farms[rows[i]['ahlaffiliate']] = farms.get(rows[i]['ahlaffiliate'], 0) + 1
    out += [f'{rows[a]["abbrname"]} is the farm team of {n} NHL clubs' for a, n in farms.items() if n > 1]
    return [{'crash': False, 'text': LAYOUT, 'detail': '; '.join(out[:3])}] if out else []


def key_findings(db, kind):
    """rosterupdate.key_problems on one database of a Be a GM or Season save."""
    probs = rosterupdate.key_problems(db)
    if not probs:
        return []
    return [{'crash': False, 'text': KEYS.format(kind=kind_of_word(kind)), 'detail': probs[0]}]


def kind_of_word(kind):
    return {'gm': 'Be a GM', 'season': 'Season'}.get(kind, 'league')


def _league_tables(save):
    """Table name -> table of the league database (the last database chunk, as bap_check reads it)."""
    chunks = [db for f in save.files.values() for db in (f.chunk_dbs or [])]
    if not chunks:
        raise ValueError('no league database')
    return {(t.meta.name if t.meta else t.tag): t for t in chunks[-1].tables}


def check_save(save, slot):
    """Findings for a read ModeSave of career `slot`: {'slot', 'kind', 'status', 'findings'}. status is 'ok',
    'problem' or 'skipped' (not a career kind). A save that cannot be read gives 'unreadable' and no finding."""
    kind = kind_of(slot)
    if kind is None:
        return {'slot': slot, 'kind': None, 'status': 'skipped', 'findings': []}
    try:
        if kind == 'bap':
            found = bap_findings(_league_tables(save))
        else:
            found = []
            if kind == 'gm':
                try:
                    league = _league_tables(save)
                    if 'leagueteams' in league and 'leaguegmdata' in league:
                        found += gm_findings(league)
                except Exception:   # noqa: BLE001 (no league, or an odd one: the roster keys are still checked)
                    pass
            for db in save.databases.values():
                found += key_findings(db, kind)
    except Exception:   # noqa: BLE001 (a save we cannot read is no finding; never an error into Play or the Logs)
        return {'slot': slot, 'kind': kind, 'status': 'unreadable', 'findings': []}
    return {'slot': slot, 'kind': kind, 'status': 'problem' if found else 'ok', 'findings': found}


def check_folder(folder, schema):
    """Read one career folder (read-only) and check it. Never raises."""
    slot = os.path.basename(os.path.normpath(folder))
    if kind_of(slot) is None:
        return {'slot': slot, 'kind': None, 'status': 'skipped', 'findings': []}
    try:
        save = modesave.read(folder, schema)
    except Exception:   # noqa: BLE001
        return {'slot': slot, 'kind': kind_of(slot), 'status': 'unreadable', 'findings': []}
    return check_save(save, slot)
