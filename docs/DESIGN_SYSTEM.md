# Design System — Personal AI

Visual direction: **minimal and futuristic, not decorative.** Dark charcoal by
default, purple/blue accent, rounded panels, clean typography, smooth but
lightweight transitions. A light theme is a first-class option. The interface
must always make the assistant's current state obvious.

Implementation: tokens live in `app/interface/themes/` (Stage 2). Prefer Qt
palette + QSS variables over ad-hoc inline styles. No external UI framework.

## 1. Color tokens

### Dark theme (default)

| Token | Hex | Use |
|---|---|---|
| `bg/base` | `#0E1014` | Window background |
| `bg/elevated` | `#151922` | Sidebar, top bar, elevated panels |
| `surface` | `#1B202B` | Cards, message bubbles (assistant), inputs |
| `surface/hover` | `#232938` | Hover / selected rows |
| `border` | `#2A3140` | 1px hairlines, input borders |
| `text/primary` | `#F2F4F8` | Main text |
| `text/secondary` | `#A7B0C0` | Timestamps, metadata |
| `text/muted` | `#6F7A8C` | Hints, disabled |
| `accent/primary` | `#7C5CFF` | Primary buttons, active nav, focus |
| `accent/hover` | `#9277FF` | Hover state |
| `accent/blue` | `#4F8CFF` | Secondary accent, user bubble tint |
| `accent/gradient` | `#7C5CFF → #4F8CFF` | Brand mark, waveform, speaking pulse |
| `success` | `#34D399` | Speaking complete, connected |
| `warning` | `#FBBF24` | Interrupted, minor alerts |
| `error` | `#F87171` | Error states, destructive actions |
| `info` | `#60A5FA` | Transcribing / listening |

### Light theme

| Token | Hex | Use |
|---|---|---|
| `bg/base` | `#F4F6FB` | Window background |
| `bg/elevated` | `#FFFFFF` | Sidebar, panels |
| `surface` | `#FFFFFF` | Cards, inputs |
| `surface/hover` | `#EEF1F8` | Hover / selected rows |
| `border` | `#DDE3EE` | Hairlines |
| `text/primary` | `#131722` | Main text |
| `text/secondary` | `#5B6475` | Metadata |
| `text/muted` | `#8A94A6` | Hints |
| `accent/primary` | `#6847F5` | Primary buttons, active nav |
| `accent/blue` | `#3B7BF6` | Secondary accent |

Semantic colors keep the same hue family, slightly darkened for contrast on light.

### Assistant state colors

States are shown by **label + icon + color** (never color alone):

| State | Color | Indicator |
|---|---|---|
| Idle | `text/muted` | Static dot / mic outline |
| Listening | `accent/blue` | Soft pulsing ring, live low-amplitude waveform |
| Speech detected | `info` | Brighter waveform while user talks |
| Transcribing | `info` | Small progress shimmer |
| Thinking | `accent/primary` | Three-dot / gradient shimmer |
| Generating speech | `#C084FC` | Waveform fades in |
| Speaking | `success` | Animated waveform driven by playback amplitude |
| Interrupted | `warning` | Brief flash + "Interrupted" label |
| Error | `error` | Inline banner with Retry when possible |
| Offline | `text/muted` | Cloud-off icon + "Offline — check connection" |

## 2. Typography

Font stack (Qt `QFont` fallbacks in this order):

- UI Latin: `Segoe UI Variable Text`, `Segoe UI`, sans-serif
- Japanese: `Yu Gothic UI`, `Meiryo UI`, `Meiryo`
- Devanagari (Nepali): `Nirmala UI`
- Monospace (code/timings): `Cascadia Code`, `Consolas`

| Style | Size / weight | Use |
|---|---|---|
| Display | 28 px / 600 | Voice page headline, empty-state title |
| H1 | 22 px / 600 | Page titles |
| H2 | 18 px / 600 | Section headers |
| Body | 14 px / 400, line-height 1.5 | Chat messages, controls |
| Body strong | 14 px / 600 | Names, labels |
| Small | 12 px / 400 | Timestamps, captions, status |
| Mono | 12–13 px / 400 | Activity timings, logs |

Do not hard-code font families outside theme helpers.

## 3. Spacing, radius, sizing

- **Grid:** 4 px base — 4, 8, 12, 16, 20, 24, 32, 40.
- **Radius:** sm 8 (inputs, chips), md 12 (buttons, bubbles), lg 16 (cards),
  xl 20 (panels, dialogs), pill 999 (status pills).
- **Sidebar:** 244 px wide, collapsible to 64 px (icons only).
- **Window:** default 1180 × 760, minimum 960 × 640; resizable.
- **Touch targets:** interactive controls ≥ 36 × 36 px; primary mic button 64 px.
- **Borders:** 1 px hairlines; selected/active states use accent tint + 2 px indicator.

## 4. Motion

| Token | Duration | Use |
|---|---|---|
| `motion/fast` | 120 ms | Hover, press, focus |
| `motion/normal` | 180 ms | Page cross-fade, panel reveal |
| `motion/slow` | 260 ms | Voice state transitions |

- Easing: `ease-out` / cubic-bezier(0.2, 0.8, 0.2, 1); no bounce/elastic.
- Waveform/pulse animations run **only while active** (listening, speaking)
  and update at ~24–30 fps from already-available audio chunk amplitude — no
  extra audio processing, no continuous timers when idle.
- Respect reduced-motion preference: replace pulses with static state badges.
- Target: animations stay well under a few percent CPU on the Core 3 laptop.

## 5. Core components (Stage 2)

| Component | Key states |
|---|---|
| `Sidebar` / `NavItem` | default, hover, active, collapsed |
| `TopBar` | page title, connection/model badge, theme toggle |
| `MessageBubble` | user (right, accent-tinted), assistant (left, surface), system/error; hover actions: Copy, Retry, Speak (voice mode) |
| `ChatComposer` | empty/focus, typing, send enabled/disabled, mic button, voice-mode button |
| `VoicePanel` | waveform canvas, state label, language/voice chips, mute, stop speaking, interrupt flash |
| `ConversationListItem` | title, preview, timestamp, hover actions (rename/delete) |
| `MemoryCard` | content, edit, delete, timestamp |
| `SettingsSection` | grouped rows with labels, controls, inline validation text |
| `StatusBanner` | info / warning / error / offline, optional action button |
| `EmptyState` | icon + short title + hint/action |
| `ConfirmDialog` | destructive confirmations (delete conversation/history) |
| `ActivityMetric` | label, value, unit, sparkline (optional) |

## 6. Layout guidelines

- **Chat page:** scrollable message list (max content width ~760 px, centered),
  composer pinned at bottom with rounded surface, mic + send buttons inside.
- **Voice page:** centered hero area with large animated waveform/orb, state
  label beneath, current language + voice chips, bottom control bar (mute,
  stop speaking, switch to chat). Keep it calm and uncluttered.
- **Settings:** left sub-navigation (General, AI, Voice, Performance, Privacy)
  + right form panel; changes apply immediately where safe and persist.
- **Activity:** cards for response timings (capture → STT → first token →
  completion → TTS first audio → total), RAM/CPU, model status, recent errors.
- **Dialogs:** rounded 20 px, dimmed backdrop, destructive action styled `error`.

## 7. Iconography

- Line icons, 20 × 20 px, 1.75 px stroke, rounded caps, stored as SVG in
  `assets/icons/` (plus a single accent "spark" brand mark).
- Use platform-independent SVGs rendered through `QSvgRenderer`/`QIcon`.
- Sound cues (optional, subtle) live in `assets/sounds/`; all optional and
  volume-respecting.

## 8. Accessibility

- Text contrast ≥ 4.5:1 on its background; never convey state by color only.
- Visible 2 px accent focus ring on keyboard focus; full tab navigation.
- Keyboard shortcuts: send (Enter; Shift+Enter newline), stop generation (Esc),
  mute mic (Ctrl+M), new conversation (Ctrl+N) — configurable later.
- Japanese and Devanagari text must render correctly at all sizes; test with
  real Japanese/Nepali strings in Stage 2.
- Respect Windows text scaling; layouts use layouts/spacers, not fixed pixels
  everywhere.
