# AGENTS.md — память проекта

## Назначение
Учебный аналитический проект: GDELT DOC API → Pandas/NumPy → две модели OpenRouter → сравнение → Matplotlib → DOCX/PPTX.

## Команды
- Полный цикл: `python main.py`
- Без ИИ: `python main.py --skip-ai`
- Этапы: `--stage collect|process|classify|analyze|interpret|docs`
- Тесты: `python -m pytest -q`

## Важные особенности
- GDELT отдаёт `seendate` (дата обнаружения), а не дату публикации. Не подменять `seen_date` на `published_date`.
- `data/raw_articles.csv` — исходник, не перезаписывать при классификации/анализе.
- Кэш: `cache/gdelt/` и `cache/ai/`; ключ включает все параметры запроса и хеш текста.
- Ошибки моделей не кэшируются, чтобы повторный запуск мог исправить сбой.
- Модели по умолчанию: `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`, `baidu/ernie-5.5-flash-preview:free`.
- В отчёте нельзя называть использованные модели GPT-4.
- Графики: DejaVu Sans, dpi=200, кириллица обязательна.
- Документы собираются из `data/*.csv`, `reports/analytics_summary.json`, `charts/*.png`.

## Ограничения среды
- GDELT часто отвечает HTTP 429 при частых запросах; успешные ответы кэшируются.
- Бесплатные модели могут быть недоступны или менять лимиты.
