# Project status

**Last updated:** 2026-12-22

The timer counts down correctly, and pausing, adding time while running and
mistyped input no longer disturb it. The bugs still open are of medium or low
severity and are listed below. The app now plays a sound when time is up and
warnings before that, at times that can be edited in Settings. The clock is
larger, and text and buttons resize with the window. `dist/Timer.exe` was rebuilt
on 2026-12-22 and includes all of this and the fixes for T1 to T4.

## Features

- Countdown from typed minutes and seconds
- Pause and resume without losing or adding time, reset
- +1 Min and +30s buttons, before or during a countdown
- Clock showing the current time
- Sound when time is up, and warnings at 10 minutes, 1 minute and 10 seconds left
- Settings to change, add or remove warnings (none to 15), saved between launches
- Text, buttons and spacing that resize with the window
- Window stays on top of others
- Builds to a single `Timer.exe` with PyInstaller

## Tests

92 tests (73 for the timer, 19 for the hook): 89 pass, none fail and 3 are
expected failures, for T5, T6 and T10. Last run 2026-12-22, with the same result
on Python 3.14.2 and 3.11.9.

Besides T13, no test covers pausing when a tick is overdue, pressing Start with
empty boxes while paused, or launching `Timer.py` as a script, including keeping
the window hidden until its size is set and passing the settings path. Saving
between launches was checked by hand. No test checks that the spacing between
widgets scales, what Enter and Escape are bound to in Settings, or that the
Settings window stays above the bottom of the screen; the review checked the
last two. The tests replace `winsound`, so none shows that a sound is audible.
The sounds were played once from the source code without an error, not from the
exe.

## Known issues

These bugs were reproduced by running the app's code. Each has a test named
`test_bug_<ID>_...` that will flag when it is fixed.

| ID | Severity | Problem | Cause |
| --- | --- | --- | --- |
| T10 | Medium | After a typed timer finishes, pressing +1 Min shows 01:00, but Start then runs the old typed time again. | The boxes are never cleared and always take priority. That priority is deliberate, so the fix is a design choice |
| T5 | Low | After +1 Min on a stopped timer, pressing Pause starts it. | `toggle_pause` treats any stopped timer with time left as paused |
| T6 | Low | Odd input is accepted: Min 1 with Sec -30 runs 30 seconds, `1_0` counts as 10, and there is no upper limit. | Only the total is checked, and `int()` is lenient |

Smaller points, without tests:

| ID | Problem |
| --- | --- |
| T7 | Time is counted in callbacks, not measured against a clock, so it runs slightly slow: a 30 second countdown took 30.04 seconds. It would also be expected to stand still while the computer sleeps (not tested). |
| T8 | `add_minute` and `add_30_seconds` are copies of each other, and their `total_seconds < 0` branch can never run because the value never goes below 0. |
| T9 | `build/`, `dist/` and `.idea/` are neither committed nor ignored, so git always lists them as untracked. |
| T12 | `Invalid!`, shown when Start is pressed with bad input during a countdown, is replaced at the next tick, so it can disappear almost at once. Low severity. |
| T13 | No test covers `tick_left_ms` going back to a full second after a Reset or a finish, when the next countdown starts from added time with empty boxes. The app behaves correctly there. |
| T14 | With Tk scaling forced to 1.25, at 73% of the opening size with `Resume` and `Time's up!` showing, the contents need 1 px more height than the window has. They fitted at nine other scalings tried. Low severity. |
| T15 | Sounds queue: if a new countdown reaches a warning or its end within about 3 seconds of the previous one ending, that sound waits for the end chime to finish. Low severity. |
| T16 | In Settings, pressing Enter twice on Remove (keyboard only) removes the row, then saves and closes the window. Low severity. |

## Change history

### 2026-12-22

- First full code review. It found T1 to T11.
- Fixed T1 to T4: pausing and resuming no longer loses time, adding time while
  running shows the right total, Resume works at 00:01, and bad input no longer
  freezes a running countdown.
- A review of the fixes found nothing that had to be fixed; T12 and T13 were
  added.
- `Timer.py` opens its window only when run directly, so tests can import it.
  No change for users.
- Added the test suite, this documentation, and the agents and hook that keep
  them current. They run in a fixed order: review, fixes, tests, documentation.
- Rebuilt `dist/Timer.exe` with Python 3.14.2 and PyInstaller 6.22.3.
- Made the clock larger (20 pt, was 14). Text, buttons and spacing now resize
  with the window.
- Fixed T11: the window opens at the size its contents need, instead of a fixed
  220x180 that slightly cut off the bottom buttons.
- A review of this change found two problems, both fixed: the clock came back
  1 px smaller after resizing back, and the window jumped at launch. A second
  review found nothing that had to be fixed; T14 was added.
- Told Claude Code and its review and test agents never to flash or rapidly
  resize a visible window, which can trigger seizures. A check script had done
  so; the app was not the cause.
- Rebuilt `dist/Timer.exe` again with this change; it opened and closed
  normally.
- Added a sound when time is up, warnings at 10 minutes, 1 minute and 10 seconds
  left, and a Settings window to edit them.
- A review of this change found two problems that had to be fixed, both fixed:
  Settings opened in the corner of the screen, and Enter on Cancel saved. The
  warning limit was also lowered to 15, over-long times are refused and damaged
  settings files are handled. A second review found nothing that had to be fixed;
  T15 and T16 were added.
- Rebuilt `dist/Timer.exe` with the sounds and settings, using Python 3.14.2 and
  PyInstaller 6.22.3; it opened and closed normally.

### 2025-09-17 (f5e667b)

- Added +1 Min and +30s. Fixed several countdowns running at once.

### 2025-09-15 (6dc95a9)

- Added resume.

### 2025-09-14 (0b26bbf)

- First version.
