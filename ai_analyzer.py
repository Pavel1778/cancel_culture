"""Классификация публикаций двумя независимыми моделями через OpenRouter.

Ключ читается только из переменных окружения (.env). Модели задаются
в конфигурации MODEL_A / MODEL_B, а не в коде. Обе модели получают
одинаковые статьи и одинаковую инструкцию.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import requests

from cache import CACHE_ROOT, make_key, read_json, write_json

OPENROUTER_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
PROMPT_VERSION = "v1"

DEFAULT_MODEL_A = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"
DEFAULT_MODEL_B = "baidu/ernie-5.5-flash-preview:free"

CATEGORIES = [
    "person",
    "company",
    "organization",
    "media",
    "cultural_work",
    "government",
    "other",
    "unclear",
]
EVENT_TYPES = [
    "boycott",
    "dismissal",
    "removal",
    "public_apology",
    "backlash",
    "public_debate",
    "other",
    "unclear",
]
TONES = ["positive", "negative", "neutral", "unclear"]
CANCELLATION_VALUES = ["yes", "no", "uncertain"]

SYSTEM_PROMPT = """Ты — аналитик медиатекстов. Твоя задача — разметить одну новостную
публикацию по схеме исследования культуры отмены (cancel culture).

Культура отмены — это публичные коллективные действия против человека,
организации, бренда или произведения: призывы к бойкоту, отказу от
сотрудничества, исключению, отстранению, снятию с должности или удалению
из публичного пространства. Обычный негативный скандал, критика или
неприятная новость сами по себе культурой отмены НЕ являются. Для ответа
"yes" нужны явные признаки публичного бойкота, призывов к исключению,
прекращению сотрудничества или аналогичных общественных действий.

Если в тексте нет сведений, ставь null или "unclear"/"uncertain".
Не придумывай факты, которых нет в заголовке и тексте.

Отвечай ТОЛЬКО валидным JSON без пояснений и без markdown-разметки:
{
  "subject": "объект общественной реакции или null",
  "category": "person|company|organization|media|cultural_work|government|other|unclear",
  "event_type": "boycott|dismissal|removal|public_apology|backlash|public_debate|other|unclear",
  "reason": "краткая причина общественной реакции или null",
  "tone": "positive|negative|neutral|unclear",
  "is_cancellation": "yes|no|uncertain",
  "confidence": 0.0,
  "evidence": "короткая цитата или пересказ из текста, подтверждающий решение"
}"""


class AIError(RuntimeError):
    """Ошибка обращения к модели."""


class AIResponseError(AIError):
    """Модель вернула ответ, который не удалось привести к схеме."""


def get_model_config() -> tuple[str, str]:
    """Читает идентификаторы моделей из окружения с безопасными значениями по умолчанию."""
    return (
        os.getenv("MODEL_A", DEFAULT_MODEL_A).strip(),
        os.getenv("MODEL_B", DEFAULT_MODEL_B).strip(),
    )


def get_api_key() -> str | None:
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    return key or None


def _headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/educational-cancel-culture-project",
        "X-Title": "Cancel Culture Research Project",
    }


_MODEL_THROTTLE_LOCK = threading.Lock()
_MODEL_LAST_CALL: dict[str, float] = {}


def _throttle_model(model: str) -> None:
    """Не допускает слишком частых обращений к одной бесплатной модели."""
    interval = float(os.getenv("AI_MIN_INTERVAL", "3.0"))
    with _MODEL_THROTTLE_LOCK:
        wait = interval - (time.monotonic() - _MODEL_LAST_CALL.get(model, 0.0))
        if wait > 0:
            time.sleep(wait)
        _MODEL_LAST_CALL[model] = time.monotonic()


def list_available_models(api_key: str | None = None, timeout: int = 30) -> list[str]:
    """Возвращает все модели, доступные ключу на OpenRouter."""
    headers = _headers(api_key) if api_key else {}
    response = requests.get(f"{OPENROUTER_URL}/models", headers=headers, timeout=timeout)
    response.raise_for_status()
    data = response.json()
    return [item["id"] for item in data.get("data", []) if item.get("id")]


def list_free_models(api_key: str | None = None, timeout: int = 30) -> list[str]:
    """Возвращает фактически доступные бесплатные модели OpenRouter."""
    return [model for model in list_available_models(api_key, timeout) if model.endswith(":free")]


def ensure_model_available(model: str, api_key: str, timeout: int = 30) -> str:
    """Проверяет доступность модели и при необходимости подбирает запасную.

    Название с суффиксом :free не гарантирует доступность, поэтому список
    моделей запрашивается у OpenRouter непосредственно перед запуском.
    """
    try:
        available_models = list_available_models(api_key, timeout=timeout)
    except requests.RequestException as exc:
        print(f"[AI] Не удалось проверить список моделей: {exc}")
        return model
    if model in available_models:
        return model

    free_models = [item for item in available_models if item.endswith(":free")]
    print(f"[AI] Модель {model} недоступна, ищу замену среди бесплатных")
    preferred_fallbacks = [DEFAULT_MODEL_A, DEFAULT_MODEL_B, "google/gemma-4-26b-a4b-it:free"]
    for candidate in preferred_fallbacks:
        if candidate in free_models and candidate != model:
            print(f"[AI] Использую запасную модель {candidate}")
            return candidate
    if free_models:
        print(f"[AI] Использую первую доступную бесплатную модель {free_models[0]}")
        return free_models[0]
    raise AIError("На OpenRouter нет доступных бесплатных моделей")


def build_prompt(article: dict) -> str:
    """Формирует одинаковый для обеих моделей запрос по одной статье."""
    raw_text = article.get("article_text")
    text = raw_text.strip() if isinstance(raw_text, str) else ""
    if text:
        text_block = f"Текст статьи (фрагмент):\n{text[:3500]}"
    else:
        text_block = (
            "Полный текст недоступен. Используй только заголовок и метаданные; "
            "не делай вид, что текст прочитан."
        )
    return (
        f"Заголовок: {article.get('title', '')}\n"
        f"Источник: {article.get('source', '')}\n"
        f"Страна источника: {article.get('source_country') or 'не указана'}\n"
        f"Язык: {article.get('language') or 'не указан'}\n"
        f"Дата обнаружения в GDELT: {article.get('seen_date') or 'не указана'}\n"
        f"Исследуемый случай: {article.get('search_case', '')}\n\n"
        f"{text_block}\n\n"
        "Верни только JSON по заданной схеме."
    )


def _extract_json(text: str) -> dict:
    """Достаёт JSON из ответа модели, даже если тот обёрнут в ```json."""
    if not text or not text.strip():
        raise AIResponseError("Пустой ответ модели")
    cleaned = re.sub(r"```(?:json)?", "", text).strip().strip("`").strip()
    start = cleaned.find("{")
    if start == -1:
        raise AIResponseError(f"В ответе нет JSON: {cleaned[:200]}")
    try:
        obj, _ = json.JSONDecoder().raw_decode(cleaned[start:])
    except json.JSONDecodeError as exc:
        raise AIResponseError(f"Некорректный JSON: {cleaned[:200]}") from exc
    if isinstance(obj, list):
        dicts = [item for item in obj if isinstance(item, dict)]
        if len(dicts) == 1:
            return dicts[0]
        raise AIResponseError("JSON-ответ содержит массив вместо объекта")
    if not isinstance(obj, dict):
        raise AIResponseError("JSON-ответ не является объектом")
    return obj


def validate_classification(raw: dict) -> dict:
    """Приводит ответ модели к строгой схеме и проверяет допустимые значения."""
    def pick(value: Any, allowed: list[str], default: str) -> str:
        value = str(value).strip().lower() if value is not None else default
        return value if value in allowed else default

    subject = raw.get("subject")
    if subject is not None:
        subject = re.sub(r"\s+", " ", str(subject)).strip() or None

    reason = raw.get("reason")
    if reason is not None:
        reason = re.sub(r"\s+", " ", str(reason)).strip() or None

    evidence = raw.get("evidence")
    evidence = re.sub(r"\s+", " ", str(evidence)).strip()[:500] if evidence else ""

    try:
        confidence = float(raw.get("confidence"))
    except (TypeError, ValueError):
        confidence = None
    if confidence is not None:
        confidence = max(0.0, min(1.0, confidence))

    return {
        "subject": subject,
        "category": pick(raw.get("category"), CATEGORIES, "unclear"),
        "event_type": pick(raw.get("event_type"), EVENT_TYPES, "unclear"),
        "reason": reason,
        "tone": pick(raw.get("tone"), TONES, "unclear"),
        "is_cancellation": pick(raw.get("is_cancellation"), CANCELLATION_VALUES, "uncertain"),
        "confidence": confidence,
        "evidence": evidence,
    }


def _post_chat(model: str, prompt: str, api_key: str, timeout: int = 120) -> str:
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
        "max_tokens": 1200,
        "response_format": {"type": "json_object"},
    }
    last_error: Exception | None = None
    for attempt in range(6):
        try:
            _throttle_model(model)
            response = requests.post(
                f"{OPENROUTER_URL}/chat/completions",
                headers=_headers(api_key),
                json=payload,
                timeout=timeout,
            )
            if response.status_code == 429:
                wait = int(response.headers.get("Retry-After", "20"))
                raise AIError(f"HTTP 429, повтор через {wait} с")
            if response.status_code >= 500:
                raise AIError(f"HTTP {response.status_code}: {response.text[:200]}")
            if response.status_code == 400 and "response_format" in response.text:
                # Некоторые бесплатные модели не поддерживают json_object.
                payload.pop("response_format", None)
                raise AIError("Модель не поддерживает response_format, повтор без него")
            if response.status_code in {401, 402, 403, 404}:
                raise AIError(f"HTTP {response.status_code}: {response.text[:300]}")
            if response.status_code >= 400:
                raise AIError(f"HTTP {response.status_code}: {response.text[:300]}")
            data = response.json()
            if "error" in data:
                raise AIError(f"OpenRouter: {data['error']}")
            choices = data.get("choices") or []
            if not choices:
                raise AIError("В ответе нет choices")
            content = choices[0].get("message", {}).get("content")
            if not content:
                finish = choices[0].get("finish_reason")
                raise AIError(f"Пустой content (finish_reason={finish})")
            return content
        except (requests.RequestException, ValueError, AIError) as exc:
            last_error = exc
            if isinstance(exc, AIError) and any(
                marker in str(exc) for marker in ("HTTP 401", "HTTP 402", "HTTP 403", "HTTP 404")
            ):
                raise
            if attempt < 5:
                wait = 10 * (attempt + 1)
                if isinstance(last_error, AIError) and "429" in str(last_error):
                    wait = max(wait, 25)
                time.sleep(min(90, wait))
    raise AIError(f"Не удалось получить ответ модели {model}: {last_error}")


def classify_article(
    article: dict,
    model: str,
    api_key: str,
    cache_dir: Path = CACHE_ROOT / "ai",
    refresh: bool = False,
) -> dict:
    """Классифицирует одну статью с кэшированием по модели, тексту и версии промпта."""
    prompt = build_prompt(article)
    text_fingerprint = hashlib.sha1(
        (str(article.get("title", "")) + "\n" + str(article.get("article_text", ""))).encode("utf-8")
    ).hexdigest()
    key = make_key(PROMPT_VERSION, model, article.get("article_id"), text_fingerprint)
    model_dir = re.sub(r"[^a-zA-Z0-9_.-]+", "_", model)
    cache_file = cache_dir / model_dir / f"{key}.json"

    if not refresh:
        cached = read_json(cache_file)
        if cached is not None:
            return cached

    result = {
        "article_id": article.get("article_id"),
        "model": model,
        "status": "ok",
        "error": None,
        "classified_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "from_cache": False,
    }
    try:
        content = _post_chat(model, prompt, api_key)
        parsed = validate_classification(_extract_json(content))
        result.update(parsed)
        result["raw_response"] = content[:2000]
    except AIError as exc:
        result.update(
            {
                "status": "error",
                "error": str(exc)[:500],
                "subject": None,
                "category": "unclear",
                "event_type": "unclear",
                "reason": None,
                "tone": "unclear",
                "is_cancellation": "uncertain",
                "confidence": None,
                "evidence": "",
                "raw_response": "",
            }
        )
    if result["status"] == "ok":
        write_json(cache_file, result)
    return result


def classify_articles(
    articles: list[dict],
    model: str,
    api_key: str,
    max_workers: int = 2,
    refresh: bool = False,
) -> list[dict]:
    """Классифицирует набор статей одной моделью, сохраняя порядок."""
    results: list[dict] = []
    total = len(articles)
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(classify_article, article, model, api_key, refresh=refresh): article
            for article in articles
        }
        for index, future in enumerate(as_completed(futures), start=1):
            article = futures[future]
            try:
                results.append(future.result())
            except Exception as exc:  # сбой одной статьи не должен останавливать пакет
                results.append(
                    {
                        "article_id": article.get("article_id"),
                        "model": model,
                        "status": "error",
                        "error": f"Непредвиденная ошибка: {exc}"[:500],
                        "subject": None,
                        "category": "unclear",
                        "event_type": "unclear",
                        "reason": None,
                        "tone": "unclear",
                        "is_cancellation": "uncertain",
                        "confidence": None,
                        "evidence": "",
                    }
                )
            if index % 10 == 0 or index == total:
                print(f"[AI] {model}: {index}/{total}")
    order = {article["article_id"]: i for i, article in enumerate(articles)}
    results.sort(key=lambda item: order.get(item.get("article_id"), 10**9))
    return results


def interpret_results(summary: dict, model: str, api_key: str, timeout: int = 180) -> dict:
    """Просит модель интерпретировать готовую агрегированную статистику."""
    prompt = (
        "Ниже приведена агрегированная статистика исследования публикаций о культуре отмены. "
        "Числа уже посчитаны программой, менять и придумывать новые числа нельзя.\n\n"
        "Напиши по-русски аналитическую записку из 5–7 абзацев:\n"
        "1) что показывают данные;\n"
        "2) в чём сходятся и в чём расходятся две модели;\n"
        "3) какие закономерности видны, но не доказывают причинно-следственных связей;\n"
        "4) какие ограничения есть у исследования;\n"
        "5) предварительные выводы.\n\n"
        f"СТАТИСТИКА (JSON):\n{json.dumps(summary, ensure_ascii=False, indent=2)}"
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Ты помогаешь студенту интерпретировать результаты исследования. Опирайся только на переданные числа."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
        "max_tokens": 1400,
    }
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            response = requests.post(
                f"{OPENROUTER_URL}/chat/completions",
                headers=_headers(api_key),
                json=payload,
                timeout=timeout,
            )
            response.raise_for_status()
            data = response.json()
            content = data["choices"][0]["message"]["content"]
            return {"model": model, "prompt": prompt, "response": content, "status": "ok"}
        except (requests.RequestException, KeyError, ValueError) as exc:
            last_error = exc
            time.sleep(10 * (attempt + 1))
    return {
        "model": model,
        "prompt": prompt,
        "response": "",
        "status": "error",
        "error": str(last_error),
    }
