"""Helpers for the 1.02 X tests (test_sheets_*.py): a Controller with the game's default roster open (the game's
files are read, nothing is written outside tmp_path), the roster's state as bytes and counts, and cell edits on a
read book. Synthetic data only: the players are the game's own default roster, read at run time."""
import pytest

from overtime_core import sheets as S
from overtime_roster.app import controller as C, jobs, sources
from overtime_roster.app.session import TABLES

EDM = 11


class Host:
    def __init__(self):
        self.lines = []

    def register(self, name, fn):
        pass

    def changed(self, *names):
        pass

    def log(self, msg):
        self.lines.append(msg)

    def send(self, *a):
        pass


@pytest.fixture
def app(game_dir, tmp_path, monkeypatch):
    monkeypatch.setenv('OVERTIME_ROSTER_HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('OVERTIME_SAVE_DIR', str(tmp_path / 'saves'))

    def inline(work, done=None, failed=None, expected=()):
        try:
            out = work()
        except expected as err:
            return failed and failed(str(err))
        return done and done(out)
    monkeypatch.setattr(jobs, 'run', inline)
    c = C.Controller(Host(), game_dir=game_dir, save_dir=str(tmp_path / 'saves'))
    c.load_source(sources.GAME_ID)
    c.pick_team(EDM)
    return c


def db_bytes(s):
    """Every table's raw bytes: equal before and after a Preview or a Take back means the roster is as it was."""
    return {t: bytes(s.db[t].data) for t in TABLES}


def state(c):
    """What a Preview must leave alone: the roster's bytes, history, applied edits, drafts and the page's view."""
    s, roster = c.session, c.parts['roster']
    return {'db': db_bytes(s), 'history': [id(ch) for ch in s.history], 'edits': len(roster.edits.items),
            'typed': dict(roster.typed), 'unsaved': sorted(roster.unsaved())}


def export_book(c, tmp_path, kind='xlsx'):
    """Export the open roster and read the file back the way Import does (formula guard taken off)."""
    out = c.parts['sheets'].export(folder=str(tmp_path), kind=kind)
    path = out['path']
    with open(path, 'rb') as f:
        data = f.read()
    return {name: [[S.unguard(v) for v in row] for row in rows] for name, rows in S.read_book(data).items()}


def rows_of(book, sheet):
    head = book[sheet][0]
    return head, book[sheet][1:]


def edit(book, sheet, gid, header, value):
    """Set one cell of the row whose Game id is `gid` on `sheet` (the header matched by its label, ignoring case)."""
    head, body = rows_of(book, sheet)
    col = next(i for i, h in enumerate(head) if str(h or '').lower() == header.lower())
    gid_col = next(i for i, h in enumerate(head) if str(h or '').lower() == 'game id')
    for row in body:
        if row[gid_col] == gid:
            while len(row) <= col:
                row.append(None)
            row[col] = value
            return
    raise AssertionError(f'no row {gid} on {sheet}')


def cell(book, sheet, gid, header):
    head, body = rows_of(book, sheet)
    col = next(i for i, h in enumerate(head) if str(h or '').lower() == header.lower())
    gid_col = next(i for i, h in enumerate(head) if str(h or '').lower() == 'game id')
    for row in body:
        if row[gid_col] == gid:
            return row[col]
    raise AssertionError(f'no row {gid} on {sheet}')


def a_skater(c):
    """(game id, playerindex) of a skater with a potential whose game id is not shared with a copy."""
    from overtime_roster.app import labels as L, roster_card as RC, sheets_book as B
    s, clock = c.session, c.parts['roster'].clock(c.session)
    players = B.players(s)
    gids = [RC.game_id(s, pi) for pi in players]
    for pi in players:
        _, b = s.bio(pi)
        if b['position'] == L.GOALIE or gids.count(RC.game_id(s, pi)) != 1:
            continue
        if RC.values(s, clock, pi)['tier'] is not None:
            return RC.game_id(s, pi), pi
    raise AssertionError('no skater with a potential and a unique game id')


def plan_of(c, book):
    """The import plan of `book` on the open roster (nothing changes)."""
    from overtime_roster.app import sheets_book as B
    s = c.session
    roster = c.parts['roster']
    clock = roster.clock(s)
    return B.plan(s, clock, book, roster.model_of, expect_fingerprint=B.fingerprint(s, clock))


def write_book(book, path, kind='xlsx'):
    """An edited read book written back as a file (xlsx, or a CSV zip), for import_path."""
    from overtime_core import sheets as S
    tables = [S.Table(name, rows[0], rows[1:]) for name, rows in book.items()]
    data = S.to_xlsx(tables) if kind == 'xlsx' else S.to_csv_zip(tables)
    with open(path, 'wb') as f:
        f.write(data)
    return path
