"""Career check on this PC (1.02 plan F6c): runs overtime_core.careercheck over the career saves in the savedata folder,
for the notice before Play and the Logs window's Careers line. Read-only. Results are cached per career folder on its
INDEX and DATA size and mtime, so a second Play or Logs view does not read the saves again. Never raises."""
import os

from overtime_core import careercheck

from . import gamesetup, sources

_RESULTS = {}      # folder -> ((INDEX, DATA) stat key, result)
_SCHEMA = {}       # game folder -> schema (read once)


def saves_for(emu):
    """The savedata folder of the emulator Setup found: the one Play starts NHL 19 with. None when there is no
    emulator or its folder cannot be worked out."""
    try:
        return gamesetup.save_dir(gamesetup.emu_user_dir(emu)) if emu else None
    except Exception:   # noqa: BLE001
        return None


def _schema(game_dir):
    if game_dir not in _SCHEMA:
        _SCHEMA[game_dir] = sources.GameData(game_dir).schema()
    return _SCHEMA[game_dir]


def _stat_key(folder):
    out = []
    for name in ('INDEX', 'DATA'):
        try:
            st = os.stat(os.path.join(folder, name))
            out.append((st.st_size, st.st_mtime_ns))
        except OSError:
            out.append(None)
    return tuple(out)


def scan(save_dir, game_dir):
    """Results for every career folder under save_dir (sorted by name); [] when there is none or the game is not
    found. A career whose folder is not a save yet (no INDEX) is left out."""
    if not save_dir or not os.path.isdir(save_dir) or not game_dir:
        return []
    schema = _schema(game_dir)
    out = []
    for name in sorted(os.listdir(save_dir)):
        folder = os.path.join(save_dir, name)
        if careercheck.kind_of(name) is None or not os.path.isfile(os.path.join(folder, 'INDEX')):
            continue
        key = _stat_key(folder)
        hit = _RESULTS.get(folder)
        if hit is None or hit[0] != key:
            hit = (key, careercheck.check_folder(folder, schema))
            _RESULTS[folder] = hit
        out.append(hit[1])
    return out


def lines(results):
    """Plain lines, one per finding, the career's slot named: 'BeAPro15: This Be a Pro career ...'."""
    return [f"{r['slot']}: {f['text']}" for r in results for f in r['findings']]


def play_notice(save_dir, game_dir):
    """The notice before Play: '' when no career needs a word, else the lines joined. Never raises."""
    try:
        return ' '.join(lines(scan(save_dir, game_dir)))
    except Exception:   # noqa: BLE001 (Play starts anyway; the check is a hint)
        return ''


def logs_lines(save_dir, game_dir):
    """The Logs window's Careers line(s): the findings, or one line saying none were found. Never raises."""
    try:
        results = scan(save_dir, game_dir)
    except Exception:   # noqa: BLE001
        return ['Careers: could not be checked.']
    if not results:
        return ['Careers: no career saves on this PC.']
    found = lines(results)
    if found:
        return ['Careers: ' + line for line in found]
    return [f'Careers: {len(results)} checked, no problem found.']
