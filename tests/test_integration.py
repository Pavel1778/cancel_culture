"""Интеграционные проверки готового проекта на реальных файлах.

Тесты пропускаются, пока соответствующие файлы не созданы первым запуском.
"""
import json
from pathlib import Path

import pandas as pd
import pytest

from analysis import analyze, merge_classifications

BASE = Path(__file__).resolve().parents[1]
DATA = BASE / "data"
REPORTS = BASE / "reports"
CHARTS = BASE / "charts"

pytestmark = pytest.mark.skipif(
    not (DATA / "final_dataset.csv").exists(),
    reason="Итоговые файлы ещё не созданы: выполните python main.py",
)


def test_raw_dataset_is_intact_and_unique():
    raw = pd.read_csv(DATA / "raw_articles.csv")
    assert len(raw) >= 50
    assert raw["url"].is_unique
    assert {"title", "url", "seen_date", "search_case", "text_status"}.issubset(raw.columns)
    assert raw["article_id"].is_unique


def test_final_dataset_matches_processed_and_models():
    processed = pd.read_csv(DATA / "processed_articles.csv")
    final = pd.read_csv(DATA / "final_dataset.csv")
    model_a = pd.read_csv(DATA / "model_a.csv")
    model_b = pd.read_csv(DATA / "model_b.csv")
    assert len(final) == len(processed)
    assert final["url"].is_unique
    assert len(model_a) == len(processed)
    assert len(model_b) == len(processed)
    assert final["a_status"].notna().all()
    assert final["b_status"].notna().all()


def test_saved_statistics_reproducible():
    processed = pd.read_csv(DATA / "processed_articles.csv")
    final = pd.read_csv(DATA / "final_dataset.csv")
    model_a = pd.read_csv(DATA / "model_a.csv")
    model_b = pd.read_csv(DATA / "model_b.csv")
    recalculated = analyze(merge_classifications(processed, model_a, model_b))
    saved = json.loads((REPORTS / "analytics_summary.json").read_text(encoding="utf-8"))
    assert recalculated["agreement"] == saved["agreement"]
    assert recalculated["total_articles"] == saved["total_articles"]


def test_charts_and_reports_exist():
    for name in (
        "01_dynamics.png",
        "02_categories.png",
        "03_model_agreement.png",
        "04_tone.png",
        "05_cancellation.png",
        "06_confidence.png",
    ):
        path = CHARTS / name
        assert path.exists() and path.stat().st_size > 5000
    for name in ("report.docx", "presentation.pptx", "defense_notes.docx", "possible_questions.docx"):
        path = BASE / name
        assert path.exists() and path.stat().st_size > 10000
