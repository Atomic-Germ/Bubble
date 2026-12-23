"""The Bubble chat template (examples/bubble-llama31.chat_template.jinja).

The template keeps the plain example's ChatML framing byte-for-byte, but
when the system block is Bubble's own (it carries the daemon's
"--- Memory protocol ---" section) it wraps that block in a minimal
gloss: a short orientation on top (the state belongs to a continuing
entity; the serving model is interchangeable, coder-and-repository
style) and a terse definition of each section plus the marker syntax
at the bottom, where a small chat-tuned model actually attends. As
little framing as possible: the gloss never tells the entity what to
feel, want, or do. Every other conversation (dream prompts, summaries,
second voice, sidecar) must render exactly like the plain template,
and every command example in the gloss must be one the daemon's
parser would accept rather than a placeholder it ignores.
"""

import re
from pathlib import Path

import pytest

jinja2 = pytest.importorskip("jinja2")

from jinja2 import Environment

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def _render(filename, messages):
    path = EXAMPLES / filename
    if not path.exists():
        pytest.skip(f"examples/ not present in this checkout ({filename})")
    env = Environment()
    template = env.from_string(path.read_text())
    return template.render(messages=messages)


PLAIN = "llama31.chat_template.jinja"
BUBBLE = "bubble-llama31.chat_template.jinja"

PLAIN_CONVERSATIONS = [
    [{"role": "user", "content": "hi"}],
    [
        {"role": "system", "content": "You are helpful."},
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
        {"role": "user", "content": "again?"},
    ],
    [
        {"role": "system", "content": "No user turn yet."},
        {"role": "assistant", "content": "opening line"},
    ],
]


class TestPlainParity:
    """Non-Bubble conversations render exactly like the example template."""

    @pytest.mark.parametrize("messages", PLAIN_CONVERSATIONS)
    def test_identical_to_example(self, messages):
        assert _render(BUBBLE, messages) == _render(PLAIN, messages)

    def test_marker_in_user_text_does_not_trigger_teaching(self):
        messages = [
            {"role": "system", "content": "You are helpful."},
            {"role": "user", "content": "what is --- Memory protocol ---?"},
        ]
        out = _render(BUBBLE, messages)
        assert "State for this turn" not in out
        assert out == _render(PLAIN, messages)

    def test_list_content_renders_text_and_image_placeholder(self, daemon):
        # The daemon sends multimodal turns as content-part lists; the plain
        # example template would crash on those (str + list).
        messages = [{
            "role": "user",
            "content": [
                {"type": "text", "text": "look at this"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,xx"}},
            ],
        }]
        assert _render(BUBBLE, messages) == (
            "<|im_start|>user\nlook at this\n[image]<|im_end|>\n<|im_start|>assistant\n"
        )


class TestBubbleTeaching:
    """Bubble's own system block gets the primer, exactly once."""

    def test_primer_wraps_daemon_system_block(self, daemon):
        context = {"datetime": "Tuesday, December 16 2025 21:14", "window": "Chapter 4 draft"}
        telemetry = daemon._gather_telemetry()  # acquires the lock itself
        with daemon._lock:
            system = daemon._build_system_content(context, telemetry, "hello")
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": "hello"},
        ]
        out = _render(BUBBLE, messages)

        assert out.count("--- State for this turn ---") == 1
        assert out.count("--- Reading this state ---") == 1
        # Orientation precedes the daemon's text; the gloss closes the
        # system block so it lands nearest generation.
        assert out.index("--- State for this turn ---") < out.index("--- Needs (felt state) ---")
        assert out.index("--- Memory protocol ---") < out.index("Reading this state")
        assert out.index("Reading this state") < out.index("<|im_end|>")
        # The daemon's own text is preserved verbatim between the primers.
        assert system in out

    def test_primer_not_duplicated_when_already_present(self, daemon):
        system = "--- State for this turn ---\nalready taught\n\n--- Memory protocol ---\n"
        out = _render(BUBBLE, [{"role": "system", "content": system}])
        assert out.count("--- State for this turn ---") == 1
        assert "Reading this state" not in out

    def test_minimal_framing(self, daemon):
        # The gloss carries as little framing as possible: it defines what
        # each section is and the marker syntax, and nothing else -- no
        # resident role-play, no helpful-assistant routine. The entity the
        # state belongs to survives model swaps and interprets it itself.
        telemetry = daemon._gather_telemetry()  # acquires the lock itself
        with daemon._lock:
            system = daemon._build_system_content({}, telemetry, "")
        out = _render(BUBBLE, [{"role": "system", "content": system}])
        top = out.split(system)[0]
        primer = out[out.index("Reading this state"):]
        primer = primer[:primer.index("<|im_end|>")]

        assert len(primer) < 3200  # a gloss, not a second system prompt
        for framing in ("resident", "help"):
            assert framing not in top.lower()
            assert framing not in primer.lower()
        # The deframing device: serving model as interchangeable tooling
        # reading persistent state, coder-and-repository style.
        assert "coding model reads a repository" in top
        assert "no role here to stay in character for" in primer

    def test_every_primer_example_is_parser_clean(self, daemon):
        # Render a real Bubble system block and inspect only the primer.
        telemetry = daemon._gather_telemetry()  # acquires the lock itself
        with daemon._lock:
            system = daemon._build_system_content({}, telemetry, "")
        out = _render(BUBBLE, [{"role": "system", "content": system}])
        primer = out[out.index("Reading this state"):]

        # Every [[BUBBLE:...]] example in the primer (excluding the
        # deliberate triple-bracketed "mention, do not execute" example)
        # must carry concrete arguments the parser accepts -- no literal
        # key=value, NAME, "..." or your-self-prompt placeholders.
        for m in re.finditer(r"\[\[BUBBLE:([^\]]+)\]\]", primer):
            start, end = m.span()
            if start > 0 and primer[start - 1] == "[":
                continue
            if end < len(primer) and primer[end] == "]":
                continue
            arg = m.group(1).split(":", 1)[1] if ":" in m.group(1) else ""
            assert not daemon._is_placeholder(arg), m.group(0)
            assert not arg.lower().startswith("name:"), m.group(0)

    def test_primer_shaped_reply_parses(self, daemon):
        # A reply shaped exactly like the primer's worked examples must
        # execute: remember (both sources), note, need + satisfy, forget.
        reply = (
            "Nice -- the porch quotes belong together.\n"
            "[[BUBBLE:remember:user:focus=finishing the chapter 4 draft]]\n"
            "[[BUBBLE:remember:self:tempo=evening talks go better when I ask one question at a time]]\n"
            "[[BUBBLE:note:thread=comparing two porch quotes]]\n"
            "[[BUBBLE:need:unsent_letters:importance=60:icon=✉:rate=4]]\n"
            "[[BUBBLE:satisfy:unsent_letters]]\n"
            "[[BUBBLE:forget:old_address]]"
        )
        with daemon._lock:
            daemon._memory["old_address"] = "12 Gone Street"
            clean, changed = daemon._parse_memory_commands(reply)

        assert changed is True
        assert "[[BUBBLE" not in clean
        assert daemon._memory["focus"] == "[user] finishing the chapter 4 draft"
        assert daemon._memory["tempo"].startswith("[self] evening talks")
        assert daemon._scratch["thread"] == "comparing two porch quotes"
        assert daemon._needs["unsent_letters"]["importance"] == 60
        assert "old_address" not in daemon._memory
