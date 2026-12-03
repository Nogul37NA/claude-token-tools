"""Command line: report | calibrate | sync."""
import argparse
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from ctt import __version__, config, limits
from ctt.policy import load_policy, sync
from ctt.pricing import load_prices
from ctt.reports import calibration_report, usage_report
from ctt.sessions import aggregate
from ctt.transcripts import scan


def _load(args):
    data = scan(args.projects_dir)
    if data.bad_lines:
        print(f"⚠ Bỏ qua {data.bad_lines} dòng transcript không đọc được", file=sys.stderr)
    return data, load_prices(args.prices)


def cmd_report(args):
    data, prices = _load(args)
    since = date.today() - timedelta(days=args.days - 1)
    print(usage_report(data, aggregate(data, prices, since), prices, args.days, Path(args.out)))
    from ctt import cachebreaks
    try:  # 0.36: two lines on context written to the cache again — a bad [cache_breaks] must not cost the report
        opts = cachebreaks.settings(load_policy(None))
        print("\n" + cachebreaks.text(cachebreaks.find(data, prices, since, opts), args.days, opts, brief=True))
    except ValueError as error:
        print(f"\n⚠ {error}", file=sys.stderr)


def cmd_cache_breaks(args):
    import json
    from ctt import cachebreaks
    data, prices = _load(args)
    try:
        opts = cachebreaks.settings(load_policy(args.policy))
    except ValueError as error:
        _ship_fail(error)
    rows = cachebreaks.find(data, prices, date.today() - timedelta(days=args.days - 1), opts)
    print(json.dumps(cachebreaks.as_json(rows), ensure_ascii=False) if args.json else cachebreaks.text(rows, args.days, opts))


def cmd_calibrate(args):
    data, prices = _load(args)
    since = date.today() - timedelta(days=args.days - 1)
    print(calibration_report(aggregate(data, prices, since), since, Path(args.out)))


def cmd_sync(args):
    result = sync(load_policy(args.policy), apply=args.apply, user_settings=args.user_settings,
                  user_agents=args.user_agents, extra_roots=args.root, agents_only=args.agents_only)
    mode = "ĐÃ GHI" if args.apply else "DRY RUN — chưa ghi, thêm --apply để ghi"
    print(f"\n{mode}: agent {result.agents_changed} đổi, {result.agents_unchanged} đã đúng, "
          f"{result.agents_skipped} bỏ qua; settings {result.settings_changed} đổi")


def cmd_init(args):
    """Create or update the user's policy file with the folders that hold their projects."""
    path = config.ctt_home() / "policy.toml"
    roots = [str(Path(root).expanduser().resolve()) for root in args.root]
    missing = [root for root in roots if not Path(root).is_dir()]
    if missing:
        sys.exit(f"Không thấy thư mục: {', '.join(missing)}")
    roots_line = "roots = [" + ", ".join(f"'{root}'" for root in roots) + "]"
    if path.exists():
        text = path.read_text(encoding="utf-8")
        if re.search(r"(?m)^roots\s*=.*$", text):
            text = re.sub(r"(?m)^roots\s*=.*$", lambda _: roots_line, text, count=1)
        else:
            text = text.rstrip("\n") + f"\n\n[scan]\n{roots_line}\n"
    else:
        text = ("# Policy riêng của máy này — ghi đè lên defaults/policy.toml của claude-token-tools.\n"
                f"[scan]\n{roots_line}\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"Đã ghi {path}\n{roots_line}")


def cmd_estimate(args):
    from ctt.estimate import engine, ledger, profile as profile_module, render  # noqa: F811
    risks = engine.load_risks()
    try:
        task = profile_module.load(args.profile, risks)
    except profile_module.ProfileError as error:
        sys.exit(f"Hồ sơ task chưa hợp lệ:\n{error}")
    settings = engine.load_settings()
    data, prices = _load(args)
    since = date.today() - timedelta(days=settings["days"] - 1)
    usd_per_percent, _ = limits.median_usd_per_percent(limits.load(config.ctt_home() / "plan_snapshots.jsonl"))
    est = engine.estimate(task, aggregate(data, prices, since), prices, load_policy(), settings, risks, usd_per_percent)
    if not args.no_save:  # a re-run of the same profile gets its own id, so approving one never hits another
        existing = ledger.load()
        base, suffix = est["id"], 2
        while est["id"] in existing:
            est["id"] = f"{base}-{suffix}"
            suffix += 1

    session = None
    if args.session == "auto":
        # 0.22.1: also when --cwd is a work folder other than the session's (was: no session, so no budget
        # warnings and nothing for estimate-check to compare)
        session = ledger.running_session(args.projects_dir, Path(args.cwd))
    elif args.session != "none":
        path = next(Path(args.projects_dir).glob(f"*/{args.session}.jsonl"), None)
        session = (args.session, str(path), path.stat().st_size) if path else None
    print(render.text_card(est))
    out_dir = config.ctt_home() / "estimates"
    out_dir.mkdir(parents=True, exist_ok=True)
    page = out_dir / f"{est['id']}.html"
    page.write_text(render.html_page(est, args.week_used), encoding="utf-8")
    if not args.no_save:
        ledger.append({"event": "created", "estimate": est,
                       "session_id": session[0] if session else None,
                       "transcript_path": session[1] if session else None,
                       "start_offset": session[2] if session else 0})
    print(f"\nTrang phiếu: {page}")
    print(f"Gắn với phiên: {session[0] if session else 'không'}"
          + ("" if args.no_save else f" · duyệt ngân sách: ctt estimate-approve {est['id']}"))


def cmd_estimate_approve(args):
    from ctt.estimate import ledger
    records = ledger.load()
    if args.id not in records:
        sys.exit(f"Không thấy phiếu {args.id}")
    ledger.append({"event": "approved", "id": args.id, "at": ledger.now_iso()})
    record = records[args.id]
    print(f"Đã duyệt {args.id}: ngân sách {record['estimate']['tokens']['budget'] / 1e6:.1f}M token"
          + (f", hook theo dõi phiên {record['session_id']}" if record["session_id"] else " (không gắn phiên nào)"))


def cmd_estimate_check(args):
    from ctt.estimate import ledger
    records = ledger.load()
    if args.id:
        records = {k: v for k, v in records.items() if k == args.id}
    data, prices = _load(args)
    rows = ledger.check(records, data, prices)
    print(f"{'Phiếu':<22}{'Trạng thái':<11}{'P50':>9}{'P90':>9}{'Thực tế':>10}{'/P50':>7}  ≤P90  Tên")
    for row in rows:
        print(f"{row['id']:<22}{row['status']:<11}{row['p50'] / 1e6:>8.1f}M{row['p90'] / 1e6:>8.1f}M"
              f"{row['actual'] / 1e6:>9.1f}M{row['ratio']:>7.2f}  {'✓' if row['within_p90'] else '✗':^4}  {row['title'][:50]}")
    print("\n" + ledger.check_summary(rows))


def cmd_estimate_backtest(args):
    from ctt.estimate import engine
    settings = engine.load_settings()
    data, prices = _load(args)
    since = date.today() - timedelta(days=args.days - 1)
    rows = engine.backtest(aggregate(data, prices, since), prices, load_policy(), settings, engine.load_risks())
    print(f"{'File':>5} {'Nhiều ngày':<11}{'Thực tế':>9}{'P50':>9}{'P90':>9}  ≤P90 ≤NS  Phiên")
    for row in sorted(rows, key=lambda r: r["actual"], reverse=True):
        print(f"{row['files']:>5} {'có' if row['multi_day'] else '':<11}{row['actual'] / 1e6:>8.1f}M{row['p50'] / 1e6:>8.1f}M"
              f"{row['p90'] / 1e6:>8.1f}M  {'✓' if row['within_p90'] else '✗':^4}{'✓' if row['within_budget'] else '✗':^4} "
              f"{row['title'][:45]}")
    for name, subset in (("Tất cả", rows), ("Trong 1 ngày", [r for r in rows if not r["multi_day"]]),
                         ("Nhiều ngày", [r for r in rows if r["multi_day"]])):
        if subset:
            hit = sum(r["within_p90"] for r in subset)
            budget_hit = sum(r["within_budget"] for r in subset)
            print(f"{name:<13} N={len(subset):<3} ≤ P90: {hit}/{len(subset)} ({hit / len(subset):.0%}) · "
                  f"≤ ngân sách: {budget_hit}/{len(subset)} ({budget_hit / len(subset):.0%})")


def cmd_agent_usage(args):
    import json
    from ctt import live
    print(json.dumps(live.agent_usage(args.projects_dir, args.session, load_prices(args.prices)), ensure_ascii=False))


def cmd_agents(args):
    import json
    from ctt import agents
    found = agents.list_agents(args.cwd, load_policy(args.policy))
    if args.json:
        print(json.dumps({"agents": found}, ensure_ascii=False))
        return
    for agent in found:
        print(f"{agent['call']:<28} {agent['level']:<8} vai {agent['role'] or '—':<10} {agent['model'] or 'inherit'}")


def cmd_mcp(args):
    import json
    from ctt import mcp
    data = mcp.list_servers(args.cwd, args.projects_dir, args.session)
    print(json.dumps(data, ensure_ascii=False) if args.json else mcp.describe(data))


def cmd_delegation(args):
    import json
    from ctt import delegation
    prices = load_prices(args.prices)
    if args.json:
        print(json.dumps(delegation.thresholds(args.projects_dir, prices, load_policy(args.policy), args.session),
                         ensure_ascii=False))
        return
    print(delegation.report(delegation.runs(args.projects_dir, prices, args.days), prices, args.days, args.main_model))


def cmd_agent_log(args):
    import json
    from ctt import agentlog
    print(json.dumps(agentlog.agent_log(args.projects_dir, args.session, args.agent, args.last), ensure_ascii=False))


def cmd_permissions(args):
    import json
    from ctt import permissions
    profile = permissions.load_permissions(args.permissions, args.policy)
    print(json.dumps(profile, ensure_ascii=False) if args.json else permissions.describe(profile))


def cmd_permissions_set(args):
    import json
    from ctt import permissions
    try:
        profile = permissions.set_role(
            args.role, outside=args.outside, mcp=args.mcp,
            enabled=None if args.enabled is None else args.enabled == "true",
            add=tuple(args.add) if args.add else None, remove=tuple(args.remove) if args.remove else None,
            reset=args.reset)
    except ValueError as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(profile, ensure_ascii=False))
    return 0


def cmd_handoff_facts(args):
    import json
    from ctt import handoff
    print(json.dumps(handoff.facts(args.cwd), ensure_ascii=False, indent=1))


def cmd_handoff_save(args):
    from ctt import handoff
    text = Path(args.file).read_text(encoding="utf-8") if args.file != "-" else sys.stdin.read()
    try:
        path, tokens = handoff.save(args.topic, text)
    except ValueError as error:
        print(f"✗ Chưa lưu: {error}", file=sys.stderr)
        raise SystemExit(2)
    print(f"✓ Đã lưu bản bàn giao (~{tokens} token): {path}")


def cmd_devtest(args):
    import json
    from ctt import devtest
    try:
        text = sys.stdin.read() if args.spec == "-" else Path(args.spec).read_text(encoding="utf-8-sig")
        raw = json.loads(text)
        path, tester, stats = devtest.generate(raw, args.out, tester_cli=args.tester, cwd=args.cwd)
    except OSError as error:
        print(f"✗ Không đọc / ghi được file: {error}", file=sys.stderr)
        raise SystemExit(2)
    except json.JSONDecodeError as error:
        print(f"✗ Spec không phải JSON hợp lệ: dòng {error.lineno}, cột {error.colno}: {error.msg}", file=sys.stderr)
        raise SystemExit(2)
    except devtest.SpecError as error:
        print(f"✗ Spec sai — {error}", file=sys.stderr)
        raise SystemExit(2)
    print(f"✓ Đã tạo file dev test: {path}")
    for sheet in stats["sheets"]:
        print(f"  Dev test · {sheet['name']}: {sheet['total']} case "
              f"(Main {sheet['Main']}, Sub {sheet['Sub']}, Exception {sheet['Exception']})")
    if stats["smoke_cases"]:
        print(f"  Smoke test: {stats['smoke_cases']} case trong {stats['smoke_sections']} mục")
    print(f"  Người thực hiện: {tester or '(chưa có — điền tay)'}")


def _autotest_call(action):
    """Chạy một việc của autotest; lỗi đầu vào → thông báo tiếng Việt, thoát mã 2."""
    from ctt import autotest
    try:
        return action(autotest)
    except autotest.AutotestError as error:
        print(f"✗ {error}", file=sys.stderr)
        raise SystemExit(2)
    except OSError as error:
        print(f"✗ Không đọc / ghi được file: {error}", file=sys.stderr)
        raise SystemExit(2)


def _read_json(path):
    import json
    from ctt import autotest
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except ValueError as error:
        raise autotest.AutotestError(f"{path}: không phải JSON hợp lệ ({error})")


def _write_json(data, out):
    import json
    text = json.dumps(data, ensure_ascii=False, indent=1)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text, encoding="utf-8")
    return text


def cmd_autotest_parse(args):
    def run(autotest):
        data = autotest.parse(args.file, args.sheet)
        text = _write_json(data, args.out)
        print(text if args.json else autotest.parse_text(data))
        if args.out and not args.json:
            print(f"JSON: {args.out}")
    _autotest_call(run)


def cmd_autotest_preflight(args):
    def run(autotest):
        data = _read_json(args.cases)
        repo = args.repo or autotest.settings(load_policy(None))["repo"] or str(Path.cwd())
        report = autotest.preflight(data, repo, builds=args.app)
        _write_json(report, args.out)
        print(_write_json(report, None) if args.json else autotest.preflight_text(report))
    _autotest_call(run)


def cmd_autotest_collect(args):
    def run(autotest):
        data = autotest.collect(_read_json(args.cases), args.report, args.platform, args.browser or "")
        _write_json(data, args.out)
        results = data["runs"][0]["results"]
        count = {s: sum(1 for r in results.values() if r["status"] == s) for s in ("pass", "fail", "skip")}
        where = args.platform + (f" / {args.browser}" if args.browser else "")
        print(f"✓ {len(results)} case ({where}): pass {count['pass']}, fail {count['fail']}, "
              f"skip {count['skip']} → {args.out}")
        if data["unmatched"]:
            print(f"⚠ {len(data['unmatched'])} test không ghép được mã case (tên test cần chứa [mã case]): "
                  + "; ".join(data["unmatched"][:10]))
    _autotest_call(run)


def cmd_autotest_result(args):
    def run(autotest):
        settings = autotest.settings(load_policy(None))
        runs = autotest.load_results(args.results)
        tester = args.tester or settings["tester"] or _git_user(args.file)
        report = autotest.write_results(args.file, runs, args.round, tester, args.out or settings["out_dir"] or None,
                                        force=args.force)
        print(f"✓ Đã ghi kết quả vòng {args.round} vào bản sao: {report['path']}")
        print(f"  {report['cases']} case, {report['written']} ô; người thực hiện: {tester or '(trống)'}")
        if report.get("formula_cells"):
            print(f"  Giữ nguyên {report['formula_cells']} ô công thức (Excel tự tính lại khi mở)")
        if report["skipped_cells"]:
            print(f"  Bỏ qua {len(report['skipped_cells'])} ô đã có dữ liệu: " + ", ".join(report["skipped_cells"][:10]))
        if report["kept"]:
            print(f"  Giữ nguyên {len(report['kept'])} ô kết quả đã có dữ liệu (thêm --force để ghi đè): "
                  + ", ".join(report["kept"][:10]))
        if report["partial"]:
            print(f"  ⚠ {len(report['partial'])} case ghi vào cột gộp nhiều nền tảng nhưng mới chạy một phần "
                  f"(đã ghi chú ở cột Note): " + ", ".join(report["partial"][:10]))
        if report["homeless"]:
            print(f"  ⚠ {len(report['homeless'])} case có kết quả nhưng không có cột vòng {args.round} cho nền tảng / "
                  f"trình duyệt đó: " + ", ".join(report["homeless"][:10]))
        if report["unknown_ids"]:
            print(f"  ⚠ {len(report['unknown_ids'])} mã trong kết quả không có trong file: "
                  + ", ".join(report["unknown_ids"][:10]))
    _autotest_call(run)


def cmd_autotest_postman_draft(args):
    def run(autotest):
        from ctt import postman
        spec, skipped = postman.draft(_read_json(args.cases), args.sheet)
        if not spec["requests"]:
            raise autotest.AutotestError("không case nào có dòng \"Endpoint: <METHOD> <path>\" (hoặc \"GET /…\") trong "
                                         "Procedure — không rút ra được request nào")
        _write_json(spec, args.out)
        todo = [r for r in spec["requests"] if r.get("todo")]
        print(f"✓ {len(spec['requests'])} request nháp → {args.out}")
        print(f"  Biến: {', '.join(spec['variables'])}")
        print(f"  {len(todo)} request cần rà (trường \"todo\"): " + ", ".join(r["id"] for r in todo[:10])
              if todo else "  Không request nào có ghi chú cần rà — vẫn nên đọc lướt trước khi dựng")
        if skipped:
            print(f"  ⚠ {len(skipped)} case API không rút ra được request (không thấy METHOD + path): "
                  + ", ".join(skipped[:10]))
    _autotest_call(run)


def cmd_autotest_postman_build(args):
    import json
    from ctt import postman

    def run(autotest):
        try:
            collection, spec = postman.build(_read_json(args.requests))
        except postman.PostmanError as error:
            raise autotest.AutotestError(f"Spec sai — {error}")
        folder = Path(args.out)
        folder.mkdir(parents=True, exist_ok=True)
        stem = re.sub(r"[^A-Za-z0-9_.\-]+", "-", spec["name"]).strip("-") or "api-test"
        path = folder / f"{stem}.postman_collection.json"
        path.write_text(json.dumps(collection, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"✓ Collection: {path} — {len(spec['requests'])} request")
        empty = [name for name, value in spec["variables"].items() if value == ""]
        if empty:
            print(f"  Biến cần truyền lúc chạy: {', '.join(empty)}")
        if spec["saved"]:
            print(f"  Biến lấy từ response (luồng nối nhau): {', '.join(spec['saved'])}")
        print("  Chạy: " + postman.run_command(path, spec, folder / "test-results" / f"{stem}-junit.xml"))
    _autotest_call(run)


def cmd_testcase_build(args):
    import json
    from ctt import testcase
    try:
        text = sys.stdin.read() if args.spec == "-" else Path(args.spec).read_text(encoding="utf-8-sig")
        spec = json.loads(text)
        if args.resolve_env:  # 0.36: ${env:…} → value, here in the tool: the value never passes through the model
            spec = testcase.resolve_env(spec)
        path, stats = testcase.generate(spec, args.out, cwd=args.cwd, profile=args.profile)
    except OSError as error:
        print(f"✗ Không đọc / ghi được file: {error}", file=sys.stderr)
        raise SystemExit(2)
    except json.JSONDecodeError as error:
        print(f"✗ Spec không phải JSON hợp lệ: dòng {error.lineno}, cột {error.colno}: {error.msg}", file=sys.stderr)
        raise SystemExit(2)
    except testcase.SpecError as error:
        print(f"✗ Spec sai — {error}", file=sys.stderr)
        raise SystemExit(2)
    print(f"✓ Đã tạo file test case: {path}")
    print(f"  Mẫu: {stats['template']}")
    for module in stats["modules"]:
        print(f"  {module['sheet']}: {module['cases']} case, {module['sections']} mục — ID {module['ids']}")
    print(f"  Tổng {stats['total']} case; Evidence {stats['evidence']} dòng")
    if args.resolve_env:
        print("  ⚠ File chứa giá trị thật của các biến ${env:…} (mật khẩu) — không commit, không gửi ra ngoài nhóm")


def cmd_testcase_env(args):
    import json
    from ctt import testcase
    policy = load_policy(None)
    try:
        conf = testcase.settings(policy, args.profile)
    except testcase.SpecError as error:
        print(f"✗ {error}", file=sys.stderr)
        raise SystemExit(2)
    report = testcase.env_report(conf["environments"])  # 0.36: ${env:TÊN} stays a reference; only set / not set is told
    print(json.dumps({"profile": conf["profile"] or "(chung)", "profiles": testcase.profiles(policy),
                      "template": conf["template"],
                      "platform": conf["platform"], "creator": conf["creator"], "qa": conf["qa"],
                      "environments": conf["environments"],
                      "env": {name: "đã đặt" if found else "CHƯA ĐẶT" for name, found in report["refs"].items()}},
                     ensure_ascii=False, indent=1))
    for where in report["plain"]:
        print(f"⚠ environments.{where}: mật khẩu ghi thẳng trong policy.toml — đổi thành ${{env:TÊN_BIẾN}} và đặt biến đó "
              "trên máy (giá trị sẽ không vào context của model)", file=sys.stderr)
    if not conf["environments"]:
        where = f"[testcase.profiles.{conf['profile']}.environments.<tên>]" if conf["profile"] else \
            "[testcase.environments.<tên>]"
        print(f"(chưa khai môi trường / tài khoản test — thêm {where} vào ~/.claude/claude-token-tools/policy.toml)",
              file=sys.stderr)


def cmd_testcase_read(args):
    def run(autotest):
        from ctt import testcase
        spec = testcase.read_spec(args.file)
        _write_json(spec, args.out)
        cases = sum(len(s["cases"]) for m in spec["modules"] for s in m["sections"])
        print(f"✓ {len(spec['modules'])} module, {cases} case → {args.out}")
        if spec["filled_results"]:
            print(f"⚠ File đã có {spec['filled_results']} ô kết quả được điền — dựng lại sẽ để trống vùng kết quả")
    _autotest_call(run)


def _git_user(near):
    import subprocess
    try:
        ran = subprocess.run(["git", "-C", str(Path(near).resolve().parent), "config", "user.name"],
                             capture_output=True, text=True, encoding="utf-8", timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return ran.stdout.strip() if ran.returncode == 0 else ""


def _ship_out(run, as_json):
    import json
    from ctt import ship
    print(json.dumps(run, ensure_ascii=False) if as_json else ship.summary(run))


def _ship_limits(args):
    from ctt import ship
    from ctt.permissions import load_permissions
    policy = load_policy(getattr(args, "policy", None))
    limits = ship.settings(policy)
    limits.update(load_permissions(policy_file=getattr(args, "policy", None))["sessions"])
    from ctt import review
    limits["external_review"] = review.settings(policy)["external"]  # 0.22: stage 4 runs `ship-review` when true
    return limits


def _ship_fail(error):
    print(f"✗ {error}", file=sys.stderr)
    raise SystemExit(2)


def cmd_ship_start(args):
    import json
    from ctt import ship
    try:
        limits = _ship_limits(args)
    except ValueError as error:
        _ship_fail(error)
    try:
        roles = ship.role_notes(load_policy(args.policy))
    except ValueError as error:
        _ship_fail(error)
    run = ship.start(args.title, _ship_session(args), args.cwd)
    print(json.dumps({"run": run, "workflow": limits, "stages": list(ship.STAGES), "roles": roles},
                     ensure_ascii=False, indent=1))


def _ship_session(args):
    """--session auto | none | <id> → the session id, or None."""
    from ctt.estimate import ledger
    if args.session == "none":
        return None
    if args.session != "auto":
        return args.session
    found = ledger.running_session(args.projects_dir, Path(args.cwd))
    return found[0] if found else None


def _race_out(race, as_json):
    import json
    from ctt import race as racing
    if as_json:
        print(json.dumps(race, ensure_ascii=False))
        return
    print(f"Cuộc đua {race['id']} · {race['title']} · {race['status']}")
    for e in race["entrants"]:
        print(f"  {e['name']} · {e['model']}:{e['effort']} · {e['status']}"
              + (f" · điểm {racing.quality(e):g}" if racing.quality(e) is not None else "")
              + (f" · {e['branch']}" if e.get("branch") else ""))
    if race.get("winner"):
        print(f"  Thắng: {race['winner']}")


def cmd_race_start(args):
    import json
    from ctt import race as racing
    from ctt import ship
    if bool(args.ship) != bool(args.step):
        _ship_fail("--ship và --step đi cùng nhau (lượt ship và tên bước được đua)")
    link, workflow = None, None
    try:
        policy = load_policy(args.policy)
        limits = racing.settings(policy)
        spec = args.entrants or limits["entrants"]
        if args.ship:  # 0.27: one step of a /token-tools:ship run, raced
            workflow = ship.settings(policy)
            step = ship.check_race(ship.load(args.ship), args.step, workflow)
            link = {"run": args.ship, "step": args.step, "attempt": step["attempt"]}
            spec = args.entrants or (step.get("race_next") or {}).get("entrants") or spec
        entrants = racing.parse_entrants(spec, limits["max_entrants"])
        try:
            racing.check_clean(args.cwd)
        except ValueError as error:
            if link:
                raise ValueError(f"{error}. Trong ship: không đua bước này — chạy 1 agent như thường (thang nâng "
                                 f"model), ghi --note \"race bỏ qua: tree bẩn\"") from error
            raise
    except ValueError as error:
        _ship_fail(error)
    race = racing.start(args.title, args.task, entrants, _ship_session(args), args.cwd, ship=link)
    if link:
        try:
            ship.link_race(args.ship, args.step, race["id"], workflow)
        except ValueError as error:
            racing.cancel(race["id"], note=f"không gắn được vào lượt ship: {error}")
            _ship_fail(error)
    print(json.dumps({"race": race, "brief": racing.brief_lines(race)}, ensure_ascii=False, indent=1))


def cmd_race_apply(args):
    from ctt import race as racing
    try:
        out = racing.apply_winner(args.id, args.to)
    except ValueError as error:
        _ship_fail(error)
    if args.json:
        import json
        print(json.dumps(out, ensure_ascii=False))
        return
    print(f"Đã áp bản thắng vào {out['target']} (chưa commit): {len(out['files'])} file")
    for name in out["files"]:
        print(f"  {name}")
    if out["untracked"]:
        print("⚠ File chưa git add trong worktree bản thắng, không có trong diff: " + ", ".join(out["untracked"]))


def cmd_race_entry(args):
    from ctt import race as racing
    try:
        race = racing.set_entry(args.id, args.name, args.agent_id, args.worktree, args.branch, args.status, args.note)
    except ValueError as error:
        _ship_fail(error)
    _race_out(race, args.json)


def cmd_race_score(args):
    from ctt import race as racing
    try:
        race = racing.score(args.id, args.name, args.tests_pass, args.tests_fail, args.review, args.notes)
    except ValueError as error:
        _ship_fail(error)
    _race_out(race, args.json)


def cmd_race_report(args):
    import json
    from ctt import race as racing
    try:
        tie = racing.settings(load_policy(args.policy))["tie_points"]
        result = racing.report(args.id, args.projects_dir, load_prices(args.prices), tie)
    except ValueError as error:
        _ship_fail(error)
    print(json.dumps({key: result[key] for key in ("race", "rows", "suggested", "reason")}, ensure_ascii=False)
          if args.json else racing.report_text(result))


def cmd_race_pick(args):
    from ctt import race as racing
    try:
        race = racing.pick(args.id, args.winner, args.note)
    except ValueError as error:
        _ship_fail(error)
    _race_out(race, args.json)


def cmd_race_cancel(args):
    from ctt import race as racing
    try:
        race = racing.cancel(args.id, args.note)
    except ValueError as error:
        _ship_fail(error)
    _race_out(race, args.json)


def cmd_race_stats(args):
    import json
    from ctt import race as racing
    try:
        rows = racing.stats(args.days, min_samples=racing.settings(load_policy(args.policy))["min_samples"])
    except ValueError as error:
        _ship_fail(error)
    print(json.dumps(rows, ensure_ascii=False) if args.json else racing.stats_text(rows, args.days))


def _ship_plan(path):
    """The steps of a plan file ({"steps": [...]} or the bare list); None without a file."""
    import json
    if not path:
        return None
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data.get("steps") if isinstance(data, dict) else data


def _ship_approval(run_id, estimate_id, plan, limits):
    """0.34: the tool's own answer to "may this run skip the 1st approval?" — from the saved ticket and the plan."""
    from ctt import ship
    from ctt.estimate import ledger
    estimate_id = estimate_id or ship.load(run_id).get("estimate_id")
    record = ledger.load().get(estimate_id) if estimate_id else None
    if estimate_id and not record:
        raise ValueError(f"Không thấy phiếu {estimate_id}")
    return ship.auto_approval(limits, record["estimate"] if record else None, plan)


def cmd_ship_approval(args):
    import json
    from ctt import ship
    try:
        verdict = _ship_approval(args.id, args.estimate, _ship_plan(args.plan), _ship_limits(args))
    except (ValueError, OSError) as error:
        _ship_fail(error)
    print(json.dumps(verdict, ensure_ascii=False) if args.json else ship.approval_text(verdict))


def cmd_ship_stage(args):
    from ctt import ship
    try:
        plan = _ship_plan(args.plan)
        limits = _ship_limits(args)
        approval = None
        if args.auto_approved:
            verdict = _ship_approval(args.id, args.estimate, plan, limits)
            if not verdict["auto"]:
                raise ValueError("Lượt này không được tự duyệt: " + "; ".join(verdict["reasons"])
                                 + ". Hỏi người dùng, họ duyệt thì chạy lại lệnh không kèm --auto-approved.")
            approval = {"by": "auto", "reasons": verdict["reasons"]}
        elif args.stage == 3 and plan is not None:
            approval = {"by": "user"}
        run = ship.set_stage(args.id, args.stage, args.note, args.estimate, plan, limits, cwd=args.cwd,
                             approval=approval)
    except (ValueError, OSError) as error:
        _ship_fail(error)
    _ship_out(run, args.json)


def cmd_ship_step(args):
    from ctt import ship
    try:
        policy = load_policy(args.policy)
        escalation = ship.escalation_policy(policy)
        run = ship.set_step(args.id, args.name, args.status, args.note, args.attempt, args.file, args.tests,
                            escalation=escalation, workflow=ship.settings(policy))
    except ValueError as error:
        _ship_fail(error)
    _ship_out(run, args.json)
    step = next(s for s in run["plan"] if s["name"] == args.name)
    advice = step.get("escalate")
    if args.status == "failed" and step.get("race_next") and not args.json:
        entrants = step["race_next"]["entrants"]
        print(f"⚑ Bước {args.name} lỗi: chạy lại dạng race {' vs '.join(entrants)} — `race-start --ship {args.id} "
              f"--step \"{args.name}\"` sau `--status running` (tree bẩn thì chạy 1 agent như thường)")
    if args.status == "failed" and advice and not args.json:
        if advice.get("exhausted"):
            print(f"‼ Bước {args.name} lỗi {advice['failures']} lần và đã hết thang nâng model ([escalation] ladder): "
                  "dừng bước này, ghi thành việc mở")
        else:
            print(f"↑ Bước {args.name} lỗi {advice['failures']} lần: chạy lại với model {advice['model']}, "
                  f"effort {advice['effort']} (tham số model / effort khi gọi agent)")
    if args.status == "running" and not args.json:
        code = next(s["attempt"] for s in run["plan"] if s["name"] == args.name)
        print(f"Mã lần thử của bước {args.name}: {code} — báo xong / lỗi phải kèm --attempt {code}")


def cmd_ship_next(args):
    import json
    from ctt import ship
    try:
        nxt = ship.next_steps(ship.load(args.id))
    except ValueError as error:
        _ship_fail(error)
    if args.json:
        print(json.dumps(nxt, ensure_ascii=False))
        return
    print("Chạy được ngay: " + (", ".join(f"{s['name']} ({s.get('role') or '—'}, {s['mode']}"
                                          + (", race" if s.get("race") else "") + ")" for s in nxt["ready"]) or "—"))
    if nxt["running"]:
        print("Đang chạy: " + ", ".join(f"{s['name']} [{s['attempt'] or 'không mã'}]" for s in nxt["running"]))
    if nxt["waiting"]:
        print("Còn chờ: " + "; ".join(f"{s['name']} ← {', '.join(s['on'])}" for s in nxt["waiting"]))
    if nxt["gated"]:
        print("Chờ quyết định của người dùng: " + "; ".join(f"{s['name']} ({', '.join(s['gates'])})" for s in nxt["gated"]))
    for gate in nxt["decided"]:
        print("Đã quyết định: " + ship.gate_text(gate))
    if nxt["failed"]:
        print("Lỗi: " + ", ".join(f"{s['name']} ({s['attempts']} lần thử"
                                  + (f", chạy lại dạng race {' vs '.join(s['race'])}" if s.get("race") else "") + ")"
                                  for s in nxt["failed"]))
    if nxt["all_over"]:
        print("Mọi bước đã xong.")


def cmd_ship_review(args):
    import json
    from ctt import review, ship
    try:
        run = ship.load(args.id)
        config = review.settings(load_policy(args.policy))
        cwd = args.cwd or run.get("cwd") or str(Path.cwd())
        result = review.run_review(run, config, cwd, args.base)
        if result["status"] != "off":
            ship.set_external_review(args.id, result)
    except ValueError as error:
        _ship_fail(error)
    print(json.dumps(result, ensure_ascii=False) if args.json else review.text(result))


def cmd_ship_gate(args):
    import json
    from ctt import ship
    try:
        if args.resolve:
            if args.answer is None:
                raise ValueError("--resolve cần --answer")
            run, gate = ship.gate_resolve(args.id, args.resolve, args.answer)
        elif args.step:
            run, gate = ship.gate_create(args.id, args.step, args.question, args.option)
        else:
            run, gate = ship.load(args.id), None
    except ValueError as error:
        _ship_fail(error)
    if args.json:
        print(json.dumps({"gate": gate, "gates": run.get("gates", [])}, ensure_ascii=False))
        return
    if gate is None:
        print("\n".join(ship.gate_text(g) for g in run.get("gates", [])) or "Lượt không có cổng quyết định nào.")
    elif args.resolve:
        print(f"Đã quyết định: {ship.gate_text(gate)} — bước {gate['step']} chạy được lại")
    else:
        print(f"Chờ quyết định: {ship.gate_text(gate)}\nBước {gate['step']} dừng tới khi có "
              f"`ship-gate {args.id} --resolve {gate['id']} --answer …`; các bước khác chạy tiếp.")


def cmd_ship_resume(args):
    import json
    from ctt import ship
    if not args.id:
        runs = ship.unfinished()
        if args.json:
            print(json.dumps([ship.brief(run) for run in runs], ensure_ascii=False))
            return
        if not runs:
            print("Không có lượt nào đang dở.")
        for run in runs:
            print(f"{run['id']} · {run['title']} · bước {run['stage']} {ship.STAGES[run['stage']]} · {run.get('cwd') or '—'}")
        return
    try:
        run = ship.attach(args.id, _ship_session(args)) if not ship.load(args.id).get("finished_at") else ship.load(args.id)
    except ValueError as error:
        _ship_fail(error)
    if args.json:
        print(json.dumps({"run": run, "next": ship.next_steps(run)}, ensure_ascii=False))
        return
    print(ship.resume_text(run))


def cmd_ship_finish(args):
    from ctt import ship
    from ctt.estimate import ledger
    try:
        run = ship.load(args.id)
        check = None
        if run.get("estimate_id"):
            records = {k: v for k, v in ledger.load().items() if k == run["estimate_id"]}
            if records:
                data, prices = _load(args)
                check = next(iter(ledger.check(records, data, prices)), None)
        run = ship.finish(args.id, args.result, args.note, check)
    except ValueError as error:
        _ship_fail(error)
    _ship_out(run, args.json)


def cmd_ship_fix(args):
    from ctt import ship
    try:
        run = ship.add_fix_round(args.id, args.note, _ship_limits(args)["fix_rounds"])
    except ValueError as error:
        _ship_fail(error)
    _ship_out(run, args.json)


def cmd_ship_report(args):
    import json
    from ctt import ship_report
    data, prices = _load(args)
    report = ship_report.collect(args.days, args.projects_dir, prices, data, args.store_dir)
    path = ship_report.write(report, args.out)
    if args.json:
        print(json.dumps({"page": str(path), "totals": report["totals"], "advice": report["advice"]}, ensure_ascii=False))
        return
    print(ship_report.text(report))
    print(f"\nTrang báo cáo: {path}")


def _parse_time(text):
    when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return when if when.tzinfo else when.astimezone()


def cmd_limits(args):
    log = config.ctt_home() / "plan_snapshots.jsonl"
    taken = []
    if args.five_hour is not None or args.week is not None:
        data, prices = _load(args)
        for window, percent, resets in (("5h", args.five_hour, args.five_hour_reset), ("week", args.week, args.week_reset)):
            if percent is None:
                continue
            if not resets:
                sys.exit(f"Thiếu --{'five-hour' if window == '5h' else 'week'}-reset (thời điểm reset, ISO)")
            taken.append(limits.snapshot(data, prices, window, percent, _parse_time(resets)))
        limits.append(log, taken)
        for item in taken:
            print(f"Ghi mốc {item.window}: {item.percent_used}% ↔ ${item.api_equivalent_usd:.2f} API quy đổi "
                  f"({item.tokens / 1e6:.1f}M token) → ${item.usd_per_percent:.2f} / 1%")
    print("\n".join(limits.summary(limits.load(log))))
    print("Lưu ý: dùng claude.ai hay máy khác cũng tính vào hạn mức → $/1% ở đây là cận dưới.")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="ctt", description=f"claude-token-tools {__version__}")
    parser.add_argument("--version", action="version", version=f"ctt {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    for name, handler, help_text in (("report", cmd_report, "token theo ngày / project / phiên"),
                                     ("calibrate", cmd_calibrate, "P50/P90 token và chi phí theo loại task")):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("--days", type=int, default=30)
        command.add_argument("--projects-dir", default=str(config.projects_dir()))
        command.add_argument("--prices", help="file prices.toml riêng (mặc định: defaults + ~/.claude/claude-token-tools)")
        command.add_argument("--out", default=str(config.reports_dir()))
        command.set_defaults(handler=handler)

    command = sub.add_parser("cache-breaks", help="lượt ghi lại cache: do nghỉ quá hạn và KHÔNG do nghỉ (đổi model, "
                                                 "compact, đổi tool / MCP) — số lượt, token, $ trả thêm")
    command.add_argument("--days", type=int, default=14)
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.add_argument("--prices")
    command.add_argument("--policy")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_cache_breaks)

    command = sub.add_parser("sync", help="áp policy model vào agent và settings.json")
    command.add_argument("--apply", action="store_true")
    command.add_argument("--policy", help="file policy.toml riêng (mặc định: defaults + ~/.claude/claude-token-tools)")
    command.add_argument("--root", action="append", default=[], help="thêm thư mục chứa project (lặp được)")
    command.add_argument("--user-settings", default=None)
    command.add_argument("--user-agents", default=None)
    command.add_argument("--agents-only", action="store_true", help="chỉ ghi model vào agent, không đổi model phiên chính")
    command.set_defaults(handler=cmd_sync)

    command = sub.add_parser("estimate", help="phiếu ước lượng từ hồ sơ task (JSON)")
    command.add_argument("--profile", required=True, help="file JSON hồ sơ task")
    command.add_argument("--session", default="auto", help="auto (phiên mới nhất của thư mục --cwd) | none | <session id>")
    command.add_argument("--cwd", default=str(Path.cwd()), help="thư mục project để tìm phiên hiện tại")
    command.add_argument("--week-used", type=float, help="%% hạn mức tuần đã dùng (để vẽ thanh hạn mức)")
    command.add_argument("--no-save", action="store_true", help="không ghi vào sổ phiếu")
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.add_argument("--prices")
    command.set_defaults(handler=cmd_estimate)

    command = sub.add_parser("estimate-approve", help="duyệt ngân sách của phiếu → hook bắt đầu theo dõi")
    command.add_argument("id")
    command.set_defaults(handler=cmd_estimate_approve)

    command = sub.add_parser("estimate-check", help="so phiếu với chi phí thực tế của phiên")
    command.add_argument("--id")
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.add_argument("--prices")
    command.set_defaults(handler=cmd_estimate_check)

    command = sub.add_parser("estimate-backtest", help="chạy ngược bộ ước lượng trên các phiên cũ (bỏ chính phiên đó ra)")
    command.add_argument("--days", type=int, default=60)
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.add_argument("--prices")
    command.set_defaults(handler=cmd_estimate_backtest)

    command = sub.add_parser("agent-usage", help="token và $ từng agent của một phiên (JSON, đọc tăng dần) — cho khung")
    command.add_argument("--session", required=True)
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.add_argument("--prices")
    command.set_defaults(handler=cmd_agent_usage)

    command = sub.add_parser("agents", help="agent gọi được trong một project, theo mức project / người dùng / plugin")
    command.add_argument("--cwd", default=str(Path.cwd()))
    command.add_argument("--json", action="store_true")
    command.add_argument("--policy")
    command.set_defaults(handler=cmd_agents)

    command = sub.add_parser("mcp", help="MCP server của một phiên (nguồn, trạng thái, số lần gọi, lỗi, token kết quả) — cho khung")
    command.add_argument("--session", help="phiên để thống kê lần gọi (bỏ trống: chỉ liệt kê server)")
    command.add_argument("--cwd", default=str(Path.cwd()))
    command.add_argument("--json", action="store_true")
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.set_defaults(handler=cmd_mcp)

    command = sub.add_parser("delegation",help="giao việc cho agent có lời không, và ngưỡng hòa vốn theo context")
    command.add_argument("--days", type=int, default=30)
    command.add_argument("--main-model", help="model phiên chính cho bảng hòa vốn, vd claude-fable-5-2")
    command.add_argument("--json", action="store_true", help="ngưỡng cho khung (đo được hoặc mặc định của policy)")
    command.add_argument("--session", help="với --json: lấy model phiên chính từ phiên này")
    command.add_argument("--policy", help="file policy.toml riêng (lấy [delegation])")
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.add_argument("--prices")
    command.set_defaults(handler=cmd_delegation)

    command = sub.add_parser("agent-log", help="log gọn của một agent (việc giao, lần gọi tool, kết quả) — cho khung")
    command.add_argument("--session", required=True)
    command.add_argument("--agent", required=True, help="id agent, hoặc main cho phiên chính")
    command.add_argument("--last", type=int, default=30)
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.set_defaults(handler=cmd_agent_log)

    command = sub.add_parser("permissions", help="hồ sơ quyền theo vai của agent (gộp mặc định + bản riêng) — cho khung")
    command.add_argument("--json", action="store_true", help="JSON cho mod thay vì bảng")
    command.add_argument("--permissions", help="file permissions.toml riêng")
    command.add_argument("--policy", help="file policy.toml riêng (lấy [agent_role])")
    command.set_defaults(handler=cmd_permissions)

    command = sub.add_parser("permissions-set", help="sửa quyền một vai trong bản riêng của máy (cho khung) → JSON")
    command.add_argument("--role", required=True)
    command.add_argument("--outside", choices=("deny", "ask"))
    command.add_argument("--mcp", choices=("allow", "ask", "deny"), help="tool MCP không phải chỉ đọc")
    command.add_argument("--enabled", choices=("true", "false"))
    command.add_argument("--add", nargs=2, metavar=("DANH_SÁCH", "GIÁ_TRỊ"), help="write | ask_write | bash | mcp_allow")
    command.add_argument("--remove", nargs=2, metavar=("DANH_SÁCH", "GIÁ_TRỊ"))
    command.add_argument("--reset", action="store_true", help="bỏ phần ghi đè của vai, về mặc định")
    command.set_defaults(handler=cmd_permissions_set)

    command = sub.add_parser("handoff-facts", help="trạng thái git + mẫu bản bàn giao (JSON) — cho /token-tools:handoff")
    command.add_argument("--cwd", default=str(Path.cwd()))
    command.set_defaults(handler=cmd_handoff_facts)

    command = sub.add_parser("handoff-save", help="kiểm tra (≤ 2k token, đủ mục) và lưu bản bàn giao")
    command.add_argument("--topic", required=True, help="chủ đề, thành tên file <ngày>-<chủ-đề>.md")
    command.add_argument("--file", required=True, help="file nháp bản bàn giao, hoặc - để đọc stdin")
    command.set_defaults(handler=cmd_handoff_save)

    command = sub.add_parser("devtest", help="viết file .xlsx bàn giao cho QC (Dev test + Smoke test) từ spec JSON — cho /token-tools:devtest")
    command.add_argument("--spec", required=True, help="file JSON spec, hoặc - để đọc stdin")
    command.add_argument("--out", help="thư mục lưu (mặc định [devtest] out_dir, rồi <repo>/docs/devtest)")
    command.add_argument("--tester", help="người thực hiện nếu spec không ghi (mặc định [devtest] tester, rồi git user.name)")
    command.add_argument("--cwd", default=str(Path.cwd()), help="thư mục làm việc, để tìm repo git")
    command.set_defaults(handler=cmd_devtest)

    command = sub.add_parser("testcase-build", help="viết file test case .xlsx (Test Report + module + Evidence) từ spec JSON — cho /token-tools:testcase")
    command.add_argument("--spec", required=True, help="file JSON spec, hoặc - để đọc stdin")
    command.add_argument("--out", help="thư mục lưu (mặc định [testcase] out_dir, rồi <thư mục hiện tại>/docs/testcase)")
    command.add_argument("--cwd", default=str(Path.cwd()))
    command.add_argument("--profile", help="profile trong [testcase.profiles] (vd web-app, agent-app); mặc định trường profile của spec")
    command.add_argument("--resolve-env", action="store_true",
                         help="thay ${env:TÊN} trong spec bằng giá trị biến môi trường khi ghi file (file sẽ chứa mật khẩu thật)")
    command.set_defaults(handler=cmd_testcase_build)

    command = sub.add_parser("testcase-env", help="mẫu, nền tảng, QA, môi trường / tài khoản test của một profile ([testcase.profiles.<tên>])")
    command.add_argument("--profile", help="tên profile (vd web-app, agent-app); bỏ trống = cấu hình chung, kèm danh sách profile")
    command.set_defaults(handler=cmd_testcase_env)

    command = sub.add_parser("testcase-read", help="đọc file test case có sẵn → spec JSON để sửa theo review")
    command.add_argument("--file", required=True)
    command.add_argument("--out", required=True, help="file JSON spec")
    command.set_defaults(handler=cmd_testcase_read)

    command = sub.add_parser("autotest-parse", help="đọc file test case (.xlsx / .csv / .md) → JSON chung — cho /token-tools:autotest")
    command.add_argument("--file", required=True, help="file test case")
    command.add_argument("--sheet", action="append", help="chỉ đọc sheet này (lặp được)")
    command.add_argument("--out", help="ghi JSON ra file này")
    command.add_argument("--json", action="store_true", help="in JSON thay vì bản tóm tắt")
    command.set_defaults(handler=cmd_autotest_parse)

    command = sub.add_parser("autotest-preflight", help="kiểm tra repo / máy / thông tin còn thiếu trước khi sinh script")
    command.add_argument("--cases", required=True, help="JSON từ autotest-parse")
    command.add_argument("--repo", help="repo automation (mặc định [autotest] repo, rồi thư mục hiện tại)")
    command.add_argument("--app", action="append", help="file build app (.apk / .ipa / .app) nếu nằm ngoài repo")
    command.add_argument("--out", help="ghi JSON ra file này")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_autotest_preflight)

    command = sub.add_parser("autotest-collect", help="đọc báo cáo JUnit XML → kết quả theo mã case")
    command.add_argument("--cases", required=True, help="JSON từ autotest-parse")
    command.add_argument("--report", action="append", required=True, help="file JUnit XML (lặp được)")
    command.add_argument("--platform", required=True, choices=["android", "ios", "web", "api"])
    command.add_argument("--browser", help="trình duyệt đã chạy (chrome, firefox…): chỉ ghi vào cột kết quả của trình duyệt đó")
    command.add_argument("--out", required=True, help="file JSON kết quả")
    command.set_defaults(handler=cmd_autotest_collect)

    command = sub.add_parser("autotest-postman-draft", help="case API trong file test case → bản nháp danh sách request (JSON) để rà")
    command.add_argument("--cases", required=True, help="JSON từ autotest-parse")
    command.add_argument("--sheet", action="append", help="chỉ lấy sheet này (lặp được)")
    command.add_argument("--out", required=True, help="file JSON bản nháp request")
    command.set_defaults(handler=cmd_autotest_postman_draft)

    command = sub.add_parser("autotest-postman-build", help="danh sách request đã rà → Postman collection chạy bằng Postman CLI")
    command.add_argument("--requests", required=True, help="file JSON request (từ autotest-postman-draft, đã rà)")
    command.add_argument("--out", required=True, help="thư mục ghi <tên>.postman_collection.json (ghi đè bản cũ cùng tên)")
    command.set_defaults(handler=cmd_autotest_postman_build)

    command = sub.add_parser("autotest-result", help="ghi kết quả vào bản sao file .xlsx test case (không sửa file gốc)")
    command.add_argument("--file", required=True, help="file .xlsx test case gốc")
    command.add_argument("--results", action="append", required=True, help="JSON từ autotest-collect (lặp được)")
    command.add_argument("--round", type=int, default=1, help="vòng test (mặc định 1)")
    command.add_argument("--tester", help="người thực hiện (mặc định [autotest] tester, rồi git user.name)")
    command.add_argument("--out", help="thư mục lưu bản sao (mặc định [autotest] out_dir, rồi cạnh file gốc)")
    command.add_argument("--force", action="store_true", help="ghi đè cả ô kết quả đã có dữ liệu (mặc định giữ nguyên)")
    command.set_defaults(handler=cmd_autotest_result)

    command = sub.add_parser("ship-start", help="mở một lượt /token-tools:ship (JSON: lượt, [workflow], các bước)")
    command.add_argument("--title", required=True)
    command.add_argument("--cwd", default=str(Path.cwd()))
    command.add_argument("--session", default="auto", help="auto (phiên mới nhất của --cwd) | none | <session id>")
    command.add_argument("--policy")
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.set_defaults(handler=cmd_ship_start)

    command = sub.add_parser("ship-stage", help="chuyển lượt sang bước 0..6; --plan ghi bảng chia việc đã duyệt")
    command.add_argument("id")
    command.add_argument("--stage", type=int, required=True)
    command.add_argument("--note")
    command.add_argument("--estimate", help="mã phiếu ước lượng của lượt")
    command.add_argument("--cwd", help="thư mục làm việc của lượt khi khác thư mục phiên (tính là project cho quyền theo vai)")
    command.add_argument("--plan", help='file JSON {"steps": [{name, role, mode: main|subagent|session, files, done, tokens}]}')
    command.add_argument("--auto-approved", action="store_true",
                         help="lần duyệt 1 là tự duyệt ([workflow] auto_approve_usd): lệnh kiểm lại và từ chối nếu "
                              "lượt có loại rủi ro phải hỏi, mức rủi ro Cao, mở phiên con hoặc phiếu vượt ngưỡng")
    command.add_argument("--policy")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_ship_stage)

    command = sub.add_parser("ship-approval", help="lượt này có được tự duyệt lần 1 không, và vì sao (0.34)")
    command.add_argument("id")
    command.add_argument("--estimate", help="mã phiếu ước lượng (mặc định: phiếu đã gắn với lượt)")
    command.add_argument("--plan", help="file JSON bảng chia việc (để xét bước mở phiên con)")
    command.add_argument("--policy")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_ship_approval)

    command = sub.add_parser("ship-step", help="trạng thái một bước của kế hoạch")
    command.add_argument("id")
    command.add_argument("--name", required=True)
    command.add_argument("--status", required=True, choices=("pending", "running", "done", "failed", "skipped"))
    command.add_argument("--note")
    command.add_argument("--attempt", help="mã lần thử nhận được lúc --status running; bắt buộc khi báo done / failed")
    command.add_argument("--file", action="append", help="file bước này đã đổi (lặp được) — ghi cùng done / failed")
    command.add_argument("--tests", help="kết quả test của bước, một dòng (vd '12 pass, 0 fail')")
    command.add_argument("--policy")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_ship_step)

    command = sub.add_parser("ship-next", help="bước nào chạy được ngay, đang chạy, còn chờ bước nào, lỗi")
    command.add_argument("id")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_ship_next)

    command = sub.add_parser("ship-gate", help="cổng quyết định: hỏi người dùng cho một bước, các bước khác chạy tiếp; "
                                               "không tham số: liệt kê")
    command.add_argument("id")
    command.add_argument("--step", help="mở cổng cho bước này (kèm --question)")
    command.add_argument("--question")
    command.add_argument("--option", action="append", help="một lựa chọn (lặp được, ít nhất 2); bỏ trống = trả lời tự do")
    command.add_argument("--resolve", metavar="MÃ_CỔNG", help="ghi quyết định cho cổng này (kèm --answer)")
    command.add_argument("--answer")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_ship_gate)

    command = sub.add_parser("ship-review", help="review diff của lượt bằng agent CLI của nhà cung cấp khác "
                                                 "([review] của policy; mặc định tắt)")
    command.add_argument("id")
    command.add_argument("--base", default="HEAD", help="so thư mục làm việc với ref này (mặc định HEAD: thay đổi chưa commit)")
    command.add_argument("--cwd", help="repo cần review (mặc định: thư mục làm việc của lượt)")
    command.add_argument("--policy")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_ship_review)

    command = sub.add_parser("ship-resume", help="chạy tiếp một lượt dở ở phiên này; không có id: liệt kê các lượt dở")
    command.add_argument("id", nargs="?")
    command.add_argument("--cwd", default=str(Path.cwd()))
    command.add_argument("--session", default="auto", help="auto (phiên đang chạy lệnh) | none | <session id>")
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_ship_resume)

    command = sub.add_parser("ship-finish", help="kết thúc lượt: so phiếu với thực tế, ghi kết quả")
    command.add_argument("id")
    command.add_argument("--result", required=True, choices=("ok", "partial", "failed"))
    command.add_argument("--note")
    command.add_argument("--json", action="store_true")
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.add_argument("--prices")
    command.set_defaults(handler=cmd_ship_finish)

    command = sub.add_parser("ship-fix", help="ghi một vòng kiểm chứng → sửa (bước 4); từ chối khi hết [workflow] fix_rounds")
    command.add_argument("id")
    command.add_argument("--note", help="một dòng: sửa lỗi gì")
    command.add_argument("--policy")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_ship_fix)

    command = sub.add_parser("ship-report", help="báo cáo các lượt /token-tools:ship (bảng + trang HTML)")
    command.add_argument("--days", type=int, default=14)
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.add_argument("--prices")
    command.add_argument("--store-dir", help="thư mục kho chung của plugin (mặc định ~/.claude/plugins/store)")
    command.add_argument("--out", help="thư mục ghi trang (mặc định <ctt home>/reports)")
    command.add_argument("--json", action="store_true", help="JSON cho khung: đường dẫn trang, số tổng, gợi ý")
    command.set_defaults(handler=cmd_ship_report)

    command = sub.add_parser("race-start", help="mở một cuộc đua /token-tools:race (JSON: cuộc đua, lời giao việc)")
    command.add_argument("--title", required=True)
    command.add_argument("--task", required=True, help="yêu cầu giao cho mọi đối thủ")
    command.add_argument("--cwd", default=str(Path.cwd()))
    command.add_argument("--entrants", help='vd "sonnet:medium,opus:high" (mặc định: [race] entrants; với --ship: '
                         'cặp ship-step gợi ý sau lỗi, nếu có)')
    command.add_argument("--ship", help="0.27: mã lượt /token-tools:ship mà cuộc đua là một bước của nó")
    command.add_argument("--step", help="tên bước (đang chạy) của lượt ship được đua")
    command.add_argument("--session", default="auto", help="auto (phiên mới nhất của --cwd) | none | <session id>")
    command.add_argument("--policy")
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.set_defaults(handler=cmd_race_start)

    command = sub.add_parser("race-entry", help="ghi agent / worktree / nhánh / trạng thái của một đối thủ")
    command.add_argument("id")
    command.add_argument("--name", required=True, choices=("A", "B", "C"))
    command.add_argument("--agent-id")
    command.add_argument("--worktree")
    command.add_argument("--branch")
    command.add_argument("--status", choices=("pending", "running", "done", "failed"))
    command.add_argument("--note")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_race_entry)

    command = sub.add_parser("race-score", help="ghi kết quả test và điểm review của một đối thủ")
    command.add_argument("id")
    command.add_argument("--name", required=True, choices=("A", "B", "C"))
    command.add_argument("--tests-pass", type=int)
    command.add_argument("--tests-fail", type=int)
    command.add_argument("--review", type=float, help="điểm 0-10 của reviewer mù")
    command.add_argument("--notes")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_race_score)

    command = sub.add_parser("race-report", help="bảng so sánh: token, $ (từ transcript agent), diff, điểm, đề xuất")
    command.add_argument("id")
    command.add_argument("--json", action="store_true")
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.add_argument("--prices")
    command.add_argument("--policy")
    command.set_defaults(handler=cmd_race_report)

    command = sub.add_parser("race-pick", help="người dùng chọn bản thắng; ghi sổ picks.jsonl")
    command.add_argument("id")
    command.add_argument("--winner", required=True, choices=("A", "B", "C"))
    command.add_argument("--note")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_race_pick)

    command = sub.add_parser("race-apply", help="áp thay đổi của bản thắng vào thư mục làm việc (git apply, không commit)")
    command.add_argument("id")
    command.add_argument("--to", help="thư mục đích (mặc định: thư mục của cuộc đua)")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_race_apply)

    command = sub.add_parser("race-cancel", help="huỷ cuộc đua")
    command.add_argument("id")
    command.add_argument("--note")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_race_cancel)

    command = sub.add_parser("race-stats", help="theo model:effort: số cuộc, thắng, tỉ lệ kèm khoảng tin cậy, model id, "
                                               "trung vị $ và điểm; dưới [race] min_samples thì ghi chưa đủ mẫu")
    command.add_argument("--days", type=int, default=90)
    command.add_argument("--policy")
    command.add_argument("--json", action="store_true")
    command.set_defaults(handler=cmd_race_stats)

    command = sub.add_parser("init", help="khai các thư mục chứa project vào policy riêng của máy")
    command.add_argument("--root", action="append", required=True, help="thư mục chứa project (lặp được)")
    command.set_defaults(handler=cmd_init)

    command = sub.add_parser("limits", help="quy đổi chi phí sang %% hạn mức gói (5 giờ / tuần)")
    command.add_argument("--five-hour", type=float, help="%% đã dùng của hạn mức 5 giờ (app hiển thị)")
    command.add_argument("--five-hour-reset", help="thời điểm hạn mức 5 giờ reset, ISO (vd 2026-11-11T11:20:00Z)")
    command.add_argument("--week", type=float, help="%% đã dùng của hạn mức tuần (all models)")
    command.add_argument("--week-reset", help="thời điểm hạn mức tuần reset, ISO")
    command.add_argument("--projects-dir", default=str(config.projects_dir()))
    command.add_argument("--prices")
    command.set_defaults(handler=cmd_limits)

    args = parser.parse_args(argv)
    args.handler(args)
    return 0
