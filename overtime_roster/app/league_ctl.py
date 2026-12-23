"""The League tab: the public league views of the Overtime server (overtime_server/leagues.py, GET /api/leagues*),
read-only. Standings, leaders, the games newest first and a game center for the picked game. Player names come from
the roster open in this app (the server sends the game's player ids only: roster game_id); an id this roster does not
know shows as "#<jersey>". The tab asks the server on show and every POLL seconds while it shows. Admins change a
league on the server's web page (/league-admin), which Manage opens in the browser. docs/league-admin.md.
1.06.1: a GM starts a league game here ("Play league game", or a game of the schedule): the server opens its lobby, or
joins the one the opponent waits in, and the Multiplayer tab takes over (MultiplayerCtl.play_league).
"""
import datetime
import re
import threading
import time
import webbrowser

from . import lobby_client as LC
from .registry import Part
from .session import BIOS

POLL = 60               # seconds between asks while the tab shows
PLAY_POLL = 15          # seconds between looks at who waits for me, while the tab shows
LEADERS = 20            # rows per leaders list
LEAGUE_ID = re.compile(r'^[a-z0-9][a-z0-9-]{1,23}$')
POSITIONS = ('C', 'LW', 'RW', 'D', 'G')    # the box score's PosType (docs/notes/game-box-score.md)
ENDINGS = {'reg': 'REG', 'ot': 'OT', 'so': 'SO'}
MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


def _local(iso):
    """A server time ('2026-12-19T20:41:00Z', UTC) as this PC's local datetime, or None."""
    try:
        when = datetime.datetime.strptime(iso, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        return None
    return when.astimezone()


def _day_label(day, today):
    if day == today:
        return 'Today'
    if day == today - datetime.timedelta(days=1):
        return 'Yesterday'
    return f'{MONTHS[day.month - 1]} {day.day}' + (f', {day.year}' if day.year != today.year else '')


def _short_date(iso):
    """'2026-12-01' -> 'Dec 1'."""
    try:
        d = datetime.date.fromisoformat(iso)
    except (TypeError, ValueError):
        return iso or ''
    return f'{MONTHS[d.month - 1]} {d.day}'


def _day(epoch):
    d = datetime.datetime.fromtimestamp(epoch)
    return f'{MONTHS[d.month - 1]} {d.day}'


def _clock(seconds):
    s = int(seconds or 0)
    return f'{s // 60}:{s % 60:02d}'


def _pos(v):
    return POSITIONS[v] if isinstance(v, int) and 0 <= v < len(POSITIONS) else (v or '')


def _pct(v):
    return '' if v is None else (f'{v:.3f}'[1:] if v < 1 else '1.000')


def compare(g):
    """The team comparison of a game row (leagues.GAME_COLUMNS): [{label, a, b, wa, wb}] host first; a number the
    game did not report leaves its row out. PIM comes in seconds of penalty time (docs/notes/game-report-fields.md)."""
    def side(key):
        return g.get('host_' + key), g.get('guest_' + key)
    rows = []

    def add(label, a, b, wa, wb):
        if wa is None or wb is None:
            return
        rows.append({'label': label, 'a': a, 'b': b, 'wa': max(wa, 0), 'wb': max(wb, 0)})
    a, b = side('shots')
    add('Shots', a, b, a, b)
    a, b = side('hits')
    add('Hits', a, b, a, b)
    (pa, pb), (oa, ob) = side('ppg'), side('ppo')
    if None not in (pa, pb, oa, ob):
        add('Power play', f'{pa}/{oa}', f'{pb}/{ob}', pa or 0, pb or 0)
    fa, fb = side('fow')
    if fa is not None and fb is not None and fa + fb:
        add('Faceoffs', f'{round(100 * fa / (fa + fb))}%', f'{round(100 * fb / (fa + fb))}%', fa, fb)
    a, b = side('pim')
    if a is not None and b is not None:
        add('PIM', round(a / 60), round(b / 60), a, b)
    a, b = side('toa')
    if a is not None and b is not None:
        add('Time on attack', _clock(a), _clock(b), a, b)
    return rows


class LeagueCtl(Part):
    SLICES = {'league': 'view'}
    CALLS = {'lg_pick': 'pick', 'lg_game': 'pick_game', 'lg_refresh': 'refresh', 'lg_manage': 'manage',
             'lg_play': 'play', 'lg_opponent': 'pick_opponent'}
    TAB = 'league'

    def __init__(self, ctl):
        super().__init__(ctl)
        self.lock = threading.Lock()
        self.threads = True
        self.sleep = time.sleep
        self.now = time.time
        self.make_client = None     # tests: (base url) -> a client; else the Multiplayer tab's lobby client
        self.shown_now = False
        self.poller = None
        self.state = 'idle'         # idle | loading | ok | down
        self.error = ''
        self.catalog = []           # [{id, name, start, end, clubs, lines}]
        self.lid = None             # the league in view
        self.data = None            # GET /api/leagues/<lid>
        self.gid = None             # the picked game
        self.detail = None          # GET /api/leagues/<lid>/game/<gid>, or None
        self.updated = None         # time of the last good answer
        self.last = 0.0             # time of the last ask
        self.mine = None            # POST /api/leagues/<lid>/me: what I can do in it; None: an older server, or no id yet
        self.mine_last = 0.0
        self.club = None            # the opponent picked for "Play league game" (a club), None: the first one
        self.play_error = ''
        self.playing = False        # a start is on its way

    # --- the server ----------------------------------------------------------------------------------------------
    def base(self):
        return f"https://{self.ctl.setup.server['host']}"

    def client(self):
        if self.make_client is not None:
            return self.make_client(self.base())
        return self.ctl.parts['multiplayer'].client()

    def my_ext(self):
        mp = self.ctl.parts.get('multiplayer')
        return mp.ext()[0] if mp is not None else None

    def _ask_mine(self, client, lid):
        """What I can do in the league, or None: no ShadNet id, a server before 1.06.1."""
        ext = self.my_ext()
        if not ext or not lid:
            return None
        try:
            return client.league_me(lid, ext)
        except LC.LobbyRefused:
            return None

    def look_mine(self):
        """Only my part again: the opponent may wait in a lobby by now."""
        with self.lock:
            lid, self.mine_last = self.lid, self.now()
        try:
            mine = self._ask_mine(self.client(), lid)
        except LC.LobbyError:
            return                  # the next full look says so
        with self.lock:
            if self.lid != lid or mine == self.mine:
                return
            self.mine = mine
        self.ctl.changed('league')

    def fetch(self):
        """One ask: the catalog, the league in view, the picked game's lines. Not under any lock while it waits."""
        with self.lock:
            lid, gid = asked = self.lid, self.gid
            if self.state != 'ok':
                self.state = 'loading'
        self.ctl.changed('league')
        try:
            c = self.client()
            catalog = (c.leagues() or {}).get('leagues') or []
            ids = [x['id'] for x in catalog]
            if lid not in ids:
                # first time here: the newest league that has clubs, else the newest
                lid, gid = next((x['id'] for x in catalog if x.get('clubs')), ids[0] if ids else None), None
            data = c.league(lid) if lid else None
            mine = self._ask_mine(c, lid)
            games = (data or {}).get('games') or []
            if gid not in [g['game_id'] for g in games]:
                gid = games[0]['game_id'] if games else None
            detail = c.league_game(lid, gid) if gid is not None and gid in ((data or {}).get('boxes') or []) else None
        except LC.LobbyError as err:
            gone = isinstance(err, LC.LobbyRefused) and err.status == 404
            with self.lock:
                if self.lid != asked[0]:
                    return
                self.state = 'down'
                self.error = ('This server has no league pages yet.' if gone else
                              f"Could not reach {self.ctl.setup.server['host']}. The tab tries again in a minute.")
                self.last = self.now()
            self.ctl.changed('league')
            return
        with self.lock:
            if self.lid != asked[0]:        # another league was picked while this waited: its own ask fills the tab
                return
            self.catalog, self.lid, self.data, self.mine = catalog, lid, data, mine
            self.mine_last = self.now()
            if self.gid == asked[1]:        # else: another game was picked meanwhile, keep it and its lines
                self.gid, self.detail = gid, detail
            self.state, self.error, self.updated, self.last = 'ok', '', self.now(), self.now()
        self.ctl.changed('league')

    def _spawn(self, work, name):
        if not self.threads:
            work()
            return
        threading.Thread(target=self._guard, args=(work,), daemon=True, name=name).start()

    def _guard(self, work):
        try:
            work()
        except Exception as err:    # noqa: BLE001 - a bad answer must not kill the thread; the tab says so
            with self.lock:
                self.state, self.error = 'down', f'Could not read the league ({err})'
            self.ctl.changed('league')

    # --- the tab --------------------------------------------------------------------------------------------------
    def shown(self):
        with self.lock:
            self.shown_now = True
            stale = self.now() - self.last >= 10
        if stale:
            self._spawn(self.fetch, 'lg-fetch')
        if self.threads:
            with self.lock:
                if self.poller is not None and self.poller.is_alive():
                    return
                self.poller = threading.Thread(target=self._poll_loop, daemon=True, name='lg-poll')
                self.poller.start()

    def hide(self):
        with self.lock:
            self.shown_now = False

    def _poll_loop(self):
        while True:
            self.sleep(5)
            with self.lock:
                if not self.shown_now:
                    self.poller = None
                    return
                due = self.now() - self.last >= POLL
                look = self.mine is not None and self.now() - self.mine_last >= PLAY_POLL
            if due:
                self._guard(self.fetch)
            elif look:
                self._guard(self.look_mine)

    # --- calls ------------------------------------------------------------------------------------------------------
    def pick(self, lid):
        if not isinstance(lid, str) or not LEAGUE_ID.match(lid):
            return {'error': 'not a league'}
        with self.lock:
            if lid == self.lid:
                return {'ok': True}
            self.lid, self.data, self.gid, self.detail = lid, None, None, None
            self.mine, self.club, self.play_error = None, None, ''
        self.ctl.changed('league')
        self._spawn(self.fetch, 'lg-fetch')
        return {'ok': True}

    def pick_game(self, gid):
        try:
            gid = int(gid)
        except (TypeError, ValueError):
            return {'error': 'not a game'}
        with self.lock:
            if gid == self.gid:
                return {'ok': True}
            lid, has = self.lid, gid in ((self.data or {}).get('boxes') or [])
            self.gid, self.detail = gid, None
        self.ctl.changed('league')
        if has:
            def one():
                try:
                    detail = self.client().league_game(lid, gid)
                except LC.LobbyError:
                    detail = None
                with self.lock:
                    if self.gid == gid and self.lid == lid:
                        self.detail = detail
                self.ctl.changed('league')
            self._spawn(one, 'lg-game')
        return {'ok': True}

    def pick_opponent(self, club):
        with self.lock:
            if club not in [self._key(x) for x in (self.mine or {}).get('opponents') or []]:
                return {'error': 'not a club of this league'}
            self.club, self.play_error = club, ''
        self.ctl.changed('league')
        return {'ok': True}

    @staticmethod
    def _key(x):
        """The opponent row's value in the picker: 'MTL', or 'TOR:MTL' when I play for several clubs (I sub for one)."""
        return f"{x['as']}:{x['club']}" if x.get('as') else x['club']

    def play(self, club=None, no=None):
        """Start a league game: against `club` (a _key), or game `no` of the schedule. Its lobby opens on the Multiplayer
        tab."""
        if no is not None and (isinstance(no, bool) or not isinstance(no, int)):
            return {'error': 'not a game'}
        with self.lock:
            lid = self.lid
            if self.playing or not lid or not (club or no):
                return {'ok': False}
            self.playing, self.play_error = True, ''
        self.ctl.changed('league')
        got = {}
        try:
            as_, _, them = (club or '').rpartition(':')
            got = self.ctl.parts['multiplayer'].play_league(lid, them or None, no, as_ or None)
        finally:
            with self.lock:
                self.playing, self.play_error = False, got.get('error') or ''
            self.ctl.changed('league')
        if got.get('ok'):
            self.ctl.host.send('goto', 'multiplayer')
        else:
            self._spawn(self.look_mine, 'lg-mine')      # the refusal may mean the game was played meanwhile
        return got

    def refresh(self):
        self._spawn(self.fetch, 'lg-fetch')
        return {'ok': True}

    def manage(self):
        webbrowser.open(self.base() + '/league-admin')
        return {'ok': True}

    # --- names from the open roster -------------------------------------------------------------------------------
    def namer(self):
        """(player_id, jersey) -> a name from the roster open in this app, else '#<jersey>'. Reads the session without
        the controller's lock (a save may hold it): plain dict lookups, and a miss only costs the name."""
        s = getattr(self.ctl, 'session', None)

        def name(pid, jersey=None):
            try:
                i = s.bio_row.get(pid) if s is not None else None
                if i is not None:
                    return s.name(s.rows[BIOS][i])
            except Exception:   # noqa: BLE001 - a roster changing under us: no name this time
                pass
            return f'#{jersey}' if jersey not in (None, '') else f'Player {pid}'
        return name

    # --- the slice --------------------------------------------------------------------------------------------------
    def view(self):
        with self.lock:
            state, error, catalog, lid, data = self.state, self.error, list(self.catalog), self.lid, self.data
            gid, detail, updated = self.gid, self.detail, self.updated
            mine, club, play_error, playing = self.mine, self.club, self.play_error, self.playing
        name = self.namer()
        out = {'state': state, 'error': error, 'server': self.ctl.setup.server['host'],
               'updated': time.strftime('%H:%M', time.localtime(updated)) if updated else '',
               'leagues': [{'value': x['id'], 'label': x['name']} for x in catalog], 'pick': lid,
               'league': None, 'standings': [], 'leaders': None, 'days': [], 'game': None, 'gid': gid, 'play': None,
               'schedule': []}
        if not data:
            return out
        lg = data['league']
        games = data.get('games') or []
        p = lg.get('points') or {}
        out['league'] = {'name': lg['name'], 'dates': (f"{_short_date(lg['start'])} – {_short_date(lg['end'])}" if lg.get('end')
                                                       else f"from {_short_date(lg['start'])}"),
                         'win': p.get('win'), 'otl': p.get('otl'), 'loss': p.get('loss'), 'lines': bool(lg.get('lines')),
                         'clubs': len(data.get('standings') or []), 'games': len(games)}
        out['standings'] = [{'rank': n, **{k: r.get(k) for k in ('club', 'gm', 'gp', 'w', 'l', 'ol', 'pts', 'diff')}}
                            for n, r in enumerate(data.get('standings') or [], 1)]
        out['official'] = lg.get('games') == 'official'
        if data.get('schedule') is not None:        # a server before 1.06.1 has none, and starts no league games
            out['play'] = self._play(mine, club, play_error, playing)
            out['schedule'] = self._schedule(data['schedule'], mine)
        if data.get('leaders'):
            out['leaders'] = self._leaders(data['leaders'], name)
        today = datetime.datetime.now().astimezone().date()
        days = {}
        for g in games:
            when = _local(g.get('date'))
            label = _day_label(when.date(), today) if when else ''
            days.setdefault(label, []).append({
                'id': g['game_id'], 'no': g.get('league_game'), 'host': g['host_club'], 'guest': g['guest_club'], 'hg': g['host_goals'],
                'gg': g['guest_goals'], 'winner': g.get('winner_club'), 'sim': bool(g.get('simulated')),
                'ending': ENDINGS.get(g.get('ending'), ''), 'ot': g.get('ending') in ('ot', 'so')})
        out['days'] = [{'label': k, 'games': v} for k, v in days.items()]
        picked = next((g for g in games if g['game_id'] == gid), None)
        if picked:
            out['game'] = self._game(picked, detail, lg, gid in (data.get('boxes') or []), name)
        return out

    def _play(self, mine, club, error, busy):
        """The "Play league game" block: my club, the opponents to pick from and the picked one, or `why` I cannot start
        one now (`off`: the button is there all the same, greyed out); `lobby`: I sit in a lobby already."""
        mp = self.ctl.parts.get('multiplayer')
        out = {'why': '', 'off': False, 'club': '', 'opponents': [], 'pick': None,
               'button': 'Play league game', 'note': '', 'error': error,
               'busy': busy, 'lobby': bool(mp is not None and mp.code), 'roster': ''}
        if mine is None:
            out['why'] = ('' if self.my_ext() else
                          'Sign in to ShadNet on the Multiplayer tab to play in this league.')
            out['off'] = bool(out['why'])
            return out
        r = mine.get('roster')
        if r:
            out['roster'] = f"League roster: version {r['version']}, {_day(r['time'])}"
        out['club'] = mine.get('club') or ''
        if not mine.get('can'):
            out['why'] = mine.get('why') or ''
            out['off'] = bool(out['why'] and out['club'])       # who is no GM here has no button
            return out
        ops = [x for x in mine.get('opponents') or [] if x.get('can') or x.get('waiting')]
        if not ops:
            out['off'] = True
            out['why'] = ('Nobody else is in this league yet.' if not mine.get('opponents') else
                          'Your schedule is played: no league game is left for you.' if mine.get('games') else
                          'No game with your club is on the schedule yet. A league admin adds games on the admin page.')
            return out

        def label(x):
            has = 'waits for you' if x['waiting'] else f"{x['open']} to play" if x['open'] else f"played {x['played']}"
            return (f"As {x['as']}: " if several else '') + f"{x['club']} · {x['gm']} ({has})"
        several = len(mine.get('clubs') or []) > 1
        soon = {g['no']: n for n, g in enumerate(mine.get('games') or [])}
        ops.sort(key=lambda x: (not x['waiting'], soon.get(x['next'], 9999), x['played'], x['club']))
        out['opponents'] = [{'value': self._key(x), 'label': label(x)} for x in ops]
        x = next((x for x in ops if self._key(x) == club), ops[0])
        out['pick'], out['club'] = self._key(x), x.get('as') or out['club']
        out['button'] = 'Join league game' if x['waiting'] else 'Play league game'
        no = x['waiting_no'] if x['waiting'] else x['next']
        game = next((g for g in mine.get('games') or [] if g['no'] == no), None)
        met = f"You two have played {x['played']}." if x['played'] else 'You two have not met yet.'
        out['note'] = (f"{x['gm']} waits in the lobby of game {no}." if x['waiting'] and no else
                       f"{x['gm']} waits in the lobby." if x['waiting'] else
                       f"Game {no}: {game['away']} at {game['home']}"
                       + (f", {_short_date(game['date'])}" if game.get('date') else '') + f'. {met}' if game else
                       f'It gets the next game number. {met}')
        return out

    @staticmethod
    def _schedule(rows, mine):
        """The league's games in order: what was played with its score, what is open with whether I can start it."""
        mine = mine or {}
        clubs, can = {x['club'] for x in mine.get('clubs') or []} or {mine.get('club')} - {None}, bool(mine.get('can'))
        ok = {(x.get('as') or mine.get('club'), x['club']) for x in mine.get('opponents') or [] if x.get('can') or x.get('waiting')}
        out = []
        for g in rows:
            my = bool(clubs & {g['home'], g['away']})
            played = g['state'] == 'played'
            out.append({'no': g['no'], 'home': g['home'], 'away': g['away'], 'date': _short_date(g.get('date')),
                        'state': g['state'], 'id': g.get('game_id') if played else None,
                        'score': f"{g['away_goals']} – {g['home_goals']}" if g.get('home_goals') is not None else '',
                        'ending': ENDINGS.get(g.get('ending'), '') if played and g.get('ending') != 'reg' else '',
                        'mine': my, 'play': my and can and g['state'] == 'open' and not g.get('playing')
                        and bool(ok & {(g['home'], g['away']), (g['away'], g['home'])}),
                        'sim': bool(g.get('simulated')), 'playing': bool(g.get('playing')),
                        'title': (f"Game {g['no']}: {g['away']} ({g.get('away_gm') or 'no GM'}) at {g['home']} "
                                  f"({g.get('home_gm') or 'no GM'})" + (', simulated' if g.get('simulated') else ''))})
        return out

    @staticmethod
    def _leaders(raw, name):
        def who(r):         # a league with its own roster: the server knows the names (its ids are not this app's)
            return r.get('player') or name(r['player_id'], r.get('jersey'))
        sk = [{'name': who(r), 'club': r['club'], 'gp': r['gp'], 'g': r['g'],
               'a': r['a'], 'pts': r['pts']} for r in raw.get('skaters') or []]
        gl = [{'name': who(r), 'club': r['club'], 'gp': r['gp'],
               'sv_pct': _pct(r.get('sv_pct')), 'gaa': '' if r.get('gaa') is None else f"{r['gaa']:.2f}",
               'w': r.get('w', 0)} for r in raw.get('goalies') or []]

        def top(key):
            return [dict(x, rank=n) for n, x in enumerate(
                sorted(sk, key=lambda x: (-x[key], -x['pts'], x['gp'], x['name']))[:LEADERS], 1)]
        return {'points': top('pts'), 'goals': top('g'), 'assists': top('a'),
                'goalies': [dict(x, rank=n) for n, x in enumerate(gl[:LEADERS], 1)]}

    @staticmethod
    def _game(g, detail, lg, has_lines, name):
        when = _local(g.get('date'))
        out = {'id': g['game_id'], 'no': g.get('league_game'), 'host': g['host_club'], 'guest': g['guest_club'], 'host_gm': g['host_gm'] or 'No GM',
               'guest_gm': g['guest_gm'] or 'No GM', 'sim': bool(g.get('simulated')),
               'host_sub': bool(g.get('host_sub')), 'guest_sub': bool(g.get('guest_sub')), 'hg': g['host_goals'], 'gg': g['guest_goals'], 'winner': g.get('winner_club'),
               'ending': ENDINGS.get(g.get('ending'), ''), 'ot': g.get('ending') in ('ot', 'so'),
               'when': when.strftime('%b %d %H:%M').replace(' 0', ' ') if when else '',
               'compare': compare(g), 'stars': [], 'skaters': {}, 'goalies': [], 'lines': 'off'}
        if not lg.get('lines'):
            return out
        if not has_lines:
            out['lines'] = 'missing'
            return out
        if detail is None:
            out['lines'] = 'loading'
            return out
        if detail.get('missing'):
            out['lines'] = 'missing'
            return out
        out['lines'] = 'on'
        by_id, jerseys, said = {}, {}, {}

        def who(r):
            return r.get('player') or said.get((r['player_id'], r['club'])) or name(r['player_id'], r.get('jersey'))
        for r in (detail.get('skaters') or []) + (detail.get('goalies') or []):
            jerseys[(r['player_id'], r['club'])] = r.get('jersey')
            said[(r['player_id'], r['club'])] = r.get('player')
        for r in detail.get('skaters') or []:
            row = {'name': who(r), 'pos': _pos(r.get('pos')), 'g': r.get('g') or 0,
                   'a': r.get('a') or 0, 'pts': r.get('pts') or 0, 'pm': r.get('pm') or 0, 'sog': r.get('sog') or 0,
                   'hits': r.get('hits') or 0}
            out['skaters'].setdefault(r['club'], []).append(row)
            by_id[(r['player_id'], r['club'])] = f"{row['g']} G, {row['a']} A"
        for club in out['skaters']:
            out['skaters'][club].sort(key=lambda x: (-x['pts'], -x['g'], x['name']))
        for r in detail.get('goalies') or []:
            row = {'name': who(r), 'club': r['club'], 'sa': r.get('sa'),
                   'sv': r.get('sv'), 'sv_pct': _pct(r.get('sv_pct')), 'dec': r.get('dec') or ''}
            out['goalies'].append(row)
            by_id[(r['player_id'], r['club'])] = f"{row['sv']} SV, {row['sv_pct']}"
        for s in sorted(detail.get('stars') or [], key=lambda s: s['star']):
            out['stars'].append({'star': s['star'], 'club': s['club'],
                                 'name': who({**s, 'jersey': jerseys.get((s['player_id'], s['club']))}),
                                 'line': by_id.get((s['player_id'], s['club']), '')})
        return out
