"""
Tests for self-defined needs: [[BUBBLE:need|satisfy|drop_need:...]].

A need is the resident occupant's felt state: pressure (0-100) rising slowly
with wall-clock time, reset by the model's own satisfy command. The sleep /
continuity need is built in (live context fullness) and model-proof.
"""

import json
import time

from conftest import bd


def _create(daemon, text="[[BUBBLE:need:food:importance=60:icon=🍎:rate=10]]"):
    return daemon._parse_memory_commands(text)


class TestCreateNeed:
    def test_create_with_fields(self, daemon):
        clean, _ = _create(daemon)
        assert "[[BUBBLE:need:" not in clean
        node = daemon._needs["food"]
        assert node["label"] == "food"
        assert node["icon"] == "🍎"
        assert node["importance"] == 60
        assert node["rate_per_hour"] == 10.0
        assert abs(node["level"]) < 0.01  # emit snapshots advance microseconds

    def test_create_defaults(self, daemon):
        _create(daemon, "[[BUBBLE:need:curiosity]]")
        node = daemon._needs["curiosity"]
        assert node["importance"] == 50
        assert node["rate_per_hour"] == bd.DEFAULT_NEED_RATE_PER_HOUR
        assert node["metric"] == "time"
        assert abs(node["level"]) < 0.01  # snapshot-on-emit may tick microseconds

    def test_name_with_spaces_slugified_label_kept(self, daemon):
        _create(daemon, "[[BUBBLE:need:Hungry for stories:importance=70]]")
        node = daemon._needs["hungry_for_stories"]
        assert node["label"] == "Hungry for stories"

    def test_update_preserves_level_and_unmentioned_fields(self, daemon):
        _create(daemon)
        daemon._needs["food"]["level"] = 42.0
        _create(daemon, "[[BUBBLE:need:food:importance=80]]")
        node = daemon._needs["food"]
        assert node["importance"] == 80
        assert node["icon"] == "🍎"          # untouched field preserved
        assert abs(node["level"] - 42.0) < 1.0  # not reset by redefinition

    def test_values_clamped(self, daemon):
        _create(daemon, "[[BUBBLE:need:x:importance=999:rate=0]]")
        node = daemon._needs["x"]
        assert node["importance"] == 100
        assert node["rate_per_hour"] == 0.1

    def test_placeholder_example_not_executed(self, daemon):
        text = "Like: [[BUBBLE:need:name:importance=60:icon=GLYPH:rate=5]]"
        clean, _ = daemon._parse_memory_commands(text)
        assert not daemon._needs
        assert "[[BUBBLE:need:" in clean

    def test_ellipsis_not_executed(self, daemon):
        daemon._parse_memory_commands("[[BUBBLE:need:...]]")
        assert not daemon._needs

    def test_triple_brackets_ignored(self, daemon):
        clean, _ = daemon._parse_memory_commands("[[[BUBBLE:need:food]]]")
        assert not daemon._needs
        assert "[[[BUBBLE:need:food]]]" in clean

    def test_max_needs_enforced(self, daemon):
        for i in range(bd.MAX_SELF_NEEDS):
            _create(daemon, f"[[BUBBLE:need:n{i}]]")
        _create(daemon, "[[BUBBLE:need:one_too_many]]")
        assert "one_too_many" not in daemon._needs
        assert len(daemon._needs) == bd.MAX_SELF_NEEDS

    def test_persisted_to_disk(self, daemon, tmp_path):
        _create(daemon)
        data = json.loads((tmp_path / "needs.json").read_text())
        assert data["food"]["importance"] == 60


class TestAdvanceNeed:
    def test_pressure_rises_with_time(self, daemon):
        _create(daemon)  # rate 10/hr
        t0 = daemon._needs["food"]["created_at"]
        daemon._advance_needs_unlocked(now_wall=t0 + 3600)  # +1h → +10
        assert abs(daemon._needs["food"]["level"] - 10.0) < 0.01
        daemon._advance_needs_unlocked(now_wall=t0 + 3600 * 3)  # +2h more → 30
        assert abs(daemon._needs["food"]["level"] - 30.0) < 0.01

    def test_pressure_caps_at_100(self, daemon):
        _create(daemon)
        t0 = daemon._needs["food"]["created_at"]
        daemon._advance_needs_unlocked(now_wall=t0 + 3600 * 500)
        assert daemon._needs["food"]["level"] == 100.0

    def test_rate_change_not_retroactive(self, daemon):
        _create(daemon)  # rate 10/hr
        t0 = daemon._needs["food"]["created_at"]
        daemon._advance_needs_unlocked(now_wall=t0 + 3600)  # level 10 after 1h
        # Redefining rate at t0+1h must not reprice the elapsed hour.
        daemon._needs["food"]["last_tick_at"] = t0 + 3600
        real_time = time.time
        try:
            bd.time.time = lambda: t0 + 3600  # parser stamps with time.time()
            _create(daemon, "[[BUBBLE:need:food:rate=20]]")
        finally:
            bd.time.time = real_time
        assert abs(daemon._needs["food"]["level"] - 10.0) < 0.01
        assert daemon._needs["food"]["rate_per_hour"] == 20.0


class TestSatisfyNeed:
    def test_satisfy_resets_to_zero(self, daemon):
        _create(daemon)
        daemon._needs["food"]["level"] = 73.0
        clean, _ = daemon._parse_memory_commands("Fed. [[BUBBLE:satisfy:food]]")
        assert "[[BUBBLE:satisfy:" not in clean
        assert abs(daemon._needs["food"]["level"]) < 0.01

    def test_satisfy_partial_amount(self, daemon):
        _create(daemon)
        daemon._needs["food"]["level"] = 73.0
        daemon._parse_memory_commands("[[BUBBLE:satisfy:food:amount=30]]")
        assert abs(daemon._needs["food"]["level"] - 43.0) < 0.01

    def test_satisfy_unknown_ignored(self, daemon):
        clean, _ = daemon._parse_memory_commands("[[BUBBLE:satisfy:ghost]]")
        assert "[[BUBBLE:satisfy:" not in clean  # stripped, no crash
        assert not daemon._needs


class TestDropNeed:
    def test_drop_removes(self, daemon):
        _create(daemon)
        daemon._parse_memory_commands("[[BUBBLE:drop_need:food]]")
        assert "food" not in daemon._needs

    def test_drop_unknown_ignored(self, daemon):
        daemon._parse_memory_commands("[[BUBBLE:drop_need:ghost]]")
        assert not daemon._needs


class TestBuiltinSleepNeed:
    def test_model_cannot_create_sleep(self, daemon):
        daemon._parse_memory_commands("[[BUBBLE:need:sleep:importance=10]]")
        assert "sleep" not in daemon._needs

    def test_model_cannot_satisfy_or_drop_sleep(self, daemon):
        daemon._parse_memory_commands("[[BUBBLE:satisfy:sleep]]")
        daemon._parse_memory_commands("[[BUBBLE:drop_need:sleep]]")
        assert "sleep" not in daemon._needs

    def test_snapshot_includes_sleep_from_context(self, daemon):
        daemon._history.append({"role": "user", "content": "x" * 4000})  # ~1000 tok
        snap = daemon._needs_snapshot_unlocked()
        sleep = next(e for e in snap if e["id"] == "sleep")
        assert sleep["builtin"] is True
        assert sleep["icon"] == "🌙"
        assert sleep["metric"] == "context"
        # Full-snapshot estimate: ~1000 tokens of history plus the fixed
        # injected overhead (protocol/gloss/sections) -- continuity is how
        # full the next prompt will be, not just stored history.
        assert sleep["level"] == int(
            100 * (1000 + bd.SNAPSHOT_OVERHEAD_TOKENS) / daemon._ctx_size)

    def test_snapshot_sorted_by_weighted_pressure(self, daemon):
        _create(daemon, "[[BUBBLE:need:quiet_need:importance=10]]")
        _create(daemon, "[[BUBBLE:need:loud_need:importance=100]]")
        daemon._needs["quiet_need"]["level"] = 100.0  # 100*10 = 1000
        daemon._needs["loud_need"]["level"] = 50.0    # 50*100 = 5000
        snap = daemon._needs_snapshot_unlocked()
        ids = [e["id"] for e in snap]
        assert ids.index("loud_need") < ids.index("quiet_need")

    def test_bands(self, daemon):
        assert bd.BubbleDaemon._need_band(0) == "settled"
        assert bd.BubbleDaemon._need_band(50) == "noticeable"
        assert bd.BubbleDaemon._need_band(90) == "pressing"


class TestNeedsPromptAndDbus:
    def test_prompt_section_lists_needs_and_continuity(self, daemon):
        _create(daemon)
        daemon._needs["food"]["level"] = 85.0
        with daemon._lock:
            section = daemon._needs_prompt_section_unlocked()
            content = daemon._build_system_content({}, None, "hi")
        assert "food" in section
        assert "pressing" in section
        assert "Continuity" in section
        assert "[[BUBBLE:satisfy:" in section
        assert "--- Needs (felt state) ---" in content
        assert "Needs protocol" in content

    def test_get_needs_returns_json_with_sleep(self, daemon):
        _create(daemon)
        entries = json.loads(daemon.GetNeeds())
        ids = {e["id"] for e in entries}
        assert ids == {"food", "sleep"}

class _FakeResp:
    def __init__(self, content):
        self._content = content

    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": self._content}}]}


class TestNeedsInSleep:
    """Semi-consciousness: needs are felt (prompt) and actionable in sleep."""

    def _wire_sleep(self, daemon, monkeypatch, tmp_path, raw, captured):
        monkeypatch.setattr(bd, "HISTORY_FILE", tmp_path / "history.json")

        def fake_post(url, payload, timeout=None, **kwargs):
            captured.append(payload)
            return _FakeResp(raw)

        monkeypatch.setattr(daemon, "_post_with_retry", fake_post)
        monkeypatch.setattr(daemon, "_auto_model", lambda: "test-model")
        monkeypatch.setattr(daemon, "_ask_witness_question", lambda *a, **k: False)
        monkeypatch.setattr(daemon, "_embed_text", lambda *a, **k: None)
        daemon._dream_images = "off"  # hermetic: no image-model path in tests

    def test_nap_prompt_carries_needs_and_satisfy_applies(self, daemon, monkeypatch, tmp_path):
        _create(daemon)
        daemon._needs["food"]["level"] = 80.0
        raw = (
            "[[BUBBLE:prior_context]]\nsummary\n[[/BUBBLE:prior_context]]\n"
            "[[BUBBLE:satisfy:food]]"
        )
        captured = []
        self._wire_sleep(daemon, monkeypatch, tmp_path, raw, captured)
        daemon._nap_thread("test")
        prompt = captured[0]["messages"][0]["content"]
        assert "--- Needs (felt state) ---" in prompt
        assert "food" in prompt and "pressing" in prompt
        assert abs(daemon._needs["food"]["level"]) < 0.01  # relieved in sleep

    def test_dream_prompt_carries_needs_and_satisfy_applies(self, daemon, monkeypatch, tmp_path):
        _create(daemon)
        daemon._needs["food"]["level"] = 80.0
        raw = (
            "[[BUBBLE:dream_context]]\ncompacted\n[[/BUBBLE:dream_context]]\n"
            "[[BUBBLE:dream_dropped]]\ndropped\n[[/BUBBLE:dream_dropped]]\n"
            "[[BUBBLE:satisfy:food]]"
        )
        captured = []
        self._wire_sleep(daemon, monkeypatch, tmp_path, raw, captured)
        daemon._dream_thread("test")
        prompt = captured[0]["messages"][0]["content"]
        assert "--- Needs (felt state) ---" in prompt
        assert "semi-conscious" in prompt
        assert "food" in prompt
        assert abs(daemon._needs["food"]["level"]) < 0.01  # relieved in sleep

    def test_needs_survive_reload(self, daemon):
        _create(daemon)
        daemon._needs["food"]["level"] = 33.0
        with daemon._lock:
            daemon._save_needs_unlocked()
        loaded = daemon._load_needs()
        assert loaded["food"]["level"] == 33.0
        assert loaded["food"]["icon"] == "🍎"
