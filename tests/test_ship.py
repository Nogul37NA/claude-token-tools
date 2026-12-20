import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ctt import ship
from ctt.cli import main

LIMITS = {**ship.DEFAULTS, "max_children": 4, "max_depth": 2}
FLYWAY = {"code": "flyway", "name": "Có Flyway / đổi schema", "points": 2}
CHEAP = {"id": "est-cheap", "usd": {"budget": 1.2}, "risk_level": "low",
         "parts": [{"risks": [{"code": "no_tests", "name": "Không có test bao phủ", "points": 1}]}]}


class ShipTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        patcher = mock.patch.dict(os.environ, {"CTT_HOME": self.home.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(list(argv))
        return out.getvalue()

    def test_settings_default_override_and_refuse(self):
        self.assertEqual(ship.settings({}), {**ship.DEFAULTS, **ship.SWITCHES,
                                             "auto_approve_never": list(ship.LISTS["auto_approve_never"])})
        self.assertEqual(ship.settings({"workflow": {"auto_approve_never": [" money "]}})["auto_approve_never"], ["money"])
        for bad in ("money", [1], [""]):
            with self.assertRaisesRegex(ValueError, "auto_approve_never"):
                ship.settings({"workflow": {"auto_approve_never": bad}})
        self.assertEqual(ship.settings({"workflow": {"auto_approve_usd": 2}})["auto_approve_usd"], 2.0)
        self.assertFalse(ship.settings({"workflow": {"race_on_failure": False}})["race_on_failure"])
        for bad in ({"max_steps": 2.5}, {"clarify_max": -1}, {"fix_rounds": True}, {"race_on_failure": 1},
                    {"race_steps": -1}):
            with self.assertRaises(ValueError):
                ship.settings({"workflow": bad})

    def test_plan_checks_caps_and_modes(self):
        steps = [{"name": "API", "role": "developer", "mode": "session", "tokens": 3_000_000},
                 {"name": "Test", "role": "tester", "mode": "subagent"}]
        plan = ship.check_plan(steps, LIMITS)
        self.assertEqual([s["status"] for s in plan], ["pending", "pending"])
        with self.assertRaisesRegex(ValueError, "session_min_tokens"):
            ship.check_plan([{"name": "nhỏ", "mode": "session", "tokens": 100_000}], LIMITS)
        with self.assertRaisesRegex(ValueError, "max_steps"):
            ship.check_plan([{"name": f"b{i}"} for i in range(9)], LIMITS)
        with self.assertRaisesRegex(ValueError, "max_children"):
            ship.check_plan([{"name": f"s{i}", "mode": "session"} for i in range(5)], {**LIMITS, "max_steps": 9})
        with self.assertRaisesRegex(ValueError, "mode"):
            ship.check_plan([{"name": "x", "mode": "cloud"}], LIMITS)

    def test_run_through_the_stages(self):
        run = ship.start("Thêm API xuất Excel", "s-1", "C:/repo", now="2026-11-12T09:00:00+00:00")
        self.assertEqual(run["id"], "2026-11-12-them-api-xuat-excel")
        self.assertEqual(ship.start("Thêm API xuất Excel", now="2026-11-12T09:00:00+00:00")["id"],
                         "2026-11-12-them-api-xuat-excel-2")
        ship.set_stage(run["id"], 3, estimate_id="est-1",
                       plan=[{"name": "API", "role": "developer", "mode": "subagent"}, {"name": "Test", "mode": "subagent"}],
                       limits=LIMITS)
        code = ship.set_step(run["id"], "API", "running")["plan"][0]["attempt"]
        brief = ship.brief(ship.for_session("s-1"))
        self.assertEqual((brief["stage"], brief["stage_name"], brief["steps"], brief["running"]),
                         (3, "Chạy", 2, ["API"]))
        ship.set_step(run["id"], "API", "done", attempt=code)
        done = ship.finish(run["id"], "ok", check={"p50": 4e6, "p90": 9e6, "actual": 5e6, "ratio": 1.25,
                                                   "within_p90": True, "title": "x"})
        self.assertEqual((done["stage"], done["result"], done["check"]["ratio"]), (6, "ok", 1.25))
        self.assertIn("×1.25", ship.summary(done))
        with self.assertRaisesRegex(ValueError, "không có bước"):
            ship.set_step(run["id"], "Ghost", "done")
        with self.assertRaises(ValueError):
            ship.load("../evil")
        self.assertIsNone(ship.for_session("nobody"))

    def _run_with(self, steps, session="s-1"):
        run = ship.start("Việc", session, "C:/repo")
        return ship.set_stage(run["id"], 3, plan=steps, limits=LIMITS)["id"]

    def test_plan_needs_unknown_self_duplicate_and_loop(self):
        plan = ship.check_plan([{"name": "A"}, {"name": "B", "needs": ["A", "A"]}], LIMITS)
        self.assertEqual([s["needs"] for s in plan], [[], ["A"]])
        for steps, message in (
                ([{"name": "A", "needs": ["Ghost"]}], "không có trong kế hoạch"),
                ([{"name": "A", "needs": ["A"]}], "chính nó"),
                ([{"name": "A"}, {"name": "A"}], "trùng tên"),
                ([{"name": "A", "needs": "B"}, {"name": "B"}], "danh sách"),
                ([{"name": "A", "needs": ["C"]}, {"name": "B", "needs": ["A"]}, {"name": "C", "needs": ["B"]}], "vòng")):
            with self.assertRaisesRegex(ValueError, message):
                ship.check_plan(steps, LIMITS)

    def test_next_steps_follow_needs(self):
        run_id = self._run_with([{"name": "API"}, {"name": "UI"}, {"name": "Test", "needs": ["API", "UI"]}])
        nxt = ship.next_steps(ship.load(run_id))
        self.assertEqual([s["name"] for s in nxt["ready"]], ["API", "UI"])
        self.assertEqual(nxt["waiting"], [{"name": "Test", "on": ["API", "UI"]}])
        with self.assertRaisesRegex(ValueError, "còn chờ: API, UI"):
            ship.set_step(run_id, "Test", "running")
        code = ship.set_step(run_id, "API", "running")["plan"][0]["attempt"]
        ship.set_step(run_id, "API", "done", attempt=code)
        ship.set_step(run_id, "UI", "skipped")
        nxt = ship.next_steps(ship.load(run_id))
        self.assertEqual(([s["name"] for s in nxt["ready"]], nxt["waiting"], nxt["all_over"]), (["Test"], [], False))
        ship.set_step(run_id, "Test", "done")
        self.assertTrue(ship.next_steps(ship.load(run_id))["all_over"])

    def test_attempt_codes_refuse_a_stale_report(self):
        run_id = self._run_with([{"name": "API"}])
        first = ship.set_step(run_id, "API", "running")["plan"][0]["attempt"]
        self.assertRegex(first, r"^a1-[0-9a-f]{4}$")
        with self.assertRaisesRegex(ValueError, f"--attempt {first}"):
            ship.set_step(run_id, "API", "done")
        ship.set_step(run_id, "API", "failed", attempt=first, note="test trượt")
        second = ship.set_step(run_id, "API", "running")["plan"][0]["attempt"]
        self.assertTrue(second.startswith("a2-"))
        with self.assertRaisesRegex(ValueError, "lần thử cũ"):
            ship.set_step(run_id, "API", "done", attempt=first)
        with self.assertRaisesRegex(ValueError, "không có"):
            ship.set_step(run_id, "API", "done", attempt="a9-zzzz")
        self.assertEqual(ship.load(run_id)["plan"][0]["status"], "running")  # refused reports change nothing
        step = ship.set_step(run_id, "API", "done", attempt=second, files=["src/a.py", "src/b.py"],
                             tests="12 pass, 0 fail")["plan"][0]
        self.assertEqual((step["status"], step["attempt"], step["attempts"]), ("done", None, 2))
        self.assertEqual([t["status"] for t in step["tries"]], ["failed", "done"])
        self.assertEqual(step["report"], {"files": ["src/a.py", "src/b.py"], "tests": "12 pass, 0 fail"})
        with self.assertRaisesRegex(ValueError, "đã đóng"):
            ship.set_step(run_id, "API", "failed", attempt=second)
        run = ship.load(run_id)
        self.assertEqual(ship.brief(run)["retries"], 1)
        self.assertIn("2 lần thử · 2 file · test: 12 pass, 0 fail", ship.summary(run))

    def test_restart_and_reset_give_up_the_open_try(self):
        run_id = self._run_with([{"name": "API"}])
        first = ship.set_step(run_id, "API", "running")["plan"][0]["attempt"]
        step = ship.set_step(run_id, "API", "running")["plan"][0]
        self.assertEqual((step["attempts"], step["tries"][0]["status"]), (2, "abandoned"))
        with self.assertRaisesRegex(ValueError, "lần thử cũ"):
            ship.set_step(run_id, "API", "done", attempt=first)
        step = ship.set_step(run_id, "API", "pending")["plan"][0]
        self.assertEqual((step["attempt"], step["tries"][1]["status"]), (None, "abandoned"))

    def test_run_written_before_attempt_codes_still_works(self):
        run_id = self._run_with([{"name": "API"}])
        run = ship.load(run_id)
        run["plan"] = [{"name": "API", "role": None, "mode": "main", "files": [], "done": "", "tokens": None,
                        "status": "running"}]  # 0.18 shape: no needs, no attempt
        ship.save(run)
        self.assertEqual(ship.next_steps(run)["running"], [{"name": "API", "attempt": None}])
        self.assertEqual(ship.set_step(run_id, "API", "done")["plan"][0]["status"], "done")

    def test_resume_attaches_the_run_and_says_what_is_next(self):
        run_id = self._run_with([{"name": "API"}, {"name": "UI"}, {"name": "Test", "needs": ["API", "UI"]}], "old")
        code = ship.set_step(run_id, "API", "running")["plan"][0]["attempt"]
        self.assertEqual([r["id"] for r in ship.unfinished()], [run_id])
        ship.set_step(run_id, "UI", "done", files=["src/ui.py", "src/ui.css"])
        self.assertIn("File của bước UI: src/ui.py, src/ui.css", ship.resume_text(ship.load(run_id)))
        ship.set_step(run_id, "UI", "pending")
        text = self.run_cli("ship-resume", run_id, "--session", "new")
        self.assertIn(f"API [{code}]", text)
        self.assertIn("Chạy được ngay: UI", text)
        self.assertIn("Test ← API, UI", text)
        run = ship.load(run_id)
        self.assertEqual((run["session_id"], run["past_sessions"]), ("new", ["old"]))
        self.assertEqual(ship.for_session("new")["id"], run_id)
        self.assertIn(run_id, self.run_cli("ship-resume"))
        ship.finish(run_id, "partial")
        self.assertEqual(ship.unfinished(), [])
        self.assertIn("Không có lượt nào đang dở", self.run_cli("ship-resume"))
        self.assertIn("đã kết thúc", self.run_cli("ship-resume", run_id, "--session", "third"))
        self.assertEqual(ship.load(run_id)["session_id"], "new")  # a finished run is not taken over

    def test_cli_step_attempt_files_and_next(self):
        run_id = self._run_with([{"name": "API"}, {"name": "Test", "needs": ["API"]}])
        self.assertIn("Chạy được ngay: API", self.run_cli("ship-next", run_id))
        out = self.run_cli("ship-step", run_id, "--name", "API", "--status", "running")
        code = ship.load(run_id)["plan"][0]["attempt"]
        self.assertIn(f"--attempt {code}", out)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            self.run_cli("ship-step", run_id, "--name", "API", "--status", "done")
        self.assertIn(code, err.getvalue())
        out = json.loads(self.run_cli("ship-step", run_id, "--name", "API", "--status", "done", "--attempt", code,
                                      "--file", "a.py", "--file", "b.py", "--tests", "3 pass", "--json"))
        self.assertEqual(out["plan"][0]["report"], {"files": ["a.py", "b.py"], "tests": "3 pass"})
        nxt = json.loads(self.run_cli("ship-next", run_id, "--json"))
        self.assertEqual(([s["name"] for s in nxt["ready"]], nxt["waiting"]), (["Test"], []))

    def _fail(self, run_id, name, escalation):
        code = next(s for s in ship.set_step(run_id, name, "running")["plan"] if s["name"] == name)["attempt"]
        return next(s for s in ship.set_step(run_id, name, "failed", attempt=code, escalation=escalation)["plan"]
                    if s["name"] == name)

    def test_escalation_policy_reads_and_refuses(self):
        policy = {"roles": {"developer": {"model": "sonnet", "effort": "medium"}},
                  "escalation": {"ladder": ["sonnet:medium", "opus:high"], "fail_threshold": 1}}
        self.assertEqual(ship.escalation_policy(policy), {
            "ladder": [("sonnet", "medium"), ("opus", "high")], "fail_threshold": 1,
            "roles": {"developer": ("sonnet", "medium")}})
        self.assertEqual(ship.escalation_policy({})["ladder"], [])
        for bad in ({"ladder": ["gpt:high"]}, {"ladder": ["opus"]}, {"ladder": ["opus:huge"]},
                    {"fail_threshold": 0}, {"fail_threshold": True}):
            with self.assertRaisesRegex(ValueError, "escalation"):
                ship.escalation_policy({"escalation": bad})

    def test_failed_step_climbs_the_ladder_from_its_role(self):
        esc = {"ladder": [("sonnet", "medium"), ("sonnet", "high"), ("opus", "high")], "fail_threshold": 2,
               "roles": {"developer": ("sonnet", "medium"), "reviewer": ("opus", "medium"), "docs": ("haiku", "low")}}
        run_id = self._run_with([{"name": "API", "role": "developer"}, {"name": "Rev", "role": "reviewer"},
                                 {"name": "Doc", "role": "docs"}, {"name": "Solo"}])
        self.assertNotIn("escalate", self._fail(run_id, "API", esc))  # 1 failure, threshold 2
        step = self._fail(run_id, "API", esc)
        self.assertEqual(step["escalate"], {"model": "sonnet", "effort": "high", "failures": 2})
        self.assertIn("chạy lại bằng sonnet:high", ship.summary(ship.load(run_id)))
        self.assertEqual(ship.brief(ship.load(run_id))["escalate"],
                         [{"name": "API", "model": "sonnet", "effort": "high", "failures": 2}])
        self._fail(run_id, "API", esc)
        step = self._fail(run_id, "API", esc)
        self.assertEqual(step["escalate"], {"model": "opus", "effort": "high", "failures": 4})
        self.assertEqual((step["tries"][2]["model"], step["tries"][2]["effort"]), ("sonnet", "high"))  # ran on the rung
        self.assertNotIn("model", step["tries"][0])
        self._fail(run_id, "API", esc)
        self.assertEqual(self._fail(run_id, "API", esc)["escalate"], {"exhausted": True, "failures": 6})
        self.assertIn("hết thang nâng model", ship.summary(ship.load(run_id)))
        # a role whose exact rung is not on the ladder starts at the first rung of its model
        self._fail(run_id, "Rev", esc)
        self.assertEqual(self._fail(run_id, "Rev", esc)["escalate"], {"exhausted": True, "failures": 2})
        # a model not on the ladder, or no role: starts below it
        self._fail(run_id, "Doc", esc)
        self.assertEqual(self._fail(run_id, "Doc", esc)["escalate"]["model"], "sonnet")
        self._fail(run_id, "Solo", esc)
        self.assertEqual(self._fail(run_id, "Solo", esc)["escalate"],
                         {"model": "sonnet", "effort": "medium", "failures": 2})
        # done clears the advice; no ladder, no advice
        code = ship.set_step(run_id, "Solo", "running")["plan"][3]["attempt"]
        self.assertNotIn("escalate", ship.set_step(run_id, "Solo", "done", attempt=code, escalation=esc)["plan"][3])
        self.assertIsNone(ship.escalate({"tries": [{"status": "failed"}] * 5}, {**esc, "ladder": []}))

    # 0.27: race inside ship
    ESC = {"ladder": [("sonnet", "medium"), ("sonnet", "high"), ("opus", "high")], "fail_threshold": 2,
           "roles": {"developer": ("sonnet", "medium"), "debugger": ("opus", "high"), "tester": ("sonnet", "medium")}}
    WORK = {**ship.DEFAULTS, **ship.SWITCHES}

    def test_plan_race_flag_only_on_code_subagent_steps_within_the_cap(self):
        plan = ship.check_plan([{"name": "API", "role": "developer", "mode": "subagent", "race": True},
                                {"name": "Test", "role": "tester", "mode": "subagent"}], LIMITS)
        self.assertEqual((plan[0].get("race"), "race" in plan[1]), (True, False))
        for bad in ({"name": "x", "role": "tester", "mode": "subagent", "race": True},
                    {"name": "x", "role": "developer", "mode": "main", "race": True},
                    {"name": "x", "role": "developer", "mode": "subagent", "race": "yes"}):
            with self.assertRaisesRegex(ValueError, "race"):
                ship.check_plan([bad], LIMITS)
        two = [{"name": n, "role": "developer", "mode": "subagent", "race": True} for n in ("A", "B")]
        with self.assertRaisesRegex(ValueError, "race_steps"):
            ship.check_plan(two, LIMITS)
        self.assertEqual(len(ship.check_plan(two, {**LIMITS, "race_steps": 2})), 2)
        with self.assertRaisesRegex(ValueError, "race_steps"):
            ship.check_plan(two[:1], {**LIMITS, "race_steps": 0})

    def test_failed_code_step_is_offered_a_race_of_its_rung_and_the_next(self):
        run_id = self._run_with([{"name": "API", "role": "developer", "mode": "subagent"},
                                 {"name": "Fix", "role": "debugger", "mode": "subagent"},
                                 {"name": "Test", "role": "tester", "mode": "subagent"},
                                 {"name": "Glue", "role": "developer", "mode": "main"}])

        def fail(name, workflow=self.WORK):
            code = next(s for s in ship.set_step(run_id, name, "running")["plan"] if s["name"] == name)["attempt"]
            return next(s for s in ship.set_step(run_id, name, "failed", attempt=code, escalation=self.ESC,
                                                 workflow=workflow)["plan"] if s["name"] == name)

        step = fail("API")
        self.assertEqual(step["race_next"], {"entrants": ["sonnet:medium", "sonnet:high"]})
        self.assertNotIn("escalate", step)  # the ladder waits for fail_threshold
        self.assertIn("chạy lại dạng race sonnet:medium vs sonnet:high", ship.summary(ship.load(run_id)))
        self.assertEqual(ship.next_steps(ship.load(run_id))["failed"][0]["race"], ["sonnet:medium", "sonnet:high"])
        self.assertNotIn("race_next", fail("Fix"))  # opus:high is the last rung: nothing to race against
        self.assertNotIn("race_next", fail("Test"))  # not a code step
        self.assertNotIn("race_next", fail("Glue"))  # main: the session does it, no subagents to race
        self.assertNotIn("race_next", fail("API", {**self.WORK, "race_on_failure": False}))
        self.assertIn("race_next", fail("API"))
        # once raced, the step and (with race_steps 1) the run are no longer offered one
        code = ship.set_step(run_id, "API", "running")["plan"][0]["attempt"]
        ship.link_race(run_id, "API", "2026-11-20-api", self.WORK)
        step = ship.set_step(run_id, "API", "failed", attempt=code, escalation=self.ESC,
                             workflow=self.WORK)["plan"][0]
        self.assertNotIn("race_next", step)
        self.assertEqual(step["escalate"], {"model": "opus", "effort": "high", "failures": 4})  # ladder goes on
        # done clears the offer
        code = ship.set_step(run_id, "Fix", "running")["plan"][1]["attempt"]
        self.assertNotIn("race_next",
                         ship.set_step(run_id, "Fix", "done", attempt=code, workflow=self.WORK)["plan"][1])

    def test_link_race_needs_a_running_code_step_within_the_cap(self):
        run_id = self._run_with([{"name": "API", "role": "developer", "mode": "subagent", "race": True},
                                 {"name": "UI", "role": "developer", "mode": "subagent"},
                                 {"name": "Test", "role": "tester", "mode": "subagent"}])
        self.assertEqual(ship.next_steps(ship.load(run_id))["ready"][0]["race"], True)
        with self.assertRaisesRegex(ValueError, "chưa chạy"):
            ship.link_race(run_id, "API", "r1", self.WORK)
        code = ship.set_step(run_id, "API", "running")["plan"][0]["attempt"]
        ship.set_step(run_id, "Test", "running")
        with self.assertRaisesRegex(ValueError, "vai"):
            ship.link_race(run_id, "Test", "r1", self.WORK)
        with self.assertRaisesRegex(ValueError, "không có bước"):
            ship.link_race(run_id, "Nope", "r1", self.WORK)
        run = ship.link_race(run_id, "API", "r1", self.WORK)
        self.assertEqual((run["plan"][0]["tries"][0]["id"], run["plan"][0]["tries"][0]["race"]), (code, "r1"))
        self.assertEqual(ship.brief(run)["racing"], [{"step": "API", "race": "r1"}])
        self.assertIn("· race r1", ship.summary(run))
        with self.assertRaisesRegex(ValueError, "đã đua"):
            ship.link_race(run_id, "API", "r2", self.WORK)
        ship.set_step(run_id, "UI", "running")
        with self.assertRaisesRegex(ValueError, "race_steps"):
            ship.link_race(run_id, "UI", "r2", self.WORK)
        run = ship.link_race(run_id, "UI", "r2", {**self.WORK, "race_steps": 2})
        self.assertEqual(run["plan"][1]["tries"][0]["race"], "r2")
        # the pane shows the race only while its step runs
        ship.set_step(run_id, "API", "done", attempt=code)
        self.assertEqual(ship.brief(ship.load(run_id))["racing"], [{"step": "UI", "race": "r2"}])
        self.assertIn("· race r1", ship.summary(ship.load(run_id)))

    def test_cli_step_failed_prints_the_next_rung(self):
        run_id = self._run_with([{"name": "API", "role": "developer"}])
        policy = Path(self.home.name, "policy.toml")
        policy.write_text('[roles]\ndeveloper = { model = "sonnet", effort = "medium" }\n'
                          '[escalation]\nladder = ["sonnet:medium", "opus:high"]\nfail_threshold = 1\n', encoding="utf-8")
        out = ""
        for _ in range(2):
            self.run_cli("ship-step", run_id, "--name", "API", "--status", "running")
            out = self.run_cli("ship-step", run_id, "--name", "API", "--status", "failed", "--attempt",
                               ship.load(run_id)["plan"][0]["attempt"], "--policy", str(policy))
            if "opus" in out:
                self.assertIn("↑ Bước API lỗi 1 lần: chạy lại với model opus, effort high", out)
        self.assertIn("‼ Bước API lỗi 2 lần và đã hết thang nâng model", out)
        policy.write_text('[escalation]\nladder = ["gpt:high"]\n', encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            self.run_cli("ship-step", run_id, "--name", "API", "--status", "running", "--policy", str(policy))
        self.assertIn("model:effort", err.getvalue())

    def test_cli_step_failed_offers_a_race_and_next_lists_it(self):
        run_id = self._run_with([{"name": "API", "role": "developer", "mode": "subagent"},
                                 {"name": "UI", "role": "developer", "mode": "subagent", "race": True}])
        policy = Path(self.home.name, "policy.toml")
        policy.write_text('[roles]\ndeveloper = { model = "sonnet", effort = "medium" }\n'
                          '[escalation]\nladder = ["sonnet:medium", "opus:high"]\nfail_threshold = 1\n', encoding="utf-8")
        self.assertIn("UI (developer, subagent, race)", self.run_cli("ship-next", run_id))
        self.run_cli("ship-step", run_id, "--name", "API", "--status", "running")
        out = self.run_cli("ship-step", run_id, "--name", "API", "--status", "failed", "--attempt",
                           ship.load(run_id)["plan"][0]["attempt"], "--policy", str(policy))
        self.assertIn("⚑ Bước API lỗi: chạy lại dạng race sonnet:medium vs opus:high", out)
        self.assertIn("↑ Bước API lỗi 1 lần: chạy lại với model opus", out)  # for when the race cannot run
        self.assertIn("API (1 lần thử, chạy lại dạng race sonnet:medium vs opus:high)", self.run_cli("ship-next", run_id))
        policy.write_text(policy.read_text(encoding="utf-8") + '[workflow]\nrace_on_failure = false\n', encoding="utf-8")
        self.run_cli("ship-step", run_id, "--name", "API", "--status", "running")
        out = self.run_cli("ship-step", run_id, "--name", "API", "--status", "failed", "--attempt",
                           ship.load(run_id)["plan"][0]["attempt"], "--policy", str(policy))
        self.assertNotIn("⚑", out)

    def test_stalled_needs_a_quiet_open_try(self):
        run_id = self._run_with([{"name": "API"}, {"name": "UI"}])
        ship.set_step(run_id, "API", "running", now="2026-11-18T09:00:00+00:00")
        run = ship.load(run_id)
        start = 1794992400.0  # 2026-11-18T09:00:00Z
        self.assertEqual(ship.stalled(run, start - 3600, 10, now=start + 9 * 60), [])       # started 9 minutes ago
        self.assertEqual(ship.stalled(run, start - 3600, 10, now=start + 25 * 60), [{"name": "API", "minutes": 25}])
        self.assertEqual(ship.stalled(run, start + 20 * 60, 10, now=start + 25 * 60), [])   # someone wrote 5 min ago
        self.assertEqual(ship.stalled(run, start - 3600, 0, now=start + 25 * 60), [])       # switched off
        self.assertEqual(ship.stalled(run, None, 10, now=start + 25 * 60), [])              # no transcript known
        self.assertEqual(ship.brief(run, [{"name": "API", "minutes": 25}])["stalled"], [{"name": "API", "minutes": 25}])
        self.assertEqual(ship.brief(ship.finish(run_id, "failed"), [{"name": "API", "minutes": 25}])["stalled"], [])

    def test_gate_holds_its_step_and_lets_the_rest_run(self):
        run_id = self._run_with([{"name": "API"}, {"name": "UI"}, {"name": "Test", "needs": ["API"]}])
        run, gate = ship.gate_create(run_id, "API", " Sửa component dùng chung? ", ["có", "không", "có"])
        self.assertEqual((gate["id"], gate["question"], gate["options"]), ("g1", "Sửa component dùng chung?", ["có", "không"]))
        nxt = ship.next_steps(run)
        self.assertEqual(([s["name"] for s in nxt["ready"]], nxt["gated"], nxt["waiting"]),
                         (["UI"], [{"name": "API", "gates": ["g1"]}], [{"name": "Test", "on": ["API"]}]))
        with self.assertRaisesRegex(ValueError, "chờ quyết định của người dùng .g1."):
            ship.set_step(run_id, "API", "running")
        ship.set_step(run_id, "UI", "running")  # the others go on
        self.assertEqual(ship.brief(ship.load(run_id))["gates"],
                         [{"id": "g1", "step": "API", "question": "Sửa component dùng chung?", "options": ["có", "không"]}])
        self.assertIn("[chờ    ] g1 · bước API: Sửa component dùng chung? [có | không]", ship.summary(ship.load(run_id)))
        self.assertIn("Chờ quyết định: g1", ship.resume_text(ship.load(run_id)))
        with self.assertRaisesRegex(ValueError, "chỉ nhận: có . không"):
            ship.gate_resolve(run_id, "g1", "để sau")
        run, gate = ship.gate_resolve(run_id, "g1", "có")
        self.assertEqual(gate["resolution"], "có")
        nxt = ship.next_steps(run)
        self.assertEqual(([s["name"] for s in nxt["ready"]], nxt["gated"]), (["API"], []))
        self.assertEqual(nxt["decided"], [{"id": "g1", "step": "API", "question": "Sửa component dùng chung?", "resolution": "có"}])
        self.assertEqual(ship.brief(run)["gates"], [])
        ship.set_step(run_id, "API", "done")
        self.assertEqual(ship.next_steps(ship.load(run_id))["decided"], [])  # the step is over: nothing left to act on
        with self.assertRaisesRegex(ValueError, "đã được quyết định"):
            ship.gate_resolve(run_id, "g1", "không")

    def test_gate_refuses_what_it_cannot_ask(self):
        run_id = self._run_with([{"name": "API"}])
        for kwargs, message in (({"step": "Ghost", "question": "?"}, "không có bước"),
                                ({"step": "API", "question": "  "}, "câu hỏi"),
                                ({"step": "API", "question": "?", "options": ["một"]}, "ít nhất 2")):
            with self.assertRaisesRegex(ValueError, message):
                ship.gate_create(run_id, **kwargs)
        _, free = ship.gate_create(run_id, "API", "Tên cột là gì?")
        self.assertEqual(free["options"], [])
        with self.assertRaisesRegex(ValueError, "không có cổng"):
            ship.gate_resolve(run_id, "g9", "x")
        with self.assertRaisesRegex(ValueError, "trống"):
            ship.gate_resolve(run_id, "g1", " ")
        self.assertEqual(ship.gate_resolve(run_id, "g1", "Doanh thu")[1]["resolution"], "Doanh thu")
        # a gate on a running step does not stop it; a finished run takes no gate and shows none
        ship.set_step(run_id, "API", "running")
        ship.gate_create(run_id, "API", "Giữ API cũ?", ["có", "không"])
        self.assertEqual(ship.next_steps(ship.load(run_id))["gated"], [])
        self.assertEqual(ship.brief(ship.finish(run_id, "partial"))["gates"], [])
        with self.assertRaisesRegex(ValueError, "đã kết thúc"):
            ship.gate_create(run_id, "API", "?")

    def test_cli_gate_create_list_resolve(self):
        run_id = self._run_with([{"name": "API"}, {"name": "UI"}])
        out = self.run_cli("ship-gate", run_id, "--step", "API", "--question", "Gộp vào nhánh chung?",
                           "--option", "có", "--option", "không")
        self.assertIn("Chờ quyết định: g1 · bước API: Gộp vào nhánh chung? [có | không]", out)
        self.assertIn(f"ship-gate {run_id} --resolve g1 --answer", out)
        self.assertIn("Chờ quyết định của người dùng: API (g1)", self.run_cli("ship-next", run_id))
        self.assertIn("g1 · bước API", self.run_cli("ship-gate", run_id))
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            self.run_cli("ship-gate", run_id, "--resolve", "g1")
        self.assertIn("--answer", err.getvalue())
        out = json.loads(self.run_cli("ship-gate", run_id, "--resolve", "g1", "--answer", "có", "--json"))
        self.assertEqual(out["gate"]["resolution"], "có")
        self.assertIn("Đã quyết định: g1 · bước API: Gộp vào nhánh chung? → có", self.run_cli("ship-next", run_id))
        self.assertIn("không có cổng quyết định nào", self.run_cli("ship-gate", self._run_with([{"name": "X"}])))

    def test_cli_start_stage_step_finish(self):
        started = json.loads(self.run_cli("ship-start", "--title", "Trang báo cáo", "--session", "s-9", "--cwd", "C:/r"))
        run_id = started["run"]["id"]
        self.assertEqual(started["workflow"]["max_children"], 4)
        self.assertEqual(len(started["stages"]), 7)
        plan = Path(self.home.name, "plan.json")
        plan.write_text(json.dumps({"steps": [{"name": "UI", "role": "developer", "mode": "subagent"}]}), encoding="utf-8")
        self.assertIn("[pending] UI", self.run_cli("ship-stage", run_id, "--stage", "3", "--plan", str(plan)))
        out = json.loads(self.run_cli("ship-step", run_id, "--name", "UI", "--status", "done", "--json"))
        self.assertEqual(out["plan"][0]["status"], "done")
        projects = Path(self.home.name, "projects")
        projects.mkdir()
        out = json.loads(self.run_cli("ship-finish", run_id, "--result", "partial", "--json", "--projects-dir", str(projects)))
        self.assertEqual((out["stage"], out["result"]), (6, "partial"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            self.run_cli("ship-stage", run_id, "--stage", "9")
        self.assertIn("0 tới 6", err.getvalue())

    def test_auto_approval_looks_at_the_kind_of_risk_not_only_the_budget(self):
        on = {**LIMITS, "auto_approve_usd": 2.0}
        self.assertFalse(ship.auto_approval(LIMITS, CHEAP)["auto"])  # auto_approve_usd = 0: always ask
        self.assertEqual(ship.auto_approval(on, None)["reasons"], ["chưa có phiếu ước lượng cho lượt này"])
        plain = ship.auto_approval(on, CHEAP, [{"name": "UI", "mode": "subagent"}])
        self.assertTrue(plain["auto"])
        self.assertIn("Tự duyệt: tự duyệt vì phiếu $1.20 ≤ $2", ship.approval_text(plain))
        self.assertIn("$2.50 > $2", ship.auto_approval(on, {**CHEAP, "usd": {"budget": 2.5}})["reasons"][0])
        # cheap, but the kind of risk decides: named once though two parts carry it
        risky = {**CHEAP, "parts": [{"risks": [FLYWAY]}, {"risks": [FLYWAY, {"code": "no_tests", "name": "x"}]}]}
        verdict = ship.auto_approval(on, risky)
        self.assertEqual((verdict["auto"], verdict["reasons"]),
                         (False, ["loại rủi ro phải có người duyệt: Có Flyway / đổi schema (flyway)"]))
        self.assertIn("  - loại rủi ro phải có người duyệt", ship.approval_text(verdict))
        self.assertTrue(ship.auto_approval({**on, "auto_approve_never": []}, risky)["auto"])  # the list is the policy's
        self.assertEqual(ship.auto_approval(on, {**CHEAP, "risk_level": "high"})["reasons"], ["mức rủi ro của phiếu: Cao"])
        opened = ship.auto_approval(on, CHEAP, [{"name": "API", "mode": "session"}, {"name": "Test", "mode": "subagent"}])
        self.assertIn("mở 1 phiên con (API)", opened["reasons"][0])
        self.assertEqual(len(ship.auto_approval(on, {**risky, "usd": {"budget": 9}, "risk_level": "high"})["reasons"]), 3)

    def test_cli_approval_and_the_auto_approved_flag(self):
        from ctt.estimate import ledger
        Path(self.home.name, "policy.toml").write_text("[workflow]\nauto_approve_usd = 2\n", encoding="utf-8")
        ledger.append({"event": "created", "estimate": CHEAP})
        ledger.append({"event": "created", "estimate": {**CHEAP, "id": "est-money", "parts": [{"risks": [
            {"code": "money", "name": "Tiền tệ (ví, hoa hồng, phí, thanh toán)"}]}]}})
        plan = Path(self.home.name, "plan.json")
        plan.write_text(json.dumps({"steps": [{"name": "UI", "role": "developer", "mode": "subagent"}]}), encoding="utf-8")

        def start():
            return json.loads(self.run_cli("ship-start", "--title", "Sửa nhãn", "--session", "none", "--cwd", "C:/r"))["run"]["id"]

        run_id = start()
        self.assertIn("Tự duyệt: tự duyệt vì phiếu $1.20 ≤ $2",
                      self.run_cli("ship-approval", run_id, "--estimate", "est-cheap", "--plan", str(plan)))
        asked = json.loads(self.run_cli("ship-approval", run_id, "--estimate", "est-money", "--json"))
        self.assertEqual((asked["auto"], len(asked["reasons"])), (False, 1))
        self.assertIn("Tiền tệ", asked["reasons"][0])
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):  # the flag is checked, not believed
            self.run_cli("ship-stage", run_id, "--stage", "3", "--estimate", "est-money", "--plan", str(plan), "--auto-approved")
        self.assertIn("không được tự duyệt", err.getvalue())
        self.assertEqual(ship.load(run_id)["stage"], 0)
        out = json.loads(self.run_cli("ship-stage", run_id, "--stage", "3", "--estimate", "est-cheap", "--plan", str(plan),
                                      "--auto-approved", "--json"))
        self.assertEqual((out["stage"], out["approval"]["by"]), (3, "auto"))
        self.assertIn("Duyệt lần 1: tự duyệt vì phiếu $1.20", ship.summary(out))
        by_hand = json.loads(self.run_cli("ship-stage", start(), "--stage", "3", "--estimate", "est-money", "--plan", str(plan),
                                          "--json"))
        self.assertEqual(by_hand["approval"]["by"], "user")
        self.assertNotIn("Duyệt lần 1", ship.summary(by_hand))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.run_cli("ship-approval", run_id, "--estimate", "est-ghost")

    def test_fix_rounds_are_counted_and_stop_at_the_limit(self):
        # 0.36: stage 4 used to leave no trace of how often the work was redone, and the cap was the model's to keep
        run_id = ship.start("Sửa nhãn", None, "C:/r")["id"]
        self.assertEqual(len(ship.add_fix_round(run_id, "test đăng nhập trượt", limit=2)["fixes"]), 1)
        out = self.run_cli("ship-fix", run_id, "--note", "thiếu kiểm quyền")  # [workflow] fix_rounds = 2 by default
        self.assertIn("Vòng sửa: 2 · test đăng nhập trượt · thiếu kiểm quyền", out)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            self.run_cli("ship-fix", run_id)
        self.assertIn("hết [workflow] fix_rounds = 2", err.getvalue())
        self.assertEqual(len(ship.load(run_id)["fixes"]), 2)
        Path(self.home.name, "policy.toml").write_text("[workflow]\nfix_rounds = 0\n", encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.run_cli("ship-fix", ship.start("Khác", None, "C:/r")["id"])


    def test_parallel_step_reports_keep_every_change(self):
        """0.24.0: agents of stage 3 report at once; each change must survive and the file stay readable."""
        import subprocess
        import sys
        repo = str(Path(__file__).resolve().parent.parent)
        ship.save({"id": "par", "title": "t", "stage": 3,
                   "plan": [{"name": f"s{i}", "status": "pending"} for i in range(6)]})
        script = ("import sys; sys.path.insert(0, sys.argv[1]); from ctt import ship\n"
                  "for _ in range(4): ship.set_step('par', sys.argv[2], 'running')")
        env = {**os.environ, "CTT_HOME": self.home.name}
        procs = [subprocess.Popen([sys.executable, "-I", "-c", script, repo, f"s{i}"], env=env,
                                  stderr=subprocess.PIPE, text=True) for i in range(6)]
        errors = [p.communicate()[1] for p in procs]
        self.assertEqual([p.returncode for p in procs], [0] * 6, errors)
        self.assertEqual([s.get("attempts") for s in ship.load("par")["plan"]], [4] * 6)


if __name__ == "__main__":
    unittest.main()
