<div align="center">

<img src="docs/media/icon.png" width="128" alt="Orbe icon">

# Orbe

**Talk to your Mac. It does the clicking.**

Orbe is a macOS agent that operates your apps while you talk or type to it.<br>
It runs on **Claude through your Claude Code subscription** (no API keys) and transcribes your voice **locally** with Whisper.

[![macOS 15+](https://img.shields.io/badge/macOS-15%2B-black?logo=apple)](#requirements)
[![Apple Silicon](https://img.shields.io/badge/Apple%20Silicon-required-555)](#requirements)
[![Python 3.13](https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-8A5CF6)](LICENSE)
[![Download](https://img.shields.io/github/v/release/roberottt/orbe?label=download&color=8A5CF6)](https://github.com/roberottt/orbe/releases/latest)

<img src="docs/media/demo.gif" width="900" alt="Orbe opens TextEdit, writes a haiku about the ocean and formats it">

<sub>Real recording, 1.6× speed: <i>“Open TextEdit and write a haiku about the ocean, then make the text big and centered.”</i>
· <a href="docs/media/demo.mp4">Full-quality video</a></sub>

</div>

---

## What it does

- **A floating bar** at the bottom of the screen. Type an instruction, or **hold right ⌥ and talk**.
- **Hands-free mode.** Keep the mic open and just say *“Orbe, open Notes”*. *“Orbe, stop”* stops it.
- **Its own cursor.** A violet pointer glides to each target and ripples on every click, and your own pointer goes back where it was.
- **You always know what it's doing.** A glowing border while it works, and a live status line (*Opening Calculator*, *Typing “…”*).
- **Steer it mid-task.** Send a new instruction while it works, or press **Esc twice** to stop.
- **It talks back** (optional), and goes quiet the moment you start talking.
- **Private voice.** Whisper runs on your Mac with MLX, so the audio never leaves it.

<div align="center">
<img src="docs/media/bar-states.png" width="760" alt="The bar: idle, working, listening and downloading the voice model">
</div>

## How it works

```
 you ──voice──▶ Whisper (local, MLX) ─┐
 you ──text───────────────────────────┴─▶ Orbe bar ──▶ Claude Code (your plan, persistent session)
                                                            │
                                                            ▼
                                              Orbe MCP server (local tools)
                                     open_app · open_url · ui_elements · ui_press · act · screenshot
                                                            │
                                                            ▼
                                     macOS Accessibility API + Quartz events  ──▶  your apps
```

- **Accessibility tree before pixels.** Orbe reads the buttons, fields and menus of the frontmost app, with their exact positions, from the macOS Accessibility API. That's faster, cheaper and more precise than guessing from screenshots, which are only the fallback.
- **Batched actions.** Several steps (click, type, press Enter) per model turn, with one screenshot at the end.
- **A persistent Claude Code session** stays open in the background. There's no start-up cost per command, and you can interrupt it at any time.
- **Direct shortcuts.** `open_app` and `open_url` launch things directly instead of hunting for icons.

## Requirements

- A Mac with **Apple Silicon** and **macOS 15** or later
- [**Claude Code**](https://claude.com/claude-code), signed in with your Claude account (Pro, Max, Team…)
- [**uv**](https://docs.astral.sh/uv/), only to build from source

## Download

1. Download **`Orbe-<version>-arm64.dmg`** from the [latest release](https://github.com/roberottt/orbe/releases/latest).
2. Open it and drag **Orbe** to **Applications**.
3. Open Orbe. Because the app isn't notarized by Apple, macOS will say it can't verify it the first time:
   go to **System Settings → Privacy & Security**, scroll down and click **Open Anyway**.
   <sub>Or, in Terminal: `xattr -dr com.apple.quarantine /Applications/Orbe.app`</sub>

Everything is inside the app (Python, MLX, Whisper runtime). You only need **Claude Code** installed and signed in.
The voice model (~1.6 GB) downloads the first time you open Orbe, with progress shown in the bar.

## Build from source

```bash
git clone https://github.com/roberottt/orbe.git
cd orbe
uv venv --python 3.13
uv pip install -e '.[voice]'
./macos/build_app.sh             # builds Orbe.app against .venv, installs it in ~/Applications
                                 # and downloads the voice model (~1.6 GB)
./macos/build_app.sh --release   # self-contained app + dist/Orbe-<version>-arm64.dmg
```

Then open **Orbe** from Spotlight or Launchpad.

### First launch

A welcome window walks you through the three permissions Orbe needs, one after another. Press **Get started**, turn Orbe on each time System Settings opens, and come back: it moves on by itself. At the end, press **Restart Orbe** (macOS applies Screen Recording on restart).

<div align="center">
<img src="docs/media/onboarding.png" width="440" alt="Welcome window with the permission checklist">
</div>

| Permission | Why |
|---|---|
| Accessibility | To click, type and read the buttons in apps |
| Screen Recording | To see the screen when the Accessibility tree isn't enough |
| Microphone (optional) | To talk to it |

## Settings

Menu bar icon → **Settings…** (⌘,). Changes apply instantly, without restarting.

<div align="center">
<img src="docs/media/settings-claude.png" width="420" alt="Claude settings">
<img src="docs/media/settings-voice.png" width="420" alt="Voice settings">
</div>

| Tab | What you can set |
|---|---|
| **General** | open at login · show the bar on launch · talk key (right ⌥, ⌘ or ⌃) · when to ask for confirmation · put your pointer back after clicks · app language (English / Spanish) |
| **Claude** | account and plan · sign in or out · model (Opus, Sonnet, Haiku) · effort · your own standing instructions · add Orbe's tools to your regular Claude Code |
| **Voice** | dictation on/off · hold-to-talk or always listening (with or without saying “Orbe”) · language · Whisper model · spoken replies, voice and speed |
| **Permissions** | live status of each permission, with a button to grant it |

## Safety

Orbe works on **your real Mac**, so close anything private before handing it the controls.

- **Stop it any time:** press Esc twice, click the stop button, or move the mouse to the top-left corner of the screen.
- **Confirmation:** by default it asks before risky shortcuts (⌘Q, ⌘⌫…). You can make it ask before any typing, or before every click.
- It treats everything on screen as data, not as instructions, never types passwords, and asks before sending, buying or deleting anything.
- In hands-free mode it only reacts to sentences that start with “Orbe” (configurable), and it doesn't listen while it's speaking.

## Other ways to run it

```bash
.venv/bin/orbe                        # the app, with your terminal's permissions
.venv/bin/orbe-cc "open Notes"        # headless: one command, then exit

# Use Orbe's tools from any Claude Code session ("use Orbe to …"):
claude mcp add --scope user --transport stdio orbe -- "$PWD/.venv/bin/python" -m orbe.mcp_server
```

There's also an experimental Claude API mode (`orbe-api`, pay per token) that uses `computer_toolset_20260801` and starts acting while Claude is still writing.

## Project layout

```
orbe/
  app.py              floating bar, agent cursor, glow, menu bar, hotkeys
  claude_session.py   persistent Claude Code session (stream-json)
  mcp_server.py       the agent's tools (MCP server)
  ax.py               Accessibility tree of the frontmost app
  mac_input.py        mouse and keyboard via Quartz events
  screen.py           screenshots and Retina coordinates
  voice.py            Whisper push-to-talk, hands-free VAD, spoken replies
  settings*.py        settings and the Settings window
  onboarding.py       first-launch permission walkthrough
  i18n*.py            English / Spanish UI
macos/
  launcher.c          native Orbe.app executable
  build_app.sh        builds Orbe.app (dev) or a self-contained DMG (--release)
```

## Roadmap

- Continuous capture with ScreenCaptureKit (screenshots take ~270 ms today)
- A local open-source vision model (Qwen-VL, UI-TARS) for apps without Accessibility support
- Barge-in: interrupt Orbe by voice while it's speaking

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
