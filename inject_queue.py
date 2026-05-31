"""Cola de comandos de inyección (macro → hook Frida / cliente Wine)."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from protocol_outbound import OutboundPacket, attack_sequence

INJECT_QUEUE_NAME = "inject_queue.jsonl"
INJECT_PENDING_NAME = "inject_pending.hex"


def _cam_watch_dirs() -> list[Path]:
    from client_cam_hp import CAM_WATCH_DIRS

    return CAM_WATCH_DIRS


@dataclass(frozen=True)
class InjectAttackCommand:
    action: str
    creature_id: int
    battle_id: int | None = None
    name: str = ""
    x: int = 0
    y: int = 0
    z: int = 0
    ts: float = 0.0

    def to_json_line(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_dict(cls, raw: dict) -> InjectAttackCommand:
        return cls(
            action=str(raw.get("action", "attack")),
            creature_id=int(raw["creature_id"]),
            battle_id=int(raw["battle_id"]) if raw.get("battle_id") is not None else None,
            name=str(raw.get("name", "") or ""),
            x=int(raw.get("x", 0) or 0),
            y=int(raw.get("y", 0) or 0),
            z=int(raw.get("z", 0) or 0),
            ts=float(raw.get("ts", 0.0) or 0.0),
        )


def records_dir_from_cam(cam_path: str | Path | None) -> Path | None:
    if cam_path:
        parent = Path(cam_path).expanduser().resolve().parent
        if parent.is_dir() and parent.name == "records":
            return parent
    for candidate in _cam_watch_dirs():
        path = Path(candidate).expanduser()
        if path.is_dir():
            return path
    return None


def inject_queue_path(cam_path: str | Path | None = None) -> Path | None:
    records = records_dir_from_cam(cam_path)
    if records is None:
        return None
    return records / INJECT_QUEUE_NAME


def inject_pending_path(cam_path: str | Path | None = None) -> Path | None:
    records = records_dir_from_cam(cam_path)
    if records is None:
        return None
    return records / INJECT_PENDING_NAME


def packets_for_command(cmd: InjectAttackCommand) -> list[OutboundPacket]:
    if cmd.action != "attack":
        return []
    return attack_sequence(creature_id=cmd.creature_id, battle_id=cmd.battle_id)


def enqueue_attack(
    *,
    cam_path: str | Path | None,
    creature_id: int,
    battle_id: int | None = None,
    name: str = "",
    x: int = 0,
    y: int = 0,
    z: int = 0,
) -> Path | None:
    """Append comando + hex pendiente para el hook."""
    queue_path = inject_queue_path(cam_path)
    if queue_path is None:
        return None
    cmd = InjectAttackCommand(
        action="attack",
        creature_id=creature_id,
        battle_id=battle_id,
        name=name,
        x=x,
        y=y,
        z=z,
        ts=time.time(),
    )
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    with queue_path.open("a", encoding="utf-8") as handle:
        handle.write(cmd.to_json_line() + "\n")

    pending_path = inject_pending_path(cam_path)
    if pending_path is not None:
        lines = [pkt.hex for pkt in packets_for_command(cmd)]
        pending_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return queue_path


def read_last_command(cam_path: str | Path | None = None) -> InjectAttackCommand | None:
    queue_path = inject_queue_path(cam_path)
    if queue_path is None or not queue_path.exists():
        return None
    last_line = ""
    for line in queue_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped:
            last_line = stripped
    if not last_line:
        return None
    return InjectAttackCommand.from_dict(json.loads(last_line))
