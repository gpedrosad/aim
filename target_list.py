"""Configuración de prioridad/ignore por criatura (estilo oldbot targetList)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent / "target_list.json"


@dataclass(frozen=True)
class CreatureTargetRule:
    danger: int = 5
    ignore_after_s: float = 30.0
    max_distance: int = 24
    ignore_if_not_reached_after: int = 5


@dataclass
class TargetListConfig:
    default: CreatureTargetRule
    creatures: dict[str, CreatureTargetRule]

    @classmethod
    def load(cls, path: Path | None = None) -> TargetListConfig:
        config_path = path or DEFAULT_PATH
        if not config_path.is_file():
            return cls.default_config()
        raw = json.loads(config_path.read_text(encoding="utf-8"))
        default_raw = raw.get("default", {})
        default = CreatureTargetRule(
            danger=int(default_raw.get("danger", 5)),
            ignore_after_s=float(default_raw.get("ignore_after_s", 30)),
            max_distance=int(default_raw.get("max_distance", 24)),
            ignore_if_not_reached_after=int(default_raw.get("ignore_if_not_reached_after", 5)),
        )
        creatures: dict[str, CreatureTargetRule] = {}
        for name, row in (raw.get("creatures") or {}).items():
            creatures[str(name).casefold()] = CreatureTargetRule(
                danger=int(row.get("danger", default.danger)),
                ignore_after_s=float(row.get("ignore_after_s", default.ignore_after_s)),
                max_distance=int(row.get("max_distance", default.max_distance)),
                ignore_if_not_reached_after=int(
                    row.get("ignore_if_not_reached_after", default.ignore_if_not_reached_after)
                ),
            )
        return cls(default=default, creatures=creatures)

    @classmethod
    def default_config(cls) -> TargetListConfig:
        default = CreatureTargetRule()
        return cls(default=default, creatures={})

    def for_creature(self, name: str) -> CreatureTargetRule:
        return self.creatures.get(name.casefold(), self.default)
