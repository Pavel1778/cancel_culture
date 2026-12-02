"""Обработка данных, сравнение моделей и статистический анализ.

Здесь сосредоточены все операции Pandas/NumPy: очистка, фильтрация,
сортировка, объединение таблиц, расчёт согласия и агрегированная статистика.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gdelt_parser import normalize_url

RAW_COLUMNS = [
    "article_id",
    "title",
    "url",
    "source",
    "source_country",
    "language",
    "seen_date",
    "published_date",
    "published_date_source",
    "search_case",
    "search_query",
    "article_text",
    "text_status",
    "collected_at",
]

CASE_LABELS = {
    "cancel_culture": "Общий дискурс («cancel culture»)",
    "boycott_calls": "Призывы к бойкоту",
    "public_exclusion": "Публичные исключения и отстранения",
}

MODEL_FIELDS = [
    "subject",
    "category",
    "event_type",
    "reason",
    "tone",
    "is_cancellation",
    "confidence",
    "evidence",
]


def load_csv(path: Path) -> pd.DataFrame:
    """Загружает CSV и сообщает, если файла нет."""
    if not Path(path).exists():
        raise FileNotFoundError(f"Файл не найден: {path}")
    return pd.read_csv(path)


def inspect_dataframe(df: pd.DataFrame, name: str = "dataset") -> dict:
    """Возвращает описание структуры таблицы для отчёта и логов."""
    info = {
        "name": name,
        "rows": int(len(df)),
        "columns": int(len(df.columns)),
        "dtypes": {col: str(dtype) for col, dtype in df.dtypes.items()},
        "missing": {col: int(df[col].isna().sum()) for col in df.columns},
    }
    return info


def clean_articles(df: pd.DataFrame, language: str = "English") -> tuple[pd.DataFrame, dict]:
    """Очищает исходный датасет, не изменяя файл raw_articles.csv.

    Возвращает очищенную копию и словарь с числом отброшенных записей
    на каждом шаге, чтобы эти потери можно было описать в отчёте.
    """
    report: dict[str, Any] = {"input_rows": int(len(df))}
    work = df.copy()

    work["title"] = work["title"].astype("string").fillna("").str.replace(r"\s+", " ", regex=True).str.strip()
    work["url"] = work["url"].astype("string").fillna("").map(normalize_url)
    work["source"] = work["source"].astype("string").fillna("").str.strip()
    work["language"] = work["language"].astype("string").fillna("").str.strip()
    work["search_case"] = work["search_case"].astype("string").fillna("").str.strip()

    before = len(work)
    work = work[work["title"].str.len() >= 10]
    report["dropped_short_title"] = int(before - len(work))

    before = len(work)
    work = work[work["url"].str.match(r"^https?://", na=False)]
    report["dropped_bad_url"] = int(before - len(work))

    before = len(work)
    work = work.drop_duplicates(subset=["url"], keep="first")
    report["dropped_duplicate_url"] = int(before - len(work))

    before = len(work)
    work = work.drop_duplicates(subset=["title", "source"], keep="first")
    report["dropped_duplicate_title_source"] = int(before - len(work))

    work["seen_date"] = pd.to_datetime(work["seen_date"], errors="coerce", utc=True)
    work["published_date"] = pd.to_datetime(work["published_date"], errors="coerce", utc=True)

    before = len(work)
    work = work[work["seen_date"].notna()]
    report["dropped_no_seen_date"] = int(before - len(work))

    work["seen_date_local"] = work["seen_date"].dt.tz_convert(None)
    work["seen_day"] = work["seen_date_local"].dt.date
    work["seen_week"] = work["seen_date_local"].dt.to_period("W").astype(str)
    work["title_length"] = work["title"].str.len()
    work["has_full_text"] = work["text_status"].isin(["full_text", "short_text"])

    if language:
        before = len(work)
        work = work[work["language"].str.casefold() == language.casefold()]
        report["dropped_other_language"] = int(before - len(work))
    else:
        report["dropped_other_language"] = 0

    work = work.sort_values("seen_date", ascending=True).reset_index(drop=True)
    report["output_rows"] = int(len(work))
    report["text_status_counts"] = {str(k): int(v) for k, v in work["text_status"].value_counts().items()}
    report["case_counts"] = {str(k): int(v) for k, v in work["search_case"].value_counts().items()}
    return work, report


def filter_articles(
    df: pd.DataFrame,
    case: str | None = None,
    source: str | None = None,
    min_date: str | None = None,
    max_date: str | None = None,
) -> pd.DataFrame:
    """Фильтрация по исследуемому случаю, источнику и периоду."""
    result = df
    if case:
        result = result[result["search_case"] == case]
    if source:
        result = result[result["source"] == source]
    if min_date:
        result = result[result["seen_date_local"] >= pd.Timestamp(min_date)]
    if max_date:
        result = result[result["seen_date_local"] <= pd.Timestamp(max_date)]
    return result.copy()


def merge_classifications(raw: pd.DataFrame, model_a: pd.DataFrame, model_b: pd.DataFrame) -> pd.DataFrame:
    """Объединяет исходные данные и разметку двух моделей в итоговый датасет."""
    base_columns = [c for c in RAW_COLUMNS if c in raw.columns]
    final = raw[base_columns].copy()

    a = model_a.rename(columns={field: f"a_{field}" for field in MODEL_FIELDS})
    b = model_b.rename(columns={field: f"b_{field}" for field in MODEL_FIELDS})
    a_keep = ["article_id", "status", "error"] + [f"a_{field}" for field in MODEL_FIELDS]
    b_keep = ["article_id", "status", "error"] + [f"b_{field}" for field in MODEL_FIELDS]
    a = a[[c for c in a_keep if c in a.columns]].rename(
        columns={"status": "a_status", "error": "a_error"}
    )
    b = b[[c for c in b_keep if c in b.columns]].rename(
        columns={"status": "b_status", "error": "b_error"}
    )

    final = final.merge(a, on="article_id", how="left").merge(b, on="article_id", how="left")

    if "seen_date" in final.columns:
        final["seen_date_local"] = pd.to_datetime(final["seen_date"], errors="coerce", utc=True).dt.tz_convert(None)
        final["seen_day"] = final["seen_date_local"].dt.date
        final["seen_week"] = final["seen_date_local"].dt.to_period("W").astype(str)

    both_ok = (final["a_status"] == "ok") & (final["b_status"] == "ok")
    final["category_match"] = both_ok & (final["a_category"] == final["b_category"])
    final["tone_match"] = both_ok & (final["a_tone"] == final["b_tone"])
    final["cancellation_match"] = both_ok & (
        final["a_is_cancellation"] == final["b_is_cancellation"]
    )

    def status(row: pd.Series) -> str:
        if not (row["a_status"] == "ok" and row["b_status"] == "ok"):
            return "incomplete"
        matches = int(row["category_match"]) + int(row["tone_match"]) + int(row["cancellation_match"])
        if matches == 3:
            return "full"
        if matches == 0:
            return "none"
        return "partial"

    final["agreement_status"] = final.apply(status, axis=1)

    def consensus(row: pd.Series) -> str:
        if not (row["a_status"] == "ok" and row["b_status"] == "ok"):
            return "нет данных"
        a_val, b_val = row["a_is_cancellation"], row["b_is_cancellation"]
        if a_val == b_val == "yes":
            return "yes (обе модели)"
        if a_val == b_val == "no":
            return "no (обе модели)"
        if "uncertain" in {a_val, b_val}:
            return "uncertain (есть сомнение)"
        return "расхождение"

    final["consensus_cancellation"] = final.apply(consensus, axis=1)
    final["consensus_category"] = np.where(
        final["category_match"], final["a_category"], "расхождение"
    )
    final["uncertain_flag"] = (
        (final["a_is_cancellation"] == "uncertain")
        | (final["b_is_cancellation"] == "uncertain")
        | (final["a_tone"] == "unclear")
        | (final["b_tone"] == "unclear")
    )
    return final


def _share(series: pd.Series, value: str) -> float:
    if len(series) == 0:
        return 0.0
    return float((series == value).sum() / len(series))


def agreement_summary(final: pd.DataFrame) -> dict:
    """Считает согласие моделей. Согласие не равно правильности ответа."""
    comparable = final[final["agreement_status"] != "incomplete"]
    n = int(len(comparable))
    if n == 0:
        return {
            "comparable_articles": 0,
            "category_agreement_pct": 0.0,
            "tone_agreement_pct": 0.0,
            "cancellation_agreement_pct": 0.0,
            "full_agreement_pct": 0.0,
            "partial_agreement_pct": 0.0,
            "no_agreement_pct": 0.0,
            "full_agreement_count": 0,
            "partial_agreement_count": 0,
            "no_agreement_count": 0,
        }
    return {
        "comparable_articles": n,
        "category_agreement_pct": round(float(np.mean(comparable["category_match"])) * 100, 1),
        "tone_agreement_pct": round(float(np.mean(comparable["tone_match"])) * 100, 1),
        "cancellation_agreement_pct": round(float(np.mean(comparable["cancellation_match"])) * 100, 1),
        "full_agreement_pct": round(_share(comparable["agreement_status"], "full") * 100, 1),
        "partial_agreement_pct": round(_share(comparable["agreement_status"], "partial") * 100, 1),
        "no_agreement_pct": round(_share(comparable["agreement_status"], "none") * 100, 1),
        "full_agreement_count": int((comparable["agreement_status"] == "full").sum()),
        "partial_agreement_count": int((comparable["agreement_status"] == "partial").sum()),
        "no_agreement_count": int((comparable["agreement_status"] == "none").sum()),
    }


def _value_counts_dict(series: pd.Series) -> dict[str, int]:
    return {str(k): int(v) for k, v in series.items()}


def analyze(final: pd.DataFrame) -> dict:
    """Основные аналитические операции над итоговым датасетом."""
    if "seen_day" not in final.columns:
        final = final.copy()
        final["seen_date_local"] = pd.to_datetime(final["seen_date"], errors="coerce", utc=True).dt.tz_convert(None)
        final["seen_day"] = final["seen_date_local"].dt.date
        final["seen_week"] = final["seen_date_local"].dt.to_period("W").astype(str)
    comparable = final[final["agreement_status"] != "incomplete"]
    conf_a = pd.to_numeric(comparable["a_confidence"], errors="coerce").dropna().to_numpy()
    conf_b = pd.to_numeric(comparable["b_confidence"], errors="coerce").dropna().to_numpy()

    daily = (
        final.groupby("seen_day", dropna=False)
        .size()
        .rename("publications")
        .reset_index()
        .sort_values("seen_day")
    )
    daily["seen_day"] = daily["seen_day"].astype(str)

    weekly = (
        final.groupby("seen_week").size().rename("publications").reset_index().sort_values("seen_week")
    )

    case_counts = final["search_case"].value_counts()
    category_a = comparable["a_category"].value_counts()
    category_b = comparable["b_category"].value_counts()
    tone_a = comparable["a_tone"].value_counts()
    tone_b = comparable["b_tone"].value_counts()

    cancellation_yes_a = int((comparable["a_is_cancellation"] == "yes").sum())
    cancellation_yes_b = int((comparable["b_is_cancellation"] == "yes").sum())
    both_yes = int(
        ((comparable["a_is_cancellation"] == "yes") & (comparable["b_is_cancellation"] == "yes")).sum()
    )

    source_counts = final["source"].value_counts().head(10)

    stats = {
        "total_articles": int(len(final)),
        "comparable_articles": int(len(comparable)),
        "incomplete_articles": int((final["agreement_status"] == "incomplete").sum()),
        "articles_by_case": {CASE_LABELS.get(k, k): int(v) for k, v in case_counts.items()},
        "text_status": _value_counts_dict(final["text_status"].value_counts()),
        "sources_unique": int(final["source"].nunique()),
        "countries_unique": int(final["source_country"].nunique()),
        "date_min": str(final["seen_date_local"].min()),
        "date_max": str(final["seen_date_local"].max()),
        "days_covered": int(final["seen_day"].nunique()),
        "daily_counts": daily.to_dict(orient="records"),
        "weekly_counts": weekly.to_dict(orient="records"),
        "category_distribution_model_a": _value_counts_dict(category_a),
        "category_distribution_model_b": _value_counts_dict(category_b),
        "tone_distribution_model_a": _value_counts_dict(tone_a),
        "tone_distribution_model_b": _value_counts_dict(tone_b),
        "cancellation_share_model_a_pct": round(cancellation_yes_a / max(1, len(comparable)) * 100, 1),
        "cancellation_share_model_b_pct": round(cancellation_yes_b / max(1, len(comparable)) * 100, 1),
        "cancellation_both_yes_pct": round(both_yes / max(1, len(comparable)) * 100, 1),
        "cancellation_yes_count_a": cancellation_yes_a,
        "cancellation_yes_count_b": cancellation_yes_b,
        "cancellation_both_yes_count": both_yes,
        "uncertain_articles": int(final["uncertain_flag"].sum()),
        "top_sources": {str(k): int(v) for k, v in source_counts.items()},
        "confidence": {
            "model_a_mean": round(float(np.mean(conf_a)), 3) if len(conf_a) else None,
            "model_b_mean": round(float(np.mean(conf_b)), 3) if len(conf_b) else None,
            "model_a_median": round(float(np.median(conf_a)), 3) if len(conf_a) else None,
            "model_b_median": round(float(np.median(conf_b)), 3) if len(conf_b) else None,
            "model_a_std": round(float(np.std(conf_a)), 3) if len(conf_a) else None,
            "model_b_std": round(float(np.std(conf_b)), 3) if len(conf_b) else None,
            "model_a_p25_p75": [round(float(x), 3) for x in np.percentile(conf_a, [25, 75])] if len(conf_a) else None,
            "model_b_p25_p75": [round(float(x), 3) for x in np.percentile(conf_b, [25, 75])] if len(conf_b) else None,
        },
        "agreement": agreement_summary(final),
    }
    return stats


def build_markdown_tables(stats: dict) -> str:
    """Формирует markdown-таблицы с фактическими числами для отчёта."""
    lines = ["# Сводные таблицы анализа", ""]
    lines += ["## Публикации по исследуемым случаям", "", "| Случай | Публикаций |", "|---|---:|"]
    for case, count in stats["articles_by_case"].items():
        lines.append(f"| {case} | {count} |")

    lines += ["", "## Распределение категорий", "", "| Категория | Модель A | Модель B |", "|---|---:|---:|"]
    categories = sorted(
        set(stats["category_distribution_model_a"]) | set(stats["category_distribution_model_b"])
    )
    for category in categories:
        a = stats["category_distribution_model_a"].get(category, 0)
        b = stats["category_distribution_model_b"].get(category, 0)
        lines.append(f"| {category} | {a} | {b} |")

    lines += ["", "## Тональность", "", "| Тональность | Модель A | Модель B |", "|---|---:|---:|"]
    for tone in ["positive", "negative", "neutral", "unclear"]:
        a = stats["tone_distribution_model_a"].get(tone, 0)
        b = stats["tone_distribution_model_b"].get(tone, 0)
        lines.append(f"| {tone} | {a} | {b} |")

    agr = stats["agreement"]
    lines += [
        "",
        "## Согласие моделей",
        "",
        "| Показатель | Значение |",
        "|---|---:|",
        f"| Сопоставимых статей | {agr['comparable_articles']} |",
        f"| Совпадение категорий | {agr['category_agreement_pct']}% |",
        f"| Совпадение тональности | {agr['tone_agreement_pct']}% |",
        f"| Совпадение признака отмены | {agr['cancellation_agreement_pct']}% |",
        f"| Полное согласие (3 из 3) | {agr['full_agreement_pct']}% |",
        f"| Частичное согласие | {agr['partial_agreement_pct']}% |",
        f"| Полное расхождение | {agr['no_agreement_pct']}% |",
        "",
        "## Динамика по дням",
        "",
        "| Дата обнаружения | Публикаций |",
        "|---|---:|",
    ]
    for row in stats["daily_counts"]:
        lines.append(f"| {row['seen_day']} | {row['publications']} |")
    return "\n".join(lines) + "\n"


def save_outputs(final: pd.DataFrame, stats: dict, data_dir: Path, reports_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)
    final.to_csv(data_dir / "final_dataset.csv", index=False, encoding="utf-8-sig")
    with (reports_dir / "analytics_summary.json").open("w", encoding="utf-8") as fh:
        json.dump(stats, fh, ensure_ascii=False, indent=2)
    (reports_dir / "analytics_tables.md").write_text(build_markdown_tables(stats), encoding="utf-8")
