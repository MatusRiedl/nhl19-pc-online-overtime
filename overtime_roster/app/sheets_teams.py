"""The team parts of the workbook (1.02 X): Lines, Strategy and Teams (team colours), and the Players sheet's Team column
(trades). One SESSION section (sheets_ctl.SECTIONS) with EARLY: its trades run first, before the players' cards (a
number that only clashes on the new team is then checked on the new team); its lines, strategy and colours run after
the cards. docs/notes/spreadsheets.md, the plan's X section.

Rows match by team id: the team's index in the game (the rail id), never by name. The team abbreviation and name columns
are read only; team names belong to League maker. Writes go through the tabs' own team-based writers:
  lines      LinesCtl.write_team (My edits: Save keeps it, roster updates replay it)
  strategy   StrategyCtl.write_team (My edits; not kept after an update, owner call H)
  colours    JerseysCtl.write_colours (the gear that wore the old colours follows them; not kept after an update)
  trades     TradeCtl's own move (overtime_core.trades.move_players, one bulk change per player)

A blank cell changes nothing; a row that is not on the roster is refused, and so is a team that is not in the roster.
plan() reads the sheet and checks it (no writes); run() writes what plan() found. sheets_ctl does the files.
"""
import re

from overtime_core import lines as LN, sheets as S, strategy as ST, trades as X
from overtime_core.roster import GOALIE_SLOTS

from . import roster_card as RC
from . import sheets_book as B
from . import lines_ctl as LC
from . import strategy_ctl as SC
from . import trade_ctl as TC
from .session import EditError
from .session import TEAMS as _TEAMS

NAME = 'teams'
SESSION = True
EARLY = True                      # the trades go before the players' cards (sheets_ctl: stage 'first')

LINES, STRATEGY, TEAMS_SHEET, PLAYERS = 'Lines', 'Strategy', 'Teams', B.PLAYERS
TEAM_ID, TEAM, TEAM_NAME = 'Team id', 'Team', 'Team name'
COLOUR_HEADS = {'Primary colour (RRGGBB)': 0, 'Secondary colour (RRGGBB)': 1, 'Third colour (RRGGBB)': 2}
COLOUR_RE = re.compile(r'#?([0-9A-Fa-f]{6})')
NOTE_TRADES = ('Trades made on the sheet are not kept after an update (the tabs do not keep them either).')
NOTE_STRATEGY = 'Strategy changes made on the sheet are not kept after an update.'
NOTE_COLOURS = 'Team colour changes made on the sheet are not kept after an update.'


# --- the export -----------------------------------------------------------------------------------------------------------
def _teams(s):
    """The team ids of the roster's teams with players, in the game's order (free agents are not a team here)."""
    return [t['index'] for t in s.rows[_TEAMS] if t['index'] in s.team_entries]


def _slot_head(slot):
    """'Lines: Forward line 1 LW': the group, the unit and the place's label (unique per slot)."""
    place = LC.PLACES.get(slot)
    if place is None:
        return f'{LN.GROUP_OF[slot]}: {slot}'
    return f'{LN.GROUP_OF[slot]}: {place[2]}, {place[0]}'


SLOT_HEADS = {_slot_head(slot): slot for slot in LN.SLOTS}


def _strategy_head(field):
    row = SC.ROWS[field]
    return f"{row['section']}: {row['label']}"


STRATEGY_HEADS = {_strategy_head(f): f for f in ST.FIELDS}


def _cell_of(s, clock, pi):
    """'#87 Crosby', the way the Lines sheet reads a place (the number, and the last name to tell two apart)."""
    if pi is None:
        return ''
    v = RC.values(s, clock, pi)
    return f"#{v['num']} {v['last']}".strip()


def tables(ctl, s, clock):
    """The Lines, Strategy and Teams sheets of the open roster (under the lock)."""
    return [_lines_table(ctl, s, clock), _strategy_table(ctl, s), _colours_table(ctl, s)]


def _lines_table(ctl, s, clock):
    lines_ctl = ctl.parts['lines']
    head = [TEAM_ID, TEAM, TEAM_NAME] + [_slot_head(slot) for slot in LN.SLOTS]
    rows = []
    for team in _teams(s):
        if lines_ctl.why(s, team):
            continue
        holders = LC.Rows.of(s, team).holders()
        rows.append([team, s.team_abbr(team), s.team_name(team)]
                    + [_cell_of(s, clock, (holders.get(slot) or [None])[0]) for slot in LN.SLOTS])
    return S.Table(LINES, head, rows)


def _strategy_table(ctl, s):
    strategy = ctl.parts['strategy']
    head = [TEAM_ID, TEAM, TEAM_NAME] + [_strategy_head(f) for f in ST.FIELDS]
    rows = []
    for team in _teams(s):
        if strategy.why(s, team):
            continue
        values = strategy.now(s, team)
        rows.append([team, s.team_abbr(team), s.team_name(team)]
                    + [_word_of(f, values[f]) for f in ST.FIELDS])
    return S.Table(STRATEGY, head, rows)


def _word_of(field, value):
    return SC.words(field, value) if SC.ROWS[field]['kind'] == 'choice' else value


def _colours_table(ctl, s):
    jerseys = ctl.parts['jerseys']
    head = [TEAM_ID, TEAM, TEAM_NAME] + list(COLOUR_HEADS)
    rows = []
    for team in _teams(s):
        now = jerseys.team_now(team)
        if now:
            rows.append([team, s.team_abbr(team), s.team_name(team)] + [f'{c:06X}' for c in now])
    return S.Table(TEAMS_SHEET, head, rows)


# --- the plan (no writes) -------------------------------------------------------------------------------------------------
def plan(ctl, s, clock, book, opts):
    """{'items': [...], 'refused': [...], 'notes': [...]} for the stage opts['stage'] ('first': the trades; 'late': the
    lines, strategy and colours; 'all' when absent). Every item has sheet, row, who, words and a kind for run()."""
    stage = opts.get('stage', 'all')
    out = {'items': [], 'refused': [], 'notes': []}
    if stage in ('first', 'all'):
        _plan_trades(ctl, s, clock, book, out)
        if any(it['kind'] == 'trade' for it in out['items']):
            out['notes'].append(NOTE_TRADES)
    if stage in ('late', 'all'):
        _plan_lines(ctl, s, clock, book, out)
        _plan_strategy(ctl, s, book, out)
        _plan_colours(ctl, s, book, out)
        if any(it['kind'] == 'strategy' for it in out['items']):
            out['notes'].append(NOTE_STRATEGY)
        if any(it['kind'] == 'colours' for it in out['items']):
            out['notes'].append(NOTE_COLOURS)
    return out


def _refuse(out, sheet, row, column, text):
    out['refused'].append({'sheet': sheet, 'row': row, 'column': column, 'text': text})


def _cell(row, c):
    return row[c] if c is not None and c < len(row) else None


def _col(head, name):
    want = ''.join(str(name).lower().split())
    for c, h in enumerate(head):
        if ''.join(str(h or '').lower().split()) == want:
            return c
    return None


def _team_of(s, value):
    """The team id a Team id cell names (must be a team of this roster); S.SheetError in words."""
    team = S.as_int(value)
    if team is None:
        raise S.SheetError('the Team id is missing')
    if team not in s.team_row or team not in s.team_entries:
        raise S.SheetError(f'Team id {team} is not a team in this roster')
    return team


def _sheet_rows(book, name):
    """(head, body, the column of Team id) of a sheet, or None when the book has no such sheet."""
    rows = book.get(name)
    if not rows:
        return None
    head = rows[0]
    return head, rows[1:], _col(head, TEAM_ID)


# -- lines ------------------------------------------------------------------------------------------------------------
def _team_info(s, clock, team, cache):
    """{playerindex: RC.values} of a team's players, read once per plan (`cache` is the plan's dict)."""
    if team not in cache:
        cache[team] = {pi: RC.values(s, clock, pi) for pi in s.players_of(team)}
    return cache[team]


def _who(s, team, text, info):
    """The playerindex a Lines cell names on `team`: '#87 Crosby', '87', 'Crosby', or 'id 1234' (the game id). A last name
    must be unique on the team, a number unique on it (a name tells two apart). '#N Name' whose number is no longer
    his (changed on Players in the same file) names him by the name. `info` is _team_info(team). S.SheetError in words."""
    text = ' '.join(str(text).split())
    mine = list(info)
    norm = lambda v: ' '.join(str(v or '').split())
    # a: the roster's name; b: the cell's. A code page's '?' for a letter it lacks (Slovak CSV) still names him.
    same = lambda a, b: norm(a).casefold() == norm(b).casefold() or B.lost_letters(norm(b), norm(a))
    m = re.fullmatch(r'(?i)id (\d+)', text)
    if m:
        gid = int(m.group(1))
        found, what = [pi for pi in mine if RC.game_id(s, pi) == gid], f'game id {gid}'
    else:
        m = re.fullmatch(r'#?(\d+)(?: (.+))?', text)
        if m:
            num, name = int(m.group(1)), m.group(2)
            found = [pi for pi in mine if info[pi]['num'] == num and (name is None or same(info[pi]['last'], name))]
            if not found and name is not None:
                found = [pi for pi in mine if same(info[pi]['last'], name)]
            what = f'number {num}' if name is None else f'#{num} {name}'
        else:
            found, what = [pi for pi in mine if same(info[pi]['last'], text)], f'{text!r}'
    if not found:
        raise S.SheetError(f'{what} is not on this team')
    if len(found) > 1:
        raise S.SheetError(f'{what} is more than one player on this team: write the number, e.g. #87 Name')
    return found[0]


def _plan_lines(ctl, s, clock, book, out):
    sheet = _sheet_rows(book, LINES)
    if sheet is None:
        return
    head, body, tcol = sheet
    if tcol is None:
        _refuse(out, LINES, 1, TEAM_ID, 'the sheet has no Team id column')
        return
    slot_cols = {c: SLOT_HEADS[h] for c, h in enumerate(head) if h in SLOT_HEADS}
    lines_ctl = ctl.parts['lines']
    seen, cache = set(), {}
    for r, row in enumerate(body, start=2):
        if all(B._is_blank(v) for v in row):
            continue
        try:
            team = _team_of(s, _cell(row, tcol))
        except S.SheetError as err:
            _refuse(out, LINES, r, TEAM_ID, str(err))
            continue
        if team in seen:
            _refuse(out, LINES, r, TEAM_ID, f'Team id {team} is there twice')
            continue
        seen.add(team)
        why = lines_ctl.why(s, team)
        if why:
            _refuse(out, LINES, r, TEAM_ID, f'{s.team_name(team)}: {why}')
            continue
        wanted, bad = [], False                  # the whole team row is checked before anything is placed
        for c in sorted(slot_cols):
            text = _cell(row, c)
            if B._is_blank(text):
                continue
            slot = slot_cols[c]
            try:
                pi = _who(s, team, text, _team_info(s, clock, team, cache))
            except S.SheetError as err:
                _refuse(out, LINES, r, head[c], str(err))
                bad = True
                continue
            goalie = lines_ctl.goalie(s, pi)
            if slot in GOALIE_SLOTS and not goalie:
                _refuse(out, LINES, r, head[c], 'Only goalies play in that place.')
                bad = True
            elif slot not in GOALIE_SLOTS and goalie:
                _refuse(out, LINES, r, head[c], 'Goalies play only in goal.')
                bad = True
            wanted.append((slot, pi))
        if bad or not wanted:
            continue
        now = LC.Rows.of(s, team).holders()      # only the cells that change are placed: the rest cost nothing
        wanted = [(slot, pi) for slot, pi in wanted if pi not in now.get(slot, ())]
        if not wanted:
            continue
        wanted.sort(key=lambda sp: LN.SLOTS.index(sp[0]))   # even strength first, as the tab places them
        base, st = LC.Rows.of(s, team), LC.Rows.of(s, team)
        try:
            for slot, pi in wanted:
                LN.place({LN.ROSTER: st}, team, slot, pi, setter=st.set)
        except (LN.NotDressed, ValueError) as err:
            _refuse(out, LINES, r, 'Lines', str(err))
            continue
        moved = LC.moved_slots(base, st)
        if moved:
            out['items'].append({'kind': 'lines', 'sheet': LINES, 'row': r, 'team': team, 'wanted': wanted,
                                 'who': s.team_name(team),
                                 'words': f"{len(moved)} place{'s' if len(moved) != 1 else ''}"})


def _run_lines(ctl, s, items, done, failed, made):
    lines_ctl = ctl.parts['lines']
    for it in items:
        team = it['team']
        base, st = LC.Rows.of(s, team), LC.Rows.of(s, team)
        try:
            for slot, pi in it['wanted']:
                LN.place({LN.ROSTER: st}, team, slot, pi, setter=st.set)
            ch, _label, _details = lines_ctl.write_team(s, team, base, st)
        except (EditError, LN.NotDressed, ValueError) as err:
            failed.append({'sheet': LINES, 'row': it['row'], 'column': TEAM_ID, 'text': str(err)})
            continue
        lines_ctl.held.pop(team, None)
        made.append(ch)
        done.append({'who': it['who'], 'words': it['words'], 'sheet': LINES, 'row': it['row'], 'ch': ch})


# -- strategy ---------------------------------------------------------------------------------------------------------
def _strategy_value(field, text):
    """A cell's strategy value: a choice's word (its number), or a slider's whole number; S.SheetError in words."""
    row = SC.ROWS[field]
    t = str(text).strip()
    if row['kind'] == 'choice':
        for value, word in enumerate(row['options']):
            if word.casefold() == t.casefold():
                return value
        raise S.SheetError(f"{t!r} is not one of: {', '.join(row['options'])}")
    v = SC.number(text)
    if v is None:
        raise S.SheetError(f"{t!r} is not a whole number from 0 to {row['top']}")
    if SC.bad(field, v):
        raise S.SheetError(f"{v} is out of range: the values go from 0 to {row['top']}")
    return v


def _plan_strategy(ctl, s, book, out):
    sheet = _sheet_rows(book, STRATEGY)
    if sheet is None:
        return
    head, body, tcol = sheet
    if tcol is None:
        _refuse(out, STRATEGY, 1, TEAM_ID, 'the sheet has no Team id column')
        return
    field_cols = {c: STRATEGY_HEADS[h] for c, h in enumerate(head) if h in STRATEGY_HEADS}
    strategy = ctl.parts['strategy']
    seen = set()
    for r, row in enumerate(body, start=2):
        if all(B._is_blank(v) for v in row):
            continue
        try:
            team = _team_of(s, _cell(row, tcol))
        except S.SheetError as err:
            _refuse(out, STRATEGY, r, TEAM_ID, str(err))
            continue
        if team in seen:
            _refuse(out, STRATEGY, r, TEAM_ID, f'Team id {team} is there twice')
            continue
        seen.add(team)
        why = strategy.why(s, team)
        if why:
            _refuse(out, STRATEGY, r, TEAM_ID, f'{s.team_name(team)}: {why}')
            continue
        base = strategy.now(s, team)
        changed, bad = {}, False
        for c in sorted(field_cols):
            text = _cell(row, c)
            if B._is_blank(text):
                continue
            field = field_cols[c]
            try:
                value = _strategy_value(field, text)
            except S.SheetError as err:
                _refuse(out, STRATEGY, r, head[c], str(err))
                bad = True
                continue
            if value != base[field]:
                changed[field] = value
        if bad or not changed:
            continue
        out['items'].append({'kind': 'strategy', 'sheet': STRATEGY, 'row': r, 'team': team, 'changed': changed,
                             'who': s.team_name(team),
                             'words': f"{len(changed)} value{'s' if len(changed) != 1 else ''}"})


def _run_strategy(ctl, s, items, done, failed, made):
    strategy = ctl.parts['strategy']
    for it in items:
        try:
            ch = strategy.write_team(s, it['team'], it['changed'])
        except (EditError, KeyError) as err:
            failed.append({'sheet': STRATEGY, 'row': it['row'], 'column': TEAM_ID, 'text': str(err)})
            continue
        made.append(ch)
        done.append({'who': it['who'], 'words': it['words'], 'sheet': STRATEGY, 'row': it['row'], 'ch': ch})


# -- team colours -----------------------------------------------------------------------------------------------------
def _plan_colours(ctl, s, book, out):
    sheet = _sheet_rows(book, TEAMS_SHEET)
    if sheet is None:
        return
    head, body, tcol = sheet
    if tcol is None:
        _refuse(out, TEAMS_SHEET, 1, TEAM_ID, 'the sheet has no Team id column')
        return
    slot_cols = {c: COLOUR_HEADS[h] for c, h in enumerate(head) if h in COLOUR_HEADS}
    jerseys = ctl.parts['jerseys']
    seen = set()
    for r, row in enumerate(body, start=2):
        if all(B._is_blank(v) for v in row):
            continue
        try:
            team = _team_of(s, _cell(row, tcol))
        except S.SheetError as err:
            _refuse(out, TEAMS_SHEET, r, TEAM_ID, str(err))
            continue
        if team in seen:
            _refuse(out, TEAMS_SHEET, r, TEAM_ID, f'Team id {team} is there twice')
            continue
        seen.add(team)
        now = jerseys.team_now(team)
        if not now:
            _refuse(out, TEAMS_SHEET, r, TEAM_ID, f'{s.team_name(team)} has no team colours in the roster')
            continue
        moved, bad = {}, False
        for c in sorted(slot_cols):
            text = _cell(row, c)
            if B._is_blank(text):
                continue
            k = slot_cols[c]
            m = COLOUR_RE.fullmatch(str(text).strip())
            if m is None:
                _refuse(out, TEAMS_SHEET, r, head[c], f'{str(text).strip()!r} is not a colour: write RRGGBB, e.g. 1A2B3C')
                bad = True
                continue
            value = int(m.group(1), 16)
            if value != now[k]:
                moved[k] = value
        if bad or not moved:
            continue
        out['items'].append({'kind': 'colours', 'sheet': TEAMS_SHEET, 'row': r, 'team': team, 'moved': moved,
                             'who': s.team_name(team),
                             'words': f"{len(moved)} colour{'s' if len(moved) != 1 else ''}"})


def _run_colours(ctl, s, items, done, failed, made):
    jerseys = ctl.parts['jerseys']
    for it in items:
        try:
            ch = jerseys.write_colours(it['team'], it['moved'])
        except (EditError, ValueError, KeyError, IndexError) as err:
            failed.append({'sheet': TEAMS_SHEET, 'row': it['row'], 'column': TEAM_ID, 'text': str(err)})
            continue
        if ch is None:
            continue
        made.append(ch)
        done.append({'who': it['who'], 'words': it['words'], 'sheet': TEAMS_SHEET, 'row': it['row'], 'ch': ch})


# -- trades (the Players sheet's Team column) -------------------------------------------------------------------------
def _target_of(s, text, clubs):
    """The club a Team cell names (its abbreviation), or X.FA for 'FA'; S.SheetError in words. `clubs` is
    X.club_teams(s.db), read once per plan."""
    t = str(text).strip()
    if t.upper() == 'FA':
        return X.FA
    found = [team for team in clubs if s.team_abbr(team).casefold() == t.casefold()]
    if not found:
        raise S.SheetError(f'{t!r} is not a team abbreviation in this roster (or FA)')
    if len(found) > 1:
        raise S.SheetError(f'{t!r} is more than one team: change the team in the app')
    return found[0]


def _plan_trades(ctl, s, clock, book, out):
    sheet = _sheet_rows(book, PLAYERS)
    if sheet is None:
        return
    head, body, _ = sheet
    clubs = X.club_teams(s.db)
    tcol, icol, ncol = _col(head, TEAM), _col(head, 'Player index'), _col(head, 'Name at export')
    gcol = _col(head, 'Game id')
    if tcol is None or gcol is None:
        return
    by_gid = {}
    for pi in B.players(s):
        by_gid.setdefault(RC.game_id(s, pi), []).append(pi)
    trade = ctl.parts['trade']
    seen = set()
    for r, row in enumerate(body, start=2):
        cell = _cell(row, tcol)
        if B._is_blank(cell):
            continue
        try:
            gid = S.as_int(_cell(row, gcol))
            if gid is None:
                raise S.SheetError('the game id is missing')
        except S.SheetError as err:
            _refuse(out, PLAYERS, r, 'Game id', str(err))
            continue
        cands = by_gid.get(gid, [])
        if not cands:
            _refuse(out, PLAYERS, r, 'Game id', f'game id {gid} is not on this roster')
            continue
        index = S.as_int(_cell(row, icol)) if icol is not None else None
        pi = cands[0] if len(cands) == 1 else index
        if pi not in cands:
            _refuse(out, PLAYERS, r, 'Player index', f'game id {gid} is shared by {len(cands)} players: keep the '
                    'Player index column')
            continue
        if pi in seen:
            _refuse(out, PLAYERS, r, 'Game id', f'game id {gid} is there twice')
            continue
        seen.add(pi)
        _, b = s.bio(pi)
        name = s.name(b)
        text = str(_cell(row, ncol) or '').strip()
        if ncol is not None and text and text != name and not B.lost_letters(text, name):
            _refuse(out, PLAYERS, r, 'Team', f'{name} is not the player this row was exported for: export again')
            continue
        cur = RC.rail_team(s, pi)
        now_text = B.team_text(s, pi)
        if str(cell).strip().casefold() == now_text.casefold() or B.lost_letters(str(cell).strip(), now_text):
            continue        # the cell still names his team: no trade (an abbreviation can be shared by a non-club team)
        if len(cands) > 1 and trade._pi_of(s, gid) != pi:   # a trade moves his club record, not this copy
            _refuse(out, PLAYERS, r, 'Team', f'{name}: this row is a copy of him (All-Star, national or Pro-Am team): '
                    'change the team on his club row')
            continue
        try:
            to = _target_of(s, cell, clubs)
        except S.SheetError as err:
            _refuse(out, PLAYERS, r, 'Team', str(err))
            continue
        if to == cur:
            continue
        waiting = trade._lines_waiting(s, {cur, to})
        if waiting:
            _refuse(out, PLAYERS, r, 'Team', waiting)
            continue
        # his card before the trade: a cell that still holds it typed nothing (the trade's number, contract stay)
        out['items'].append({'kind': 'trade', 'sheet': PLAYERS, 'row': r, 'gid': gid, 'pi': pi, 'to': to,
                             'who': name, 'words': f"to {'FA' if to == X.FA else s.team_abbr(to)}",
                             'before': dict(RC.values(s, clock, pi))})


def _run_trades(ctl, s, items, done, failed, made):
    trade = ctl.parts['trade']
    for it in items:
        moves = [(it['gid'], it['to'])]
        label = trade._label(s, moves)

        def work(db, moves=moves):
            moved = X.move_players(db, moves, trade._deal_years(s))
            return trade._details(s, moved), moved
        try:
            ch, moved = s.bulk(label, work)
        except X.TradeError as err:
            failed.append({'sheet': PLAYERS, 'row': it['row'], 'column': 'Team', 'text': '; '.join(err.problems)})
            continue
        ch.tab, ch.team = TC.NOTE_TAB, (moved.moves[0].to if moved.moves[0].to != X.FA else moved.moves[0].frm)
        ch.moved = tuple(m.game_id for m in moved.moves)
        made.append(ch)
        done.append({'who': it['who'], 'words': it['words'], 'sheet': PLAYERS, 'row': it['row'], 'ch': ch,
                     'pi': it['pi'], 'before': it['before']})


# --- the writes (under the lock) -------------------------------------------------------------------------------------------
RUNNERS = {'trade': _run_trades, 'lines': _run_lines, 'strategy': _run_strategy, 'colours': _run_colours}


def run(ctl, s, clock, items):
    """Writes the planned items in their order (trades, then lines, strategy, colours). Returns (done, failed, made)."""
    done, failed, made = [], [], []
    for kind, runner in RUNNERS.items():
        mine = [it for it in items if it['kind'] == kind]
        if mine:
            runner(ctl, s, mine, done, failed, made)
    return done, failed, made

