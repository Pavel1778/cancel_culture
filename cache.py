"""Простое файловое кэширование результатов запросов.

Ключ кэша строится из всех значимых параметров запроса, поэтому изменение
запроса автоматически ведёт к новому файлу и не возвращает устаревший ответ.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

CACHE_ROOT = Path(__file__).resolve().parent / "cache"


def make_key(*parts: Any) -> str:
    """Стабильный ключ по произвольному набору параметров."""
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def read_json(path: Path, max_age_seconds: float | None = None) -> Any | None:
    """Читает JSON из кэша. Возвращает None, если файла нет или он устарел."""
    if not path.exists():
        return None
    if max_age_seconds is not None:
        age = time.time() - path.stat().st_mtime
        if age > max_age_seconds:
            return None
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError):
        return None


def write_json(path: Path, data: Any) -> None:
    """Атомарно записывает JSON, чтобы не оставить битый файл при сбое."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2, default=str)
    tmp.replace(path)
