"""The Excel workbook of a league's roster (1.06.1): what the league admin page gives out and reads back.

- `tables`: "Players" (club, number), "Skater ratings", "Goalie ratings" and "About" (how to use it, the roster version).
- `apply`: a workbook or CSV that was changed, put on the roster in one piece (leaguefile.edit). Any sheet with a
  Player ID column counts; the columns Club, Number and the ratings are read, blank cells and cells as they are in the
  roster change nothing. Overall is what the game makes of the ratings: it is never read, a changed one gets a note.
"""
from . import leaguefile as L, sheets
from .ratings import GOALIE_GROUPS, SKATER_GROUPS

SKATERS, GOALIES, ABOUT = 'Skater ratings', 'Goalie ratings', 'About'
HEADERS = ('Player ID', 'Player', 'Pos', 'Club', 'Number', 'Overall')
LEAD = ('Player ID', 'Player', 'Pos', 'Club', 'Overall')
VERSION = 'Roster version'
GUIDE = [
    ('Trades', 'Sheet Players: write the new club in the Club column. FA is a free agent.'),
    ('Jersey numbers', 'Sheet Players: write the new number in the Number column (1 to 98).'),
    ('Ratings', 'Sheets Skater ratings and Goalie ratings: change any rating (0 to 99).'),
    ('Overall', 'The game works it out from the ratings, so a changed Overall is not read. The page shows the new one.'),
    ('Leave as it is', 'Player ID, Player and Pos. Rows may be sorted, filtered or taken out.'),
    ('Load it back', 'League admin page, Roster, Load Excel file. You see what changes before you save.'),
]


def _norm(text):
    return ''.join(str(text or '').lower().split())


def _groups(goalie):
    return [(f, label) for _title, items in (GOALIE_GROUPS if goalie else SKATER_GROUPS) for f, label in items]


# --- out --------------------------------------------------------------------------------------------------------------
def tables(db, version=None):
    """[sheets.Table] of the roster file `db`."""
    people = L.players(db)
    out = [sheets.Table('Players', HEADERS, people)]
    for name, table, goalie in ((SKATERS, L.AI[0], False), (GOALIES, L.AI[1], True)):
        t = db[table]
        there = {f.name for f in t.fields}
        fields = [(f, label) for f, label in _groups(goalie) if f in there]
        at = {g: i for i, g in enumerate(t.column('game_id'))}
        columns = [t.column(f) for f, _l in fields]
        used = [i for i, c in enumerate(columns) if any(c)]      # Backskating is 0 for everyone: the game does not use it
        fields, columns = [fields[i] for i in used], [columns[i] for i in used]
        rows = [[gid, who, pos, club, ovr] + [c[at[gid]] for c in columns]
                for gid, who, pos, club, _no, ovr in people if (pos == 'G') == goalie and gid in at]
        out.append(sheets.Table(name, LEAD + tuple(label for _f, label in fields), rows))
    return out + [sheets.Table(ABOUT, ('Item', 'Value'), [(VERSION, version)] + GUIDE)]


# --- in ---------------------------------------------------------------------------------------------------------------
def version_of(books):
    """The roster version the workbook was made from, or None."""
    for row in books.get(ABOUT) or ():
        if len(row) > 1 and _norm(row[0]) == _norm(VERSION):
            try:
                return sheets.as_int(row[1])
            except sheets.SheetError:
                return None
    return None


class Read:
    """What the sheets say: clubs [(id, text)], numbers {id: n}, ratings {id: {field: value}}, overall {id: {n}},
    names {id: [(where, name)]}, unknown [column header]."""

    def __init__(self):
        self.clubs, self.numbers, self.ratings, self.overall, self.names = [], {}, {}, {}, {}
        self.unknown = []


COLUMNS = {'id': ('Player ID', 'id'), 'name': ('Player', 'name'), 'pos': ('Pos', 'position'),
           'club': ('Club', 'team'), 'number': ('Number', 'no'), 'ovr': ('Overall', 'skill_overall'),
           **{f: (label, f) for goalie in (False, True) for f, label in _groups(goalie)}}
WORDS = {f: label for f, (label, _f) in COLUMNS.items()}
NOT_RATINGS = ('id', 'name', 'pos', 'club', 'number', 'ovr')


def read(books):
    """The Read of {sheet name: rows}. leaguefile.FileError in words when a cell or a header is wrong."""
    out, found = Read(), 0
    for sheet, rows in books.items():
        if not rows or _norm('Player ID') not in map(_norm, rows[0]) and 'id' not in map(_norm, rows[0]):
            continue
        try:
            cols, unknown = sheets.match_headers(rows[0], COLUMNS)
        except sheets.SheetError as e:
            raise L.FileError(f'Sheet {sheet}: {e}.') from None
        if set(cols) - {'id', 'name', 'pos', 'ovr'}:
            found += 1
            out.unknown += [h for h in unknown if h not in out.unknown]
            _read_sheet(out, sheet if len(books) > 1 else None, rows, cols)
    if not found:
        raise L.FileError('The file needs a "Player ID" column and "Club", "Number" or ratings: start from Download Excel.')
    return out


def _read_sheet(out, sheet, rows, cols):
    seen = set()
    of = f' of {sheet}' if sheet else ''
    ratings = [k for k in cols if k not in NOT_RATINGS]

    def cell(row, key):
        i = cols.get(key)
        v = row[i] if i is not None and i < len(row) else None
        return None if v is None or (isinstance(v, str) and not v.strip()) else sheets.unguard(v)

    def whole(row, key, what):
        v = cell(row, key)
        try:
            return sheets.as_int(v)
        except sheets.SheetError:
            raise L.FileError(f'Row {line}{of}: {v!r} is no {what}.') from None

    def one(into, key, value, what):
        if into.setdefault(key, value) != value:
            raise L.FileError(f'Row {line}{of}: another sheet has another {what} for player {gid}.')
    for line, row in enumerate(rows[1:], 2):
        try:
            gid = whole(row, 'id', 'player ID')
            if gid is None:
                continue
            if gid in seen:
                raise L.FileError(f'Row {line}{of}: player ID {gid} is there twice.')
            seen.add(gid)
            name, club, number = cell(row, 'name'), cell(row, 'club'), whole(row, 'number', 'sweater number')
            if name is not None:
                out.names.setdefault(gid, []).append((f'Row {line}{of}', str(name).strip()))
            if club is not None and (gid, str(club).strip()) not in out.clubs[-1:]:
                out.clubs.append((gid, str(club).strip()))
            if number is not None:
                one(out.numbers, gid, number, 'number')
            for f in ratings:
                v = whole(row, f, f'rating ({WORDS[f]})')
                if v is not None:
                    one(out.ratings.setdefault(gid, {}), f, v, WORDS[f])
        except sheets.SheetError as e:          # a formula
            raise L.FileError(f'Row {line}{of}: {e}.') from None
        try:
            ovr = sheets.as_int(cell(row, 'ovr'))
        except sheets.SheetError:
            ovr = None
        if ovr is not None:
            out.overall.setdefault(gid, set()).add(ovr)


def _same_name(cell, name):
    """Whether `cell` is `name`, also from a CSV whose code page lost its letters beyond English."""
    return len(cell) == len(name) and all(c == n or ord(n) > 127 for c, n in zip(cell.casefold(), name.casefold()))


def apply(db, books, version=None):
    """Put the changed cells on the roster (`version`: the one it is). -> (changes as leaguefile.edit gives them, [note])."""
    got, made = read(books), version_of(books)
    del books               # tens of MB of cells: the server's box is small
    before = {gid: (name, ovr) for gid, name, _pos, _club, _no, ovr in L.players(db)}
    twice = {}
    for gid, club in dict.fromkeys(got.clubs):      # the ratings sheets carry the club too: the same word counts once
        twice.setdefault(gid, []).append(club)
    kept = db.keep()
    changes = L.edit(db, [(g, c) for g, all_ in twice.items() for c in all_], list(got.numbers.items()),
                     list(got.ratings.items()))
    wrong = [f'{at}: player {c["id"]} is {before[c["id"]][0]} in this roster, not {name}.' for c in changes
             for at, name in got.names.get(c['id'], ())
             if not _same_name(name, before[c['id']][0])]
    if wrong:
        db.put_back(kept)
        raise L.FileError(['This file was made from another roster. Download Excel again.'] + wrong[:10])
    rated = {c['id'] for c in changes if c.get('ratings')}
    odd = sum(1 for g, said in got.overall.items() if g in before and g not in rated and said != {before[g][1]})
    notes = []
    if changes and None not in (made, version) and made != version:
        notes.append(f'This file was made from roster version {made}, the league is at version {version}. What changed '
                     'since then goes back to what the file says: check the list below, or download the newest file.')
    if odd and (made is None or made == version):       # an older file still has the old ones: nobody typed them
        notes.append(f'Overall is different for {odd} player{"" if odd == 1 else "s"} in the file and was not read: change '
                     'the ratings, the game works Overall out from them.')
    if got.unknown:
        notes.append('Columns that were not read: ' + ', '.join(got.unknown[:10]) + '.')
    return changes, notes
