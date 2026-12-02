"""Тесты построения графиков: файлы создаются, кириллица не теряется."""
import warnings
from pathlib import Path

import pandas as pd

from analysis import analyze
from visualization import make_all_charts


def _final_frame() -> pd.DataFrame:
    rows = []
    categories = ["person", "company", "organization", "media", "cultural_work", "person", "company", "person"]
    tones = ["negative", "neutral", "negative", "positive", "neutral", "negative", "unclear", "negative"]
    for index in range(8):
        rows.append(
            {
                "article_id": f"a{index}",
                "title": f"Заголовок {index}",
                "url": f"https://example.com/{index}",
                "source": "example.com",
                "source_country": "United States",
                "language": "English",
                "seen_date": f"2026-11-2{index % 4}T10:00:00+00:00",
                "published_date": None,
                "published_date_source": "none",
                "search_case": ["cancel_culture", "boycott_calls", "public_exclusion"][index % 3],
                "search_query": "q",
                "article_text": "",
                "text_status": "title_only",
                "collected_at": "2026-12-02T10:00:00",
                "seen_date_local": pd.Timestamp(f"2026-11-2{index % 4} 10:00:00"),
                "a_status": "ok",
                "b_status": "ok",
                "a_category": categories[index],
                "b_category": categories[index] if index % 2 == 0 else "unclear",
                "a_tone": tones[index],
                "b_tone": tones[index] if index % 3 else "neutral",
                "a_is_cancellation": "yes" if index % 2 == 0 else "no",
                "b_is_cancellation": "yes" if index % 3 else "no",
                "a_confidence": 0.6 + index * 0.04,
                "b_confidence": 0.5 + index * 0.05,
                "category_match": index % 2 == 0,
                "tone_match": index % 3 != 0,
                "cancellation_match": index % 2 == 0,
                "agreement_status": "full" if index % 4 == 0 else ("partial" if index % 2 == 0 else "none"),
                "consensus_cancellation": "yes (обе модели)",
                "consensus_category": categories[index],
                "uncertain_flag": index % 3 == 0,
            }
        )
    return pd.DataFrame(rows)


def test_all_charts_created_without_missing_glyphs(tmp_path: Path):
    final = _final_frame()
    stats = analyze(final)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        paths = make_all_charts(final, stats, tmp_path)
    assert len(paths) == 6
    for path in paths:
        assert path.exists()
        assert path.stat().st_size > 5000
    glyph_warnings = [str(item.message) for item in caught if "Glyph" in str(item.message)]
    assert glyph_warnings == []


def test_charts_use_actual_totals(tmp_path: Path):
    final = _final_frame()
    stats = analyze(final)
    paths = make_all_charts(final, stats, tmp_path)
    assert all(path.suffix == ".png" for path in paths)
    assert stats["total_articles"] == len(final)
