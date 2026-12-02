"""Тесты очистки, слияния разметки, согласия и аналитических расчётов."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from analysis import (
    _value_counts_dict,
    agreement_summary,
    analyze,
    clean_articles,
    filter_articles,
    inspect_dataframe,
    merge_classifications,
    save_outputs,
)


def _raw_frame() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "article_id": "a1",
                "title": "Valid English title about a public boycott",
                "url": "https://example.com/1",
                "source": "example.com",
                "source_country": "United States",
                "language": "English",
                "seen_date": "2026-11-28T10:00:00+00:00",
                "published_date": None,
                "published_date_source": "none",
                "search_case": "cancel_culture",
                "search_query": '"cancel culture"',
                "article_text": "text",
                "text_status": "full_text",
                "collected_at": "2026-12-02T10:00:00",
            },
            {
                "article_id": "a2",
                "title": "Duplicate of the first article",
                "url": "https://example.com/1?utm_source=x",
                "source": "example.com",
                "source_country": "United States",
                "language": "English",
                "seen_date": "2026-11-29T10:00:00+00:00",
                "published_date": None,
                "published_date_source": "none",
                "search_case": "cancel_culture",
                "search_query": '"cancel culture"',
                "article_text": "",
                "text_status": "title_only",
                "collected_at": "2026-12-02T10:00:00",
            },
            {
                "article_id": "a3",
                "title": "Short",
                "url": "https://example.com/3",
                "source": "example.com",
                "source_country": "United States",
                "language": "English",
                "seen_date": "2026-11-30T10:00:00+00:00",
                "published_date": None,
                "published_date_source": "none",
                "search_case": "boycott_calls",
                "search_query": "boycott",
                "article_text": "",
                "text_status": "title_only",
                "collected_at": "2026-12-02T10:00:00",
            },
            {
                "article_id": "a4",
                "title": "Русский заголовок о публичном бойкоте",
                "url": "https://example.ru/4",
                "source": "example.ru",
                "source_country": "Russia",
                "language": "Russian",
                "seen_date": "2026-12-01T10:00:00+00:00",
                "published_date": None,
                "published_date_source": "none",
                "search_case": "cancel_culture",
                "search_query": '"cancel culture"',
                "article_text": "",
                "text_status": "title_only",
                "collected_at": "2026-12-02T10:00:00",
            },
            {
                "article_id": "a5",
                "title": "Another valid English article about public reaction",
                "url": "https://example.com/5",
                "source": "example.com",
                "source_country": "United Kingdom",
                "language": "English",
                "seen_date": "2026-12-02T10:00:00+00:00",
                "published_date": "2026-12-01T08:00:00+00:00",
                "published_date_source": "page_meta",
                "search_case": "public_exclusion",
                "search_query": "exclusion",
                "article_text": "text",
                "text_status": "full_text",
                "collected_at": "2026-12-02T10:00:00",
            },
        ]
    )


def test_clean_articles_removes_bad_rows_and_reports():
    raw = _raw_frame()
    original = raw.copy()
    cleaned, report = clean_articles(raw, language="English")
    assert len(cleaned) == 2
    assert report["dropped_short_title"] == 1
    assert report["dropped_duplicate_url"] == 1
    assert report["dropped_other_language"] == 1
    assert report["output_rows"] == 2
    assert cleaned["seen_date_local"].is_monotonic_increasing
    pd.testing.assert_frame_equal(raw, original)  # исходные данные не изменяются


def test_filter_articles_by_case_and_period():
    cleaned, _ = clean_articles(_raw_frame(), language="English")
    assert len(filter_articles(cleaned, case="cancel_culture")) == 1
    assert len(filter_articles(cleaned, min_date="2026-12-01")) == 1


def test_value_counts_dict_keeps_categories_not_counts():
    series = pd.Series(["person", "person", "company"]).value_counts()
    assert _value_counts_dict(series) == {"person": 2, "company": 1}


def test_inspect_dataframe_reports_missing():
    info = inspect_dataframe(_raw_frame(), "test")
    assert info["rows"] == 5
    assert info["missing"]["published_date"] == 4


def _models() -> tuple[pd.DataFrame, pd.DataFrame]:
    base_a = [
        {
            "article_id": "a1",
            "model": "model-a",
            "status": "ok",
            "error": None,
            "subject": "Иван",
            "category": "person",
            "event_type": "boycott",
            "reason": "призывы",
            "tone": "negative",
            "is_cancellation": "yes",
            "confidence": 0.9,
            "evidence": "цитата",
        },
        {
            "article_id": "a5",
            "model": "model-a",
            "status": "ok",
            "error": None,
            "subject": "Компания",
            "category": "company",
            "event_type": "removal",
            "reason": "решение",
            "tone": "neutral",
            "is_cancellation": "no",
            "confidence": 0.7,
            "evidence": "цитата",
        },
        {
            "article_id": "a6",
            "model": "model-a",
            "status": "ok",
            "error": None,
            "subject": "Бренд",
            "category": "company",
            "event_type": "boycott",
            "reason": "бойкот",
            "tone": "negative",
            "is_cancellation": "yes",
            "confidence": 0.5,
            "evidence": "цитата",
        },
    ]
    base_b = [dict(row) for row in base_a]
    base_b[0].update(category="person", tone="neutral", is_cancellation="yes")
    base_b[1].update(category="organization", tone="neutral", is_cancellation="yes")
    base_b[2].update(status="error", category="unclear", tone="unclear", is_cancellation="uncertain", confidence=None)
    return pd.DataFrame(base_a), pd.DataFrame(base_b)


def test_merge_classifications_and_agreement():
    raw = pd.DataFrame(
        [
            {"article_id": "a1", "title": "A1", "url": "u1", "source": "s", "source_country": "US",
             "language": "English", "seen_date": "2026-12-01T00:00:00+00:00", "published_date": None,
             "published_date_source": "none", "search_case": "c", "search_query": "q",
             "article_text": "", "text_status": "title_only", "collected_at": "x"},
            {"article_id": "a5", "title": "A5", "url": "u5", "source": "s", "source_country": "US",
             "language": "English", "seen_date": "2026-12-01T00:00:00+00:00", "published_date": None,
             "published_date_source": "none", "search_case": "c", "search_query": "q",
             "article_text": "", "text_status": "title_only", "collected_at": "x"},
            {"article_id": "a6", "title": "A6", "url": "u6", "source": "s", "source_country": "US",
             "language": "English", "seen_date": "2026-12-01T00:00:00+00:00", "published_date": None,
             "published_date_source": "none", "search_case": "c", "search_query": "q",
             "article_text": "", "text_status": "title_only", "collected_at": "x"},
        ]
    )
    model_a, model_b = _models()
    final = merge_classifications(raw, model_a, model_b)
    statuses = final.set_index("article_id")["agreement_status"].to_dict()
    assert statuses["a1"] == "partial"  # совпали категория и признак отмены
    assert statuses["a5"] == "partial"  # совпала только тональность
    assert statuses["a6"] == "incomplete"

    summary = agreement_summary(final)
    assert summary["comparable_articles"] == 2
    assert summary["category_agreement_pct"] == 50.0
    assert summary["tone_agreement_pct"] == 50.0
    assert summary["cancellation_agreement_pct"] == 50.0
    assert summary["full_agreement_pct"] == 0.0


def test_analyze_returns_expected_statistics():
    raw = pd.DataFrame(
        [
            {"article_id": article_id, "title": f"Title {article_id}", "url": f"https://example.com/{article_id}",
             "source": "s", "source_country": "US", "language": "English",
             "seen_date": "2026-12-01T00:00:00+00:00", "published_date": None,
             "published_date_source": "none", "search_case": "c", "search_query": "q",
             "article_text": "", "text_status": "title_only", "collected_at": "x"}
            for article_id in ("a1", "a5", "a6")
        ]
    )
    model_a, model_b = _models()
    final = merge_classifications(raw, model_a, model_b)
    stats = analyze(final)
    assert stats["total_articles"] == 3
    assert stats["comparable_articles"] == 2
    assert "agreement" in stats
    assert stats["confidence"]["model_a_mean"] == 0.8
    assert stats["daily_counts"][0]["publications"] == 3


def test_save_outputs_writes_files(tmp_path: Path):
    raw = pd.DataFrame(
        [
            {"article_id": "a1", "title": "Title", "url": "u1", "source": "s", "source_country": "US",
             "language": "English", "seen_date": "2026-12-01T00:00:00+00:00", "published_date": None,
             "published_date_source": "none", "search_case": "c", "search_query": "q",
             "article_text": "", "text_status": "title_only", "collected_at": "x"}
        ]
    )
    model_a, model_b = _models()
    final = merge_classifications(raw, model_a.iloc[[0]], model_b.iloc[[0]])
    stats = analyze(final)
    data_dir = tmp_path / "data"
    reports_dir = tmp_path / "reports"
    save_outputs(final, stats, data_dir, reports_dir)
    assert (data_dir / "final_dataset.csv").exists()
    assert (reports_dir / "analytics_summary.json").exists()
    assert (reports_dir / "analytics_tables.md").exists()
    loaded = json.loads((reports_dir / "analytics_summary.json").read_text(encoding="utf-8"))
    assert loaded["total_articles"] == 1
