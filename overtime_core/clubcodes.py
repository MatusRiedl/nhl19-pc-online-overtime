"""NHL club codes: a league writes the NHL's own (LAK, TBL, UTA...), the game reports NHL 19's (LA, TB, PHX...) and, for
Seattle, none at all (its team has no abbreviation in the game). `canon` makes the two comparable.

What games reported on the public server (2026-12-22): LA, TB, NJ, SJ, LAS, PHX beside the 25 that are the same in
both; no game ever reported a code for Seattle."""
from .calendar import SLOTS

SEATTLE = 'SEA'
SEATTLE_TEAM = 399          # exhibitionteams index in an online roster file (teams.SEATTLE_PLAY_NOW)
ALIASES = {'LA': 'LAK', 'TB': 'TBL', 'NJ': 'NJD', 'SJ': 'SJS', 'LAS': 'VGK', 'VEG': 'VGK', 'VGS': 'VGK', 'PHX': 'UTA',
           'ARI': 'UTA', 'UTAH': 'UTA', 'MON': 'MTL', 'WAS': 'WSH', 'NAS': 'NSH', 'CLB': 'CBJ', 'CAL': 'CGY'}
CLUBS = tuple(sorted(SLOTS))                    # the 32 NHL codes
TEAM_OF = dict(SLOTS, SEA=SEATTLE_TEAM)         # code -> exhibitionteams index in an online roster file
CODE_OF = {v: k for k, v in TEAM_OF.items()}


def canon(code):
    """The NHL's code for `code` (any case, the game's or an old one), or `code` itself in upper case when it is no NHL
    club (a farm team, a national team); None for no code."""
    text = str(code or '').strip().upper()
    return ALIASES.get(text, text) or None


def same(a, b):
    """`a` and `b` name one club."""
    a, b = canon(a), canon(b)
    return a is not None and a == b
