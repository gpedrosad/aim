"""Seguimiento de jugadores/criaturas visibles desde paquetes .cam (0x6A, 0x6C, 0xC0)."""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field

from cam_debug import log_cam_pos, log_cam_player
from protocol_outbound import parse_creature_id_from_move, parse_creature_id_from_appear

OP_CREATURE_ADD = 0x6A
OP_CREATURE_TURN = 0x6B
OP_CREATURE_MOVE = 0x6C
OP_SELF_MOVE = 0x6D
OP_EXTENDED_CLIENT = 0xC0

PLAYER_KIND_BYTE = 0x61
CREATURE_KIND_BYTE = 0x62
LONG_FORM_ZERO_PREFIX = b"\x00\x00\x00\x00"
LONG_FORM_PLAYER_SUBTYPE = 0x10
LONG_FORM_NAMED_MOB_SUBTYPE = 0x40
MAX_STACK = 10
_SPELL_NAME_PREFIXES = (
    "adori ",
    "exori",
    "exevo",
    "utani",
    "utamo",
    "utevo",
    "exana",
    "exura",
    "exiva",
    "exeta",
    "utori",
    "utito",
    "exani",
)
VIEWPORT_PRUNE_TILES = 24
ON_SCREEN_MAX_AGE_SEC = 90.0
LIVE_PLAYERS_MAX_AGE_SEC = 90.0
PLAYERS_NEARBY_MAX_AGE_SEC = 180.0
MAX_COORD = 65535
SELF_MOVE_PACKET_LEN = 14


def _looks_like_coord(value: int) -> bool:
    return 0 < value <= MAX_COORD


def _looks_like_z(value: int) -> bool:
    return 0 <= value <= 15


def _looks_like_stack(value: int) -> bool:
    return 0 <= value <= MAX_STACK


def should_track_named(creature: MapCreature) -> bool:
    """Incluir en la ventana todo nombre legible; excluir solo basura obvia."""
    name = creature.name.strip()
    if not name or name.startswith("criatura#"):
        return False
    if _looks_like_spell_name(name):
        return False
    return len(name) >= 3 and any(char.isalpha() for char in name)


def entity_kind_note(creature: MapCreature) -> str:
    if creature.is_player:
        return "player"
    return "criatura"


def _looks_like_spell_name(name: str) -> bool:
    lower = name.casefold().strip()
    return any(lower.startswith(prefix) for prefix in _SPELL_NAME_PREFIXES)


def _has_long_form_prefix(payload: bytes) -> bool:
    return (
        len(payload) >= 12
        and payload[7] == PLAYER_KIND_BYTE
        and payload[8:12] == LONG_FORM_ZERO_PREFIX
    )


def _read_self_move_at(payload: bytes, offset: int) -> tuple[int, int, int] | None:
    """Posicion destino del 0x6D: en paquetes de 14 B la nueva pos va en offset+7."""
    if len(payload) - offset < 6 or payload[offset] != OP_SELF_MOVE:
        return None
    remaining = len(payload) - offset
    if remaining >= 12:
        pos_off = offset + 7
        x = int.from_bytes(payload[pos_off : pos_off + 2], "little")
        y = int.from_bytes(payload[pos_off + 2 : pos_off + 4], "little")
        z = payload[pos_off + 4]
    else:
        x = int.from_bytes(payload[offset + 1 : offset + 3], "little")
        y = int.from_bytes(payload[offset + 3 : offset + 5], "little")
        z = payload[offset + 5]
    if not (_looks_like_coord(x) and _looks_like_coord(y) and _looks_like_z(z)):
        return None
    return x, y, z


def _self_move_stride(payload: bytes, offset: int) -> int:
    remaining = len(payload) - offset
    if remaining >= SELF_MOVE_PACKET_LEN:
        return SELF_MOVE_PACKET_LEN
    if remaining >= 6:
        return 6
    return 0


def _plausible_self_step(
    previous: tuple[int, int, int],
    new: tuple[int, int, int],
) -> bool:
    px, py, pz = previous
    x, y, z = new
    if (x, y, z) == (px, py, pz):
        return False
    dist = abs(x - px) + abs(y - py)
    dz = abs(z - pz)
    if dz == 0 and dist <= 2:
        return True
    if dz == 1 and dist <= 1:
        return True
    return False


def _select_self_moves(
    moves: list[tuple[int, int, int]],
    *,
    previous: tuple[int, int, int] | None,
    stale_s: float | None = None,
) -> tuple[int, int, int] | None:
    if not moves:
        return None
    if previous is None:
        return moves[-1]
    for move in reversed(moves):
        if _plausible_self_step(previous, move):
            return move
    if stale_s is not None and stale_s >= 45.0:
        return moves[-1]
    return None


def resolve_self_pos_from_moves(
    moves: list[tuple[int, int, int]],
) -> tuple[int, int, int] | None:
    """Resuelve posicion propia desde historial de 0x6D."""
    if not moves:
        return None
    for i in range(len(moves) - 1, 0, -1):
        if _plausible_self_step(moves[i - 1], moves[i]):
            return moves[i]
    tail = moves[-40:]
    if tail:
        mode_z = Counter(m[2] for m in tail).most_common(1)[0][0]
        for move in reversed(moves):
            if move[2] == mode_z:
                return move
    return moves[-1]


def parse_self_moves_from_payload(payload: bytes) -> list[tuple[int, int, int]]:
    """Extrae la posicion destino del primer 0x6D (solo movimiento propio)."""
    if not payload or payload[0] != OP_SELF_MOVE:
        return []
    move = _read_self_move_at(payload, 0)
    return [move] if move is not None else []


C0_SUB_BATTLE_HOVER = 0x01
C0_SUB_BATTLE_TARGET = 0x02
C0_SUB_BATTLE_ADD = 0x03
C0_SUB_HOTKEY_PRE = 0x06
C0_SUB_HOTKEY_POST = 0x07


@dataclass
class MapCreature:
    name: str
    x: int
    y: int
    z: int
    stack: int
    is_player: bool
    creature_id: int | None = None
    last_seen: float = 0.0

    def key(self) -> str:
        return self.name.casefold()

    def pos_label(self) -> str:
        return f"({self.x},{self.y},z{self.z})"

    def summary(self) -> str:
        return f"{self.name} @ {self.pos_label()}"


@dataclass
class CreatureChange:
    creature: MapCreature
    is_new: bool


@dataclass
class VisibleCreatureTracker:
    """Estado de entidades vistas en el mapa / battle list."""

    by_name: dict[str, MapCreature] = field(default_factory=dict)
    by_id: dict[int, MapCreature] = field(default_factory=dict)
    battle_ids: set[int] = field(default_factory=set)
    battle_target_id: int | None = None
    self_pos: tuple[int, int, int] | None = None
    self_pos_at: float = 0.0
    c0_battle_add_seen: int = 0

    def clear(self) -> None:
        self.by_name.clear()
        self.by_id.clear()
        self.battle_ids.clear()
        self.battle_target_id = None
        self.self_pos = None
        self.self_pos_at = 0.0
        self.c0_battle_add_seen = 0

    def set_self_pos(self, x: int, y: int, z: int | None = None, *, seen_at: float | None = None) -> None:
        if z is None and self.self_pos is not None:
            z = self.self_pos[2]
        self.self_pos = (x, y, z if z is not None else 0)
        self.self_pos_at = seen_at if seen_at is not None else time.time()

    def apply_self_moves_from_payload(self, payload: bytes, *, seen_at: float | None = None) -> bool:
        if not payload or payload[0] != OP_SELF_MOVE:
            return False
        moves = parse_self_moves_from_payload(payload)
        if not moves:
            return False
        x, y, z = moves[-1]
        now = seen_at if seen_at is not None else time.time()
        if self.self_pos is not None:
            px, py, pz = self.self_pos
            dist = abs(x - px) + abs(y - py)
            dz = abs(z - pz)
            if dist == 0 and dz > 1:
                log_cam_pos(f"skip ({x},{y},z{z}) same_tile z_jump from z{pz}")
                return False
            if dist > 2 and not _plausible_self_step(self.self_pos, (x, y, z)):
                log_cam_pos(f"skip ({x},{y},z{z}) far_jump dist={dist} from ({px},{py},z{pz})")
                return False
            if dz > 1 and dist > 1:
                log_cam_pos(f"skip ({x},{y},z{z}) floor_jump dz={dz} dist={dist}")
                return False
        prev = self.self_pos
        self.set_self_pos(x, y, z, seen_at=now)
        if prev != self.self_pos:
            log_cam_pos(f"ok ({x},{y},z{z}) prev={prev} hex={payload[:16].hex()}")
        return True

    def format_self_pos_line(self, *, now: float | None = None) -> str:
        if self.self_pos is None:
            return "Posición: — (esperando movimiento 0x6D)"
        now = now if now is not None else time.time()
        sx, sy, sz = self.self_pos
        age = max(0.0, now - self.self_pos_at) if self.self_pos_at else 0.0
        if age < 2.0:
            age_note = " · en vivo"
        else:
            age_note = f" · hace {age:.0f}s"
        return f"Posición: {sx},{sy},z{sz}{age_note}"

    def format_self_pos_section(
        self,
        *,
        now: float | None = None,
        cam_live: bool | None = None,
        cam_stale_seconds: float = 0.0,
    ) -> list[str]:
        """Bloque destacado para ventana Jugadores (posición propia vía 0x6D).

        Consumido por format_players_live(); la ventana se refresca cada PLAYERS_LIVE_INTERVAL
        (macro_native.py). Ver docs/CAM_PROTOCOLO_JUGADORES.md § "Actualización en vivo".
        """
        now = now if now is not None else time.time()
        lines = [
            "=== Tu personaje ===",
            "Fuente: opcode 0x6D (movimiento entrante en .cam)",
        ]
        if self.self_pos is None:
            lines.append("Coordenadas: —")
            lines.append("Estado: sin posición — caminá un tile o activá CAM en vivo")
            return lines

        sx, sy, sz = self.self_pos
        age = max(0.0, now - self.self_pos_at) if self.self_pos_at else 999.0
        lines.append(f"Coordenadas: {sx}, {sy}, z{sz}")

        if cam_live is False or cam_stale_seconds >= 8.0:
            lines.append(
                f"Estado: CAM sin tráfico nuevo ({int(cam_stale_seconds)}s) — "
                "posición puede no coincidir con el juego"
            )
        elif age < 2.0 and (cam_live is True or cam_live is None):
            lines.append(f"Estado: en vivo · actualizado hace {age:.0f}s")
        elif age < 12.0:
            lines.append(f"Estado: reciente · hace {age:.0f}s")
        else:
            lines.append(f"Estado: desactualizada · hace {age:.0f}s — movel un tile")

        lines.append(f"Lectura compacta: {self.format_self_pos_line(now=now)}")
        return lines

    def prune_stale(self, *, now: float | None = None, max_age: float = ON_SCREEN_MAX_AGE_SEC) -> int:
        now = now if now is not None else time.time()
        cutoff = now - max_age
        stale = [key for key, creature in self.by_name.items() if creature.last_seen < cutoff]
        for key in stale:
            del self.by_name[key]
        return len(stale)

    def merge_players_snapshot(
        self,
        players: dict[str, MapCreature],
        *,
        seen_at: float | None = None,
    ) -> int:
        """Actualiza/añade entidades desde replay del .cam sin pisar posiciones más frescas."""
        now = seen_at if seen_at is not None else time.time()
        updated = 0
        for key, incoming in players.items():
            incoming_seen = incoming.last_seen if incoming.last_seen > 0 else now
            existing = self.by_name.get(key)
            if existing is None:
                incoming.last_seen = incoming_seen
                self.by_name[key] = incoming
                updated += 1
                continue
            if existing.last_seen > incoming_seen:
                continue
            incoming.last_seen = incoming_seen
            self.by_name[key] = incoming
            updated += 1
        return updated

    def replace_players_snapshot(
        self,
        players: dict[str, MapCreature],
        *,
        seen_at: float | None = None,
    ) -> int:
        """Reemplaza entidades con nombre conocidas desde el tail del .cam."""
        now = seen_at if seen_at is not None else time.time()
        for key in list(self.by_name.keys()):
            if should_track_named(self.by_name[key]):
                del self.by_name[key]
        return self.merge_players_snapshot(players, seen_at=now)

    def players(self) -> list[MapCreature]:
        rows = [creature for creature in self.by_name.values() if should_track_named(creature)]
        if self.self_pos is not None:
            sx, sy, sz = self.self_pos
            rows = [
                creature
                for creature in rows
                if abs(creature.z - sz) <= 1
                and abs(creature.x - sx) + abs(creature.y - sy) <= VIEWPORT_PRUNE_TILES
            ]
        return sorted(rows, key=lambda row: (row.y, row.x, row.name.casefold()))

    def _distance_tiles(self, creature: MapCreature) -> int:
        if self.self_pos is None:
            return 0
        sx, sy, _ = self.self_pos
        return abs(creature.x - sx) + abs(creature.y - sy)

    def players_nearby_now(
        self,
        *,
        now: float | None = None,
        max_age: float = PLAYERS_NEARBY_MAX_AGE_SEC,
        players_only: bool = False,
    ) -> list[MapCreature]:
        now = now if now is not None else time.time()
        self.prune_stale(now=now, max_age=max(max_age * 2, ON_SCREEN_MAX_AGE_SEC))
        cutoff = now - max_age
        rows = [
            creature
            for creature in self.players()
            if creature.last_seen >= cutoff
        ]
        if players_only:
            rows = [creature for creature in rows if creature.is_player]
        return sorted(
            rows,
            key=lambda row: (self._distance_tiles(row), row.y, row.x, row.name.casefold()),
        )

    def players_on_screen_now(
        self,
        *,
        now: float | None = None,
        max_age: float = LIVE_PLAYERS_MAX_AGE_SEC,
        players_only: bool = False,
    ) -> list[MapCreature]:
        return self.players_nearby_now(now=now, max_age=max_age, players_only=players_only)

    def ingest_packets(
        self,
        packets: list[tuple[str, bytes]],
        *,
        now: float | None = None,
    ) -> None:
        seen_at = now if now is not None else time.time()
        for direction, payload in packets:
            if not payload:
                continue
            self.ingest_packet(direction, payload, now=seen_at)

    def ingest_cam_line(self, line: str, *, now: float | None = None) -> None:
        from client_cam_log import packets_from_cam_line

        packets = packets_from_cam_line(line)
        if packets:
            self.ingest_packets(packets, now=now)

    def format_on_screen_live(
        self,
        *,
        now: float | None = None,
        max_age: float = LIVE_PLAYERS_MAX_AGE_SEC,
        cam_live: bool | None = None,
        cam_stale_seconds: float = 0.0,
    ) -> list[str]:
        now = now if now is not None else time.time()
        lines = self.format_self_pos_section(
            now=now,
            cam_live=cam_live,
            cam_stale_seconds=cam_stale_seconds,
        )
        lines.append("")
        lines.append("=== Jugadores cerca ===")
        if self.self_pos is None:
            lines.append("  · Sin posición 0x6D — caminá un tile para calcular distancias")
        nearby_players = self.players_nearby_now(
            now=now,
            max_age=max_age,
            players_only=True,
        )
        lines.append(
            f"Detectados: {len(nearby_players)} (0x6A byte 0x61 · radio {VIEWPORT_PRUNE_TILES} tiles)"
        )
        if nearby_players:
            for creature in nearby_players:
                dist = self._distance_tiles(creature)
                age_s = max(0.0, now - creature.last_seen)
                age_note = " · en vivo" if age_s <= 2.0 else f" · hace {age_s:.0f}s"
                lines.append(
                    f"  · {creature.name} @ {creature.pos_label()} · ~{dist} tiles{age_note}"
                )
        elif self.c0_battle_add_seen:
            sample = sorted(self.battle_ids)[:6]
            hex_ids = ", ".join(f"0x{i:08x}" for i in sample)
            extra = f" (+{len(self.battle_ids) - len(sample)} más)" if len(self.battle_ids) > len(sample) else ""
            lines.append(
                f"  · Sin nombres 0x6A recientes; battle list: {len(self.battle_ids)} ids"
            )
            lines.append(f"    ids: {hex_ids}{extra}")
        else:
            lines.append("  · Nadie con nombre de player en el tail del .cam")

        other_named = [
            creature
            for creature in self.players_nearby_now(now=now, max_age=max_age)
            if not creature.is_player
        ]
        if other_named:
            lines.append("")
            lines.append("=== Otras entidades nombradas ===")
            lines.append(f"Cerca: {len(other_named)}")
            for creature in other_named[:12]:
                dist = self._distance_tiles(creature)
                age_s = max(0.0, now - creature.last_seen)
                age_note = " · en vivo" if age_s <= 2.0 else f" · hace {age_s:.0f}s"
                lines.append(
                    f"  · {creature.name} @ {creature.pos_label()} · ~{dist} tiles · criatura{age_note}"
                )
        lines.append(
            "Nota: el protocolo solo nombra en 0x6A al aparecer/re-entrar al viewport."
        )
        if self.battle_ids:
            lines.append(
                f"Battle list: {len(self.battle_ids)} ids sin nombre enlazable en .cam."
            )
        stale_nearby = [
            creature
            for creature in self.players_nearby_now(
                now=now,
                max_age=PLAYERS_NEARBY_MAX_AGE_SEC,
                players_only=True,
            )
            if creature.last_seen < now - max_age
        ]
        if stale_nearby:
            lines.append(
                f"\nRecientes ({int(max_age)}–{int(PLAYERS_NEARBY_MAX_AGE_SEC)} s): "
                f"{len(stale_nearby)}"
            )
            for creature in stale_nearby[:8]:
                dist = self._distance_tiles(creature)
                age_s = max(0.0, now - creature.last_seen)
                lines.append(
                    f"  · {creature.name} @ {creature.pos_label()} · ~{dist} tiles · hace {age_s:.0f}s"
                )
        if self.battle_ids:
            target = (
                f"0x{self.battle_target_id:08x}"
                if self.battle_target_id is not None
                else "—"
            )
            lines.append(
                f"Battle sync: {len(self.battle_ids)} ids · target {target}"
            )
        return lines

    def ingest_packet(
        self,
        direction: str,
        payload: bytes,
        *,
        now: float | None = None,
        update_self_pos: bool = True,
    ) -> list[CreatureChange]:
        if not payload:
            return []
        seen_at = now if now is not None else time.time()
        changed: list[CreatureChange] = []

        if direction == "in" and update_self_pos and payload[0] == OP_SELF_MOVE:
            self.apply_self_moves_from_payload(payload, seen_at=seen_at)

        if direction == "in" and payload[0] in (OP_CREATURE_MOVE, OP_CREATURE_TURN):
            changed.extend(self._ingest_move(payload, seen_at=seen_at))
            return changed

        if direction == "in" and payload[0] in (OP_CREATURE_ADD, OP_CREATURE_TURN):
            parsed = parse_creature_appear(payload)
            if parsed is not None:
                upsert = self._upsert_creature(parsed, seen_at=seen_at)
                if upsert is not None:
                    changed.append(upsert)
            changed.extend(self._ingest_embedded_creature_probes(payload, seen_at=seen_at))
            return changed

        if direction == "in":
            changed.extend(self._ingest_embedded_creature_probes(payload, seen_at=seen_at))

        if direction == "out" and payload[0] == OP_EXTENDED_CLIENT:
            if self._ingest_c0(payload):
                return []
        return changed

    def _ingest_embedded_creature_probes(
        self,
        payload: bytes,
        *,
        seen_at: float,
    ) -> list[CreatureChange]:
        changed: list[CreatureChange] = []
        for probe in creature_appear_probes_from_payload(payload):
            if probe is payload:
                continue
            parsed = parse_creature_appear(probe)
            if parsed is None:
                continue
            upsert = self._upsert_creature(parsed, seen_at=seen_at)
            if upsert is not None:
                changed.append(upsert)
        return changed

    def _upsert_creature(self, parsed: MapCreature, *, seen_at: float) -> CreatureChange | None:
        if not should_track_named(parsed):
            log_cam_player(
                f"skip upsert name={parsed.name!r} is_player={parsed.is_player}"
            )
            return None
        parsed.last_seen = seen_at
        previous = self.by_name.get(parsed.key())
        self.by_name[parsed.key()] = parsed
        if parsed.creature_id is not None:
            self.by_id[parsed.creature_id] = parsed
        if previous is None:
            log_cam_player(f"add {parsed.summary()}")
            return CreatureChange(creature=parsed, is_new=True)
        if (
            previous.x != parsed.x
            or previous.y != parsed.y
            or previous.z != parsed.z
            or previous.stack != parsed.stack
        ):
            log_cam_player(f"update {parsed.summary()} prev={previous.summary()}")
            return CreatureChange(creature=parsed, is_new=False)
        return None

    def _bind_creature_id(self, creature: MapCreature, creature_id: int) -> None:
        creature.creature_id = creature_id
        self.by_id[creature_id] = creature

    def _ingest_move(self, payload: bytes, *, seen_at: float) -> list[CreatureChange]:
        changed: list[CreatureChange] = []
        creature_id = parse_creature_id_from_move(payload) if len(payload) >= 13 else None
        if len(payload) >= 7:
            embedded = payload.find(bytes([OP_CREATURE_ADD]), 1)
            if embedded > 0:
                parsed = parse_creature_appear(payload[embedded:])
                if parsed is not None:
                    upsert = self._upsert_creature(parsed, seen_at=seen_at)
                    if upsert is not None:
                        changed.append(upsert)
                return changed

            x = int.from_bytes(payload[1:3], "little")
            y = int.from_bytes(payload[3:5], "little")
            z = payload[5]
            stack = payload[6]
            moved = self._move_at(x, y, z, stack, seen_at=seen_at)
            if moved is not None:
                if creature_id is not None:
                    self._bind_creature_id(moved, creature_id)
                changed.append(CreatureChange(creature=moved, is_new=False))
            elif creature_id is not None:
                for creature in self.by_name.values():
                    if creature.x == x and creature.y == y and abs(creature.z - z) <= 1:
                        self._bind_creature_id(creature, creature_id)
                        changed.append(CreatureChange(creature=creature, is_new=False))
                        break
        return changed

    def _move_at(
        self,
        x: int,
        y: int,
        z: int,
        stack: int,
        *,
        seen_at: float,
    ) -> MapCreature | None:
        tracked = [creature for creature in self.by_name.values() if should_track_named(creature)]
        for creature in tracked:
            if creature.x == x and creature.y == y and creature.z == z:
                creature.stack = stack
                creature.last_seen = seen_at
                return None

        candidates: list[tuple[float, MapCreature]] = []
        for creature in tracked:
            dx = abs(creature.x - x)
            dy = abs(creature.y - y)
            dist_xy = dx + dy
            if creature.z != z:
                continue
            if 0 < dist_xy <= 2:
                score = float(dist_xy)
            else:
                continue
            if creature.stack == stack:
                score -= 0.35
            candidates.append((score, creature))

        if not candidates:
            return None

        if len(candidates) > 1:
            best_score, best_creature = min(candidates, key=lambda item: item[0])
            second_score = sorted(score for score, _ in candidates)[1]
            if second_score - best_score < 0.5:
                return None
            creature = best_creature
        else:
            _, creature = candidates[0]
        creature.x = x
        creature.y = y
        creature.z = z
        creature.stack = stack
        creature.last_seen = seen_at
        log_cam_player(f"move {creature.summary()}")
        return creature

    def _ingest_c0(self, payload: bytes) -> bool:
        if len(payload) < 6:
            return False
        sub = payload[1]
        entity_id = int.from_bytes(payload[2:6], "little")
        if sub == C0_SUB_BATTLE_ADD:
            self.battle_ids.add(entity_id)
            self.c0_battle_add_seen += 1
            return True
        if sub == C0_SUB_BATTLE_TARGET:
            self.battle_target_id = entity_id
            self.battle_ids.add(entity_id)
            return True
        if sub == C0_SUB_BATTLE_HOVER:
            self.battle_ids.add(entity_id)
            return True
        return False

    def format_players_section(self, *, live: bool = False) -> list[str]:
        if live:
            return self.format_on_screen_live()
        rows = self.players()
        lines = [f"Entidades con nombre (CAM): {len(rows)}"]
        if rows:
            for creature in rows:
                lines.append(f"  · {creature.summary()}")
        else:
            if self.c0_battle_add_seen:
                lines.append(
                    "  · [sin 0x6A en esta ventana; battle list reporta "
                    f"{len(self.battle_ids)} ids via 0xC0]"
                )
            else:
                lines.append("  · [ninguno parseado en esta ventana]")
        if self.c0_battle_add_seen or self.battle_ids:
            target = (
                f"0x{self.battle_target_id:08x}"
                if self.battle_target_id is not None
                else "—"
            )
            lines.append(
                f"Battle sync (0xC0 sub 03): {self.c0_battle_add_seen} paquetes, "
                f"{len(self.battle_ids)} ids únicos, target={target}"
            )
        if self.self_pos is not None:
            sx, sy, sz = self.self_pos
            lines.append(f"Tu posición (0x6D): ~{sx},{sy},z{sz}")
        return lines


def _is_long_form_named(payload: bytes) -> bool:
    return _has_long_form_prefix(payload)


def _creature_is_player(payload: bytes) -> bool:
    """Clasifica player vs criatura por layout del 0x6A (no por nombre)."""
    if len(payload) < 8:
        return False
    if payload[7] == CREATURE_KIND_BYTE:
        return False
    if payload[7] != PLAYER_KIND_BYTE:
        return False
    if _has_long_form_prefix(payload):
        if len(payload) <= 16:
            return False
        subtype = payload[16]
        if subtype == LONG_FORM_PLAYER_SUBTYPE:
            return True
        if subtype == LONG_FORM_NAMED_MOB_SUBTYPE:
            return False
        return False
    return True


def _read_name(payload: bytes, start: int = 11, end: int = 50) -> str | None:
    if len(payload) >= 19:
        name_len = int.from_bytes(payload[17:19], "little")
        if 3 <= name_len <= 30 and 19 + name_len <= len(payload):
            raw = payload[19 : 19 + name_len]
            if raw and all(32 <= byte < 127 for byte in raw):
                text = raw.decode("ascii", errors="ignore").strip()
                if len(text) >= 3 and any(char.isalpha() for char in text):
                    allowed = sum(1 for char in text if char.isalnum() or char in " _'-^")
                    if allowed >= len(text) * 0.7:
                        return text

    for index in range(start, min(len(payload) - 3, end)):
        name_len = int.from_bytes(payload[index : index + 2], "little")
        if 3 <= name_len <= 30 and index + 2 + name_len <= len(payload):
            raw = payload[index + 2 : index + 2 + name_len]
            if not raw or not all(32 <= byte < 127 for byte in raw):
                continue
            text = raw.decode("ascii", errors="ignore").strip()
            if len(text) < 3 or not any(char.isalpha() for char in text):
                continue
            allowed = sum(1 for char in text if char.isalnum() or char in " _'-^")
            if allowed >= len(text) * 0.7:
                return text
    return None


def creature_appear_probes_from_payload(payload: bytes, *, max_probes: int = 12) -> list[bytes]:
    """Busca sub-paquetes 0x6A parseables dentro de un payload (p. ej. mapa 0x83)."""
    if not payload:
        return []
    probes: list[bytes] = []
    seen: set[bytes] = set()

    def add_probe(probe: bytes) -> None:
        if len(probes) >= max_probes:
            return
        key = probe[: min(24, len(probe))]
        if key in seen:
            return
        if parse_creature_appear(probe) is None:
            return
        seen.add(key)
        probes.append(probe)

    if payload[0] in (OP_CREATURE_ADD, OP_CREATURE_TURN):
        add_probe(payload)

    scan_limit = min(len(payload), 8192)
    start = 1 if payload[0] in (OP_CREATURE_ADD, OP_CREATURE_TURN) else 0
    offset = start
    while offset < scan_limit and len(probes) < max_probes:
        idx = payload.find(bytes([OP_CREATURE_ADD]), offset)
        if idx < 0:
            break
        add_probe(payload[idx : idx + 96])
        offset = idx + 1
    return probes


def parse_creature_appear(payload: bytes) -> MapCreature | None:
    if len(payload) < 11 or payload[0] not in (OP_CREATURE_ADD, OP_CREATURE_TURN):
        return None
    x = int.from_bytes(payload[1:3], "little")
    y = int.from_bytes(payload[3:5], "little")
    z = payload[5]
    stack = payload[6]
    if not (_looks_like_coord(x) and _looks_like_coord(y) and _looks_like_z(z) and _looks_like_stack(stack)):
        return None
    is_player = _creature_is_player(payload)
    name = _read_name(payload)
    if not name and not is_player:
        return None
    if not name:
        name = f"criatura#{stack}"
    if is_player and (_looks_like_spell_name(name) or name.startswith("criatura#")):
        is_player = False
    creature_id = parse_creature_id_from_appear(payload)
    return MapCreature(
        name=name,
        x=x,
        y=y,
        z=z,
        stack=stack,
        is_player=is_player,
        creature_id=creature_id,
    )


def explain_creature_decision(payload: bytes) -> list[str]:
    """Explica por qué un 0x6A/0x6B se clasifica como jugador o no (debug)."""
    opcode = payload[0] if payload else None
    if opcode not in (OP_CREATURE_ADD, OP_CREATURE_TURN):
        return [f"opcode 0x{opcode:02x} — no es aparición de criatura"]
    if len(payload) < 11:
        return [f"paquete corto ({len(payload)} bytes) — descartado"]

    x = int.from_bytes(payload[1:3], "little")
    y = int.from_bytes(payload[3:5], "little")
    z = payload[5]
    stack = payload[6]
    lines = [f"pos ({x},{y},z{z}) stack={stack} · {len(payload)} bytes"]

    if not _looks_like_coord(x):
        lines.append(f"  ✗ X={x} fuera de rango")
    if not _looks_like_coord(y):
        lines.append(f"  ✗ Y={y} fuera de rango")
    if not _looks_like_z(z):
        lines.append(f"  ✗ Z={z} inválido")
    if not _looks_like_stack(stack):
        lines.append(f"  ✗ stack={stack} sospechoso (> {MAX_STACK})")

    kind = payload[7] if len(payload) > 7 else None
    if kind == CREATURE_KIND_BYTE:
        lines.append("  byte7=0x62 → monstruo")
    elif kind == PLAYER_KIND_BYTE:
        lines.append("  byte7=0x61 → candidato player")
    elif kind is not None:
        lines.append(f"  byte7=0x{kind:02x} → tipo desconocido")

    if _has_long_form_prefix(payload):
        if len(payload) <= 16:
            lines.append("  long-form truncado (≤16 B) → NO jugador")
        else:
            subtype = payload[16]
            if subtype == LONG_FORM_PLAYER_SUBTYPE:
                lines.append("  byte16=0x10 → player (forma larga)")
            elif subtype == LONG_FORM_NAMED_MOB_SUBTYPE:
                lines.append("  byte16=0x40 → monstruo nombrado (forma larga)")
            else:
                lines.append(f"  byte16=0x{subtype:02x} → subtipo desconocido, NO jugador")
    elif kind == PLAYER_KIND_BYTE:
        lines.append("  forma corta (sin prefijo 00000000) → player si nombre válido")

    name = _read_name(payload)
    if name:
        lines.append(f"  nombre leído: «{name}»")
        if _looks_like_spell_name(name):
            lines.append("  ✗ nombre parece hechizo → NO jugador")
    else:
        lines.append("  sin nombre ASCII legible")

    parsed = parse_creature_appear(payload)
    if parsed is None:
        lines.append("  → macro: DESCARTADO (parse_creature_appear = None)")
    elif parsed.is_player:
        lines.append(f"  → macro: JUGADOR «{parsed.name}»")
    elif should_track_named(parsed):
        lines.append(f"  → macro: criatura «{parsed.name}» (entra en ventana)")
    else:
        lines.append(f"  → macro: criatura «{parsed.name}» (descartada)")
    return lines


def parse_c0_extended(payload: bytes) -> tuple[str, str] | None:
    if len(payload) < 4 or payload[0] != OP_EXTENDED_CLIENT:
        return None
    sub = payload[1]
    labels = {
        C0_SUB_HOTKEY_PRE: "hotkey_pre",
        C0_SUB_HOTKEY_POST: "hotkey_post",
        C0_SUB_BATTLE_HOVER: "battle_hover",
        C0_SUB_BATTLE_TARGET: "battle_target",
        C0_SUB_BATTLE_ADD: "battle_add",
    }
    label = labels.get(sub)
    if label is None:
        return None
    if sub in (C0_SUB_HOTKEY_PRE, C0_SUB_HOTKEY_POST) and len(payload) >= 4:
        slot = payload[3]
        return label, f"slot {slot}"
    if len(payload) >= 6:
        entity_id = int.from_bytes(payload[2:6], "little")
        extra = f" id 0x{entity_id:08x}"
        if len(payload) > 6:
            extra += f" flag={payload[6]}"
        return label, extra.strip()
    return label, ""
