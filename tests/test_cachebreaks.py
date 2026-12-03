import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from ctt import cachebreaks
from ctt.cli import main
from ctt.pricing import PriceTable
from ctt.transcripts import Request
from tests.fixtures import PRICES, assistant, usage, write_jsonl

START = datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc)
TABLE = PriceTable(PRICES)


def request(minute, model="claude-opus-5-5", read=0, write_1h=0, write_5m=0, session="m", sub=False):
    return Request(session, sub, START + timedelta(minutes=minute), model, 0, 100, read, write_5m, write_1h)


class CacheBreaksTest(unittest.TestCase):
    def scan(self, *requests):
        return SimpleNamespace(requests=list(requests), sessions={"m": SimpleNamespace(project="demo")})

    def test_a_rewrite_is_sorted_by_what_the_transcript_can_tell(self):
        scan = self.scan(
            request(0, write_1h=100_000),                                   # the first write of a session: not a rewrite
            request(5, read=100_000, write_1h=2_000),                       # warm, read back
            request(10, "claude-sonnet-5-5", write_1h=110_000),             # model changed 5 minutes later
            request(12, "claude-sonnet-5-5", read=110_000, write_1h=1_000),
            request(120, "claude-sonnet-5-5", write_1h=115_000),            # 108 minutes idle: the cache timed out
            request(125, "claude-sonnet-5-5", write_1h=40_000),             # context came back much smaller
            request(127, "claude-sonnet-5-5", write_1h=45_000),             # same model, same size, warm: unknown
            request(128, "claude-sonnet-5-5", write_1h=10_000),             # under min_tokens
            request(11, write_1h=500_000, sub=True),                        # subagents are left out
        )
        rows = cachebreaks.find(scan, TABLE)
        self.assertEqual([(row["cause"], row["tokens"]) for row in rows],
                         [("model", 110_000), ("idle", 115_000), ("compact", 40_000), ("unknown", 45_000)])
        self.assertEqual((rows[0]["before"], rows[0]["model"], rows[0]["project"]),
                         ("claude-opus-5-5", "claude-sonnet-5-5", "demo"))
        self.assertAlmostEqual(rows[0]["usd"], 110_000 * (4 - 0.1) / 1e6)  # over reading the same tokens from the cache
        t = cachebreaks.totals(rows)
        self.assertEqual((t["idle"]["turns"], t["warm"]["turns"], t["warm"]["tokens"]), (1, 3, 195_000))
        text = cachebreaks.text(rows, 14)
        for piece in ("do nghỉ quá hạn cache: 1 lượt · 115k token", "KHÔNG do nghỉ: 3 lượt · 195k token",
                      "đổi model giữa phiên: 1 lượt", "sau /compact hoặc /clear: 1 lượt", "không rõ — đổi tool / MCP / plugin",
                      "claude-opus-5-5 → claude-sonnet-5-5 · cách lượt trước 5 phút", "/token-tools:handoff"):
            self.assertIn(piece, text)
        brief = cachebreaks.text(rows, 14, brief=True)
        self.assertEqual(len(brief.splitlines()), 4)
        self.assertIn("`ctt cache-breaks`", brief)
        self.assertEqual(cachebreaks.as_json(rows)["turns"][0]["at"], "2026-11-20T10:10:00+00:00")

    def test_since_thresholds_and_the_short_cache(self):
        scan = self.scan(request(0, write_5m=50_000), request(6, write_5m=50_000))  # no 1-hour entries: 5-minute cache
        self.assertEqual([row["cause"] for row in cachebreaks.find(scan, TABLE)], ["idle"])
        warm = self.scan(request(0, write_1h=50_000), request(6, read=30_000, write_1h=25_000))
        self.assertEqual(cachebreaks.find(warm, TABLE), [])  # 25k of 55k: under half the context
        self.assertEqual(len(cachebreaks.find(warm, TABLE, opts={"share": 0.4})), 1)
        self.assertEqual(cachebreaks.find(warm, TABLE, since=date(2026, 11, 21), opts={"share": 0.4}), [])
        self.assertIn("không có lượt nào", cachebreaks.text([], 7))
        self.assertEqual(cachebreaks.settings({}), cachebreaks.DEFAULTS)
        for bad in ({"min_tokens": -1}, {"share": 0}, {"share": 1.5}, {"min_tokens": True}):
            with self.assertRaises(ValueError, msg=bad):
                cachebreaks.settings({"cache_breaks": bad})

    def test_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            write_jsonl(Path(temp, "projects", "C--work-demo", "s1.jsonl"), [
                assistant("s1", "m1", "r1", "2026-11-20T10:00:00Z", usage=usage(write=90_000, write_1h=90_000)),
                assistant("s1", "m2", "r2", "2026-11-20T10:03:00Z", model="claude-sonnet-5-5",
                          usage=usage(write=95_000, write_1h=95_000)),
            ])
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"CTT_HOME": str(Path(temp, "home"))}), contextlib.redirect_stdout(out):
                main(["cache-breaks", "--days", "36500", "--projects-dir", str(Path(temp, "projects")), "--json"])
            data = json.loads(out.getvalue())
            self.assertEqual((data["totals"]["model"]["turns"], data["turns"][0]["cause"]), (1, "model"))


if __name__ == "__main__":
    unittest.main()
