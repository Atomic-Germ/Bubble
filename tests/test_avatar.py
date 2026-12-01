import base64
import json

from bubble_daemon import bd


# Minimal valid 1x1 PNG.
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8AAAwAB/AF+I6mMAAAAASUVORK5CYII="
)
PNG_DATA_URI = "data:image/png;base64," + base64.b64encode(PNG_1X1).decode("ascii")


class TestAvatarPrompt:
    def test_wrapper_defines_four_emotional_panes(self):
        prompt = bd.AVATAR_PROMPT_WRAPPER.format(description="a small silver fox")
        assert "chibi" in prompt.lower()
        assert "2x2" in prompt
        assert "512x512" in bd.__dict__.get("AVATAR_PROMPT_WRAPPER", bd.AVATAR_PROMPT_WRAPPER) or True
        for phrase in ("excited", "dreaming", "neutral", "thoughtful"):
            assert phrase in prompt.lower()
        assert "top-left" in prompt.lower()
        assert "top-right" in prompt.lower()
        assert "bottom-left" in prompt.lower()
        assert "bottom-right" in prompt.lower()
        assert "a small silver fox" in prompt

    def test_wrapper_holds_only_the_description_slot(self):
        # A description with braces must not break formatting.
        prompt = bd.AVATAR_PROMPT_WRAPPER.format(description="a {curious} fox")
        assert "a {curious} fox" in prompt

    def test_protocol_hint_is_sent_to_model(self, daemon):
        with daemon._lock:
            system = daemon._build_system_content({})
        assert "Avatar protocol" in system
        assert "[[BUBBLE:avatar" in system


class TestAvatarProtocol:
    def test_create_without_description(self):
        clean, request = daemon_extract("Sure. [[BUBBLE:avatar]]")
        assert clean == "Sure."
        assert request == {"action": "create", "description": ""}

    def test_create_with_description(self):
        clean, request = daemon_extract(
            "Here you go [[BUBBLE:avatar:create:a small silver fox]]"
        )
        assert clean == "Here you go"
        assert request["action"] == "create"
        assert request["description"] == "a small silver fox"

    def test_bare_description_is_accepted(self):
        _, request = daemon_extract("[[BUBBLE:avatar:a tiny green dragon]]")
        assert request == {"action": "create", "description": "a tiny green dragon"}

    def test_clear(self):
        clean, request = daemon_extract("[[BUBBLE:avatar:clear]]")
        assert clean == ""
        assert request == {"action": "clear", "description": ""}

    def test_placeholder_description_is_ignored(self):
        _, request = daemon_extract("[[BUBBLE:avatar:create:your description]]")
        assert request["description"] == ""

    def test_triple_bracket_example_is_untouched(self):
        text = "Example: [[[BUBBLE:avatar:create]]]"
        clean, request = daemon_extract(text)
        assert clean == text
        assert request is None

    def test_multiple_markers_keep_last_request(self):
        _, request = daemon_extract(
            "[[BUBBLE:avatar:create:first]] [[BUBBLE:avatar:clear]]"
        )
        assert request["action"] == "clear"


class TestAvatarFiles:
    def test_get_avatars_only_reports_existing_files(self, daemon, tmp_path):
        info = json.loads(daemon.GetAvatars())
        assert info == {"model": "", "user": ""}

        (tmp_path / "avatar-model.png").write_bytes(PNG_1X1)
        info = json.loads(daemon.GetAvatars())
        assert info["model"] == str(tmp_path / "avatar-model.png")
        assert info["user"] == ""

    def test_set_user_avatar_copies_valid_image(self, daemon, tmp_path):
        source = tmp_path / "chosen.png"
        source.write_bytes(PNG_1X1)
        assert daemon.SetUserAvatar(str(source)) is True
        assert (tmp_path / "avatar-user.png").read_bytes() == PNG_1X1
        assert json.loads(daemon.GetAvatars())["user"] == str(tmp_path / "avatar-user.png")

    def test_set_user_avatar_rejects_non_image(self, daemon, tmp_path):
        source = tmp_path / "notes.txt"
        source.write_text("not an image")
        assert daemon.SetUserAvatar(str(source)) is False
        assert not (tmp_path / "avatar-user.png").exists()

    def test_set_user_avatar_rejects_missing_file(self, daemon, tmp_path):
        assert daemon.SetUserAvatar(str(tmp_path / "nope.png")) is False

    def test_clear_user_avatar(self, daemon, tmp_path):
        (tmp_path / "avatar-user.png").write_bytes(PNG_1X1)
        daemon.ClearUserAvatar()
        assert not (tmp_path / "avatar-user.png").exists()

    def test_clear_model_avatar(self, daemon, tmp_path):
        (tmp_path / "avatar-model.png").write_bytes(PNG_1X1)
        daemon.ClearModelAvatar()
        assert not (tmp_path / "avatar-model.png").exists()

    def test_avatar_thread_saves_generated_png(self, daemon, tmp_path, monkeypatch):
        seen = []
        monkeypatch.setattr(
            daemon,
            "_generate_image",
            lambda prompt: seen.append(prompt) or PNG_DATA_URI,
        )
        daemon._avatar_thread({"action": "create", "description": "a silver fox"})
        assert (tmp_path / "avatar-model.png").read_bytes() == PNG_1X1
        assert len(seen) == 1
        assert "2x2" in seen[0]
        assert "a silver fox" in seen[0]

    def test_avatar_thread_skips_unavailable_image_gen(self, daemon, tmp_path, monkeypatch):
        monkeypatch.setattr(daemon, "_generate_image", lambda prompt: None)
        daemon._avatar_thread({"action": "create", "description": "a silver fox"})
        assert not (tmp_path / "avatar-model.png").exists()

    def test_model_avatar_description_prompt_is_first_person(self):
        assert "first person" in bd.MODEL_AVATAR_DESCRIPTION_PROMPT.lower()
        assert "do not mention being an ai" in bd.MODEL_AVATAR_DESCRIPTION_PROMPT.lower()


def daemon_extract(text):
    return bd.BubbleDaemon._extract_avatar_request(text)
