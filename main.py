"""Оркестратор проекта «Интеллектуальный анализ культуры отмены».

Запуск полного цикла:
    python main.py

Только сбор и первичная обработка (без обращения к ИИ):
    python main.py --skip-ai

Отдельные этапы:
    python main.py --stage collect
    python main.py --stage process
    python main.py --stage classify
    python main.py --stage analyze
    python main.py --stage interpret
    python main.py --stage docs
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CHARTS_DIR = BASE_DIR / "charts"
REPORTS_DIR = BASE_DIR / "reports"

RAW_PATH = DATA_DIR / "raw_articles.csv"
PROCESSED_PATH = DATA_DIR / "processed_articles.csv"
MODEL_A_PATH = DATA_DIR / "model_a.csv"
MODEL_B_PATH = DATA_DIR / "model_b.csv"
FINAL_PATH = DATA_DIR / "final_dataset.csv"

MODEL_COLUMNS = [
    "article_id",
    "model",
    "status",
    "error",
    "subject",
    "category",
    "event_type",
    "reason",
    "tone",
    "is_cancellation",
    "confidence",
    "evidence",
    "classified_at",
    "raw_response",
]


def _prepare_dirs() -> None:
    for directory in (DATA_DIR, CHARTS_DIR, REPORTS_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def stage_collect(refresh: bool = False, target_total: int = 100) -> pd.DataFrame:
    from gdelt_parser import collect_articles, enrich_with_text

    print("=" * 70)
    print("ЭТАП 1. Сбор публикаций через GDELT DOC API")
    print("=" * 70)
    articles = collect_articles(per_case=100, target_total=target_total, refresh=refresh)
    if not articles:
        raise RuntimeError("GDELT не вернул ни одной публикации. Повторите запуск позже.")
    print(f"[GDELT] Уникальных публикаций до загрузки текстов: {len(articles)}")
    articles = enrich_with_text(articles)
    collected_at = time.strftime("%Y-%m-%dT%H:%M:%S")
    for article in articles:
        article["collected_at"] = collected_at

    columns = [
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
    df = pd.DataFrame(articles)
    for column in columns:
        if column not in df.columns:
            df[column] = None
    df = df[columns]
    df.to_csv(RAW_PATH, index=False, encoding="utf-8-sig")
    print(f"[DATA] Сохранено: {RAW_PATH} ({len(df)} строк)")
    print(f"[DATA] Статусы текста: {df['text_status'].value_counts().to_dict()}")
    return df


def stage_process() -> pd.DataFrame:
    from analysis import clean_articles, inspect_dataframe

    print("=" * 70)
    print("ЭТАП 2. Первичная обработка данных (Pandas / NumPy)")
    print("=" * 70)
    raw = pd.read_csv(RAW_PATH)
    print(f"[PANDAS] Исходная таблица: {raw.shape[0]} строк, {raw.shape[1]} столбцов")
    info = inspect_dataframe(raw, "raw_articles")
    missing = {k: v for k, v in info["missing"].items() if v}
    print(f"[PANDAS] Пропуски: {missing}")
    cleaned, report = clean_articles(raw, language="English")
    cleaned.to_csv(PROCESSED_PATH, index=False, encoding="utf-8-sig")
    with (REPORTS_DIR / "cleaning_report.json").open("w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(f"[PANDAS] После очистки: {len(cleaned)} пригодных записей")
    print(f"[PANDAS] Отчёт об очистке: {report}")
    return cleaned


def _save_model_csv(results: list[dict], path: Path) -> pd.DataFrame:
    df = pd.DataFrame(results)
    for column in MODEL_COLUMNS:
        if column not in df.columns:
            df[column] = None
    df = df[MODEL_COLUMNS]
    df.to_csv(path, index=False, encoding="utf-8-sig")
    print(f"[AI] Сохранено: {path} ({len(df)} строк)")
    return df


def stage_classify(refresh: bool = False) -> bool:
    import ai_analyzer

    print("=" * 70)
    print("ЭТАП 3. Независимая классификация двумя моделями (OpenRouter)")
    print("=" * 70)
    api_key = ai_analyzer.get_api_key()
    if not api_key:
        print("[AI] OPENROUTER_API_KEY не найден. Сбор и обработка выполнены, классификация пропущена.")
        print("[AI] Добавьте ключ в .env и запустите: python main.py --stage classify")
        return False

    processed = pd.read_csv(PROCESSED_PATH)
    articles = processed.to_dict(orient="records")
    model_a, model_b = ai_analyzer.get_model_config()
    print(f"[AI] MODEL_A={model_a}")
    print(f"[AI] MODEL_B={model_b}")
    model_a = ai_analyzer.ensure_model_available(model_a, api_key)
    model_b = ai_analyzer.ensure_model_available(model_b, api_key)
    if model_a == model_b:
        raise RuntimeError("Модели A и B совпали. Укажите разные MODEL_A и MODEL_B в .env")
    print(f"[AI] Фактически используются: A={model_a}, B={model_b}")

    workers = int(os.getenv("AI_MAX_WORKERS", "2"))
    print(f"[AI] Классификация моделью A: {len(articles)} статей")
    results_a = ai_analyzer.classify_articles(articles, model_a, api_key, max_workers=workers, refresh=refresh)
    _save_model_csv(results_a, MODEL_A_PATH)

    print(f"[AI] Классификация моделью B: {len(articles)} статей")
    results_b = ai_analyzer.classify_articles(articles, model_b, api_key, max_workers=workers, refresh=refresh)
    _save_model_csv(results_b, MODEL_B_PATH)

    errors_a = sum(1 for row in results_a if row.get("status") != "ok")
    errors_b = sum(1 for row in results_b if row.get("status") != "ok")
    print(f"[AI] Ошибок: модель A — {errors_a}, модель B — {errors_b}")
    with (REPORTS_DIR / "model_run_info.json").open("w", encoding="utf-8") as fh:
        json.dump(
            {
                "model_a": model_a,
                "model_b": model_b,
                "articles": len(articles),
                "errors_model_a": errors_a,
                "errors_model_b": errors_b,
                "run_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            },
            fh,
            ensure_ascii=False,
            indent=2,
        )
    return True


def _write_ai_examples() -> None:
    """Сохраняет два реальных примера «запрос — ответ» для отчёта."""
    import ai_analyzer

    processed = pd.read_csv(PROCESSED_PATH).set_index("article_id")
    lines = ["# Примеры взаимодействия с моделями", ""]
    for label, path in (("Модель A", MODEL_A_PATH), ("Модель B", MODEL_B_PATH)):
        frame = pd.read_csv(path)
        ok = frame[frame["status"] == "ok"]
        if ok.empty:
            continue
        row = ok.iloc[0]
        article = processed.loc[row["article_id"]].to_dict()
        lines += [
            f"## {label}: `{row['model']}`",
            "",
            f"Статья: [{article['title']}]({article['url']})",
            "",
            "### Запрос",
            "",
            "```text",
            ai_analyzer.build_prompt(article)[:2000],
            "```",
            "",
            "### Ответ",
            "",
            "```json",
            str(row.get("raw_response") or "")[:1500],
            "```",
            "",
            "### Разобранный результат",
            "",
            f"- subject: {row.get('subject')}",
            f"- category: {row.get('category')}",
            f"- tone: {row.get('tone')}",
            f"- is_cancellation: {row.get('is_cancellation')}",
            f"- confidence: {row.get('confidence')}",
            "",
        ]
    (REPORTS_DIR / "ai_examples.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"[AI] Примеры взаимодействия: {REPORTS_DIR / 'ai_examples.md'}")


def stage_analyze() -> pd.DataFrame:
    from analysis import analyze, load_csv, merge_classifications, save_outputs
    from visualization import make_all_charts

    print("=" * 70)
    print("ЭТАП 4. Сравнение моделей, статистика и графики")
    print("=" * 70)
    raw = load_csv(PROCESSED_PATH)
    model_a = load_csv(MODEL_A_PATH)
    model_b = load_csv(MODEL_B_PATH)
    final = merge_classifications(raw, model_a, model_b)
    stats = analyze(final)
    save_outputs(final, stats, DATA_DIR, REPORTS_DIR)

    print(f"[ANALYSIS] Итоговый датасет: {len(final)} строк")
    agr = stats["agreement"]
    print(
        "[ANALYSIS] Согласие: категории {category_agreement_pct}%, "
        "тональность {tone_agreement_pct}%, отмена {cancellation_agreement_pct}%, "
        "полное {full_agreement_pct}%".format(**agr)
    )
    print(
        "[ANALYSIS] Культура отмены: модель A {cancellation_share_model_a_pct}%, "
        "модель B {cancellation_share_model_b_pct}%".format(**stats)
    )
    make_all_charts(final, stats, CHARTS_DIR)
    _write_ai_examples()
    return final


def stage_interpret() -> None:
    import ai_analyzer

    print("=" * 70)
    print("ЭТАП 5. ИИ-интерпретация агрегированных результатов")
    print("=" * 70)
    api_key = ai_analyzer.get_api_key()
    if not api_key:
        print("[AI] Ключ отсутствует, интерпретация пропущена.")
        return

    summary = json.loads((REPORTS_DIR / "analytics_summary.json").read_text(encoding="utf-8"))
    model_a, _ = ai_analyzer.get_model_config()
    model_a = ai_analyzer.ensure_model_available(model_a, api_key)
    result = ai_analyzer.interpret_results(summary, model_a, api_key)
    existing = REPORTS_DIR / "ai_interpretation.md"
    if result["status"] != "ok" and existing.exists():
        print(f"[AI] Интерпретация не получена ({result.get('error')}). Сохраняю предыдущий файл.")
        return
    if result["status"] == "ok":
        allowed = [float(value.replace(",", ".")) for value in re.findall(
            r"\d+(?:[.,]\d+)?", json.dumps(summary, ensure_ascii=False)
        )]
        mentioned = re.findall(r"(\d+(?:[.,]\d+)?)\s*%", result["response"])
        unsupported = [
            value
            for value in mentioned
            if not any(abs(float(value.replace(",", ".")) - allowed_value) < 0.05 for allowed_value in allowed)
        ]
        if unsupported:
            print(f"[AI] В ответе есть числа, которых нет в статистике: {unsupported}. Файл не перезаписываю.")
            return

    lines = [
        "# ИИ-интерпретация результатов",
        "",
        f"- Модель: `{result['model']}`",
        f"- Дата: {time.strftime('%Y-%m-%d %H:%M')}",
        f"- Статус: {result['status']}",
        "",
        "## Запрос к модели",
        "",
        "```text",
        result["prompt"],
        "```",
        "",
        "## Ответ модели",
        "",
        result["response"] if result["response"] else f"Ошибка: {result.get('error')}",
        "",
        "> Числовые показатели в ответе модели приведены только из переданной статистики;",
        "> интерпретация не является доказательством причинно-следственных связей.",
    ]
    (REPORTS_DIR / "ai_interpretation.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"[AI] Сохранено: {REPORTS_DIR / 'ai_interpretation.md'}")


def stage_gpt4_examples() -> None:
    """Два демонстрационных примера взаимодействия с GPT-4 (платный вызов, необязательный этап)."""
    import ai_analyzer
    from cache import CACHE_ROOT

    print("=" * 70)
    print("ОПЦИОНАЛЬНЫЙ ЭТАП. Примеры взаимодействия с GPT-4")
    print("=" * 70)
    api_key = ai_analyzer.get_api_key()
    if not api_key:
        print("[AI] Ключ отсутствует, примеры GPT-4 пропущены.")
        return
    if not MODEL_A_PATH.exists():
        print("[AI] Сначала выполните классификацию: python main.py --stage classify")
        return

    processed = pd.read_csv(PROCESSED_PATH).set_index("article_id")
    model_a = pd.read_csv(MODEL_A_PATH)
    picks = []
    for desired in ("yes", "no"):
        subset = model_a[(model_a["status"] == "ok") & (model_a["is_cancellation"] == desired)]
        if not subset.empty:
            picks.append(subset.iloc[0])
    if not picks:
        print("[AI] Нет корректных результатов модели A для выбора примеров.")
        return

    examples = []
    for row in picks:
        article = processed.loc[row["article_id"]].to_dict()
        result = ai_analyzer.classify_article(
            article, "openai/gpt-4", api_key, cache_dir=CACHE_ROOT / "ai"
        )
        examples.append(
            {
                "model": "openai/gpt-4",
                "article_id": row["article_id"],
                "title": article["title"],
                "url": article["url"],
                "prompt": ai_analyzer.build_prompt(article),
                "response": result.get("raw_response") or "",
                "parsed": {k: result.get(k) for k in (
                    "subject", "category", "event_type", "reason", "tone",
                    "is_cancellation", "confidence", "evidence",
                )},
                "status": result.get("status"),
                "error": result.get("error"),
                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
        )
        print(f"[AI] GPT-4: {article['title'][:70]} -> {result.get('status')}")
        if result.get("status") != "ok":
            print(f"[AI] Пропускаю пример: {result.get('error')}")
            examples.pop()
    if not examples:
        print("[AI] Примеры GPT-4 не созданы: нет доступных кредитов или модель недоступна.")
        return

    (REPORTS_DIR / "gpt4_examples.json").write_text(
        json.dumps(examples, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = ["# Примеры взаимодействия с GPT-4", ""]
    lines.append("Модель: `openai/gpt-4` (OpenRouter). Вызовы выполнены только для демонстрации "
                 "примеров; основная разметка корпуса выполнена бесплатными моделями.")
    for index, example in enumerate(examples, start=1):
        lines += [
            "",
            f"## Пример {index}. {example['title']}",
            "",
            f"URL: {example['url']}",
            "",
            "### Запрос",
            "",
            "```text",
            example["prompt"][:2500],
            "```",
            "",
            "### Ответ GPT-4",
            "",
            "```json",
            (example["response"] or example.get("error") or "")[:2000],
            "```",
            "",
            "### Разобранный результат",
            "",
            *[f"- {key}: {value}" for key, value in example["parsed"].items()],
        ]
    (REPORTS_DIR / "gpt4_examples.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"[AI] Сохранено: {REPORTS_DIR / 'gpt4_examples.md'}")


def stage_docs() -> None:
    from report_builder import build_all_documents

    print("=" * 70)
    print("ЭТАП 6. Отчёт, презентация и материалы для защиты")
    print("=" * 70)
    build_all_documents(BASE_DIR)


def main() -> int:
    parser = argparse.ArgumentParser(description="Анализ культуры отмены по публикациям GDELT")
    parser.add_argument("--skip-ai", action="store_true", help="Только сбор и обработка данных, без ИИ")
    parser.add_argument(
        "--stage",
        choices=["all", "collect", "process", "classify", "analyze", "interpret", "examples", "docs"],
        default="all",
        help="Выполнить отдельный этап",
    )
    parser.add_argument("--refresh", action="store_true", help="Игнорировать кэш GDELT и ИИ")
    parser.add_argument(
        "--reuse-raw",
        action="store_true",
        help="Не собирать данные заново, использовать готовый data/raw_articles.csv",
    )
    parser.add_argument("--limit", type=int, default=100, help="Целевое число уникальных публикаций")
    args = parser.parse_args()

    load_dotenv(BASE_DIR / ".env")
    _prepare_dirs()

    try:
        if args.stage in {"all", "collect"}:
            if args.reuse_raw and RAW_PATH.exists():
                print("[MAIN] --reuse-raw: сбор пропущен, используется существующий raw_articles.csv")
            else:
                stage_collect(refresh=args.refresh, target_total=args.limit)
        if args.stage in {"all", "process"}:
            stage_process()
        if args.stage == "all" and args.skip_ai:
            print("[MAIN] Режим --skip-ai: этапы ИИ, анализа и документов пропущены.")
            return 0
        if args.stage in {"all", "classify"}:
            ok = stage_classify(refresh=args.refresh)
            if not ok and args.stage == "all":
                return 0
        if args.stage in {"all", "analyze"}:
            stage_analyze()
        if args.stage in {"all", "interpret"}:
            stage_interpret()
        if args.stage == "examples":
            stage_gpt4_examples()
        if args.stage in {"all", "docs"}:
            stage_docs()
    except (FileNotFoundError, RuntimeError) as exc:
        print(f"[ОШИБКА] {exc}", file=sys.stderr)
        return 1
    print("=" * 70)
    print("ГОТОВО")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
