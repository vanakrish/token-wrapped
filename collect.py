#!/usr/bin/env python3
"""Export a year of Claude Code, Codex and Gemini CLI usage from this computer as anonymous events.

    python3 collect.py --label laptop      ->  data/laptop.json

Read-only: it opens local history files, writes ONE json file, and never touches the
network. Standard library only, Python 3.9+.

What the file holds: times, counts, token totals and public model names.
What it never holds: prompt or reply text, file or folder names, project names, session
titles, MCP server names, email or account details. Session ids are hashed, and models that
are not public names become "other".

Used more than one computer? Run it on each with its own label and put the files in one
data/ folder. They are merged into one set of numbers.
"""
import argparse
import collections
import datetime as dt
import glob
import hashlib
import json
import multiprocessing as mp
import os
import re
import subprocess
import sys

HOME = os.path.expanduser("~")
HERE = os.path.dirname(os.path.abspath(__file__))
CLAUDE = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
CODEX = os.environ.get("CODEX_HOME") or os.path.join(HOME, ".codex")
GEMINI = os.path.join(os.environ.get("GEMINI_CLI_HOME") or HOME, ".gemini")


def default_year():  # until June, a Wrapped is about the year that just ended
    today = dt.date.today()
    return today.year - (today.month < 7)


YEAR = int(os.environ.get("WRAPPED_YEAR") or default_year())  # an environment variable, so the worker processes see it too
IDLE_SPLIT_S = 15 * 60  # a silence longer than this ends a stretch of agent work
TOKEN_KEYS = ("input", "output", "cache_read", "cache_write_5m", "cache_write_1h")
PUBLIC_MODEL = re.compile(
    r"^(claude-(opus|sonnet|haiku|fable|mythos)-[\d-]+"
    r"|gpt-\d[\d.]*o?(-(codex|max|mini|nano|pro|sol|terra|luna|astra|spark))*|o\d(-(mini|pro))?|codex-mini"
    r"|gemini-\d[\d.]*(-(pro|flash|lite|preview|helium|hydrogen))+)$"
)
BUILT_IN_TOOLS = {
    "Bash", "Read", "Edit", "Write", "MultiEdit", "Grep", "Glob", "LS", "Agent", "Task", "WebSearch",
    "WebFetch", "Skill", "ToolSearch", "TodoWrite", "NotebookEdit", "AskUserQuestion", "ExitPlanMode",
    "EnterPlanMode", "Workflow", "Monitor", "SendMessage", "TaskCreate", "TaskUpdate", "Artifact",
}


def hid(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:12]


def model_name(name):
    name = re.sub(r"\[.*?\]$", "", name or "")
    name = re.sub(r"^(us|eu|apac|global)\.anthropic\.", "", name)
    name = re.sub(r"^anthropic[./]", "", name)
    name = re.sub(r"[-@]20\d{6}.*$|-20\d\d-\d\d-\d\d$|-latest$", "", name)
    return name if PUBLIC_MODEL.match(name) else "other"


def epoch(stamp):
    try:
        return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


def local_date(seconds):
    return dt.datetime.fromtimestamp(seconds).date().isoformat()


def in_year(seconds):
    return seconds is not None and dt.datetime.fromtimestamp(seconds).year == YEAR


def plain_text(content):
    """Text of a user row, and whether it is really a tool's result."""
    if isinstance(content, str):
        return content, False
    text, media = "", False
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_result":
            return "", True
        if block.get("type") == "text":
            text += block.get("text") or ""
        else:
            media = True
    return text or ("[media]" if media else ""), False


# Commands that only steer the app. Any other command (your own skills, /goal, /init, /review) starts
# work, so it counts as a prompt. Command names are only tested here and never exported.
CONTROLS = set("""exit quit compact mcp rename resume clear model effort plugin plugins reload-plugins skills
reload-skills memory add-dir chrome usage cost stats remote-control rc voice advisor status permissions tasks doctor
cd context login logout insights recap hooks statusline agents branch workflows desktop powerup fork export fast
radio remote-env passes config settings theme vim help release-notes rate-limit-options extra-usage todos bashes
upgrade privacy-settings terminal-setup keybindings ide install-github-app install-slack-app mobile output-style
rewind checkpoint copy feedback bug sandbox color tag files diff heapdump debug stickers add-directory focus autocompact
limit-reset auto-mode-setup pr-comments migrate-installer
new undo redo approvals sessions""".split())


def command_kind(text):
    match = re.search(r"<command-name>/?([\w:-]+)", text) or re.match(r"/([a-zA-Z][\w:-]*)(?=\s|$)", text)
    if not match and not text.startswith("<command-message>"):
        return None  # a pasted path such as /Users/... is an ordinary prompt
    return "control" if match and match[1] in CONTROLS else "work"


NOT_TYPED = re.compile(
    r"^(\[Request interrupted|<scheduled-task|<local-command-|<bash-|<task-notification|<teammate-message|<cross-session-message"
    r"|<agent-message|<side-sessions-event|<ci-monitor-event|<system-reminder|Another Claude session sent"
    r"|\[Image: source:|This session is being continued|Caveat:)"
)


APP_NOTE = re.compile(r"^\s*<system-reminder>.*?</system-reminder>\s*", re.S)


def without_notes(text):
    """The desktop app can put its own note in front of what a person typed."""
    while APP_NOTE.match(text):
        text = APP_NOTE.sub("", text, count=1)
    return text


def queued_prompt(row):
    """What a person sent while Claude was still working is an attachment, not a user row."""
    note = row.get("attachment")
    if not isinstance(note, dict) or note.get("type") != "queued_command" or note.get("commandMode") != "prompt":
        return None
    content = note.get("prompt")
    return {"uuid": note.get("source_uuid") or row.get("uuid"), "sessionId": row.get("sessionId"),
            "timestamp": note.get("timestamp") or row.get("timestamp"), "origin": note.get("origin"),
            "isMeta": note.get("isMeta"), "isSidechain": row.get("isSidechain"),
            "entrypoint": row.get("entrypoint"), "message": {"content": content}}


def prompt_kind(row, text):
    """'prompt', 'work' (a command that starts work), 'control', or None when nobody typed it."""
    origin = row.get("origin")
    origin = origin.get("kind") if isinstance(origin, dict) else origin
    body = text.lstrip()
    if not body or row.get("isMeta") or row.get("isCompactSummary") or row.get("isSidechain"):
        return None
    if row.get("promptSource") == "system" or origin not in (None, "human"):
        return None
    if str(row.get("entrypoint") or "").startswith("sdk-") or NOT_TYPED.match(body):
        return None
    return command_kind(body) or "prompt"


def read_claude_file(path):
    """One transcript -> prompts, work spans, usage per message, tool counts."""
    side = "/subagents/" in path.replace(os.sep, "/")
    prompts, moments, usage, raw = [], [], {}, collections.Counter()
    tools, agents, model, waiting, session = collections.Counter(), [], None, [], None
    raw_daily = collections.Counter()
    seen_tools = set()
    with open(path, errors="ignore") as handle:
        for line in handle:
            queued = '"queued_command"' in line
            if not queued and '"type":"assistant"' not in line and '"type":"user"' not in line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            queued = row.get("type") == "attachment"
            if queued:
                row = queued_prompt(row)
            elif row.get("type") not in ("assistant", "user"):
                row = None
            if row is None:
                continue
            at = epoch(row.get("timestamp"))
            message = row.get("message")
            if at is None or not isinstance(message, dict):
                continue
            session = session or row.get("sessionId")
            if queued or row["type"] == "user":
                text, is_result = plain_text(message.get("content"))
                if is_result:
                    moments.append((at, "work"))
                    continue
                text = without_notes(text)
                kind = None if side else prompt_kind(row, text)
                if kind:
                    entry = {"id": hid(row.get("uuid")), "s": hid(row.get("sessionId")), "at": round(at, 1),
                             "m": None, "words": len(text.split()) if kind == "prompt" else 0}
                    if kind != "prompt":
                        entry["cmd" if kind == "control" else "skill"] = 1
                    if queued:
                        entry["q"] = 1
                    prompts.append(entry)
                    waiting.append(entry)
                    if not queued:  # it arrives in the middle of a run and does not end it
                        moments.append((at, "prompt"))
                continue
            name = message.get("model")
            if not name or name == "<synthetic>":
                continue
            model = model_name(name)
            moments.append((at, "work"))
            for entry in waiting:
                entry["m"] = model
            waiting = []
            use = message.get("usage") or {}
            split = use.get("cache_creation") or {}
            hour = split.get("ephemeral_1h_input_tokens") or 0
            wrote = use.get("cache_creation_input_tokens") or 0
            tokens = (use.get("input_tokens") or 0, use.get("output_tokens") or 0,
                      use.get("cache_read_input_tokens") or 0, max(wrote - hour, 0), hour)
            raw[model] += sum(tokens)
            raw_daily[(local_date(at), model)] += sum(tokens)
            key = "%s:%s" % (message.get("id"), row.get("requestId"))
            held = usage.get(key)
            # Claude Code writes one line per content block and repeats the usage on each.
            if held is None or sum(tokens) >= sum(held[2]):
                usage[key] = (at if held is None else held[0], model, tokens)
            for block in message.get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("id") not in seen_tools:
                    seen_tools.add(block.get("id"))
                    tool = block.get("name") or ""
                    if in_year(at):
                        tools["MCP" if tool.startswith("mcp__") else tool if tool in BUILT_IN_TOOLS else "Other"] += 1
                        if tool in ("Agent", "Task"):
                            agents.append(round(at))
    for entry in waiting:
        entry["m"] = model
    return finish(side, session or path, prompts, moments, usage, tools, agents, raw, raw_daily)


def stretches(moments):
    """Runs of agent work: from a prompt or a first sign of work until a long silence or the next prompt."""
    spans, start, last = [], None, None
    for at, what in sorted(moments):
        if start is not None and (at - last > IDLE_SPLIT_S or what == "prompt"):
            if last > start:
                spans.append((round(start), round(last)))
            start = None
        if start is None:
            start = at
        last = at
    if start is not None and last > start:
        spans.append((round(start), round(last)))
    return spans


def finish(side, session, prompts, moments, usage, tools, agents, raw=(), raw_daily=()):
    deduped = collections.Counter()
    for _, name, tokens in usage.values():
        deduped[name] += sum(tokens)
    return {"side": side, "s": hid(session), "prompts": prompts, "spans": stretches(moments), "usage": usage,
            "raw": dict(raw), "raw_daily": dict(raw_daily), "deduped": dict(deduped), "tools": dict(tools), "agents": agents,
            "has_work": bool(usage)}


CODEX_NOT_TYPED = re.compile(r"^(<(?!pasted)|# AGENTS\.md)")
CODEX_TOOLS = {"exec": "Bash", "exec_command": "Bash", "shell": "Bash", "shell_command": "Bash", "local_shell_call": "Bash",
               "apply_patch": "Edit", "web_search": "WebSearch", "read_file": "Read", "view_image": "Read", "spawn_agent": "Agent"}


def read_codex_file(path):
    """One Codex session. Its token counter runs up over the session, so each step is the difference."""
    session, model, typed, sent, moments = os.path.basename(path), "other", [], [], []
    usage, tools, agents, before, side, scripted = {}, collections.Counter(), [], None, False, False
    waiting = []
    with open(path, errors="ignore") as handle:
        for line in handle:
            try:
                row = json.loads(line)
                body = row["payload"]
                kind = body.get("type")
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            at, outer = epoch(row.get("timestamp")), row.get("type")
            if at is None:
                continue
            if outer == "session_meta":
                source = body.get("source")
                side = side or isinstance(source, dict)
                scripted = scripted or source == "exec"
            elif outer == "turn_context":
                model = model_name(body.get("model"))
                for entry in waiting:
                    entry["m"] = model
                waiting = []
            elif kind == "user_message" or (kind == "message" and body.get("role") == "user"):
                content = body.get("message") if kind == "user_message" else \
                    "".join(b.get("text") or "" for b in body.get("content") or [] if isinstance(b, dict))
                content = (content or "").strip() or ("[media]" if kind == "user_message" else "")
                if not content or CODEX_NOT_TYPED.match(content):
                    continue
                entry = {"id": hid("%s %s %s" % (session, at, kind)), "s": hid(session), "at": round(at, 1), "m": model,
                         "words": len(content.split())}
                (typed if kind == "user_message" else sent).append(entry)  # newer versions only store the second kind
                waiting.append(entry)
                moments.append((at, "prompt"))
            elif kind == "token_count" and isinstance(body.get("info"), dict):
                read = lambda use: tuple((use or {}).get(k) or 0 for k in ("input_tokens", "output_tokens", "cached_input_tokens"))
                now = read(body["info"].get("total_token_usage"))
                step = read(body["info"].get("last_token_usage")) if before is None and body["info"].get("last_token_usage") \
                    else tuple(max(n - b, 0) for n, b in zip(now, before or (0, 0, 0)))
                before = now
                if any(step):  # a copied session repeats old rows with their old times, so the key leaves the file out
                    usage["codex %s %s" % (at, now)] = (at, model, (max(step[0] - step[2], 0), step[1], step[2], 0, 0))
                moments.append((at, "work"))
            elif outer == "response_item":
                moments.append((at, "work"))
                if kind in ("function_call", "custom_tool_call", "local_shell_call", "web_search_call") and in_year(at):
                    tool = CODEX_TOOLS.get(body.get("name") or {"web_search_call": "web_search"}.get(kind, kind))
                    tools[tool or ("MCP" if str(body.get("name")).startswith("mcp__") else "Other")] += 1
                    if tool == "Agent":
                        agents.append(round(at))
    if side or scripted:
        typed = sent = []
        moments = [(at, "work") for at, _ in moments]
    return finish(side, session, typed or sent, moments, usage, tools, agents)


GEMINI_TOOLS = {"run_shell_command": "Bash", "read_file": "Read", "read_many_files": "Read", "write_file": "Write", "replace": "Edit",
                "google_web_search": "WebSearch", "web_fetch": "WebFetch", "glob": "Glob", "search_file_content": "Grep",
                "grep_search": "Grep", "list_directory": "LS"}


def read_gemini_file(path):
    """One Gemini CLI chat: older versions save one JSON file, newer ones one line per change."""
    rows, head = {}, {}
    try:
        with open(path, errors="ignore") as handle:
            parts = [json.loads(line) for line in handle if line.strip()] if path.endswith(".jsonl") else [json.load(handle)]
    except ValueError:
        parts = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        change = part.get("$set") if isinstance(part.get("$set"), dict) else part
        head.update({k: change[k] for k in ("sessionId", "kind") if change.get(k)})
        for row in [part] if part.get("type") else change.get("messages") or []:
            if isinstance(row, dict):
                rows[row.get("id") or len(rows)] = row  # a later version of a message replaces the earlier one
    session, side = head.get("sessionId") or path, head.get("kind") == "subagent"
    prompts, moments, usage, tools, model = [], [], {}, collections.Counter(), None
    for key, row in rows.items():
        at = epoch(row.get("timestamp"))
        if at is None:
            continue
        if row.get("type") == "user":
            content = row.get("content")
            text = content if isinstance(content, str) else "".join(b.get("text") or "" for b in content or [] if isinstance(b, dict))
            text = text.strip()
            if side or not text or text.startswith(("<", "/", "?")):
                continue
            prompts.append({"id": hid(key), "s": hid(session), "at": round(at, 1), "m": model, "words": len(text.split())})
            moments.append((at, "prompt"))
        elif row.get("type") == "gemini":
            moments.append((at, "work"))
            model = model_name(row.get("model"))
            for entry in prompts:
                entry["m"] = entry["m"] or model
            use = row.get("tokens") or {}
            n = lambda name: use.get(name) or 0
            if use:
                usage["gemini %s" % key] = (at, model, (max(n("input") - n("cached"), 0) + n("tool"), n("output") + n("thoughts"), n("cached"), 0, 0))
            for call in row.get("toolCalls") or []:
                if in_year(at) and isinstance(call, dict):
                    tools[GEMINI_TOOLS.get(call.get("name"), "Other")] += 1
    return finish(side, session, prompts, moments, usage, tools, [])


def parse(reader, files):
    files.sort(key=lambda f: -os.path.getsize(f))  # largest first keeps the workers evenly busy
    if not files:
        return []
    with mp.Pool(max(1, min(6, (os.cpu_count() or 2) - 2))) as pool:
        return pool.map(reader, files, chunksize=1)


def read_claude():
    files = glob.glob(os.path.join(CLAUDE, "projects", "**", "*.jsonl"), recursive=True)
    for apps in (os.path.join(HOME, "Library/Application Support"), os.environ.get("APPDATA") or "", os.path.join(HOME, ".config")):
        cowork = os.path.join(apps, "Claude", "local-agent-mode-sessions")
        files += glob.glob(os.path.join(cowork, "**", ".claude", "projects", "**", "*.jsonl"), recursive=True) if apps else []
    files = [f for f in files if "ClaudeProbe" not in f and not f.endswith("journal.jsonl")]
    data = combine(parse(read_claude_file, files), os.path.join(CLAUDE, "history.jsonl"))
    data["stats_cache"] = read_stats_cache()
    data["started"] = first_session()
    return data


def read_codex():
    return combine(parse(read_codex_file, glob.glob(os.path.join(CODEX, "sessions", "**", "*.jsonl"), recursive=True)
                         + glob.glob(os.path.join(CODEX, "archived_sessions", "*.jsonl"))))


def read_gemini():
    return combine(parse(read_gemini_file, glob.glob(os.path.join(GEMINI, "tmp", "*", "chats", "**", "*.json*"), recursive=True)))


def combine(parsed, typed_log=None):
    prompts, seen, on_disk, spans, usage, tools, agents = [], set(), set(), [], {}, collections.Counter(), set()
    helpers = []
    ratio, raw_daily, sent = [], collections.Counter(), collections.defaultdict(list)
    for part in parsed:
        raw_daily.update(part["raw_daily"])
        if not part["side"]:
            on_disk.add(part["s"])
        for entry in part["prompts"]:
            copy = (entry["s"], entry["at"])
            if entry["id"] in seen or copy in seen:  # resumed and forked sessions repeat old rows
                continue
            seen.update((entry["id"], copy))
            on_disk.add(entry["s"])
            entry.pop("id")
            sent[entry["s"]].append(entry["at"])
            prompts.append(entry)
        if part["has_work"]:
            spans += [(part["s"], a, b, int(part["side"])) for a, b in part["spans"] if in_year(a)]
            if part["side"]:  # which model a subagent ran on, and when it started
                at, name, _ = min(part["usage"].values())
                if in_year(at):
                    helpers.append([part["s"], round(at), name])
        for key, value in part["usage"].items():
            held = usage.get(key)
            if held is None or sum(value[2]) > sum(held[2]):
                usage[key] = value
        for name, total in part["raw"].items():
            if part["deduped"].get(name):
                ratio.append({"m": name, "raw": total, "deduped": part["deduped"][name], "side": int(part["side"])})
        tools.update(part["tools"])
        agents.update(part["agents"])
    excluded = 0
    recovered = 0
    if typed_log and os.path.exists(typed_log):  # every prompt typed in the terminal; it outlives the transcripts
        with open(typed_log, errors="ignore") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                at = (row.get("timestamp") or 0) / 1000
                if not in_year(at):
                    continue
                if "ClaudeProbe" in (row.get("project") or ""):  # CodexBar polling /usage, not a person
                    excluded += 1
                    continue
                text = (row.get("display") or "").strip()
                session = hid(row.get("sessionId"))
                if not text or text.startswith("!"):
                    continue
                # Queued prompts reach the transcript later, so allow two hours on that side.
                near = [i for i, t in enumerate(sent[session]) if -120 < t - at < 7200]
                if near:
                    sent[session].pop(near[0])
                    continue
                entry = {"s": session, "at": round(at, 1), "m": None, "lost": 1, "words": len(text.split())}
                kind = command_kind(text)
                if kind:
                    entry.update({"cmd" if kind == "control" else "skill": 1, "words": 0})
                prompts.append(entry)
                recovered += 1
    daily = collections.defaultdict(lambda: [0, 0, 0, 0, 0, 0])
    first_use = {}
    for at, name, tokens in usage.values():
        if in_year(at):
            first_use[name] = min(first_use.get(name, at), round(at))
            cell = daily[(local_date(at), name)]
            for index, value in enumerate(tokens):
                cell[index] += value
            cell[5] += 1
    return {
        "prompts": [p for p in prompts if in_year(p["at"])],
        "spans": sorted(set(spans), key=lambda s: s[1]),
        "usage_daily": [[d, m] + v + [raw_daily[(d, m)]] for (d, m), v in sorted(daily.items())],
        "tools": dict(tools.most_common()),
        "agent_launches": sorted(agents),
        "helpers": sorted(helpers, key=lambda h: h[1]),
        "first_use": first_use,
        "block_ratio": ratio,
        "notes": {"transcripts": len(parsed), "usage_meter_pings_excluded": excluded,
                  "prompts_recovered_from_typed_log": recovered},
    }


def first_session():
    """The day Claude Code first ran here. Reads that one date and nothing else from the file."""
    for path in (os.path.join(HOME, ".claude.json"), os.path.join(CLAUDE, ".claude.json")):
        try:
            with open(path) as handle:
                return (json.load(handle).get("firstStartTime") or "")[:10] or None
        except (OSError, ValueError, AttributeError):
            continue
    return None


def read_stats_cache():
    """Claude Code's own running totals. They outlive deleted transcripts but count every
    content block, so they run high; report.py scales them by block_ratio."""
    try:
        with open(os.path.join(CLAUDE, "stats-cache.json")) as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    totals = collections.defaultdict(lambda: [0, 0, 0, 0])
    for name, use in (data.get("modelUsage") or {}).items():
        for index, key in enumerate(("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")):
            totals[model_name(name)][index] += use.get(key) or 0
    return {
        "through": data.get("lastComputedDate"),
        "first": data.get("firstSessionDate"),
        "models": dict(totals),
        "daily_tokens": [[row["date"], model_name(m), n] for row in data.get("dailyModelTokens") or []
                         for m, n in (row.get("tokensByModel") or {}).items()],
        "daily_activity": [[row["date"], row.get("messageCount", 0), row.get("toolCallCount", 0)]
                           for row in data.get("dailyActivity") or []],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--label", default="this-computer", help="short name for this computer")
    parser.add_argument("--tools", default="claude,codex,gemini", help="which of claude,codex,gemini to read")
    parser.add_argument("--year", type=int, help="default: this year, or last year until June")
    parser.add_argument("--out", default=os.path.join(HERE, "data"), help="folder for the json file")
    args = parser.parse_args()
    if args.year and args.year != YEAR:  # start again with the year set, so every worker reads the same one
        sys.exit(subprocess.run([sys.executable] + sys.argv, env=dict(os.environ, WRAPPED_YEAR=str(args.year))).returncode)
    label = re.sub(r"[^a-z0-9-]", "", args.label.lower()) or "machine"
    result = {"format": 1, "label": label, "year": YEAR, "exported": dt.datetime.now().isoformat(timespec="seconds"),
              "utc_offset_minutes": int(dt.datetime.now().astimezone().utcoffset().total_seconds() // 60),
              "token_columns": TOKEN_KEYS, "tools": {}}
    readers = {"claude": read_claude, "codex": read_codex, "gemini": read_gemini}
    for name in args.tools.split(","):
        result["tools"][name.strip()] = readers[name.strip()]()
    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, "%s.json" % label)
    with open(path, "w") as handle:
        json.dump(result, handle, separators=(",", ":"))
    print("Wrote %s (%.0f KB), %d" % (path, os.path.getsize(path) / 1024, YEAR))
    for name, data in result["tools"].items():
        tokens = sum(sum(row[2:7]) for row in data["usage_daily"])
        days = sorted({local_date(p["at"]) for p in data["prompts"]})
        print("  %-7s %6d prompts  %8.1fM tokens in the logs  %s" % (
            name, sum(1 for p in data["prompts"] if not p.get("cmd")), tokens / 1e6,
            "%s to %s" % (days[0], days[-1]) if days else "nothing found for %d" % YEAR))
    cache = (result["tools"].get("claude") or {}).get("stats_cache")
    if cache:
        print("  Claude Code's own totals (stats-cache.json) cover %s to %s" % ((cache["first"] or "?")[:10], cache["through"]))


if __name__ == "__main__":
    sys.exit(main())
