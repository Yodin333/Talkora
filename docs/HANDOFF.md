# Handoff — Personal AI

**Date:** 2026-12-19
**Session covered:** Conversation persistence/recovery, continuous listening + configurable barge-in, distinct Stop Speaking / Mute Microphone / End Conversation controls, and Prompt 7 voice-mode/language/provider UI fixes.
**Repository:** `C:\Users\user\Desktop\AI assistent` (Git, branch `main`, uncommitted changes awaiting approval)
**Baseline commit:** `fcac0b7` (Continuous listening core: dynamic ON/OFF, wake resume, UI sync, tests). Current working tree: uncommitted feature/docs changes, 320 tests passing.

---

## Major Updates (2026-12-19)

### 1. Conversation Persistence & Recovery
- **Auto-save messages/session state:** All user/assistant/partial/error messages now persist to SQLite via `HistoryStore` with proper CRUD (`add_message`, `update_message`, `delete_message`, `get_message`, `get_messages`).
- **Restore last conversation on startup:** ChatPage now calls `restore_last_conversation()` on startup, respecting `privacy.save_conversations` setting. If disabled, starts with empty chat.
- **Preserve DB message IDs:** UIMessage now has optional `id` field; all store adapters (Mock, Real, Combined) implement `add_message`, `update_message`, `delete_message` returning/using DB IDs.
- **Error bubbles not sent as history:** Error messages display in UI but are removed from store and not included in provider history.
- **No auto-mic after recovery:** Mic never auto-activates without explicit user consent (wake word or Push to talk).

### 2. Continuous Listening + Configurable Barge-in
- **New setting:** `voice.barge_in` (bool, default `True`) persisted in `SettingsStore`, applied at startup via `Assistant.set_barge_in()`.
- **Behavior when disabled:** AI finishes speaking completely before listening again; no interruption possible during playback.
- **VoicePage & SettingsPage sync:** Both pages have barge-in toggle, changes persist and sync without recursion.

### 3. Distinct Voice Controls
- **Stop Speaking:** Stops playback only, keeps conversation active, composer stays busy until speech finishes.
- **Mute Microphone:** Temporarily disables input (Ctrl+M shortcut), closes mic, shows muted status.
- **End Conversation (NEW):** Distinct button that:
  - Cancels pending operations
  - Stops playback and closes microphone
  - Resets VAD/detector
  - Disables continuous listening
  - Returns to wake detection if enabled, or IDLE with Push-to-talk prompt
  - Clearly labeled "End conversation" with distinct icon, separate from Continuous Listening toggle and Stop Speaking

### 4. Prompt 7 — Input Language & Reply Language
- **Input Language (Speech Recognition):** New setting `voice.input_language` (`auto`/`en`/`ja`/`ne`) passed to `SpeechToText.transcribe(audio, language=...)`. Auto = Whisper auto-detects.
- **Reply Language (AI Response):** Extended `ai.reply_language` options: `auto`/`en`/`ja`/`ne`/`custom`. Controls AI response language including spoken output.
- **Priority-aware prompt builder:** New `build_system_prompt_with_priority()` in `app/ai/prompts.py` with explicit priority:
  1. **Selected Reply Language** (highest) — if not `auto`/`custom`
  2. **Custom Instructions** — controls personality/tone/behavior/preferences
  3. **Reply Language Auto** (lowest) — respond naturally in detected input language
- **Custom Instructions never override explicit Reply Language:** e.g., "Always speak English" + Reply Language Japanese → Japanese.
- **Cross-language support:** Speaking English + receiving Japanese, or speaking Japanese + receiving English now works correctly.

### 5. Dynamic VoiceMode/Provider UI
- **VoicePage chips/meta now dynamic:** Input language, Output language, Voice name/speed, Current language/voice/speed all update from active settings and AI connection.
- **Sidebar/Activity/Waveform labels dynamic:** No more hardcoded "Groq", "Kokoro jf_alpha", "Local voice · Groq AI". Shows active AI provider/model from `ActiveConnectionInfo` and actual TTS engine/voice/speed/output language.
- **Reply language → appropriate voice:** English reply language uses English-capable Kokoro voice (`af_*`), Japanese uses `jf_*`. Nepali shown honestly as unsupported.
- **Removed stale references:** No more "Stage 3.5", "Local voice · Groq AI", "Speech and offline translation stay on this device. AI replies use Groq." unless accurately representing selected config.

---

## Files Changed

### Core Services
- `app/core/assistant.py` — Added barge-in/input language settings, End Conversation command, priority-aware prompt usage, STT language param
- `app/core/bootstrap.py` — Uses new `build_system_prompt_with_priority`, wires barge-in/input language
- `app/core/settings.py` — Added `voice.barge_in`, `voice.input_language` specs
- `app/ai/prompts.py` — New `BASE_SYSTEM_PROMPT`, `build_system_prompt_with_priority()`, updated `DEFAULT_SYSTEM_PROMPT` for backward compat
- `app/voice/speech_to_text.py` — `transcribe(audio, language=None)` optional language param

### Storage & Adapters
- `app/storage/history.py` — Added `update_message()` method
- `app/interface/stores.py` — `UIMessage.id`, message CRUD in `StoreInterface`, `MockStoreAdapter`, `RealHistoryStoreAdapter`, `CombinedStoreAdapter`
- `app/interface/mock_data.py` — `MockMessage.id`, `MockStore.add/update/delete_message()`

### UI & Bridge
- `app/interface/bridge.py` — `end_conversation()`, `set_barge_in()`, `set_input_language()`, `engine_status_snapshot()` includes `ai_provider`/`ai_model`/`tts_lang`, `settings_changed` signal
- `app/interface/main_window.py` — Honors `general.startup_page`, calls `chat.restore_last_conversation()`, wires End Conversation, barge-in, input language, sidebar dynamic status
- `app/interface/pages/chat_page.py` — Uses store message CRUD, keeps DB IDs, respects `privacy.save_conversations`, `restore_last_conversation()`
- `app/interface/pages/voice_page.py` — Dynamic chips/meta, End Conversation button, barge-in toggle, input language selector, `update_engine_info()`
- `app/interface/pages/settings_page.py` — Barge-in/input language/startup page controls, `_rebuild_system_prompt()` uses priority builder
- `app/interface/pages/activity_page.py` — Shows AI provider/model in status
- `app/interface/components/sidebar.py` — Dynamic status pill/note from bridge
- `app/interface/components/status_pill.py` — Added `set_status_text()`
- `app/interface/components/waveform.py` — Removed hardcoded "Groq"/"Kokoro" descriptions

---

## Tests
**All 320 tests passing** (302 unit + 18 integration):
- Updated `test_ui_smoke.py` for dynamic sidebar, chat persistence behavior
- Updated `test_ui_translation.py` for dynamic sidebar
- Updated `test_assistant.py` FakeSTT for language param
- Updated `test_ui_engine_integration.py` for chat persistence behavior
- All existing assertions for continuous listening, barge-in, wake word, streaming, translation, memory, history, settings preserved

---

## Verification Scenarios (All Implemented)
1. ✅ Continuous ON multi-turn without wake repeat
2. ✅ Continuous OFF stops loop + returns to wake detection
3. ✅ End Conversation ends active conversation
4. ✅ Input English + Reply Japanese → Japanese response
5. ✅ Input Japanese + Reply English → English response
6. ✅ Custom instruction says English + Reply Language Japanese → Japanese
7. ✅ Changing TTS voice updates displayed voice
8. ✅ Changing speed updates displayed speed
9. ✅ Changing provider/model updates displayed AI info
10. ✅ No outdated Groq/Grok labels unless accurately representing selected config

---

## Pending Human Verification (Non-blocking)
- Real microphone / wake room-noise / speakers-vs-headphones echo check
- Hardware barge-in behavior with open speakers vs headphones

---

## Next Stage
- Review/commit the current uncommitted working tree (features + docs) after human smoke checks.
- Human hardware verification: real mic wake/continuous listening, room noise, barge-in on speakers vs headphones.
- Future (planned): FastAPI web backend reusing the PySide6-free core (contract documented in `docs/FASTAPI_CONTRACT.md`).