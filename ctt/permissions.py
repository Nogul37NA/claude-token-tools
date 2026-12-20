"""Role permission profiles for subagents: permissions.toml merged with the agent → role map of policy.toml.

The checking itself runs in the control-room mod (`hooks/permissions.ts`) at `tool.check`, on every tool call;
this module loads, validates and hands the merged profile over as JSON, and writes the changes the pane makes
into the user's own override file.
"""
import json
import re
import shutil

from ctt.config import ctt_home, load_layered, load_toml, locked_keys, write_atomic

# Regex syntax Python accepts and JavaScript refuses or reads otherwise (0.37.1): the pane judges with JavaScript.
PYTHON_ONLY = re.compile(r"\(\?P[<=>]|\(\?#|\(\?[aiLmsux]+\)|\\[AZz]")

OUTSIDE = ("deny", "ask")
MCP = ("allow", "ask", "deny")
LISTS = ("write", "ask_write", "bash", "mcp_allow")


def load_permissions(explicit=None, policy_file=None):
    """{common, always_ask, roles, agent_role}. Raises ValueError on a profile the mod could not apply."""
    put_back = []  # 0.36: locked keys the machine's copy tried to loosen
    data = load_layered("permissions.toml", explicit, put_back)
    policy = load_layered("policy.toml", policy_file, put_back)
    roles = {}
    for name, role in data.get("roles", {}).items():
        outside = role.get("outside", "deny")
        if outside not in OUTSIDE:
            raise ValueError(f"[roles.{name}] outside = {outside!r}: chỉ nhận {' | '.join(OUTSIDE)}")
        mcp = role.get("mcp", "allow")
        if mcp not in MCP:
            raise ValueError(f"[roles.{name}] mcp = {mcp!r}: chỉ nhận {' | '.join(MCP)}")
        roles[name] = {
            "write": list(role.get("write", [])),
            "ask_write": list(role.get("ask_write", [])),
            "bash": list(role.get("bash", [])),
            "outside": outside,
            "enabled": bool(role.get("enabled", True)),
            # 0.20: MCP tools that are not read-only — allow (as before) | ask | deny; mcp_allow: tool-name globs
            # let through whatever `mcp` says.
            "mcp": mcp,
            "mcp_allow": list(role.get("mcp_allow", [])),
        }
    always_ask = list(data.get("always_ask", {}).get("bash", []))
    always_mcp = list(data.get("always_ask", {}).get("mcp", []))
    warnings = []
    for kind, patterns in (("bash", always_ask), ("mcp", always_mcp)):
        for pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as error:
                raise ValueError(f"[always_ask] {kind} {pattern!r}: {error}") from error
            python_only = PYTHON_ONLY.search(pattern)
            if python_only:  # a warning, not a refusal: a refused profile would leave every role unchecked
                warnings.append(f"[always_ask] {kind} {pattern!r}: {python_only.group(0)!r} chỉ có trong biểu thức "
                                "của Python; khung Phòng điều hành xét bằng JavaScript nên lệnh khớp hay không cũng "
                                "đều phải hỏi. Sửa: bỏ (?i) (đã không phân biệt hoa thường), nhóm có tên viết (?<tên>…), "
                                "\\Z viết $.")
    auto_ask = data.get("auto_mode", {}).get("ask", "ask")
    if auto_ask not in OUTSIDE:
        raise ValueError(f"[auto_mode] ask = {auto_ask!r}: chỉ nhận ask | deny")
    budget = policy.get("budget", {})
    caps = {}
    for name, cap in budget.get("roles", {}).items():
        if not isinstance(cap, (int, float)) or cap <= 0:
            raise ValueError(f"[budget.roles] {name} = {cap!r}: cần số token dương")
        caps[name] = int(cap)
    # 0.34: past 100% of its budget an agent's call asks once, then again after each further ask_step of the
    # budget (0: every call asks, as before).
    ask_step = budget.get("ask_step", 0.1)
    if not isinstance(ask_step, (int, float)) or isinstance(ask_step, bool) or ask_step < 0:
        raise ValueError(f"[budget] ask_step = {ask_step!r}: cần số ≥ 0 (0 = hỏi ở mọi lượt gọi tool)")
    sessions = policy.get("sessions", {})
    limits = {}
    for key, fallback in (("max_depth", 2), ("max_children", 4)):
        value = sessions.get(key, fallback)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError(f"[sessions] {key} = {value!r}: cần số nguyên ≥ 0")
        limits[key] = value
    # 0.36: tool schemas of MCP servers are in the context of every turn; past this many tokens the pane says so
    # and names the servers the session never called. 0 = never warn.
    schema_warn = policy.get("mcp", {}).get("schema_warn_tokens", 20_000)
    if not isinstance(schema_warn, int) or isinstance(schema_warn, bool) or schema_warn < 0:
        raise ValueError(f"[mcp] schema_warn_tokens = {schema_warn!r}: cần số nguyên ≥ 0 (0 = không cảnh báo)")
    return {
        "mcp": {"schema_warn_tokens": schema_warn},
        # 0.36: what a machine's copy can only tighten, and what was put back because it tried to loosen it
        "locked": {"keys": locked_keys(), "kept": [f"{key}: {what}" for key, what in put_back]},
        "common": {"bash": list(data.get("common", {}).get("bash", []))},
        "always_ask": {"bash": always_ask, "mcp": always_mcp},
        # 0.23: what an "ask" of these rules becomes in a session in Auto mode — ask (left to the app) | deny
        "auto_mode": {"ask": auto_ask},
        "roles": roles,
        "agent_role": dict(policy.get("agent_role", {})),
        # M4: per-role token caps when the session has no approved estimate, and the role models of policy.toml.
        "budget": {"roles": caps, "enforce_model": bool(budget.get("enforce_model", False)),
                   "raise_share": float(budget.get("raise_share", 0.5)), "ask_step": float(ask_step)},
        "role_models": {name: spec.get("model") for name, spec in policy.get("roles", {}).items()
                        if isinstance(spec, dict) and spec.get("model")},
        # 0.16: how deep sessions may open sessions, and how many children one may have open at once.
        "sessions": limits,
        # 0.37.1: what loads but will not work as written (patterns only Python understands); shown by `describe`.
        "warnings": warnings,
    }


def describe(profile):
    """The merged profile as a short table for the terminal."""
    lines = [f"⚠ {warning}" for warning in profile.get("warnings", [])]
    for name, role in profile["roles"].items():
        agents = sorted(agent for agent, mapped in profile["agent_role"].items() if mapped == name and agent != name)
        off = "" if role.get("enabled", True) else " — ĐÃ TẮT"
        lines.append(f"{name}{' (' + ', '.join(agents) + ')' if agents else ''}{off}")
        lines.append(f"  ghi: {', '.join(role['write']) or 'không'}"
                     f"{' · hỏi: ' + ', '.join(role['ask_write']) if role['ask_write'] else ''}")
        lines.append(f"  bash: {', '.join(role['bash']) or 'chỉ lệnh chung'} · ngoài quyền: "
                     f"{'chặn' if role['outside'] == 'deny' else 'hỏi'}")
        if role["mcp"] != "allow" or role["mcp_allow"]:
            lines.append(f"  tool MCP (không chỉ đọc): {MCP_TEXT[role['mcp']]}"
                         f"{' · luôn cho: ' + ', '.join(role['mcp_allow']) if role['mcp_allow'] else ''}")
    lines.append(f"lệnh chung: {', '.join(profile['common']['bash'])}")
    lines.append(f"luôn hỏi: {' | '.join(profile['always_ask']['bash'])}")
    if profile["always_ask"]["mcp"]:
        lines.append(f"tool MCP luôn hỏi (theo tên): {' | '.join(profile['always_ask']['mcp'])}")
    lines.append("phiên ở chế độ Auto: chỗ lẽ ra hỏi bạn thì "
                 + ("CHẶN" if profile["auto_mode"]["ask"] == "deny" else "để app quyết (có thể không hỏi ai)"))
    locked = profile.get("locked") or {}
    if locked.get("keys"):
        lines.append(f"khoá (bản của máy chỉ siết thêm được, không nới): {', '.join(locked['keys'])}")
    lines += [f"  ⚠ bản của máy bị giữ lại — {line}" for line in locked.get("kept", [])]
    return "\n".join(lines)


MCP_TEXT = {"allow": "cho chạy", "ask": "hỏi", "deny": "chặn"}


def _toml_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        # Literal strings keep regexes and Windows paths as typed; what a literal cannot hold goes as JSON, whose
        # escapes TOML's basic strings share.
        if "'" not in value and "\n" not in value:
            return f"'{value}'"
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    raise ValueError(f"không ghi được giá trị {value!r} vào TOML")


def dump_toml(data, prefix=""):
    """A small TOML writer for what the override file holds: tables of strings, booleans and string lists."""
    blocks = []
    scalars = [f"{key} = {_toml_value(value)}" for key, value in data.items() if not isinstance(value, dict)]
    if scalars:
        blocks.append((f"[{prefix}]\n" if prefix else "") + "\n".join(scalars))
    for key, value in data.items():
        if isinstance(value, dict):
            inner = dump_toml(value, f"{prefix}.{key}" if prefix else key)
            if inner:
                blocks.append(inner)
    return "\n\n".join(blocks)


HEADER = ("# Quyền theo vai — bản riêng của máy này (ghi đè defaults/permissions.toml).\n"
          "# Khung Phòng điều hành ghi lại file này khi bạn sửa quyền trên khung; bản trước: permissions.toml.bak\n\n")


def set_role(role, *, outside=None, enabled=None, add=None, remove=None, reset=False, path=None, mcp=None):
    """Change one role in the user's override file and return the merged profile.

    add / remove: (list name, value), list name one of write | ask_write | bash. reset drops the role's override.
    """
    path = path or ctt_home() / "permissions.toml"
    override = load_toml(path) if path.exists() else {}
    merged = load_permissions(path if path.exists() else None)
    if role not in merged["roles"]:
        raise ValueError(f"không có vai {role!r}")
    roles = override.setdefault("roles", {})
    if reset:
        roles.pop(role, None)
    else:
        current = dict(merged["roles"][role])
        if outside is not None:
            if outside not in OUTSIDE:
                raise ValueError(f"outside = {outside!r}: chỉ nhận {' | '.join(OUTSIDE)}")
            current["outside"] = outside
        if enabled is not None:
            current["enabled"] = bool(enabled)
        if mcp is not None:
            if mcp not in MCP:
                raise ValueError(f"mcp = {mcp!r}: chỉ nhận {' | '.join(MCP)}")
            current["mcp"] = mcp
        for change, adding in ((add, True), (remove, False)):
            if change is None:
                continue
            name, value = change
            value = value.strip()
            if name not in LISTS:
                raise ValueError(f"danh sách {name!r}: chỉ nhận {' | '.join(LISTS)}")
            if not value:
                raise ValueError("giá trị trống")
            items = [item for item in current[name] if item != value]
            current[name] = items + [value] if adding else items
        roles[role] = current
    if not roles:
        override.pop("roles")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copyfile(path, path.with_name(path.name + ".bak"))
    write_atomic(path, HEADER + dump_toml(override) + "\n")
    return load_permissions(path)
