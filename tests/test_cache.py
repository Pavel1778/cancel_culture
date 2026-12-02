"""Тесты кэша: ключи, чтение, запись, устаревание."""
import json
import os
import time
from pathlib import Path

from cache import make_key, read_json, write_json


def test_key_depends_on_all_parameters():
    assert make_key("a", {"q": 1}) == make_key("a", {"q": 1})
    assert make_key("a", {"q": 1}) != make_key("a", {"q": 2})
    assert make_key("a", 1) != make_key("a", 2)


def test_write_and_read_roundtrip(tmp_path: Path):
    path = tmp_path / "nested" / "value.json"
    write_json(path, {"текст": "значение", "n": 3})
    assert read_json(path) == {"текст": "значение", "n": 3}


def test_missing_file_returns_none(tmp_path: Path):
    assert read_json(tmp_path / "absent.json") is None


def test_corrupted_file_returns_none(tmp_path: Path):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    assert read_json(path) is None


def test_stale_cache_is_ignored(tmp_path: Path):
    path = tmp_path / "old.json"
    write_json(path, {"value": 1})
    old = time.time() - 3600
    os.utime(path, (old, old))
    assert read_json(path, max_age_seconds=60) is None
    assert read_json(path, max_age_seconds=7200) == {"value": 1}


def test_atomic_write_leaves_no_tmp_file(tmp_path: Path):
    path = tmp_path / "data.json"
    write_json(path, {"ok": True})
    assert json.loads(path.read_text(encoding="utf-8")) == {"ok": True}
    assert not list(tmp_path.glob("*.tmp"))
