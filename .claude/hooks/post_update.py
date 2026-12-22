"""Claude Code hook: make sure every code change is reviewed, tested, documented.

The order is fixed: code-reviewer, then fixes, then test-runner, then
docs-updater. Fixing something changes the code, so the fix is reviewed too, and
the tests only run on code whose review is finished.

Registered in .claude/settings.json for four events:

  SubagentStart / SubagentStop  record which version of the code each check
                                agent looked at
  PreToolUse (Agent)            refuse to start test-runner before the review
                                of the current code has finished
  Stop                          if the code differs from what an agent last
                                checked, ask Claude to run that agent before
                                it finishes

"Version" is a hash of the source files, so edits made outside Claude (for
example in PyCharm) are noticed the next time Claude finishes a turn, and turns
that change no code cost nothing.

State lives in .claude/state/ (git-ignored). Delete that folder to force a full
re-check.
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REVIEW, TESTS, DOCS = "code-reviewer", "test-runner", "docs-updater"
AGENTS = (REVIEW, TESTS, DOCS)  # in the order they must run
REQUESTS = {
    REVIEW: (
        "The code changed and has not been reviewed yet. Run code-reviewer on its "
        "own and wait for its report. Then fix the findings it marks 'must fix'. "
        "If you changed code, run code-reviewer again on the fix. Only when nothing "
        "is left to fix, run test-runner, and after that docs-updater with both "
        "reports. Do not fix issues already listed in docs/STATUS.md or findings "
        "that need the user's decision: report them instead."),
    TESTS: (
        "The review of the current code is finished. If it left findings marked "
        "'must fix', fix them now. Otherwise run test-runner, and after that "
        "docs-updater with both reports in its prompt."),
    DOCS: (
        "The code has been reviewed and tested. If a test failed because of this "
        "change, fix it now. Otherwise run docs-updater with the code-reviewer and "
        "test-runner reports in its prompt, then tell the user what the agents "
        "found and what you fixed."),
}
IGNORED_DIRS = {".git", ".idea", "build", "dist", "__pycache__", "venv", ".venv",
                "state", "worktrees"}
# An agent that started but never reported back stops counting as running.
RUNNING_LIMIT_SECONDS = 30 * 60


def source_files(root):
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS]
        for name in files:
            if name.endswith((".py", ".spec")) or name.startswith("requirements"):
                yield Path(folder, name)


def fingerprint(root):
    digest = hashlib.sha256()
    for path in sorted(source_files(root)):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        # Ignore line endings: git may convert them on checkout.
        digest.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()


def load(root, name):
    try:
        return json.loads((root / ".claude/state" / f"{name}.json").read_text())
    except (OSError, ValueError):
        return {}


def save(root, name, data):
    folder = root / ".claude/state"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(data))


def on_subagent_start(root, event):
    agent = event.get("agent_type")
    if agent in AGENTS:
        state = load(root, agent)
        # One entry per run: two runs of the same agent can overlap.
        state.setdefault("runs", {})[event.get("agent_id", "")] = {
            "version": fingerprint(root), "since": time.time()}
        save(root, agent, state)


def on_subagent_stop(root, event):
    agent = event.get("agent_type")
    if agent not in AGENTS:
        return
    state = load(root, agent)
    run = state.get("runs", {}).pop(event.get("agent_id", ""), None)
    if run is None:
        return
    # Credit the version the run started on, as the code may have changed since,
    # and never let an older run replace the result of a newer one.
    last = state.get("checked", {})
    if run["since"] >= last.get("since", 0):
        if run["version"] == last.get("version"):
            run["finished"] = last["finished"]  # a repeat restarts nothing
        else:
            run["finished"] = time.time()
        state["checked"] = run
    save(root, agent, state)


def status(root, agent, current, not_before=0):
    """'done', 'running' or 'missing', ignoring runs that began too early."""
    state = load(root, agent)

    def counts(run):
        return run.get("version") == current and run["since"] >= not_before

    if counts(state.get("checked", {})):
        return "done"
    if any(counts(run) and time.time() - run["since"] < RUNNING_LIMIT_SECONDS
           for run in state.get("runs", {}).values()):
        return "running"
    return "missing"


def next_step(root, current):
    """Return the first agent that still has to finish, and its status."""
    not_before = 0  # each agent must start after the previous one finished
    for agent in AGENTS:
        state = status(root, agent, current, not_before)
        if state != "done":
            return agent, state
        not_before = load(root, agent)["checked"]["finished"]
    return None, "done"


def on_agent_launch(root, event):
    """Return why this agent may not start yet, or None."""
    name = event.get("tool_input", {}).get("subagent_type") or ""
    if name.lower().replace("_", "-").replace(" ", "-") != TESTS:
        return None
    if status(root, REVIEW, fingerprint(root)) == "done":
        return None
    return ("test-runner may only run after code-reviewer has finished reviewing "
            "the current code and its 'must fix' findings are fixed. Run "
            "code-reviewer first and wait for its report.")


def on_stop(root, event):
    """Return the instruction that keeps Claude going, or None to let it stop."""
    current = fingerprint(root)
    agent, state = next_step(root, current)
    if state != "missing":
        return None  # all done, or still running in the background

    # Ask once per code version within a turn, so Claude can never get stuck
    # here. If it is still not done, the next turn asks again.
    request = {"version": current, "agent": agent}
    if event.get("stop_hook_active") and load(root, "asked") == request:
        return None
    save(root, "asked", request)
    return REQUESTS[agent]


def main(root=ROOT):
    event = json.load(sys.stdin)
    name = event.get("hook_event_name")
    if name == "SubagentStart":
        on_subagent_start(root, event)
    elif name == "SubagentStop":
        on_subagent_stop(root, event)
    elif name == "PreToolUse":
        reason = on_agent_launch(root, event)
        if reason:
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason}}))
    elif name == "Stop":
        reason = on_stop(root, event)
        if reason:
            print(json.dumps({"decision": "block", "reason": reason}))


if __name__ == "__main__":
    main()
