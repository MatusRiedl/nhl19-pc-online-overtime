"""overtime_core.sheets: tables, CSV zip and xlsx round trips, separator and encoding sniffing, typed cells, the
injection guard and the refusals. Made-up rows only."""
import datetime
import io
import zipfile

import pytest

from overtime_core import sheets as S


def table(name='Players', rows=None):
    return S.Table(name, ['game_id', 'Last name', 'OVR'], rows or [[1, 'Novák', 80], [2, '=cmd', None]])


def test_csv_zip_round_trip_with_bom_and_utf8():
    data = S.to_csv_zip([table()])
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        raw = z.read('Players.csv')
    assert raw.startswith(b'\xef\xbb\xbf')
    back = S.read_csv_zip(data)
    assert back['Players'][0] == ['game_id', 'Last name', 'OVR']
    assert back['Players'][1] == ['1', 'Novák', '80']
    assert back['Players'][2] == ['2', "'=cmd", None]


def test_numbers_that_are_not_clear_or_not_finite_are_refused():
    """1.02 review: '1,000' read as 1 (a thousands comma taken for a decimal one); NaN and infinity passed."""
    for bad in ('1,000', '2,500', '12,345,678', '1.000'):
        with pytest.raises(S.SheetError, match='not clear'):
            S.as_int(bad)
    assert S.as_float('1,125') == 1.125 and S.as_float('2,500') == 2.5      # a Slovak Excel's CSV: cap hit in $M
    with pytest.raises(S.SheetError, match='not a number'):
        S.as_float('1,000,000')
    for bad in ('nan', 'inf', '-Infinity', float('nan'), float('inf')):
        with pytest.raises(S.SheetError):
            S.as_float(bad)
        with pytest.raises(S.SheetError):
            S.as_int(bad)
    for bad in (float('inf'), float('nan'), 1e300, -5, 0):
        with pytest.raises(S.SheetError, match='not a date'):
            S.as_date(bad)
    # still read: decimal commas and dots, a leading zero, a dot with three decimals, spaced thousands
    assert S.as_float('1,5') == 1.5 and S.as_float('0,925') == 0.925 and S.as_float('1.125') == 1.125
    assert S.as_int('1 000') == 1000 and S.as_int('1\u00a0000') == 1000 and S.as_float('8\u202f700\u202f000') == 8.7e6
    assert S.as_int('84,0') == 84 and S.as_int('-3') == -3


def test_csv_zip_totals_and_csv_field_size_are_refused_as_sheet_errors(monkeypatch):
    """1.02 review: each member was capped but not the whole zip; a cell over csv's field limit raised csv.Error."""
    big = 'a,b\n' + 'x' * 200_000 + ',1\n'
    with pytest.raises(S.SheetError, match='cannot be read as CSV'):
        S.parse_csv(big.encode('utf-8'), 'Players')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for i in range(3):
            z.writestr(f't{i}.csv', 'a,b\n' + '1,2\n' * 50)
    monkeypatch.setattr(S, 'MAX_CSV_TOTAL', 500)
    with pytest.raises(S.SheetError, match='unpacks to more than'):
        S.read_csv_zip(buf.getvalue())
    monkeypatch.setattr(S, 'MAX_CSV_TOTAL', 60 * 1024 * 1024)
    monkeypatch.setattr(S, 'MAX_CSV_MEMBERS', 2)
    with pytest.raises(S.SheetError, match='more than 2 files'):
        S.read_csv_zip(buf.getvalue())


def test_injection_guard_is_written_and_taken_off():
    assert S.guard('=1+1') == "'=1+1" and S.guard('-Smith') == "'-Smith" and S.guard('Smith') == 'Smith'
    assert S.unguard("'-Smith") == '-Smith'
    assert S.unguard('-3') == '-3'                      # a negative number is not a formula
    assert S.unguard("'-cmd") == '-cmd'
    with pytest.raises(S.SheetError, match='formula'):
        S.unguard('=SUM(A1:A2)')
    with pytest.raises(S.SheetError, match='formula'):
        S.unguard('@cmd')


def test_separator_is_sniffed_semicolon_tab_and_comma():
    assert S.sniff_separator('a;b;c\n1;2;3') == ';'
    assert S.sniff_separator('a\tb\tc') == '\t'
    assert S.sniff_separator('a,b,c') == ','
    assert S.sniff_separator('a,b;c;d;e') == ';'      # the most fields wins


def test_slovak_excel_csv_in_cp1250_with_semicolons_imports():
    text = 'game_id;Priezvisko;Číslo\n7;Čermák;"12,5"\n'
    rows = S.parse_csv(text.encode('cp1250'))
    assert rows == [['game_id', 'Priezvisko', 'Číslo'], ['7', 'Čermák', '12,5']]


def test_utf8_without_bom_and_cp1252_both_read():
    assert S.parse_csv('a,b\nöl,ü\n'.encode('utf-8'))[1] == ['öl', 'ü']
    # cp1250 is tried before cp1252 (plan X order) and decodes almost any byte, so a cp1252 file only reads right
    # where the two code pages agree: this one (é, ü are the same bytes in both)
    assert S.parse_csv('a,b\ncafé,ü\n'.encode('cp1252'))[1] == ['café', 'ü']


def test_blank_cells_and_trailing_blank_rows():
    rows = S.parse_csv(b'a,b,c\n1,,3\n,,\n,,\n')
    assert rows == [['a', 'b', 'c'], ['1', None, '3']]


def test_xlsx_and_csv_zip_both_come_through_read_book(tmp_path):
    t = table()
    assert S.read_book(S.to_csv_zip([t]))['Players'][1][1] == 'Novák'
    assert S.read_book(S.to_xlsx([t]))['Players'][1] == [1, 'Novák', 80]


def test_typed_cells():
    assert S.as_int('84') == 84 and S.as_int(84.0) == 84 and S.as_int(' 7 ') == 7 and S.as_int(None) is None
    with pytest.raises(S.SheetError):
        S.as_int('84.5')
    with pytest.raises(S.SheetError):
        S.as_int(True)
    assert S.as_float('1,5') == 1.5 and S.as_float('1.5') == 1.5 and S.as_float(2) == 2.0
    assert S.as_date('1997-01-13') == datetime.date(1997, 1, 13)
    assert S.as_date(35796) == datetime.date(1998, 1, 1)  # Excel's day count (1998-01-01)
    # a Slovak Excel's CSV writes dates day first with dots; slashes stay refused (month or day first by language)
    assert S.as_date('13.1.1997') == S.as_date('13. 1. 1997') == datetime.date(1997, 1, 13)
    for bad in ('1/2/1997', '31. 2. 1997', '13.1.97'):
        with pytest.raises(S.SheetError):
            S.as_date(bad)


def test_header_match_by_label_or_field_id_ignoring_case_and_spaces():
    expected = {'ovr': ('OVR', 'skill_overall'), 'speed': ('Speed', 'c_speed')}
    cols, unknown = S.match_headers(['ovr', ' c_speed ', 'Colour'], expected)
    assert cols == {'ovr': 0, 'speed': 1} and unknown == ['Colour']
    with pytest.raises(S.SheetError, match='twice'):
        S.match_headers(['OVR', 'skill_overall'], expected)


def test_size_and_shape_limits(monkeypatch):
    with pytest.raises(S.SheetError, match='12000'):
        S.check_shape('Players', [[1]] * 12001)
    with pytest.raises(S.SheetError, match='256'):
        S.check_shape('Players', [['x' * 257]])
    with pytest.raises(S.SheetError, match='300'):
        S.check_shape('Players', [[1] * 301])
    monkeypatch.setattr(S, 'MAX_CSV_MEMBER', 10)
    with pytest.raises(S.SheetError, match='20 MB'):
        S.parse_csv(b'a,b\n' + b'1,2\n' * 10)


def test_a_file_that_is_neither_refused():
    with pytest.raises(S.SheetError):
        S.read_book(b'plain text, not a zip')
    empty = io.BytesIO()
    with zipfile.ZipFile(empty, 'w') as z:
        z.writestr('readme.txt', 'nothing')
    with pytest.raises(S.SheetError, match='no .csv'):
        S.read_csv_zip(empty.getvalue())
