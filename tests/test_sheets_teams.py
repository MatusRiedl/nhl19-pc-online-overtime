"""1.02 X teams sheets (sheets_teams): Lines, Strategy and Teams, and the Players sheet's Team column (trades). The round
trips, one edit per kind, refusals that name sheet, row and column, Preview leaving the roster as it was, Apply and Take
back restoring every byte, lines kept by My edits, drafts that make Import wait, a number changed and named in the same
file, the EARLY order (trades before the cards), and the whole-roster timings. Synthetic edits on the game's default
roster (EDM); nothing is written outside tmp_path."""
import os
import time

import pytest

from overtime_core import lines as LN, sheets as S, strategy as ST, trades as X
from overtime_core.roster import GOALIE_SLOTS
from overtime_roster.app import lines_ctl as LC, roster_card as RC, sheets_book as B, sheets_ctl, sheets_teams as T
from overtime_roster.app import strategy_ctl as SC

from sheets_support import EDM, app, edit, export_book, state, write_book  # noqa: F401  (app: fixture)
from test_sheets_import import _slovak_excel

LINES, STRATEGY, TEAMS, PLAYERS = T.LINES, T.STRATEGY, T.TEAMS_SHEET, T.PLAYERS
COLOUR = 'Primary colour (RRGGBB)'


def _row(book, sheet, head, key):
    """(row, header) of the row whose `head` column equals `key` (a team id, or a game id on Players)."""
    hdr, body = book[sheet][0], book[sheet][1:]
    col = hdr.index(head)
    for row in body:
        if row[col] == key:
            return row, hdr
    raise AssertionError(f'no row {key} on {sheet}')


def _set(book, sheet, head, key, column, value):
    row, hdr = _row(book, sheet, head, key)
    row[hdr.index(column)] = value


def _sheet_row(book, sheet, head, key):
    """The sheet's row number (2 is the first body row) of the row whose `head` column equals `key`."""
    hdr, body = book[sheet][0], book[sheet][1:]
    return next(i for i, row in enumerate(body) if row[hdr.index(head)] == key) + 2


def _preview(app, tmp_path, book, name='teams.xlsx'):
    assert app.parts['sheets'].import_path(write_book(book, os.path.join(str(tmp_path), name))) == {'ok': True}
    return app.parts['sheets'].view()


def _edm_skater(app):
    """A non-goalie of EDM whose game id is unique (his Lines place and number can be written by game id)."""
    s = app.session
    players = B.players(s)
    placed = {p for xs in LC.Rows.of(s, EDM).holders().values() for p in xs}
    for pi in s.players_of(EDM):                 # a bench player: his old places would stay in the file otherwise
        if pi in placed or app.parts['lines'].goalie(s, pi):
            continue
        gid = RC.game_id(s, pi)
        if [RC.game_id(s, p) for p in players].count(gid) == 1:
            return pi
    raise AssertionError('no skater on EDM with a unique game id')


def _slot_free_for(app, pi):
    """A forward slot that does not hold `pi` yet."""
    holders = LC.Rows.of(app.session, EDM).holders()
    for slot in LN.SLOTS:
        if slot not in GOALIE_SLOTS and pi not in holders.get(slot, []):
            return slot
    raise AssertionError('no free forward slot')


def _new_colour(app):
    """A colour that is not the team's current primary."""
    return 'ABCDEF' if app.parts['jerseys'].team_now(EDM)[0] != 0xABCDEF else '123456'


def _strategy_edit(app, book):
    """Change one strategy field of EDM in the book; returns the field."""
    s = app.session
    field = next(f for f in ST.FIELDS if SC.ROWS[f]['kind'] == 'choice')
    row = SC.ROWS[field]
    now = app.parts['strategy'].now(s, EDM)[field]
    word = next(w for i, w in enumerate(row['options']) if i != now)
    _set(book, STRATEGY, 'Team id', EDM, T._strategy_head(field), word)
    return field


# -- round trips -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('kind', ['xlsx', 'csv', 'csv-sk'])
def test_unchanged_round_trip_changes_nothing(app, tmp_path, kind):
    if kind == 'csv-sk':
        path = app.parts['sheets'].export(folder=str(tmp_path), kind='csv')['path']
        with open(path, 'rb') as f:
            data = _slovak_excel(f.read())
        book = {n: [[S.unguard(v) for v in row] for row in rows] for n, rows in S.read_book(data).items()}
    else:
        book = export_book(app, tmp_path, kind)
    before = state(app)
    view = _preview(app, tmp_path, book, f'same-{kind}.xlsx')
    assert view['items'] == [] and view['refused'] == []
    assert state(app) == before


# -- one edit per kind -------------------------------------------------------------------------------------------------

def test_one_colour_is_one_item_on_teams(app, tmp_path):
    book = export_book(app, tmp_path)
    _set(book, TEAMS, 'Team id', EDM, COLOUR, _new_colour(app))
    view = _preview(app, tmp_path, book)
    assert [it['sheet'] for it in view['items']] == [TEAMS]
    assert view['refused'] == []
    assert T.NOTE_COLOURS in view['notes']


def test_one_strategy_value_is_one_item_on_strategy(app, tmp_path):
    book = export_book(app, tmp_path)
    _strategy_edit(app, book)
    view = _preview(app, tmp_path, book)
    assert [it['sheet'] for it in view['items']] == [STRATEGY]
    assert view['refused'] == []
    assert T.NOTE_STRATEGY in view['notes']


def test_one_lines_place_is_one_item_on_lines(app, tmp_path):
    book = export_book(app, tmp_path)
    s = app.session
    pi = _edm_skater(app)
    slot = _slot_free_for(app, pi)
    v = RC.values(s, app.parts['roster'].clock(s), pi)
    _set(book, LINES, 'Team id', EDM, T._slot_head(slot), f"#{v['num']} {v['last']}")
    view = _preview(app, tmp_path, book)
    assert [it['sheet'] for it in view['items']] == [LINES]
    assert view['refused'] == []


def test_one_trade_is_one_item_on_players(app, tmp_path):
    book = export_book(app, tmp_path)
    s = app.session
    pi = _edm_skater(app)
    gid = RC.game_id(s, pi)
    _set(book, PLAYERS, 'Game id', gid, 'Team', 'FA')
    view = _preview(app, tmp_path, book)
    assert [it['sheet'] for it in view['items']] == [PLAYERS]
    assert view['items'][0]['words'] == ['to FA']
    assert T.NOTE_TRADES in view['notes']


# -- refusals name sheet, row and column -------------------------------------------------------------------------------

def test_refusals_name_the_sheet_row_and_column(app, tmp_path):
    book = export_book(app, tmp_path)
    _set(book, TEAMS, 'Team id', EDM, COLOUR, 'ZZZZZZ')
    _set(book, LINES, 'Team id', EDM, 'Team id', 99999)
    view = _preview(app, tmp_path, book)
    got = {(r['sheet'], r['column']) for r in view['refused']}
    assert (TEAMS, COLOUR) in got
    assert (LINES, 'Team id') in got
    colour = next(r for r in view['refused'] if r['sheet'] == TEAMS)
    assert colour['row'] == _sheet_row(book, TEAMS, 'Team id', EDM)
    assert colour['text']                                   # the reason, in words
    assert all(it['sheet'] != TEAMS for it in view['items'])


def test_a_strategy_value_out_of_range_is_refused_on_strategy(app, tmp_path):
    book = export_book(app, tmp_path)
    field = next(f for f in ST.FIELDS if SC.ROWS[f]['kind'] != 'choice')
    _set(book, STRATEGY, 'Team id', EDM, T._strategy_head(field), 99)
    view = _preview(app, tmp_path, book)
    assert any(r['sheet'] == STRATEGY and r['column'] == T._strategy_head(field) for r in view['refused'])


# -- Preview, Apply, Take back -----------------------------------------------------------------------------------------

def test_preview_leaves_the_roster_as_it_was(app, tmp_path):
    book = export_book(app, tmp_path)
    _set(book, TEAMS, 'Team id', EDM, COLOUR, _new_colour(app))
    _strategy_edit(app, book)
    before = state(app)
    _preview(app, tmp_path, book)
    assert state(app) == before


def test_apply_then_take_back_restores_every_byte(app, tmp_path):
    book = export_book(app, tmp_path)
    _set(book, TEAMS, 'Team id', EDM, COLOUR, _new_colour(app))
    _strategy_edit(app, book)
    before = state(app)
    _preview(app, tmp_path, book)
    assert app.parts['sheets'].apply() == {'ok': True, 'changed': 2}
    assert state(app)['db'] != before['db']
    assert app.parts['sheets'].take_back() == {'ok': True}
    assert state(app) == before


def test_applied_lines_are_in_what_save_keeps(app, tmp_path):
    book = export_book(app, tmp_path)
    s = app.session
    pi = _edm_skater(app)
    slot = _slot_free_for(app, pi)
    v = RC.values(s, app.parts['roster'].clock(s), pi)
    _set(book, LINES, 'Team id', EDM, T._slot_head(slot), f"#{v['num']} {v['last']}")
    _preview(app, tmp_path, book)
    assert app.parts['sheets'].apply()['ok'] is True
    assert any(n[1] == EDM for n in app.parts['lines'].noted)


def test_drafts_make_the_import_wait(app, tmp_path, monkeypatch):
    book = export_book(app, tmp_path)
    monkeypatch.setattr(app.parts['lines'], 'drafts', lambda: 'Lines: a team is open.', raising=False)
    path = write_book(book, os.path.join(str(tmp_path), 'waits.xlsx'))
    out = app.parts['sheets'].import_path(path)
    assert 'waits' in out.get('error', '')
    assert app.parts['sheets'].view().get('items') is None


# -- a number changed and named in the same file -----------------------------------------------------------------------

def test_a_number_changed_and_named_in_lines_previews_with_no_refusal(app, tmp_path):
    book = export_book(app, tmp_path)
    s = app.session
    clock = app.parts['roster'].clock(s)
    pi = _edm_skater(app)
    gid = RC.game_id(s, pi)
    used = {RC.values(s, clock, p)['num'] for p in s.players_of(EDM)}
    new = next(n for n in range(96, 0, -1) if n not in used)
    edit(book, PLAYERS, gid, 'Number', new)
    slot = _slot_free_for(app, pi)
    _set(book, LINES, 'Team id', EDM, T._slot_head(slot), f"#{new} {RC.values(s, clock, pi)['last']}")
    view = _preview(app, tmp_path, book)
    assert view['refused'] == []
    assert {it['sheet'] for it in view['items']} >= {PLAYERS, LINES}


# -- EARLY order -------------------------------------------------------------------------------------------------------

class _EarlySection:
    """A SESSION section marked EARLY that records its plan stages, next to the cards' plan in the same import."""
    NAME, SESSION, EARLY = 'fake_early', True, True

    def __init__(self, log):
        self.log = log

    def tables(self, ctl, s, clock):
        return []

    def plan(self, ctl, s, clock, book, opts):
        self.log.append(('plan', opts.get('stage')))
        return {'items': [], 'refused': [], 'notes': []}

    def run(self, ctl, s, clock, items):
        return [], [], []


def test_trades_run_before_the_cards_are_planned(app, tmp_path, monkeypatch):
    log = []
    real_plan = B.plan

    def cards(*a, **kw):
        log.append(('cards',))
        return real_plan(*a, **kw)
    monkeypatch.setattr(sheets_ctl, 'SECTIONS', [_EarlySection(log)])
    monkeypatch.setattr(sheets_ctl.B, 'plan', cards)
    book = export_book(app, tmp_path)
    _preview(app, tmp_path, book)
    assert log == [('plan', 'first'), ('cards',), ('plan', 'late')]


# -- timings -----------------------------------------------------------------------------------------------------------

def test_whole_roster_timings(app, tmp_path, capsys):
    """Prints the Preview time of the whole workbook unchanged, and with one change on each sheet."""
    book = export_book(app, tmp_path)
    s = app.session
    t0 = time.perf_counter()
    _preview(app, tmp_path, book, 'unchanged.xlsx')
    unchanged = time.perf_counter() - t0
    one = export_book(app, tmp_path)
    gid = RC.game_id(s, _edm_skater(app))
    edit(one, PLAYERS, gid, 'First name', 'Zed')
    _set(one, TEAMS, 'Team id', EDM, COLOUR, _new_colour(app))
    _strategy_edit(app, one)
    t0 = time.perf_counter()
    _preview(app, tmp_path, one, 'one-each.xlsx')
    one_each = time.perf_counter() - t0
    print(f'\nTIMING unchanged={unchanged:.2f}s one-change-per-sheet={one_each:.2f}s')
    assert unchanged < 60 and one_each < 60


def test_a_cap_hit_typed_with_a_trade_is_written_and_his_old_one_is_not(app, tmp_path):
    """The trade gives him its contract (and a free number when his is taken); the row's old values (his before the
    trade) are not written over them, a cap hit typed in the same row is."""
    s, sheets = app.session, app.parts['sheets']
    clock = app.parts['roster'].clock(s)
    pi = _edm_skater(app)
    gid = RC.game_id(s, pi)
    club = next(t for t in X.club_teams(s.db) if t != EDM)
    abbr = s.team_abbr(club)
    before = RC.values(s, clock, pi)
    book = export_book(app, tmp_path)
    _set(book, PLAYERS, 'Game id', gid, 'Team', abbr)
    view = _preview(app, tmp_path, book)
    assert [it['words'] for it in view['items']] == [[f'to {abbr}']]        # his old number and contract: no change
    assert sheets.apply()['ok'] is True
    traded = RC.values(s, clock, pi)
    assert RC.rail_team(s, pi) == club
    assert sheets.take_back() == {'ok': True}
    typed = round(before['salary'] + 0.5, 3) if before['salary'] + 0.5 <= RC.CAP_MAX else 0.5
    assert typed != traded['salary']
    _set(book, PLAYERS, 'Game id', gid, 'Cap hit ($M)', typed)
    view = _preview(app, tmp_path, book, name='typed.xlsx')
    assert len(view['items']) == 2 and not view['refused']
    assert sheets.apply()['ok'] is True
    assert RC.rail_team(s, pi) == club and RC.values(s, clock, pi)['salary'] == typed


def test_a_number_changed_on_players_leaves_his_lines_cells_alone(app, tmp_path):
    """A placed skater's Lines cells still read '#old Name' when only his number changed on Players in the same
    file: the name names him, nothing is refused, and the Lines row places nothing (the screen check found 3 refusals)."""
    s = app.session
    clock = app.parts['roster'].clock(s)
    gids = [RC.game_id(s, p) for p in B.players(s)]
    placed = {p for xs in LC.Rows.of(s, EDM).holders().values() for p in xs}
    pi = next(p for p in s.players_of(EDM) if p in placed and not app.parts['lines'].goalie(s, p)
              and gids.count(RC.game_id(s, p)) == 1)
    used = {RC.values(s, clock, p)['num'] for p in s.players_of(EDM)}
    new = next(n for n in range(96, 0, -1) if n not in used)
    book = export_book(app, tmp_path)
    edit(book, PLAYERS, RC.game_id(s, pi), 'Number', new)
    view = _preview(app, tmp_path, book)
    assert view['refused'] == []
    assert [it['sheet'] for it in view['items']] == [PLAYERS]


def _unique_club(s, but):
    """A club other than `but` whose abbreviation no other club shares."""
    clubs = list(X.club_teams(s.db))
    abbrs = [s.team_abbr(t) for t in clubs]
    return next(t for t in clubs if t != but and abbrs.count(s.team_abbr(t)) == 1)


def test_a_team_changed_on_a_copys_row_is_refused(app, tmp_path):
    """A game id shared by a club record and a copy (All-Star, national, Pro-Am): a trade moves his club record, so a
    Team changed on the copy's row is refused in words, not traded."""
    s, trade = app.session, app.parts['trade']
    by = {}
    for p in B.players(s):
        by.setdefault(RC.game_id(s, p), []).append(p)
    pair = next(((g, p) for g, ps in by.items() if len(ps) > 1 for p in ps if trade._pi_of(s, g) != p), None)
    if pair is None:
        pytest.skip('no copy rows in this roster')
    gid, pi = pair
    club = _unique_club(s, RC.rail_team(s, trade._pi_of(s, gid)))
    book = export_book(app, tmp_path)
    row, hdr = _row(book, PLAYERS, 'Player index', pi)
    row[hdr.index('Team')] = s.team_abbr(club)
    view = _preview(app, tmp_path, book)
    assert not any(it['sheet'] == PLAYERS for it in view['items']), view['items']
    assert any(r['column'] == 'Team' and 'copy' in r['text'] for r in view['refused']), view['refused']


def test_a_number_the_trade_changed_is_said_in_a_note(app, tmp_path):
    """His number is taken on the new club: the trade gives him another and the file's old number is not written; the
    Preview says so instead of dropping it silently."""
    s = app.session
    clock = app.parts['roster'].clock(s)
    pi = _edm_skater(app)
    num = RC.values(s, clock, pi)['num']
    clubs = list(X.club_teams(s.db))
    abbrs = [s.team_abbr(t) for t in clubs]
    club = next(t for t in clubs if t != EDM and abbrs.count(s.team_abbr(t)) == 1
                and any(RC.values(s, clock, p)['num'] == num for p in s.players_of(t)))
    book = export_book(app, tmp_path)
    _set(book, PLAYERS, 'Game id', RC.game_id(s, pi), 'Team', s.team_abbr(club))
    view = _preview(app, tmp_path, book)
    assert [it['words'] for it in view['items']] == [[f'to {s.team_abbr(club)}']]
    assert any(f'#{num}' in n for n in view['notes']), view['notes']
