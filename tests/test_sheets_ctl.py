"""1.02 X import through the Controller (sheets_ctl): nothing changes before Apply, Take back restores every byte,
an open card makes the import wait, a later edit to the same player blocks Take back, and a file with one bad
cell applies nothing. The roster is the game's default roster read at run time; nothing is written outside tmp_path."""
import os

from overtime_core import sheets as S
from overtime_roster.app import roster_card as RC, sheets_ctl

from sheets_support import a_skater, app, edit, export_book, state, write_book  # noqa: F401  (app: fixture)


def _values(c, pi):
    return RC.values(c.session, c.parts['roster'].clock(c.session), pi)


def _edited_first_name(c, tmp_path, first='Zed'):
    gid, pi = a_skater(c)
    book = export_book(c, tmp_path)
    edit(book, 'Players', gid, 'First name', first)
    return gid, pi, book


def _import(c, tmp_path, book, name='edit.xlsx'):
    return c.parts['sheets'].import_path(write_book(book, os.path.join(str(tmp_path), name)))


def test_preview_changes_nothing(app, tmp_path):
    gid, pi, book = _edited_first_name(app, tmp_path)
    before = state(app)
    assert _import(app, tmp_path, book) == {'ok': True}
    view = app.parts['sheets'].view()
    assert [it['words'] for it in view['items']] and view['rows'] > 0
    assert view['items'][0]['who'] == app.parts['roster'].who(app.session, pi)
    assert state(app) == before
    assert view['can_take_back'] is False
    assert app.parts['sheets'].view().get('seconds') is not None


def test_apply_then_take_back_restores_every_byte(app, tmp_path):
    gid, pi, book = _edited_first_name(app, tmp_path)
    before = state(app)
    _import(app, tmp_path, book)
    assert app.parts['sheets'].apply() == {'ok': True, 'changed': 1}
    assert _values(app, pi)['first'] == 'Zed'
    assert state(app)['db'] != before['db']
    assert app.parts['sheets'].view()['can_take_back'] is True
    assert app.parts['sheets'].take_back() == {'ok': True}
    assert state(app) == before
    assert app.parts['sheets'].view()['can_take_back'] is False


def test_apply_logs_the_edit_the_way_the_card_does(app, tmp_path):
    gid, pi, book = _edited_first_name(app, tmp_path)
    _import(app, tmp_path, book)
    lines = len(app.host.lines)
    app.parts['sheets'].apply()
    roster = app.parts['roster']
    assert any(it['pi'] == pi and it['what'] == 'card' for it in roster.edits.items)
    assert any('first name' in line for line in app.host.lines[lines:]), app.host.lines[lines:]


def test_import_waits_while_a_card_is_open(app, tmp_path):
    gid, pi, book = _edited_first_name(app, tmp_path)
    roster = app.parts['roster']
    roster.typed[pi] = {'first': 'Typed'}
    try:
        out = _import(app, tmp_path, book)
        assert out['ok'] is False and 'waits' in out['error']
        assert app.parts['sheets'].apply()['ok'] is False
    finally:
        roster.typed.clear()
    assert app.parts['sheets'].apply()['ok'] is True


def test_take_back_refused_after_a_later_edit_of_the_same_player(app, tmp_path):
    gid, pi, book = _edited_first_name(app, tmp_path)
    _import(app, tmp_path, book)
    app.parts['sheets'].apply()
    roster, s = app.parts['roster'], app.session
    clock = roster.clock(s)
    changes, problems = RC.check(s, clock, pi, {'num': _values(app, pi)['num'] % 99 + 1})
    assert not problems and changes
    with app.lock:
        roster._write(s, clock, pi, changes)
    out = app.parts['sheets'].take_back()
    assert out['ok'] is False and 'came after' in out['error']
    assert app.parts['sheets'].view()['can_take_back'] is True


def test_a_row_with_a_bad_cell_applies_nothing(app, tmp_path):
    gid, pi, book = _edited_first_name(app, tmp_path)
    edit(book, 'Players', gid, 'Number', 150)
    before = state(app)
    out = _import(app, tmp_path, book)
    assert out['ok'] is True               # the preview opens; the bad row is listed
    refused = app.parts['sheets'].view()['refused']
    assert any(r['column'] == 'Number' for r in refused)
    app.parts['sheets'].apply()
    assert state(app) == before
    assert app.parts['sheets'].view()['result']['changed'] == 0


def test_take_back_with_nothing_applied_says_so(app):
    out = app.parts['sheets'].take_back()
    assert out['ok'] is False and 'Nothing to take back' in out['error']


def test_whole_roster_import_timing(app, tmp_path):
    """Every player's first name changed in one file: Preview, Apply and Take back, timed (the numbers go in the report)."""
    import time
    book = export_book(app, tmp_path)
    head, body = book['Players'][0], book['Players'][1:]
    first = head.index('First name')
    for row in body:
        row[first] = 'Zed'
    before = state(app)
    t0 = time.perf_counter()
    assert _import(app, tmp_path, book) == {'ok': True}
    t_preview = time.perf_counter() - t0
    view = app.parts['sheets'].view()
    assert 0 < len(view['items']) <= len(body) and not view['refused']
    shared = app.parts['sheets'].preview['shared']      # copies: said in the notes, not dropped silently
    assert len(view['items']) + shared == len(body)
    assert not shared or any('copies of a player' in n for n in view['notes'])
    assert state(app) == before
    t0 = time.perf_counter()
    out = app.parts['sheets'].apply()
    assert out['ok'] is True, out
    t_apply = time.perf_counter() - t0
    t0 = time.perf_counter()
    out = app.parts['sheets'].take_back()
    assert out['ok'] is True, out
    t_back = time.perf_counter() - t0
    print(f"\nwhole-roster import ({len(body)} players): preview {t_preview:.1f} s, apply {t_apply:.1f} s, "
          f"take back {t_back:.1f} s")
    assert state(app) == before


# --- the section protocol (sheets_teams and sheets_settings plug in through it) -----------------------------------------
class _RosterSection:
    """A section that writes the roster (SESSION True): one number change on `pi`."""
    NAME, SESSION = 'fake_roster', True

    def __init__(self, pi, fail=False):
        self.pi, self.fail, self.calls = pi, fail, []

    def tables(self, ctl, s, clock):
        return [S.Table('Fake', ['Key', 'Value'], [['a', 1]])]

    def plan(self, ctl, s, clock, book, opts):
        self.calls.append(('plan', dict(opts)))
        return {'items': [{'pi': self.pi}], 'refused': [], 'notes': ['fake roster note']}

    def run(self, ctl, s, clock, items):
        self.calls.append('run')
        if self.fail:
            return [], [{'sheet': 'Fake', 'row': 2, 'column': 'Value', 'text': 'fake refusal'}], []
        roster, done, made = ctl.parts['roster'], [], []
        for it in items:
            changes, problems = RC.check(s, clock, it['pi'], {'num': RC.values(s, clock, it['pi'])['num'] % 99 + 1})
            assert not problems and changes
            ch, words = roster._write(s, clock, it['pi'], changes)
            made.append(ch)
            done.append({'who': roster.who(s, it['pi']), 'words': words, 'sheet': 'Fake', 'row': 2})
        return done, [], made


class _OutsideSection:
    """A section that writes outside the roster (SESSION False), like Settings: only with the tick on."""
    NAME, SESSION = 'fake_settings', False

    def __init__(self):
        self.value, self.calls = 'old', []

    def tables(self, ctl, s, clock):
        return []

    def plan(self, ctl, s, clock, book, opts):
        self.calls.append(('plan', dict(opts)))
        if not opts['settings']:
            return {'items': [], 'refused': [], 'notes': ['Settings rows are not imported: tick Settings to import them.']}
        return {'items': [{'who': 'Settings', 'words': 'value: old -> new', 'sheet': 'Settings', 'row': 2,
                           'new': 'new'}], 'refused': [], 'notes': []}

    def apply(self, ctl, items):
        self.calls.append('apply')
        undo = [self.value]
        for it in items:
            self.value = it['new']
        return [dict(it, done=True) for it in items], [], undo

    def take_back(self, ctl, undo):
        self.calls.append('take_back')
        self.value = undo[0]
        return []


def test_a_roster_section_is_tried_by_preview_kept_by_apply_and_dropped_by_take_back(app, tmp_path, monkeypatch):
    gid, pi, book = _edited_first_name(app, tmp_path)
    sec = _RosterSection(pi)
    monkeypatch.setattr(sheets_ctl, 'SECTIONS', [sec])
    before, num = state(app), _values(app, pi)['num']
    assert _import(app, tmp_path, book) == {'ok': True}
    view = app.parts['sheets'].view()
    assert state(app) == before                             # tried, then dropped
    assert [it['sheet'] for it in view['items']] == ['Players', 'Fake'] and 'fake roster note' in view['notes']
    assert app.parts['sheets'].apply() == {'ok': True, 'changed': 2}
    assert _values(app, pi)['num'] != num and _values(app, pi)['first'] == 'Zed'
    assert app.parts['sheets'].take_back() == {'ok': True}
    assert state(app) == before                             # both changes dropped together
    assert sec.calls.count('run') == 2


def test_an_outside_section_is_written_only_by_apply_and_only_with_its_tick(app, tmp_path, monkeypatch):
    sec = _OutsideSection()
    monkeypatch.setattr(sheets_ctl, 'SECTIONS', [sec])
    book = export_book(app, tmp_path)                       # unchanged: only the outside section has something
    before = state(app)
    sheets = app.parts['sheets']
    _import(app, tmp_path, book)
    assert sec.calls == [('plan', {'settings': False})] and any('tick Settings' in n for n in sheets.view()['notes'])
    assert sheets.option('settings', True) == {'ok': True}  # the tick runs the Preview again
    view = sheets.view()
    assert view['opts'] == {'settings': True} and [it['sheet'] for it in view['items']] == ['Settings']
    assert 'apply' not in sec.calls and sec.value == 'old'  # Preview never calls the writer
    assert sheets.apply()['ok'] is True and sec.value == 'new'
    assert sheets.view()['can_take_back'] is True and state(app) == before
    assert sheets.take_back() == {'ok': True}
    assert sec.value == 'old' and sec.calls[-1] == 'take_back'
    assert sheets.view()['can_take_back'] is False
    sheets.close()
    assert sheets.view()['opts'] == {'settings': False}     # the next file starts with the tick off


def test_export_holds_the_sections_tables_and_a_refusal_is_listed_once(app, tmp_path, monkeypatch):
    gid, pi = a_skater(app)
    monkeypatch.setattr(sheets_ctl, 'SECTIONS', [_RosterSection(pi, fail=True)])
    book = export_book(app, tmp_path)
    assert book['Fake'] == [['Key', 'Value'], ['a', 1]]
    _import(app, tmp_path, book)
    assert [r['text'] for r in app.parts['sheets'].view()['refused']] == ['fake refusal']
    app.parts['sheets'].apply()
    assert [r['text'] for r in app.parts['sheets'].view()['result']['refused']] == ['fake refusal']


def test_an_unknown_option_is_refused_and_the_tick_is_a_page_call(app):
    out = app.parts['sheets'].option('everything', True)
    assert out['ok'] is False and 'everything' in out['error']
    assert sheets_ctl.SheetsCtl.CALLS['sheets_option'] == 'option'


def test_preview_lists_the_verify_problems_the_import_adds(app, tmp_path):
    """Two EDM skaters with one number: the card allows it (the game shows both), Verify warns; the Preview lists it,
    and only what the import adds (the roster's own warnings before it are not listed)."""
    from overtime_roster.app import sheets_book as B
    from sheets_support import EDM
    s = app.session
    players = B.players(s)
    gids = [RC.game_id(s, p) for p in players]
    skaters = [pi for pi in s.players_of(EDM) if not app.parts['lines'].goalie(s, pi)
               and gids.count(RC.game_id(s, pi)) == 1]
    a, b = skaters[0], next(p for p in skaters[1:] if _values(app, p)['num'] != _values(app, skaters[0])['num'])
    book = export_book(app, tmp_path)
    assert _import(app, tmp_path, book) == {'ok': True}
    assert app.parts['sheets'].view()['verify'] == []           # an unchanged file adds nothing
    edit(book, 'Players', RC.game_id(s, b), 'Number', _values(app, a)['num'])
    before = state(app)
    _import(app, tmp_path, book, name='twice.xlsx')
    view = app.parts['sheets'].view()
    assert state(app) == before
    assert [i['rule'] for i in view['verify']] == ['jersey'] and view['verify_count'] == 1
    assert f"#{_values(app, a)['num']}" in view['verify'][0]['message']
    assert all(isinstance(it['words'], list) for it in view['items'])



class _CrashingSection(_RosterSection):
    """A roster section that writes its change, then raises (a bug in a section)."""
    NAME = 'fake_crash'
    crash = True

    def run(self, ctl, s, clock, items):
        out = super().run(ctl, s, clock, items)
        if self.crash:
            raise RuntimeError('fake section bug')
        return out


def test_a_section_that_raises_leaves_nothing_behind(app, tmp_path, monkeypatch):
    """A section wrote a change and then raised, so its change never reached the import's list: Preview and Apply say
    the import failed, and the roster is as it was (every change made since the import began is dropped)."""
    gid, pi, book = _edited_first_name(app, tmp_path)
    sec = _CrashingSection(pi)
    monkeypatch.setattr(sheets_ctl, 'SECTIONS', [sec])
    sheets = app.parts['sheets']
    before = state(app)
    out = _import(app, tmp_path, book)
    assert out['ok'] is False and 'fake section bug' in out['error']
    assert state(app) == before
    sec.crash = False
    assert _import(app, tmp_path, book, name='again.xlsx') == {'ok': True}
    sec.crash = True
    out = sheets.apply()
    assert out['ok'] is False and 'fake section bug' in out['error']
    assert state(app) == before and sheets.view()['can_take_back'] is False
