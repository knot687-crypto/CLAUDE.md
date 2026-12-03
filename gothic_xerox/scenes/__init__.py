"""Scene registry.  Scenes are imported lazily so a broken plate can't take
the whole show down.  Each module defines ``class Plate(Scene)``."""
from __future__ import annotations

import importlib
import sys
import traceback

# autoplay order
SCENES = [
    "titulus",     # title card
    "oculus",      # I    anatomical eye
    "manus",       # II   kindred hands
    "bunt",        # III  riot (russian)
    "bodo",        # IV   riot (japanese)
    "necropolis",  # V    point-cloud city, light in motion
    "memento",     # VI   skull
    "navis",       # VII  cathedral nave
    "rosa",        # VIII rose window
    "vigilia",     # IX   candles & smoke
    "corvus",      # X    ravens & moon
]

ALIASES = {
    "title": "titulus", "eye": "oculus", "eyeball": "oculus", "hands": "manus", "kindred": "manus",
    "riot-ru": "bunt", "riot_ru": "bunt", "russian": "bunt", "бунт": "bunt",
    "riot-jp": "bodo", "riot_jp": "bodo", "japanese": "bodo", "暴動": "bodo",
    "city": "necropolis", "skull": "memento", "nave": "navis", "cathedral": "navis",
    "rose": "rosa", "window": "rosa", "candles": "vigilia", "ravens": "corvus", "crows": "corvus",
    "test": "testcard",
}

_errors = {}


def resolve(name):
    n = name.strip().lower()
    return ALIASES.get(n, n)


def load_class(name):
    name = resolve(name)
    mod = importlib.import_module("%s.%s" % (__name__, name))
    return mod.Plate


def available(include_dev=False):
    """Scene names whose modules import cleanly (in autoplay order)."""
    names = list(SCENES) + (["testcard"] if include_dev else [])
    ok = []
    for n in names:
        try:
            load_class(n)
            ok.append(n)
        except ModuleNotFoundError as e:
            if e.name != "%s.%s" % (__name__, n):  # a real missing dependency
                _errors[n] = traceback.format_exc()
        except Exception:
            _errors[n] = traceback.format_exc()
    return ok


def errors():
    return dict(_errors)


def report_errors(stream=sys.stderr):
    for n, tb in _errors.items():
        stream.write("[gothic-xerox] scene %r failed to load:\n%s\n" % (n, tb))
