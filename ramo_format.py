"""Formato RAMO — Lua/UI cifrados del cliente Ramonia."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RamoHeader:
    magic: bytes
    field_a: bytes
    field_b: bytes
    plaintext_size: int
    payload_size: int
    field_c: int
    ciphertext: bytes

    @property
    def header_size(self) -> int:
        return 24


def parse_ramo_file(path: Path | str) -> RamoHeader | None:
    data = Path(path).read_bytes()
    if len(data) < 24 or data[:4] != b"RAMO":
        return None
    return RamoHeader(
        magic=data[:4],
        field_a=data[4:8],
        field_b=data[8:12],
        plaintext_size=struct.unpack_from("<I", data, 12)[0],
        payload_size=struct.unpack_from("<I", data, 16)[0],
        field_c=struct.unpack_from("<I", data, 20)[0],
        ciphertext=data[24:],
    )


def describe_ramo(path: Path | str) -> str:
    header = parse_ramo_file(path)
    if header is None:
        return f"{path}: no es RAMO"
    p = Path(path)
    lines = [
        f"{p.name}: RAMO cifrado",
        f"  tamaño archivo: {p.stat().st_size}",
        f"  plaintext_size @12: {header.plaintext_size}",
        f"  payload_size @16: {header.payload_size}",
        f"  ciphertext: {len(header.ciphertext)} bytes",
        f"  field_a: {header.field_a.hex()}",
        f"  field_b: {header.field_b.hex()}",
        f"  field_c: 0x{header.field_c:08x}",
    ]
    return "\n".join(lines)
