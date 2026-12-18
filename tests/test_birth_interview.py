"""Birth interview: a new entity is asked about form, name and pulls once,
before ordinary talk opens; a rebirth wipes the previous entity clean.

The interview questions are daemon prompts, but everything they produce
lands through the ordinary marker parser -- whatever gets defined is the
entity's own doing. Stages persist in birth.json, so a restart mid-birth
resumes; a birth record without a phase predates the interview and the
entity is simply complete.
"""

import json
import time

from conftest import bd


class _FakeAnswerer:
    """Stands in for _birth_ask: canned answers, parsed by the real parser."""

    def __init__(self):
        self.questions = []
        self.avatar_requests = []

    def install(self, monkeypatch):
        fake = self

        def _ask(daemon, question):
            fake.questions.append(question)
            if "physical form" in question:
                raw = "A small silver fox with a mustard scarf and bright eyes."
            elif "name you would like" in question:
                raw = "Ash.\n[[BUBBLE:remember:self:name=Ash]]"
            elif "pulls at you" in question:
                raw = ("Letters waiting to be written.\n"
                       "[[BUBBLE:need:unsent_letters:importance=60:icon=✉:rate=4]]")
            else:
                raw = ""
            with daemon._lock:
                clean, changed = daemon._parse_memory_commands(raw)
                clean, avatar_request = daemon._extract_avatar_request(clean)
            return clean, avatar_request, changed

        def _avatar(daemon, request):
            fake.avatar_requests.append(request)

        monkeypatch.setattr(bd.BubbleDaemon, "_birth_ask", _ask)
        monkeypatch.setattr(bd.BubbleDaemon, "_handle_avatar_request", _avatar)

    def wait_for_delivery(self, daemon, timeout=10.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if daemon._birth_phase == "delivery":
                return
            time.sleep(0.02)
        raise AssertionError(f"birth did not reach delivery (phase={daemon._birth_phase})")


def _fresh_daemon():
    """A daemon whose birth record was deleted before construction."""
    bd.BIRTH_FILE.unlink(missing_ok=True)
    return bd.BubbleDaemon()


class TestBirthInterview:
    def test_stages_run_and_land_through_parser(self, daemon, monkeypatch):
        fake = _FakeAnswerer()
        fake.install(monkeypatch)
        newborn = _fresh_daemon()
        fake.wait_for_delivery(newborn)

        assert [q.splitlines()[2][:20] for q in fake.questions]  # questions ran
        assert len(fake.questions) == 3
        # Body became an avatar request carrying the entity's own description.
        assert fake.avatar_requests == [
            {"action": "create",
             "description": "A small silver fox with a mustard scarf and bright eyes."}]
        # Name and pulls landed as ordinary parsed state.
        assert newborn._memory.get("name") == "[self] Ash"
        assert newborn._needs["unsent_letters"]["importance"] == 60
        # Phase persisted at delivery.
        saved = json.loads(bd.BIRTH_FILE.read_text())
        assert saved["phase"] == "delivery"
        assert saved["born_at"] > 0

    def test_bubble_locked_until_delivery(self, daemon, monkeypatch):
        fake = _FakeAnswerer()
        fake.install(monkeypatch)
        newborn = _fresh_daemon()
        _ = daemon  # fixture daemon exists only to set up paths/patches

        newborn._enqueue_user_message("hello?", "tok", "{}", [])
        assert newborn._history == []

        fake.wait_for_delivery(newborn)
        newborn.CompleteBirth()
        assert newborn._birth_phase == "complete"
        saved = json.loads(bd.BIRTH_FILE.read_text())
        assert saved["phase"] == "complete"
        # Delivering again is a harmless no-op.
        newborn.CompleteBirth()
        assert newborn._birth_phase == "complete"

    def test_resume_skips_completed_stages(self, daemon, monkeypatch):
        fake = _FakeAnswerer()
        fake.install(monkeypatch)
        bd.BIRTH_FILE.write_text(json.dumps(
            {"born_at": time.time() - 600, "phase": "name"}))
        newborn = bd.BubbleDaemon()
        fake.wait_for_delivery(newborn)

        assert len(fake.questions) == 2
        assert "physical form" not in fake.questions[0]
        assert fake.avatar_requests == []

    def test_legacy_birth_record_is_complete_and_keeps_state(self, daemon, monkeypatch):
        # A birth.json from before the interview existed: no re-interview,
        # and the entity's state is not wiped.
        bd.BIRTH_FILE.write_text(json.dumps({"born_at": time.time() - 86400}))
        bd.MEMORY_FILE.write_text(json.dumps({"k": "v"}))
        settled = bd.BubbleDaemon()
        assert settled._birth_phase == "complete"
        assert settled._memory.get("k") == "v"

    def test_rebirth_wipes_previous_entity(self, daemon, monkeypatch):
        fake = _FakeAnswerer()
        fake.install(monkeypatch)
        bd.MEMORY_FILE.write_text(json.dumps({"old": "entity"}))
        bd.SCRATCH_FILE.write_text(json.dumps({"old": "note"}))
        bd.NEEDS_FILE.write_text(json.dumps(
            {"old_need": {"label": "Old", "icon": "x", "importance": 10,
                          "rate_per_hour": 1.0, "metric": "time", "level": 5.0,
                          "created_at": 1.0, "last_satisfied_at": 1.0,
                          "last_tick_at": 1.0}}))
        bd.MODEL_AVATAR_FILE.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        newborn = _fresh_daemon()
        fake.wait_for_delivery(newborn)

        assert "old" not in newborn._memory
        assert newborn._scratch == {}
        assert "old_need" not in newborn._needs
        assert not bd.MODEL_AVATAR_FILE.exists()  # captured requests don't write it

    def test_interview_env_off_means_complete_at_birth(self, daemon, monkeypatch):
        monkeypatch.setenv("BUBBLE_BIRTH_INTERVIEW", "off")
        newborn = _fresh_daemon()
        assert newborn._birth_phase == "complete"
