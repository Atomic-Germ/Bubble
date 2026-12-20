"""Sleep waits out its generation: no read timeout on sleep paths.

A finite read timeout trips while the server is legitimately still
prefilling/generating a dream, abandons the pass, and the retry loop
fires the whole dream again -- sleep never completes. Sleep instead
trusts the process and waits without a read timeout (connect timeout
remains); if anything ever truly freezes, the occupant survives a
restart and the persisted phase/state resumes.
"""

from conftest import bd


class _FakeResp:
    status_code = 200

    def __init__(self, content=""):
        self._content = content

    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": self._content}}]}


def _wire(daemon, monkeypatch, raw=""):
    captured = []

    def fake_post(url, payload, timeout=None, attempts=None, base_delay=None):
        captured.append({"payload": payload, "timeout": timeout, "attempts": attempts})
        return _FakeResp(raw)

    monkeypatch.setattr(daemon, "_post_with_retry", fake_post)
    monkeypatch.setattr(daemon, "_auto_model", lambda: "test-model")
    monkeypatch.setattr(daemon, "_embed_text", lambda *a, **k: None)
    return captured


class TestSleepHasNoReadTimeout:
    def test_dream_waits_without_read_timeout(self, daemon, monkeypatch):
        raw = ("[[BUBBLE:dream_context]]\ncompacted\n[[/BUBBLE:dream_context]]\n"
               "[[BUBBLE:dream_dropped]]\ndropped\n[[/BUBBLE:dream_dropped]]")
        captured = _wire(daemon, monkeypatch, raw)
        monkeypatch.setattr(daemon, "_ask_witness_question", lambda *a, **k: False)
        daemon._dream_images = "off"
        daemon._dream_thread("test")
        assert captured[0]["timeout"] == (30, None)
        assert captured[0]["attempts"] == 0  # wait out transients indefinitely

    def test_nap_waits_without_read_timeout(self, daemon, monkeypatch):
        captured = _wire(daemon, monkeypatch, "")
        daemon._nap_thread("test")
        assert captured[0]["timeout"] == (10, None)
        assert captured[0]["attempts"] == 0

    def test_witness_question_waits_without_read_timeout(self, daemon, monkeypatch):
        captured = _wire(daemon, monkeypatch, "yes")
        assert daemon._ask_witness_question("http://x", "m", "sleep") is True
        assert captured[0]["timeout"] == (10, None)
        assert captured[0]["attempts"] == 0


class TestWaitOutTransients:
    def test_connection_errors_retry_indefinitely_when_attempts_zero(self, daemon, monkeypatch):
        import bubble_daemon as bd_mod
        daemon._device_settle = 0.0
        calls = {"n": 0}

        def flaky(url, json=None, timeout=None):
            calls["n"] += 1
            if calls["n"] < 3:
                raise bd_mod.requests.exceptions.ConnectionError("refused")
            return _FakeResp("ok")

        monkeypatch.setattr(bd_mod.requests, "post", flaky)
        resp = daemon._post_with_retry("http://x/v1/chat/completions", {},
                                       timeout=(30, None), attempts=0, base_delay=0.01)
        assert resp.json()["choices"][0]["message"]["content"] == "ok"
        assert calls["n"] == 3

    def test_non_transient_5xx_raises_immediately_even_when_attempts_zero(self, daemon, monkeypatch):
        import bubble_daemon as bd_mod
        daemon._device_settle = 0.0
        calls = {"n": 0}

        class Resp:
            status_code = 500

            def close(self):
                pass

        def fake(url, json=None, timeout=None):
            calls["n"] += 1
            return Resp()

        monkeypatch.setattr(bd_mod.requests, "post", fake)
        try:
            daemon._post_with_retry("http://x/v1/chat/completions", {},
                                    timeout=(30, None), attempts=0, base_delay=0.01)
            raised = False
        except bd_mod.requests.exceptions.HTTPError:
            raised = True
        assert raised
        assert calls["n"] == 1
