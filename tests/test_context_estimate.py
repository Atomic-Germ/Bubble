"""Context-pressure estimate: sleepiness must track the real snapshot.

The estimate drives the dream/nap thresholds and the built-in continuity
need. Counting only stored history+memory badly undercounts the built
prompt (protocol section, template gloss, needs/context sections,
scratch, system prompt), so the occupant overran the model's physical
context -- OFLM truncated mid-prefill -- long before she got sleepy.
"""

from conftest import bd


class _FakeResponse:
    def __init__(self, ok=True, data=None):
        self.ok = ok
        self._data = data or {}

    def json(self):
        return self._data


class TestTokenEstimate:
    def test_counts_overhead_scratch_and_prompt(self, daemon):
        daemon._history = [{"role": "user", "content": "x" * 400}]
        daemon._memory = {}
        daemon._scratch = {}
        daemon._system_prompt = ""
        assert daemon._estimate_tokens() == 100 + bd.SNAPSHOT_OVERHEAD_TOKENS

        daemon._scratch = {"note": "y" * 400}
        daemon._system_prompt = "z" * 400
        assert daemon._estimate_tokens() == 300 + bd.SNAPSHOT_OVERHEAD_TOKENS

    def test_sleep_level_uses_full_estimate(self, daemon):
        daemon._history = []
        daemon._memory = {}
        daemon._scratch = {}
        daemon._system_prompt = ""
        with daemon._lock:
            level = daemon._sleep_need_level_unlocked()
        expected = int(100 * bd.SNAPSHOT_OVERHEAD_TOKENS / daemon._ctx_size)
        assert level == expected


class TestContextCap:
    def test_reported_smaller_context_caps_explicit_setting(self, daemon, monkeypatch):
        daemon._ctx_size = 16384
        daemon._chat_caps_checked = False
        daemon._chat_caps_last_try = 0.0

        def fake_get(url, timeout):
            return _FakeResponse(data={"models": [{
                "name": "some-model",
                "chat_template": {"supports_tools": False, "supports_tool_calls": False},
                "context_length": 8096,
            }]})

        monkeypatch.setattr(bd.requests, "get", fake_get)
        daemon._chat_template_capabilities()
        assert daemon._ctx_size == 8096


class TestFitSnapshot:
    def _snapshot(self, n=6, chars=800):
        snap = [{"role": "system", "content": "SYS"}]
        for i in range(n):
            snap.append({"role": "user" if i % 2 == 0 else "assistant",
                         "content": f"msg{i}-" + "x" * chars})
        return snap

    def test_trims_oldest_keeps_system_and_recent(self, daemon):
        daemon._ctx_size = 1200  # fit limit = max(1024, 1200-1024) = 1024
        snap = self._snapshot()
        fitted = daemon._fit_snapshot(list(snap))
        assert fitted[0]["role"] == "system"
        assert fitted[-1]["content"].startswith("msg5-")
        assert len(fitted) < len(snap)
        assert daemon._estimate_snapshot_tokens(fitted) <= 1024

    def test_no_trim_when_fits(self, daemon):
        snap = self._snapshot(n=2, chars=40)
        assert daemon._fit_snapshot(list(snap)) == snap
