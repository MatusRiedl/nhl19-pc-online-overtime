"""The online roster file's tables a league roster works on (1.06.1), without the game's schema: four-letter tag ->
(table name, {field tag: (name, low value)}). Made by tools/online_schema.py; do not edit by hand.

Only the fields the trade code, the ratings and the NHL calendar use, as rosters.META_ORDER is only the table tags:
layout facts, not the schema (the app reads that from the user's own game). tests/test_onlineschema.py holds it to
the game."""
from .schema import FieldMeta, Schema, TableMeta

TABLES = {
    'eGlu': ('exhibitionrostertable', {
        'toWX': ('key', 0), 'hSZj': ('rosterstatus', 0), 'mxmt': ('pk4_2c', 0), 'mCcl': ('captain', 0),
        'ueNR': ('ot_1lw', 0), 'uQSV': ('pk3_2rd', 0), 'vOBv': ('s3', 0), 'vynO': ('pp2rd', 0), 'wQvg': ('ot_2lw', 0),
        'wGQk': ('pk3_1rd', 0), 'xCxX': ('ot_3lw', 0), 'xQxj': ('pp1rd', 0), 'ycNs': ('x1', 0), 'zWBX': ('pp4_1ld', 0),
        'BNoy': ('pp4_2c', 0), 'BIja': ('pp4_2ld', 0), 'BHsO': ('pp1c', 0), 'NgRa': ('pk4_1c', 0),
        'QgFs': ('playerstyle', 0), 'WkPp': ('pp4_1c', 0), 'WOnB': ('pp2c', 0), 'bASb': ('l1rd', 0),
        'ccmJ': ('l3rd', 0), 'dOQO': ('l2rd', 0), 'qRHQ': ('ot_1rd', 0), 'rGnk': ('ot_1c', 0), 'rxlP': ('pp2lw', 0),
        'sfdh': ('ot_2rd', 0), 'tfXi': ('pp1lw', 0), 'ttbW': ('ot_3rd', 0), 'tbJa': ('three_s1', 0), 'yzmI': ('g2', 0),
        'UVxp': ('s2', 0), 'VUOp': ('l4lw', 0), 'WLFw': ('three_w', 0), 'XvAa': ('l1lw', 0), 'YTkI': ('l3lw', 0),
        'ZhGP': ('l2lw', 0), 'bxyH': ('three_g1', 0), 'gnQz': ('ot_2c', 0), 'injb': ('pk4_1ld', 0),
        'kZZW': ('pk4_2ld', 0), 'noYZ': ('ot3_1rd', 0), 'oUAf': ('ot3_3rd', 0), 'pwhK': ('ot_3c', 0),
        'pCiU': ('ot3_2rd', 0), 'wVhZ': ('three_c', 0), 'zlku': ('x2', 0), 'zGGB': ('ot3_2c', 0), 'JykA': ('s4', 0),
        'OcAz': ('ot_1ld', 0), 'PkyM': ('pp2rw', 0), 'PKOo': ('pk3_2c', 0), 'QSii': ('ot_2ld', 0),
        'RqIt': ('pp1rw', 0), 'REIF': ('ot_3ld', 0), 'WBrM': ('ot3_3c', 0), 'XSWT': ('playerindex', 0),
        'bkMF': ('pp4_1lw', 0), 'dauA': ('pp4_2lw', 0), 'fBHq': ('ot3_1ld', 0), 'ghLw': ('ot3_3ld', 0),
        'hrBv': ('ot3_2ld', 0), 'iaAA': ('pk4_1rd', 0), 'kkGF': ('pk4_2rd', 0), 'onlm': ('ot3_1c', 0),
        'sVRt': ('jersey', 0), 'vifp': ('l1rw', 0), 'wGbT': ('l3rw', 0), 'xsdA': ('l2rw', 0), 'Bhxm': ('l4rw', 0),
        'CRxl': ('l4c', 0), 'EDNb': ('pk3_1c', 0), 'KFtG': ('pk3_2ld', 0), 'LLYN': ('pp2ld', 0),
        'MTrr': ('pk3_1ld', 0), 'NFKs': ('pp1ld', 0), 'PKtc': ('l1c', 0), 'XLGE': ('pp4_1rd', 0),
        'ZVcB': ('pp4_2rd', 0), 'dXSB': ('team', 0), 'fGPW': ('g1', 0), 'oigE': ('three_s2', 0),
        'qxQe': ('three_d', 0), 'rNpo': ('l1ld', 0), 'spxS': ('l3ld', 0), 'tDvB': ('l2ld', 0), 'EfuP': ('l2c', 0),
        'GobF': ('three_g2', 0), 'KVWB': ('pk4_1lw', 0), 'MLME': ('pk4_2lw', 0), 'NELC': ('l3c', 0), 'RMUX': ('s1', 0),
        'SxAu': ('s5', 0),
    }),
    'ZBac': ('exhibitionplayers', {
        'vfEq': ('index', 0), 'ykFq': ('playerid', 0), 'RREB': ('table', 0),
    }),
    'VoEQ': ('exhibitionfreeagents', {
        'XSWT': ('playerindex', 0),
    }),
    'kOtt': ('exhibitionteams', {
        'vfEq': ('index', 0), 'cXHn': ('nickname', 0), 'xMjj': ('league', 0), 'AUsv': ('teamname', 0),
    }),
    'ubPc': ('exhibitionplayerbiotable', {
        'wBIz': ('game_id', 0), 'HdeP': ('firstname', 0), 'tmHg': ('contractismultiyear', 0),
        'GRkp': ('handedness', 0), 'dbBW': ('proteam', -1), 'GowQ': ('contractstatus', -1),
        'KlrI': ('extensionlength', 0), 'Kswi': ('day', 0), 'LoVD': ('contractis2way', 0), 'QbMR': ('lastname', 0),
        'qFnd': ('year', 0), 'sVRt': ('jersey', 0), 'JKLp': ('month', 0), 'dXSB': ('team', -1),
        'kKhd': ('contractdollars', 0), 'vjla': ('position', 0), 'vRzI': ('extensiondollars', 0),
        'IhDG': ('contractlength', 0), 'Jodx': ('extensionis2way', 0),
    }),
    'dSvy': ('exhibitionskaterai', {
        'wBIz': ('game_id', 0), 'ejvH': ('c_wristshotpower', 0), 'rEzf': ('skill_defense', 0),
        'yBUg': ('c_fightingskill', 0), 'HJqY': ('c_fighting', 0), 'QgFs': ('playerstyle', 0),
        'Ttmh': ('skill_physical', 0), 'VwrK': ('c_faceoffs', 0), 'Wcju': ('c_handeye', 0),
        'XqhS': ('c_discipline', 0), 'dLlV': ('c_offawareness', 0), 'tEok': ('c_potential', 0),
        'XOqY': ('c_balance', 0), 'hzGi': ('skill_skate', 0), 'ytUT': ('c_stickchecking', 0),
        'BUes': ('c_durability', 0), 'DjIk': ('c_endurance', 0), 'Fxkc': ('c_acceleration', 0),
        'JvCD': ('c_slapshotpower', 0), 'LxLt': ('c_backskating', 0), 'Okso': ('c_aggression', 0),
        'ZaRf': ('c_poise', 0), 'eWUF': ('c_overall', 0), 'hFLF': ('skill_overall', 0), 'qYyp': ('c_agility', 0),
        'rYOP': ('c_strength', 0), 'yqvu': ('skill_shoot', 0), 'zXqY': ('c_puckcontrol', 0), 'AdEb': ('c_speed', 0),
        'BBQK': ('c_slapaccuracy', 0), 'NvCi': ('c_deking', 0), 'SrRz': ('c_shotblocking', 0),
        'VREL': ('skill_sense', 0), 'dURo': ('c_passing', 0), 'pvTO': ('c_defawareness', 0), 'sWRi': ('skill_puck', 0),
        'wsio': ('c_bodychecking', 0), 'EebO': ('c_wristaccuracy', 0),
    }),
    'mHuy': ('exhibitiongoalieai', {
        'wBIz': ('game_id', 0), 'lIcv': ('c_ssh', 0), 'mhsm': ('c_ssl', 0), 'qrTD': ('c_gsh', 0), 'xuje': ('c_gsl', 0),
        'HJqY': ('c_fighting', 0), 'IkVU': ('c_paddledown', 0), 'NSSF': ('skill_control', 0),
        'QgFs': ('playerstyle', 0), 'QvzK': ('c_consistency', 0), 'tEok': ('c_potential', 0),
        'xNML': ('c_puckplayfrequency', 0), 'RNMn': ('c_5hole', 0), 'Bgdf': ('c_positioning', 0),
        'BUes': ('c_durability', 0), 'DjIk': ('c_endurance', 0), 'HKiS': ('c_reboundcontrol', 0),
        'Okso': ('c_aggression', 0), 'PhqU': ('c_pokecheck', 0), 'ZaRf': ('c_poise', 0),
        'dhJI': ('skill_athletics', 0), 'eWUF': ('c_overall', 0), 'hFLF': ('skill_overall', 0),
        'jxLo': ('c_shotrecover', 0), 'qYyp': ('c_agility', 0), 'quhN': ('c_breakaway', 0),
        'vkBe': ('skill_reflex', 0), 'AdEb': ('c_speed', 0), 'HXim': ('c_vision', 0), 'dURo': ('c_passing', 0),
    }),
    'AafV': ('nhl32schedule', {
        'vfEq': ('index', 0), 'Yhkq': ('home', 0), 'Kswi': ('day', 0), 'vMOr': ('away', 0), 'JKLp': ('month', 0),
        'KWpX': ('round', 0),
    }),
}


def schema():
    """A Schema with these tables and fields only; every other field keeps its tag as its name."""
    return Schema('online roster', 0, {
        tag: TableMeta(name, tag, ('rosterupdate',), {
            f: FieldMeta(n, f, False, 0, low, 0, False) for f, (n, low) in fields.items()})
        for tag, (name, fields) in TABLES.items()})
