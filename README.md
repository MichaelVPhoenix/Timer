# Timer

A small countdown timer for the desktop that stays on top of other windows and
also shows the current time. It plays a sound when time is up and warns before
that.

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
| Settings | Changes when the warning sounds play. |

The display shows `Time's up!` at the end and `Invalid!` if the typed values
cannot be used; a countdown that is already running carries on, and its time
replaces the message at the next tick. Typed values always win over added time
when you press Start, so clear the boxes to start from added time.

### Sounds

A rising chime, played three times over 3 seconds, marks the end. A short double
beep warns when 10 minutes, 1 minute and 10 seconds are left. A countdown that
starts at exactly one of those times does not warn at the start, and adding time
so that a mark is passed again warns again. The end sound cannot be switched off.
Sound needs Windows and a sound device; without them the app works silently.

In Settings, each row is one warning in minutes and seconds. Remove deletes a
row and Add warning adds one, up to 15; with no rows there are no warnings. Save
also applies to a running countdown. Enter saves, or presses the selected button,
and Escape cancels. Empty rows are ignored. Warnings are kept in
`%APPDATA%\Timer\settings.json` in seconds, such as `{"warnings": [600, 60, 10]}`.
If the file is missing or damaged, the three defaults are used.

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
edits the warnings. The timer never blocks: it asks
tkinter to call it back later (`root.after`), and each callback schedules the
next. Two such loops run independently, `update_clock` for the time of day and
`countdown` for the timer.

Start and Resume both go through `run_countdown`, which cancels any earlier
callback, shows the time and calls `schedule_tick`. `countdown` runs when a
second has passed: it subtracts one, then draws the result with `show_time`. If
the seconds left are in `warnings`, or the timer has finished, it calls
`play_sound`.

`make_wav` generates each sound in memory, so there are no sound files, and
`play_sound` plays it with `winsound` in a background thread. `load_warnings` and
`save_warnings` read and write the settings file. `TimerApp` only does so when
given a `settings_path`, as it is when run as a script; the tests give none.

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
fixed; that part relies on the instructions in `CLAUDE.md`.

Edits made outside Claude Code, for example in PyCharm, are picked up the next
time Claude Code finishes a turn here. Turns that change no code trigger
nothing. To switch this off, remove the `hooks` section from
`.claude/settings.json`.
