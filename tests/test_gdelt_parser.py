"""Тесты GDELT-парсера: нормализация, разбор ответа, дедупликация, извлечение текста."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from gdelt_parser import (
    GdeltError,
    article_id_for,
    build_query_params,
    deduplicate_articles,
    fetch_article_text,
    normalize_url,
    parse_gdelt_response,
)


def test_normalize_url_removes_tracking_and_trailing_slash():
    url = "https://www.example.com/news/item/?utm_source=x&fbclid=1&id=7#top"
    assert normalize_url(url) == "https://example.com/news/item?id=7"


def test_normalize_url_rejects_non_http():
    assert normalize_url("javascript:alert(1)") == ""
    assert normalize_url("") == ""


def test_article_id_is_stable():
    assert article_id_for("https://example.com/a") == article_id_for("https://example.com/a")
    assert article_id_for("https://example.com/a") != article_id_for("https://example.com/b")


def test_build_query_params_includes_required_fields():
    params = build_query_params('"cancel culture"', max_records=50)
    assert params["query"] == '"cancel culture"'
    assert params["mode"] == "artlist"
    assert params["format"] == "json"
    assert params["maxrecords"] == "50"
    assert params["timespan"] == "3m"


def test_parse_gdelt_response_valid():
    payload = {
        "articles": [
            {
                "url": "https://www.example.com/a?utm_source=x",
                "title": "  Заголовок   с пробелами ",
                "domain": "example.com",
                "language": "English",
                "sourcecountry": "United States",
                "seendate": "20261202T063000Z",
            }
        ]
    }
    result = parse_gdelt_response(json.dumps(payload))
    assert len(result) == 1
    article = result[0]
    assert article["title"] == "Заголовок с пробелами"
    assert article["url"] == "https://example.com/a"
    assert article["seen_date"].startswith("2026-12-02T06:30")
    assert article["published_date"] is None
    assert article["published_date_source"] == "none"


def test_parse_gdelt_response_empty_object_is_not_error():
    assert parse_gdelt_response("{}") == []


def test_parse_gdelt_response_reports_rate_limit_text():
    with pytest.raises(GdeltError, match="не-JSON"):
        parse_gdelt_response("Please limit requests to one every 5 seconds")


def test_parse_gdelt_response_skips_records_without_title_or_url():
    payload = {"articles": [{"url": "https://example.com/a", "title": ""}, {"title": "Без URL"}]}
    assert parse_gdelt_response(json.dumps(payload)) == []


def test_deduplicate_articles_by_normalized_url():
    articles = [
        {"url": "https://www.example.com/a/", "title": "A"},
        {"url": "https://example.com/a?utm_source=x", "title": "A again"},
        {"url": "https://example.com/b", "title": "B"},
    ]
    unique = deduplicate_articles(articles)
    assert len(unique) == 2
    assert {item["title"] for item in unique} == {"A", "B"}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - имя метода задано стандартной библиотекой
        if self.path.startswith("/blocked"):
            self.send_response(403)
            self.end_headers()
            return
        if self.path.startswith("/missing"):
            self.send_response(404)
            self.end_headers()
            return
        if self.path.startswith("/short"):
            body = "<html><body><p>Короткий текст.</p></body></html>".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
            return
        paragraphs = "".join(
            f"<p>Это достаточно длинный абзац номер {i}, который содержит содержательный текст "
            "о новостном событии и общественной реакции на него. Он нужен для проверки извлечения.</p>"
            for i in range(5)
        )
        body = (
            "<html><head>"
            '<meta property="article:published_time" content="2026-11-30T10:15:00Z">'
            f"</head><body>{paragraphs}</body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture()
def local_site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_fetch_article_text_extracts_text_and_date(local_site):
    result = fetch_article_text(f"{local_site}/ok")
    assert result["text_status"] == "full_text"
    assert "общественной реакции" in result["article_text"]
    assert result["published_date"].startswith("2026-11-30T10:15")
    assert result["published_date_source"] == "page_meta"


def test_fetch_article_text_handles_short_page(local_site):
    result = fetch_article_text(f"{local_site}/short")
    assert result["text_status"] == "title_only"


def test_fetch_article_text_does_not_bypass_blocking(local_site):
    assert fetch_article_text(f"{local_site}/blocked")["text_status"] == "blocked"
    assert fetch_article_text(f"{local_site}/missing")["text_status"] == "not_found"


def test_fetch_article_text_connection_error():
    result = fetch_article_text("http://127.0.0.1:1/unreachable", timeout=2)
    assert result["text_status"] == "connection_error"
