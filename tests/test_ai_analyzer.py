"""Тесты AI-модуля: разбор JSON, валидация схемы, кэш и доступность моделей."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import ai_analyzer


def test_extract_json_plain_and_fenced():
    assert ai_analyzer._extract_json('{"a": 1}') == {"a": 1}
    assert ai_analyzer._extract_json('```json\n{"a": 2}\n```') == {"a": 2}
    assert ai_analyzer._extract_json('Ответ модели: {"a": 3} конец') == {"a": 3}


def test_extract_json_rejects_garbage():
    with pytest.raises(ai_analyzer.AIResponseError):
        ai_analyzer._extract_json("без json")
    with pytest.raises(ai_analyzer.AIResponseError):
        ai_analyzer._extract_json("")


def test_validate_classification_normalizes_values():
    result = ai_analyzer.validate_classification(
        {
            "subject": "  Иван  Иванов ",
            "category": "PERSON",
            "event_type": "unknown-value",
            "reason": None,
            "tone": "Negative",
            "is_cancellation": "YES",
            "confidence": 1.7,
            "evidence": "  цитата  ",
        }
    )
    assert result["subject"] == "Иван Иванов"
    assert result["category"] == "person"
    assert result["event_type"] == "unclear"
    assert result["tone"] == "negative"
    assert result["is_cancellation"] == "yes"
    assert result["confidence"] == 1.0
    assert result["evidence"] == "цитата"


def test_validate_classification_handles_missing_fields():
    result = ai_analyzer.validate_classification({})
    assert result["subject"] is None
    assert result["category"] == "unclear"
    assert result["tone"] == "unclear"
    assert result["is_cancellation"] == "uncertain"
    assert result["confidence"] is None


def test_build_prompt_marks_missing_full_text():
    article = {"title": "Заголовок", "source": "example.com", "article_text": ""}
    prompt = ai_analyzer.build_prompt(article)
    assert "Полный текст недоступен" in prompt
    assert "Заголовок" in prompt


class _ChatHandler(BaseHTTPRequestHandler):
    calls = 0
    mode = "ok"

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/models"):
            body = json.dumps(
                {"data": [{"id": "test/model-a:free"}, {"id": "test/model-b:free"}]}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):  # noqa: N802
        _ChatHandler.calls += 1
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        if _ChatHandler.mode == "bad_request":
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b'{"error": "bad request"}')
            return
        content = json.dumps(
            {
                "subject": "Тестовый объект",
                "category": "person",
                "event_type": "boycott",
                "reason": "призывы в соцсетях",
                "tone": "negative",
                "is_cancellation": "yes",
                "confidence": 0.8,
                "evidence": "цитата из текста",
            },
            ensure_ascii=False,
        )
        body = json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture()
def ai_server(monkeypatch):
    _ChatHandler.calls = 0
    _ChatHandler.mode = "ok"
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ChatHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setattr(ai_analyzer, "OPENROUTER_URL", base)
    yield base
    server.shutdown()
    server.server_close()


def test_classify_article_parses_and_caches(ai_server, tmp_path, monkeypatch):
    article = {"article_id": "art_test", "title": "Тест", "article_text": "Текст статьи"}
    first = ai_analyzer.classify_article(article, "test/model-a:free", "key", cache_dir=tmp_path)
    assert first["status"] == "ok"
    assert first["category"] == "person"
    assert first["is_cancellation"] == "yes"

    second = ai_analyzer.classify_article(article, "test/model-a:free", "key", cache_dir=tmp_path)
    assert second == first
    assert _ChatHandler.calls == 1  # повторный вызов обслужен кэшем


def test_cache_invalidated_when_text_changes(ai_server, tmp_path):
    article = {"article_id": "art_test", "title": "Тест", "article_text": "Первый текст"}
    ai_analyzer.classify_article(article, "test/model-a:free", "key", cache_dir=tmp_path)
    article["article_text"] = "Другой текст"
    ai_analyzer.classify_article(article, "test/model-a:free", "key", cache_dir=tmp_path)
    assert _ChatHandler.calls == 2


def test_classify_article_marks_error_without_fake_values(ai_server, tmp_path):
    _ChatHandler.mode = "bad_request"
    article = {"article_id": "art_err", "title": "Ошибка", "article_text": "Текст"}
    result = ai_analyzer.classify_article(article, "test/model-a:free", "key", cache_dir=tmp_path)
    assert result["status"] == "error"
    assert result["error"]
    assert result["category"] == "unclear"
    assert result["is_cancellation"] == "uncertain"


def test_ensure_model_available_returns_existing(ai_server):
    assert ai_analyzer.ensure_model_available("test/model-b:free", "key") == "test/model-b:free"


def test_ensure_model_available_falls_back(ai_server):
    chosen = ai_analyzer.ensure_model_available("missing/model:free", "key")
    assert chosen in {"test/model-a:free", "test/model-b:free"}
