"""1.02 X import and My edits: an applied import is kept the way the card's edits are (RosterCtl.to_keep, the data Save
writes to edits.json), so a later Save and a roster update still have it. The roster is the game's default roster
read at run time; nothing is written outside tmp_path."""
from overtime_roster.app import myedits

from sheets_support import a_skater, app, edit, export_book, write_book  # noqa: F401  (app: fixture)
import os


def test_applied_import_is_in_what_save_keeps(app, tmp_path):
    gid, pi = a_skater(app)
    book = export_book(app, tmp_path)
    edit(book, 'Players', gid, 'First name', 'Zed')
    app.parts['sheets'].import_path(write_book(book, os.path.join(str(tmp_path), 'edit.xlsx')))
    assert app.parts['sheets'].apply()['ok'] is True
    roster, s = app.parts['roster'], app.session
    data, live = roster.to_keep(s.history)
    mine = [it for it in live if it['pi'] == pi]
    assert mine and 'first' in mine[0]['keys']
    clock = roster.clock(s)
    ident = myedits.identity(s, clock, pi)
    assert myedits.find(data, ident) is not None


def test_an_import_taken_back_is_not_kept(app, tmp_path):
    gid, pi = a_skater(app)
    book = export_book(app, tmp_path)
    edit(book, 'Players', gid, 'First name', 'Zed')
    app.parts['sheets'].import_path(write_book(book, os.path.join(str(tmp_path), 'edit.xlsx')))
    app.parts['sheets'].apply()
    assert app.parts['sheets'].take_back()['ok'] is True
    data, live = app.parts['roster'].to_keep(app.session.history)
    assert not [it for it in live if it['pi'] == pi]


def test_an_imported_name_rating_and_ovr_come_back_after_a_roster_update(app, tmp_path):
    """Plan X: import, Save, roster update, edits still there. The update is stood in for by taking the import back
    (the roster is the stock one again, as an update rewrites a player's values), then myedits.replay, as update_ctl
    does after an update, from the edits.json Save wrote."""
    from overtime_core import ratings
    from overtime_roster.app import roster_card as RC, sheets_book as B
    gid, pi = a_skater(app)
    s, roster = app.session, app.parts['roster']
    ai = s.ai(s.bio(pi)[1])[2]
    field, label = B.group_fields(s, B.SKATER)[0][0]
    book = export_book(app, tmp_path)
    edit(book, 'Players', gid, 'First name', 'Zed')
    edit(book, B.SKATER, gid, label, ai[field] - 1 if ai[field] > 50 else ai[field] + 1)
    app.parts['sheets'].import_path(write_book(book, os.path.join(str(tmp_path), 'edit.xlsx')))
    assert app.parts['sheets'].apply()['ok'] is True
    clock = roster.clock(s)
    after = RC.values(s, clock, pi)
    rated = dict(s.ai(s.bio(pi)[1])[2])
    data, live = roster.to_keep(s.history)          # what Save writes to edits.json
    roster.kept_saved(data, live)
    assert myedits.load() == data                   # on disk, under the test's own home
    assert app.parts['sheets'].take_back()['ok'] is True
    assert RC.values(s, clock, pi)['first'] != 'Zed'
    out = myedits.replay(s, clock, myedits.load(), model_of=lambda table: ratings.Model.fit(s.db[table]))
    assert out['applied'] >= 1 and not [k for k in out['skipped'] if k.get('who', '').endswith(after['last'])]
    back = RC.values(s, clock, pi)
    assert back['first'] == 'Zed' and back['last'] == after['last']
    assert s.ai(s.bio(pi)[1])[2][field] == rated[field] and s.ai(s.bio(pi)[1])[2]['skill_overall'] == rated['skill_overall']
