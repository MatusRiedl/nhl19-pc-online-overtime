"""Career check (1.02 plan F6c): read-only findings for career saves. Fixtures are synthetic tables built here (no game
data, no real saves): a 32-team Be a Pro league, the 2026-11-18 crash shape, a stock 31-team league, Be a GM roster
keys. Folder tests write only garbage or synthetic bytes into a temp folder and check the bytes do not move."""
import os
import types

import pytest

from overtime_core import careercheck as CC
from overtime_roster.app import careercheck as glue


class Table:
    def __init__(self, rows, name='t'):
        self._rows = rows
        self.meta = types.SimpleNamespace(name=name)

    @property
    def count(self):
        return len(self._rows)

    def row(self, i):
        return self._rows[i]

    def get(self, i, col):
        return self._rows[i][col]


class FakeDb:
    def __init__(self, tables):
        self.tables = tables
        self._by = {t.meta.name: t for t in tables}

    def __getitem__(self, name):
        return self._by[name]

    def __contains__(self, name):
        return name in self._by


def ahl_rows():
    """32 AHL rows, one per NHL row i at 32 + i (NHL row i farms to it); Coachella Valley (498) is the AHL row of
    Seattle's row 22, i.e. row 54."""
    ahl = [2000 + j for j in range(32)]
    ahl[22] = 498
    return ahl


def bap_league(ids=None, farms=None, rosters=None, gm=None, nhl=32):
    """Tables of one Be a Pro league. Default: the clean 32-team shape (Seattle row 22 farming to Coachella Valley,
    Utah row 31, every NHL club with 25 players)."""
    if ids is None:
        ids = [1000 + i for i in range(nhl)]
        ids[22], ids[31] = 499, 22
        ids += ahl_rows()
    if farms is None:
        farms = {i: 32 + i for i in range(nhl)}
    if rosters is None:
        rosters = {i: 25 for i in range(nhl)}
    if gm is None:
        gm = nhl
    rows = [{'teamid': tid, 'abbrname': f'T{i}', 'ahlaffiliate': farms.get(i, -1)} for i, tid in enumerate(ids)]
    roster_rows = [{'team': t} for t in sorted(rosters) for _ in range(rosters[t])]
    return {'leagueteams': Table(rows, 'leagueteams'), 'leaguerostertable': Table(roster_rows, 'leaguerostertable'),
            'leaguegmdata': Table([{}] * gm, 'leaguegmdata')}


def crash_league():
    """The 2026-11-18 shape: Seattle at row 31 farming to Anaheim (row 0), whose own roster sat on no team."""
    ids = [1000 + i for i in range(32)]
    ids[31], ids[22] = 499, 22
    ids += ahl_rows()
    farms = {i: 32 + i for i in range(32)}
    farms[31] = 0
    rosters = {i: 25 for i in range(32)}
    rosters[0] = 0
    return bap_league(ids=ids, farms=farms, rosters=rosters)


def stock_31_league():
    ids = [1000 + i for i in range(31)] + [2000 + j for j in range(31)]
    farms = {i: 31 + i for i in range(31)}
    return bap_league(ids=ids, farms=farms, rosters={i: 25 for i in range(31)}, gm=31, nhl=31)


def test_clean_32_team_career_passes():
    assert CC.bap_findings(bap_league()) == []


def test_named_crash_shape_is_reported_alone_in_plain_words():
    found = CC.bap_findings(crash_league())
    assert found == [{'crash': True, 'text': CC.NAMED_CRASH}]
    assert 'will crash when you sim' in found[0]['text'] and 'Start a new career' in found[0]['text']


def test_stock_31_team_career_passes_without_seattle():
    assert CC.bap_findings(stock_31_league()) == []


def test_seattle_outside_the_nhl_rows_does_not_make_it_a_32_team_league():
    ids = [1000 + i for i in range(31)] + [2000 + j for j in range(31)]
    ids[40] = 499                                   # an AHL row, not an NHL slot
    assert CC.bap_findings(bap_league(ids=ids, farms={i: 31 + i for i in range(31)},
                                      rosters={i: 25 for i in range(31)}, gm=31, nhl=31)) == []


def test_wrong_gm_row_count_is_a_layout_problem_not_the_named_crash():
    found = CC.bap_findings(bap_league(gm=31))
    assert len(found) == 1 and found[0]['crash'] is False
    assert 'may crash' in found[0]['text'] and 'GM rows' in found[0]['detail']
    assert 'GM rows' not in found[0]['text']          # the plain sentence has no details


def test_seattle_not_farming_to_coachella_is_a_layout_problem():
    ids = [1000 + i for i in range(32)]
    ids[22], ids[31] = 499, 22
    ids += ahl_rows()
    farms = {i: 32 + i for i in range(32)}
    farms[22] = 40
    found = CC.bap_findings(bap_league(ids=ids, farms=farms))
    assert found and found[0]['crash'] is False and 'Coachella' in found[0]['detail']


def test_short_nhl_roster_is_a_layout_problem():
    found = CC.bap_findings(bap_league(rosters={**{i: 25 for i in range(32)}, 5: 12}))
    assert found and 'T5 has 12 players' in found[0]['detail']


def test_roster_keys_checked_for_be_a_gm_and_season():
    good = FakeDb([Table([{'team': 0, 'key': 0}, {'team': 0, 'key': 1}, {'team': 1, 'key': 40}],
                         'exhibitionrostertable')])
    assert CC.key_findings(good, 'gm') == []
    bad = Table([{'team': 0, 'key': 0}, {'team': 1, 'key': 5}], 'exhibitionrostertable')
    db = FakeDb([bad])
    found = CC.key_findings(db, 'gm')
    assert len(found) == 1 and found[0]['crash'] is False
    assert found[0]['text'].startswith('This Be a GM career has roster keys out of order')
    assert 'Season' in CC.key_findings(db, 'season')[0]['text']


def e32_alone_league(**kw):
    """The league an older Overtime (expansion32 without classic32, before 1.00.0) saved for a new Classic career
    (lab r20): 31 GM rows, Seattle in Utah's row 22, no Utah, Seattle farming to Anaheim (row 0), AHL from row 31."""
    ids = [1000 + i for i in range(31)] + [2000 + j for j in range(31)]
    ids[22] = 499
    farms = {i: 31 + i for i in range(31)}
    farms[22] = 0
    rosters = {i: 23 for i in range(31)}
    rosters[0] = 20
    args = dict(ids=ids, farms=farms, rosters=rosters, gm=31, nhl=31)
    args.update(kw)
    return bap_league(**args)


def league_save(tables, dbs=None):
    return types.SimpleNamespace(files={'DB': types.SimpleNamespace(chunk_dbs=[FakeDb(list(tables.values()))])},
                                 databases=dbs or {})


def test_old_32_team_franchise_career_is_named_in_plain_words():
    res = CC.check_save(league_save(e32_alone_league()), 'BeAGM14')
    assert res['status'] == 'problem'
    assert res['findings'] == [{'crash': True, 'text': CC.OLD_CRASH.format(kind='Franchise')}]
    assert 'Franchise career was made by an older Overtime' in res['findings'][0]['text']


def test_old_32_team_be_a_pro_career_is_named_with_the_same_words():
    assert CC.bap_findings(e32_alone_league()) == [{'crash': True, 'text': CC.NAMED_CRASH}]
    assert CC.NAMED_CRASH == CC.OLD_CRASH.format(kind='Be a Pro')


def test_franchise_shapes_without_crash_evidence_get_no_league_finding():
    seattle_31 = [1000 + i for i in range(32)]
    seattle_31[31], seattle_31[22] = 499, 22
    seattle_31 += ahl_rows()
    full = {i: 25 for i in range(32)}
    shapes = (bap_league(),                                  # the 32-team league C32 makes
              stock_31_league(),                             # no Seattle at all
              bap_league(ids=seattle_31),                    # Seattle at row 31, Utah at 22, full rosters
              bap_league(rosters={**full, 22: 0}),           # an Expansion career before its draft
              bap_league(rosters={**full, 5: 13}))           # a short roster mid-season
    for tables in shapes:
        assert CC.check_save(league_save(tables), 'BeAGM3') == {'slot': 'BeAGM3', 'kind': 'gm', 'status': 'ok',
                                                                'findings': []}


def test_old_32_team_shape_needs_every_part():
    base = e32_alone_league()
    assert CC.e32_alone(base)
    with_utah = [1000 + i for i in range(31)] + [2000 + j for j in range(31)]
    with_utah[22], with_utah[45] = 499, 22                   # Utah somewhere in the league
    farms = {i: 31 + i for i in range(31)}
    farms[22] = 0
    assert not CC.e32_alone(e32_alone_league(ids=with_utah, farms=farms))
    assert not CC.e32_alone(e32_alone_league(farms={**farms, 22: 53}))   # Seattle farms to an AHL club
    assert not CC.e32_alone(e32_alone_league(gm=32))
    no_sea = [1000 + i for i in range(31)] + [2000 + j for j in range(31)]
    assert not CC.e32_alone(e32_alone_league(ids=no_sea))
    sea_ahl = list(no_sea)
    sea_ahl[40] = 499                                        # Seattle in an AHL row, farming to Anaheim
    assert not CC.e32_alone(e32_alone_league(ids=sea_ahl, farms={**{i: 31 + i for i in range(31)}, 40: 0}))


def test_a_31_club_league_with_utah_and_seattle_gets_no_franchise_finding():
    ids = [1000 + i for i in range(31)] + [2000 + j for j in range(31)]
    ids[22], ids[45] = 499, 22
    farms = {i: 31 + i for i in range(31)}
    farms[22] = 0
    res = CC.check_save(league_save(e32_alone_league(ids=ids, farms=farms)), 'BeAGM3')
    assert res['status'] == 'ok' and res['findings'] == []


def test_an_odd_league_keeps_the_roster_key_finding():
    bad = FakeDb([Table([{'team': 0, 'key': 0}, {'team': 1, 'key': 5}], 'exhibitionrostertable')])
    odd = {'leagueteams': Table([{'teamid': 499}], 'leagueteams'), 'leaguegmdata': Table([{}] * 31, 'leaguegmdata')}
    res = CC.check_save(league_save(odd, {'r': bad}), 'BeAGM2')
    assert res['status'] == 'problem' and res['findings'][0]['text'].startswith('This Be a GM career has roster keys')


def test_franchise_without_a_league_database_still_gets_roster_keys():
    bad = FakeDb([Table([{'team': 0, 'key': 0}, {'team': 1, 'key': 5}], 'exhibitionrostertable')])
    res = CC.check_save(types.SimpleNamespace(files={}, databases={'r': bad}), 'BeAGM2')
    assert res['status'] == 'problem' and res['findings'][0]['text'].startswith('This Be a GM career has roster keys')


def test_old_franchise_career_with_bad_keys_lists_the_crash_first():
    bad = FakeDb([Table([{'team': 0, 'key': 0}, {'team': 1, 'key': 5}], 'exhibitionrostertable')])
    res = CC.check_save(league_save(e32_alone_league(), {'r': bad}), 'BeAGM2')
    assert [f['crash'] for f in res['findings']] == [True, False]


def test_kind_is_read_from_the_slot_name():
    assert CC.kind_of('BeAPro15') == 'bap'
    assert CC.kind_of('BeAGM3') == 'gm'
    assert CC.kind_of('Season2') == 'season'
    assert CC.kind_of('Roster_ok') is None


def test_check_save_names_the_slot_and_status():
    save = types.SimpleNamespace(files={'DB': types.SimpleNamespace(chunk_dbs=[FakeDb(list(bap_league().values()))])},
                                 databases={})
    res = CC.check_save(save, 'BeAPro5')
    assert res == {'slot': 'BeAPro5', 'kind': 'bap', 'status': 'ok', 'findings': []}


def test_a_league_missing_a_table_is_unreadable_not_broken():
    save = types.SimpleNamespace(files={'DB': types.SimpleNamespace(chunk_dbs=[FakeDb([])])}, databases={})
    res = CC.check_save(save, 'BeAPro5')
    assert res['status'] == 'unreadable' and res['findings'] == []


def test_a_damaged_folder_is_unreadable_and_its_bytes_do_not_move(tmp_path):
    folder = tmp_path / 'BeAPro1'
    folder.mkdir()
    (folder / 'INDEX').write_bytes(b'not a save index')
    (folder / 'DATA').write_bytes(b'\x00' * 64)
    before = [(p.read_bytes(), p.stat().st_mtime_ns) for p in (folder / 'INDEX', folder / 'DATA')]
    res = CC.check_folder(str(folder), schema=None)
    assert res['status'] == 'unreadable' and res['findings'] == []
    assert [(p.read_bytes(), p.stat().st_mtime_ns) for p in (folder / 'INDEX', folder / 'DATA')] == before


def test_a_readable_folder_is_checked_and_never_written(tmp_path, monkeypatch):
    folder = tmp_path / 'BeAPro15'
    folder.mkdir()
    (folder / 'INDEX').write_bytes(b'index')
    (folder / 'DATA').write_bytes(b'data')
    before = [(p.read_bytes(), p.stat().st_mtime_ns) for p in (folder / 'INDEX', folder / 'DATA')]
    fake = types.SimpleNamespace(files={'DB': types.SimpleNamespace(chunk_dbs=[FakeDb(list(crash_league().values()))])},
                                 databases={})
    monkeypatch.setattr(CC.modesave, 'read', lambda path, schema=None: fake)
    res = CC.check_folder(str(folder), schema=None)
    assert res['status'] == 'problem' and res['findings'][0]['crash'] is True
    assert [(p.read_bytes(), p.stat().st_mtime_ns) for p in (folder / 'INDEX', folder / 'DATA')] == before


# --- app glue (overtime_roster/app/careercheck.py) ---------------------------------------------------------------


@pytest.fixture
def saves(tmp_path, monkeypatch):
    monkeypatch.setattr(glue, '_RESULTS', {})
    monkeypatch.setattr(glue, '_schema', lambda game_dir: None)
    root = tmp_path / 'savedata'
    root.mkdir()
    for name in ('BeAPro15', 'BeAGM2'):
        (root / name).mkdir()
        (root / name / 'INDEX').write_bytes(b'i')
        (root / name / 'DATA').write_bytes(b'd')
    (root / 'Roster_mine').mkdir()          # not a career: never read
    return root


def test_scan_finds_only_career_folders_and_caches_by_stat(saves, monkeypatch):
    calls = []

    def fake(folder, schema):
        calls.append(os.path.basename(folder))
        return {'slot': os.path.basename(folder), 'kind': CC.kind_of(os.path.basename(folder)), 'status': 'ok',
                'findings': []}
    monkeypatch.setattr(CC, 'check_folder', fake)
    assert [r['slot'] for r in glue.scan(str(saves), 'game')] == ['BeAGM2', 'BeAPro15']
    glue.scan(str(saves), 'game')
    assert sorted(calls) == ['BeAGM2', 'BeAPro15']            # second scan: cached
    (saves / 'BeAPro15' / 'DATA').write_bytes(b'changed!')
    glue.scan(str(saves), 'game')
    assert calls.count('BeAPro15') == 2                       # DATA changed: read again


def test_play_notice_names_the_slot_and_is_empty_when_all_is_fine(saves, monkeypatch):
    monkeypatch.setattr(CC, 'check_folder', lambda folder, schema: {
        'slot': os.path.basename(folder), 'kind': 'bap', 'status': 'problem',
        'findings': [{'crash': True, 'text': CC.NAMED_CRASH}]} if folder.endswith('BeAPro15') else {
        'slot': os.path.basename(folder), 'kind': 'gm', 'status': 'ok', 'findings': []})
    notice = glue.play_notice(str(saves), 'game')
    assert notice == 'BeAPro15: ' + CC.NAMED_CRASH
    assert glue.play_notice(str(saves / 'missing'), 'game') == ''
    assert glue.play_notice('', 'game') == ''


def test_play_notice_never_raises(saves, monkeypatch):
    def boom(save_dir, game_dir):
        raise RuntimeError('disk gone')
    monkeypatch.setattr(glue, 'scan', boom)
    assert glue.play_notice(str(saves), 'game') == ''


def test_logs_lines_say_none_found_or_checked(saves, monkeypatch):
    monkeypatch.setattr(CC, 'check_folder', lambda folder, schema: {
        'slot': os.path.basename(folder), 'kind': 'bap', 'status': 'ok', 'findings': []})
    assert glue.logs_lines(str(saves), 'game') == ['Careers: 2 checked, no problem found.']
    assert glue.logs_lines(str(saves / 'missing'), 'game') == ['Careers: no career saves on this PC.']


def test_logs_lines_never_raise(saves, monkeypatch):
    def boom(save_dir, game_dir):
        raise RuntimeError('x')
    monkeypatch.setattr(glue, 'scan', boom)
    assert glue.logs_lines(str(saves), 'game') == ['Careers: could not be checked.']


def test_play_notice_hook_gives_no_text_and_does_not_raise_when_the_check_fails(monkeypatch):
    from overtime_roster.app import patch_ctl

    def boom(folder, game_dir):
        raise RuntimeError('x')
    monkeypatch.setattr(glue, 'scan', boom)
    monkeypatch.setattr(glue, 'saves_for', lambda emu: 'x')
    assert patch_ctl._careers_note(types.SimpleNamespace(emulator='emu'), 'y') == ''


def test_start_shows_the_career_notice_after_the_start_line_and_still_launches(monkeypatch):
    import threading
    from overtime_roster.app import patch_ctl
    said = []
    ctl = types.SimpleNamespace(lock=threading.Lock(), busy='', game_dir='g', save_dir=None, parts={},
                                say=lambda text, tone='info': said.append(text), changed=lambda *a: None)
    setup = types.SimpleNamespace(ctl=ctl, emulator='emu.exe', _launching=False, play=None,
                                  _watch_play=lambda emu, proc: None)
    monkeypatch.setattr(patch_ctl, '_refresh_before_start', lambda s: None)
    monkeypatch.setattr(patch_ctl.launch, 'start', lambda emu, game_dir: types.SimpleNamespace(pid=1))
    monkeypatch.setattr(patch_ctl.careercheck, 'play_notice', lambda save_dir, game_dir: 'BeAPro15: ' + CC.NAMED_CRASH)
    assert patch_ctl.start(setup) == {'ok': True}
    assert said[0].startswith('NHL 19 is starting') and said[-1] == 'BeAPro15: ' + CC.NAMED_CRASH


def test_start_without_a_career_finding_says_only_the_start_line(monkeypatch):
    import threading
    from overtime_roster.app import patch_ctl
    said = []
    ctl = types.SimpleNamespace(lock=threading.Lock(), busy='', game_dir='g', save_dir=None, parts={},
                                say=lambda text, tone='info': said.append(text), changed=lambda *a: None)
    setup = types.SimpleNamespace(ctl=ctl, emulator='emu.exe', _launching=False, play=None,
                                  _watch_play=lambda emu, proc: None)
    monkeypatch.setattr(patch_ctl, '_refresh_before_start', lambda s: None)
    monkeypatch.setattr(patch_ctl.launch, 'start', lambda emu, game_dir: types.SimpleNamespace(pid=1))
    monkeypatch.setattr(patch_ctl.careercheck, 'play_notice', lambda save_dir, game_dir: '')
    assert patch_ctl.start(setup) == {'ok': True}
    assert len(said) == 1 and said[0].startswith('NHL 19 is starting')


def test_logs_ctl_careers_line_without_a_game(monkeypatch):
    from overtime_roster.app import logs_ctl
    part = logs_ctl.LogsCtl(types.SimpleNamespace(game_dir=None, save_dir=None, host=None))
    assert part._careers() == ['Careers: find NHL 19 in Setup to check the career saves.']


def test_logs_view_has_careers_only_while_the_window_is_open(monkeypatch):
    from overtime_roster.app import logs_ctl
    part = logs_ctl.LogsCtl(types.SimpleNamespace(game_dir=None, save_dir=None, host=None, parts={}))
    monkeypatch.setattr(part, '_files', lambda: [])
    assert 'careers' not in part.view()
    part.shown = True
    assert part.view()['careers'] == ['Careers: find NHL 19 in Setup to check the career saves.']

