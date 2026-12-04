"""1.02 X import plan (sheets_book.plan): an unchanged export changes nothing; one edited cell of each kind changes only
that cell's player; hostile or stale rows are refused with the sheet, row and column; a file that cannot be used at all
is refused. The roster is the game's default roster read at run time; nothing is written outside tmp_path."""
import datetime
import io
import os
import time

import pytest

from overtime_core import sheets as S
from overtime_core.roster import ALTERNATE
from overtime_roster.app import labels as L, roster_card as RC, sheets_book as B

from sheets_support import a_skater, app, cell, edit, export_book, plan_of, rows_of  # noqa: F401  (app: fixture)


def _values(c, pi):
    return RC.values(c.session, c.parts['roster'].clock(c.session), pi)


def _slovak_excel(data):
    """A CSV zip as a Slovak Excel saves it: ';', cp1250 with '?' for the letters it lacks, decimal commas, dotted
    day-first dates."""
    import csv
    import re
    import zipfile
    dec, iso = re.compile(r'-?\d+\.\d+'), re.compile(r'(\d{4})-(\d{2})-(\d{2})')
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as z, zipfile.ZipFile(out, 'w') as w:
        for info in z.infolist():
            rows = list(csv.reader(io.StringIO(z.read(info).decode('utf-8-sig'))))
            for row in rows:
                for i, v in enumerate(row):
                    if dec.fullmatch(v):
                        row[i] = v.replace('.', ',')
                    m = iso.fullmatch(v)
                    if m:
                        row[i] = f'{int(m.group(3))}. {int(m.group(2))}. {m.group(1)}'
            buf = io.StringIO()
            csv.writer(buf, delimiter=';', lineterminator='\r\n').writerows(rows)
            w.writestr(info.filename, buf.getvalue().encode('cp1250', 'replace'))
    return out.getvalue()


@pytest.mark.parametrize('kind', ['xlsx', 'csv', 'csv-sk'])
def test_unchanged_round_trip_changes_nothing(app, tmp_path, kind):
    """xlsx, the CSV zip and the CSV zip as a Slovak Excel saves it (64 players' names lose letters cp1250 lacks:
    they still match and are not written)."""
    if kind == 'csv-sk':
        out = app.parts['sheets'].export(folder=str(tmp_path), kind='csv')
        with open(out['path'], 'rb') as f:
            data = _slovak_excel(f.read())
        book = {n: [[S.unguard(v) for v in row] for row in rows] for n, rows in S.read_book(data).items()}
    else:
        book = export_book(app, tmp_path, kind)
    t0 = time.perf_counter()
    plan = plan_of(app, book)
    took = time.perf_counter() - t0
    print(f'\nwhole-roster plan of an unchanged file: {took:.2f} s, {plan["rows"]} rows')
    assert plan['items'] == []
    assert plan['refused'] == []
    assert plan['rows'] == 2 * len(B.players(app.session))      # one Players row and one ratings row each


def test_lost_letters_match_and_a_swapped_letter_names_the_cause():
    assert B.lost_letters('Jonas Hol?s', 'Jonas Holøs') and B.lost_letters('?slund', 'Åslund')
    assert not B.lost_letters('Jonas Holos', 'Jonas Holøs')         # a letter typed is an edit
    assert not B.lost_letters('Jonas H?l?s', 'Jonas Holøs')         # 'o' is ASCII: a '?' there is not a lost letter
    assert not B.lost_letters('Holøs', 'Holøs') and not B.lost_letters('Hol?', 'Holøs')
    assert B._letters_only('Jonas Holos', 'Jonas Holøs') and not B._letters_only('Jonas Holes', 'Jonas Holos')


def _only_item(plan, gid):
    items = [it for it in plan['items'] if it['gid'] == gid]
    assert len(items) == 1, plan
    assert not [r for r in plan['refused']], plan['refused']
    return items[0]


PLAYER_EDITS = ['first', 'num', 'captain', 'born', 'country', 'height', 'weight', 'salary', 'years', 'twoway', 'tier']


@pytest.mark.parametrize('kind', PLAYER_EDITS)
def test_one_edited_players_cell_changes_only_that_value(app, tmp_path, kind):
    gid, pi = a_skater(app)
    book = export_book(app, tmp_path)
    v = _values(app, pi)
    s = app.session
    _, b = s.bio(pi)
    head = {'first': ('First name', 'Zed'),
            'num': ('Number', v['num'] + 1 if v['num'] < 99 else v['num'] - 1),
            'captain': ('Letter', 'C' if v['captain'] == ALTERNATE else 'A'),
            'born': ('Born', _year_before(v['born'])),
            'country': ('Country', 'Slovakia' if L.country(v['country']) != 'Slovakia' else 'Czech Republic'),
            'height': ('Height (cm)', v['height'] + 5),
            'weight': ('Weight (kg)', v['weight'] + 5),
            'salary': ('Cap hit ($M)', round(v['salary'] + 0.5 if v['salary'] <= 19 else v['salary'] - 0.5, 3)),
            'years': ('Years', v['years'] + 1 if v['years'] < 8 else v['years'] - 1),
            'twoway': ('Two-way', 'one-way' if v['twoway'] else 'two-way'),
            'tier': ('Potential', RC.shown('tier', (v['tier'] + 1) % len(L.GROWTH_WORDS), b['position']))}
    header, value = head[kind]
    edit(book, 'Players', gid, header, value)
    plan = plan_of(app, book)
    item = _only_item(plan, gid)
    assert {k for k, _o, _n in item['changes']} == {kind}, item['changes']


def _year_before(iso):
    d = datetime.date.fromisoformat(iso)
    return d.replace(year=d.year - 1).isoformat()


def test_one_edited_rating_and_one_typed_ovr(app, tmp_path):
    gid, pi = a_skater(app)
    s = app.session
    _, b = s.bio(pi)
    ai = s.ai(b)[2]
    field, label = B.group_fields(s, B.SKATER)[0][0]
    book = export_book(app, tmp_path)
    old = ai[field]
    edit(book, B.SKATER, gid, label, old - 1 if old > 50 else old + 1)
    plan = plan_of(app, book)
    item = _only_item(plan, gid)
    assert {k for k, _o, _n in item['changes']} == {f'ratings.{field}'}

    book = export_book(app, tmp_path)
    edit(book, B.SKATER, gid, 'OVR', ai['skill_overall'] + 2)
    plan = plan_of(app, book)
    if plan['refused']:
        assert any('cannot be reached' in r['text'] for r in plan['refused']), plan['refused']
    else:
        item = _only_item(plan, gid)
        assert item['changes'] and all(k.startswith('ratings.') for k, _o, _n in item['changes'])


def test_blank_cells_and_deleted_rows_change_nothing(app, tmp_path):
    gid, _pi = a_skater(app)
    book = export_book(app, tmp_path)
    edit(book, 'Players', gid, 'First name', None)
    edit(book, 'Players', gid, 'Number', '')
    plan = plan_of(app, book)
    assert plan['items'] == [] and plan['refused'] == []
    head, body = rows_of(book, 'Players')
    book['Players'] = [head] + [r for r in body if r[head.index('Game id')] != gid]
    plan = plan_of(app, book)
    assert plan['items'] == [] and plan['refused'] == []


# --- hostile or stale rows ---------------------------------------------------------------------------------------------
def _copy_row(book, sheet, gid, replace=None):
    head, body = rows_of(book, sheet)
    row = list(next(r for r in body if r[head.index('Game id')] == gid))
    for header, value in (replace or {}).items():
        row[head.index(header)] = value
    return row


def test_unknown_id_is_refused_by_row_and_column(app, tmp_path):
    gid, _pi = a_skater(app)
    book = export_book(app, tmp_path)
    row = _copy_row(book, 'Players', gid, {'Game id': 999999999})
    book['Players'].append(row)
    refused = plan_of(app, book)['refused']
    assert any(r['sheet'] == 'Players' and 'not on this roster' in r['text'] and r['row'] == len(book['Players'])
               and r['column'] == 'Game id' for r in refused), refused


def test_duplicate_id_is_refused(app, tmp_path):
    gid, _pi = a_skater(app)
    book = export_book(app, tmp_path)
    book['Players'].append(_copy_row(book, 'Players', gid))
    assert any('there twice' in r['text'] for r in plan_of(app, book)['refused'])


def test_missing_id_is_refused(app, tmp_path):
    gid, _pi = a_skater(app)
    book = export_book(app, tmp_path)
    book['Players'].append(_copy_row(book, 'Players', gid, {'Game id': None}))
    assert any('missing' in r['text'] for r in plan_of(app, book)['refused'])


def test_name_or_birth_that_no_longer_match_say_export_again(app, tmp_path):
    gid, _pi = a_skater(app)
    book = export_book(app, tmp_path)
    edit(book, 'Players', gid, 'Name at export', 'Nobody Nowhere')
    edit(book, 'Players', gid, 'First name', 'Zed')
    refused = plan_of(app, book)['refused']
    assert any('export again' in r['text'] for r in refused)
    book = export_book(app, tmp_path)
    edit(book, 'Players', gid, 'Birth at export', '1900-01-01')
    assert any('export again' in r['text'] for r in plan_of(app, book)['refused'])


def test_card_checks_refuse_with_the_column(app, tmp_path):
    gid, _pi = a_skater(app)
    book = export_book(app, tmp_path)
    edit(book, 'Players', gid, 'Number', 150)
    edit(book, 'Players', gid, 'Two-way', 'maybe')
    edit(book, 'Players', gid, 'Country', 'Atlantis')
    refused = plan_of(app, book)['refused']
    cols = {r['column'] for r in refused}
    assert {'Number', 'Two-way', 'Country'} <= cols, refused
    assert all(r['sheet'] == 'Players' and r['row'] > 1 for r in refused)


def test_shared_game_id_needs_the_player_index(app, tmp_path):
    s = app.session
    gids = {}
    for pi in B.players(s):
        gids.setdefault(RC.game_id(s, pi), []).append(pi)
    shared = next((g for g, pis in gids.items() if len(pis) > 1), None)
    if shared is None:
        pytest.skip('no shared game id on this roster')
    book = export_book(app, tmp_path)
    head, body = rows_of(book, 'Players')
    row = next(r for r in body if r[head.index('Game id')] == shared)
    row[head.index('Player index')] = 999999
    assert any(r['column'] == 'Player index' for r in plan_of(app, book)['refused'])


def test_newer_format_and_no_about_refuse_the_whole_file(app, tmp_path):
    book = export_book(app, tmp_path)
    book['About'] = [r if r[0] != 'Format' else ['Format', 99] for r in book['About']]
    with pytest.raises(S.SheetError, match='format'):
        plan_of(app, book)
    del book['About']
    with pytest.raises(S.SheetError, match='About'):
        plan_of(app, book)


def test_different_roster_warns_and_still_matches_rows(app, tmp_path):
    gid, _pi = a_skater(app)
    book = export_book(app, tmp_path)
    book['About'] = [r if r[0] != 'Roster fingerprint' else ['Roster fingerprint', 'abc'] for r in book['About']]
    plan = plan_of(app, book)
    assert any('different roster' in n for n in plan['notes'])
    assert plan['items'] == [] and plan['refused'] == []


def test_formula_cell_and_too_big_file_are_refused_before_any_read(app, tmp_path):
    gid, _pi = a_skater(app)
    c = app
    tables = B.export_tables(c.session, c.parts['roster'].clock(c.session))
    tables[1].rows[0][5] = '=HYPERLINK("http://example.invalid")'
    data = S.to_csv_zip(tables)
    path = os.path.join(str(tmp_path), 'bad.zip')
    with open(path, 'wb') as f:
        f.write(data)
    out = c.parts['sheets'].import_path(path)
    assert out['ok'] is False and 'formula' in out['error']
    big = os.path.join(str(tmp_path), 'big.xlsx')
    with open(big, 'wb') as f:
        f.truncate(5 * 1024 * 1024 + 1)
    out = c.parts['sheets'].import_path(big)
    assert out['ok'] is False and 'bigger than 5 MB' in out['error']


def test_a_rating_refusal_names_the_column_as_the_file_does(app, tmp_path):
    """A rating out of range is refused under its column's header (the card's label), not the field id."""
    gid, _pi = a_skater(app)
    book = export_book(app, tmp_path)
    head = rows_of(book, 'Skater ratings')[0]
    label = head[head.index('OVR') + 1]               # the first rating column
    edit(book, 'Skater ratings', gid, label, 150)
    refused = plan_of(app, book)['refused']
    assert refused and {r['column'] for r in refused} == {label}, refused
