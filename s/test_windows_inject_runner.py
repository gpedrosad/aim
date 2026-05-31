"""Tests del launcher unificado Windows."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from windows_inject_service import resolve_records


class ResolveRecordsTest(unittest.TestCase):
    def test_explicit_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = resolve_records(tmp)
            self.assertEqual(path, Path(tmp).resolve())

    def test_missing_explicit_raises(self) -> None:
        with self.assertRaises(FileNotFoundError):
            resolve_records("/no/existe/records-xyz")


if __name__ == "__main__":
    unittest.main()
