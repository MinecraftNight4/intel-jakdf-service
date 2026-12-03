# cogs/profile/codec.py
"""Un perfil ({uuid: dupes}) como UN solo texto corto: lo que se guarda en la base de datos.

Formato actual (version 2, base64url sin relleno), pensado para UUID grandes (8 digitos):
    byte 0     version (2)
    resto      por cada personaje, ordenados por uuid, un entero LEB128 (7 bits por byte, el bit alto = sigue):
               ``(uuid - uuid_anterior) * 8 + dupes``   (el primer ``uuid_anterior`` es 0; dupes = 0..6)
Un perfil vacio es el texto vacio ``""``.

Los perfiles en el formato antiguo (version 1) se pasan con ``migrate_profiles.py``; aqui ya no se leen.

Version equivalente en JS (Activity): ``shared/profileCodec.js``.
"""
import base64
from typing import Dict

VERSION = 2
MAX_DUPES = 6                       # 0..6 dupes (cabe en 3 bits)
MAX_UUID = 2 ** 31 - 1
MAX_ENTRIES = 2000                  # tope razonable: evita textos enormes


def pack(owned: Dict[int, int]) -> str:
    if not owned:
        return ""
    out = bytearray([VERSION])
    last = 0
    for uuid in sorted(owned):
        if not isinstance(uuid, int) or uuid < 1 or uuid > MAX_UUID:
            raise ValueError(f"uuid invalido: {uuid}")
        value = (uuid - last) * 8 + max(0, min(MAX_DUPES, int(owned[uuid])))
        last = uuid
        while value >= 0x80:
            out.append((value & 0x7F) | 0x80)
            value >>= 7
        out.append(value)
    return base64.urlsafe_b64encode(bytes(out)).decode("ascii").rstrip("=")


def unpack(text: str) -> Dict[int, int]:
    if not text:
        return {}
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except Exception as err:
        raise ValueError("perfil ilegible") from err
    if not raw:
        raise ValueError("version de perfil desconocida")
    if raw[0] != VERSION:
        raise ValueError("version de perfil desconocida")
    owned: Dict[int, int] = {}
    uuid = value = shift = 0
    for byte in raw[1:]:
        value |= (byte & 0x7F) << shift
        if byte & 0x80:
            shift += 7
            if shift > 42:
                raise ValueError("perfil ilegible")
            continue
        uuid += value >> 3
        if value < 8 or uuid > MAX_UUID or len(owned) >= MAX_ENTRIES:
            raise ValueError("perfil ilegible")
        owned[uuid] = min(MAX_DUPES, value & 7)
        value = shift = 0
    if shift:
        raise ValueError("perfil ilegible")
    return owned
