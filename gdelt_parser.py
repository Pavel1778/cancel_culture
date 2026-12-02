"""Сбор новостных публикаций через бесплатный GDELT DOC 2.0 API.

Модуль не требует API-ключа. GDELT ограничивает частоту запросов
(не чаще одного запроса примерно в 5 секунд), поэтому запросы выполняются
последовательно с паузой, а результаты кэшируются.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse, urlunparse

import requests
from bs4 import BeautifulSoup

from cache import CACHE_ROOT, make_key, read_json, write_json

GDELT_ENDPOINT = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_MIN_INTERVAL = 20.0  # щадящая пауза: GDELT отвечает 429 при частых запросах
DEFAULT_TIMEOUT = 30
USER_AGENT = (
    "Mozilla/5.0 (compatible; StudentResearchBot/1.0; "
    "+educational-project; contact: student@example.com)"
)

# Три исследуемых случая: общий дискурс, призывы к бойкоту и публичные
# исключения/отстранения. Формулировки подобраны так, чтобы GDELT возвращал
# материалы именно о публичной реакции, а не о любых негативных новостях.
SEARCH_CASES: dict[str, str] = {
    "cancel_culture": '"cancel culture"',
    "boycott_calls": '("calls to boycott" OR "boycott calls" OR "urged to boycott")',
    "public_exclusion": '("fired over comments" OR "removed over comments" OR "stripped of title")',
}

_RATE_LOCK = threading.Lock()
_LAST_REQUEST_TS = 0.0


class GdeltError(RuntimeError):
    """Ошибка получения данных от GDELT."""


def _throttle() -> None:
    """Гарантирует паузу между запросами к GDELT."""
    global _LAST_REQUEST_TS
    with _RATE_LOCK:
        wait = GDELT_MIN_INTERVAL - (time.monotonic() - _LAST_REQUEST_TS)
        if wait > 0:
            time.sleep(wait)
        _LAST_REQUEST_TS = time.monotonic()


def build_query_params(
    query: str,
    max_records: int = 100,
    timespan: str | None = "3m",
    start_datetime: str | None = None,
    end_datetime: str | None = None,
) -> dict[str, str]:
    """Собирает параметры запроса GDELT. Вынесено отдельно для тестов."""
    params = {
        "query": query,
        "mode": "artlist",
        "maxrecords": str(max_records),
        "format": "json",
        "sort": "datedesc",
    }
    if start_datetime:
        params["startdatetime"] = start_datetime
    if end_datetime:
        params["enddatetime"] = end_datetime
    if timespan and not start_datetime:
        params["timespan"] = timespan
    return params


def _parse_seen_date(value: str | None) -> str | None:
    """GDELT отдаёт дату обнаружения в формате 20261202T063000Z."""
    if not value:
        return None
    try:
        dt = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        return dt.isoformat()
    except ValueError:
        return None


def normalize_url(url: str) -> str:
    """Убирает фрагменты и utm-метки, чтобы одинаковые ссылки не дублировались."""
    if not url:
        return ""
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    netloc = parsed.netloc.lower().removeprefix("www.")
    query_parts = [
        part
        for part in parsed.query.split("&")
        if part and not part.lower().startswith(("utm_", "fbclid", "gclid"))
    ]
    path = parsed.path.rstrip("/") or "/"
    return urlunparse((parsed.scheme, netloc, path, "", "&".join(query_parts), ""))


def article_id_for(url: str) -> str:
    return "art_" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]


def parse_gdelt_response(payload: str | bytes | dict) -> list[dict]:
    """Разбирает ответ GDELT и приводит его к единому виду.

    GDELT иногда отвечает текстом об ограничении частоты с кодом 200,
    поэтому ошибки разбираются явно, а не маскируются пустым списком.
    """
    if isinstance(payload, (str, bytes)):
        text = payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else payload
        text = text.strip()
        if not text:
            raise GdeltError("GDELT вернул пустой ответ")
        try:
            data = json.loads(text)
        except ValueError as exc:
            snippet = re.sub(r"\s+", " ", text)[:300]
            raise GdeltError(f"GDELT вернул не-JSON ответ: {snippet}") from exc
    else:
        data = payload

    if not isinstance(data, dict):
        raise GdeltError("Неожиданная структура ответа GDELT")
    articles = data.get("articles")
    if articles is None:
        # Пустой результат GDELT отдаёт как {} — это не ошибка.
        return []
    if not isinstance(articles, list):
        raise GdeltError("Поле articles имеет неверный тип")

    normalized: list[dict] = []
    for item in articles:
        if not isinstance(item, dict):
            continue
        url = normalize_url(item.get("url") or item.get("url_mobile") or "")
        title = re.sub(r"\s+", " ", (item.get("title") or "")).strip()
        if not url or not title:
            continue
        normalized.append(
            {
                "article_id": article_id_for(url),
                "title": title,
                "url": url,
                "source": (item.get("domain") or urlparse(url).netloc).strip(),
                "source_country": (item.get("sourcecountry") or "").strip() or None,
                "language": (item.get("language") or "").strip() or None,
                "seen_date": _parse_seen_date(item.get("seendate")),
                "published_date": None,
                "published_date_source": "none",
                "social_image": item.get("socialimage") or None,
            }
        )
    return normalized


def fetch_gdelt(
    query: str,
    max_records: int = 100,
    timespan: str | None = "3m",
    cache_dir: Path = CACHE_ROOT / "gdelt",
    refresh: bool = False,
    session: requests.Session | None = None,
) -> list[dict]:
    """Запрашивает GDELT с кэшированием и повтором при временных сбоях."""
    params = build_query_params(query, max_records=max_records, timespan=timespan)
    cache_file = cache_dir / f"{make_key(GDELT_ENDPOINT, params)}.json"

    if not refresh:
        cached = read_json(cache_file, max_age_seconds=24 * 3600)
        if cached is not None:
            return cached

    http = session or requests.Session()
    http.headers.update({"User-Agent": USER_AGENT})
    last_error: Exception | None = None

    for attempt in range(3):
        _throttle()
        try:
            response = http.get(GDELT_ENDPOINT, params=params, timeout=DEFAULT_TIMEOUT)
            if response.status_code == 429:
                raise GdeltError("GDELT: превышен лимит запросов (HTTP 429)")
            response.raise_for_status()
            articles = parse_gdelt_response(response.content)
            write_json(cache_file, articles)
            return articles
        except (requests.RequestException, GdeltError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(45 * (attempt + 1))
    raise GdeltError(f"Не удалось получить данные GDELT по запросу {query!r}: {last_error}")


def deduplicate_articles(articles: Iterable[dict]) -> list[dict]:
    """Удаляет повторы по нормализованному URL, сохраняя первое вхождение."""
    seen: set[str] = set()
    unique: list[dict] = []
    for article in articles:
        url = normalize_url(article.get("url", ""))
        if not url or url in seen:
            continue
        seen.add(url)
        article = dict(article)
        article["url"] = url
        unique.append(article)
    return unique


def collect_articles(
    cases: dict[str, str] | None = None,
    per_case: int = 100,
    target_total: int = 100,
    refresh: bool = False,
) -> list[dict]:
    """Собирает публикации по нескольким случаям и удаляет дубликаты."""
    cases = cases or SEARCH_CASES
    collected: list[dict] = []
    for case_name, query in cases.items():
        print(f"[GDELT] Запрос «{case_name}»: {query}")
        try:
            articles = fetch_gdelt(query, max_records=per_case, refresh=refresh)
        except GdeltError as exc:
            print(f"[GDELT] Ошибка: {exc}")
            continue
        for article in articles:
            article["search_case"] = case_name
            article["search_query"] = query
        collected.extend(articles)
        print(f"[GDELT] Получено {len(articles)} записей")

    unique = deduplicate_articles(collected)
    # Ограничиваем итог, но сохраняем пропорции между случаями.
    if len(unique) > target_total:
        per_case_cap = max(1, target_total // max(1, len(cases)))
        balanced: list[dict] = []
        counts: dict[str, int] = {}
        for article in unique:
            case = article.get("search_case", "")
            if counts.get(case, 0) >= per_case_cap:
                continue
            counts[case] = counts.get(case, 0) + 1
            balanced.append(article)
        chosen = {article["article_id"] for article in balanced}
        for article in unique:
            if len(balanced) >= target_total:
                break
            if article["article_id"] not in chosen:
                balanced.append(article)
                chosen.add(article["article_id"])
        unique = balanced[:target_total]
    return unique


def _extract_published_date(soup: BeautifulSoup) -> str | None:
    """Пытается взять дату публикации из метаданных страницы, если она есть."""
    candidates = [
        ("meta", {"property": "article:published_time"}),
        ("meta", {"property": "og:published_time"}),
        ("meta", {"name": "publish-date"}),
        ("meta", {"name": "date"}),
        ("meta", {"itemprop": "datePublished"}),
    ]
    for tag_name, attrs in candidates:
        tag = soup.find(tag_name, attrs=attrs)
        if tag and tag.get("content"):
            raw = tag["content"].strip()
            try:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.isoformat()
            except ValueError:
                continue
    for script in soup.find_all("script", type="application/ld+json"):
        text = script.string or ""
        match = re.search(r'"datePublished"\s*:\s*"([^"]+)"', text)
        if match:
            try:
                dt = datetime.fromisoformat(match.group(1).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.isoformat()
            except ValueError:
                continue
    return None


def fetch_article_text(url: str, timeout: int = 12) -> dict:
    """Загружает доступный текст страницы. Не обходит paywall и авторизацию."""
    result = {
        "article_text": "",
        "text_status": "not_requested",
        "published_date": None,
        "published_date_source": "none",
    }
    normalized = normalize_url(url)
    if not normalized:
        result["text_status"] = "invalid_url"
        return result

    try:
        response = requests.get(
            normalized,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en;q=0.8,ru;q=0.6"},
            timeout=timeout,
            allow_redirects=True,
        )
    except requests.Timeout:
        result["text_status"] = "timeout"
        return result
    except requests.RequestException:
        result["text_status"] = "connection_error"
        return result

    if response.status_code in {401, 402, 403}:
        result["text_status"] = "blocked"
        return result
    if response.status_code == 404:
        result["text_status"] = "not_found"
        return result
    if response.status_code >= 400:
        result["text_status"] = f"http_{response.status_code}"
        return result

    content_type = response.headers.get("Content-Type", "")
    if "html" not in content_type.lower():
        result["text_status"] = "not_html"
        return result

    soup = BeautifulSoup(response.text, "lxml")
    published = _extract_published_date(soup)
    if published:
        result["published_date"] = published
        result["published_date_source"] = "page_meta"

    for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form", "noscript"]):
        tag.decompose()
    paragraphs = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
    text = "\n".join(p for p in paragraphs if len(p) > 40)
    text = re.sub(r"[ \t]+", " ", text).strip()

    if len(text) >= 400:
        result["text_status"] = "full_text"
    elif len(text) >= 120:
        result["text_status"] = "short_text"
    else:
        result["text_status"] = "title_only"
    result["article_text"] = text[:12000]
    return result


def enrich_with_text(articles: list[dict], max_workers: int = 6) -> list[dict]:
    """Дополняет публикации доступным текстом параллельно, с щадящей нагрузкой."""
    def work(article: dict) -> dict:
        extra = fetch_article_text(article["url"])
        merged = dict(article)
        merged.update(extra)
        if extra["published_date"] is None and article.get("seen_date"):
            # Честно помечаем: дата публикации неизвестна, есть только дата обнаружения.
            merged["published_date_source"] = "none"
        return merged

    enriched: list[dict] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(work, article): article for article in articles}
        for index, future in enumerate(as_completed(futures), start=1):
            try:
                enriched.append(future.result())
            except Exception as exc:  # сеть не должна ронять весь сбор
                article = dict(futures[future])
                article.update(
                    article_text="",
                    text_status="error",
                    published_date=None,
                    published_date_source="none",
                )
                enriched.append(article)
                print(f"[TEXT] Ошибка для {article.get('url')}: {exc}")
            if index % 10 == 0:
                print(f"[TEXT] Обработано {index}/{len(articles)} страниц")

    order = {article["article_id"]: i for i, article in enumerate(articles)}
    enriched.sort(key=lambda a: order.get(a["article_id"], 10**9))
    return enriched
