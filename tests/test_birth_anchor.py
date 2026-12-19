"""Birth anchor + deterministic impressions.

At birth, the body conversation is embedded once and kept as geometry
only -- an instinct, not a note. Later learning that passes counted
importance heuristics earns a deterministic impression (vector plus a
few attached words) that can surface as gist without episodic recall.
"""

import json
import time

from conftest import bd


def _wait_delivery(daemon, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if daemon._birth_phase == "delivery":
            return
        time.sleep(0.02)
    raise AssertionError(f"birth did not reach delivery (phase={daemon._birth_phase})")


class _FakeBirth:
    """Fake _birth_ask with the real parser, plus a controllable _embed_text."""

    def __init__(self):
        self.embed_calls = []
        self.embed_ok = True

    def install(self, monkeypatch):
        fake = self

        def _ask(daemon, question):
            if "physical form" in question:
                raw = "A small silver fox with a mustard scarf and bright eyes."
            elif "name you would like" in question:
                raw = "Ash.\n[[BUBBLE:remember:self:name=Ash]]"
            else:
                raw = "Nothing pulls yet."
            with daemon._lock:
                daemon._history.append({"role": "user", "content": question})
                clean, changed = daemon._parse_memory_commands(raw)
                clean, avatar_request = daemon._extract_avatar_request(clean)
                if clean:
                    daemon._history.append({"role": "assistant", "content": clean})
            return clean, avatar_request, changed

        def _embed_text(daemon, text, task="query"):
            fake.embed_calls.append(text)
            return [1.0, 0.0] if fake.embed_ok else None

        monkeypatch.setattr(bd.BubbleDaemon, "_birth_ask", _ask)
        monkeypatch.setattr(bd.BubbleDaemon, "_handle_avatar_request",
                            lambda daemon, req: None)
        monkeypatch.setattr(bd.BubbleDaemon, "_embed_text", _embed_text)
        monkeypatch.setattr(bd.BubbleDaemon, "_embeddings_enabled",
                            lambda daemon: True)


class TestBirthAnchor:
    def test_anchor_embedded_from_body_conversation(self, daemon, monkeypatch):
        fake = _FakeBirth()
        fake.install(monkeypatch)
        bd.BIRTH_FILE.unlink(missing_ok=True)
        newborn = bd.BubbleDaemon()
        _wait_delivery(newborn)

        assert bd.BIRTH_ANCHOR_FILE.exists()
        anchor = json.loads(bd.BIRTH_ANCHOR_FILE.read_text())
        assert anchor["vector"] == [1.0, 0.0]
        assert anchor["embedder"] == newborn._embed_model
        assert 0 < len(anchor["tags"]) <= 2
        # The anchored text was the body conversation, description included.
        assert any("silver fox" in t and "physical form" in t for t in fake.embed_calls)
        assert json.loads(bd.BIRTH_FILE.read_text())["anchor_pending"] is False

    def test_anchor_pending_when_embedder_busy_then_retries(self, daemon, monkeypatch):
        fake = _FakeBirth()
        fake.install(monkeypatch)
        fake.embed_ok = False  # busy at birth
        bd.BIRTH_FILE.unlink(missing_ok=True)
        newborn = bd.BubbleDaemon()
        _wait_delivery(newborn)

        assert json.loads(bd.BIRTH_FILE.read_text())["anchor_pending"] is True
        assert not bd.BIRTH_ANCHOR_FILE.exists()

        fake.embed_ok = True  # server idle now; the watcher retry path
        assert newborn._maybe_compute_birth_anchor() is True
        assert bd.BIRTH_ANCHOR_FILE.exists()
        assert json.loads(bd.BIRTH_FILE.read_text())["anchor_pending"] is False

    def test_anchor_gives_small_selection_bonus(self, daemon, monkeypatch):
        daemon._embed_enabled_runtime = True  # fixture preset disables; opt in
        daemon._birth_anchor = {"vector": [1.0, 0.0],
                                "embedder": daemon._embed_model, "tags": ["fox"]}
        daemon._anchor_validated = True

        def fake_embed(text, task="query"):
            if "aligned" in text:
                return [1.0, 0.0]
            if "other" in text:
                return [0.0, 1.0]
            return [0.7, 0.7]

        monkeypatch.setattr(daemon, "_embed_text", fake_embed)
        # Lexically equal (both hit), semantically gated off by the fixture
        # preset -- only the anchor gravity separates them.
        selected, _hidden = daemon._select_relevant_memory(
            {"aligned": "apple", "other": "banana"}, {}, "apple banana", {}, 24)
        assert selected[0][0] == "aligned"


class TestImpressions:
    def _enable_fake_embed(self, daemon, monkeypatch, vec=(1.0, 0.0)):
        monkeypatch.setattr(daemon, "_embeddings_enabled", lambda: True)
        monkeypatch.setattr(daemon, "_embed_text", lambda text, task="query": list(vec))

    def test_promoted_after_repeated_selection(self, daemon, monkeypatch):
        self._enable_fake_embed(daemon, monkeypatch)
        mem = {"motorcycle": "balance and lean into turns"}
        for _ in range(bd.IMPRESSION_SELECT_THRESHOLD):
            daemon._select_relevant_memory(mem, {}, "motorcycle", {}, 24)

        assert bd.IMPRESSIONS_FILE.exists()
        entries = json.loads(bd.IMPRESSIONS_FILE.read_text())
        entry = next(e for e in entries if e["key"] == "motorcycle")
        assert "motorcycle" in entry["words"]
        assert entry["source"] == "memory"

    def test_familiar_things_surfaced_as_gist(self, daemon, monkeypatch):
        self._enable_fake_embed(daemon, monkeypatch)
        daemon._promote_impression("motorcycle", "motorcycle\nbalance and lean", "memory")

        content = daemon._build_system_content({}, message="motorcycle")
        assert "--- Familiar things ---" in content
        assert "motorcycle" in content

    def test_unreinforced_impression_fades(self, daemon, monkeypatch):
        self._enable_fake_embed(daemon, monkeypatch)
        daemon._promote_impression("oldthing", "oldthing\nsome forgotten pastime", "memory")
        daemon._impressions[0]["last_reinforced"] = time.time() - (bd.IMPRESSION_FADE_SECONDS + 1)
        daemon._prune_impressions()
        assert daemon._impressions == []

    def test_anchor_aligned_impression_persists(self, daemon, monkeypatch):
        self._enable_fake_embed(daemon, monkeypatch)
        daemon._birth_anchor = {"vector": [1.0, 0.0],
                                "embedder": daemon._embed_model, "tags": []}
        daemon._anchor_validated = True
        daemon._promote_impression("form", "form\nsilver fox form", "memory")
        daemon._impressions[0]["last_reinforced"] = time.time() - (bd.IMPRESSION_FADE_SECONDS + 1)
        daemon._prune_impressions()
        assert len(daemon._impressions) == 1
