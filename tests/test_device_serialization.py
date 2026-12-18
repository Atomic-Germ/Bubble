"""Device serialization: chat, embeddings and image generation share one
NPU through OFLM, and overlapping use fails in the device state machine
(`oflm image` during LLM work dies with "gemm/te_gu: state 8"). Every
device operation therefore runs inside _device_section() -- one at a
time, with a short settle rest before the next part starts."""

import threading
import time
from types import SimpleNamespace

from conftest import bd


class _FakeResp:
    status_code = 200

    def json(self):
        return {"choices": [{"message": {"content": "ok"}}]}

    def close(self):
        pass


def _fast(daemon):
    daemon._device_settle = 0.05
    return daemon


class TestDeviceSection:
    def test_post_with_retry_runs_inside_section(self, daemon, monkeypatch):
        _fast(daemon)
        seen = {}

        def fake_post(url, json=None, timeout=None):
            seen["depth"] = daemon._device_depth
            return _FakeResp()

        monkeypatch.setattr(bd.requests, "post", fake_post)
        resp = daemon._post_with_retry("http://x/v1/chat/completions", {}, timeout=1)
        assert resp.status_code == 200
        assert seen["depth"] == 1
        assert daemon._device_depth == 0

    def test_section_settles_after_previous_operation(self, daemon, monkeypatch):
        daemon._device_settle = 0.3
        daemon._device_last_end = time.monotonic()  # previous part just ended
        monkeypatch.setattr(bd.requests, "post", lambda *a, **k: _FakeResp())

        start = time.monotonic()
        daemon._post_with_retry("http://x/v1/embeddings", {}, timeout=1)
        assert time.monotonic() - start >= 0.25

    def test_nested_sections_do_not_deadlock(self, daemon, monkeypatch):
        # A streaming turn nests sections (second-voice consult, draw)
        # on the same thread; the lock is re-entrant.
        _fast(daemon)
        seen = {}

        def fake_post(url, json=None, timeout=None):
            seen["depth"] = daemon._device_depth
            return _FakeResp()

        monkeypatch.setattr(bd.requests, "post", fake_post)
        with daemon._device_section():
            daemon._post_with_retry("http://x/v1/chat/completions", {}, timeout=1)
        assert seen["depth"] == 2
        assert daemon._device_depth == 0

    def test_stream_thread_holds_section(self, daemon, monkeypatch):
        _fast(daemon)
        seen = {}

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        monkeypatch.setattr(daemon, "_chat_template_capabilities", lambda: {})
        monkeypatch.setattr(daemon, "_auto_model", lambda: "m")
        monkeypatch.setattr(daemon, "_stream_post_with_retry", lambda url, payload: _Resp())

        def fake_consume(resp, token, user_text, hardware_state, messages):
            seen["depth"] = daemon._device_depth

        monkeypatch.setattr(daemon, "_consume_sse", fake_consume)
        daemon._stream_thread("tok", [], "hi", "hw")
        assert seen["depth"] == 1


class TestImageGenerationSerialization:
    def _fake_image_run(self, daemon, tmp_path, calls):
        def fake_run(cmd, capture_output=True, text=True, timeout=None):
            calls.append({"depth": daemon._device_depth, "at": time.monotonic()})
            out_path = cmd[-1]
            with open(out_path, "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\nfake-png")
            return SimpleNamespace(returncode=0, stderr="", stdout="")

        return fake_run

    def test_image_waits_for_device_and_settles_first(self, daemon, monkeypatch, tmp_path):
        daemon._device_settle = 0.25
        daemon._image_dir = tmp_path
        monkeypatch.setattr(daemon, "_image_gen_available", lambda: True)
        calls = []
        monkeypatch.setattr(bd.subprocess, "run", self._fake_image_run(daemon, tmp_path, calls))

        result = {}
        with daemon._device_section():
            thread = threading.Thread(
                target=lambda: result.update(uri=daemon._generate_image("a fox")))
            thread.start()
            time.sleep(0.3)
            assert calls == []  # device busy: image has not started
            released_at = time.monotonic()
        thread.join(timeout=10)

        assert result["uri"].startswith("data:image/png;base64,")
        assert calls[0]["depth"] >= 1
        # Unconditional settle rest before the image work began.
        assert calls[0]["at"] - released_at >= 0.2
