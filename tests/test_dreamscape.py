"""Dreamscape: nightly shape snapshots of her embedding space.

Structure without intrusion: points carry labels (her own keys/words),
sources, sizes and projected coordinates -- never values or text. The
projection basis is frozen per embedder so frames are comparable over
time, and a point's residual measures how far outside the original
span her mind has grown.
"""

import json

from conftest import bd

VECS = {
    "alpha": [1.0, 0.0, 0.0, 0.0],
    "beta": [0.9, 0.1, 0.0, 0.0],
    "gamma": [0.0, 1.0, 0.0, 0.0],
    "delta": [0.0, 0.0, 1.0, 0.0],
    "epsilon": [0.0, 0.0, 0.0, 1.0],
    "curiosity": [0.2, 0.2, 0.2, 0.8],
}


def _wire(daemon, monkeypatch):
    monkeypatch.setattr(daemon, "_embeddings_enabled", lambda: True)

    def fake_embed(text, task="document"):
        for word, vec in VECS.items():
            if word in text:
                return list(vec)
        return [0.0, 0.0, 0.0, 1.0]

    monkeypatch.setattr(daemon, "_embed_text", fake_embed)
    daemon._memory = {
        "alpha": "zebra-secret-value",
        "beta": "second zebra-secret-value",
        "gamma": "third zebra-secret-value",
        "delta": "fourth zebra-secret-value",
    }
    daemon._needs = {"curiosity": {
        "label": "curiosity", "icon": "?", "importance": 80, "level": 75.0,
        "rate_per_hour": 5.0, "metric": "time",
        "created_at": 0.0, "last_satisfied_at": 0.0, "last_tick_at": 0.0,
    }}


class TestDreamscapeSnapshot:
    def test_snapshot_points_and_sources(self, daemon, monkeypatch):
        _wire(daemon, monkeypatch)
        snap = daemon._build_dreamscape_snapshot()
        labels = {p["label"]: p for p in snap["points"]}
        assert set(labels) >= {"alpha", "beta", "gamma", "delta", "curiosity"}
        assert labels["curiosity"]["source"] == "need"
        assert labels["alpha"]["source"] == "memory"
        # alpha/beta are near-identical vectors: an edge connects them.
        idx = {p["label"]: i for i, p in enumerate(snap["points"])}
        assert [idx["alpha"], idx["beta"]] in snap["edges"] or \
            [idx["beta"], idx["alpha"]] in snap["edges"]

    def test_basis_frozen_across_snapshots(self, daemon, monkeypatch):
        _wire(daemon, monkeypatch)
        daemon._build_dreamscape_snapshot()
        state1 = json.loads((bd.DREAMSCAPE_DIR / "dreamscape-state.json").read_text())

        daemon._memory["epsilon"] = "fifth zebra-secret-value"
        snap2 = daemon._build_dreamscape_snapshot()
        state2 = json.loads((bd.DREAMSCAPE_DIR / "dreamscape-state.json").read_text())
        assert state1["basis"] == state2["basis"]  # same ruler
        labels = {p["label"]: p for p in snap2["points"]}
        # The off-span newcomer carries a larger residual than in-span points.
        assert labels["epsilon"]["residual"] > labels["alpha"]["residual"]

    def test_html_has_labels_but_never_values(self, daemon, monkeypatch):
        _wire(daemon, monkeypatch)
        daemon._dreamscape_thread()
        latest = bd.DREAMSCAPE_DIR / "dreamscape-latest.html"
        assert latest.exists()
        html = latest.read_text()
        assert "alpha" in html and "curiosity" in html  # hover labels
        assert "zebra-secret-value" not in html         # never content
        dated = list(bd.DREAMSCAPE_DIR.glob("dreamscape-2*.html"))
        assert len(dated) == 1
