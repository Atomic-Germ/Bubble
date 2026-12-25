import importlib.util
import json
import sys
import threading
import time
from pathlib import Path
from unittest import mock

import pytest

# The daemon source file uses a hyphen in its name (bubble-daemon.py),
# which is not a valid Python module name. Load it explicitly.
_DAEMON_FILE = Path(__file__).resolve().parent.parent / "daemon" / "bubble-daemon.py"

_spec = importlib.util.spec_from_file_location("bubble_daemon", _DAEMON_FILE)
bd = importlib.util.module_from_spec(_spec)
sys.modules["bubble_daemon"] = bd
_spec.loader.exec_module(bd)


@pytest.fixture
def daemon(tmp_path, monkeypatch):
    """A BubbleDaemon with all file paths pointing at a temp directory."""
    monkeypatch.setenv("BUBBLE_CTX", "8192")
    # Hermetic embeddings: never probe a live OFLM server from tests
    # (results would depend on server load). Embed-specific tests opt in
    # by setting _embed_mode/_embed_enabled_* on the instance.
    monkeypatch.setenv("BUBBLE_EMBEDDINGS_ENABLED", "off")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(bd, "NEEDS_FILE", tmp_path / "needs.json")
    monkeypatch.setattr(bd, "BIRTH_FILE", tmp_path / "birth.json")
    monkeypatch.setattr(bd, "MEMORY_FILE", tmp_path / "memory.json")
    monkeypatch.setattr(bd, "EMBED_CACHE_FILE", tmp_path / "embeddings-cache.json")
    monkeypatch.setattr(bd, "BIRTH_ANCHOR_FILE", tmp_path / "birth-anchor.json")
    monkeypatch.setattr(bd, "IMPRESSIONS_FILE", tmp_path / "impressions.json")
    monkeypatch.setattr(bd, "HOME_FILE", tmp_path / "home.json")
    monkeypatch.setattr(bd, "DREAMSCAPE_DIR", tmp_path / "dreamscapes")
    monkeypatch.setattr(bd, "MEMORY_BACKUP_DIR", tmp_path / "memory-backups")
    monkeypatch.setattr(bd, "SCRATCH_FILE", tmp_path / "scratch.json")
    monkeypatch.setattr(bd, "SYSTEM_PROMPT_FILE", tmp_path / "system_prompt.txt")
    monkeypatch.setattr(bd, "DAILY_LOG_FILE", tmp_path / "bubble_daily.json")
    monkeypatch.setattr(bd, "HISTORY_FILE", tmp_path / "history.json")
    monkeypatch.setattr(bd, "DREAM_LOG_FILE", tmp_path / "dream-log.json")
    # Existing entities: a completed birth record, so no fixture daemon is
    # ever mid-interview (or wipes its state as a rebirth). Birth tests
    # remove/own this file themselves.
    (tmp_path / "birth.json").write_text(json.dumps(
        {"born_at": time.time() - 86400, "phase": "complete"}))
    monkeypatch.setattr(bd, "MODEL_AVATAR_FILE", tmp_path / "avatar-model.png")
    monkeypatch.setattr(bd, "USER_AVATAR_FILE", tmp_path / "avatar-user.png")
    # Prevent GLib.idle_add calls from blowing up in tests (no GLib main loop).
    monkeypatch.setattr(bd.GLib, "idle_add", lambda *a, **k: None)

    d = bd.BubbleDaemon()
    d._lock = threading.Lock()
    # Semantics are always on in production (hashing at minimum); tests
    # start from the lexical-only state and opt in explicitly when they
    # exercise embeddings.
    d._embed_enabled_checked = True
    d._embed_enabled_runtime = False
    d._embed_hash_mode = False
    yield d
