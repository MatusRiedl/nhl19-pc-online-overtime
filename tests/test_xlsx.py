"""overtime_core.xlsx: the stdlib workbook reader and writer. Made-up cells only; hostile files are built here."""
import io
import shutil
import subprocess
import zipfile

import pytest

from overtime_core import xlsx as X


def zip_of(parts):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return buf.getvalue()


def minimal(sheet_xml, sheet_path='xl/worksheets/sheet1.xml', extra=None):
    parts = {
        '[Content_Types].xml': '<Types/>',
        'xl/workbook.xml': ('<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                            '<sheets><sheet name="Players" sheetId="1" r:id="rId1"/></sheets></workbook>'),
        'xl/_rels/workbook.xml.rels': ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                                       'relationships"><Relationship Id="rId1" Type="x/worksheet" Target="'
                                       + sheet_path.replace('xl/', '') + '"/></Relationships>'),
        sheet_path: sheet_xml,
    }
    parts.update(extra or {})
    return zip_of(parts)


def sheet(rows_xml):
    return ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
            + rows_xml + '</sheetData></worksheet>')


def test_round_trip_keeps_types_and_text(tmp_path):
    rows = [
        ['game_id', 'Name', 'OVR', 'Captain', 'Cap hit', 'Note'],
        [101, 'Ana Čermáková & Co', 84, True, 1.5, 'line one\nline two'],
        [102, '=SUM(A1:A2)', -3, False, None, ' spaced '],
        [None, '', 0, None, 2.25, '<tag>"quoted" \'x\''],
    ]
    path = tmp_path / 'book.xlsx'
    X.write(str(path), [('Players', rows), ('About', [['format', 1]])])
    back = X.read(path.read_bytes())
    assert list(back) == ['Players', 'About']
    got = back['Players']
    assert got[0] == rows[0]
    assert got[1] == rows[1]
    assert got[2][1] == '=SUM(A1:A2)' and got[2][2] == -3 and got[2][3] is False
    assert got[3][0] is None and got[3][1] is None and got[3][5] == '<tag>"quoted" \'x\''
    assert back['About'] == [['format', 1]]


def test_a_workbook_with_macros_reads_like_any_other():
    data = minimal(sheet('<row r="1"><c r="A1"><v>7</v></c></row>'), extra={
        '[Content_Types].xml': '<Types><Override PartName="/xl/workbook.xml" ContentType='
                               '"application/vnd.ms-excel.sheet.macroEnabled.main+xml"/></Types>',
        'xl/vbaProject.bin': 'not read'})
    assert X.is_xlsx(data) and X.read(data) == {'Players': [[7]]}


def test_sheet_names_are_cut_and_made_unique():
    data = X.write(io.BytesIO(), [('A very long sheet name that goes past the limit', [[1]]), ('a/b', [[2]]),
                                  ('A/B', [[3]])])
    names = list(X.read(data))
    assert len(set(n.lower() for n in names)) == 3 and all(len(n) <= 31 for n in names)


def test_doctype_and_entities_are_refused():
    body = sheet('<row r="1"><c r="A1" t="inlineStr"><is><t>x</t></is></c></row>')
    bad = '<?xml version="1.0"?><!DOCTYPE worksheet [<!ENTITY e "boom">]>' + body
    with pytest.raises(X.XlsxError, match='DOCTYPE'):
        X.read(minimal(bad))
    with pytest.raises(X.XlsxError, match='ENTITY'):
        X.read(minimal(body.replace('<sheetData>', '<!-- --><sheetData>') + '<!ENTITY x "y">'))


def test_formula_cells_are_refused_with_their_cell_named():
    xml = sheet('<row r="2"><c r="C2"><f>1+1</f><v>2</v></c></row>')
    with pytest.raises(X.XlsxError, match='C2'):
        X.read(minimal(xml))


def test_size_caps(monkeypatch):
    monkeypatch.setattr(X, 'MAX_FILE', 100)
    with pytest.raises(X.XlsxError, match='5 MB'):
        X.read(b'0' * 200)
    monkeypatch.setattr(X, 'MAX_FILE', 5 * 1024 * 1024)
    monkeypatch.setattr(X, 'MAX_PART', 50)
    big = sheet('<row r="1"><c r="A1" t="inlineStr"><is><t>' + 'x' * 200 + '</t></is></c></row>')
    with pytest.raises(X.XlsxError, match='20 MB'):
        X.read(minimal(big))


def test_non_finite_numbers_stay_text_and_the_zip_total_is_capped(monkeypatch):
    """1.02 review: NaN and infinity came back as floats; parts were capped one by one but not together."""
    rows = X.read(minimal(sheet('<row r="1"><c r="A1"><v>NaN</v></c><c r="B1"><v>inf</v></c>'
                                '<c r="C1"><v>2.5</v></c></row>')))
    assert rows['Players'] == [['NaN', 'inf', 2.5]]
    monkeypatch.setattr(X, 'MAX_TOTAL', 300)
    with pytest.raises(X.XlsxError, match='unpacks to more than'):
        X.read(minimal(sheet('<row r="1"><c r="A1" t="inlineStr"><is><t>' + 'x' * 200 + '</t></is></c></row>')))
    monkeypatch.setattr(X, 'MAX_TOTAL', 60 * 1024 * 1024)
    monkeypatch.setattr(X, 'MAX_PARTS', 3)
    with pytest.raises(X.XlsxError, match='more than 3 parts'):
        X.read(minimal(sheet('')))


def test_cell_and_row_caps(monkeypatch):
    long_text = sheet('<row r="1"><c r="A1" t="inlineStr"><is><t>' + 'x' * 300 + '</t></is></c></row>')
    with pytest.raises(X.XlsxError, match='256'):
        X.read(minimal(long_text))
    monkeypatch.setattr(X, 'MAX_ROWS', 2)
    rows = ''.join(f'<row r="{r}"><c r="A{r}"><v>{r}</v></c></row>' for r in range(1, 4))
    with pytest.raises(X.XlsxError, match='rows'):
        X.read(minimal(sheet(rows)))


def test_not_a_workbook_is_refused():
    with pytest.raises(X.XlsxError):
        X.read(b'not a zip at all')
    assert X.is_xlsx(b'not a zip') is False


def test_sheet_is_found_through_the_workbook_rels_not_by_its_file_name():
    xml = sheet('<row r="1"><c r="A1" t="inlineStr"><is><t>hello</t></is></c></row>')
    data = minimal(xml, sheet_path='xl/worksheets/sheet7.xml')
    assert X.read(data)['Players'] == [['hello']]


def test_shared_strings_rich_text_and_booleans():
    shared = ('<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<si><t>plain</t></si><si><r><t>Ri</t></r><r><t>ch</t></r></si></sst>')
    rows = ('<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
            '<c r="C1" t="b"><v>1</v></c><c r="D1" t="n"><v>2.5</v></c></row>')
    data = minimal(sheet(rows), extra={'xl/sharedStrings.xml': shared})
    assert X.read(data)['Players'] == [['plain', 'Rich', True, 2.5]]


def test_writer_only_writes_inline_strings_and_no_formulas():
    data = X.write(io.BytesIO(), [('Players', [['=1+1', '+5', '-2', '@x']])])
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        body = z.read('xl/worksheets/sheet1.xml').decode('utf-8')
    assert '<f>' not in body and 'inlineStr' in body


def test_control_characters_are_dropped():
    data = X.write(io.BytesIO(), [('Players', [['a\x01b']])])
    assert X.read(data)['Players'] == [['ab']]


@pytest.mark.skipif(shutil.which('soffice') is None, reason='LibreOffice (soffice) is not on PATH')
def test_a_libreoffice_resaved_book_reads(tmp_path):
    src = tmp_path / 'in.xlsx'
    X.write(str(src), [('Players', [['game_id', 'OVR'], [7, 80]])])
    out = tmp_path / 'out'
    out.mkdir()
    subprocess.run(['soffice', '--headless', '--convert-to', 'xlsx', '--outdir', str(out), str(src)], check=True,
                   timeout=120)
    back = X.read((out / 'in.xlsx').read_bytes())
    assert back['Players'][1] == [7, 80]


@pytest.mark.skip(reason='needs an Excel-saved fixture: the owner opens and saves one export once (plan X tests)')
def test_an_excel_saved_book_reads():
    pass


@pytest.mark.skip(reason='needs a Google Sheets fixture: one export saved from Sheets (plan X tests)')
def test_a_google_sheets_book_reads():
    pass
