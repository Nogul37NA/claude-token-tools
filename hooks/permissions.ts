// M3 of the "Phòng điều hành" design: role permission profiles, judged at `tool.check` before a tool runs.
// Pure functions only; register.tsx loads the profile (`ctt permissions --json`) and wires the hook.
// The mod only tightens: what Claude Code already refused stays refused, and the main loop and agents with no
// role are never judged here.

export type RoleProfile = {
  write: string[]; ask_write: string[]; bash: string[]; outside: 'deny' | 'ask'
  /** false: the role's limits are switched off from the pane; the always-ask commands still ask. */
  enabled?: boolean
  /** 0.20: MCP tools the engine does not mark read-only — allow (the default, as before) | ask | deny; and the
   *  tool-name globs let through whatever `mcp` says. */
  mcp?: 'allow' | 'ask' | 'deny'
  mcp_allow?: string[]
}
export type Profile = {
  common: { bash: string[] }
  always_ask: { bash: string[]; mcp?: string[] }
  roles: Record<string, RoleProfile>
  agent_role: Record<string, string>
  /** M4: per-role token caps without an estimate, and the model each role should run (policy.toml). */
  budget?: { roles: Record<string, number>; enforce_model: boolean; raise_share: number; ask_step?: number }
  role_models?: Record<string, string>
  /** 0.16: [sessions] of policy.toml. */
  sessions?: { max_depth: number; max_children: number }
  /** 0.23: what an "ask" of these rules becomes in a session in Auto mode. */
  auto_mode?: { ask: 'ask' | 'deny' }
  /** 0.36: [mcp] of policy.toml — tool-schema tokens in context past which the pane warns (0 = never). */
  mcp?: { schema_warn_tokens: number }
  /** 0.36: [locked] of the defaults — keys a machine's copy can only tighten, and what was put back. */
  locked?: { keys: string[]; kept: string[] }
  /** 0.37.1: patterns that load but only Python understands; `judge` makes their calls ask. */
  warnings?: string[]
}
export type Verdict = { decision: 'ask' | 'deny'; reason: string }

/** 0.23: in Auto mode an "ask" from a hook was seen to reach nobody (the call ran with no prompt), so
 *  `[auto_mode] ask = "deny"` turns every ask of the role rules and of the agent budget into a refusal there.
 *  Any other mode, any other verdict, or the default setting: the verdict as it came. */
export function inAutoMode(verdict: Verdict | undefined, mode: string | undefined, profile: Profile | undefined):
  Verdict | undefined {
  if (!verdict || verdict.decision !== 'ask' || mode !== 'auto' || profile?.auto_mode?.ask !== 'deny') return verdict
  return { decision: 'deny', reason: `${verdict.reason} — phiên đang ở chế độ Auto nên không ai được hỏi: bị chặn ` +
    '([auto_mode] ask = "deny"). Dừng việc này, ghi nó vào báo cáo để người dùng tự làm.' }
}

/** A pattern of [always_ask], or undefined when JavaScript cannot compile it (0.37.1: `ctt permissions` checks
 *  them with Python's re, whose syntax differs — `(?i)`, `(?P<n>…)` — and a pattern that threw here broke the
 *  whole check). A pattern that does not compile counts as matching: the list only ever makes a call ask. */
function compiled(pattern: string): RegExp | undefined {
  try {
    return new RegExp(pattern, 'i')
  } catch {
    return undefined
  }
}

function firstAsk(patterns: readonly string[], text: string): string | undefined {
  return patterns.find(pattern => compiled(pattern)?.test(text) ?? true)
}

const WRITE_TOOLS = new Set(['Write', 'Edit', 'MultiEdit', 'NotebookEdit'])
const SHELL_TOOLS = new Set(['Bash', 'PowerShell'])
const QUIET_TARGETS = new Set(['/dev/null', '$null', 'nul', '&1', '&2'])

/** `developer`, `myteam:developer` → its role through policy.toml's [agent_role]; undefined: not restricted. */
export function roleFor(profile: Profile, agentType: string | undefined): string | undefined {
  const name = (agentType ?? '').split(':').pop() ?? ''
  const role = profile.agent_role[name] ?? name
  return profile.roles[role] ? role : undefined
}

/** `**` any folders (none included), `*` within one folder, `?` one character; case-insensitive (Windows).
 *  A glob with no `/` is matched against the file name in any folder. */
export function globToRegExp(glob: string): RegExp {
  let source = ''
  for (let i = 0; i < glob.length; i++) {
    const char = glob[i]
    if (char === '*' && glob[i + 1] === '*') {
      if (glob[i + 2] === '/') {
        source += '(?:.*/)?'
        i += 2
      } else {
        source += '.*'
        i += 1
      }
    } else if (char === '*') source += '[^/]*'
    else if (char === '?') source += '[^/]'
    else source += char.replace(/[.+^${}()|[\]\\]/g, '\\$&')
  }
  return new RegExp(glob.includes('/') ? `^${source}$` : `(?:^|/)${source}$`, 'i')
}

export function matchesAny(path: string, globs: readonly string[]): boolean {
  return globs.some(glob => globToRegExp(glob).test(path))
}

/** `a/./b/../c` → `a/c`; undefined when `..` climbs above the start (0.37.1: `tests/../src/main/A.java` was
 *  read as inside tests/, and `/repo/../other/x` as inside the project). A leading drive or `/` is kept. */
export function normalizePath(path: string): string | undefined {
  const head = /^(?:[A-Za-z]:)?\//.exec(path)?.[0] ?? ''
  const parts: string[] = []
  for (const part of path.slice(head.length).split('/')) {
    if (!part || part === '.') continue
    if (part === '..') {
      if (!parts.length) return undefined
      parts.pop()
    } else parts.push(part)
  }
  return head + parts.join('/')
}

/** The path relative to the project, `/`-separated and without `.` / `..`; undefined when it lies outside the
 *  project. */
export function relativePath(path: string, root: string): string | undefined {
  const file = normalizePath(path.replace(/\\/g, '/'))
  if (file === undefined) return undefined
  if (!/^(?:[A-Za-z]:)?\//.test(file)) return file
  const base = normalizePath(root.replace(/\\/g, '/'))?.replace(/\/+$/, '')
  if (!base || !file.toLowerCase().startsWith(`${base.toLowerCase()}/`)) return undefined
  return file.slice(base.length + 1)
}

export type Segment = { text: string; writesFile: boolean }

/** A segment that only sets a shell variable to a plain value: no `$(…)`, backtick or `@(…)` that could run a
 *  command (seen 12/11/2026: a reviewer's `S=C:/…/a.py` refused as a command it may not run). */
export function isAssignment(text: string): boolean {
  if (/\$\(|`|@\(|<\(/.test(text)) return false
  return /^\$?[A-Za-z_][A-Za-z0-9_]*\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"';|&]*)\s*$/.test(text) &&
    !/^\$?[A-Za-z_][A-Za-z0-9_]*\s*==/.test(text)
}

/** The command a variable is set from, judged in its place: `$s = py -m x` → `py -m x`, `T=$(mktemp -d)` →
 *  `mktemp -d` (0.17.8: both refused whole). Undefined for anything else, nested `$(…)` included. */
export function assignedCommand(text: string): string | undefined {
  const found = /^\$?[A-Za-z_][A-Za-z0-9_]*\s*=(?!=)\s*([\s\S]+)$/.exec(text.trim())
  if (!found) return undefined
  let value = found[1].trim()
  const wrapped = /^\$\(([^()]*)\)$/.exec(value) ?? /^`([^`]*)`$/.exec(value)
  if (wrapped) value = wrapped[1].trim()
  if (!value || /\$\(|`/.test(value) || /^["']/.test(value)) return undefined
  return value
}

export type Shell = 'bash' | 'powershell'

/** Where a command substitution opens at `i`: its length (`$(` → 2), or 0. Bash: `$(`, `<(`, `>(`;
 *  PowerShell: `$(` and `@(`. (A bash backtick is handled apart: it closes on the next backtick.) */
function opensAt(command: string, i: number, shell: Shell): number {
  const two = command.slice(i, i + 2)
  if (two === '$(' || (shell === 'bash' ? two === '<(' || two === '>(' : two === '@(')) return 2
  return 0
}

/** The escape character outside single quotes: `\` in bash, the backtick in PowerShell. */
const escapeOf = (shell: Shell) => (shell === 'bash' ? '\\' : '`')

/** Index of the backtick closing the one at `start` (bash), or the end of the text when none does. */
function tickEnd(text: string, start: number): number {
  for (let j = start + 1; j < text.length; j++) {
    if (text[j] === '\\') j += 1
    else if (text[j] === '`') return j
  }
  return text.length
}

/** Index of the `)` closing a substitution whose body starts at `start`, or the end of the text when none does.
 *  Quotes, escapes and nested substitutions inside the body are honoured (0.37.1: `$(echo ')'; touch a)` was
 *  closed at the quoted `)` and `touch a` went unjudged). */
function closeOf(text: string, start: number, shell: Shell): number {
  let depth = 1
  let quote = ''
  for (let j = start; j < text.length; j++) {
    const char = text[j]
    if (quote === "'") {
      if (char === "'") quote = ''
      continue
    }
    if (char === escapeOf(shell)) {
      j += 1
      continue
    }
    const opens = opensAt(text, j, shell)
    if (opens) {
      j = closeOf(text, j + opens, shell)
      continue
    }
    if (shell === 'bash' && char === '`') {
      j = tickEnd(text, j)
      continue
    }
    if (quote === '"') {
      if (char === '"') quote = ''
    } else if (char === '"' || char === "'") quote = char
    else if (char === '(') depth += 1
    else if (char === ')' && --depth === 0) return j
  }
  return text.length
}

/** Split a shell command on `&&`, `||`, `;`, `|`, a lone `&` and new lines outside quotes and outside command
 *  substitutions; mark output redirected to a file. 0.37.1: `ls $(a; b)` stays one segment (it was cut inside the
 *  substitution), `grep x f & touch y` is two (the lone `&` ran the second command unjudged), and an escaped quote
 *  (`echo \'; touch y`) no longer opens a quote that hid the `;`. */
export function splitCommand(command: string, shell: Shell = 'bash'): Segment[] {
  const segments: Segment[] = []
  let text = ''
  let writesFile = false
  let quote = ''
  const push = () => {
    // FOO=bar cmd → cmd; `T=$(mktemp -d)` is left whole for assignedCommand (its value runs a command)
    const trimmed = text.trim().replace(/^(?:[A-Za-z_][A-Za-z0-9_]*=(?!\$\()\S*\s+)+/, '')
    if (trimmed) segments.push({ text: trimmed, writesFile })
    text = ''
    writesFile = false
  }
  for (let i = 0; i < command.length; i++) {
    const char = command[i]
    if (quote === "'") {
      if (char === "'") quote = ''
      text += char
      continue
    }
    if (char === escapeOf(shell)) {
      text += command.slice(i, i + 2)
      i += 1
      continue
    }
    const opens = opensAt(command, i, shell)
    if (opens || (shell === 'bash' && char === '`')) {
      const end = opens ? closeOf(command, i + opens, shell) : tickEnd(command, i)
      text += command.slice(i, end + 1)
      i = end
      continue
    }
    if (quote) {
      if (char === quote) quote = ''
      text += char
    } else if (char === '"' || char === "'") {
      quote = char
      text += char
    } else if (char === '\n' || char === ';') push()
    else if ((char === '&' || char === '|') && command[i + 1] === char) {
      push()
      i += 1
    } else if (char === '|') push()
    else if (char === '&' && command[i - 1] !== '>' && command[i + 1] !== '>' && text.trim()) push()
    else if (char === '>') {
      // `2>&1;` → target `&1`, not `&1;` (0.17.4: read as a file write)
      const target = /^>?\s*(&\d|[^\s;|&]+)/.exec(command.slice(i + 1))?.[1] ?? ''
      if (!QUIET_TARGETS.has(target.toLowerCase().replace(/^["']|["']$/g, ''))) writesFile = true
      text += char
    } else text += char
  }
  push()
  return segments
}

/** The commands inside a segment's substitutions (`ls $(touch a)` → `touch a`), top level only — each is judged
 *  like a command of its own, so nesting is reached by recursion. An unclosed one yields its rest, which is then
 *  judged too. Text in single quotes runs nothing and is skipped. */
export function substitutions(text: string, shell: Shell = 'bash'): string[] {
  const found: string[] = []
  let quote = ''
  for (let i = 0; i < text.length; i++) {
    const char = text[i]
    if (quote === "'") {
      if (char === "'") quote = ''
      continue
    }
    if (char === escapeOf(shell)) {
      i += 1
      continue
    }
    const opens = opensAt(text, i, shell)
    if (opens) {
      const end = closeOf(text, i + opens, shell)
      const body = text.slice(i + opens, end)
      // `$((1 + 2))` is arithmetic, not a command: only substitutions inside it run something
      if (shell === 'bash' && text[i] === '$' && /^\([\s\S]*\)$/.test(body)) found.push(...substitutions(body.slice(1, -1), shell))
      // PowerShell `@(1, 2)` / `@('a', "b")` is a list of values: only substitutions inside it run something
      else if (shell === 'powershell' && text[i] === '@' && /^\s*(?:[-\d'"$]|$)/.test(body)) found.push(...substitutions(body, shell))
      else found.push(body)
      i = end
    } else if (shell === 'bash' && char === '`') {
      const end = tickEnd(text, i)
      found.push(text.slice(i + 1, end))
      i = end
    } else if (quote === '"') {
      if (char === '"') quote = ''
    } else if (char === '"' || char === "'") quote = char
  }
  return found.map(body => body.trim()).filter(Boolean)
}

/** Flags that make a read command write a file (0.37.1: `git diff --output=x`, `find … -fprint x`). */
const WRITE_FLAGS = [/^git\b.*\s--output(?:=|\s)/i, /^find\b.*\s-f(?:print0?|printf|ls)\b/i]

function startsWithCommand(segment: string, prefix: string): boolean {
  const head = prefix.toLowerCase()
  return [segment, bareProgram(segment)].some(form => {
    const text = form.toLowerCase()
    return text === head || text.startsWith(`${head} `)
  })
}

/** The segment with its program named bare: `& ".\.venv\Scripts\python.exe" -m pytest` → `python -m pytest`
 *  (0.17.4: a tester's venv python was refused although `python` is allowed). */
export function bareProgram(segment: string): string {
  const found = /^(?:&\s*)?(?:"([^"]+)"|'([^']+)'|(\S+))([\s\S]*)$/.exec(segment.trim())
  if (!found) return segment
  const program = found[1] ?? found[2] ?? found[3] ?? ''
  const name = (program.split(/[\\/]/).pop() ?? program).replace(/\.(exe|cmd|bat)$/i, '')
  return `${name}${found[4]}`
}

/** A segment that runs nothing: a plain quoted string PowerShell just prints (`"exit=$LASTEXITCODE"`). */
export function isPlainOutput(text: string): boolean {
  return /^(?:"[^"`]*"|'[^']*')$/.test(text) && !text.includes('$(')
}

function listed(globs: readonly string[]): string {
  return globs.length ? globs.join(', ') : 'không ghi file'
}

/** The role's verdict on one call, or undefined where the role allows it (or the tool is not judged here). */
export function judge(
  profile: Profile, roleName: string, tool: string, input: Record<string, unknown>, root: string | readonly string[],
  isReadOnly: boolean,
): Verdict | undefined {
  const role = profile.roles[roleName]
  if (!role) return undefined
  const outside = (reason: string): Verdict => ({ decision: role.outside, reason })
  const off = role.enabled === false
  // 0.17.1: the session's folder, and the work folder of a /token-tools:ship run when it is elsewhere.
  const roots = (typeof root === 'string' ? [root] : [...root]).filter(Boolean)
  root = roots.join(' hoặc ')
  if (WRITE_TOOLS.has(tool) && !off) {
    const path = String(input.file_path ?? input.notebook_path ?? '')
    if (!path) return undefined
    const rel = (roots.length ? roots : ['']).map(base => relativePath(path, base)).find(found => found !== undefined)
    if (rel === undefined) {
      return outside(`Vai ${roleName} không ghi ngoài thư mục project (${root || 'chưa biết thư mục project'}): ${path}`)
    }
    if (matchesAny(rel, role.ask_write)) return { decision: 'ask', reason: `Vai ${roleName}: ghi ${rel} phải hỏi` }
    if (matchesAny(rel, role.write)) return undefined
    return outside(`Vai ${roleName} chỉ ghi ${listed(role.write)} — không ghi ${rel}`)
  }
  if (tool.startsWith('mcp__')) {
    // 0.20: a read-only MCP tool always runs; a name on the always-ask list asks; the rest follows the role's `mcp`.
    if (isReadOnly) return undefined
    const short = tool.split('__').slice(2).join('__') || tool
    const risky = firstAsk(profile.always_ask.mcp ?? [], short)
    if (risky) return { decision: 'ask', reason: `Tool MCP luôn phải hỏi (${risky}): ${short}` }
    const mode = role.mcp ?? 'allow'
    if (off || mode === 'allow' || matchesAny(tool, role.mcp_allow ?? [])) return undefined
    return { decision: mode, reason: `Vai ${roleName} ${mode === 'deny' ? 'không được gọi' : 'phải hỏi khi gọi'} tool MCP ` +
      `không phải chỉ đọc: ${tool}` }
  }
  if (!SHELL_TOOLS.has(tool)) return undefined
  const command = String(input.command ?? '')
  const always = firstAsk(profile.always_ask.bash, command)
  if (always) return { decision: 'ask', reason: `Lệnh luôn phải hỏi (${always}): ${command.slice(0, 80)}` }
  if (off || isReadOnly || role.bash.includes('*')) return undefined
  const allowed = [...profile.common.bash, ...role.bash]
  const shell: Shell = tool === 'PowerShell' ? 'powershell' : 'bash'
  const check = (line: string, level: number): Verdict | undefined => {
    if (level > 8) return outside(`Vai ${roleName}: lệnh lồng quá sâu để xét: ${line.slice(0, 80)}`)
    for (const segment of splitCommand(line, shell)) {
      if (isAssignment(segment.text) || isPlainOutput(segment.text)) continue // `S=path`, `"exit=$LASTEXITCODE"`
      const run = assignedCommand(segment.text) ?? segment.text
      if (segment.writesFile || WRITE_FLAGS.some(flag => flag.test(bareProgram(run)))) {
        return outside(`Vai ${roleName} không ghi file bằng lệnh: ${segment.text.slice(0, 80)}`)
      }
      if (!allowed.some(prefix => startsWithCommand(run, prefix))) {
        return outside(`Vai ${roleName} không được chạy: ${segment.text.slice(0, 80)}` +
          (role.bash.length ? ` (được: ${role.bash.join(', ')})` : ' (chỉ lệnh đọc)'))
      }
      // 0.37.1: what runs inside `$(…)`, backticks or `<(…)` is judged too (`ls $(touch a)` ran `touch` unjudged).
      for (const inner of substitutions(segment.text, shell)) {
        const verdict = check(inner, level + 1)
        if (verdict) return verdict
      }
    }
    return undefined
  }
  return check(command, 0)
}
