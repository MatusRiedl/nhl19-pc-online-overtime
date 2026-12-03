"""Each game's shadPS4 log, kept after the game closed (overtime_roster/app/gamelogs.py, 1.01 plan C2)."""
import json
import os

import pytest

from overtime_roster.app import crashreport as CR, gamelogs as GL

CRASH = '[Debug] <Critical> (SimThread) SignalHandler: Unhandled Exception code 0xc0000005 at 0x809a91a5\n'


@pytest.fixture
def where(tmp_path):
    d = tmp_path / 'games'
    d.mkdir()
    return str(d)


def _src(tmp_path, text, when):
    p = tmp_path / 'shad_log.txt'
    p.write_text(text, encoding='utf-8')
    os.utime(p, (when, when))
    return str(p)


def test_a_log_is_kept_cut_and_scrubbed_with_its_facts(tmp_path, where, monkeypatch):
    monkeypatch.setenv('USERPROFILE', 'C:\\Users\\jdoe')
    monkeypatch.setenv('USERNAME', 'jdoe')
    text = "C:\\Users\\jdoe\\shadPS4 npid='skater'\n" + '\n'.join(f'l{i}' for i in range(30000)) + '\n' + CRASH
    src = _src(tmp_path, text, 1_800_000_000)
    entry, new = GL.keep(src, extra=[('skater', '<npid>')], source='play', exit_code=1, where=where)
    assert new and entry['crashed'] and entry['kind'] == 'memory error' and entry['source'] == 'play'
    assert entry['exit_code'] == 1 and entry['line'].startswith('[Debug] <Critical>') and entry['report'] == ''
    kept = open(os.path.join(where, entry['name']), encoding='utf-8').read()
    assert '<home>\\shadPS4' in kept and 'skater' not in kept and 'jdoe' not in kept
    assert 'lines left out' in kept and kept.endswith(CRASH)                # cut like a report: the end stays
    assert [e['name'] for e in GL.entries(where)] == [entry['name']]
    assert json.load(open(os.path.join(where, GL.INDEX)))[0]['name'] == entry['name']


def test_the_same_log_is_kept_once(tmp_path, where):
    src = _src(tmp_path, 'a game\n', 1_800_000_000)
    first, new = GL.keep(src, where=where)
    again, new2 = GL.keep(src, where=where)
    assert new and not new2 and again['name'] == first['name'] and len(GL.entries(where)) == 1


def test_a_log_that_could_not_be_copied_is_new_only_once(tmp_path, where, monkeypatch):
    """1.01 review: (None, True) on a disk error had no memory, so the second watcher of one game reported it again."""
    src = _src(tmp_path, CRASH, 1_800_000_000)
    real = GL._write

    def full(path, text):
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr(GL, '_write', full)
    assert GL.keep(src, where=where) == (None, True)
    assert GL.keep(src, where=where) == (None, False)
    monkeypatch.setattr(GL, '_write', real)
    entry, new = GL.keep(src, where=where)                  # the disk works again: kept for the Logs window, not new
    assert entry is not None and not new and len(GL.entries(where)) == 1


def test_no_log_or_an_empty_one_is_not_a_game(tmp_path, where):
    assert GL.keep(str(tmp_path / 'missing.txt'), where=where) == (None, False)
    assert GL.keep(_src(tmp_path, '  \n', 1_800_000_000), where=where) == (None, False)
    assert GL.keep(None, where=where) == (None, False)


def test_the_newest_ten_stay(tmp_path, where):
    for i in range(12):
        GL.keep(_src(tmp_path, f'game {i}\n', 1_800_000_000 + i * 60), where=where)
    rows = GL.entries(where)
    assert len(rows) == GL.KEEP and rows[0]['when'] == 1_800_000_000 + 11 * 60 and rows[-1]['when'] == 1_800_000_000 + 2 * 60
    assert len([n for n in os.listdir(where) if GL.NAME.match(n)]) == GL.KEEP


def test_at_most_fifty_megabytes_stay(tmp_path, where, monkeypatch):
    monkeypatch.setattr(GL, 'MAX_BYTES', 30)
    GL.keep(_src(tmp_path, 'x' * 20 + '\n', 1_800_000_000), where=where)
    GL.keep(_src(tmp_path, 'y' * 20 + '\n', 1_800_000_060), where=where)
    rows = GL.entries(where)
    assert len(rows) == 1 and rows[0]['when'] == 1_800_000_060           # the newest one stays, whatever its size


def test_two_games_in_the_same_second_get_two_names(tmp_path, where):
    a = _src(tmp_path, 'one\n', 1_800_000_000)
    first, _ = GL.keep(a, where=where)
    b = tmp_path / 'other.txt'
    b.write_text('two two\n', encoding='utf-8')
    os.utime(b, (1_800_000_000, 1_800_000_000))
    second, new = GL.keep(str(b), where=where)
    assert new and second['name'] != first['name'] and second['name'].endswith('-2.txt')


def test_a_report_is_recorded_on_its_log(tmp_path, where):
    entry, _ = GL.keep(_src(tmp_path, CRASH, 1_800_000_000), where=where)
    assert GL.mark(entry['name'], report='k3x7q2abcd', where=where)
    assert GL.entries(where)[0]['report'] == 'k3x7q2abcd'
    assert GL.mark(entry['name'], error='x' * 400, where=where)
    assert len(GL.entries(where)[0]['error']) == 300
    assert not GL.mark('shad_log-20000101-000000.txt', report='x', where=where)


def test_a_broken_index_with_no_kept_logs_starts_over(tmp_path, where):
    with open(os.path.join(where, GL.INDEX), 'w') as f:
        f.write('{not json')
    entry, new = GL.keep(_src(tmp_path, 'game\n', 1_800_000_000), where=where)
    assert new and [e['name'] for e in GL.entries(where)] == [entry['name']]


@pytest.mark.parametrize('broken', ['{not json', '{"a": 1}', None])
def test_a_broken_index_is_rebuilt_from_the_kept_logs(tmp_path, where, broken):
    """1.01 reviews: a broken or deleted index read as [] made the next prune delete every kept log."""
    old, _ = GL.keep(_src(tmp_path, CRASH, 1_800_000_000), where=where)
    if broken is None:
        os.remove(os.path.join(where, GL.INDEX))
    else:
        with open(os.path.join(where, GL.INDEX), 'w') as f:
            f.write(broken)
    rows = GL.entries(where)
    assert [r['name'] for r in rows] == [old['name']] and rows[0]['crashed'] and rows[0]['kind'] == 'memory error'
    new, fresh = GL.keep(_src(tmp_path, 'next game\n', 1_800_000_060), where=where)
    assert fresh and [r['name'] for r in GL.entries(where)] == [new['name'], old['name']]


def test_an_index_that_cannot_be_read_now_deletes_nothing(tmp_path, where):
    """1.01 review: an index locked or replaced by a folder is no reason to prune; the game's end still counts once."""
    old, _ = GL.keep(_src(tmp_path, CRASH, 1_800_000_000), where=where)
    os.remove(os.path.join(where, GL.INDEX))
    os.mkdir(os.path.join(where, GL.INDEX))                 # open() fails with an OSError that is not "missing"
    assert GL.keep(_src(tmp_path, 'next game\n', 1_800_000_060), where=where) == (None, True)
    assert os.path.isfile(os.path.join(where, old['name'])) and GL.entries(where) == []
    assert not GL.mark(old['name'], report='x', where=where)


def test_the_crash_line_in_the_index_is_scrubbed_too(tmp_path, where, monkeypatch):
    monkeypatch.setenv('USERPROFILE', 'C:\\Users\\jdoe')
    monkeypatch.setenv('USERNAME', 'jdoe')
    line = "[Core] <Critical> (main) Failed to open C:\\Users\\jdoe\\save for npid 'skater'\n"
    entry, _ = GL.keep(_src(tmp_path, line, 1_800_000_000), extra=[('skater', '<npid>')], where=where)
    assert entry['crashed'] and 'jdoe' not in entry['line'] and 'skater' not in entry['line']
    assert '<home>' in entry['line'] and GL.entries(where)[0]['line'] == entry['line']


def test_files_that_are_not_kept_logs_are_left_alone(tmp_path, where):
    other = os.path.join(where, 'notes.txt')
    open(other, 'w').close()
    for i in range(12):
        GL.keep(_src(tmp_path, f'game {i}\n', 1_800_000_000 + i * 60), where=where)
    assert os.path.exists(other)


def test_a_clean_game_is_not_a_crash(tmp_path, where):
    entry, _ = GL.keep(_src(tmp_path, '[Loader] <Info> fine\n', 1_800_000_000), where=where)
    assert entry['crashed'] is False and entry['kind'] == '' and entry['line'] == ''
    assert CR.crashed('[Loader] <Info> fine\n') is False


# --- the app's Details log on disk (jobs.app_log, window/host.py) -----------------------------------------------------
def test_the_details_log_goes_to_app_log_and_rotates(tmp_path, monkeypatch):
    from overtime_roster.app import jobs, paths
    from overtime_roster.window import host as H
    monkeypatch.setattr(paths, 'app_home', lambda: str(tmp_path))
    h = H.WebHost()
    h.log('Patch: done.', 'Second line')
    path = tmp_path / 'logs' / 'app.log'
    lines = path.read_text(encoding='utf-8').splitlines()
    assert lines[0].startswith('--- ') and ' started ' in lines[0]
    assert lines[1].endswith('  Patch: done.') and lines[2].endswith('  Second line')
    monkeypatch.setattr(jobs, 'LOG_MAX', 10)
    h.log('after the cap')
    assert (tmp_path / 'logs' / 'app.old.log').exists()
    assert path.read_text(encoding='utf-8').strip().endswith('after the cap')


def test_a_host_without_disk_writes_nothing(tmp_path, monkeypatch):
    from overtime_roster.app import paths
    from overtime_roster.window import host as H
    monkeypatch.setattr(paths, 'app_home', lambda: str(tmp_path))
    H.WebHost(disk=False).log('x')
    assert not (tmp_path / 'logs' / 'app.log').exists()
