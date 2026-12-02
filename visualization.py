"""Визуализация результатов с помощью Matplotlib.

Все графики строятся только по фактическим данным из final_dataset.csv.
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

PALETTE = {
    "a": "#1F4E5F",
    "b": "#E0A458",
    "accent": "#B5524A",
    "muted": "#7A8B8F",
    "grid": "#DCE3E5",
    "text": "#22313A",
}

CATEGORY_LABELS = {
    "person": "Персона",
    "company": "Компания",
    "organization": "Организация",
    "media": "СМИ",
    "cultural_work": "Произведение",
    "government": "Государство",
    "other": "Другое",
    "unclear": "Неясно",
}
TONE_LABELS = {
    "positive": "Позитивная",
    "negative": "Негативная",
    "neutral": "Нейтральная",
    "unclear": "Неясно",
}


def configure_style() -> None:
    """Единый стиль и шрифт с поддержкой кириллицы."""
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 11,
            "axes.titlesize": 14,
            "axes.titleweight": "bold",
            "axes.labelsize": 11,
            "axes.edgecolor": PALETTE["muted"],
            "axes.linewidth": 0.8,
            "axes.grid": True,
            "grid.color": PALETTE["grid"],
            "grid.linewidth": 0.7,
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "savefig.facecolor": "white",
            "axes.unicode_minus": False,
        }
    )


def _save(fig: plt.Figure, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_dynamics(final: pd.DataFrame, path: Path) -> Path:
    """Линейный график динамики публикаций по дате обнаружения в GDELT."""
    daily = (
        final.groupby(final["seen_date_local"].dt.date)
        .size()
        .rename("count")
        .reset_index()
        .rename(columns={"seen_date_local": "day"})
    )
    daily["day"] = pd.to_datetime(daily["day"])
    daily = daily.sort_values("day")

    full_range = pd.date_range(daily["day"].min(), daily["day"].max(), freq="D")
    counts = daily.set_index("day")["count"].reindex(full_range, fill_value=0)
    rolling = counts.rolling(window=3, min_periods=1).mean()

    fig, ax = plt.subplots(figsize=(10.5, 5.6))
    ax.plot(counts.index, counts.values, color=PALETTE["a"], linewidth=1.8, marker="o", markersize=4, label="Публикаций в день")
    ax.plot(
        rolling.index,
        rolling.values,
        color=PALETTE["accent"],
        linewidth=2.2,
        linestyle="--",
        label="Скользящее среднее (3 дня)",
    )
    ax.set_title("Динамика публикаций по дате обнаружения в GDELT")
    ax.set_xlabel("Дата обнаружения публикации")
    ax.set_ylabel("Количество публикаций")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))
    ax.xaxis.set_major_locator(mdates.AutoDateLocator())
    ax.legend(frameon=False, loc="upper left")
    ax.text(
        0.99,
        0.95,
        f"Всего публикаций: {int(counts.sum())}",
        transform=ax.transAxes,
        ha="right",
        va="top",
        fontsize=9,
        color=PALETTE["muted"],
    )
    fig.autofmt_xdate(rotation=0, ha="center")
    return _save(fig, path)


def plot_categories(final: pd.DataFrame, path: Path) -> Path:
    """Столбчатая диаграмма распределения категорий по двум моделям."""
    comparable = final[final["agreement_status"] != "incomplete"]
    categories = [c for c in CATEGORY_LABELS if c in set(comparable["a_category"]) | set(comparable["b_category"])]
    counts_a = comparable["a_category"].value_counts().reindex(categories, fill_value=0)
    counts_b = comparable["b_category"].value_counts().reindex(categories, fill_value=0)

    y = np.arange(len(categories))
    height = 0.36
    fig, ax = plt.subplots(figsize=(10, 6))
    bars_a = ax.barh(y - height / 2, counts_a.values, height, color=PALETTE["a"], label="Модель A")
    bars_b = ax.barh(y + height / 2, counts_b.values, height, color=PALETTE["b"], label="Модель B")
    ax.set_yticks(y, [CATEGORY_LABELS[c] for c in categories])
    ax.invert_yaxis()
    ax.set_title("Распределение категорий объектов общественной реакции")
    ax.set_xlabel("Количество публикаций")
    ax.set_ylabel("Категория объекта")
    ax.grid(axis="y", visible=False)
    ax.legend(frameon=False, loc="lower right")
    for bars in (bars_a, bars_b):
        for bar in bars:
            width = bar.get_width()
            if width:
                ax.annotate(
                    f"{int(width)}",
                    xy=(width, bar.get_y() + bar.get_height() / 2),
                    xytext=(3, 0),
                    textcoords="offset points",
                    va="center",
                    fontsize=8,
                    color=PALETTE["text"],
                )
    return _save(fig, path)


def plot_agreement(stats: dict, path: Path) -> Path:
    """Диаграмма согласия двух моделей по трём признакам и в целом."""
    agr = stats["agreement"]
    labels = ["Категория", "Тональность", "Признак отмены", "Полное согласие"]
    values = [
        agr["category_agreement_pct"],
        agr["tone_agreement_pct"],
        agr["cancellation_agreement_pct"],
        agr["full_agreement_pct"],
    ]
    colors = [PALETTE["a"], PALETTE["a"], PALETTE["a"], PALETTE["accent"]]
    fig, ax = plt.subplots(figsize=(9.5, 5.6))
    bars = ax.bar(labels, values, color=colors, width=0.58)
    ax.set_ylim(0, 105)
    ax.set_title("Согласие двух моделей по результатам классификации")
    ax.set_ylabel("Доля совпадений, %")
    ax.set_xlabel("Сравниваемый признак")
    ax.grid(axis="x", visible=False)
    for bar, value in zip(bars, values):
        ax.annotate(
            f"{value:.1f}%",
            xy=(bar.get_x() + bar.get_width() / 2, value),
            xytext=(0, 4),
            textcoords="offset points",
            ha="center",
            fontsize=10,
            fontweight="bold",
            color=PALETTE["text"],
        )
    ax.text(
        0.99,
        0.93,
        f"Сопоставимых статей: {agr['comparable_articles']}",
        transform=ax.transAxes,
        ha="right",
        va="top",
        fontsize=9,
        color=PALETTE["muted"],
    )
    return _save(fig, path)


def plot_tones(final: pd.DataFrame, path: Path) -> Path:
    """Сравнение распределения тональности у двух моделей."""
    comparable = final[final["agreement_status"] != "incomplete"]
    tones = ["positive", "negative", "neutral", "unclear"]
    counts_a = comparable["a_tone"].value_counts().reindex(tones, fill_value=0)
    counts_b = comparable["b_tone"].value_counts().reindex(tones, fill_value=0)

    x = np.arange(len(tones))
    width = 0.36
    fig, ax = plt.subplots(figsize=(9.5, 5.6))
    ax.bar(x - width / 2, counts_a.values, width, color=PALETTE["a"], label="Модель A")
    ax.bar(x + width / 2, counts_b.values, width, color=PALETTE["b"], label="Модель B")
    ax.set_xticks(x, [TONE_LABELS[t] for t in tones])
    ax.set_title("Распределение тональности публикаций")
    ax.set_xlabel("Тональность")
    ax.set_ylabel("Количество публикаций")
    ax.grid(axis="x", visible=False)
    ax.legend(frameon=False)
    return _save(fig, path)


def plot_cancellation(final: pd.DataFrame, path: Path) -> Path:
    """Доля публикаций, отнесённых каждой моделью к культуре отмены."""
    comparable = final[final["agreement_status"] != "incomplete"]
    values = ["yes", "no", "uncertain"]
    labels = ["Культура отмены", "Не относится", "Неопределённо"]
    counts_a = comparable["a_is_cancellation"].value_counts().reindex(values, fill_value=0)
    counts_b = comparable["b_is_cancellation"].value_counts().reindex(values, fill_value=0)

    x = np.arange(len(values))
    width = 0.36
    fig, ax = plt.subplots(figsize=(9.5, 5.6))
    bars_a = ax.bar(x - width / 2, counts_a.values, width, color=PALETTE["a"], label="Модель A")
    bars_b = ax.bar(x + width / 2, counts_b.values, width, color=PALETTE["b"], label="Модель B")
    ax.set_xticks(x, labels)
    ax.set_title("Классификация публикаций как культуры отмены")
    ax.set_xlabel("Решение модели")
    ax.set_ylabel("Количество публикаций")
    ax.grid(axis="x", visible=False)
    ax.legend(frameon=False)
    for bars in (bars_a, bars_b):
        for bar in bars:
            height = bar.get_height()
            ax.annotate(
                f"{int(height)}",
                xy=(bar.get_x() + bar.get_width() / 2, height),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                fontsize=9,
            )
    return _save(fig, path)


def plot_confidence(final: pd.DataFrame, path: Path) -> Path:
    """Гистограмма уверенности моделей — показывает разброс самооценки."""
    comparable = final[final["agreement_status"] != "incomplete"]
    conf_a = pd.to_numeric(comparable["a_confidence"], errors="coerce").dropna().to_numpy()
    conf_b = pd.to_numeric(comparable["b_confidence"], errors="coerce").dropna().to_numpy()
    bins = np.linspace(0, 1, 11)
    fig, ax = plt.subplots(figsize=(9.5, 5.4))
    ax.hist(conf_a, bins=bins, alpha=0.65, color=PALETTE["a"], label="Модель A", edgecolor="white")
    ax.hist(conf_b, bins=bins, alpha=0.65, color=PALETTE["b"], label="Модель B", edgecolor="white")
    ax.set_title("Распределение уверенности моделей")
    ax.set_xlabel("Заявленная уверенность (0–1)")
    ax.set_ylabel("Количество публикаций")
    ax.set_xlim(0, 1)
    ax.legend(frameon=False)
    return _save(fig, path)


def make_all_charts(final: pd.DataFrame, stats: dict, charts_dir: Path) -> list[Path]:
    """Строит полный набор графиков и возвращает пути к файлам."""
    configure_style()
    charts_dir.mkdir(parents=True, exist_ok=True)
    paths = [
        plot_dynamics(final, charts_dir / "01_dynamics.png"),
        plot_categories(final, charts_dir / "02_categories.png"),
        plot_agreement(stats, charts_dir / "03_model_agreement.png"),
        plot_tones(final, charts_dir / "04_tone.png"),
        plot_cancellation(final, charts_dir / "05_cancellation.png"),
        plot_confidence(final, charts_dir / "06_confidence.png"),
    ]
    for path in paths:
        print(f"[CHART] {path}")
    return paths
