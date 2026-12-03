"""`ctt cache-breaks`: turns that wrote the context to the prompt cache again.

A long pause does that (the cache times out — the hook already warns about it). This report is about the other
turns: the cache was still warm, and most of the context was written anew anyway. What the transcript can tell:
the model changed in the middle of the session (the cache is per model), the context came back much smaller
(/compact, /clear — a rewrite that pays for itself), or neither — then the prefix changed some other way: tools
or MCP servers connected or dropped, a plugin reloaded, the system prompt edited.

Main-thread requests only: a session's subagents share one session id in the scan, so their turns cannot be put in
order per agent.
"""
from datetime import timedelta

DEFAULTS = {"min_tokens": 20_000, "share": 0.5}
MAIN_TTL = timedelta(minutes=60)   # a session that writes 1-hour cache entries
SHORT_TTL = timedelta(minutes=5)
SHRINK = 0.6                        # context under this share of the turn before: it was compacted or cleared
CAUSES = ("idle", "model", "compact", "unknown")
CAUSE_TEXT = {"idle": "nghỉ quá hạn cache", "model": "đổi model giữa phiên", "compact": "sau /compact hoặc /clear",
              "unknown": "không rõ — đổi tool / MCP / plugin, hoặc system prompt đổi"}


def settings(policy):
    """[cache_breaks] of policy.toml over the defaults; ValueError on a value that cannot be used."""
    raw = policy.get("cache_breaks", {})
    tokens = raw.get("min_tokens", DEFAULTS["min_tokens"])
    share = raw.get("share", DEFAULTS["share"])
    if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0:
        raise ValueError(f"[cache_breaks] min_tokens = {tokens!r}: cần số nguyên ≥ 0")
    if isinstance(share, bool) or not isinstance(share, (int, float)) or not 0 < share <= 1:
        raise ValueError(f"[cache_breaks] share = {share!r}: cần số trong (0, 1]")
    return {"min_tokens": tokens, "share": float(share)}


def _extra_usd(request, prices):
    """What the turn paid over reading the same tokens from the cache."""
    price = prices.lookup(request.model)[0].at(request.context)
    return (request.cache_write_1h * (price.cache_write_1h - price.cache_read)
            + request.cache_write_5m * (price.cache_write_5m - price.cache_read)) / 1e6


def find(scan, prices, since=None, opts=None):
    """Every rewrite of the main thread on or after `since` (a date), oldest first:
    {session, project, at, model, before, tokens, context, gap_minutes, cause, usd}."""
    opts = {**DEFAULTS, **(opts or {})}
    threads = {}
    for request in scan.requests:
        if not request.is_subagent:
            threads.setdefault(request.session_id, []).append(request)
    found = []
    for session_id, requests in threads.items():
        requests.sort(key=lambda r: r.timestamp)
        ttl = MAIN_TTL if any(r.cache_write_1h for r in requests) else SHORT_TTL
        meta = scan.sessions.get(session_id)
        for before, request in zip(requests, requests[1:]):
            if since and request.timestamp.date() < since:
                continue
            if request.cache_write < max(opts["min_tokens"], 1) or request.cache_write < opts["share"] * request.context:
                continue
            gap = request.timestamp - before.timestamp
            cause = ("idle" if gap >= ttl else "model" if request.model != before.model
                     else "compact" if request.context < SHRINK * before.context else "unknown")
            found.append({"session": session_id, "project": getattr(meta, "project", "") or "", "at": request.timestamp,
                          "model": request.model, "before": before.model, "tokens": request.cache_write,
                          "context": request.context, "gap_minutes": gap.total_seconds() / 60, "cause": cause,
                          "usd": _extra_usd(request, prices)})
    return sorted(found, key=lambda row: row["at"])


def totals(rows):
    out = {cause: {"turns": 0, "tokens": 0, "usd": 0.0} for cause in CAUSES}
    for row in rows:
        item = out[row["cause"]]
        item["turns"] += 1
        item["tokens"] += row["tokens"]
        item["usd"] += row["usd"]
    warm = [cause for cause in CAUSES if cause != "idle"]
    out["warm"] = {key: sum(out[cause][key] for cause in warm) for key in ("turns", "tokens", "usd")}
    return out


def _tok(value):
    return f"{value / 1e6:.1f}M" if value >= 1e6 else f"{value / 1e3:.0f}k"


def _line(label, item):
    return f"{label}: {item['turns']} lượt · {_tok(item['tokens'])} token · ≈ ${item['usd']:.2f} trả thêm so với đọc cache"


def text(rows, days, opts=None, brief=False, top=5):
    """The report in plain lines; `brief` is the two lines `ctt report` ends with."""
    opts = {**DEFAULTS, **(opts or {})}
    t = totals(rows)
    if not rows:
        return f"Ghi lại cache {days} ngày qua: không có lượt nào (phiên chính)."
    lines = [f"Ghi lại cache {days} ngày qua (phiên chính; lượt ghi ≥ {opts['share']:.0%} context và ≥ "
             f"{_tok(opts['min_tokens'])} token; giá API quy đổi):",
             "  " + _line("do nghỉ quá hạn cache", t["idle"]),
             "  " + _line("KHÔNG do nghỉ", t["warm"])]
    if brief:
        if t["warm"]["turns"]:
            lines.append("  → chi tiết: `ctt cache-breaks`")
        return "\n".join(lines)
    for cause in ("model", "compact", "unknown"):
        if t[cause]["turns"]:
            lines.append("    " + _line(CAUSE_TEXT[cause], t[cause]))
    warm = sorted((row for row in rows if row["cause"] != "idle"), key=lambda row: -row["usd"])[:top]
    if warm:
        lines.append("  Lượt đắt nhất không do nghỉ:")
    for row in warm:
        what = f"{row['before']} → {row['model']}" if row["cause"] == "model" else CAUSE_TEXT[row["cause"]]
        lines.append(f"    {row['at']:%d/%m %H:%M} {(row['project'] or row['session'][:8])[:28]} · {_tok(row['tokens'])} token "
                     f"(${row['usd']:.2f}) · {what} · cách lượt trước {row['gap_minutes']:.0f} phút")
    if t["model"]["turns"]:
        lines.append("  • Đổi model giữa phiên ghi lại toàn bộ context: đổi ở đầu phiên, hoặc mở phiên mới kèm bản bàn giao "
                     "(/token-tools:handoff). Muốn được hỏi trước khi trả: [hooks] rewrite_confirm_usd.")
    if t["unknown"]["turns"]:
        lines.append("  • Lượt không rõ nguyên nhân: tránh nối / ngắt MCP server, /reload-plugins hay sửa CLAUDE.md giữa phiên dài.")
    return "\n".join(lines)


def as_json(rows):
    return {"totals": totals(rows),
            "turns": [{**row, "at": row["at"].isoformat(), "gap_minutes": round(row["gap_minutes"], 1),
                       "usd": round(row["usd"], 4)} for row in rows]}
