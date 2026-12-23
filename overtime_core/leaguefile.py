"""A league's own roster (1.06.1): the work on one online roster file (`roster_h2h`), without the game's schema
(onlineschema). Used by the server's roster job (overtime_server/rosterjob.py).

- `players`: every player as a sheet row, the NHL clubs first, then the free agents, then the other clubs;
- `edit`: moves, sweater numbers and ratings as one piece (trades.move_players: lines, contracts and checks included);
- `copy_ratings`: the ratings of another roster file put on this one's players. A player is found by name and birth
  date, never by id: the weekly roster is built anew each time and gives the players it adds new ids (between two of
  them in December 2026, 4,163 ids belonged to someone else);
- `diff`: who is on another club or has another number in a file that replaces this one.
"""
from . import clubcodes, onlineschema, ratings as R, rosterupdate as U, tdb, teams as T, trades as X

FA = 'FA'
POSITION = ('C', 'LW', 'RW', 'D', 'G')
NUMBER_MIN, NUMBER_MAX = 1, 98      # 99 is retired in the whole league
AI = (U.AI[False], U.AI[True])


class FileError(ValueError):
    """A change the roster refuses; nothing was changed. `problems`: every sentence."""

    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__(' '.join(self.problems))


def parse(blob):
    return tdb.Database.parse(blob, onlineschema.schema())


# --- reading ----------------------------------------------------------------------------------------------------------
def labels(db):
    """{team index: what the sheet calls it}: the NHL code, FA, else the team's name (with its index when two teams
    share a name)."""
    names, count = X._team_names(db), {}
    clubs = X.club_teams(db)
    for t in clubs:
        count[names[t]] = count.get(names[t], 0) + 1
    out = {t: clubcodes.CODE_OF.get(t) or (names[t] if count[names[t]] == 1 else f'{names[t]} ({t})') for t in clubs}
    out[X.FA] = FA
    return out


def _bios(db):
    return {b['game_id']: b for b in db[U.BIOS].rows()}


def person(b):
    """What makes a bio the same person in another build of the roster."""
    return b['firstname'], b['lastname'], b['year'], b['month'], b['day']


def _overalls(db):
    out = {}
    for name in AI:
        t = db[name]
        out.update(zip(t.column('game_id'), t.column('skill_overall')))
    return out


def _numbers(db, state, clubs):
    """{game_id: number on the club}."""
    t = db[U.ROSTER]
    pi_gid = {pi: gid for gid, pis in state.pis_of.items() for pi in pis}
    return {pi_gid[pi]: n for pi, n, team in zip(t.column('playerindex'), t.column('jersey'), t.column('team'))
            if team in clubs and pi in pi_gid}


def _order(label, team):
    if team in clubcodes.CODE_OF:
        return 0, label
    return (1, '') if team == X.FA else (2, label)


COLUMNS = ('id', 'name', 'pos', 'club', 'number', 'ovr')


def players(db):
    """[[id, name, pos, club, number, ovr]] (COLUMNS) of everyone who plays for a club or is a free agent."""
    state, clubs = U.State(db), X.club_teams(db)
    names, where, bios, ovr = labels(db), X.where(db), _bios(db), _overalls(db)
    numbers = _numbers(db, state, clubs)
    rows = []
    for gid, team in where.items():
        b = bios.get(gid)
        if b is None or team not in names:
            continue
        pos = b['position']
        rows.append((_order(names[team], team), pos == U.GOALIE, -ovr.get(gid, 0), gid,
                     [gid, X._name(b), POSITION[pos] if pos < len(POSITION) else '?', names[team],
                      numbers.get(gid) if team != X.FA else None, ovr.get(gid)]))
    rows.sort(key=lambda r: r[:4])
    return [r[4] for r in rows]


def nhl_calendar(db):
    """[(month 1-12, day 1-31, home code, away code)] of the NHL season the file carries (calendar.py's nhl32schedule)."""
    from . import calendar as C
    t = db[C.TABLE32]
    out = []
    for r in t.rows():
        home, away = C.CODES32.get(r['home']), C.CODES32.get(r['away'])
        if home and away:
            out.append((r['month'] + 1, r['day'] + 1, home, away))
    return out


# --- writing ----------------------------------------------------------------------------------------------------------
def team_of(names, text):
    """The team index a sheet's club cell names (`names`: labels()), or None."""
    code = clubcodes.canon(text)
    if code in clubcodes.TEAM_OF:
        return clubcodes.TEAM_OF[code]
    if code in (FA, 'FREE AGENT', 'FREE AGENTS', '-'):
        return X.FA
    want = str(text or '').strip().casefold()
    return next((t for t, n in names.items() if n.casefold() == want), None)


def edit(db, clubs=(), numbers=(), ratings=()):
    """Do `clubs` [(player id, club text)], `numbers` [(player id, sweater number)] and `ratings` [(player id,
    {ratings field: value})] as one piece. A row or value that is there already is skipped. -> [{id, name, pos, from, to,
    number, was, ratings?, overall?}] (from / to None: no move; ratings [[label, old, new]], overall [old, new]).
    FileError when the roster refuses it; `db` is then as it was."""
    names, where, bios = labels(db), X.where(db), _bios(db)
    moves, bad, seen = [], [], set()
    for gid, text in clubs:
        b = bios.get(gid)
        if b is None or gid not in where:
            bad.append(f'Player {gid} is not in this roster.')
            continue
        to = team_of(names, text)
        if to is None:
            bad.append(f'{X._name(b)}: there is no club {str(text)[:40]!r}.')
        elif to != where[gid]:
            if gid in seen:
                bad.append(f'{X._name(b)} is in the list twice.')
            seen.add(gid)
            moves.append((gid, to))
    if bad:
        raise FileError(bad[:20] + ([f'... and {len(bad) - 20} more'] if len(bad) > 20 else []))
    kept = db.keep()
    try:
        done, rated = {}, _rate(db, ratings, bios)      # first: the clubs' new lines go by the new ratings
        if moves:
            try:
                plan = X.move_players(db, moves)
            except X.TradeError as e:
                raise FileError(e.problems) from None
            for m in plan.moves:
                done[m.game_id] = {'id': m.game_id, 'name': m.name, 'pos': POSITION[bios[m.game_id]['position']],
                                   'from': names[m.frm], 'to': names[m.to], 'number': m.number, 'was': m.old_number}
        for gid, was, number in _renumber(db, numbers, bios):
            row = done.setdefault(gid, {'id': gid, 'name': X._name(bios[gid]), 'pos': POSITION[bios[gid]['position']],
                                        'from': None, 'to': None, 'was': was})
            row['number'] = number
        for gid, what, overall in rated:
            row = done.setdefault(gid, {'id': gid, 'name': X._name(bios[gid]), 'pos': POSITION[bios[gid]['position']],
                                        'from': None, 'to': None, 'number': None, 'was': None})
            row.update(ratings=what, overall=overall)
    except FileError:
        db.put_back(kept)
        raise
    return list(done.values())


def _rate(db, ratings, bios):
    """Set the ratings that differ -> [(id, [[label, old, new]], [old overall, new overall])]. The overall and the other
    summary values move as the roster's own formula says (ratings.Model), as a rating changed in the app moves them."""
    out, bad, tables = [], [], {}
    for name, groups in zip(AI, (R.SKATER_GROUPS, R.GOALIE_GROUPS)):
        t = db[name]
        there = {f.name: f for f in t.fields}
        tables[name] = (t, {g: i for i, g in enumerate(t.column('game_id'))},
                        {f: (label, there[f].low, min(R.TOP, there[f].low + (1 << there[f].depth) - 1))
                         for _title, items in groups for f, label in items if f in there})
    todo = {name: [] for name in AI}
    for gid, values in ratings:
        name = next((n for n in AI if gid in tables[n][1]), None)
        if name is None or gid not in bios:
            bad.append(f'Player {gid} is not in this roster.')
            continue
        t, at, fields = tables[name]
        what, row = {}, at[gid]
        for f, v in values.items():
            label, low, high = fields.get(f) or (None, 0, 0)
            if label is None:
                bad.append(f'{X._name(bios[gid])}: {"a goalie" if name == AI[1] else "a skater"} has no rating {f!r}.')
            elif isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
                if v != t.get(row, f):
                    bad.append(f'{X._name(bios[gid])}: {label} goes from {low} to {high}.')
            elif v != t.get(row, f):
                what[f] = v
        if what:
            todo[name].append((gid, row, what))
    if bad:
        raise FileError(bad[:20] + ([f'... and {len(bad) - 20} more'] if len(bad) > 20 else []))
    for name, rows in todo.items():
        t, _at, fields = tables[name]
        model = R.Model.fit(t) if rows else None        # before the first change
        for gid, row, what in rows:
            before = t.row(row)
            old, new = model.predict(before), model.predict(dict(before, **what))
            for f, v in what.items():
                t.set(row, f, v)
            for f in model.targets:
                if old[f] != new[f]:
                    t.set(row, f, max(0, min(R.TOP, before[f] + new[f] - old[f])))
            out.append((gid, [[fields[f][0], before[f], v] for f, v in what.items()],
                        [before['skill_overall'], t.get(row, 'skill_overall')]))
    return out


def _renumber(db, numbers, bios):
    """Give the players their numbers (after the moves) -> [(id, old, new)]; two of a club may swap in one go."""
    if not numbers:
        return []
    state, clubs, where, names = U.State(db), X.club_teams(db), X.where(db), labels(db)
    roster = db[U.ROSTER]
    row_of = {}
    for i, (pi, team) in enumerate(zip(roster.column('playerindex'), roster.column('team'))):
        if team in clubs:
            row_of[pi] = i
    out, bad, teams = [], [], set()
    brow = {g: i for i, g in enumerate(db[U.BIOS].column('game_id'))}
    for gid, number in numbers:
        b = bios.get(gid)
        if b is None or gid not in where:
            bad.append(f'Player {gid} is not in this roster.')
            continue
        if where[gid] == X.FA:
            continue                                    # a free agent wears none
        row = next((row_of[pi] for pi in state.pis_of[gid] if pi in row_of), None)
        was = roster.get(row, 'jersey')
        if number == was:
            continue
        if isinstance(number, bool) or not isinstance(number, int) or not NUMBER_MIN <= number <= NUMBER_MAX:
            bad.append(f'{X._name(b)}: a number is {NUMBER_MIN} to {NUMBER_MAX}.')
            continue
        roster.set(row, 'jersey', number)
        db[U.BIOS].set(brow[gid], 'jersey', number)
        teams.add(where[gid])
        out.append((gid, was, number))
    worn = {}
    for pi, team, n in zip(roster.column('playerindex'), roster.column('team'), roster.column('jersey')):
        if team in teams:
            worn.setdefault((team, n), []).append(pi)
    touched = {g for g, _w, _n in out}
    for (team, n), pis in sorted(worn.items()):
        who = [state.bio(pi) for pi in pis]
        if len(pis) > 1 and any(b and b['game_id'] in touched for b in who):
            bad.append(f"{names[team]}: {' and '.join(X._name(b) for b in who if b)} would both wear {n}.")
    if bad:
        raise FileError(bad[:20])
    return out


def _people(db):
    """{person: game_id} of the bios one person has alone (two of one name and birth date are told apart by nobody)."""
    seen = {}
    for gid, b in _bios(db).items():
        seen.setdefault(person(b), []).append(gid)
    return {k: v[0] for k, v in seen.items() if len(v) == 1}


def copy_ratings(db, src):
    """Put `src`'s ratings (its players' whole ratings records) on this roster's players, found by name and birth date.
    Clubs, numbers and lines stay. -> {changed, better: [[name, old, new]] (the biggest changes of overall),
    new: [[name, club]] of src's NHL players this roster does not have}."""
    mine, theirs = _people(db), _people(src)
    bios, ovr_old = _bios(db), _overalls(db)
    changed = set()
    styles = {}
    for name in AI:
        t, s = db[name], src[name]
        n = t.record_length
        if s.record_length != n or [f.tag for f in s.fields] != [f.tag for f in t.fields]:
            raise FileError('The two rosters store ratings differently.')
        at = {g: i for i, g in enumerate(s.column('game_id'))}
        gid_of = {g: k for k, g in mine.items()}
        for i, gid in enumerate(t.column('game_id')):
            j = at.get(theirs.get(gid_of.get(gid)))
            if j is None:
                continue
            before = bytes(t.data[i * n:i * n + n])
            t.data[i * n:i * n + n] = s.data[j * n:j * n + n]
            t.set(i, 'game_id', gid)
            if bytes(t.data[i * n:i * n + n]) != before:
                changed.add(gid)
                styles[gid] = t.get(i, 'playerstyle')
    state, roster = U.State(db), db[U.ROSTER]       # a club row carries the player's style too
    gid_of = {pi: g for g, pis in state.pis_of.items() for pi in pis}
    for i, pi in enumerate(roster.column('playerindex')):
        style = styles.get(gid_of.get(pi))
        if style is not None and roster.get(i, 'playerstyle') != style:
            roster.set(i, 'playerstyle', style)
    ovr = _overalls(db)
    moved = sorted((g for g in changed if ovr[g] != ovr_old[g]), key=lambda g: (-abs(ovr[g] - ovr_old[g]), -ovr[g], g))
    where, names, theirs_b = X.where(src), labels(src), _bios(src)
    new = [[X._name(theirs_b[g]), names[where[g]]] for k, g in theirs.items()
           if k not in mine and where.get(g) in clubcodes.CODE_OF]
    return {'changed': len(changed), 'overall': len(moved),
            'better': [[X._name(bios[g]), ovr_old[g], ovr[g]] for g in moved[:40]], 'new': sorted(new, key=lambda r: (r[1], r[0]))}


def _rated(db):
    """{player id: ([(field, label)], {field: value})} of the ratings and the overall."""
    out = {}
    for name, groups in zip(AI, (R.SKATER_GROUPS, R.GOALIE_GROUPS)):
        t = db[name]
        there = {f.name for f in t.fields}
        fields = [(f, label) for _title, items in groups for f, label in items if f in there]
        columns = [t.column(f) for f, _label in fields] + [t.column('skill_overall')]
        for gid, values in zip(t.column('game_id'), zip(*columns)):
            out[gid] = (fields, values)
    return out


def diff(old, new):
    """The players whose club, number or ratings differ in `new`, as edit()'s rows (found by name and birth date); a
    player only in one of the two is left out unless an NHL club is involved: from or to None then."""
    a, b = _people(old), _people(new)
    wa, wb, na, nb = X.where(old), X.where(new), labels(old), labels(new)
    ja = _numbers(old, U.State(old), X.club_teams(old))
    jb = _numbers(new, U.State(new), X.club_teams(new))
    ba, bb = _bios(old), _bios(new)
    ra, rb = _rated(old), _rated(new)
    out = []
    for k in sorted(set(a) | set(b), key=str):
        ga, gb = a.get(k), b.get(k)
        fa, fb = na.get(wa.get(ga)), nb.get(wb.get(gb))
        nhl = {wa.get(ga), wb.get(gb)} & set(clubcodes.CODE_OF)
        (fields, was), (theirs, now) = ra.get(ga, ((), ())), rb.get(gb, ((), ()))
        rated = [[label, x, y] for (_f, label), x, y in zip(fields, was, now) if x != y] if fields == theirs else []
        placed = nhl and (fa != fb or ja.get(ga) != jb.get(gb))
        if not placed and not rated:
            continue
        bio = bb[gb] if gb is not None else ba[ga]
        moved = placed and fa != fb
        out.append({'id': gb if gb is not None else ga, 'name': X._name(bio), 'pos': POSITION[bio['position']],
                    'from': fa if moved else None, 'to': fb if moved else None, 'number': jb.get(gb), 'was': ja.get(ga)})
        if rated:
            out[-1].update(ratings=rated, overall=[was[-1], now[-1]])
    return out
