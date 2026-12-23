"""Archives for a fake NHL 19 folder: a header alone, which is what the start check reads (gamesetup.archives_problem)."""
import struct

from overtime_roster.app import gamesetup

HEADER = (b'EB' + struct.pack('>H', 3)).ljust(0x18, b'\0') + struct.pack('>Q', 0x30) + b'\0' * 0x10   # 0x18: the size


def write(game, base=True, update=True):
    """The base game's archives and / or the 1.60 update's (with its own boot.big) in `game`/databigs, beside what is there."""
    big = game / 'databigs'
    big.mkdir(exist_ok=True)
    for name in (gamesetup.BASE_ARCHIVES if base else ('boot.big',)) + (gamesetup.UPDATE_ARCHIVES if update else ()):
        if not (big / name).exists():
            (big / name).write_bytes(HEADER)


def only_the_update(game):
    """Take the base game's archives out again."""
    for name in gamesetup.BASE_ARCHIVES:
        if name != 'boot.big':
            (game / 'databigs' / name).unlink()
