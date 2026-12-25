"""The last `flow` of each design, kept in memory so that another question can take it as its input
(`air_load.py`: {"from": "flow"}), with the exact shapes it was made of, so that a body changed since
is known. What a picture is drawn from is kept on disk instead (`field_keep.py`)."""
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
    """Never fails an analysis: what cannot be kept is only not there to be asked for."""
    try:
        got = _KEPT.setdefault(_design(), {})
        got[kind] = {"names": list(names), "keys": _keys(names), **data}
        _KEPT.move_to_end(_design())
        while len(_KEPT) > MAX_DESIGNS:
            _KEPT.popitem(last=False)
    except Exception:
        pass


def last(kind):
    """(the kept analysis or None, whether its bodies have changed since)."""
    got = _KEPT.get(_design(), {}).get(kind)
    return got, bool(got) and _keys(got["names"]) != got["keys"]
