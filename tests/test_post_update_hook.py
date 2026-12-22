"""Tests for .claude/hooks/post_update.py, which triggers the check agents."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / ".claude/hooks/post_update.py"
spec = importlib.util.spec_from_file_location("post_update", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


class HookTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.edit("version 1")

    def edit(self, text, name="Timer.py"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())

    def begin(self, *agents, run="run1"):
        for agent in agents:
            hook.on_subagent_start(self.root, {"agent_type": agent, "agent_id": run})

    def finish(self, *agents, run="run1"):
        for agent in agents:
            hook.on_subagent_stop(self.root, {"agent_type": agent, "agent_id": run})

    def run_agents(self, *agents):
        self.begin(*agents)
        self.finish(*agents)

    def check_everything(self):
        for agent in hook.AGENTS:
            self.run_agents(agent)
        self.assertIsNone(self.stop())

    def stop(self, continuing=False):
        return hook.on_stop(self.root, {"stop_hook_active": continuing})

    def assertAsksFor(self, agent, **kwargs):
        self.assertEqual(self.stop(**kwargs), hook.REQUESTS[agent])

    def launch(self, agent):
        """The refusal Claude would get when starting this agent, or None."""
        return hook.on_agent_launch(self.root, {"tool_input": {"subagent_type": agent}})

    def test_order_is_review_then_tests_then_docs(self):
        self.assertAsksFor("code-reviewer")
        self.run_agents("code-reviewer")
        self.assertAsksFor("test-runner", continuing=True)
        self.run_agents("test-runner")
        self.assertAsksFor("docs-updater", continuing=True)
        self.run_agents("docs-updater")
        self.assertIsNone(self.stop(continuing=True))
        self.assertIsNone(self.stop())

    def test_fixing_a_finding_needs_a_new_review_before_tests(self):
        self.run_agents("code-reviewer")
        self.edit("fixed")
        self.assertIsNotNone(self.launch("test-runner"))
        self.assertAsksFor("code-reviewer")
        self.run_agents("code-reviewer")
        self.assertIsNone(self.launch("test-runner"))
        self.assertAsksFor("test-runner")

    def test_test_runner_is_refused_until_the_review_has_finished(self):
        self.assertIsNotNone(self.launch("test-runner"))
        self.begin("code-reviewer")
        self.assertIsNotNone(self.launch("test-runner"))
        self.finish("code-reviewer")
        self.assertIsNone(self.launch("test-runner"))

    def test_refusal_does_not_depend_on_how_the_name_is_spelled(self):
        for name in ("Test-Runner", "test_runner", "Test Runner"):
            with self.subTest(name=name):
                self.assertIsNotNone(self.launch(name))

    def test_other_agents_may_always_start(self):
        for agent in ("code-reviewer", "docs-updater", "Explore", None):
            with self.subTest(agent=agent):
                self.assertIsNone(self.launch(agent))

    def test_tests_started_before_the_review_finished_do_not_count(self):
        self.begin("code-reviewer")
        self.begin("test-runner")
        time.sleep(0.05)
        self.finish("code-reviewer")
        self.finish("test-runner")
        self.assertAsksFor("test-runner")

    def test_docs_run_before_the_tests_does_not_count(self):
        self.run_agents("docs-updater")
        time.sleep(0.05)
        self.run_agents("code-reviewer")
        self.run_agents("test-runner")
        self.assertAsksFor("docs-updater")

    def test_change_after_everything_starts_over(self):
        self.check_everything()
        self.edit("version 2")
        self.assertAsksFor("code-reviewer")

    def test_waits_while_an_agent_runs_in_background(self):
        self.begin("code-reviewer")
        self.assertIsNone(self.stop())
        self.finish("code-reviewer")
        self.begin("test-runner")
        self.assertIsNone(self.stop())
        self.finish("test-runner")
        self.assertAsksFor("docs-updater")

    def test_edit_during_a_review_does_not_count_as_reviewed(self):
        self.begin("code-reviewer")
        self.edit("version 2")
        self.finish("code-reviewer")
        self.assertAsksFor("code-reviewer")

    def test_old_run_finishing_late_does_not_count_for_new_code(self):
        self.begin("code-reviewer", run="old")
        self.edit("version 2")
        self.begin("code-reviewer", run="new")
        self.finish("code-reviewer", run="old")
        self.assertIsNone(self.stop())  # the new run is still going
        self.finish("code-reviewer", run="new")
        self.assertAsksFor("test-runner")

    def test_old_run_finishing_last_does_not_undo_the_new_result(self):
        self.begin("code-reviewer", run="old")
        time.sleep(0.05)
        self.edit("version 2")
        self.run_agents("code-reviewer")
        self.finish("code-reviewer", run="old")
        self.assertAsksFor("test-runner")

    def test_repeating_an_agent_restarts_nothing(self):
        self.check_everything()
        time.sleep(0.05)
        self.run_agents("code-reviewer")
        self.run_agents("test-runner")
        self.assertIsNone(self.stop())

    def test_never_traps_claude_but_asks_again_next_turn(self):
        self.assertIsNotNone(self.stop())
        self.assertIsNone(self.stop(continuing=True))
        self.assertIsNotNone(self.stop())

    def test_agent_that_never_reports_back_stops_counting_as_running(self):
        self.begin("code-reviewer")
        state = hook.load(self.root, "code-reviewer")
        state["runs"]["run1"]["since"] -= hook.RUNNING_LIMIT_SECONDS + 1
        hook.save(self.root, "code-reviewer", state)
        self.assertAsksFor("code-reviewer")

    def test_docs_builds_and_line_endings_are_not_code_changes(self):
        self.edit("a\nb\n")
        self.check_everything()
        self.edit("a\r\nb\r\n")
        self.edit("text", "docs/STATUS.md")
        self.edit("generated", "build/Timer/generated.py")
        self.assertIsNone(self.stop())

    def test_new_and_deleted_source_files_are_changes(self):
        self.edit("x", "helper.py")
        self.check_everything()
        (self.root / "helper.py").unlink()
        self.assertIsNotNone(self.stop())

    def test_other_agents_and_damaged_state_are_ignored(self):
        self.run_agents("Explore")
        self.edit("{not json", ".claude/state/code-reviewer.json")
        self.assertAsksFor("code-reviewer")


class CommandTests(unittest.TestCase):
    """Run a copy of the hook the way Claude Code does."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.hook = Path(folder.name, ".claude/hooks/post_update.py")
        self.hook.parent.mkdir(parents=True)
        self.hook.write_bytes(HOOK.read_bytes())

    def fire(self, name, **event):
        result = subprocess.run(
            [sys.executable, str(self.hook)], capture_output=True, text=True,
            input=json.dumps({"hook_event_name": name, **event}))
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        return json.loads(result.stdout) if result.stdout else None

    def test_whole_cycle(self):
        tests = {"tool_name": "Agent", "tool_input": {"subagent_type": "test-runner"}}
        self.assertEqual(self.fire("Stop")["decision"], "block")
        refusal = self.fire("PreToolUse", **tests)["hookSpecificOutput"]
        self.assertEqual(refusal["permissionDecision"], "deny")
        for agent in hook.AGENTS:
            self.assertEqual(self.fire("Stop")["reason"], hook.REQUESTS[agent])
            self.assertIsNone(self.fire("SubagentStart", agent_type=agent, agent_id="a"))
            self.assertIsNone(self.fire("SubagentStop", agent_type=agent, agent_id="a"))
            self.assertIsNone(self.fire("PreToolUse", **tests))
        self.assertIsNone(self.fire("Stop"))


if __name__ == "__main__":
    unittest.main()
