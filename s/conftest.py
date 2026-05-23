"""Fixtures y helpers compartidos para tests del macro."""

from __future__ import annotations

import struct


def make_stats_payload(
    *,
    hp: int = 150,
    hp_max: int = 150,
    capacity: int = 400,
    experience: int = 12_345,
    level: int = 10,
    level_percent: int = 50,
    mana: int = 80,
    mana_max: int = 100,
    magic_level: int = 21,
) -> bytes:
    payload = bytearray(29)
    payload[0] = 0xA0
    payload[1:3] = hp.to_bytes(2, "little")
    payload[3:5] = hp_max.to_bytes(2, "little")
    payload[5:7] = capacity.to_bytes(2, "little")
    struct.pack_into("<I", payload, 7, experience)
    payload[11:13] = level.to_bytes(2, "little")
    payload[13] = level_percent
    payload[14:16] = mana.to_bytes(2, "little")
    payload[16:18] = mana_max.to_bytes(2, "little")
    payload[18] = magic_level
    return bytes(payload)


def cam_line(direction: str, payload: bytes, ts: str = "0") -> str:
    arrow = "<" if direction == "in" else ">"
    return f"{arrow} {ts} {payload.hex()}"


def use_item_payload(
    *,
    to_x: int = 1234,
    to_y: int = 1279,
    item_sig: bytes = b"\x05\x01\x01\x00",
    to_z: int = 7,
) -> bytes:
    """Paquete 0x45 documentado en CAM_PROTOCOLO_UHR.md."""
    payload = bytearray(18)
    payload[0] = 0x45
    payload[1] = 0x04
    payload[9:11] = to_x.to_bytes(2, "little")
    payload[11:13] = to_y.to_bytes(2, "little")
    payload[13:17] = item_sig
    payload[17] = to_z
    return bytes(payload)
