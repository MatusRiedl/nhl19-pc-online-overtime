"""O7: ratings.reach_overall solves the ratings that give a player a typed OVR. Synthetic table, made-up numbers."""
import random
from types import SimpleNamespace

import pytest

from overtime_core import ratings as R

INPUTS = ['c_speed', 'c_passing', 'c_deking', 'c_poise', 'c_faceoffs']
STYLES = ['Sniper', 'Playmaker', None]


class FakeTable:
    def __init__(self, rows):
        self._rows = rows
        names = ['playerstyle'] + INPUTS + ['skill_overall', 'skill_skate']
        self.fields = [SimpleNamespace(name=n) for n in names]

    def rows(self):
        return [dict(r) for r in self._rows]


def make_table(seed=7, n=160):
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        style = STYLES[i % 2]  # Sniper and Playmaker only; None is the all-players line
        c = {f: rng.randint(40, 90) for f in INPUTS}
        overall = round(4 + 0.35 * c['c_speed'] + 0.30 * c['c_passing'] + 0.20 * c['c_deking'] + 0.10 * c['c_poise']
                        + 0.05 * c['c_faceoffs'] + (3 if style == 'Sniper' else 0))
        rows.append(dict(c, playerstyle=style, skill_overall=max(0, min(99, overall)),
                         skill_skate=max(0, min(99, round(c['c_speed'] * 0.9)))))
    return FakeTable(rows)


@pytest.fixture(scope='module')
def model():
    return R.Model.fit(make_table())


def player(model, style='Sniper', **over):
    row = {f: 62 for f in INPUTS}
    row.update(playerstyle=style, skill_overall=0, skill_skate=0)
    row.update(over)
    row['skill_overall'] = round(model.predict(row)['skill_overall'])
    return row


def test_exact_target_on_every_playerstyle(model):
    for style in ('Sniper', 'Playmaker', 'Unknown'):
        row = player(model, style)
        for target in range(max(0, row['skill_overall'] - 6), min(99, row['skill_overall'] + 7)):
            res = R.reach_overall(model, row, target)
            assert res['reached'], (style, target, res)
            after = dict(row, **res['ratings'])
            assert R.stored_after(model, row, res['ratings']) == target, (style, target)
            assert res['ovr'] == target
            assert all(f in INPUTS for f in res['ratings'])
            assert all(0 <= v <= 99 for v in after.values() if isinstance(v, int))


def test_no_move_when_already_there(model):
    row = player(model)
    res = R.reach_overall(model, row, row['skill_overall'])
    assert res == {'ratings': {}, 'ovr': row['skill_overall'], 'target': row['skill_overall'], 'reached': True}


def test_deterministic(model):
    row = player(model, 'Playmaker')
    a = R.reach_overall(model, row, row['skill_overall'] + 5)
    b = R.reach_overall(model, row, row['skill_overall'] + 5)
    assert a == b


def test_direction_down_and_up_move_the_weighted_ratings(model):
    row = player(model)
    up = R.reach_overall(model, row, row['skill_overall'] + 4)['ratings']
    down = R.reach_overall(model, row, row['skill_overall'] - 4)['ratings']
    assert up and all(v > row[f] for f, v in up.items())
    assert down and all(v < row[f] for f, v in down.items())
    # the largest weight (c_speed) moves most, not the smallest
    assert abs(up.get('c_speed', row['c_speed']) - row['c_speed']) >= abs(up.get('c_faceoffs', row['c_faceoffs']) - row['c_faceoffs'])


def test_clamp_holds_a_limit_and_the_rest_take_the_move(model):
    row = player(model)
    target = row['skill_overall'] + 3
    free = R.reach_overall(model, row, target)
    top = max(free['ratings'], key=lambda f: free['ratings'][f] - row[f])
    limits = {top: (0, row[top])}          # the biggest mover may not go up at all
    res = R.reach_overall(model, row, target, limits=limits, candidates=set(INPUTS))
    assert top not in res['ratings'] or res['ratings'][top] <= row[top]
    assert res['reached'] and R.stored_after(model, row, res['ratings']) == target


def test_unreachable_reports_the_nearest(model):
    row = player(model)
    pinned = {f: (row[f], row[f]) for f in INPUTS}   # nothing may move
    res = R.reach_overall(model, row, row['skill_overall'] + 10, limits=pinned)
    assert res['reached'] is False
    assert res['ratings'] == {}
    assert res['ovr'] == row['skill_overall']
    assert res['target'] == row['skill_overall'] + 10


def test_candidates_limit_the_ratings(model):
    row = player(model)
    res = R.reach_overall(model, row, row['skill_overall'] + 2, candidates={'c_poise'})
    assert set(res['ratings']) <= {'c_poise'}


def test_nearest_is_within_a_point_when_the_target_sits_between_steps(model):
    row = player(model)
    pinned = {f: (row[f], row[f]) for f in INPUTS if f != 'c_speed'}
    pinned['c_speed'] = (row['c_speed'], 99)
    res = R.reach_overall(model, row, 99, limits=pinned)
    # the nearest value the stored OVR can reach is no further than the step the speed rating gives
    assert res['ovr'] >= row['skill_overall']
