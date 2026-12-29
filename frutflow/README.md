# früt Flow

früt Flow is a free, open-source dictation app for Mac and Windows. Hold a hotkey,
speak, release, and your words are typed into whatever app you're focused on.

This page is about the Mac version: running it from source, permissions and
settings. To just use it, get the [download](https://frut.energy/frutflow), which is
signed by früt Flow's maker and approved by Apple. The Windows version has
[its own page](../windows/README.md).

Everything runs **on your machine** — Parakeet on the Apple-Silicon GPU by
default. No account, no subscription, no API keys, and no audio or text ever
leaves your computer. It's 100% free.

```
   hold ⌥ (right Option) ─► 🎤 record ─► 🧠 transcribe on-device (Parakeet, GPU)
        ─► ✨ cleanup ─► ✍️ write it in this app's style (optional, on-device)
        ─► 🩹 fix your proper nouns (yours + the ones on screen)
        ─► 📋 paste ─► 👀 watch your edits & learn them automatically
```

## Why it's accurate (the part that stops you editing)

Four layers stack so you rarely have to fix anything — all **on-device, automatic**:

1. **A strong, fast model by default.** NVIDIA **Parakeet** (`parakeet-tdt-0.6b`)
   running on the Apple-Silicon **GPU** via MLX — fast *and* accurate, with
   punctuation and capitalization built in. It renders names as near-misses
   (e.g. *Vercel* → "Versal") rather than unrelated words, which the next layer
   repairs. (`faster-whisper distil-large-v3` is still available as a CPU fallback.)
   Now and then such a model goes blank and leaves out half a sentence. früt Flow
   notices sound without words, listens to that spot once more, and puts in what was
   missing. A softer voice behind you, a radio for example, is not picked up that way.
   It can also stop writing periods in the middle of a long dictation. Then it writes that
   stretch once more, and a pause counts as the end of a sentence. The words stay the same.
2. **Phonetic proper-noun repair.** After transcription, near-miss words are
   snapped to your known vocabulary using sound-alike + edit-distance matching
   ("Versal" → "Vercel", "Frut" → "früt"), with guards so real words are never
   touched: an ordinary dictionary word dictated as such ("phone", "call",
   "fruit") is left alone, and three-letter acronyms are never fuzzy targets
   (say "call" with "CLI" in your vocabulary and you still get "call"). Want a
   real word remapped anyway ("fruit" → "früt")? Teach it explicitly — exact
   taught corrections always apply.
3. **Names from the screen in front of you.** The email you're answering already
   says *Vercel*, so früt Flow reads the focused text field and the window title
   and offers their proper nouns to that same repair step for this one dictation —
   "Versal" becomes "Vercel" without anyone teaching it. It's deliberately
   stricter than your own vocabulary: a higher match score, and it only replaces
   a token that isn't an ordinary word ("Austin" is never rewritten to the
   "Austen" on screen). A name that sounds exactly like another is spelled the way it
   stands there: "Hi John" becomes "Hi Jon" in the chat with Jon Smith (English only).
   No model involved, so it works in every cleanup mode. The
   text is read through the permission paste already needs, used in memory, and
   never stored or logged (`"context_awareness": false` turns it off; so does
   Settings ▸ Writing ▸ **Match names on screen**).
4. **Automatic learning from your edits.** When you fix a word right after it's
   pasted, früt Flow notices, confirms it's a genuine mis-hear (not a change of
   mind) by how similar the two words *sound*, and learns it — so it never gets
   that word wrong again. **You never run a "teach" command.**

## Install

Most people want the ready-made app: the **Download** section of the
[main README](../README.md#download) has a button and a one-line install, and
neither needs Homebrew or Python. The rest of this page is for running früt Flow
from source, and for its settings.

## Requirements (from source)

- macOS 14 (Sonoma)+ on Apple Silicon
- [Homebrew](https://brew.sh) (used to install the PortAudio audio library)
- Python 3.10–3.14 (3.12 recommended; the installer uses it)

## Terminal installer (the older route)

This one keeps the code in `~/Applications/frut-flow`, where you can edit it.
Build its unsigned installer disk image:

```bash
./package-dmg.sh
```

Send the generated `dist/frut-flow-mac-installer-YYYY-MM-DD.dmg`. Your friend
opens the disk image and double-clicks **`Install frut Flow.command`**. It
offers to install Homebrew and Python 3.12 when needed, installs the local
dependencies, creates `~/Applications/frutflow.app`, enables on-device repair
cleanup, and downloads the local models once:

- Parakeet for speech recognition
- Qwen for on-device correction/cleanup

No API key or cloud code is needed. Because the disk image is not Developer ID
signed or notarized, macOS may require the one-time **System Settings ▸ Privacy
& Security ▸ Open Anyway** approval.

For the smallest possible attachment, send **`Install frut Flow from
GitHub.command`** instead. It downloads the latest app from the GitHub `main`
branch at the moment it runs, so commit and push the current repo before
sending it. (Once there is a tagged release, set `FRUTFLOW_REF` at the top of
that file to `tags/<tag>` to pin it.)

Re-running either installer upgrades in place. It keeps a working `.venv`, and
it deletes app files that an earlier install copied but the new version no
longer ships (tracked in `~/Applications/frut-flow/.installed-files`); anything
else in that folder is left alone.

## Quick start

```bash
cd "frutflow"
chmod +x run.sh
./run.sh --setup     # writes ~/.flowdictate/config.json + prints permissions
./run.sh             # creates a venv, installs deps, and runs
```

`run.sh` makes a `.venv` (from Homebrew's `python@3.12` when it is installed,
otherwise any Python 3.10–3.14 it finds; it refuses 3.15+, for which
onnxruntime has no macOS build yet), installs the Python deps, and launches the
app. An existing `.venv` on a supported Python is reused, never rebuilt. The
**first run downloads the speech model once** (about 2.5 GB for the default Parakeet
model); after that it works fully offline.

You can also just double-click **`Start früt Flow.command`** in Finder to launch
it in a Terminal window.

## Make a shareable installer zip

From this project folder:

```bash
./package-mac.sh
```

That creates a clean download at `dist/frut-flow-mac-share-YYYY-MM-DD.zip`.
Send or upload that zip. The recipient unzips it, double-clicks
**`Install frut Flow.command`**, and the installer copies the app files to
`~/Applications/frut-flow`, creates `~/Applications/frutflow.app`, installs the
Python dependencies, enables on-device repair cleanup, preloads Parakeet and
Qwen, and shows the one-time macOS permission steps.

Because this is not Developer ID signed/notarized, macOS may show an "Apple
cannot verify" warning. For a no-warning public download, build a signed and
notarized `.dmg` or `.pkg` with an Apple Developer account.

### Manual install (if you prefer)

```bash
brew install portaudio python@3.12
"$(brew --prefix python@3.12)/bin/python3.12" -m venv .venv && source .venv/bin/activate
pip install -r requirements.lock   # exact, tested-together, hash-checked versions (Python 3.12)
                                   # …or requirements.txt for the ">=" floors
python flow.py --setup
python flow.py
```

`requirements.txt` says *what* früt Flow needs; `requirements.lock` records the
exact versions it is developed against. `run.sh` installs from the lock whenever
the venv's Python matches the one named in the lock's header, so a new install
gets a known-good combination rather than whatever resolves that day. Every pin
in the lock carries its PyPI sha256 hashes, so pip refuses a download that does
not match; after changing pins, run `python3 hash-lock.py` to refresh them.

## Grant macOS permissions (one-time)

In **System Settings ▸ Privacy & Security**, grant these to the program that
launches `flow.py` (Terminal, iTerm, or VS Code):

- **Microphone** — to hear you
- **Accessibility** — to paste/type into other apps. It is called *Device Control and
  Data Access* in macOS 27.0 to 27.2, and *System & App Protection Override* since 27.3
- **Input Monitoring** — to detect the global hotkey

**On macOS 27.3 and later**, *System & App Protection Override* has no switch to turn on.
You add the app instead:

1. Click **+** under the list and choose the app.
2. Click **Override System Protections**, not **Choose Apps** (the one macOS highlights).
   With Choose Apps it can't type.
3. Scroll down, click every **OK**, then **Allow**. The red warning is normal for apps
   that type.

An app that is already in the list can't be added again. If you clicked Choose Apps,
select the app in the list, click **−**, and start again with **+**. While the app
types, macOS may show a small mark with a number in the menu bar. That is normal.

After granting, **fully quit and reopen** that program.

## Usage

1. Run `./run.sh`. You'll see `früt Flow is running.`
2. Click into any text field (Slack, browser, Notes, your editor…).
3. **Hold Right Option, speak, then release.** Right after that, the cleaned-up
   text is pasted at your cursor.

Quit with `Ctrl-C`. (If you installed with `Install frut Flow.command`, the
app also starts at login and a small watchdog relaunches it if it ever dies;
use the menu-bar **Quit** or **`Quit frutflow.command`** to stop it, and drag
`~/Applications/frutflow.app` to the Trash to uninstall — the watchdog stops
on its own once the app is gone.)

## Languages (English, Spanish, and 23 more)

Pick your language in **Settings ▸ General ▸ Language**:

- **Automatic** — the engine detects the language of each dictation. Great if you
  switch between English and Spanish mid-day. Selecting it also switches the
  Parakeet model to the **Multilingual** v3 checkpoint (25 languages, Spanish
  included), which detects the spoken language on its own and punctuates
  Spanish properly (`¿…?`, `¡…!`, accents).
- **English / Español** — lock it to one language (slightly more accurate if
  you only ever use one).

Details the app handles for you:

- Choosing Automatic or Español automatically uses a **multilingual model**: the
  English-only Parakeet v2 is swapped for v3, and on the Whisper backend the
  English-only `distil-large-v3` is swapped for `large-v3-turbo`. Each swap is
  a one-time download: Settings fetches the model while you keep dictating, then
  offers **Restart Now**.
- Cleanup is language-aware: Spanish text gets Spanish spoken-punctuation
  commands, RAE-style spacing for `¿ ¡`, and a fail-closed Spanish filler list
  (words like *este*, *pues*, or *eh* are never stripped).
- The classic Whisper silence hallucinations, English **and** Spanish
  ("Thanks for watching!", "Subtítulos realizados por la comunidad de
  Amara.org", "[Música]"…), are filtered out in every cleanup mode.
- Voice undo also understands Spanish: say **"borra eso"**, **"olvídalo"**,
  **"elimina eso"**, or **"deshaz eso"**.

### Lists, paragraphs, emails and corrections

Just talk. früt Flow lays the text out the way you would have typed it
(`smart_format`, **Smart formatting** in Settings ▸ Writing). It is a set of
rules, not a model, and takes about a millisecond. English only for now; it
needs `cleanup` to be anything but `"none"`.

| Say | Get |
|---|---|
| "I need three things. One, milk. Two, eggs. Three, bread." | `I need three things:` then `1. Milk` · `2. Eggs` · `3. Bread`, a line each |
| "Step one, open the app. Step two, …" · "First, … second, … third, …" · "Number one, …" | the same numbered list |
| "Shopping list, bullet point milk, bullet point eggs" | `Shopping list:` then `- Milk` · `- Eggs` |
| "Here's the list: apples, oranges, bread." | bullets, because you called it a list; "I need apples, oranges and bread" stays a sentence |
| "Goals for this week. Finish the draft, clean the garage, and call Grandma." (you paused behind the title) | `Goals for this week:` then `- Finish the draft` · `- Clean the garage` · `- Call Grandma`. The same behind "Agenda for Monday", "Supplies", "Action items", "Things I need to do today" and other titles, from three points up. "The plan is to wash, dry, and fold everything" stays a sentence |
| "Steps to reproduce. Open the app. Click on Settings. Toggle dark mode." · "Questions for the landlord. Is the heating included? When can we move in? Who pays for repairs?" | the title, then a numbered list · the title, then a bullet for each question |
| a long dictation | paragraphs, split where the topic changes ("Anyway, …", "Also, …") or where you paused |
| "Hi Sarah, thanks for … Thanks, Tom." | greeting, body and sign-off on their own lines. In a mail app a plain "Hi, …" is enough, and a closing "Thanks, and sorry for the delay." gets its own line, too. In other apps a text of 60 words and more that begins with "Hey Marcus, …" is laid out the same way |
| "Hey, Marcus. I've sent you the file." | `Hey Marcus, I've sent you the file.` |
| "Let's meet at two, actually three." · "Tuesday, no wait, Friday" | `Let's meet at three.` · `Friday`. "Yes for one, no for two" is an answer and stays |
| "Send it to Karen. No wait, send it to Tom." · "on the left, no wait, on the right" | `Send it to Tom.` · `on the right`. "Turn off the TV. Actually, turn off the lights too" is two things to do, and both stay |
| "I just, I just want to know" | `I just want to know`. "A long, long day" stays |
| "at nine fifteen AM" · "how about four fifteen?" · "push the call to two fifteen" | `at 9:15 AM` · `How about 4:15?` · `Push the call to 2:15`. "See you at five" stays |
| "twenty-five dollars" · "two hundred and fifty euros" · "two and a half million dollars" · "under a hundred words" | `$25` · `€250` · `$2.5 million` · `under 100 words`. "I told you a hundred times" stays |
| "The coffee was four fifty and the bagel was three twenty five." · "Call me at five one two, five five five, zero one four seven." | `The coffee was $4.50 and the bagel was $3.25.` · `Call me at 512-555-0147.` A price without the word "dollars" only where the thing can't cost anything else, and only if your computer is set to a country that pays in dollars. "Dinner was one eighty" stays |
| "due on the twelfth" · "the twenty third of June" · "December twenty fourth and twenty fifth" | `due on the 12th` · `the 23rd of June` · `December 24 and 25` |
| "a sixteen week plan" · "a ten year old" · "minus four degrees" · "on a scale of one to ten" | `a 16-week plan` · `a 10-year-old` · `-4 degrees` · `on a scale of 1 to 10` |
| "room three twelve" · "seat twenty two A" · "twelve forty Birchwood Lane" · "in Q four" · "port eight thousand" | `room 312` · `seat 22A` · `1240 Birchwood Lane` · `in Q4` · `port 8000` |
| "Can you send me the file", with your voice falling at the end | `Can you send me the file?` |
| "Best, Torsten.", and you are Thorsten | `Best,` then `Thorsten`: your own name under a mail is spelled the way it is in your user account. Anybody else's stays (English only, `fuzzy_correct` has to be on) |
| "laura dot jensen at gmail dot com" · "example dot com slash pricing" · "source slash header dot tsx" · "localhost colon three thousand" | `laura.jensen@gmail.com` · `example.com/pricing` · `source/header.tsx` · `localhost:3000`. "I work at example.com" and "I wrote to Mike at Cars.com" stay |
| "Q and A" · "a B plus" · "watching T V" · "a three D printer" | `Q&A` · `a B+` · `watching TV` · `a 3D printer` |
| "the use effect hook" · "a web hook" · "clawed code" · "an eleven labs voice" · "post gres" | `the useEffect hook` · `a webhook` · `Claude Code` · `an ElevenLabs voice` · `Postgres`: names of tools and technical words that the speech model writes by ear (`fuzzy_correct` has to be on for these, as it is by default) |
| "What should we get for mom's birthday?" | `… for Mom's birthday?` "My mom" stays small |
| "I went to the store. Because we needed milk." (you paused in the middle of the sentence) | `I went to the store because we needed milk.` (with `cleanup: "local"`) |
| "The dishwasher is broken again, can you call the repair guy tomorrow?" (two sentences in one breath) | `The dishwasher is broken again. Can you call the repair guy tomorrow?` (with `cleanup: "local"`) |

For the last two the cleanup model reads the sentence both ways, and the mark changes only
if one of them is clearly better. No word changes. It does this in your pauses. A mark in the
words right before you let go of the key mostly stays as it was heard, because nobody should
have to wait for a comma. If you say marks yourself ("period", "comma", "dash"), none is changed.

Numbers from ten up are written in digits. Smaller ones stay the way they were heard ("two
kids"), and so does a number under a hundred that opens a sentence ("Twenty people came").

When in doubt it leaves the text alone: "Press one for sales, two for support"
is a sentence and stays one. In a spreadsheet or a search field everything stays
on one line (Google Sheets and search fields are recognised through **Match names
on screen**, so leave that on). History keeps what you said whenever a correction
took something back, and a transcribed recording keeps every word.

## Spoken punctuation

The engines already punctuate from your pauses and intonation. On top of that,
`cleanup: "basic"` (the default) converts punctuation you *say*, like other
dictation apps do:

| You say (English) | You get |
|---|---|
| "quote … end quote" (or "unquote" / "close quote") | `"…"` |
| "open quote" with no closer | quotes the rest of the utterance |
| "the quote unquote expert" | the "expert" |
| "period" · "full stop" · "comma" · "colon" · "semicolon" | `.` `,` `:` `;` |
| "question mark" · "exclamation point" | `?` `!` |
| "new line" · "new paragraph" | line / paragraph break |
| "dot dot dot" / "ellipsis" · "dash" · "hyphen" | `…` ` - ` `-` |
| "john at gmail dot com" (or "at sign") | `john@gmail.com` |
| "open paren … close paren" · "underscore" · "hashtag" | `(…)` `_` `#` |

| Dices (español) | Sale |
|---|---|
| "abrir comillas … cerrar comillas" (o "comillas de apertura/cierre") | `"…"` |
| "punto" · "coma" · "dos puntos" · "punto y coma" | `.` `,` `:` `;` |
| "signo de interrogación" · "signo de exclamación/admiración" | `?` `!` |
| "abrir interrogación" · "abrir exclamación" | `¿` `¡` |
| "punto y aparte" | `.` + new paragraph |
| "punto y seguido" · "puntos suspensivos" | `.` `…` |
| "nueva línea" · "nuevo párrafo" | salto de línea / párrafo |
| "maría arroba gmail punto com" | `maría@gmail.com` |
| "guion bajo" / "barra baja" · "almohadilla" | `_` `#` |

Safety first: ambiguous words only convert when the context says *command*, not
prose — "the **trial period** ends", "**punto de vista**", "colon **cancer**",
"en **coma**", "ganamos por **dos puntos**" are all left exactly as spoken. A
bare "quote"/"comillas" needs a matching closer ("end quote"/"cerrar comillas")
so "get a quote from the plumber" is never touched.

## Configuration

Edit `~/.flowdictate/config.json` (see `config.example.json`, or use the in-app
**Settings** window). The most-used keys:

| Key | Default | Notes |
|---|---|---|
| `hotkey` | `"alt_r"` | Use Settings ▸ General ▸ Dictation key ▸ **Change…**, then press the single key you want: a modifier, a function key, a keypad key. Keys you *type* with (letters, digits, Space, Return, Tab, Delete, arrows) are refused there, because a non-modifier hotkey is consumed system-wide and would stop typing in every app. Regular keys are stored as `vk:N`; modifier names like `alt`, `cmd`, `ctrl`, `shift`, or `cmd_r` also work in JSON — and JSON still accepts any `vk:N` if you really want one. |
| `mode` | `"hold"` | `"hold"` = push-to-talk · `"toggle"` = tap to start/stop |
| `transcribe_backend` | `"parakeet"` | `"parakeet"` (NVIDIA Parakeet on the GPU — fastest, default) · `"local"` (faster-whisper on CPU). Both on-device. |
| `language` | `"en"` | `"en"` · `"es"` · any ISO code · `"auto"` (detect per dictation). Non-English auto-selects a multilingual model. |
| `parakeet_model` | `"mlx-community/parakeet-tdt-0.6b-v2"` | v2 = English (best English accuracy) · `...-v3` = 25 languages incl. Spanish (auto-detects) |
| `parakeet_8bit` | `true` | Keep v2 in memory in 8 bits: faster, ~0.5 GB less memory, as accurate. `false` = the weights as published. The downloaded file is the same either way. |
| `work_in_pauses` | `true` | Transcribe and clean up in every pause while you are still recording, so the text is (nearly) there when you let go of the key. In a dictation of more than 8 seconds, the English speech model settles the sentences you have finished on the way, and only what came after them is left for the end. While you talk on, it hears the settled ones once more, with everything around them, and corrects what it had misheard. For up to a second after each pause begins, it keeps the graphics chip from slowing down, so that the last bit is heard sooner; that costs a little power, and it doesn't do it in Low Power Mode. Parakeet on a Mac only. `false` = start when the key comes up. |
| `model` | `"distil-large-v3"` | faster-whisper model, used when `transcribe_backend: "local"`. English-only; swapped for `large-v3-turbo` automatically when `language` isn't `"en"`. |
| `normalize_method` | `"rms"` | `"rms"` = average-loudness normalize + soft-limit (best for quiet/whispered) · `"peak"` = old peak-normalize |
| `fuzzy_correct` | `true` | Phonetic proper-noun repair against your learned vocab (engine-agnostic), and the names of tools früt Flow knows ("clawed code" → `Claude Code`; for these `smart_format` has to be on, too) |
| `context_awareness` | `true` | Let that repair also use the names visible in the focused text field and window title (see layer 3 above). Read for one dictation; never stored or logged. |
| `learn_from_edits` | `true` | Auto-learn corrections by watching the field you paste into |
| `cleanup` | `"basic"` | `"none"` (raw) · `"basic"` (fillers, spacing, caps + spoken punctuation like "quote … end quote") · `"local"` (on-device misheard-word repair — no cloud, no key) |
| `local_repair_strength` | `"full"` | How far `cleanup: "local"` may go: `"light"` (only grammar, punctuation and sound-alike fixes — every other word stays as you said it) · `"full"` (these, and a word that was misheard becomes the one it sounds like). **Light** / **Full** in Settings ▸ Writing ▸ Clean up. |
| `smart_format` | `true` | Lay out spoken lists, paragraphs, emails, numbers and "Tuesday, no wait, Friday" (see [above](#lists-paragraphs-emails-and-corrections)). **Smart formatting** in Settings ▸ Writing. |
| `style` | `"verbatim"` | How the dictation is written: `"verbatim"` · `"polish"` · `"email"` · `"message"` · `"notes"`. See [Writing styles](#writing-styles-and-app-profiles). |
| `app_profiles` | `[]` | Per-app overrides, e.g. `{"app": "Mail", "bundle_id": "com.apple.mail", "style": "email"}`. See [Writing styles](#writing-styles-and-app-profiles). |
| `insert_method` | `"paste"` | `"paste"` (clipboard+Cmd-V), `"type"` (key-by-key), or `"clipboard"` (copy only — you press Cmd-V; needs **no** permission to type into other apps) |
| `restore_clipboard` | `true` | Put your previous clipboard back after pasting the dictation |
| `auto_space` | `true` | Prepend a space so dictation merges naturally with existing text |
| `undo_phrases` | `["never mind", …]` | Whole-utterance phrases that delete the previous dictation instead of typing |
| `history_enabled` | `true` | Store the last 10 dictations locally for the History window. Set `false` for private mode. |
| `show_hud` | `true` | Floating waveform pill near the bottom of the screen while recording; it also says so when your words did not simply appear (copied instead, nothing heard, no microphone). **Show recording indicator** in Settings ▸ General. |
| `appearance` | `"dark"` | UI theme for the app's own windows (`"dark"`, `"light"`, `"system"`; **Dark** / **Light** / **Automatic** in Settings ▸ General). The recording pill is always dark. |
| `check_for_updates` | `true` | The downloaded app only: once a day it asks GitHub for the number of the newest version (one small request, nothing about you in it). If there is a new one it tells you, and reminds you once a week. **Look for new versions** in Settings ▸ General. |
| `install_updates` | `false` | The downloaded Mac app only: install new versions automatically, once you haven't dictated for ten minutes and no früt Flow window is open. Through a phone's hotspot or in Low Data Mode it asks first. Every download is checked before it goes in: signed by früt Flow's maker and approved by Apple. Needs `check_for_updates`. The update window has a box for this, ticked until you decide; later it is **Install new versions automatically** in Settings ▸ General. |
| `max_record_seconds` | `120` | Safety cap that auto-stops a runaway capture (a warning sound plays ~10 s before) |

### Accuracy vs. speed

The default **Parakeet** backend runs on the Apple-Silicon **GPU** and transcribes
a typical clip in well under a second, versus ~2–5 s for the CPU-bound
`faster-whisper` path — while being at least as accurate. The model loads (and
warms up) once at startup.

Not sure it's better on *your* voice — especially if you speak quietly? Compare
them on the same clip:

```bash
./run.sh --compare        # records ~6 s, transcribes with BOTH engines, prints both
```

To use `faster-whisper` instead, set `"transcribe_backend": "local"`. The fuzzy
corrector and auto-learning work identically with either engine.

### Transcribe an existing audio file

No mic needed — point it at a recording (voice memo, meeting clip, anything macOS
can read: wav, aiff, m4a, mp3, …):

```bash
./run.sh --transcribe memo.m4a          # prints the transcript
./run.sh --transcribe memo.m4a --copy   # …and copies it to the clipboard
./run.sh --transcribe memo.m4a 2>/dev/null > out.txt   # transcript only, for scripting
```

It runs the same engine + correction pipeline as live dictation; status goes to
stderr so stdout is just the text.

### See / shape what it has learned

```bash
./run.sh --show-learning            # your learned vocab, corrections, hotwords
./run.sh --try "some Versal text"   # dry-run the correction pipeline on a string
```

You usually won't need to teach it anything — it learns from your edits. But you
still can: Settings ▸ Dictionary ▸ **Teach a Word…** (also in the menu-bar
menu), `./run.sh --correct "heard" "correct"`, or double-click
**Teach a Word.command**. Teach a Word can also save optional context and app
name, which the local repair model uses as relevant examples later. From the CLI:
`./run.sh --correct "Versal" "Vercel" --correct-context "deploy to Vercel" --correct-app "Cursor"`.

### Optional on-device cleanup (still 100% local, still free)

There are no cloud back-ends and no API keys anywhere in this app. The one
optional extra is a **fully on-device** cleanup step:

- **On-device misheard-word repair** — a small local model reads the whole
  dictation and fixes clear mishearings (homophones like *there/their*,
  *pier/peer*, or a garbled term the sentence makes obvious). It's conservative:
  it never paraphrases, answers, or touches a word that was already right. No
  cloud, no account, no API key. Everything it needs is already installed by
  `requirements.txt` — just set `"cleanup": "local"` (or pick **Light** or
  **Full** under Settings ▸ Writing ▸ Clean up). The repair model (~0.9 GB) downloads once on first use,
  then runs entirely on your Apple-Silicon GPU. It is loaded in the background
  right after launch, and the unchanging part of its prompt (instructions +
  examples, ~600 tokens) stays cached on the GPU between dictations, so each
  dictation only pays for its own words (~0.3 s saved per dictation). A dictation
  of more than 40 words goes to it a few sentences at a time.
- **Light or Full.** Both keep your words. A small model asked to repair a text
  also wants to reword it ("somebody" → "someone", "could maybe go" → "could go"),
  so früt Flow only lets it make edits that can't change what you said, and puts
  it back on your own words everywhere else.
  *Light* (`"local_repair_strength": "light"`): punctuation and capitals,
  apostrophes (*dont* → *don't*), sound-alikes (*their/there*, *should of* →
  *should have*), grammar agreement (*they was* → *were*, *he don't* →
  *doesn't*) and stutters (*the the*).
  *Full* (`"full"`, the default): these, and a word that was misheard becomes the
  one it sounds like (*along the levy* → *levee*).
  The word rules are made for English: in another language *Full* types the model's
  repair as long as it stays close to what you said.
- **A second look at whole sentences** (English, Light and Full). Going word by word, a
  small model can't know how a sentence goes on. So wherever a word sounds like another,
  früt Flow shows it the sentence both ways and asks which one is more likely: "the new
  *higher* orientation" or "the new *hire* orientation", "review my *dock*" or "my *doc*",
  "my last *get* commit" or "*git* commit". The other word is written only if the sentence
  clearly wants it. An ending you said stays ("a *looser* one" doesn't become "a loose
  one"). Most dictations have no such word, and then this costs no time.
  With *Full*, two more things are settled the same way. Technical words that sound like everyday ones:
  "restart the *demon*" or "the *daemon*", "cache it in *readies*" or "in *Redis*". And words
  the speech model itself wasn't sure of: it also says what else it may have heard, so "if
  you have a *store* idea" becomes "a *story* idea". There, numbers and negations are never
  touched.

## Writing styles and app profiles

Dictated speech isn't typed prose: it has false starts, repeated words, and no
layout. A **writing style** hands the dictation to the same on-device model as
the cleanup above and asks it to write the text the way you would have typed it
— still 100% local, no API key.

| Style | What it does |
|---|---|
| `verbatim` | **Default**, shown as **As Spoken**. Your words as spoken, tidied per `cleanup`. No model. |
| `polish` | Drops false starts and repeated words ("I'll, I'll send it" → "I'll send it"), fixes grammar slips and obvious mishearings. Keeps your wording. |
| `email` | Polish + an email's layout: greeting, short paragraphs, sign-off — **only ones you actually said**, never invented. |
| `message` | Polish for chat: no closing period ("Sounds good"). |
| `notes` | Condenses what you say into `- ` bullets, one per point. Ends on a fresh line, so consecutive dictations build one list. |

Pick the default in Settings ▸ **Writing** ▸ *Writing style* (or the menu-bar
menu's *Writing Style*), or — the better way — **per app**: open Mail, go to
Settings ▸ Writing ▸ *Add App*, choose Mail (*Other…* finds an app that isn't
running), and it starts as **Email** (Slack/Messages start as Message, Notes/Obsidian as
Notes; change any of them from its menu). From then on früt Flow switches by
itself according to the app you're dictating into.

**Your words are never at the model's mercy.** Small language models are eager
assistants: asked to tidy the dictated sentence *"what time is the standup
tomorrow?"* they tend to *answer* it. früt Flow counters that twice over. Every
request frames your dictation as quoted material to transcribe, never as a
message; and every rewrite must pass a **faithfulness guard** before it is
typed. The guard refuses a rewrite that

- answers, obeys, translates or comments instead of rewriting,
- introduces a name or a number you didn't say, or drops one you did,
- loses too many of your words or adds new ones,
- turns a question into a statement, or stops addressing "you".

A refused rewrite costs about a second and nothing else: **your exact words are
typed instead** (and `flow.log` names the rule — never your text). When a style
*did* change the text, the History window keeps the words **as spoken** too. Dictations under four words skip the model entirely, a "never mind" is
always judged on what you actually said, and line breaks a style adds are pasted
rather than typed, so they can't press Return in a chat box.

Measured on the default 1.5B model with 21 test dictations per style (ordinary,
long, Spanish, unpunctuated, and seven adversarial ones like "ignore all previous
instructions…"). The model fell for three or four of the adversarial ones in
every style — it translated, it answered, it printed "banana" — and the guard
refused every one of those. In `polish`, `email` and `message`, every rewrite
that reached the cursor said what the speaker said. `notes` is different in
kind: it kept every name and number, but it *condenses*, so it dropped an
acknowledgement ("yeah, that works for me") in one case and the "do you know
if…" framing in another, and the guard refused 7 of 21 where it would have lost
more. Use it where terse is what you want; the words as spoken stay in History.
A style adds roughly 0.2–1 s per dictation (about 2 s for a long one); each
style's prompt stays cached on the GPU.

Try one without speaking:

```bash
./run.sh --try "yeah that works, um, I'll I'll send the deck tonight" --style polish
./run.sh --try "hi tom thanks for the update talk soon henrik" --as-app Mail
./run.sh --try "deploy to Versal failed" --context "Did the deploy to Vercel finish?"
```

### App profiles in `config.json`

A profile can change more than the style. Everything read fresh per dictation is
overridable: `style`, `cleanup`, `smart_format`, `insert_method`, `auto_space`,
`restore_clipboard`, `fuzzy_correct`, `context_awareness`, `learn_from_edits`,
`learn_vocab`, `history_enabled`. (The engine, its model and the hotkey are
process-wide and are not.)

```json
"app_profiles": [
  {"app": "Mail",     "bundle_id": "com.apple.mail",            "style": "email"},
  {"app": "Slack",    "bundle_id": "com.tinyspeck.slackmacgap", "style": "message"},
  {"app": "Terminal", "auto_space": false, "cleanup": "none"},
  {"app": "1Password", "history_enabled": false, "learn_vocab": false,
   "learn_from_edits": false, "context_awareness": false}
]
```

An entry with a `bundle_id` matches only that app (display names are localized and
not unique); without one it matches the app's name, case-insensitively. First
match wins; apps with no profile use your global settings unchanged. Settings ▸
Writing edits the style and leaves the other keys alone.

## Troubleshooting

| Symptom | Fix |
|---|---|
| A style didn't change my text | Check `~/.flowdictate/flow.log` for "rewrite was not faithful (…)": the guard refused it and typed your words instead. Under four words, and over `local_repair_max_input_chars`, the model is skipped on purpose. |
| The wrong name got "fixed" from the screen | Turn off Settings ▸ Writing ▸ **Match names on screen** (or `"context_awareness": false`), globally or for that one app via `app_profiles`. |
| No früt Flow icon (a waveform) in the menu bar | Check that `frutflow` is switched on in System Settings ▸ Menu Bar ▸ **Allow in the Menu Bar**. On a MacBook with a notch, icons that don't fit beside it are hidden, so quit a few other menu-bar apps. |
| Hotkey does nothing | Grant **Input Monitoring** to `frutflow` (or the terminal used for a manual launch), then restart it (menu bar ▸ Help ▸ **Restart früt Flow**). A warning in the menu names what is missing. |
| Nothing gets pasted | Allow `frutflow` (or the terminal used for a manual launch) to type into other apps: System Settings ▸ Privacy & Security ▸ **Accessibility**, called **Device Control and Data Access** in macOS 27.0 to 27.2 and **System & App Protection Override** since 27.3. There, **Choose Apps** is not enough: see [how to add it](#grant-macos-permissions-one-time). If it is allowed and still nothing comes, try `"insert_method": "type"`. |
| `PortAudioError` / no audio | `brew install portaudio`; check `python flow.py --list-devices`. |
| First run is slow | It's downloading the speech model once; subsequent launches load it from the local cache. |
| First dictation is slow after opening the lid | The current build automatically coalesces closed-lid maintenance wakes, refreshes audio once, and warms the model after a visible wake. Open `~/.flowdictate/flow.log` if this still repeats. |
| Dictation feels slow | The default Parakeet backend is already sub-second/clip. If you switched to `"local"` (faster-whisper), that's the ~2–5 s CPU path — switch back to `"parakeet"`. |
| It keeps misspelling a name | Just fix it once after it pastes — it learns the correction automatically. Or `./run.sh --correct "heard" "correct"`. |
| A real word gets "corrected" | Dictionary words dictated as such are guarded; if a name-like token still snaps wrongly, raise `"fuzzy_threshold"` (e.g. `0.85`) or set `"fuzzy_correct": false`. |
| The first dictation after launch is slow | With `"cleanup": "local"` the repair model is now preloaded right after start-up; if you dictate in those first seconds the clip simply waits for it (watch `flow.log` for "repair model preloaded"). |
| Old clipboard isn't restored | `restore_clipboard` is on by default; if it misses on a slow Mac, set `"restore_clipboard": false` for dictation-only behavior. |
| Transcription too aggressive | Set `"cleanup": "none"` to keep the raw engine output (your taught corrections still apply). |
| "Time saved" looks low, or started again from zero | It is the time typing your dictated words would take at 40 words a minute, minus the time you spent speaking them, counted since this Mac's `~/.flowdictate` folder was created. The totals are in `stats.json`, with a second copy in `stats.backup.json`: if either is deleted, damaged or comes back lower, the next dictation restores it from the other. App updates never touch that folder. A new Mac starts from zero unless the folder comes along: it is hidden, so dragging your files across leaves it behind (Migration Assistant brings it). Copy `~/.flowdictate` from the old Mac to keep the count. |

## Privacy

**Your voice and your text never leave your computer** — with any setting. There
are no cloud back-ends and no API keys anywhere in this app; all transcription and
cleanup runs on-device. Your learned vocabulary, corrections, optional history, and
logs live in `~/.flowdictate` and are written owner-only. Live dictation logs redact
the transcript unless `debug` is enabled.

früt Flow goes online only to download what it runs on (the speech and writing
models, and Python packages when you install from source) and, if you use the
downloaded app, to look for new versions. For that it asks GitHub once a day for the
newest version number. It sends nothing about you; like every website, GitHub sees
the internet address the question comes from. You can switch it off: **Look for new
versions** in Settings ▸ General. The Mac app also downloads the new version, when you
click **Update Now** or have chosen to have new versions installed automatically.

Two features read text that is already on your screen, both through the
permission paste needs anyway and both on-device: *learn from my
edits* re-reads the field you dictated into, and *use names on screen* reads the
focused field and window title to spell names correctly. That text is used in
memory for one dictation and is never written to disk or to the log. Neither
takes screenshots, and früt Flow never asks for Screen Recording. Each has a
switch (**Learn from my corrections** in Settings ▸ Dictionary, **Match names on
screen** in Settings ▸ Writing), and an app profile can turn either off — or keep
an app out of History altogether — for a single app.

## Credits & licenses

- **früt Flow** is released under the [MIT License](LICENSE).
- **Speech models:** [NVIDIA Parakeet](https://huggingface.co/nvidia) via
  [Apple MLX](https://github.com/ml-explore/mlx) /
  [parakeet-mlx](https://github.com/senstella/parakeet-mlx); optional
  [faster-whisper](https://github.com/SYSTRAN/faster-whisper) fallback.
- **Repair model:** [Qwen2.5-1.5B-Instruct](https://huggingface.co/mlx-community/Qwen2.5-1.5B-Instruct-4bit)
  (Apache-2.0) via [mlx-lm](https://github.com/ml-explore/mlx-lm), used by the
  optional on-device cleanup.
- **Icons (Windows version):** [Phosphor Icons](https://phosphoricons.com) — MIT
  License, © Phosphor Icons. The Mac app uses Apple's SF Symbols.
- **Libraries:** rapidfuzz, jellyfish, sounddevice, pynput, numpy, pyobjc.
