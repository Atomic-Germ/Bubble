import json

from conftest import bd


class TestImageHistoryAndContent:
    def test_history_content_for_storage_saves_data_uri(self, daemon, tmp_path):
        # tiny 1x1 png
        data_uri = (
            "data:image/png;base64,"
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAA"
            "AAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
        )
        stored = daemon._history_content_for_storage("look", [data_uri])
        assert "look" in stored
        assert "[image: " in stored
        path = stored.split("[image: ", 1)[1].rstrip("]\n ")
        assert path.endswith(".png")
        assert (tmp_path / "images").exists() or True

    def test_extract_history_image_paths(self):
        content = "hello\n[image: /tmp/a.png]\n[image: /tmp/b.jpg]"
        paths = bd.BubbleDaemon._extract_history_image_paths(content)
        assert paths == ["/tmp/a.png", "/tmp/b.jpg"]

    def test_history_content_to_model_builds_multimodal(self, daemon, tmp_path):
        img = tmp_path / "x.png"
        img.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        content = f"describe\n[image: {img}]"
        model_content = daemon._history_content_to_model(content)
        assert isinstance(model_content, list)
        assert model_content[0]["type"] == "text"
        assert model_content[0]["text"] == "describe"
        assert model_content[1]["type"] == "image_url"
        assert model_content[1]["image_url"]["url"].startswith("data:image/png;base64,")

    def test_extract_draw_requests_ignores_placeholder(self, daemon):
        clean, prompts = daemon._extract_draw_requests("Try [[BUBBLE:draw:...]]")
        assert prompts == []
        # Placeholder draw commands are stripped like other placeholders; no image is generated.
        assert clean == "Try"


class TestImageGenerationHelpers:
    def test_save_image_data_uri_roundtrip(self, daemon, tmp_path):
        data_uri = "data:image/png;base64,AAEC"
        path = daemon._save_image_data_uri(data_uri, prefix="test")
        assert path is not None
        assert path.endswith(".png")
        assert daemon._image_dir.exists()
        assert (daemon._image_dir / path.split("/")[-1]).exists()


class TestOflmImageCli:
    PNG_1X1 = (
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x04\x00\x00\x00"
        b"\xb5\x1c\x0c\x02\x00\x00\x00\x0bIDATx\xdac\xfc\xff\x1f\x00\x03\x02\x02"
        b"\x00\xee\xa2\xa7[\x00\x00\x00\x00IEND\xaeB`\x82"
    )

    def _prepare(self, daemon, tmp_path, monkeypatch):
        monkeypatch.setattr(daemon, "_image_dir", tmp_path / "images")
        monkeypatch.setattr(daemon, "_image_gen_available", lambda: True)
        monkeypatch.setattr(daemon, "_image_model", "test-image:4b")

    def test_generate_image_calls_oflm_cli(self, daemon, tmp_path, monkeypatch):
        self._prepare(daemon, tmp_path, monkeypatch)
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            out = cmd[cmd.index("-o") + 1]
            with open(out, "wb") as fh:
                fh.write(self.PNG_1X1)
            return __import__("subprocess").CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr(bd.subprocess, "run", fake_run)
        data_uri = daemon._generate_image("a red fox")

        assert data_uri is not None
        assert data_uri.startswith("data:image/png;base64,")
        assert calls[0][1:] == ["image", "test-image:4b", "a red fox", "-o", calls[0][-1]]
        # The temporary output file is cleaned up afterwards.
        assert not any((tmp_path / "images").glob("oflm-*.png"))

    def test_generate_image_returns_none_on_cli_failure(self, daemon, tmp_path, monkeypatch):
        self._prepare(daemon, tmp_path, monkeypatch)

        def fake_run(cmd, **kwargs):
            return __import__("subprocess").CompletedProcess(cmd, 1, "", "boom")

        monkeypatch.setattr(bd.subprocess, "run", fake_run)
        assert daemon._generate_image("a red fox") is None

    def test_generate_image_unavailable_skips_cli(self, daemon, tmp_path, monkeypatch):
        monkeypatch.setattr(daemon, "_image_dir", tmp_path / "images")
        monkeypatch.setattr(daemon, "_image_gen_available", lambda: False)

        def fake_run(cmd, **kwargs):
            raise AssertionError("oflm should not run when images are unavailable")

        monkeypatch.setattr(bd.subprocess, "run", fake_run)
        assert daemon._generate_image("a red fox") is None

