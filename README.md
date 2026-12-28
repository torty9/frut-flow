# früt Flow

**früt Flow is a free, open-source dictation app for Mac and Windows, and an offline
alternative to other speech-to-text apps.** Hold a key, talk, let go, and your words
are typed wherever your cursor is. The speech to text runs **on your own computer**
(NVIDIA Parakeet), so no audio ever leaves your machine. No account, no subscription,
no weekly word limit, no API keys, and it works offline after a one-time model
download.

**More than five times faster than Wispr Flow, a competing paid speech-to-text app, in our
own test:** the text is there 0.09 seconds after you let go of the key, against 0.52.
[How we tested](https://frut.energy/frutflow#speed)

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

**Mac, with the button.** Open the disk image, drag **früt Flow** onto
Applications, and open it from there. The app is signed and checked by Apple; the
first time, macOS asks whether to open something from the internet: click **Open**.

Either way, the app downloads its speech models once (about 3.3 GB), then a
Welcome window walks you through three permissions: Microphone, Accessibility
(called *Device Control and Data Access* in macOS 27.0 to 27.2, and *System & App
Protection Override* since 27.3) and Input Monitoring. It tells you what to click.
Nothing else to install. You need an Apple chip (M1 or newer) and macOS 14 or newer.

**Windows** (10 or 11). Run the installer. If Windows says it protected your PC,
click **More info ▸ Run anyway**. More in [`windows/README.md`](windows/README.md).

**To update**, wait until früt Flow tells you there is a new version. Your settings,
history and learned words stay.

- **On a Mac**, click **Update Now** and it does the rest. The box *Install new versions
  automatically from now on* is ticked at first; untick it if you want to be asked each
  time.
  If you clicked **Later**, choose **Update to früt Flow…** in its menu.
- **On Windows**, click the message, or click the früt Flow icon by the clock and choose
  **Download früt Flow…**. Then download the new installer and run it.

To find out, früt Flow asks GitHub once a day for the newest version number. It sends
nothing about you, and you can switch it off in Settings ▸ General.

Version 1.3.0 and older don't tell you yet: quit früt Flow and install it again the same
way. Coming from version 1.1.0 or older, macOS asks for the permissions once more, and the
Welcome window opens to help.

Once it runs, früt Flow lives in the **menu bar**: its icon shows the state (a
waveform when idle, a red circle while listening, an ellipsis while transcribing,
a warning triangle when something needs attention), and its menu gives you your
recent dictations (click one to copy it), History, Transcribe File, Teach a Word,
Writing Style, Help, Settings and Quit.

## Features

- **On‑device, private** transcription (Parakeet‑MLX on the GPU; `faster‑whisper` fallback).
- **Works while you talk** (Mac): it transcribes and cleans up in your pauses, so most
  of the text is ready when you let go of the key. On an M5 or newer it also uses the
  chip's neural accelerators (macOS 26.2 or newer).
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

## Questions

**Is früt Flow really free?** Yes. It's free and open source under the MIT license.
There's no trial, no paid plan and no account.

**How is it different from other speech-to-text apps?** Many of them work in the cloud, so
your voice goes to a server. Many also want an account, or money once your free words
run out. früt Flow runs on your own computer and is free, with no account and no weekly
limit.

**Does it work offline?** Yes. It downloads its speech models once (about 3.3 GB on a
Mac, 1.8 GB on Windows). After that it needs no internet.

**Which computers does it run on?** Macs with an Apple chip (M1 or newer) and macOS 14 or
newer, and PCs with 64-bit Windows 10 or 11. There's no phone or Linux version.

**How long can one recording be?** 2 minutes. You can change that in Settings, up to 10.

**How fast is it?** In our own test, more than five times faster than Wispr Flow: with
the same 63 recordings, the text was there 0.09 seconds after letting go of the key,
and Wispr Flow's after 0.52. früt Flow was quicker every time (version 1.3.1, middle
values, December 2026). Older Macs take longer, and we haven't timed Windows. früt Flow
isn't connected to Wispr Flow or its makers.
[How we tested](https://frut.energy/frutflow#timing)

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
