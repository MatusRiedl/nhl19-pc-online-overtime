"""Spreadsheet export and import for the Roster tab (1.02 X; docs/notes/spreadsheets.md, the plan's X section).

- Export writes an .xlsx (default) or a CSV zip of sheets_book's tables into a folder the user picks.
- Import reads a file (size checked before it is read), builds the plan (sheets_book.plan), and runs a Preview: the same
  RosterCtl._write the card uses, under the lock, then dropped again (nothing changes, history and edits are as before).
- Apply re-plans from the file and runs the writes for real. They are logged as the card logs them, so Save records
  them in edits.json and updates keep them. Take back drops exactly the changes this import made.
- Import waits while a card or another draft is open (the drafts are never applied behind the user's back).

The rest of the workbook (lines, strategy, colours; the Settings rows) plugs in as sections: see SECTIONS below.
"""
import datetime
import os
import time
import traceback

from overtime_core import sheets as S

from . import roster_card as RC, sheets_book as B
from .session import EditError
from .registry import Part

MAX_FILE = 5 * 1024 * 1024
VERIFY_SHOWN = 100          # the Preview lists this many of the Verify problems an import would add (and counts all)
FILE_KINDS = ('Spreadsheet (*.xlsx;*.zip)',)


# 1.02 X: the parts of the workbook beyond Players and ratings, one module each (sheets_teams: lines, strategy,
# colours; sheets_settings: Settings). A section is an object (a module) with:
#   NAME            its id, e.g. 'teams' or 'settings'
#   SESSION         True: it writes the roster (s.history changes: tried and dropped by Preview, kept by Apply, dropped
#                   by Take back with the players' changes). False: it writes outside the roster (settings): Preview
#                   never calls its writers; Apply does; Take back calls its take_back.
#   tables(ctl, s, clock) -> [S.Table]                      export (under the lock)
#   plan(ctl, s, clock, book, opts) -> {'items': [...], 'refused': [{sheet,row,column,text}], 'notes': [str]}
#                                                           no writes; `opts` holds the page's ticks ({'settings': bool})
#   SESSION True:  run(ctl, s, clock, items) -> (done, failed, made)   under the lock; `made` the Changes it wrote
#   SESSION False: apply(ctl, items) -> (done, failed, undo); take_back(ctl, undo) -> [str] (what could not go back)
#   EARLY (SESSION True, optional): True: the section is also called before the players' cards (stage 'first': the
#                   trades, so a number that only clashes on the new team is checked on the new team). Every SESSION
#                   section's plan gets opts['stage'] ('first' or 'late'; 'late' runs after the cards) and returns the
#                   items of that stage only. Each stage's plan is made just before its writes, on the roster as they left it.
# done entries: {'who', 'words', 'sheet', 'row'} at least; failed entries: {'sheet', 'row', 'column', 'text'}.
# Order of an import: EARLY sections (first), the players' cards, the other SESSION sections (late), the SESSION False ones.
SECTIONS = []


def section(module):
    """Registers a workbook section (once; the order of registering is the order of applying)."""
    if module not in SECTIONS:
        SECTIONS.append(module)
    return module


class SheetsCtl(Part):
    SLICES = {'sheets': 'view'}
    CALLS = {'sheets_export': 'export', 'sheets_import': 'import_file', 'sheets_import_path': 'import_path',
             'sheets_apply': 'apply', 'sheets_take_back': 'take_back', 'sheets_close': 'close',
             'sheets_option': 'option'}
    TAB = None

    def __init__(self, ctl):
        super().__init__(ctl)
        self.book = None        # the read file: {sheet: rows}
        self.name = ''          # the file's name, for the window
        self.preview = None     # the last Preview: {items, refused, notes, rows, seconds}
        self.result = None      # the last Apply: {done, failed}
        self.applied = []       # the Changes Apply made (Take back drops them)
        self.undo = []          # [(section, undo)] of the sections that write outside the roster, for Take back
        self.opts = {'settings': False}     # the page's ticks: Settings rows import only when ticked
        self.shared = 0         # rows of the last run that a copy's shared record had made already

    # --- waiting for drafts ---------------------------------------------------------------------------------------------
    def _drafts(self):
        """What is open that Import must wait for ('' when nothing): the card, the trade window, lines, strategy, gear
        (jerseys: the team colours are its drafts)."""
        out = []
        for name in ('roster', 'trade', 'lines', 'strategy', 'jerseys'):
            part = self.ctl.parts.get(name)
            text = part.drafts() if part is not None and hasattr(part, 'drafts') else ''
            if text:
                out.append(text)
        return ' '.join(out)

    # --- export ------------------------------------------------------------------------------------------------------
    def export(self, folder=None, kind='xlsx'):
        """Export...: the open roster as one workbook (or CSV zip) in a folder the user picks. {path}, {type: true}
        in browser mode (the page then asks for the folder), {cancelled} or {error}."""
        c = self.ctl
        if folder is None:
            pick = getattr(c.host, 'pick', None)
            folder = pick(True, '', ()) if pick else None
        if folder is None:
            return {'type': True}
        if not folder:
            return {'cancelled': True}
        with c.lock:
            s = c.session
            if s is None:
                return self._say('Open a roster in Setup first.')
            clock = c.parts['roster'].clock(s)
            tables = B.export_tables(s, clock)
            for sec in SECTIONS:
                tables += sec.tables(c, s, clock)
            data = S.to_xlsx(tables) if kind == 'xlsx' else S.to_csv_zip(tables)
        stamp = datetime.date.today().isoformat()
        ext = 'xlsx' if kind == 'xlsx' else 'zip'
        path = os.path.join(folder, f'Overtime roster {stamp}.{ext}')
        try:
            with open(path, 'wb') as f:
                f.write(data)
        except OSError as err:
            return self._say(f'The spreadsheet could not be written: {err.strerror or err}.')
        c.say(f'Roster written to {path}.', 'good')
        return {'path': path}

    # --- import ------------------------------------------------------------------------------------------------------
    def import_file(self):
        """Import...: Windows' picker for a spreadsheet, then import_path. {type: true} in browser mode."""
        pick = getattr(self.ctl.host, 'pick', None)
        path = pick(False, '', FILE_KINDS) if pick else None
        if path is None:
            return {'type': True}
        if not path:
            return {'cancelled': True}
        return self.import_path(path)

    def import_path(self, path):
        """A spreadsheet read and previewed. Nothing in the roster changes here."""
        try:
            size = os.path.getsize(path)
        except OSError as err:
            return self._say(f'The file could not be read: {err.strerror or err}.')
        if size > MAX_FILE:
            return self._say('The file is bigger than 5 MB: it is not a roster export.')
        try:
            with open(path, 'rb') as f:
                data = f.read(MAX_FILE + 1)
        except OSError as err:
            return self._say(f'The file could not be read: {err.strerror or err}.')
        try:
            book = {name: [[S.unguard(v) for v in row] for row in rows] for name, rows in S.read_book(data).items()}
        except S.SheetError as err:
            return self._say(str(err))
        self.book = book
        self.name = os.path.basename(path)
        self.result = None
        self.opts = {k: False for k in self.opts}      # a new file starts with the ticks off
        return self._preview()

    def _preview(self):
        c = self.ctl
        waiting = self._drafts()
        if waiting:
            return self._say(f'Import waits: {waiting} Apply or Take back those first.')
        t0 = time.perf_counter()
        with c.lock:
            s = c.session
            if s is None:
                return self._say('Open a roster in Setup first.')
            clock = c.parts['roster'].clock(s)
            try:
                plan, done, _made = self._import(s, clock, keep=False)
            except Exception as err:            # the import dropped what it wrote; the window says so
                return self._failed('could not be checked', err)
            if self.shared:
                plan['notes'].append(f'{self.shared} rows are copies of a player listed (International or Pro-Am '
                                     'copies share his record): they change with him.')
            verify = [{'level': i.level, 'rule': i.rule, 'message': i.message,
                       'team': s.team_name(i.team) if i.team is not None else ''} for i in plan['verify']]
        self.preview = {'items': done, 'refused': plan['refused'], 'notes': plan['notes'], 'rows': plan['rows'],
                        'shared': self.shared, 'verify': verify, 'seconds': round(time.perf_counter() - t0, 2)}
        c.say(f'{self.name}: {len(done)} changes would apply, {len(plan["refused"])} refused. '
              'Check the list, then Apply.', 'info')
        c.changed('sheets')
        return {'ok': True}

    @staticmethod
    def _ovr_note(p):
        """A typed OVR the ratings in the same row moved past: the ratings win (the card's rule), and the note says so."""
        typed = p['typed'].get('ovr')
        if typed is None or not p['rated'] or p['ovr_after'] == typed:
            return []
        return [f"{p['who']}: typed overall {typed}, the ratings give {p['ovr_after']}: ratings win."]

    def _run(self, s, clock, items, keep):
        """Writes `items` through RosterCtl._write. keep=False: the trial run, every change dropped again. Returns
        (done, failed). Under the lock; on an unexpected error everything this run wrote is taken back."""
        roster = self.ctl.parts['roster']
        done, failed, made = [], [], []
        self.shared = 0
        try:
            with self.ctl.lock:
                for it in items:
                    pi = it['pi']
                    who, before = roster.who(s, pi), roster.ovr_of(s, pi)     # the names the list shows: now
                    try:
                        ch, words = roster._write(s, clock, pi, it['changes'])
                    except EditError as err:
                        failed.append({'sheet': it['sheet'], 'row': it['row'], 'column': '', 'text': str(err)})
                        continue
                    if not any(h is ch for h in s.history):
                        self.shared += 1    # no record changed: a copy shares his bio with a player already written
                        continue
                    made.append(ch)
                    rated = any(k.startswith('ratings.') for k, _o, _n in it['changes'])
                    done.append({'pi': pi, 'gid': it['gid'], 'sheet': it['sheet'], 'row': it['row'],
                                 'who': who, 'words': words, 'ch': ch, 'typed': it['typed'],
                                 'rated': rated, 'ovr_before': before, 'ovr_after': roster.ovr_of(s, pi), 'notes': []})
        except BaseException:
            self._drop(s, made)
            roster.edits.prune(s.history)
            raise
        if not keep:
            self._drop(s, made)
            roster.edits.prune(s.history)
        return done, failed

    def _import(self, s, clock, keep):
        """The whole import under the lock, in the order the sections' docs give: the EARLY sections (trades), then the
        players' cards (planned again after them), then the other SESSION sections (lines, strategy, colours), then the
        sections that write outside the roster (Settings) when keep. keep=False (Preview): every roster change is dropped
        again and the outside sections' writers are not called. Returns (plan, done, made): plan {items, refused, notes,
        rows}; made, the roster Changes this import wrote (kept by Apply, dropped by Preview)."""
        roster = self.ctl.parts['roster']
        plan = {'items': [], 'refused': [], 'notes': [], 'rows': 0, 'verify': []}
        done, made = [], []
        start = list(s.history)          # every change made after this is the import's (under the lock)
        base = None if keep else set(s.verify())     # Preview: Verify before, to list only what the import adds
        try:
            self._stage(s, clock, plan, keep, 'first', done, made)
            # the trades of the first stage: {pi: his card values before the trade}
            moved = {d['pi']: d.get('before') or {} for d in done if d.get('pi') is not None}
            cards = B.plan(s, clock, self.book, roster.model_of, expect_fingerprint=B.fingerprint(s, clock))
            if moved:
                dropped = []
                cards['items'] = _not_put_back(cards['items'], moved, dropped)
                plan['notes'] += [f"{roster.who(s, pi)}: the trade gave him #{RC.values(s, clock, pi)['num']} (#{old} "
                                  f"is taken on his new team); the file's #{old} is not written."
                                  for pi, key, old in dropped if key == 'num']
            plan['rows'], plan['notes'] = cards['rows'], plan['notes'] + cards['notes']
            plan['refused'] += cards['refused']
            card_done, failed = self._run(s, clock, cards['items'], keep=True)   # Preview too: _import drops them at the end
            for p in card_done:
                p['notes'] = self._ovr_note(p)
            plan['notes'] += [n for p in card_done for n in p['notes']]
            plan['refused'] += failed
            done += card_done
            made += [p['ch'] for p in card_done]
            self._stage(s, clock, plan, keep, 'late', done, made)
            if base is not None:                     # every roster change of the trial is still in place here
                plan['verify'] = [i for i in s.verify() if i not in base]
            for sec in SECTIONS:
                if sec.SESSION:
                    continue
                got = sec.plan(self.ctl, s, clock, self.book, dict(self.opts))
                plan['refused'] += got.get('refused', [])
                plan['notes'] += got.get('notes', [])
                if keep:
                    d, f, undo = sec.apply(self.ctl, got.get('items', []))
                    self.undo.append((sec, undo))
                else:
                    d, f = [dict(it, done=False) for it in got.get('items', [])], []
                done += d
                plan['refused'] += f
        except BaseException:
            self._drop(s, _since(s, start))     # a section's own list may not have reached `made`
            roster.edits.prune(s.history)
            raise
        if not keep:
            self._drop(s, _since(s, start))
        roster.edits.prune(s.history)
        return plan, done, made

    def _stage(self, s, clock, plan, keep, stage, done, made):
        """The SESSION sections' plans and writes for one stage ('first': the EARLY sections only; 'late': all of them),
        appended to `done` and `made` (under the lock). The plan is made just before the writes. A section that is not
        EARLY takes no part in the first stage. keep=False: the caller drops `made` (Preview)."""
        for sec in SECTIONS:
            if not sec.SESSION or (stage == 'first' and not getattr(sec, 'EARLY', False)):
                continue
            got = sec.plan(self.ctl, s, clock, self.book, dict(self.opts, stage=stage))
            plan['refused'] += got.get('refused', [])
            plan['notes'] += got.get('notes', [])
            d, f, m = sec.run(self.ctl, s, clock, got.get('items', []))
            done += d
            made += m
            plan['refused'] += f

    def option(self, key, value):
        """A tick of the import window (Settings rows: off by default). The Preview runs again with it."""
        if key not in self.opts:
            return self._say(f'No import option {key}.')
        self.opts[key] = bool(value)
        return self._preview() if self.book is not None else {'ok': True}

    @staticmethod
    def _drop(s, changes):
        live = [ch for ch in changes if any(h is ch for h in s.history)]
        if live:
            s.drop(live)

    def apply(self):
        """Apply: the file's plan again (the roster may have moved since the Preview), then the writes for real."""
        c = self.ctl
        if self.book is None:
            return self._say('Import a spreadsheet first.')
        waiting = self._drafts()
        if waiting:
            return self._say(f'Import waits: {waiting} Apply or Take back those first.')
        with c.lock:
            s = c.session
            if s is None:
                return self._say('Open a roster in Setup first.')
            clock = c.parts['roster'].clock(s)
            before_undo, self.undo = self.undo, []
            start = list(s.history)
            try:
                plan, done, _made = self._import(s, clock, keep=True)
            except Exception as err:            # nothing of it is kept; the import before it can still be taken back
                self.undo = before_undo
                return self._failed('failed, nothing was applied', err)
            self.applied = _since(s, start)     # every change the import made, the sections' included
            self.result = {'done': [{k: v for k, v in p.items() if k != 'ch'} for p in done],
                           'failed': plan['refused']}
            c.issues = None
            c.card_error = ''
        for p in done:
            for what, old, new in (p['ch'].details if p.get('ch') is not None else ()):
                c.host.log(f'  {what}: {old} -> {new}')
        c.say(f'Import applied: {len(done)} changes. Press Save when you are done.', 'good')
        c.changed('editor', 'lines', 'save', 'roster', 'roster_card', 'rail', 'sheets')
        self.preview = None
        return {'ok': True, 'changed': len(done)}

    def take_back(self):
        """Take back import: drops every change this import made (the newest of them may not be behind a later edit
        that touched the same players; then the label of that edit is said)."""
        c = self.ctl
        with c.lock:
            s = c.session
            if s is None or not (self.applied or self.undo):
                return self._say('Nothing to take back.')
            if self.applied and not s.drop(self.applied):
                later = self._blocker(s)
                return self._say(f'Cannot take back the import: {later} came after it and changed the same players.')
            n = len(self.applied)
            self.applied = []
            stuck = [t for sec, undo in self.undo for t in sec.take_back(c, undo)]
            self.undo = []
            if stuck:
                c.host.log('Take back import: ' + '; '.join(stuck))
            self.result = None
            c.parts['roster'].edits.prune(s.history)
            c.issues = None
        c.say(f'Import taken back: {n} players as before.', 'good')
        c.changed('editor', 'lines', 'save', 'roster', 'roster_card', 'rail', 'sheets')
        return {'ok': True}

    def _blocker(self, s):
        """The label of the first change after the import that touched its players (or re-made the database)."""
        at = [i for i, ch in enumerate(s.history) if any(ch is a for a in self.applied)]
        if not at:
            return 'a later change'
        keys = {k for ch in self.applied for k in ch.snaps}
        later = next((x for x in s.history[at[0] + 1:] if not any(x is a for a in self.applied)
                      and (x.kept is not None or keys & set(x.snaps))), None)
        return later.label if later is not None else 'a later change'

    def close(self):
        self.book, self.preview, self.result = None, None, None
        self.opts = {k: False for k in self.opts}      # the next file starts with the ticks off
        self.ctl.changed('sheets')
        return {'ok': True}

    def _failed(self, what, err):
        """An unexpected error during the import (the roster is as before it): said, and the details logged."""
        self.ctl.host.log(f'Import {what}: ' + ''.join(traceback.format_exception(err)).rstrip())
        return self._say(f'The import {what}: {err}. The Logs window has the details.')

    def _say(self, text):
        self.ctl.say(text, 'bad')
        self.ctl.changed('sheets')
        return {'ok': False, 'error': text}

    # --- the page's view -----------------------------------------------------------------------------------------------
    def view(self):
        p = self.preview
        out = {'open': self.book is not None, 'name': self.name, 'applied': len(self.applied),
               'can_take_back': bool(self.applied or self.undo), 'opts': dict(self.opts)}
        if p is not None:
            out.update({
                'items': [{'who': it['who'], 'sheet': it['sheet'] if 'sheet' in it else '',
                           'words': list(it['words']) if isinstance(it['words'], (list, tuple)) else [it['words']]}
                          for it in p['items']],
                'verify': [dict(i) for i in p.get('verify', [])[:VERIFY_SHOWN]],
                'verify_count': len(p.get('verify', [])),
                'refused': [dict(r) for r in p['refused']],
                'notes': list(p['notes']), 'rows': p['rows'], 'seconds': p['seconds']})
        if self.result is not None:
            out['result'] = {'changed': len(self.result['done']), 'refused': [dict(r) for r in self.result['failed']]}
        return out


def _since(s, start):
    """The changes in the session's history that are not in `start` (a copy of the history taken earlier)."""
    old = {id(ch) for ch in start}          # `start` holds them, so their ids stay unique
    return [ch for ch in s.history if id(ch) not in old]


def _not_put_back(items, moved, dropped=None):
    """What a trade changed on a player's card (his number when it was taken, his contract, his letter) is the
    trade's, unless the row typed a new value: a card change that only puts back his value before the trade
    (`moved`: {pi: roster_card.values before the trade}) is dropped, and so is an item left with nothing to change.
    A field the trade did not touch gives no change for an unedited cell anyway. `dropped` (a list) gets
    (pi, field, the file's value) of each change left out."""
    out = []
    for it in items:
        old = moved.get(it['pi'])
        if old is not None:
            keep = [c for c in it['changes'] if not (c[0] in old and c[2] == old[c[0]])]
            if dropped is not None:
                dropped += [(it['pi'], c[0], c[2]) for c in it['changes'] if c not in keep]
            it = dict(it, changes=keep)
            if not it['changes']:
                continue
        out.append(it)
    return out


# the sections, in the order they apply (registering them here keeps them seen by the exe's builder)
from . import sheets_teams  # noqa: E402  (Lines, Strategy, Teams colours, trades)
section(sheets_teams)
from . import sheets_settings  # noqa: E402  (the Settings sheet)
section(sheets_settings)
