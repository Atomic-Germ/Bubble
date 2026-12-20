"""Environment sharing knobs: the human narrows what of the desktop
reaches the occupant's context (window title, date/time, telemetry
detail) -- the defence against environmental poisoning, where untrusted
text in a window title wakes up inside her system prompt.
"""

from conftest import bd


def _telemetry():
    return {
        "ctx_pct": 10, "token_est": 800, "ctx_total": 8000,
        "npu_temp": "55C", "npu_load": "20%",
        "mem_nodes": 3, "scratch_nodes": 1, "last_prune": "1h ago",
        "uptime": "2h", "since_user": "5m", "idle_phase": "5m",
        "since_assistant": "4m", "time_poll_seconds": 15,
        "time_samples": 100, "last_sample_age": "1s",
        "felt_elapsed_wall": "2h", "weekday": "Friday", "day_phase": "morning",
        "exchange_tempo": "steady", "events_10m": 1, "events_60m": 2,
        "quiet_heartbeats": 20, "suspend_events": 0, "last_suspend_gap": "0s",
    }


CTX = {"datetime": "Friday, December 19 2026 09:00", "window": "My Document"}


class TestContextSharing:
    def test_defaults_share_everything(self, daemon):
        content = daemon._build_system_content(CTX, _telemetry(), "hi")
        assert "Active window: My Document" in content
        assert "Date/time: Friday" in content
        assert "Heartbeat sensing:" in content

    def test_window_off_withholds_title_everywhere(self, daemon):
        daemon.SetContextConfig("full", False, True)
        content = daemon._build_system_content(CTX, _telemetry(), "hi")
        assert "Active window:" not in content
        assert daemon._shared_window(CTX) == ""

    def test_datetime_off_withholds_time(self, daemon):
        daemon.SetContextConfig("full", True, False)
        content = daemon._build_system_content(CTX, _telemetry(), "hi")
        assert "Date/time:" not in content
        assert "Active window: My Document" in content

    def test_reduced_detail_keeps_body_drops_rhythm(self, daemon):
        daemon.SetContextConfig("reduced", True, True)
        content = daemon._build_system_content(CTX, _telemetry(), "hi")
        assert "NPU temperature: 55C" in content
        assert "Heartbeat sensing:" not in content
        assert "Rhythm:" not in content

    def test_minimal_detail_drops_telemetry(self, daemon):
        daemon.SetContextConfig("minimal", True, True)
        content = daemon._build_system_content(CTX, _telemetry(), "hi")
        assert "NPU temperature:" not in content
        assert "Active window: My Document" in content

    def test_nothing_shared_no_section(self, daemon):
        daemon.SetContextConfig("minimal", False, False)
        content = daemon._build_system_content(CTX, _telemetry(), "hi")
        assert "--- Current context ---" not in content

    def test_invalid_detail_falls_back_to_full(self, daemon):
        daemon.SetContextConfig("everything!!", True, True)
        assert daemon._context_detail == "full"

    def test_window_title_sanitized_to_one_bounded_line(self, daemon):
        evil = "line1\nline2\r\n" + "x" * 300
        content = daemon._build_system_content(
            {"window": evil}, _telemetry(), "hi")
        assert "line1 line2" in content
        line = next(l for l in content.splitlines() if l.startswith("Active window:"))
        assert len(line) == len("Active window: ") + 120
        assert bd.BubbleDaemon._clean_window_title(evil) == (
            "line1 line2 " + "x" * 300)[:120]
