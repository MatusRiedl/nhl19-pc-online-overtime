"""The open roster as spreadsheet tables (1.02 X) and a read file as an import plan. Nothing here changes the roster:
export reads the session, and plan() runs each row's values through roster_card.check (the card's own checks, so the
refusals and the OVR rule are the card's). sheets_ctl.py applies the plan and takes it back.

Sheets (overtime_core/sheets.py has the file side):
- About: format, app version, roster fingerprint, export time, legend (read only).
- Players: key game_id. Read only: playerindex, name and birth at export, age. Editable: first and last name, number,
  position, shoots, letter, born, country, height (cm), weight (kg), cap hit ($M), years, two-way, potential, and team
  (abbreviation or FA; changing it is a trade, made by sheets_teams before the cards are written).
- Skater ratings, Goalie ratings: key game_id; name and birth at export (read only); OVR (editable, the O7 rule);
  each rating under the card's label; the skill_* summaries read only.
"""
import datetime
import hashlib

from overtime_core import sheets as S
from overtime_core.roster import ALTERNATE, CAPTAIN

from .. import VERSION
from . import labels as L
from . import roster_card as RC

ABOUT, PLAYERS, SKATER, GOALIE = 'About', 'Players', 'Skater ratings', 'Goalie ratings'
LEGEND = ('Grey columns are read only: changing them does nothing. Blank cells change nothing. Rows match by game id, '
          'not by name. Formulas are refused: paste as values. Potential is a word from the list; two-way is one-way '
          'or two-way; letter is C, A or blank.')
# (key, header, editable)
PLAYER_COLUMNS = [
    ('game_id', 'Game id', False), ('playerindex', 'Player index', False),
    ('name', 'Name at export', False), ('birth', 'Birth at export', False), ('age', 'Age', False),
    ('first', 'First name', True), ('last', 'Last name', True), ('num', 'Number', True),
    ('pos', 'Position', True), ('shoots', 'Shoots', True), ('captain', 'Letter', True), ('born', 'Born', True),
    ('country', 'Country', True), ('height', 'Height (cm)', True), ('weight', 'Weight (kg)', True),
    ('salary', 'Cap hit ($M)', True), ('years', 'Years', True), ('twoway', 'Two-way', True),
    ('tier', 'Potential', True), ('team', 'Team', True),
]
RATING_LEAD = [('game_id', 'Game id', False), ('playerindex', 'Player index', False),
               ('name', 'Name at export', False), ('birth', 'Birth at export', False), ('ovr', 'OVR', True)]
CAPTAIN_TEXT = {'': 0, 'C': CAPTAIN, 'A': ALTERNATE}
CAPTAIN_WORD = {CAPTAIN: 'C', ALTERNATE: 'A'}
PLAYER_LABEL = {k: h for k, h, _e in PLAYER_COLUMNS}


class Refusal(dict):
    """{sheet, row, column, text}: one thing the import does not do, in words."""


def players(s):
    """The playerindex of every player the roster has (teams and free agents), in index order."""
    return [pi for pi in sorted(set(s.entry_row) | set(s.free_agents)) if s.bio(pi)[1] is not None]


def group_of(s, pi):
    return GOALIE if s.bio(pi)[1]['position'] == L.GOALIE else SKATER


def rating_fields(s, pi):
    """([(field, label)] of his ratings: the card's groups in order, [skill_* summaries read only])."""
    _, b = s.bio(pi)
    table, _row, _ai = s.ai(b)
    have = s.db[table].by_name if table else {}
    fields = [(f, label) for g in RC.rating_groups(s, b) for f, label in g['items']]
    summaries = sorted(f for f in have if f.startswith('skill_') and f != 'skill_overall')
    return fields, summaries


def group_fields(s, sheet):
    """The sheet's rating fields: the first player of that group decides the columns (one table per position)."""
    for pi in players(s):
        if group_of(s, pi) == sheet:
            return rating_fields(s, pi)
    return [], []


def fingerprint(s, clock):
    """A short hash of the roster's players (game id, name, birth): a different one warns on import."""
    lines = []
    for pi in players(s):
        b = s.bio(pi)[1]
        lines.append(f'{RC.game_id(s, pi)}|{s.name(b)}|{clock.born(b)}')
    return hashlib.sha256('\n'.join(lines).encode('utf-8')).hexdigest()[:16]


def team_text(s, pi):
    """The Players sheet's team: his club's abbreviation, or FA (a free agent). Changing it is a trade (sheets_teams)."""
    team = RC.rail_team(s, pi)
    return 'FA' if team == RC.FA else s.team_abbr(team)


def _country_text(cid):
    return L.country(cid)


def export_tables(s, clock, version=VERSION, when=None):
    """[Table]: About, Players, Skater ratings, Goalie ratings of the open roster `s`."""
    when = when or datetime.datetime.now().replace(microsecond=0).isoformat(' ')
    about = S.Table(ABOUT, ['Item', 'Value'], [
        ['Format', S.FORMAT], ['App version', version], ['Roster fingerprint', fingerprint(s, clock)],
        ['Exported', when], ['Legend', LEGEND]])
    pl_rows, rows = [], {SKATER: [], GOALIE: []}
    heads = {}
    for sheet in (SKATER, GOALIE):
        fields, summaries = group_fields(s, sheet)
        heads[sheet] = (fields, summaries)
    for pi in players(s):
        _, b = s.bio(pi)
        name, born = s.name(b), clock.born(b)
        gid = RC.game_id(s, pi)
        v = RC.values(s, clock, pi)
        tier = v['tier']
        pl_rows.append([gid, pi, name, born, clock.age(b), v['first'], v['last'], v['num'], v['pos'], v['shoots'],
                        CAPTAIN_WORD.get(v['captain'], ''), v['born'], _country_text(v['country']), v['height'],
                        v['weight'], v['salary'], v['years'], 'two-way' if v['twoway'] else 'one-way',
                        RC.shown('tier', tier, b['position']) if tier is not None else '', team_text(s, pi)])
        sheet = group_of(s, pi)
        fields, summaries = heads[sheet]
        ai = s.ai(b)[2] or {}
        rows[sheet].append([gid, pi, name, born, ai.get('skill_overall')]
                           + [ai.get(f) for f, _l in fields] + [ai.get(f) for f in summaries])
    out = [about, S.Table(PLAYERS, [h for _k, h, _e in PLAYER_COLUMNS], pl_rows)]
    for sheet in (SKATER, GOALIE):
        fields, summaries = heads[sheet]
        head = [h for _k, h, _e in RATING_LEAD] + [label for _f, label in fields] + summaries
        out.append(S.Table(sheet, head, rows[sheet]))
    return out


# --- the import plan ---------------------------------------------------------------------------------------------
def _refuse(out, sheet, row, column, text):
    out.append(Refusal(sheet=sheet, row=row, column=column, text=text))


def _is_blank(v):
    return v is None or (isinstance(v, str) and not v.strip())


_COUNTRY = None


def country_code(text):
    """The country id a name stands for (labels.country), or raises S.SheetError."""
    global _COUNTRY
    if _COUNTRY is None:
        _COUNTRY = {L.country(cid).lower(): cid for cid in range(128)}
    cid = _COUNTRY.get(text.strip().lower())
    if cid is None:
        raise S.SheetError(f'{text!r} is not a country in the list')
    return cid


def potential_index(text, position):
    for i in range(len(L.GROWTH_WORDS)):
        if RC.shown('tier', i, position).lower() == text.strip().lower():
            return i
    raise S.SheetError(f'{text!r} is not a potential in the list')


def lost_letters(cell, name):
    """True when `cell` is `name` with the letters a code page lacks turned into '?': Excel's plain CSV in a language
    whose code page has no å, ø or è (Slovak: cp1250). Never an edit, so the name still matches and is not written."""
    return len(cell) == len(name) and cell != name and all(
        c == n or (c == '?' and ord(n) > 127) for c, n in zip(cell, name))


def _letters_only(cell, name):
    """True when `cell` differs from `name` only where `name` has a letter beyond ASCII (an Excel that swapped å for
    a): the row is the player's, the file lost his letters."""
    return len(cell) == len(name) and cell != name and all(c == n or ord(n) > 127 for c, n in zip(cell, name))


LOST = ("{name}: the file lost letters of his name (Excel's plain CSV keeps only your language's letters). Use the "
        ".xlsx, or save as CSV UTF-8")


def _same_birth(cell, born):
    """A birth cell as it reads back: the ISO text, or an Excel date (Excel turns a typed date into one)."""
    if _is_blank(cell):
        return False
    try:
        return S.as_date(cell).isoformat() == born
    except S.SheetError:
        return False


def typed_players(cells, b):
    """Card-unit values of the editable Players cells, and [(column key, text)] of the cells that cannot be read.
    A blank cell is left out. Every cell is read, so one row can refuse several columns."""
    typed, errors = {}, []

    def read(key, fn):
        try:
            typed[key] = fn()
        except S.SheetError as err:
            errors.append((key, str(err)))

    for key in ('first', 'last'):
        if not _is_blank(cells.get(key)):
            typed[key] = str(cells[key]).strip()
    for key in ('pos', 'shoots'):
        if not _is_blank(cells.get(key)):
            typed[key] = str(cells[key]).strip().upper()
    if not _is_blank(cells.get('num')):
        read('num', lambda: S.as_int(cells['num']))
    if not _is_blank(cells.get('captain')):
        text = str(cells['captain']).strip().upper()
        if text in ('C', 'A'):
            typed['captain'] = CAPTAIN_TEXT[text]
        else:
            errors.append(('captain', f'{cells["captain"]!r} is not a letter: write C, A or leave it blank'))
    if not _is_blank(cells.get('born')):
        read('born', lambda: S.as_date(cells['born']).isoformat())
    if not _is_blank(cells.get('country')):
        read('country', lambda: country_code(str(cells['country'])))
    for key in ('height', 'weight', 'years'):
        if not _is_blank(cells.get(key)):
            read(key, lambda: S.as_int(cells[key]))
    if not _is_blank(cells.get('salary')):
        read('salary', lambda: S.as_float(cells['salary']))
    if not _is_blank(cells.get('twoway')):
        typed['twoway'] = str(cells['twoway']).strip().lower()
    if not _is_blank(cells.get('tier')):
        read('tier', lambda: potential_index(str(cells['tier']), b['position']))
    return typed, errors


def _ratings_cols(head, fields):
    """{column index: key} of a ratings sheet: 'ovr', 'ratings.<field>', or None for a read-only column. Matches the
    card's label or the field id, ignoring case and spaces; a repeated column is refused by the caller."""
    norm = lambda t: ''.join(str(t or '').lower().split())
    by = {}
    for f, label in fields:
        by.setdefault(norm(label), f)
        by.setdefault(norm(f), f)
    out = {}
    for c, h in enumerate(head):
        if _is_blank(h):
            continue
        n = norm(h)
        if n == 'ovr':
            out[c] = 'ovr'
        elif n in ('gameid', 'playerindex', 'nameatexport', 'birthatexport'):
            out[c] = {'gameid': 'game_id', 'playerindex': 'playerindex', 'nameatexport': 'name',
                      'birthatexport': 'birth'}[n]
        elif n in by:
            out[c] = f'ratings.{by[n]}'
    return out


def _players_cols(head):
    norm = lambda t: ''.join(str(t or '').lower().split())
    by = {norm(h): k for k, h, _e in PLAYER_COLUMNS}
    by.update({norm(k): k for k, _h, _e in PLAYER_COLUMNS})
    out = {}
    for c, h in enumerate(head):
        k = by.get(norm(h))
        if k is not None:
            out[c] = k
    return out


def plan(s, clock, book, model_of, expect_fingerprint=None):
    """The import plan of a read book ({sheet name: rows}). Returns a dict:
      items:   [{pi, gid, sheet, row, changes, typed}] for each row whose checks pass and that changes something;
      refused: [Refusal] (static refusals and the card's own checks), sheet, row (the sheet's row number), column, text;
      notes:   [str] (fingerprint, OVR notes are added by sheets_ctl after the trial run);
      rows:    how many rows had a value to read.
    The roster does not change here. Raises S.SheetError for a file that cannot be used at all."""
    out = {'items': [], 'refused': [], 'notes': [], 'rows': 0}
    about = book.get(ABOUT)
    if about is None:
        raise S.SheetError('the file has no About sheet: it is not an Overtime roster export')
    info = {str(r[0]).strip(): r[1] for r in about[1:] if r and not _is_blank(r[0]) and len(r) > 1}
    fmt = S.as_int(info.get('Format'))
    if fmt is None or fmt > S.FORMAT:
        raise S.SheetError(f'this file is format {info.get("Format")}; this app reads format {S.FORMAT} and older')
    fp = str(info.get('Roster fingerprint') or '')
    if fp and expect_fingerprint and fp != expect_fingerprint:
        out['notes'].append('The file is from a different roster: rows still match by game id and name.')
    by_gid, names = {}, {}      # a game id is shared by a copy (International, Pro-Am): the index tells them apart
    for pi in players(s):
        b = s.bio(pi)[1]
        by_gid.setdefault(RC.game_id(s, pi), []).append(pi)
        names[pi] = (s.name(b), clock.born(b))
    for sheet in (PLAYERS, SKATER, GOALIE):
        rows = book.get(sheet)
        if not rows:
            continue
        head, body = rows[0], rows[1:]
        if sheet == PLAYERS:
            cols = _players_cols(head)
        else:
            cols = _ratings_cols(head, group_fields(s, sheet)[0])
        seen = set()             # (sheet, playerindex) rows already read
        for r, row in enumerate(body, start=2):
            if all(_is_blank(v) for v in row):
                continue
            by_key = {key: row[c] for c, key in cols.items() if c < len(row)}
            out['rows'] += 1
            _plan_row(out, s, clock, sheet, r, by_key, by_gid, names, seen, model_of)
    return out


def _plan_row(out, s, clock, sheet, r, by_key, by_gid, names, seen, model_of):
    try:
        gid = S.as_int(by_key.get('game_id'))
    except S.SheetError:
        _refuse(out['refused'], sheet, r, 'Game id', 'the game id is not a number')
        return
    if gid is None:
        _refuse(out['refused'], sheet, r, 'Game id', 'the game id is missing')
        return
    if gid not in by_gid:
        _refuse(out['refused'], sheet, r, 'Game id', f'game id {gid} is not on this roster')
        return
    try:
        index = S.as_int(by_key.get('playerindex'))
    except S.SheetError:
        index = None
    cands = by_gid[gid]
    pi = cands[0] if len(cands) == 1 else index
    if pi not in cands:
        _refuse(out['refused'], sheet, r, 'Player index',
                f'game id {gid} is shared by {len(cands)} players: keep the Player index column')
        return
    if (sheet, pi) in seen:
        _refuse(out['refused'], sheet, r, 'Game id', f'game id {gid} is there twice')
        return
    seen.add((sheet, pi))
    name, born = names[pi]
    text = str(by_key.get('name') or '').strip()
    if (text != name and not lost_letters(text, name)) or not _same_birth(by_key.get('birth'), born):
        why = LOST.format(name=name) if _letters_only(text, name) and _same_birth(by_key.get('birth'), born) \
            else f'{name} is not the player this row was exported for: export again'
        _refuse(out['refused'], sheet, r, 'Name', why)
        return
    _, b = s.bio(pi)
    now = RC.values(s, clock, pi)
    ai = s.ai(b)[2]
    if sheet == PLAYERS:
        typed, errors = typed_players(by_key, b)
    else:
        typed, errors = _typed_ratings(by_key, b)
    labels = {}                         # the card's labels of his ratings, read for the first rating refusal

    def column(key):
        if key.startswith('ratings.') and not labels:
            labels.update(rating_fields(s, pi)[0])
        return _key_name(key, labels)

    for key, text in errors:
        _refuse(out['refused'], sheet, r, column(key), text)
    for key in ('first', 'last'):       # '?' for a letter the CSV's code page lacks: not a new name
        if isinstance(typed.get(key), str) and lost_letters(typed[key], str(now.get(key) or '')):
            del typed[key]
    typed = changed_only(typed, now, ai)
    if not typed:
        return
    changes, problems = RC.check(s, clock, pi, typed, model_of(s, pi))
    for p in problems:
        _refuse(out['refused'], sheet, r, column(p.get('key', '')), p['text'])
    if not problems and changes and not errors:
        out['items'].append({'pi': pi, 'gid': gid, 'sheet': sheet, 'row': r, 'changes': changes, 'typed': typed})


def _typed_ratings(by_key, b):
    """Card-unit values of a ratings row: {'ratings': {field: value}, 'ovr': value} and the unreadable cells."""
    typed, errors = {}, []
    ratings = {}
    for key, v in by_key.items():
        if key.startswith('ratings.') and not _is_blank(v):
            try:
                ratings[key[len('ratings.'):]] = S.as_int(v)
            except S.SheetError as err:
                errors.append((key, str(err)))
    if ratings:
        typed['ratings'] = ratings
    if not _is_blank(by_key.get('ovr')):
        try:
            typed['ovr'] = S.as_int(by_key['ovr'])
        except S.SheetError as err:
            errors.append(('ovr', str(err)))
    return typed, errors


def changed_only(typed, now, ai):
    """The typed values that differ from what the roster has now. A cell that still holds its exported value is not
    checked again: a legacy value the card would refuse (a weight of 0) must not refuse an unchanged file."""
    out = {}
    for key, v in typed.items():
        if key == 'ratings':
            rest = {f: x for f, x in v.items() if x != (ai or {}).get(f)}
            if rest:
                out[key] = rest
        elif key == 'ovr':
            if v != (ai or {}).get('skill_overall'):
                out[key] = v
        elif key == 'salary':
            if round(v, 3) != round(now['salary'], 3):
                out[key] = v
        elif key == 'twoway':
            if v != ('two-way' if now['twoway'] else 'one-way'):
                out[key] = v
        elif key in now:
            if str(v) != str(now[key]):
                out[key] = v
        else:
            out[key] = v
    return out


_NAMES = {'born': 'Born', 'twoway': 'Two-way', 'tier': 'Potential', 'salary': 'Cap hit ($M)', 'captain': 'Letter',
          'country': 'Country', 'height': 'Height (cm)', 'weight': 'Weight (kg)', 'first': 'First name',
          'last': 'Last name', 'num': 'Number', 'pos': 'Position', 'shoots': 'Shoots', 'years': 'Years', 'ovr': 'OVR'}


def _key_name(key, labels=None):
    """The column a refused key is shown under: the export's header (a rating: the card's label in `labels`)."""
    if key.startswith('ratings.'):
        field = key[len('ratings.'):]
        return (labels or {}).get(field) or field.replace('_', ' ')
    return _NAMES.get(key, key)

