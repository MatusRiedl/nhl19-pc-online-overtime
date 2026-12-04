"""O7 on the player card: a typed OVR becomes ordinary ratings changes (roster_card.ovr_changes), so write, the ledger
and myedits need no new key. A stub session stands in for the game's roster; the numbers are made up."""
import random
from types import SimpleNamespace

import pytest

from overtime_core import ratings as R
from overtime_roster.app import roster_card as RC

from test_ratings_reach import INPUTS, make_table

TABLE = 'exhibitionskaterai'


class Meta:
    def __init__(self, low=0, depth=7):
        self.low, self.depth = low, depth


class StubSession:
    def __init__(self, row, rows):
        self.row = row
        self.db = {TABLE: SimpleNamespace(by_name={f: Meta() for f in INPUTS + ['skill_overall']})}
        self.rows = rows

    def bio(self, pi):
        return None, {'position': 3}

    def ai(self, b):
        return TABLE, 0, self.row


def fixture():
    model = R.Model.fit(make_table())
    rng = random.Random(3)
    row = {f: rng.randint(55, 70) for f in INPUTS}
    row.update(playerstyle='Sniper', skill_overall=0, skill_skate=0)
    row['skill_overall'] = round(model.predict(row)['skill_overall'])
    return model, row


def now_of(row):
    return {'ratings': {f: row[f] for f in INPUTS}}


def test_typed_ovr_becomes_rating_changes_that_hit_the_target():
    model, row = fixture()
    s = StubSession(row, [])
    target = row['skill_overall'] + 3
    changes, problems = [], []
    RC.ovr_changes(s, 1, TABLE, target, now_of(row), changes, problems, model)
    assert problems == []
    assert changes and all(k.startswith('ratings.') for k, _o, _n in changes)
    after = dict(row, **{k[len('ratings.'):]: n for k, _o, n in changes})
    assert R.stored_after(model, row, {f: after[f] for f in INPUTS}) == target


def test_same_target_twice_gives_the_same_changes():
    model, row = fixture()
    a, b = [], []
    RC.ovr_changes(StubSession(row, []), 1, TABLE, row['skill_overall'] + 2, now_of(row), a, [], model)
    RC.ovr_changes(StubSession(row, []), 1, TABLE, row['skill_overall'] + 2, now_of(row), b, [], model)
    assert a == b


def test_an_unchanged_ovr_changes_nothing():
    model, row = fixture()
    changes, problems = [], []
    RC.ovr_changes(StubSession(row, []), 1, TABLE, row['skill_overall'], now_of(row), changes, problems, model)
    assert changes == [] and problems == []


def test_out_of_range_and_unreachable_are_refused_with_the_nearest():
    model, row = fixture()
    problems = []
    RC.ovr_changes(StubSession(row, []), 1, TABLE, 120, now_of(row), [], problems, model)
    assert problems and problems[0]['key'] == 'ovr'
    # every rating held where it is: the target cannot be reached, so the card refuses with the nearest OVR
    pinned = {f: (row[f], row[f]) for f in INPUTS}
    res =R.reach_overall(model, dict(row), row['skill_overall'] + 10, limits=pinned, candidates=set(INPUTS))
    assert res['reached'] is False and res['ovr'] == row['skill_overall'] and res['ratings'] == {}


def test_typed_ratings_win_over_a_typed_ovr():
    """check() calls ovr_changes only when no rating changed: the ratings are the change, the OVR the preview says."""
    changes = [('ratings.c_speed', 60, 61)]
    assert RC.changes_rated(changes)
    assert not RC.changes_rated([('first', 'A', 'B')])
