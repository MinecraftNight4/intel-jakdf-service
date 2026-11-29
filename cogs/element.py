"""
Color de los prefijos de las unidades (``[Titulo]``), segun el PRIMER elemento (``element``) de la unidad en ``roster.json``; si no tiene, el primer ``damage_type``.

Los colores viven en ``sys_save/profile/prefix_colors.json`` (se crea con los valores de abajo si no existe y se
recarga solo cuando lo editas)::

    {"damage_colors": {"water": "#73716b", "lightning": "#cdb800", ...}}

Si una unidad no tiene elemento ni tipo de daño conocido, se usa el color por hash de siempre (``fallback``).
La Activity lee el mismo archivo: ``npm run sync`` lo copia a ``public/prefix_colors.json``.
"""
import json
import os
from typing import Dict, Iterable, Optional

COLORS_FILE = "sys_save/profile/prefix_colors.json"
ROSTER_FILE = "sys_save/profile/roster.json"

DEFAULT_COLORS: Dict[str, str] = {
    "water": "#73716b",
    "lightning": "#cdb800",
    "wind": "#42932c",
    "ice": "#29a4cd",
    "fire": "#a52131",
    "pierce": "#5d8299",
    "blunt": "#8c5921",
    "slash": "#73716b",
}


class _Cached:
    """Lee un JSON y lo vuelve a leer solo si cambio en disco."""

    def __init__(self, path: str):
        self.path, self._mtime, self.data = path, None, None

    def get(self):
        try:
            mtime = os.path.getmtime(self.path)
        except OSError:
            return self.data
        if mtime != self._mtime:
            try:
                with open(self.path, encoding="utf-8") as fh:
                    self.data = json.load(fh)
                self._mtime = mtime
            except Exception:
                pass                      # a medio editar: se conserva lo anterior
        return self.data


_colors_file = _Cached(COLORS_FILE)
_roster_file = _Cached(ROSTER_FILE)
_roster_index = {"stamp": None, "by_name": {}, "by_pair": {}}


def ensure_file(path: str = COLORS_FILE) -> None:
    """Crea el archivo editable con los colores por defecto si todavia no existe."""
    if os.path.exists(path):
        return
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"damage_colors": DEFAULT_COLORS}, fh, indent="\t")
        fh.write("\n")
    os.replace(tmp, path)


def damage_colors() -> Dict[str, str]:
    ensure_file()
    data = _colors_file.get()
    custom = data.get("damage_colors") if isinstance(data, dict) else None
    merged = dict(DEFAULT_COLORS)
    if isinstance(custom, dict):
        merged.update({str(k).strip().lower(): str(v).strip() for k, v in custom.items() if str(v).strip()})
    return merged


def color_for_types(types: Optional[Iterable[str]], fallback: str) -> str:
    """Color del PRIMER valor de la lista que tenga color; si ninguno, ``fallback``."""
    table = damage_colors()
    for kind in types or []:
        color = table.get(str(kind).strip().lower())
        if color:
            return color
    return fallback


def color_for_char(char: Optional[dict], fallback: str) -> str:
    """``char``: una entrada de roster.json Manda ``element``; si no tiene (o no hay color para él), ``damage_type``."""
    if not char:
        return fallback
    return color_for_types(list(char.get("element") or []) + list(char.get("damage_type") or []), fallback)


def _index():
    data = _roster_file.get()
    if _roster_index["stamp"] is not data:
        entries = data.get("characters") if isinstance(data, dict) else data
        by_name, by_pair = {}, {}
        for char in entries if isinstance(entries, list) else []:
            if not isinstance(char, dict):
                continue
            prefix = str(char.get("prev_name") or "").strip().lower()
            full = str(char.get("full_name") or "").strip().lower()
            by_pair.setdefault((prefix, full), char)
            if char.get("name"):
                by_name.setdefault(str(char["name"]).strip().lower(), char)
        _roster_index.update(stamp=data, by_name=by_name, by_pair=by_pair)
    return _roster_index


def find_char(prefix: str, name: str) -> Optional[dict]:
    """Busca en el roster la unidad ``[prefix] name`` (para textos que no traen el uuid, como el calendario)."""
    idx = _index()
    p, n = (prefix or "").strip().lower(), (name or "").strip().lower()
    return idx["by_pair"].get((p, n)) or idx["by_name"].get(f"{p} {n}".strip())


def color_for_text(prefix: str, name: str, fallback: str) -> str:
    return color_for_char(find_char(prefix, name), fallback)
