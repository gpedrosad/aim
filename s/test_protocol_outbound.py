"""Tests para protocol_outbound (bytes del camslice atacando-dwarf)."""

from __future__ import annotations

import unittest

from protocol_outbound import (
    attack_sequence,
    pack_attack_creature,
    pack_battle_target,
    parse_creature_id_from_move,
)


class ProtocolOutboundTests(unittest.TestCase):
    def test_battle_target_matches_camslice(self) -> None:
        pkt = pack_battle_target(0x1FC42225, flag=1)
        self.assertEqual(pkt.hex, "c0022522c41f01")

    def test_attack_matches_camslice(self) -> None:
        pkt = pack_attack_creature(0x4001E0B4)
        self.assertEqual(pkt.hex, "a1b4e00140")

    def test_creature_id_from_6b(self) -> None:
        payload = bytes.fromhex("6bbd04010508016300b4e0014001")
        self.assertEqual(parse_creature_id_from_move(payload), 0x4001E0B4)

    def test_creature_id_from_6a_appear(self) -> None:
        from protocol_outbound import parse_creature_id_from_appear

        payload = bytes.fromhex(
            "6ab80404050801610000000000a83202400500447761726664014500000000000000000000aa0000000001"
        )
        self.assertEqual(parse_creature_id_from_appear(payload), 0x400232A8)

    def test_attack_sequence_length(self) -> None:
        seq = attack_sequence(creature_id=0x4001E0B4, battle_id=0x1FC42225)
        self.assertEqual(len(seq), 3)

    def test_attack_sequence_without_battle(self) -> None:
        seq = attack_sequence(creature_id=0x4001E0B4)
        self.assertEqual(len(seq), 1)
        self.assertEqual(seq[0].hex, "a1b4e00140")


if __name__ == "__main__":
    unittest.main()
