"""OFLM-facing behaviour: embedding task prompts and chat-template caps.

The embedding task is part of a vector's identity (a document embedded as a
query is a different vector), and a model that declares no task prompts must
fall back to unprefixed embeddings exactly once, then remember.
"""

import pytest

from conftest import bd


class _FakeResponse:
    def __init__(self, ok=True, data=None, status_code=200):
        self.ok = ok
        self._data = data or {}
        self.status_code = status_code

    def json(self):
        return self._data


def _embedding_response(vec=(0.1, 0.2)):
    return _FakeResponse(data={"data": [{"embedding": list(vec)}]})


class TestEmbedTask:
    def test_document_task_sent_and_cached_per_task(self, daemon):
        payloads = []

        def fake_post(url, payload, timeout, attempts, base_delay):
            payloads.append(dict(payload))
            return _embedding_response()

        daemon._post_with_retry = fake_post

        assert daemon._embed_text("some memory", task="document") == [0.1, 0.2]
        assert daemon._embed_text("some memory", task="document") == [0.1, 0.2]
        assert daemon._embed_text("some memory", task="query") == [0.1, 0.2]

        assert [p.get("task_type") for p in payloads] == ["document", "query"]
        assert daemon._embed_task_supported is True

    def test_task_refusal_falls_back_once_and_is_remembered(self, daemon):
        payloads = []

        def fake_post(url, payload, timeout, attempts, base_delay):
            payloads.append(dict(payload))
            if "task_type" in payload:
                return _FakeResponse(ok=False, status_code=400)
            return _embedding_response((0.3,))

        daemon._post_with_retry = fake_post

        assert daemon._embed_text("some memory", task="document") == [0.3]
        assert daemon._embed_task_supported is False

        payloads.clear()
        assert daemon._embed_text("another memory", task="document") == [0.3]
        assert payloads and all("task_type" not in p for p in payloads)


    def test_embed_timeout_aborts_remaining_candidates(self, daemon):
        # A read timeout means the server is busy queueing other work;
        # walking the remaining candidate shapes would just stack more
        # timeouts (and lock-holding stalls), so the first timeout stops.
        import bubble_daemon as bd_mod
        calls = []

        def fake_post(url, payload, timeout, attempts, base_delay):
            calls.append(payload)
            raise bd_mod.requests.exceptions.Timeout("read timed out")

        daemon._post_with_retry = fake_post
        with pytest.raises(bd._EmbedBusy):
            daemon._embed_text_raw("hello", task="query")
        assert len(calls) == 1
        # And _embed_text swallows busy into a plain None (no halving).
        calls.clear()
        daemon._embed_cache.clear()
        assert daemon._embed_text("x" * 800, task="query") is None
        assert len(calls) == 1

    def test_embed_busy_503_aborts_without_halving(self, daemon):
        daemon._embed_max_text_chars = 1600  # hermetic vs live env clamps
        # OFLM queue-full 503 was misread as a length refusal: the text
        # got halved and every candidate shape re-hammered the busy
        # server. Busy must stop everything after one attempt.
        import bubble_daemon as bd_mod
        calls = []

        def fake_post(url, payload, timeout, attempts, base_delay):
            calls.append(payload)
            err = bd_mod.requests.exceptions.HTTPError("HTTP 503")
            err.response = type("R", (), {"status_code": 503})()
            raise err

        daemon._post_with_retry = fake_post
        assert daemon._embed_text("x" * 800, task="query") is None
        assert len(calls) == 1
        assert calls[0]["input"] == "x" * 800  # never halved

    def test_embed_refused_halves_and_retries(self, daemon):
        daemon._embed_max_text_chars = 1600  # hermetic vs live env clamps
        calls = []

        def fake_post(url, payload, timeout, attempts, base_delay):
            calls.append(payload)
            if "task_type" in payload:
                return _FakeResponse(ok=False, status_code=400)
            if len(payload["input"]) > 100:
                return _FakeResponse(ok=False, status_code=400)
            return _embedding_response((0.7,))

        daemon._post_with_retry = fake_post
        assert daemon._embed_text("x" * 400, task="query") == [0.7]
        inputs = [len(p["input"]) for p in calls if "task_type" not in p]
        assert inputs[0] > inputs[-1]  # halved until accepted

    def test_hashing_fallback_when_endpoint_unavailable(self, daemon, monkeypatch):
        daemon._embed_mode = "auto"
        daemon._embed_enabled_checked = False
        monkeypatch.setattr(daemon, "_embed_text_raw", lambda text, task=None: None)
        assert daemon._embeddings_enabled() is True
        assert daemon._embed_hash_mode is True

        vec = daemon._embed_text("dawn light on skin")
        assert vec is not None and len(vec) == 384
        assert daemon._embed_text("dawn light on skin") == vec  # deterministic
        assert daemon._embed_text("quantum chromodynamics") != vec

    def test_vectors_persist_across_daemon_instances(self, daemon):
        calls = []

        def fake_post(url, payload, timeout, attempts, base_delay):
            calls.append(payload)
            return _embedding_response((0.4, 0.5))

        daemon._post_with_retry = fake_post
        assert daemon._embed_text("persist me", task="query") == [0.4, 0.5]
        daemon._save_embed_cache()
        assert bd.EMBED_CACHE_FILE.exists()

        other = bd.BubbleDaemon()
        other._post_with_retry = fake_post
        calls.clear()
        assert other._embed_text("persist me", task="query") == [0.4, 0.5]
        assert calls == []  # served from the persistent vector cache

    def test_embed_default_timeout_is_generous(self, daemon):
        # OFLM embedding latency is ~1s idle and queues behind chat
        # generation on the one NPU; the default must clear that queue,
        # not the old 3s that timed out under load.
        from conftest import bd
        assert bd.DEFAULT_EMBED_TIMEOUT == 10.0
        assert daemon._embed_timeout == bd.DEFAULT_EMBED_TIMEOUT


class TestChatTemplateCapabilities:
    def _fake_ps(self, monkeypatch, payload=None, raises=False):
        def fake_get(url, timeout):
            if raises:
                raise ConnectionError("oflm not up yet")
            assert url.endswith("/api/ps")
            return _FakeResponse(data=payload or {"models": []})

        monkeypatch.setattr("bubble_daemon.requests.get", fake_get)

    def test_caps_parsed_and_native_tools_reported(self, daemon, monkeypatch):
        self._fake_ps(monkeypatch, {"models": [{
            "name": "some-model",
            "chat_template": {"supports_tools": True, "supports_tool_calls": True},
            "context_length": 32768,
        }]})
        caps = daemon._chat_template_capabilities()
        assert caps["supports_tools"] is True
        assert daemon._supports_native_tools() is True
        # The fixture sets BUBBLE_CTX explicitly, and an explicit operator
        # choice wins over the reported context length.
        assert daemon._ctx_size == 8192

    def test_reported_context_length_caps_but_never_raises(self, daemon, monkeypatch):
        # The physical context is a ceiling: a larger reported length does
        # not raise the working size above the configured one, but a
        # smaller reported length caps it (see test_context_estimate.py).
        monkeypatch.delenv("BUBBLE_CTX")
        self._fake_ps(monkeypatch, {"models": [{
            "name": "some-model",
            "chat_template": {"supports_tools": False, "supports_tool_calls": False},
            "context_length": 32768,
        }]})
        daemon._chat_template_capabilities()
        assert daemon._ctx_size == 8192
        assert daemon._supports_native_tools() is False

    def test_lookup_failure_is_the_non_tool_baseline(self, daemon, monkeypatch):
        self._fake_ps(monkeypatch, raises=True)
        assert daemon._chat_template_capabilities() == {}
        assert daemon._supports_native_tools() is False
        # Not a settled answer: a later attempt (OFLM finished loading) may succeed.
        assert daemon._chat_caps_checked is False


class _CompletionResponse:
    ok = True
    status_code = 200

    def __init__(self, text):
        self._text = text

    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": self._text}}]}


class TestRolesAndDecision:
    def test_second_voice_role_addresses_main_port_by_role(self, daemon):
        daemon._second_voice_role = "voice"
        assert daemon._second_voice_endpoint() == (daemon._port, "voice")

    def test_second_voice_without_role_keeps_sidecar(self, daemon):
        daemon._second_voice_role = ""
        assert daemon._second_voice_endpoint() == (
            daemon._second_voice_port, daemon._second_voice_model)

    def test_second_voice_role_availability_from_ps(self, daemon, monkeypatch):
        daemon._second_voice_role = "voice"
        daemon._second_voice_mode = "auto"
        daemon._second_voice_check_mono = 0.0

        def fake_get(url, timeout):
            assert url.endswith("/api/ps")
            return _FakeResponse(data={"models": [
                {"name": "m1", "role": "primary"},
                {"name": "m2", "role": "voice"},
            ]})

        monkeypatch.setattr("bubble_daemon.requests.get", fake_get)
        assert daemon._second_voice_available() is True

    def test_decision_shadow_never_gates_on_mode_gates(self, daemon):
        daemon._decision_role = "decision"
        daemon._post_with_retry = lambda *a, **k: _CompletionResponse("no")

        daemon._decision_mode = "shadow"
        assert daemon._decision_allows("second_voice_gate", "anything") is True

        daemon._decision_mode = "on"
        assert daemon._decision_allows("second_voice_gate", "anything") is False

        daemon._decision_mode = "off"
        assert daemon._decision_allows("second_voice_gate", "anything") is True

    def test_decision_yes_allows_even_when_on(self, daemon):
        daemon._decision_role = "decision"
        daemon._decision_mode = "on"
        daemon._post_with_retry = lambda *a, **k: _CompletionResponse("yes")
        assert daemon._decision_allows("second_voice_gate", "anything") is True

    def _embedding_decision_daemon(self, daemon, mode):
        daemon._decision_source = "embeddings"
        daemon._decision_mode = mode
        daemon._embeddings_enabled = lambda: True

        def fake_embed(text, task="query"):
            if "POS" in text or "consult its second voice" in text or "Reflection on" in text:
                return [1.0, 0.0]
            return [0.0, 1.0]

        daemon._embed_text = fake_embed

    def test_embedding_decision_follows_closer_prototype(self, daemon):
        self._embedding_decision_daemon(daemon, "on")
        assert daemon._decision_allows("second_voice_gate", "POS draft") is True
        assert daemon._decision_allows("second_voice_gate", "NEG draft") is False

    def test_embedding_decision_shadow_never_gates(self, daemon):
        self._embedding_decision_daemon(daemon, "shadow")
        assert daemon._decision_allows("second_voice_gate", "NEG draft") is True

    def test_embedding_decision_unknown_kind_allows(self, daemon):
        self._embedding_decision_daemon(daemon, "on")
        assert daemon._decision_allows("no_such_gate", "NEG draft") is True
