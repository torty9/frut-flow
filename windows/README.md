# früt Flow for Windows

The same local, private push-to-talk dictation as the Mac app, for Windows 10
and 11 (64-bit). Hold **Ctrl + Win**, speak, let go: your words are typed
wherever your cursor is. Speech recognition and cleanup run on your PC — no
account, no subscription, and your voice never leaves the computer.

## Install (for the person using it)

1. Download
   [**frut-Flow-Windows.exe**](https://github.com/torty9/frut-flow/releases/latest/download/frut-Flow-Windows.exe)
   and run it. There's no administrator prompt; it installs just for you.
   - Windows may show **"Windows protected your PC"**, because the app isn't
     code-signed yet. Click **More info → Run anyway**.
2. The **Welcome** window downloads the speech model (about 660 MB) and the
   cleanup model (about 1.1 GB), once. Keep it open until it says Ready.
3. Click into any text box, **hold Ctrl + Win, say something, let go.**

früt Flow lives in the tray by the clock — the microphone icon. If you don't
see it, click **^** and drag it onto the taskbar so it stays visible. Click it
for History, Transcribe Audio File, Teach a Word, Settings, Restart and Quit;
right-click for the classic menu.

**Good to know**
- **Hands-free:** while holding the keys, tap the key left of **1** (`) to
  keep recording after you let go; tap it again to stop.
- **"Never mind"** on its own deletes your last dictation.
- **Change the key** in Settings ▸ Dictation (any single key, or two modifiers
  together). If Ctrl + Win is awkward, Right Ctrl or a spare F-key works well.
  On keyboards with an **AltGr** key (German, French, Polish, …) avoid Right
  Alt as the hotkey — it is AltGr, so typing @ or € would start a dictation.
  AltGr no longer sets off a Ctrl hotkey, though.
- **Remapped keys work:** a key remapped to the hotkey with PowerToys Keyboard
  Manager or AutoHotkey, a macro pad, or a Remote Desktop session reaches früt
  Flow like the real key (only früt Flow's own typing is ignored).
- **Cleanup** (Settings ▸ Model): *None*, *Basic*, *Light* or *Full*. Light and
  Full use the on-device cleanup model; Light only fixes grammar, punctuation
  and sound-alike words and never changes any other word you said, Full also
  fixes words that were misheard.
- **No sound / no text?** Windows may be blocking the microphone: Settings ▸
  Privacy & security ▸ Microphone ▸ turn on *Let desktop apps access your
  microphone*.
- Apps running **as administrator** can't receive typed text from a normal
  app (a Windows rule), and nothing can type into the lock screen or a UAC
  prompt. There, früt Flow leaves the text on the clipboard — press Ctrl+V.
- **New versions:** früt Flow tells you when there is one. Click the message, or
  **Download früt Flow…** at the tray icon, then download the new version and run
  it. Your settings, history and learned words stay. To find out, it asks GitHub
  once a day for the newest version number and sends nothing about you; you can
  switch that off in Settings ▸ General (*Look for new versions*).
- Your settings, history and learned words are in `%USERPROFILE%\.flowdictate`,
  the models in `%LOCALAPPDATA%\frutflow\models`. The log is
  `%USERPROFILE%\.flowdictate\flow.log` (tray menu ▸ Open Log) — send it along
  if something goes wrong.

## How it relates to the Mac app

The dictation pipeline is **one file shared by both**: `frutflow/flow.py`.
Recording, the transcription worker, cleanup, writing styles and their
faithfulness guard, corrections, fuzzy name repair, voice undo, learning from
your edits, history and stats are the same Python on both systems. This folder
is only the Windows layer around it:

| Mac | Windows (`frutflow_win/`) |
|---|---|
| Parakeet on MLX (Apple GPU) | the same Parakeet model, int8 ONNX on ONNX Runtime (`engines.py`) |
| Qwen2.5 1.5B on MLX | the same Qwen model (GGUF) in llama.cpp's official `llama-server` (`engines.py`) |
| Quartz event tap | low-level keyboard hook (`winplat.py`) |
| NSPasteboard + Cmd-V | Win32 clipboard (kept out of Win+V history) + SendInput Ctrl+V |
| Accessibility API | UI Automation (`uia.py`) |
| macOS system sounds | synthesised look-alikes (`sounds.py`) |
| AppKit menu bar, popover, HUD, windows | PySide6 tray, pop-up, HUD, windows (`ui/`) |
| LaunchAgent | HKCU Run key |

`platform_bind.py` points flow.py's handful of macOS helpers at the Windows
ones at start-up; `app.py`'s `WinFlowApp` *is* `flow.FlowApp` with the event
tap swapped for the hook. `tests/test_core.py` (SharedCodeStaysPortable)
fails if a change to flow.py renames a helper Windows rebinds, or if any
flow.py function the Windows build can reach — followed call by call from the
reused FlowApp methods and every `flow.<name>` the Windows package uses —
touches a macOS module, an NS*/CG*/AX* API or a macOS command-line tool
without being rebound.

Models are pinned to a repository revision and checked against SHA-256 after
download (`models.py`); config.json keeps the Mac's model ids, so a setting
means the same thing on both systems.

## Develop and build

On Windows with Python 3.13 (64-bit):

```bat
cd windows
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements-build.txt
.venv\Scripts\python packaging\fetch_llama.py
.venv\Scripts\python -X utf8 -m frutflow_win --console
```

`-X utf8` is required (flow.py reads its JSON without naming an encoding).
`FRUTFLOW_HOME=C:\some\folder` keeps config/history/log out of your real
`.flowdictate` while testing.

- Tests anywhere: `python -m unittest tests.test_core`
- Live Windows tests (clipboard, hook, Notepad, UI Automation):
  `python -X utf8 -m unittest tests.test_live_windows`
- Build the app folder and installer: `python -X utf8 packaging\build.py`
  (needs Inno Setup 6) → `dist\frutflow-setup-<version>.exe`
- Render every window to PNGs: `frutflow.exe --selftest-ui shots`

CI (`.github/workflows/windows.yml`) does all of that on GitHub's Windows
runners for every change to `windows/` or `frutflow/flow.py` (installing Inno
Setup with Chocolatey if the runner image lacks it), then installs the built
setup, launches it like a user would with on-device cleanup on, waits for
"repair model ready", kills the app's process outright and checks that no
`llama-server.exe` outlived it, and uninstalls it. The cleanup model comes
from the self-test step's download (cached between runs), so that check costs
a model load, not a download. Every action in the workflow is pinned to a
commit SHA (the tag is in the comment next to it); bump them deliberately.

**Releasing:** set `__version__` in `frutflow_win/__init__.py` (it names the
installer, `frutflow-setup-<version>.exe`), commit, then push the tag
`v<version>` on that commit. `.github/workflows/release.yml` fails at once if
the two differ; otherwise it builds and tests both apps and puts the Windows
one on a draft release. `mac/publish.sh` adds the signed Mac app and makes the
release public.

Hotkey internals worth knowing: the hook ignores only events tagged with
`winplat.FRUT_INJECT_TAG` (früt Flow's own SendInput), skips the fake Left
Ctrl Windows sends with AltGr (scan code 0x21D), and drops a held key that
`GetAsyncKeyState` says is up when a combo turns on — key-ups on the secure
desktop (Win+L, Ctrl+Alt+Del, UAC) never reach it; the watchdog also forgets
held keys when the secure desktop takes or returns the keyboard. In hold
mode it also runs the Mac's lost-key-up backstop (`FlowApp._check_lost_key_up`
via `GetAsyncKeyState`): once a capture's hotkey has been seen physically
down, two consecutive "up" reads stop it. (A regular-key hotkey is swallowed
by the hook, so Windows never marks it down and the backstop stays idle.)
`send_paste()` returns False (text stays on the clipboard) when the secure
desktop has the keyboard, the focused app is elevated, or SendInput delivers
fewer events than asked. The HUD waveform reads `Recorder.current_level()` (falling back to an
older flow.py's `.level`; `meter.py`), and test_core fails if flow.Recorder
stops offering it.
