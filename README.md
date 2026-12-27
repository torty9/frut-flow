# früt Flow

**Free, open-source voice typing and dictation for Mac and Windows.** Hold a key,
talk, let go, and your words are typed wherever your cursor is. The speech to text
runs **on your own computer** (NVIDIA Parakeet), so no audio ever leaves your
machine. No account, no subscription, no API keys, and it works offline after a
one-time model download.

**[Website and downloads: frut.energy/frutflow](https://frut.energy/frutflow)**

```
hold ⌥ (Right Option) ─► 🎤 record ─► 🧠 transcribe on‑device (Parakeet, GPU)
     ─► ✨ cleanup ─► 🩹 fix your proper nouns ─► 📋 paste ─► 👂 learn your edits
```

## Download

[![Download for Mac](https://img.shields.io/badge/Download-for%20Mac-black?style=for-the-badge&logo=apple)](https://github.com/torty9/frut-flow/releases/latest/download/frut-Flow-macOS.dmg)
[![Download for Windows](https://img.shields.io/badge/Download-for%20Windows-0078D4?style=for-the-badge)](https://github.com/torty9/frut-flow/releases/latest/download/frut-Flow-Windows.exe)

**Mac, in one line.** Paste this into Terminal. It checks the download, puts the
app in Applications and opens it:

```bash
curl -fsSL https://raw.githubusercontent.com/torty9/frut-flow/main/install.sh | sh
```

**Mac, with the button.** Open the disk image, drag **frutflow** onto
Applications, and open it from there. The app is signed and checked by Apple; the
first time, macOS asks whether to open something from the internet: click **Open**.

Either way, the app downloads its speech models once (about 3.3 GB), then a
Welcome window walks you through three permissions: Microphone, Accessibility
and Input Monitoring. Nothing else to install. You need an Apple chip (M1 or
newer) and macOS 14 or newer.

**Windows** (10 or 11). Run the installer. If Windows says it protected your PC,
click **More info ▸ Run anyway**. More in [`windows/README.md`](windows/README.md).

**To update**, install it again the same way. Your settings, history and learned
words stay. Coming from version 1.1.0 or older, macOS asks for the permissions
once more, and the Welcome window opens to help.

Once it runs, früt Flow lives in the **menu bar**: its icon shows the state (a
waveform when idle, a red circle while listening, an ellipsis while transcribing,
a warning triangle when something needs attention), and its menu gives you your
recent dictations (click one to copy it), History, Transcribe File, Teach a Word,
Writing Style, Help, Settings and Quit.

## Features

- **On‑device, private** transcription (Parakeet‑MLX on the GPU; `faster‑whisper` fallback).
- **Multilingual** — English, Spanish, and 23 more languages via the Parakeet v3
  model. Pick **Automatic / English / Español** in Settings ▸ General; Automatic detects the
  language of each dictation, and the cleanup rules follow (Spanish spoken
  punctuation, `¿ ¡` spacing, Spanish voice undo like *"borra eso"*).
- **Spoken punctuation** — say *"quote … end quote"* for real `"…"` marks,
  *"new paragraph"*, *"question mark"*, or in Spanish *"abrir comillas"*,
  *"punto y aparte"*, *"signo de interrogación"* — with guards so prose like
  "the trial period" or "punto de vista" is never mangled.
- **Automatic accuracy**: phonetic proper‑noun repair + learns corrections from your
  edits — and spells names the way the **text on screen** already does ("Versal" →
  "Vercel" when Vercel is in the email you're answering), with nothing stored.
- **Writing styles, per app, fully offline** — *Polish* drops false starts and
  repeated words, *Email* adds greeting/paragraphs/sign‑off, *Message* is chat‑ready,
  *Notes* makes bullets. Pick one per app in Settings ▸ Writing (Email in Mail,
  Message in Slack…) and früt Flow switches by itself. It runs on the same
  on‑device model as cleanup — no API key — behind a **faithfulness guard**: if
  the model adds, drops or *answers* anything, your exact words are typed instead.
- **Menu‑bar app** — no Terminal window, no Python to set up: the download
  carries everything it needs.
- **Voice undo — "never mind."** If a whole utterance is *"never mind"* (or *"scratch
  that"*, *"actually never mind"*, …), the previous dictation is deleted instead of
  typed — but only while your cursor is still in the app you dictated into.
  Configurable in `~/.flowdictate/config.json` (`undo_phrases`).

## Windows

There's a Windows version too, built on the same dictation core: hold
**Ctrl + Win**, speak, let go. See [`windows/README.md`](windows/README.md).

## Layout

| Path | What it is |
|---|---|
| [`frutflow/flow.py`](frutflow/flow.py) | The whole app (transcription, hotkey, paste, learning, menu bar). |
| [`windows/`](windows/README.md) | The Windows version: a layer around `flow.py` (keyboard hook, tray, Qt windows, ONNX/llama.cpp engines). |
| [`frutflow/README.md`](frutflow/README.md) | Running from source, permissions, and configuration docs. |
| [`mac/`](mac/build-dmg.sh) and [`install.sh`](install.sh) | Build the Mac download, and the one-line installer. |
| [`release.yml`](.github/workflows/release.yml) | Push a tag `v<version>` to build and test both downloads and draft the release; [`mac/publish.sh`](mac/publish.sh) then publishes it. |
| `frutflow/*.command` / `*.sh` | Launchers, the self‑heal watchdog, and helpers. |
| `frutflow/config.example.json` | Template for `~/.flowdictate/config.json`. |

> From source, the app runs from an in‑place virtualenv (`frutflow/.venv`, not
> committed). See [`frutflow/README.md`](frutflow/README.md).

## License

[MIT](LICENSE) — free to use, modify, and share.
