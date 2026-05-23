"""Construcción de paquetes salientes Ramonia/OTClient (desde análisis .cam).

Usado por la vía C (inyección): el macro arma el payload; un hook en Wine/cliente
debe enviarlo por el socket del juego (XTEA ya aplicado por el cliente).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

C0_SUB_BATTLE_HOVER = 0x01
C0_SUB_BATTLE_TARGET = 0x02
C0_SUB_BATTLE_ADD = 0x03

OP_ATTACK = 0xA1
OP_EXTENDED_CLIENT = 0xC0


@dataclass(frozen=True)
class OutboundPacket:
    opcode: int
    payload: bytes

    def to_cam_line(self, ts: int = 0, direction: str = ">") -> str:
        return f"{direction} {ts} {self.payload.hex()}"

    @property
    def hex(self) -> str:
        return self.payload.hex()


def pack_battle_c0(*, sub: int, entity_id: int, flag: int | None = None) -> OutboundPacket:
    payload = bytes([OP_EXTENDED_CLIENT, sub]) + struct.pack("<I", entity_id & 0xFFFFFFFF)
    if flag is not None:
        payload += struct.pack("B", flag & 0xFF)
    return OutboundPacket(OP_EXTENDED_CLIENT, payload)


def pack_battle_target(entity_id: int, flag: int = 1) -> OutboundPacket:
    return pack_battle_c0(sub=C0_SUB_BATTLE_TARGET, entity_id=entity_id, flag=flag)


def pack_battle_hover(entity_id: int, flag: int = 1) -> OutboundPacket:
    return pack_battle_c0(sub=C0_SUB_BATTLE_HOVER, entity_id=entity_id, flag=flag)


def pack_attack_creature(creature_id: int, chase: int = 0) -> OutboundPacket:
    """0xA1 — ataque a criatura (id del mapa, NO id de battle list).

    Ejemplo capturado (atacando dwarf): a1 b4 e0 01 40
    """
    payload = bytes([OP_ATTACK]) + struct.pack("<I", creature_id & 0xFFFFFFFF)
    if chase:
        payload += struct.pack("B", chase & 0xFF)
    return OutboundPacket(OP_ATTACK, payload)


def parse_attack_from_cam_hex(hex_str: str) -> OutboundPacket | None:
    raw = bytes.fromhex(hex_str.replace(" ", ""))
    if not raw or raw[0] != OP_ATTACK:
        return None
    return OutboundPacket(OP_ATTACK, raw)


def parse_creature_id_from_move(payload: bytes) -> int | None:
    """Extrae id u32 de 0x6B/0x6C largo (13+ bytes) — camslice atacando-dwarf."""
    if not payload or payload[0] not in (0x6B, 0x6C) or len(payload) < 13:
        return None
    return int.from_bytes(payload[9:13], "little")


def parse_creature_id_from_appear(payload: bytes) -> int | None:
    """Id u32 en 0x6A largo — tras kind 0x61/0x62 y run de ceros (ej. Dwarf test1.cam)."""
    if not payload or payload[0] != 0x6A or len(payload) < 16:
        return None
    if payload[7] not in (0x61, 0x62):
        return None
    idx = 8
    while idx < len(payload) and payload[idx] == 0:
        idx += 1
    if idx + 4 > len(payload):
        return None
    creature_id = int.from_bytes(payload[idx : idx + 4], "little")
    return creature_id if creature_id else None


def attack_sequence(*, creature_id: int, battle_id: int | None = None) -> list[OutboundPacket]:
    """Secuencia observada: hover → target → attack (battle opcional)."""
    seq: list[OutboundPacket] = []
    if battle_id is not None:
        seq.extend([pack_battle_hover(battle_id), pack_battle_target(battle_id)])
    seq.append(pack_attack_creature(creature_id))
    return seq
