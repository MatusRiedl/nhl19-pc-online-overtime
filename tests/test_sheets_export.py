"""1.02 X export: the tables of the open roster (sheets_book.export_tables), the .xlsx and CSV zip files of them, and
the read-only columns. The roster is the game's default roster read at run time; nothing is written outside tmp_path."""
import time

import pytest

from overtime_core import sheets as S
from overtime_roster.app import sheets_book as B

from sheets_support import app, export_book  # noqa: F401  (app: the fixture)


def _text(v):
    """A cell as text, numbers as floats (xlsx keeps 0 and 0.0 alike, CSV writes what it was given)."""
    if v is None:
        return ''
    try:
        return repr(float(v))
    except (TypeError, ValueError):
        return str(v)


def test_tables_have_every_player_once(app):
    s = app.session
    clock = app.parts['roster'].clock(s)
    tables = B.export_tables(s, clock)
    assert [t.name for t in tables] == ['About', 'Players', 'Skater ratings', 'Goalie ratings']
    players = B.players(s)
    assert len(tables[1].rows) == len(players)
    assert len(tables[2].rows) + len(tables[3].rows) == len(players)
    keys = [(r[0], r[1]) for r in tables[1].rows]     # a game id can be shared by a copy: the pair is unique
    assert len(set(keys)) == len(keys)
    about = {r[0]: r[1] for r in tables[0].rows}
    assert about['Format'] == S.FORMAT
    assert about['Roster fingerprint'] == B.fingerprint(s, clock)
    assert 'Legend' in about


def test_columns_are_the_card_labels_and_read_only_ones_are_marked(app):
    s = app.session
    clock = app.parts['roster'].clock(s)
    tables = B.export_tables(s, clock)
    editable = {h for _k, h, e in B.PLAYER_COLUMNS if e}
    read_only = {h for _k, h, e in B.PLAYER_COLUMNS if not e}
    assert read_only == {'Game id', 'Player index', 'Name at export', 'Birth at export', 'Age'}
    assert set(tables[1].headers) == editable | read_only
    skater = tables[2]
    assert skater.headers[:5] == ['Game id', 'Player index', 'Name at export', 'Birth at export', 'OVR']
    assert 'Overall' not in skater.headers        # the card's label is OVR, the stored one is skill_overall


def test_xlsx_and_csv_zip_hold_the_same_tables(app, tmp_path):
    xlsx = export_book(app, tmp_path, 'xlsx')
    csv = export_book(app, tmp_path, 'csv')
    assert list(xlsx) == list(csv) == ['About', 'Players', 'Skater ratings', 'Goalie ratings',
                                       'Lines', 'Strategy', 'Teams', 'Settings']
    for name in xlsx:      # xlsx keeps numbers, CSV text: compare the cells as text
        norm = lambda rows: [[_text(v) for v in row] for row in rows if row[:1] != ['Exported']]
        assert norm(xlsx[name]) == norm(csv[name]), name     # the export time differs between the two writes


def test_export_writes_one_named_file_per_kind(app, tmp_path):
    out = app.parts['sheets'].export(folder=str(tmp_path))
    assert out['path'].startswith(str(tmp_path)) and out['path'].endswith('.xlsx')
    zipped = app.parts['sheets'].export(folder=str(tmp_path), kind='csv')
    assert zipped['path'].endswith('.zip')


def test_export_asks_for_a_folder_in_browser_mode(app):
    assert app.parts['sheets'].export() == {'type': True}


def test_export_time_for_the_whole_roster(app, tmp_path):
    t0 = time.perf_counter()
    export_book(app, tmp_path)
    took = time.perf_counter() - t0
    print(f'\nwhole-roster export and read back: {took:.2f} s')
    assert took < 120


def test_csv_guard_prefixes_formula_text_and_import_refuses_it():
    """Text starting with = gets an apostrophe in the CSV; reading takes it off, and a formula is still refused."""
    t = S.Table('Players', ['Game id', 'First name'], [[1, '=HYPERLINK("x")'], [2, '-Bob']])
    back = S.read_csv_zip(S.to_csv_zip([t]))['Players']
    assert back[1][1].startswith("'=")
    with pytest.raises(S.SheetError):
        S.unguard(back[1][1])
    assert S.unguard(back[2][1]) == '-Bob'
