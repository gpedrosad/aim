#!/usr/bin/env python3
"""Lista pasos horizontales encadenados en un .camslice de estudio CAM."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from client_cam_creatures import OP_SELF_MOVE, SELF_MOVE_PACKET_LEN

_CAM_LINE_RE = re.compile(r"^([<>])\s+(\d+)\s+([0-9a-fA-F]+)\s*$")


@dataclass(frozen=True)
class WalkStep:
    cam_ts: int
    orig: tuple[int, int, int]
    dest: tuple[int, int, int]
    hex14: str
    standalone: bool
    line_bytes: int

    @property
    def direction(self) -> str:
        ox, oy, oz = self.orig
        nx, ny, nz = self.dest
        if nx == ox + 1 and ny == oy and nz == oz:
            return "→"
        if nx == ox - 1 and ny == oy and nz == oz:
            return "←"
        if ny == oy + 1 and nx == ox and nz == oz:
            return "↓"
        if ny == oy - 1 and nx == ox and nz == oz:
            return "↑"
        if nz == oz + 1 and nx == ox and ny == oy:
            return "sube"
        if nz == oz - 1 and nx == ox and ny == oy:
            return "baja"
        return "?"

    @property
    def horizontal(self) -> bool:
        return self.direction in ("→", "←")


def _read_tile(payload: bytes, offset: int) -> tuple[int, int, int] | None:
    if len(payload) - offset < 5:
        return None
    x = int.from_bytes(payload[offset : offset + 2], "little")
    y = int.from_bytes(payload[offset + 2 : offset + 4], "little")
    z = payload[offset + 4]
    if not (0 < x <= 65535 and 0 < y <= 65535 and 0 <= z <= 15):
        return None
    return x, y, z


def _extract_14b_moves(payload: bytes) -> list[tuple[int, tuple[int, int, int], tuple[int, int, int], str]]:
    out: list[tuple[int, tuple[int, int, int], tuple[int, int, int], str]] = []
    i = 0
    while i <= len(payload) - SELF_MOVE_PACKET_LEN:
        if payload[i] != OP_SELF_MOVE:
            i += 1
            continue
        chunk = payload[i : i + SELF_MOVE_PACKET_LEN]
        orig = _read_tile(chunk, 1)
        dest = _read_tile(chunk, 7)
        if orig is None or dest is None or orig == dest:
            i += 1
            continue
        ox, oy, oz = orig
        nx, ny, nz = dest
        if abs(nx - ox) > 1 or abs(ny - oy) > 1 or abs(nz - oz) > 1:
            i += 1
            continue
        out.append((i, orig, dest, chunk.hex()))
        i += SELF_MOVE_PACKET_LEN
    return out


def parse_camslice(text: str) -> list[WalkStep]:
    steps: list[WalkStep] = []
    for raw in text.splitlines():
        match = _CAM_LINE_RE.match(raw.strip())
        if not match or match.group(1) != "<":
            continue
        cam_ts = int(match.group(2))
        try:
            payload = bytes.fromhex(match.group(3))
        except ValueError:
            continue
        if OP_SELF_MOVE not in payload:
            continue
        standalone = len(payload) == SELF_MOVE_PACKET_LEN
        for _off, orig, dest, hex14 in _extract_14b_moves(payload):
            steps.append(
                WalkStep(
                    cam_ts=cam_ts,
                    orig=orig,
                    dest=dest,
                    hex14=hex14,
                    standalone=standalone,
                    line_bytes=len(payload),
                )
            )
    steps.sort(key=lambda s: (s.cam_ts, s.orig))
    return steps


def _dedupe_consecutive(steps: list[WalkStep]) -> list[WalkStep]:
    if not steps:
        return []
    out = [steps[0]]
    for step in steps[1:]:
        prev = out[-1]
        if step.orig == prev.orig and step.dest == prev.dest and step.cam_ts == prev.cam_ts:
            continue
        out.append(step)
    return out


def filter_horizontal(steps: list[WalkStep], *, z: int | None = None) -> list[WalkStep]:
    filtered = [s for s in steps if s.horizontal]
    if z is not None:
        filtered = [s for s in filtered if s.orig[2] == z and s.dest[2] == z]
    return filtered


def find_chained_runs(
    steps: list[WalkStep],
    *,
    min_len: int = 2,
) -> list[tuple[tuple[int, int], list[WalkStep]]]:
    """Encuentra rachas donde dest[i] == orig[i+1] y misma Y/Z."""
    runs: list[tuple[tuple[int, int], list[WalkStep]]] = []
    by_plane: dict[tuple[int, int], list[WalkStep]] = {}
    for step in steps:
        key = (step.orig[1], step.orig[2])
        by_plane.setdefault(key, []).append(step)

    for plane, plane_steps in by_plane.items():
        plane_steps.sort(key=lambda s: s.cam_ts)
        i = 0
        while i < len(plane_steps):
            run = [plane_steps[i]]
            j = i + 1
            while j < len(plane_steps):
                prev, nxt = run[-1], plane_steps[j]
                if prev.dest == nxt.orig and prev.direction == nxt.direction:
                    run.append(nxt)
                    j += 1
                else:
                    break
            if len(run) >= min_len:
                runs.append((plane, run))
            i = j if j > i + 1 else i + 1

    runs.sort(key=lambda item: (-len(item[1]), item[1][0].cam_ts))
    return runs


def find_alternating_pattern(
    steps: list[WalkStep],
    right_count: int = 3,
    left_count: int = 3,
) -> list[tuple[tuple[int, int], list[WalkStep]]]:
    want = ["→"] * right_count + ["←"] * left_count
    need = right_count + left_count
    matches: list[tuple[tuple[int, int], list[WalkStep]]] = []
    by_plane: dict[tuple[int, int], list[WalkStep]] = {}
    for step in steps:
        key = (step.orig[1], step.orig[2])
        by_plane.setdefault(key, []).append(step)

    for plane, plane_steps in by_plane.items():
        plane_steps.sort(key=lambda s: s.cam_ts)
        for i in range(len(plane_steps) - need + 1):
            chunk = plane_steps[i : i + need]
            dirs = [s.direction for s in chunk]
            if dirs != want:
                continue
            if not all(chunk[j].dest == chunk[j + 1].orig for j in range(need - 1)):
                continue
            matches.append((plane, chunk))
    return matches


def resolve_input(path: Path) -> Path:
    if path.suffix == ".json":
        meta = json.loads(path.read_text(encoding="utf-8"))
        slice_path = meta.get("slice_path")
        if not slice_path:
            raise SystemExit(f"JSON sin slice_path: {path}")
        return Path(slice_path)
    return path


def format_step(n: int, step: WalkStep) -> str:
    y, z = step.orig[1], step.orig[2]
    tag = "suelt" if step.standalone else "mapa"
    return (
        f"{n:2}. ts={step.cam_ts}  {step.orig} → {step.dest}  {step.direction}"
        f"  [{tag}]  {step.hex14}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Analiza pasos horizontales encadenados en un .camslice de estudio.",
    )
    parser.add_argument(
        "path",
        type=Path,
        help="Ruta al .camslice o al .json del estudio",
    )
    parser.add_argument(
        "--z",
        type=int,
        default=None,
        help="Filtrar solo movimientos en este piso Z",
    )
    parser.add_argument(
        "--min-run",
        type=int,
        default=2,
        help="Longitud mínima de racha encadenada (default: 2)",
    )
    args = parser.parse_args(argv)

    slice_path = resolve_input(args.path)
    if not slice_path.is_file():
        raise SystemExit(f"No existe: {slice_path}")

    all_steps = _dedupe_consecutive(parse_camslice(slice_path.read_text(encoding="utf-8")))
    horiz = filter_horizontal(all_steps, z=args.z)

    phantom_z = sorted({s.orig[2] for s in all_steps if s.standalone and s.orig[2] <= 4})
    print(f"Archivo: {slice_path.name}")
    print(f"Movimientos 0x6D (14 B): {len(all_steps)} · horizontales: {len(horiz)}")
    if phantom_z:
        count = sum(1 for s in all_steps if s.standalone and s.orig[2] in phantom_z)
        print(f"Ruido probable (0x6D sueltos en z={phantom_z}): {count} — ignorar si no coincide con tu piso")
    print()

    if not horiz:
        print("Sin pasos horizontales con los filtros actuales.")
        return 0

    print("=== Pasos horizontales (cronológico) ===")
    for i, step in enumerate(horiz, 1):
        print(format_step(i, step))

    print()
    print("=== Rachas encadenadas (misma Y,Z, dest→orig) ===")
    runs = find_chained_runs(horiz, min_len=args.min_run)
    if not runs:
        print("(ninguna)")
    else:
        for plane, run in runs:
            y, z = plane
            dirs = "".join(s.direction for s in run)
            dt = run[-1].cam_ts - run[0].cam_ts
            print(f"Y={y}, Z={z} · {len(run)} pasos · {dirs} · Δts={dt} ms")
            for i, step in enumerate(run, 1):
                print(f"  {format_step(i, step)}")

    patterns = find_alternating_pattern(horiz)
    if patterns:
        print()
        print("=== Patrón 3→ + 3← encadenado ===")
        for plane, chunk in patterns:
            y, z = plane
            print(f"Plano Y={y}, Z={z}")
            for i, step in enumerate(chunk, 1):
                print(f"  {format_step(i, step)}")
            print("  Intervalos (ms):")
            for i in range(1, len(chunk)):
                print(f"    paso {i}→{i + 1}: {chunk[i].cam_ts - chunk[i - 1].cam_ts} ms")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
