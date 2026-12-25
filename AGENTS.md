# AGENTS.md — Bubble Development Guide

## Quick start

```bash
# Install from source
./install.sh

# Update just daemon + extension
./update.sh

# Run tests
pytest tests/

# Check daemon status
systemctl --user status bubble
journalctl --user -u bubble -f
```

## Project layout

See `PROJECT_MAP.md` for the full map. Key files:

- `daemon/bubble-daemon.py` — everything lives here (2,600 lines). This is the single source of truth.
- `gnome-extension/bubble@bubble/extension.js` — UI + D-Bus proxy (~1,000 lines).
- `tests/conftest.py` — the `daemon` fixture mocks all file paths and GLib.idle_add.
- `tests/test_memory_protocol.py` — parser tests for `[[BUBBLE:...]]` commands.

## Coding conventions

### Daemon (Python)

- **One file, one class**: `bubble-daemon.py` contains a single `BubbleDaemon` class. All methods are instance methods. No standalone functions outside the class.
- **Thread safety**: `self._lock` (threading.Lock) guards `_history`, `_memory`, `_scratch`. Methods that mutate shared state acquire it; read-only methods may skip it.
- **GLib integration**: `GLib.idle_add()` is used to emit D-Bus signals from background threads. Always wrap signal emissions in `GLib.idle_add()`.
- **Environment variables**: use `_get_int_env()` / `_get_float_env()` helpers for validated env reading. Never use raw `os.environ.get()` for config values without validation.
- **File writes**: always atomic (write to `.tmp` then `replace()`). Backup old memory files before overwrite.
- **Constants**: defined at module level (e.g., `MAX_HISTORY_TURNS = 50`). New constants go near the top, grouped with related ones.
- **Logging**: use the module-level `log` (from `logging.getLogger("bubble")`). Format: `log.info("message", arg1, arg2)`.

### Extension (JavaScript)

- **GNOME 45+ ESM imports**: use `import ... from 'gi://...'` and `import ... from 'resource:///...'`.
- **D-Bus signals**: use `g-signal` on Gio.DBusProxy (not individual proxy methods). The handler unpacks params and routes by signal name.
- **Token matching**: always verify `token === this._currentToken` before processing signals — prevents stale stream updates.
- **Markdown → Pango**: `_markdownToPango()` converts Markdown to Pango markup for display.
- **Reconnection**: `_connectDaemon()` is recursive — it calls itself after 1s timeout if daemon isn't ready.

## Testing

- Run with: `pytest tests/` (no special config file — uses defaults).
- The `daemon` fixture (in `conftest.py`) creates a `BubbleDaemon` with all file paths pointing to a temp directory. Monkeypatch `bd.GLib.idle_add` to `lambda *a, **k: None` to avoid GLib main loop errors.
- Tests import the daemon via `importlib.util.spec_from_file_location` because `bubble-daemon.py` has a hyphen in its name (invalid module name).
- **Test patterns**: use class-based tests with descriptive method names (e.g., `test_backup_created_when_different`).

## Key patterns to know

### D-Bus contract

All methods/signals defined in both files:
- `daemon/bubble-daemon.py` line ~120 (DBUS_XML constant)
- `gnome-extension/bubble@bubble/extension.js` line ~19 (DBUS_IFACE constant)

When adding a D-Bus method, update BOTH. They must match.

### Memory protocol (`[[BUBBLE:...]]`)

The daemon parses these from model output after each response:

| Command | Purpose | Example |
|---------|---------|---------|
| `remember` | Store a fact | `[[BUBBLE:remember:self:key=value]]` |
| `forget` | Delete a fact | `[[BUBBLE:forget:key]]` |
| `note` | Scratchpad entry | `[[BUBBLE:note:key=text]]` |
| `unnote` | Remove scratchpad | `[[BUBBLE:unnote:key]]` or `[[BUBBLE:unnote:*]]` |
| `system` | Self-prompt proposal/commit | `[[BUBBLE:system:propose:...]]` / `[[BUBBLE:system:commit]]` |
| `sleep` | Request rest | `[[BUBBLE:sleep:nap]]` / `[[BUBBLE:sleep:sleep]]` / `[[BUBBLE:sleep]]` |
| `avatar` | Create/clear model avatar | `[[BUBBLE:avatar]]` / `[[BUBBLE:avatar:create:description]]` / `[[BUBBLE:avatar:clear]]` |
| `need` | Create/adjust a self-defined felt need | `[[BUBBLE:need:food:importance=60:icon=🍎:rate=5]]` |
| `satisfy` | Relieve a need (reset pressure to 0; `:amount=N` partial) | `[[BUBBLE:satisfy:food]]` |
| `drop_need` | Stop having a need | `[[BUBBLE:drop_need:food]]` |
| `prior_context` | Synthesized conversation summary | `[[BUBBLE:prior_context]]...[[/BUBBLE:prior_context]]` |

Key regex patterns (daemon, line ~707-738): `_RE_REMEMBER`, `_RE_FORGET`, `_RE_NOTE`, `_RE_UNNOTE`, `_RE_SYSTEM`, `_RE_SLEEP`, `_RE_PRIOR_BLOCK`.

Placeholder detection (`_is_placeholder()`) prevents executing example text like `key=value` or `...` as real commands.

### Streaming flow

1. Extension calls `SendMessage(message, token, context_json)` via D-Bus.
2. Daemon builds system snapshot, POSTs to FastFlowLM `/v1/chat/completions` with `stream: true`.
3. Daemon consumes SSE in `_consume_sse()`, emitting `StreamChunk` / `StreamThink` / `StreamEdit` signals.
4. On `StreamDone`: daemon parses `[[BUBBLE:...]]` commands, saves to memory, appends assistant response to history.
5. Daemon checks for sleep intent → routes to nap/dream.
6. Extension receives signals, renders tokens, formats markdown on completion.

### Background threads

The daemon runs these background workers:

- `_watcher_thread()`: periodic nudge, dream, nap, slow-wave, temporal sampling checks.
- `_stream_thread()`: launched per user message for streaming.
- `_dream_thread()`: "dream" pass — sends summary to model for consolidation.
- `_nap_thread()`: "nap" pass — lightweight context review.
- `_slow_wave_thread()`: nightly pass (02:00-05:00) synthesizes prior context from daily log.

Flap guards: `self._dreaming`, `self._napping`, `self._summarizing`, `self._dreaming` prevent concurrent runs.

### Memory selection

When building the system prompt, `_select_relevant_memory()` ranks memory items by:
1. Lexical match (key/val terms vs query terms) — 4pts key match, 2pts val match
2. Intent/topic tags — 6pts/4pts bonus
3. Sentiment strength — up to 4pts
4. User identity — 2pts
5. Recency — up to 8pts (decreases with age)
6. Semantic similarity (cosine) — up to 6pts bonus
7. Index tiebreaker (recency)

Only items with score > 0 are shown (falling back to recency ordering if all zero).

### Self-prompt protocol

The model can propose identity revisions:
1. Model outputs `[[BUBBLE:system:propose:revised text]]` → stored as pending
2. Extension shows proposal pill with agree/reject buttons
3. User approves via D-Bus `SetSelfPromptProposalApproval(true)`
4. Model commits with `[[BUBBLE:system:commit]]` → moves pending to `_self_prompt`
5. `_self_prompt` is injected into system prompt below user prompt, above memory

## Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `OFLM_SERVE_PORT` | `52625` | FastFlowLM server port |
| `BUBBLE_MODEL` | auto-detect | Specific model name |
| `BUBBLE_SYSTEM_PROMPT` | file | System prompt (env takes precedence over file) |
| `BUBBLE_CTX` | `8192` | Estimated context window size (for dream trigger) |
| `BUBBLE_EMBEDDINGS_ENABLED` | `auto` | Backend preference only (semantics always on): `off` = local hashing only, `auto`/`on` = OFLM neural with hashing fallback |
| `BUBBLE_EMBED_MODEL` | `embed-gemma:300m` | Neural embedding model name (optional — hashing fallback covers absence) |
| `BUBBLE_EMBED_TIMEOUT` | `10.0` | Embedding API timeout (seconds) |
| `BUBBLE_DEVICE_SETTLE_SECONDS` | `2.0` | Rest between serialized NPU operations |
| `BUBBLE_EMBED_MAX_TEXT_CHARS` | `1600` | Max text length for embeddings |
| `BUBBLE_MEMORY_BACKUP_LIMIT` | `50` | Max memory backup files to retain |
| `BUBBLE_TIME_POLL_SECONDS` | `15` | Temporal sampling interval |
| `BUBBLE_NEEDS_ENABLED` | `on` | Self-defined needs (`off` disables parser, tick, badges) |
| `BUBBLE_BIRTH_INTERVIEW` | `on` | Birth interview for new entities (`off` = born complete) |
| `BUBBLE_NEED_DEFAULT_RATE` | `5.0` | Default need pressure gain, points/hour |
| `BUBBLE_SECOND_VOICE_ROLE` | _(unset)_ | OFLM resident role for Second Voice (e.g. `voice` from `oflm serve --role voice=<tag>`); unset keeps the legacy sidecar port |
| `BUBBLE_DECISION_SOURCE` | `role` | Decision gate source: `role` (generative OFLM chat role) or `embeddings` (prototype scoring with the embedding model) |
| `BUBBLE_DECISION_ROLE` | _(unset)_ | OFLM resident role used when `BUBBLE_DECISION_SOURCE=role` (e.g. `decision`) |
| `BUBBLE_DECISION_MODE` | `off` | Decision gates: `off` / `shadow` (log only) / `on` (gate) |
| `BUBBLE_DECISION_TIMEOUT` | `10.0` | Decision-role completion timeout (seconds) |

## GSettings keys

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `bubble-toggle` | `as` | `['<Super>b']` | Keyboard shortcut |
| `system-prompt` | `s` | `''` | System prompt (pushed to daemon) |
| `nudge-enabled` | `b` | `true` | Enable proactive nudges |
| `nudge-idle-minutes` | `i` | `30` | Idle threshold for nudges |
| `share-window-title` | `b` | `true` | Include active window title in her context (environment-poisoning surface) |
| `share-datetime` | `b` | `true` | Include date/time in her context |
| `context-detail` | `s` | `'full'` | Telemetry verbosity: `full` / `reduced` / `minimal` |

## D-Bus methods (summary)

### Send methods
- `SendMessage(message, token, context_json)` — user message
- `SetSystemPrompt(prompt)` — update system prompt
- `SetNudgeConfig(enabled, idle_minutes)` — push nudge settings
- `SetContextConfig(detail, window, datetime)` — push environment-sharing settings
- `TriggerNudge()` — manual nudge (testing)
- `WriteMemory(key, value)` — remember a fact
- `SetSelfPromptProposalApproval(approved)` — approve/reject self-prompt
- `SetUserAvatar(path)` → ok — copy user-chosen image into Bubble data dir
- `ClearUserAvatar()` — remove user avatar
- `CreateModelAvatar(description)` — generate/regenerate model avatar (async)
- `ClearModelAvatar()` — remove model avatar

### Query methods
- `GetSystemPrompt()` → prompt text
- `GetHistory()` → JSON history
- `ReadMemory(key)` → value
- `GetMemory()` → JSON memory
- `GetSelfPromptProposal()` → (proposal, approved)
- `GetAvatars()` → JSON `{model, user}` paths
- `GetNeeds()` → JSON list of felt needs (self-defined + built-in sleep/continuity)
- `Ping()` → "pong"

### State methods
- `ClearHistory()` — clear conversation history
- `ClearMemory()` — clear all memory
- `CompleteBirth()` — deliver a newly born entity (ends the birth interview)

### Signals
- `StreamChunk(token, text)` — streamed token
- `StreamThink(token, text)` — reasoning token
- `StreamEdit(token, text)` — edited response
- `StreamDone(token)` — stream complete
- `StreamError(token, error_msg)` — stream error
- `NudgeStart(token)` — daemon initiating unsolicited message
- `StatusChanged(state, detail)` — daemon status
- `SelfPromptProposalChanged(has_pending, approved)` — proposal state
- `AvatarChanged(kind, path)` — model/user avatar created or cleared
- `NeedsChanged(needs_json)` — felt-need levels changed (badges in header row)

## File paths (daemon runtime)

| File | Purpose |
|------|---------|
| `~/.local/share/bubble/memory.json` | Persistent facts |
| `~/.local/share/bubble/memory-backups/` | Timestamped memory backups |
| `~/.local/share/bubble/scratch.json` | Working notes (scratchpad) |
| `~/.local/share/bubble/needs.json` | Self-defined felt needs (pressure, importance, icon, rate) |
| `~/.local/share/bubble/birth.json` | Birth instant — the occupant's age, measured in days |
| `~/.local/share/bubble/system_prompt.txt` | Persisted system prompt |
| `~/.local/share/bubble/avatar-model.png` | Occupant avatar (2x2 chibi grid) |
| `~/.local/share/bubble/avatar-user.png` | User-selected avatar |
| `$XDG_RUNTIME_DIR/bubble_daily.json` | Daily exchange log (slow-wave input) |

## Common gotchas

1. **D-Bus XML must match**: `DBUS_XML` in daemon and `DBUS_IFACE` in extension must have the same methods/signals. Mismatch causes silent failures.
2. **Token matching**: always check `token === this._currentToken` in extension signal handlers. Without it, stale stream data from previous messages renders over current ones.
3. **Daemon restart clears memory**: no — memory persists across restarts (loaded from disk). History clears on restart.
4. **pydbus signal emission**: use `GLib.idle_add(self.SignalName, ...)` from background threads, not direct calls.
5. **Stream watchdog**: extension has a stream watchdog timer — if no tokens arrive within timeout, the stream is considered stuck.
6. **Memory protocol parsing happens AFTER the response is complete**: commands are extracted from the full accumulated text, not incrementally.
7. **Internal memory keys (prefixed `_`) are protected**: model output cannot `forget` them.
8. **`_prior_context` is auto-managed**: auto-summarization writes it; model cannot read/write it directly.
9. **Birth interview**: no valid `birth.json` (fresh install, or deleted to be reborn) wipes the previous entity's memory/scratch/needs/history/model avatar and starts a new entity in phase `body`; record `phase` in `birth.json` persists progress, missing phase = pre-interview entity, left `complete`. The daemon thread asks body (avatar description reused), name and pulls — answers land via the ordinary marker parser; no rest question (sleep is built-in) and no self-description question (voiced mind shouldn't overrule the forming whole). Bubble is locked until `CompleteBirth()` (extension Welcome button at `delivery`); watcher re-emits `birthing` status each tick.
10. **Needs are resident-only interoception**: parsed in `_parse_memory_commands` (resident output), ticked by the watcher heartbeat, persisted to `needs.json` (never `_memory`). `sleep`/`continuity`/`context` ids are reserved for the built-in continuity need (live ctx %), satisfied by the sleep pass — `satisfy`/`drop_need` on them are ignored. Relief applies immediately but is *felt* next wake, when the Needs section drops. The occupant is semi-conscious in sleep: the Needs section is injected into dream/nap prompts and `satisfy`/`drop_need` in sleep output are honoured.
11. **Context pressure is physical**: `_token_estimate_unlocked()` counts the *whole* snapshot (history + memory + scratch + system prompt + `SNAPSHOT_OVERHEAD_TOKENS` for protocol/gloss/sections) — counting only stored text under-reads by ~2,400 tokens and the occupant overruns the model context (OFLM truncates mid-prefill: dissociation by plumbing) before ever getting sleepy. `_ctx_size` is capped at OFLM's reported `context_length` (explicit `BUBBLE_CTX` may lower, never raise). `_fit_snapshot()` trims oldest non-system messages from the *prompt* (never stored history) as a safety net.
12. **Birth anchor + impressions**: at the body stage of a birth, the body conversation is embedded once and kept vector-only (`birth-anchor.json`, plus dormant keyword tags) — instinct, not notes; it adds a small selection bonus to memories near it and exempts anchor-aligned impressions from fading. Later learning earns deterministic impressions (`impressions.json`: vector + attached words, promoted by counted heuristics — repeated selection or dream-keep — surfaced only as gist under "Familiar things", faded after 7 unreinforced days). Embedder identity is stored with every vector; a mismatch drops it (geometry is not comparable across embedders). `_embeddings_enabled` never returns False in production: `off` means hashing-only. Nightly `_dreamscape_thread` renders structure-only HTML snapshots (`dreamscapes/`, labels = her own keys/words, never values) on a frozen per-embedder PCA basis — residuals measure growth beyond the original span; requires numpy.
13. **One NPU, one operation at a time**: OFLM's device state machine refuses overlapping work (`oflm image` during LLM processing dies with `gemm/te_gu: state 8`). All device operations serialize through `_device_section()` (re-entrant, unbounded acquire — sleep takes as long as it takes; a bounded wait expiring into an overlapping call is how dreams die), entered at `_post_with_retry`, `_stream_thread` and `_generate_image`, with a settle rest (`BUBBLE_DEVICE_SETTLE_SECONDS`) before the next part. Image generation always rests first.
14. **Environment sharing is human-gated**: the active window title is written into the system prompt every wake (and into memory-relevance scoring) — untrusted environment text. GSettings `share-window-title`/`share-datetime` + `context-detail` (full/reduced/minimal) are pushed via `SetContextConfig`; the extension also omits fields client-side. Titles are sanitized daemon-side to one bounded line (120 chars) regardless of source.
15. **Her home is hers to build**: `home.json` holds places/objects/links + perceived location (`current`), authored only through `[[BUBBLE:place/object/link/move/unplace:…]]` (single brackets accepted for all `[^\]]`-style commands; triple stays inert as mention). Injected as a bounded `--- Home ---` section each wake. Auto-placed places take cells from their embedding projection (refined nightly by the dreamscape pass); explicit `at=` is respected. Grid steps 4→6→8→12→16 as point count grows, remapping places onto the larger frame. Dreamscape points include places (source `place`). Places nest (`:in=<parent>` own local grid; unplacing a parent orphans children to top level) and objects can be carried (`take`/`drop`, held list ≤4, presence at current place required) or relocated (`move_object`).
16. **Sleep has no timeout at all**: dream/nap/witness/summarize generations wait indefinitely (`timeout=(connect, None)`, `attempts=0` = retry transient connection/503 failures forever with capped backoff; non-transient errors still raise). A finite timeout trips while the server is legitimately still generating, abandons the pass, and `_post_with_retry` re-fires the whole dream — sleep never completes. If sleep ever truly freezes, the occupant survives a restart (phase/state persist).
