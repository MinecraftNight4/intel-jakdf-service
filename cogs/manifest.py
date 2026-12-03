# cogs/manifest.py
"""Manifiestos del repositorio de datos (``MinecraftNight4/jakdf-backup-data``).

    manifest/manifest_character.json   {"characters": [{char_name_full, char_name_base, char_name_pref, icon_data_file,
                                                         comb_damg_type[], comb_damg_elem[], entry_tier, entry_uuid}]}
    manifest/manifest_weapon.json      {"weapons": [{gear_name_full, gear_name_base, gear_name_type, icon_data_file,
                                                      entry_uuid, entry_type, entry_tier}]}
    manifest/manifest_unipart.json     [{part_name_full, part_name_base, part_name_pref, icon_data_file, entry_tier, entry_uuid}]
    asset/character|weapon|unipart/{entry_uuid}.png

Aqui se leen, se normalizan al formato interno que usa el bot (``full_name``/``prev_name``/``uuid``...) y se descargan
a ``sys_save/profile/`` (el bot guarda una copia local por si GitHub no responde).
"""
import json
import os
import time
from typing import Dict, List, Optional

import requests

RAW = "https://raw.githubusercontent.com/MinecraftNight4/jakdf-backup-data/refs/heads/main"
CDN = "https://cdn.jsdelivr.net/gh/MinecraftNight4/jakdf-backup-data@HEAD"
SAVE_DIR = "sys_save/profile"
KINDS = ("character", "weapon", "unipart")
MANIFEST_PATH = {k: f"manifest/manifest_{k}.json" for k in KINDS}
LOCAL_FILE = {k: os.path.join(SAVE_DIR, f"manifest_{k}.json") for k in KINDS}
REFRESH_SECONDS = 3600


def asset_url(kind: str, uuid: int, base: str = CDN) -> str:
    """Icono de un personaje (``character``), arma (``weapon``) o uniparte (``unipart``)."""
    return f"{base}/asset/{kind}/{int(uuid)}.png"


def _bracketed(text: str) -> str:
    text = (text or "").strip()
    return f"[{text.strip('[]')}]" if text else ""


def _tier_list(value) -> list:
    return [str(v) for v in value] if isinstance(value, list) else []


def normalize_character(entry) -> Optional[dict]:
    """Una entrada del manifiesto -> ``{full_name, prev_name, name, uuid, rarity, damage_type, element}`` (sin ``icon``).

    ``full_name`` = ``char_name_base`` (Kafka Hibino), ``prev_name`` = ``[char_name_pref]`` (``[The Man Who Became a Kaiju]``).
    """
    if not isinstance(entry, dict):
        return None
    uuid = entry.get("entry_uuid")
    if not isinstance(uuid, int) or isinstance(uuid, bool) or uuid < 1:
        return None
    full = str(entry.get("char_name_base") or "").strip()
    prev = _bracketed(str(entry.get("char_name_pref") or ""))
    if not full:
        return None
    return {
        "full_name": full, "prev_name": prev, "name": f"{prev} {full}".strip(), "uuid": uuid,
        "rarity": entry.get("entry_tier"),
        "damage_type": _tier_list(entry.get("comb_damg_type")),
        "element": _tier_list(entry.get("comb_damg_elem")),
    }


def entries_of(data, key: str) -> list:
    """La lista de un manifiesto: ``{"<key>": [...]}`` o directamente ``[...]``."""
    items = data.get(key) if isinstance(data, dict) else data
    return items if isinstance(items, list) else []


def normalize_gear(kind: str, entry) -> Optional[dict]:
    """Arma o uniparte -> ``{uuid, name, base, pref/type, tier, kind}``."""
    if not isinstance(entry, dict) or not isinstance(entry.get("entry_uuid"), int):
        return None
    if kind == "weapon":
        return {"kind": kind, "uuid": entry["entry_uuid"], "name": str(entry.get("gear_name_full") or ""),
                "base": str(entry.get("gear_name_base") or ""), "type": str(entry.get("gear_name_type") or ""),
                "tier": entry.get("entry_tier")}
    return {"kind": kind, "uuid": entry["entry_uuid"], "name": str(entry.get("part_name_full") or ""),
            "base": str(entry.get("part_name_base") or ""), "type": str(entry.get("part_name_pref") or ""),
            "tier": entry.get("entry_tier")}


def load_gear(kind: str, path: Optional[str] = None) -> Dict[int, dict]:
    """{uuid: dict} de armas (``weapon``) o uniparts (``unipart``) desde la copia local; {} si no existe."""
    try:
        with open(path or LOCAL_FILE[kind], encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    out = (normalize_gear(kind, e) for e in entries_of(data, "weapons" if kind == "weapon" else "parts"))
    return {g["uuid"]: g for g in out if g}


def download(kind: str, timeout: float = 10, dest: Optional[str] = None) -> bool:
    """Baja un manifiesto y lo guarda (atomico). True si el archivo local cambio. Bloquea: usar ``asyncio.to_thread``."""
    reply = requests.get(f"{RAW}/{MANIFEST_PATH[kind]}", timeout=timeout, headers={"Cache-Control": "no-cache"})
    reply.raise_for_status()
    text = reply.text
    json.loads(text)                               # que sea un JSON valido antes de pisar la copia buena
    path = dest or LOCAL_FILE[kind]
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            if fh.read() == text:
                return False
    except OSError:
        pass
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)
    return True


def sync(kinds=KINDS, timeout: float = 10) -> List[str]:
    """Descarga los manifiestos indicados; devuelve los que cambiaron. Un fallo de red se ignora (queda la copia local)."""
    changed = []
    for kind in kinds:
        try:
            if download(kind, timeout):
                changed.append(kind)
        except Exception:
            continue
    return changed
