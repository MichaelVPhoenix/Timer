# Timer

A countdown timer for classroom assessments: it shows students how much time is
left and announces it, by voice or with a calm tone. The small window stays on
top of other windows and also shows the current time.

For what works, what is broken and what changed recently, see
[docs/STATUS.md](docs/STATUS.md).

## Using it

| Control | What it does |
| --- | --- |
| Min / Sec | Type a length. Either box can be left empty, and seconds may be over 59. |
| Start | Starts from the typed values. If both boxes are empty, starts from the time added with the buttons below. Pressing it again restarts from the typed values, or just carries on if the boxes are empty. |
| Pause / Resume | Stops the countdown and continues it. Pausing neither loses nor adds time. |
| Reset | Stops and returns to 00:00. The typed values stay. |
| +1 Min / +30s | Adds time, whether the timer is running or not. |
| Settings | Changes when the warnings play, which sound each one uses, and the sound at the end. |

The display shows `Time's up!` at the end and `Invalid!` if the typed values
cannot be used; a countdown that is already running carries on, and its time
replaces the message at the next tick. Typed values always win over added time
when you press Start, so clear the boxes to start from added time.

### Sounds

By default a voice says the time left when 10 minutes and 1 minute remain, a soft
chime plays at 10 seconds, and at the end the voice says "Time is up. Please stop
writing." A countdown that starts at exactly a warning time does not warn at the
start, and adding time so that a mark is passed again warns again. A new sound
stops the one still playing, including the voice. Sound needs Windows and a sound
device; without them the app works silently.

| Warning sound | What you hear |
| --- | --- |
| Voice | The time left, such as "10 minutes remaining." or "2 minutes and 30 seconds remaining." |
| Soft chime | One low note that fades |
| Two notes | A low note, then a higher one |
| Slow bowl | A quiet, long tone |
| Gentle pulse | Two short, soft hums |
| Light tap | One short, light note |

The end sound is Voice or Three chimes. It can be changed but not switched off.

The voice is the one built into Windows, preferring an English one, so it can
sound different on another computer. Without a working voice, Soft chime plays
instead (Three chimes at the end).

In Settings, each row is one warning: a time in minutes and seconds, and a sound
chosen from a menu. "When time is up:" chooses the end sound. Choosing a sound
plays it; for a warning, Voice says the time typed in the row, or 1 minute as an
example if none is usable. Remove deletes a row and Add warning adds one
(starting with Voice), up to 15; with no rows there are no warnings. Save also
applies to a running countdown. Empty rows are ignored, and if two rows have the
same time, the last one's sound is used. Enter saves, or presses the selected
button, but does nothing on a sound menu, which Space opens. Escape cancels.

Settings are kept in `%APPDATA%\Timer\settings.json`, with times in seconds, such
as `{"warnings": [{"seconds": 600, "sound": "Voice"}], "end_sound": "Voice"}`.
Files saved by version 1.1.0, such as `{"warnings": [600, 60, 10]}`, still load,
with the default sounds. An unknown sound becomes the default for that time. If
the file is missing or damaged, the defaults are used.

Resizing the window resizes the text, buttons and spacing with it. They keep
their proportions and follow whichever of width and height leaves less room, so
making the window only wider or only taller does not enlarge anything. The window
cannot be made smaller than 70% of the size it opens at. The Settings window
keeps its normal text size.

## Running it

You need Python 3 with tkinter, which the standard Windows installer includes.
There are no other dependencies. The tests pass on Python 3.11 and 3.14.

The commands here use `py`, the Python launcher for Windows. `python` also works
if it starts Python on your machine; with Cygwin on the PATH it may not.

```
py Timer.py
```

## Running the tests

```
py -m unittest discover -s tests
```

`expected failures` in the output are known bugs, listed in
[docs/STATUS.md](docs/STATUS.md).

## Building Timer.exe

```
py -m pip install pyinstaller
py -m PyInstaller Timer.spec
```

The result is `dist/Timer.exe`, a single file that runs without Python.

## How the code works

The app is in `Timer.py`: `TimerApp` is the timer window and `SettingsWindow`
edits the warnings and the end sound. The timer never blocks: it asks
tkinter to call it back later (`root.after`), and each callback schedules the
next. Two such loops run independently, `update_clock` for the time of day and
`countdown` for the timer.

Start and Resume both go through `run_countdown`, which cancels any earlier
callback, shows the time and calls `schedule_tick`. `countdown` runs when a
second has passed: it subtracts one, then draws the result with `show_time`. If
the seconds left are in `warnings`, a dictionary of seconds to sound names, it
calls `play_sound` with that sound; when the timer finishes, with `end_sound`.

The repository has no sound files. `WARNING_TONES` and `END_TONES`, together
`TONES`, describe each tone as notes of (start, length, frequency, attack, tone),
and `make_wav` mixes them into a WAV. `play_sound(name, seconds)` first calls
`stop_voice`, then writes the WAV to a temporary folder on first use and plays it
in the background with `winsound`. The folder is recreated if it is deleted, and
removed when the app closes. For `VOICE`, it instead speaks the text from
`spoken_text(seconds)`; `windows_voice` reaches the Windows speech interface
`ISpVoice` through `ctypes`. `load_settings` and `save_settings` read and write
the settings file. `TimerApp` only does so when given a `settings_path`, as it is
when run as a script; the tests give none.

The timer's state is five attributes:

| Attribute | Meaning |
| --- | --- |
| `total_seconds` | Seconds left, always equal to the time on the display (unless it shows a message). |
| `running` | Whether the timer is counting down. |
| `countdown_job` | The scheduled callback, kept so that Pause, Reset and Start can cancel it. Without this, pressing Start twice would run two countdowns at once. |
| `tick_due` | When that callback should run, by `time.monotonic()`. |
| `tick_left_ms` | The unfinished part of the current second, so Resume waits only for the rest of it. A new typed time, Reset and finishing set it back to a full second. |

The window has no fixed size. `set_up_resizing` measures what the widgets need,
opens the window at that size and sets the minimum. When the window changes
size, `on_configure` calls `resize`, which scales the three fonts shared by all
the widgets, and the spacing. When run as a script, the window stays hidden until
its size is set, so it does not jump at launch.

## Files

| Path | Purpose |
| --- | --- |
| `Timer.py` | The app |
| `Timer.spec`, `Timer.ico` | PyInstaller build settings and the exe icon |
| `tests/` | Tests for the app and for the automation hook |
| `docs/STATUS.md` | Current state, known issues, change history |
| `CLAUDE.md`, `.claude/` | Instructions, agents and hook for Claude Code |

## Automatic checks

When Claude Code finishes a turn in this project and the code has changed since
the last check, a hook (`.claude/hooks/post_update.py`) asks it to run three
agents from `.claude/agents/`, one after another:

1. `code-reviewer`, on its own, looks for bugs in the change. What it marks
   "must fix" is fixed and reviewed again.
2. `test-runner` then runs the tests.
3. `docs-updater` then updates this file and `docs/STATUS.md`.

The hook refuses to start `test-runner` until a review of the current code has
finished, and when Claude tries to end its turn it asks for whichever agent is
due next. It knows only that a review finished, not whether its findings were
fixed; that part relies on the instructions in `CLAUDE.md`, and an earlier
reviewer waking briefly after a change can be mistaken for a new review (T20 in
[docs/STATUS.md](docs/STATUS.md)).

Edits made outside Claude Code, for example in PyCharm, are picked up the next
time Claude Code finishes a turn here. Turns that change no code trigger
nothing. To switch this off, remove the `hooks` section from
`.claude/settings.json`.
