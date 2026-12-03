import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from ctt import hooks
from tests.fixtures import assistant, usage, user, write_jsonl

OPTS = dict(hooks.DEFAULTS)
NOW = datetime(2026, 11, 11, 3, 10, tzinfo=timezone.utc)


class HookTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"CTT_HOME": self.temp.name})
        self.env.start()
        self.transcript = Path(self.temp.name) / "t.jsonl"

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def write(self, read, at="2026-11-11T03:05:00Z", sidechain_after=False):
        entries = [assistant("s", "m1", "r1", at, usage=usage(input_tokens=10, read=read, write=100))]
        if sidechain_after:
            side = assistant("s", "m2", "r2", at, usage=usage(read=5))
            side["isSidechain"] = True
            entries.append(side)
        write_jsonl(self.transcript, entries)

    def prompt(self, now=NOW):
        return hooks.user_prompt_submit({"session_id": "s", "transcript_path": str(self.transcript)}, OPTS, now)

    def test_small_recent_session_is_quiet(self):
        self.write(read=50_000)
        self.assertEqual(self.prompt(), {})

    def test_large_context_warns_once_per_step(self):
        self.write(read=250_000)
        first = self.prompt()
        self.assertIn("250k token", first["systemMessage"])
        self.assertIn("/token-tools:handoff", first["systemMessage"])  # points at the hand-over command
        self.assertEqual(self.prompt(), {})          # same 100k step → no repeat
        self.write(read=320_000)
        self.assertIn("Context phiên", self.prompt()["systemMessage"])

    def test_idle_session_warns_rewrite_cost(self):
        self.write(read=50_000, at="2026-11-11T01:00:00Z")
        message = self.prompt()["systemMessage"]
        self.assertIn("nghỉ 130 phút", message)
        self.assertIn("$0.40", message)  # 50_110 tokens × $8/M (opus-5-5 1h write)

    def test_idle_warning_says_what_to_do_next_time_and_skips_small_contexts(self):
        self.write(read=50_000, at="2026-11-11T01:00:00Z")
        message = self.prompt()["systemMessage"]
        self.assertIn("trước khi nghỉ", message)      # hand over while the cache is warm…
        self.assertIn("$0.01", message)               # …50_110 tokens × $0.2/M: what that turn costs
        self.write(read=15_000, at="2026-11-11T01:00:00Z")
        self.assertEqual(self.prompt(), {})            # under [hooks] rewrite_warn_min_tokens: not worth a line

    def test_large_context_says_what_a_long_break_costs(self):
        self.write(read=250_000)
        message = self.prompt()["systemMessage"]
        self.assertIn("Nghỉ quá 60 phút", message)
        self.assertIn("$2.00", message)               # 250_110 tokens × $8/M

    def switch(self, *named, read=150_000, answered=True, extra=()):
        """A turn on opus, then `/model <name>` for each of `named` (the way the app records it)."""
        entries = [assistant("s", "m1", "r1", "2026-11-11T03:05:00Z", usage=usage(input_tokens=10, read=read, write=100))]
        for name in named:
            entries.append(user("s", f"{hooks.MODEL_COMMAND}\n            <command-message>model</command-message>\n"
                                     f"            <command-args>{name}</command-args>"))
            if answered:
                entries.append(user("s", f"<local-command-stdout>Set model to `{name}`</local-command-stdout>"))
        write_jsonl(self.transcript, [*entries, *extra])

    def test_model_changed_since_the_last_turn_warns_rewrite_cost(self):
        self.switch("claude-sonnet-5-5")
        message = self.prompt()["systemMessage"]
        self.assertIn("🔀 Đổi model claude-opus-5-5 → claude-sonnet-5-5", message)
        self.assertIn("150k token", message)
        self.assertIn("$0.60", message)                # 150_110 tokens × $4/M: the new model's 1-hour write
        self.assertNotIn("⏱", message)

    def test_model_changed_back_or_not_clearly_another_is_quiet(self):
        self.switch("claude-sonnet-5-5", "claude-opus-5-5")   # the latest /model wins
        self.assertEqual(self.prompt(), {})
        for name in ("default", "opus", "Opus 5.5 (1M context)", "claude-opus-5-5[1m]"):
            self.switch(name)
            self.assertEqual(self.prompt(), {}, name)
        self.switch("claude-sonnet-5-5", read=15_000)         # a small context: not worth a line
        self.assertEqual(self.prompt(), {})

    def test_model_named_by_alias_or_display_name(self):
        self.switch("sonnet", answered=False)                 # only the command line, no answer recorded
        self.assertIn("$0.60", self.prompt()["systemMessage"])
        self.switch("Sonnet 5.5 (1M context)")
        self.assertIn("→ Sonnet 5.5 (1M context)", self.prompt()["systemMessage"])

    def test_model_command_quoted_in_a_tool_result_or_a_subagent_is_not_a_switch(self):
        quoted = user("s", [{"type": "tool_result", "tool_use_id": "t1",
                             "content": f"{hooks.MODEL_COMMAND}<command-args>claude-sonnet-5-5</command-args>"}])
        side = user("s", "<local-command-stdout>Set model to `claude-sonnet-5-5`</local-command-stdout>")
        side["isSidechain"] = True
        self.switch(extra=[quoted, side])
        self.assertEqual(self.prompt(), {})

    def test_switched_model(self):
        for named, model, expected in [
                ("claude-sonnet-5-5", "claude-opus-5-5", True), ("claude-opus-5", "claude-opus-5-5", True),
                ("claude-opus-4-8", "claude-opus-5-5", True), ("claude-haiku-4-5", "claude-haiku-4-5-20251001", False),
                ("Fable 5.2", "claude-opus-5-5", True), ("opus", "claude-opus-5-5", False),
                ("Opus 5.1", "claude-opus-5-5", True), ("default", "claude-opus-5-5", None), ("", "claude-opus-5-5", None)]:
            self.assertIs(hooks.switched_model(named, model), expected, (named, model))

    def test_rewrite_confirm_holds_the_turn_once(self):
        opts = {**OPTS, "rewrite_confirm_usd": 0.5}
        data = {"session_id": "s", "transcript_path": str(self.transcript)}
        self.switch("claude-sonnet-5-5")                       # ≈ $0.60 ≥ $0.50
        held = hooks.user_prompt_submit(data, opts, NOW)
        self.assertEqual(held["decision"], "block")
        self.assertIn("Chưa gửi lượt này. 🔀", held["reason"])
        self.assertIn("Đổi lại claude-opus-5-5 thì dùng tiếp cache đang có (còn ~55 phút)", held["reason"])
        again = hooks.user_prompt_submit(data, opts, NOW)      # the same prompt sent again goes through
        self.assertNotIn("decision", again)
        self.assertIn("🔀", again["systemMessage"])
        self.write(read=150_000, at="2026-11-11T01:00:00Z")    # another reason, later: asked anew
        held = hooks.user_prompt_submit(data, opts, NOW)
        self.assertEqual(held["decision"], "block")
        self.assertIn("mở phiên mới, không tốn khoản này", held["reason"])
        self.assertNotIn("decision", hooks.user_prompt_submit(data, opts, NOW))

    def test_rewrite_confirm_is_off_by_default_and_under_the_amount(self):
        self.switch("claude-sonnet-5-5")
        self.assertNotIn("decision", self.prompt())
        data = {"session_id": "s", "transcript_path": str(self.transcript)}
        for value in (1.0, "nhiều", True, -1):                 # $0.60 is under $1; a value that is no amount: off
            self.assertNotIn("decision", hooks.user_prompt_submit(data, {**OPTS, "rewrite_confirm_usd": value}, NOW), value)

    def test_sidechain_entries_ignored(self):
        self.write(read=250_000, sidechain_after=True)
        self.assertIn("250k", self.prompt()["systemMessage"])

    def test_missing_transcript_is_quiet(self):
        self.assertEqual(hooks.user_prompt_submit({}, OPTS, NOW), {})

    def test_post_tool_use(self):
        self.assertEqual(hooks.post_tool_use({"tool_name": "Bash", "tool_response": "ok"}, OPTS), {})
        big = hooks.post_tool_use({"tool_name": "Bash", "tool_response": {"stdout": "x" * 60_000}}, OPTS)
        self.assertIn("Bash", big["systemMessage"])
        self.assertEqual(big["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertIn("lọc", big["hookSpecificOutput"]["additionalContext"])

    def test_file_writing_tools_never_warn(self):
        echoed = {"filePath": "a.html", "originalFile": "x" * 60_000, "structuredPatch": []}
        for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            self.assertEqual(hooks.post_tool_use({"tool_name": tool, "tool_response": echoed}, OPTS), {})

    def test_bash_counts_only_stdout_stderr(self):
        quiet = {"stdout": "ok", "stderr": "", "interrupted": False, "noise": "x" * 60_000}
        self.assertEqual(hooks.post_tool_use({"tool_name": "Bash", "tool_response": quiet}, OPTS), {})
        loud = {"stdout": "x" * 30_000, "stderr": "y" * 1_000}
        self.assertIn("Bash", hooks.post_tool_use({"tool_name": "Bash", "tool_response": loud}, OPTS)["systemMessage"])

    def test_read_counts_file_content(self):
        response = {"type": "text", "file": {"filePath": "big.log", "content": "x" * 30_000}}
        self.assertIn("Read", hooks.post_tool_use({"tool_name": "Read", "tool_response": response}, OPTS)["systemMessage"])

    def run_main(self, args, stdin, env=None):
        out = io.StringIO()
        with mock.patch.dict(os.environ, env or {}), mock.patch("sys.stdin", io.StringIO(stdin)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = hooks.main(args)
        return code, json.loads(out.getvalue())

    def test_main_switch_off_and_bad_input(self):
        big = json.dumps({"tool_name": "Bash", "tool_response": "x" * 60_000})
        self.assertEqual(self.run_main(["post-tool-use"], big, {"CTT_HOOKS": "off"}), (0, {}))
        self.assertEqual(self.run_main(["post-tool-use"], "{not json"), (0, {}))
        self.assertEqual(self.run_main(["unknown-event"], big), (0, {}))
        code, result = self.run_main(["post-tool-use"], big)
        self.assertEqual(code, 0)
        self.assertIn("systemMessage", result)

    def test_policy_can_disable(self):
        (Path(self.temp.name) / "policy.toml").write_text("[hooks]\nenabled = false\n", encoding="utf-8")
        big = json.dumps({"tool_name": "Bash", "tool_response": "x" * 60_000})
        self.assertEqual(self.run_main(["post-tool-use"], big), (0, {}))


if __name__ == "__main__":
    unittest.main()
