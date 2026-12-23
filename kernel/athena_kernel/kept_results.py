"""The last analysis of each kind, kept so it can be SHOWN (`visual.py`).

`simulate` answers in numbers; the fields behind them (a stress at every node, a
machine's path) were thrown away. The last of each kind is held in memory per
design, with the exact shapes it was made of, so a picture of it can never be
passed off as a picture of a design that has changed since."""
from collections import OrderedDict

from . import model, opcache

_KEPT: OrderedDict = OrderedDict()
MAX_DESIGNS = 4


def _design():
    return model.doc().Name


def _keys(names):
    """Each body's exact shape and place, by name. None for one that is gone."""
    return {n: (opcache.shape_key(model.shape_of(o)) if (o := model.find_body(n)) is not None
                else None) for n in names}


def keep(kind, names, **data):
    """Never fails an analysis: what cannot be kept is only not shown."""
    try:
        got = _KEPT.setdefault(_design(), {})
        got[kind] = {"names": list(names), "keys": _keys(names), **data}
        _KEPT.move_to_end(_design())
        while len(_KEPT) > MAX_DESIGNS:
            _KEPT.popitem(last=False)
    except Exception:
        pass


def add(kind, **data):
    """More about the analysis just kept."""
    got = _KEPT.get(_design(), {}).get(kind)
    if got is not None:
        got.update(data)


def last(kind):
    """(the kept analysis or None, whether its bodies have changed since)."""
    got = _KEPT.get(_design(), {}).get(kind)
    return got, bool(got) and _keys(got["names"]) != got["keys"]
