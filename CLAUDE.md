# Timer

A single-file tkinter countdown app. Read `docs/STATUS.md` for the current state
and known issues, and `README.md` for how the code works.

## Commands

- Run: `py Timer.py` (opens a window and blocks until it is closed)
- Test: `py -m unittest discover -s tests`
- Build: `py -m PyInstaller Timer.spec`

## After every code change

1. Add or update tests in `tests/` for the behaviour you changed.
2. Run `code-reviewer` on its own and wait for its report.
3. Fix what it marks "must fix", then run it again on the fix. Repeat until
   nothing is left to fix. Do not fix issues already in `docs/STATUS.md` or
   findings that need the user's decision; report them.
4. Only then run `test-runner`. If a test fails, fix it and go back to step 2.
5. Run `docs-updater` with both reports in its prompt.
6. Tell the user what the agents found and what you fixed.

The user chose this order: never run `test-runner` before the review is finished
and its findings are fixed. A hook (`.claude/hooks/post_update.py`) refuses to
start `test-runner` too early and asks for whichever agent is due next. Do not
edit `.claude/state/` to get past it.

## Conventions

- Standard library only, for the app and the tests.
- Test through the real widgets with `FakeTimeRoot`; never `sleep` through a
  countdown.
- Never let a check, script or agent flash or rapidly resize a visible window:
  fast flicker can trigger seizures. Keep test windows withdrawn, or set
  `attributes("-alpha", 0)` before showing them. For screenshots, show one size
  at a time and hold each for at least a second.
- Known issues have IDs (`T1`, `T2`, ...) in `docs/STATUS.md`. Those in its
  first table also have a `test_bug_<ID>_...` test marked `expectedFailure`.
  Fixing one means removing the decorator and the STATUS.md entry.
