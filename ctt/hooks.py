"""Claude Code hooks: warn (never block) when a session gets expensive.

- UserPromptSubmit: context of the session has grown past a threshold (each tool call re-reads all of it),
  the session sat idle longer than the 1-hour prompt cache, or the model was changed since the last turn (the
  cache is per model) — either way this turn writes the whole context to the cache again.
- PostToolUse: a tool returned a large output that every later turn will re-read.

Output follows the hook contract: {"systemMessage": ...} is shown to the user;
hookSpecificOutput.additionalContext is added for Claude. Any error → print {} and exit 0.
Nothing is blocked unless [hooks] rewrite_confirm_usd is set: then a turn about to rewrite at least that much is
held back once ({"decision": "block"}), and the same prompt sent again goes through.
Switch off: env CTT_HOOKS=off, or [hooks] enabled = false in policy.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from ctt import config

DEFAULTS = {
    "enabled": True,
    "context_warn_tokens": 200_000,
    "context_warn_step_tokens": 100_000,
    "idle_warn_minutes": 60,
    "rewrite_warn_min_tokens": 20_000,
    "rewrite_confirm_usd": 0,
    "tool_output_warn_tokens": 8_000,
    "chars_per_token": 3.0,
}
TAIL_BYTES = 512 * 1024
# What `/model` leaves in the transcript (typed, or picked in the app): the command with its argument, then its answer.
MODEL_COMMAND = "<command-name>/model</command-name>"
MODEL_ARGS = re.compile(r"<command-args>\s*([^<]*?)\s*</command-args>")
MODEL_SET = re.compile(r"<local-command-stdout>\s*Set model to\s+`?([^`<]+?)`?\s*</local-command-stdout>")
FAMILIES = ("opus", "sonnet", "haiku", "fable", "mythos")


def settings():
    try:
        data = config.load_layered("policy.toml").get("hooks", {})
    except (OSError, ValueError):
        data = {}
    return {**DEFAULTS, **data}


def _model_named(entry):
    """What a `/model` entry of the person names: the answer ("Set model to …") before the argument; None if neither."""
    message = entry.get("message") if isinstance(entry.get("message"), dict) else {}
    content = message.get("content")
    texts = [content] if isinstance(content, str) else [
        block.get("text") for block in content or [] if isinstance(block, dict) and block.get("type") == "text"]
    named = None
    for text in texts:
        text = (text or "").lstrip()
        answered = MODEL_SET.match(text)
        if answered:
            return answered.group(1).strip()
        if text.startswith(MODEL_COMMAND):
            asked = MODEL_ARGS.search(text)
            named = (asked.group(1).strip() if asked else "") or named
    return named


def last_main_turn(transcript_path):
    """(context_tokens, model, timestamp, named) from the file tail: the latest main-thread assistant request, and the
    model the person's latest `/model` after it names (None when there was none)."""
    from ctt.config import long_path
    path = long_path(transcript_path)
    with path.open("rb") as handle:
        size = handle.seek(0, os.SEEK_END)
        handle.seek(max(0, size - TAIL_BYTES))
        tail = handle.read().decode("utf-8", errors="ignore")
    named = None
    for line in reversed(tail.splitlines()):
        is_request = '"usage"' in line
        if not is_request and (named is not None or "/model" not in line and "Set model to" not in line):
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("isSidechain"):
            continue
        if entry.get("type") == "user" and named is None:
            named = _model_named(entry)
            continue
        message = entry.get("message") if isinstance(entry.get("message"), dict) else {}
        usage = message.get("usage")
        if entry.get("type") != "assistant" or not isinstance(usage, dict):
            continue
        context = sum(usage.get(key) or 0 for key in
                      ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        when = datetime.fromisoformat(str(entry.get("timestamp")).replace("Z", "+00:00"))
        return context, message.get("model") or "", when, named
    return None


def last_main_request(transcript_path):
    """(context_tokens, model, timestamp) of the latest main-thread assistant request."""
    found = last_main_turn(transcript_path)
    return found[:3] if found else None


def _plain(name):
    return re.sub(r"[\[(].*?[\])]", "", name or "").strip().lower()


def switched_model(named, model):
    """Whether `named` (what `/model` was given or answered: an id, an alias, a display name) is another model than
    `model`, the id of the last request. None when it cannot be told ("default", an unknown name): then nothing is said."""
    name, current = (re.sub(r"-\d{8}$", "", _plain(text)) for text in (named, model))  # claude-haiku-4-5-20251001
    if not name or not current:
        return None
    if name == current:
        return False
    family = next((word for word in FAMILIES if word in name), None)
    if not family:
        return None
    if family not in current:
        return True
    version = re.findall(r"\d+", name)[:2]
    return bool(version) and version != re.findall(r"\d+", current)[:2]


def _price(model):
    from ctt.pricing import load_prices
    return load_prices().lookup(model)[0]


def _price_named(named, fallback_model):
    """The price of what `/model` named: by id, else the newest listed model of the same family, else the old model's."""
    from ctt.pricing import load_prices
    table = load_prices()
    name = _plain(named)
    price, known = table.lookup(name)
    if known:
        return price
    family = next((word for word in FAMILIES if word in name), None)
    version = re.findall(r"\d+", name)[:2]
    same = sorted(model for model in table.models if family and family in model)
    exact = [model for model in same if version and re.findall(r"\d+", model)[:2] == version]
    return table.models[(exact or same)[-1]] if same else table.lookup(fallback_model)[0]


def _number(opts, key):
    """A threshold of [hooks] as a number; a value that is not one counts as the default."""
    value = opts.get(key, DEFAULTS[key])
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else DEFAULTS[key]


def _state(session_id):
    path = config.ctt_home() / "hook_state" / f"{session_id}.json"
    try:
        return path, json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return path, {}


def _save_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state), encoding="utf-8")


def user_prompt_submit(data, opts, now=None):
    now = now or datetime.now(timezone.utc)
    found = data.get("transcript_path") and last_main_turn(data["transcript_path"])
    if not found:
        return {}
    context, model, last_at, named = found
    price = _price(model).at(context)
    messages = []
    path, state = _state(data.get("session_id", "unknown"))
    before = json.dumps(state, sort_keys=True)

    # This turn writes the whole context to the cache again: the cache timed out, or it is another model's.
    ttl = opts["idle_warn_minutes"]
    idle_minutes = (now - last_at).total_seconds() / 60
    is_idle = idle_minutes >= ttl
    is_switch = bool(named) and switched_model(named, model) is True
    if (is_idle or is_switch) and context and context >= _number(opts, "rewrite_warn_min_tokens"):
        next_price = _price_named(named, model).at(context) if is_switch else price
        rewrite_usd = context * next_price.cache_write_1h / 1e6
        size = f"~{context / 1000:.0f}k token cache (≈ ${rewrite_usd:.2f} giá API quy đổi)"
        confirm = _number(opts, "rewrite_confirm_usd")
        key = f"{last_at.isoformat()}|{_plain(named) if is_switch else ''}"
        hold = confirm > 0 and rewrite_usd >= confirm and state.get("rewrite_asked") != key
        if is_idle:
            text = f"⏱ Phiên đã nghỉ {idle_minutes:.0f} phút, quá thời hạn cache ({ttl} phút): lượt này ghi lại {size}. " + (
                "Việc mới không cần context cũ: mở phiên mới, không tốn khoản này. Cần context cũ: gửi lại câu vừa rồi, "
                "hoặc gửi /token-tools:handoff để trả khoản này một lần rồi làm tiếp ở phiên gọn hơn." if hold else
                "Lần sau: việc mới không cần context cũ thì mở phiên mới thay vì quay lại phiên này; sắp nghỉ lâu mà còn "
                f"làm tiếp thì /token-tools:handoff trước khi nghỉ — lúc cache còn hạn chỉ tốn ≈ "
                f"${context * price.cache_read / 1e6:.2f}.")
        else:
            text = f"🔀 Đổi model {model} → {named} giữa phiên: cache tính riêng từng model, lượt này ghi lại {size}. " + (
                f"Đổi lại {model} thì dùng tiếp cache đang có (còn ~{ttl - idle_minutes:.0f} phút); muốn chạy {named} thì "
                "gửi lại câu vừa rồi." if hold else
                "Lần sau: đổi model ở đầu phiên, hoặc /token-tools:handoff sang phiên mới chạy model mới.")
        if hold:
            state["rewrite_asked"] = key
            _save_state(path, state)
            return {"decision": "block", "reason": f"Chưa gửi lượt này. {text}"}
        messages.append(text)

    if context >= opts["context_warn_tokens"]:
        step = max(1, int(opts["context_warn_step_tokens"]))
        bucket = int((context - opts["context_warn_tokens"]) // step)
        if bucket > state.get("context_bucket", -1):
            state["context_bucket"] = bucket
            per_turn = context * price.cache_read / 1e6
            messages.append(
                f"📦 Context phiên này ~{context / 1000:.0f}k token — mỗi lần gọi tool đọc lại toàn bộ (≈ ${per_turn:.3f}/lượt "
                f"giá API quy đổi). Nếu đã sang việc khác: /clear; muốn làm tiếp ở phiên mới gọn hơn: /token-tools:handoff "
                f"(soạn bản bàn giao ≤ 2k token rồi mở phiên mới); nếu vẫn cùng việc: /compact. Nghỉ quá {ttl} phút thì "
                f"lượt kế ghi lại toàn bộ (≈ ${context * price.cache_write_1h / 1e6:.2f}) — sắp nghỉ lâu thì bàn giao "
                f"trước khi nghỉ.")

    budget = budget_message(data, state)
    if budget:
        messages.append(budget[0])
    if json.dumps(state, sort_keys=True) != before:
        _save_state(path, state)
    result = {"systemMessage": "\n".join(messages)} if messages else {}
    if budget and budget[1] >= 0.8:  # Claude must act on these, not just the user
        result["hookSpecificOutput"] = {"hookEventName": "UserPromptSubmit",
                                        "additionalContext": f"[claude-token-tools] {budget[0]}"}
    return result


def budget_message(data, state, ledger_file=None):
    """Warn once per checkpoint when an approved estimate's budget is being used up. Reads only new transcript bytes."""
    from ctt.estimate import ledger
    from ctt.pricing import load_prices
    record = ledger.approved_for_session(data.get("session_id"), ledger_file)
    if not record or not data.get("transcript_path"):
        return None
    est = record["estimate"]
    track = state.get("budget") or {}
    if track.get("id") != est["id"]:
        track = {"id": est["id"], "offset": record.get("start_offset") or 0, "tokens": 0, "usd": 0.0,
                 "last_key": None, "warned": []}
    tokens, usd, track["offset"], track["last_key"] = ledger.usage_since(
        data["transcript_path"], track["offset"], load_prices(), track["last_key"])
    track["tokens"] += tokens
    track["usd"] += usd
    state["budget"] = track
    budget = est["tokens"]["budget"]
    share = track["tokens"] / budget if budget else 0
    crossed = [c for c in est["checkpoints"] if share >= c and c not in track["warned"]]
    if not crossed:
        return None
    track["warned"] += crossed
    level = max(crossed)
    advice = ("Đã hết ngân sách: dừng lại, tóm tắt tiến độ và hỏi người dùng có cấp thêm, mở phiên mới hay nâng model."
              if level >= 1 else "Qua 80%: nếu phần chính chưa xong, cân nhắc dừng hỏi người dùng." if level >= 0.8
              else "Còn nửa ngân sách.")
    return (f"💰 Phiếu {est['id']}: đã dùng {track['tokens'] / 1e6:.1f}M / {budget / 1e6:.1f}M token "
            f"({share:.0%} ngân sách, ≈ ${track['usd']:.2f}). {advice}", level)


# File-writing tools echo the file back to the hook, but Claude only sees a one-line confirmation.
SILENT_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}


def visible_text(tool, response):
    """The part of a tool response that lands in Claude's context (best effort by tool)."""
    if isinstance(response, str):
        return response
    if isinstance(response, dict):
        if tool in ("Bash", "PowerShell"):
            return f"{response.get('stdout', '')}{response.get('stderr', '')}"
        file_info = response.get("file")
        if tool == "Read" and isinstance(file_info, dict) and isinstance(file_info.get("content"), str):
            return file_info["content"]
    return json.dumps(response, ensure_ascii=False)


def post_tool_use(data, opts):
    tool = data.get("tool_name", "tool")
    response = data.get("tool_response", data.get("tool_output"))
    if response is None or tool in SILENT_TOOLS or tool.endswith("__replace_symbol_body"):
        return {}
    text = visible_text(tool, response)
    tokens = len(text) / opts["chars_per_token"]
    if tokens < opts["tool_output_warn_tokens"]:
        return {}
    return {
        "systemMessage": f"📄 {tool} vừa trả ~{tokens / 1000:.0f}k token output — sẽ bị đọc lại ở mọi lượt sau trong phiên.",
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": (f"[claude-token-tools] Output của {tool} vừa rồi ~{tokens / 1000:.0f}k token và sẽ nằm trong "
                                  "context suốt phiên. Lần sau hãy lọc trước khi đọc: grep/Select-String chỉ lấy dòng cần, "
                                  "tail/head, Read với offset/limit, build chỉ lấy dòng ERROR/BUILD."),
        },
    }


HANDLERS = {"user-prompt-submit": user_prompt_submit, "post-tool-use": post_tool_use}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    result = {}
    try:
        if os.environ.get("CTT_HOOKS", "").lower() not in ("off", "0", "false") and argv and argv[0] in HANDLERS:
            opts = settings()
            if opts.get("enabled", True):
                data = json.loads(sys.stdin.read() or "{}")
                result = HANDLERS[argv[0]](data, opts)
    except Exception as error:  # a hook must never break the session
        print(f"claude-token-tools hook: {error}", file=sys.stderr)
        result = {}
    sys.stdout.write(json.dumps(result, ensure_ascii=False))
    return 0
