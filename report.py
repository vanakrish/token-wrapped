#!/usr/bin/env python3
"""Merge the exports in data/ into one set of numbers: report.json. Used by build.py.

Follows T3 Code Wrapped's rules where they apply: a day starts at 6 AM, prompts in one
thread under two seconds apart count once, app controls such as /exit are not prompts, and
an agent run longer than three hours does not count as work.
"""
import bisect
import collections
import datetime as dt
import json
import math
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "models.json")) as handle:
    MODELS = json.load(handle)["models"]
PRICES = {name: m["price"] for name, m in MODELS.items() if m.get("price")}
LAUNCHED = {name: m["launched"][:10] for name, m in MODELS.items() if m.get("launched")}
LAUNCH_HOUR = {name: m["launched"] for name, m in MODELS.items() if "T" in m.get("launched", "")}
FIVE_MINUTE = {"claude-opus-4-5", "claude-opus-4-6", "claude-opus-4-7", "claude-sonnet-4-5", "claude-sonnet-4-6", "claude-haiku-4-5"}
YEAR = 0  # set from the exports


def when(seconds):
    return dt.datetime.fromtimestamp(seconds)


def day_of(seconds):  # a day starts at 6 AM; nothing falls before January 1
    return max((when(seconds) - dt.timedelta(hours=6)).date().isoformat(), "%d-01-01" % YEAR)


def family(model):
    """claude-opus-4-8 -> Opus, gpt-5.5 -> GPT"""
    match = re.match(r"claude-([a-z]+)-", model)
    return match[1].title() if match else "Gemini" if model.startswith("gemini") else "GPT" if re.match(r"gpt|codex|o\d", model) else "Other"


def eras(name):
    """The launches of one model family, oldest first."""
    return sorted((day, model) for model, day in LAUNCHED.items() if family(model) == name)


def usd(model, tokens):
    price = PRICES.get(model)
    return sum(t * p for t, p in zip(tokens, price)) / 1e6 if price else 0.0


def nice(model):
    match = re.match(r"claude-(\w+)-([\d-]+)$", model)
    if match:
        return "%s %s" % (match[1].title(), match[2].replace("-", "."))
    if model == "other":
        return "Other"
    if re.match(r"o\d|codex", model):  # keeps every OpenAI name starting with the same word
        model = "gpt-" + model
    return " ".join("GPT" if word == "gpt" else word.title() for word in model.replace("-preview", "").split("-"))


def peak(spans):
    best = now = at = 0
    for moment, change in sorted([(a, 1) for _, a, b, _ in spans] + [(b, -1) for _, a, b, _ in spans]):
        now += change
        if now > best:
            best, at = now, moment
    return best, at


def cached_tokens(cache, blocks, logged, hour_share):
    """What stats-cache knows beyond the transcripts -> [(day, model, tokens5, dated)].

    The cache counts every content block; block_ratio scales it back to one count per message.
    `logged` is the same per-block total for the transcripts still on disk, so where a day has
    both, only the part of the cache whose transcripts are gone is added."""
    raw = {key: row[0] for key, row in logged.items()}
    once = {key: row[1] for key, row in logged.items()}
    totals = collections.Counter()
    for day, model, total in cache["daily_tokens"]:
        totals[(day, model)] += total
    near = lambda side: sum(1 for key, total in totals.items() if side.get(key) and abs(total / side[key] - 1) < .02)
    # Newer versions of Claude Code already count each request once. Days that have both show which kind this is.
    counts_once = near(once) > near(raw)
    basis = once if counts_once else raw
    kept = collections.Counter()
    for (_, model), total in basis.items():
        kept[model] += total
    # Calibrate on the models whose transcripts are mostly gone: those are the ones being scaled.
    early = [b for b in blocks if b["raw"] > 1e6 and kept[b["m"]] < sum(cache["models"].get(b["m"], [0])) / 2]
    ratio = 1 if counts_once else sum(b["raw"] for b in early) / sum(b["deduped"] for b in early) if early else 2.33
    draws, spread = random.Random(1), []
    for _ in range(2000 if early and not counts_once else 0):  # how much the ratio moves if other sessions had survived
        pick = draws.choices(early, k=len(early))
        spread.append(sum(b["raw"] for b in pick) / sum(b["deduped"] for b in pick))
    spread = sorted(spread) or ([1] * 40 if counts_once else [1.96] * 20 + [2.34] * 20)
    band = (ratio / spread[int(len(spread) * .975) - 1], ratio / spread[int(len(spread) * .025)])
    messages = {d: n for d, n, _ in cache["daily_activity"]}
    dated = collections.defaultdict(dict)
    for day, model, total in cache["daily_tokens"]:
        dated[model][day] = dated[model].get(day, 0) + total
    log_starts = min([d for days in dated.values() for d in days] or ["9999"])
    rows = []
    for model, (inp, out, read, write) in cache["models"].items():
        lifetime = inp + out + read + write
        if not lifetime:
            continue
        # The cache does not say how long a prompt was kept. Models up to Opus 4.7 used the 5 minute kind (their cost
        # matches Claude Code's own records exactly); later ones are split as in the transcripts that are left.
        hour = 0 if model in FIVE_MINUTE else hour_share.get(model, 0)
        mix = [x / lifetime / ratio for x in (inp, out, read, write * (1 - hour), write * hour)]
        for day, total in dated[model].items():
            gone = max(total - basis.get((day, model), 0), 0)
            if gone:
                rows.append((day, model, [gone * m for m in mix], True))
        left = lifetime - sum(dated[model].values())
        start = LAUNCHED.get(model, "2025-01-01")
        follow = [d for d, m in eras("Opus") if d > start]
        end = follow[0] if "opus" in model and follow else log_starts
        window = {d: n for d, n in messages.items() if start <= d < min(end, log_starts)}
        weight = sum(window.values())
        for day, count in window.items():
            rows.append((day, model, [left * m * count / weight for m in mix], False))
    return rows, ratio, band


def busiest_break(prompts, runs):
    """The break of 3 to 16 hours between two prompts in which agents worked the most (T3's rule)."""
    best = None
    for a, b in zip(prompts, prompts[1:]):
        length = (b["at"] - a["at"]) / 3600
        if not 3 <= length <= 16:
            continue
        inside = [[max(s[1], a["at"]), min(s[2], b["at"])] for s in runs if s[2] > a["at"] and s[1] < b["at"]]
        hours = sum(y - x for x, y in inside) / 3600
        if hours > length and hours > (best or {"hours": 0})["hours"]:
            best = {"from": a["at"], "to": b["at"], "hours": hours, "spans": inside}
    return best


def day_curve(times):
    """Prompts over the clock, minute by minute and smoothed, with the peaks read off the same line."""
    minutes = [0] * 1440
    for t in times:
        moment = when(t)
        minutes[moment.hour * 60 + moment.minute] += 1
    weights = [math.exp(-(d / 30) ** 2 / 2) for d in range(-90, 91)]
    line = [sum(w * minutes[(m + d) % 1440] for w, d in zip(weights, range(-90, 91))) for m in range(1440)]
    first = max(range(1440), key=line.__getitem__)
    apart = lambda m: min((m - first) % 1440, (first - m) % 1440)
    tops = [m for m in range(1440) if apart(m) > 240 and line[m] >= line[first] * .85 and line[m] == max(line[(m + d) % 1440] for d in range(-60, 61))]
    peaks = [first] + sorted(tops, key=lambda m: -line[m])[:1]
    return {"line": [round(line[m] / line[first], 4) for m in range(0, 1440, 10)], "peaks": [[m, round(line[m] / line[first], 4)] for m in peaks]}


def main(paths, owner=""):
    global YEAR
    exports = [json.load(open(path)) for path in paths]
    if len({(e["format"], e["year"]) for e in exports}) > 1:
        sys.exit("The exports are for different years, or come from different versions of collect.py. Run collect.py again on each computer.")
    YEAR = exports[0]["year"]
    first_day = "%d-01-01" % YEAR
    prompts, spans, tokens, tools, usage = [], [], [], collections.Counter(), []
    notes, handoffs, seen, words, unsure = {}, 0, set(), 0, [0, 0]
    every = [(export, tool, data) for export in exports for tool, data in export["tools"].items()]
    for export, tool, data in every:
        for p in data["prompts"]:
            key = (p["s"], round(p["at"]))
            if key not in seen:
                seen.add(key)
                prompts.append(dict(p, tool=tool))
        spans += [tuple(s) for s in data["spans"]]
        tools.update(data.get("tools") or {})
        cache = data.get("stats_cache")
        if cache and cache["models"]:
            logged = {(r[0], r[1]): (r[8], sum(r[2:7])) for r in data["usage_daily"]}
            wrote = collections.defaultdict(lambda: [0, 0])
            for r in data["usage_daily"]:
                wrote[r[1]][0] += r[6]
                wrote[r[1]][1] += r[5] + r[6]
            rows, ratio, band = cached_tokens(cache, data["block_ratio"], logged, {m: a / b for m, (a, b) in wrote.items() if b})
            rows = [r for r in rows if first_day <= r[0] <= "%d-12-31" % YEAR]
            scaled = sum(sum(t) for _, _, t, _ in rows)
            unsure[0] += scaled * (band[0] - 1)
            unsure[1] += scaled * (band[1] - 1)
            notes[export["label"]] = {"block_ratio": round(ratio, 2), "cache_through": cache["through"]}
            tokens += rows
        tokens += [(r[0], r[1], r[2:7], True) for r in data["usage_daily"]]
        handoffs += len(data.get("agent_launches") or [])
    sessions = [{p["s"] for data in e["tools"].values() for p in data["prompts"]} for e in exports]
    if sum(map(len, sessions)) > len(set().union(*sessions)):
        print("WARNING: some sessions are in more than one export, so their tokens count twice. Was one computer exported twice?")
    if not any(not p.get("cmd") for p in prompts):
        sys.exit("No prompts found for %d. Was the right year and tool chosen?" % YEAR)
    prompts.sort(key=lambda p: p["at"])
    last, typed = {}, []
    for p in prompts:
        if p.get("cmd"):
            continue
        gap = p["at"] - last.get(p["s"], 0)
        last[p["s"]] = p["at"]
        if gap >= 2:
            typed.append(p)
            words += p["words"]
    days = collections.Counter(day_of(p["at"]) for p in typed)
    hours = collections.Counter(when(p["at"]).hour for p in typed)
    threads = collections.Counter(p["s"] for p in typed)
    dates = sorted(dt.date.fromisoformat(d) for d in days)
    streak = run = 1
    for a, b in zip(dates, dates[1:]):
        run = run + 1 if (b - a).days == 1 else 1
        streak = max(streak, run)
    month_tokens = collections.defaultdict(collections.Counter)
    model_tokens, model_usd, day_model, by_family = (collections.Counter(), collections.Counter(),
                                                  collections.defaultdict(collections.Counter), collections.Counter())
    guessed, unpriced = 0, collections.Counter()
    for day, model, five, known in tokens:
        total = sum(five)
        month_tokens[day[:7]][family(model)] += total
        by_family[family(model)] += total
        model_tokens[model] += total
        model_usd[model] += usd(model, five)
        guessed += 0 if known else total
        if model not in PRICES:
            unpriced[model] += total
        if known:
            day_model[day][model] += total
    main_days, inferred = collections.Counter(), 0
    day_family, week_hours = collections.defaultdict(collections.Counter), [[0] * 24 for _ in range(7)]
    for day, model, five, _ in tokens:
        day_family[day][family(model)] += sum(five)
    for p in typed:  # weekday by the 6 AM rule, so 1 AM on Tuesday is still Monday night
        week_hours[dt.date.fromisoformat(day_of(p["at"])).weekday()][when(p["at"]).hour] += 1
    group = {"Bash": "Commands", "Read": "Files read", "Write": "Files written", "MCP": "Connected apps",
             "Edit": "Files written", "MultiEdit": "Files written", "NotebookEdit": "Files written",
             "WebSearch": "Web lookups", "WebFetch": "Web lookups"}
    actions = collections.Counter()
    for name, n in tools.items():
        actions[group.get(name, "Other")] += n
    timeline = []
    # A day whose logs are gone gets the newest model, at the time, of the Claude family this person uses most.
    mine = [name for name, _ in by_family.most_common() if eras(name)]
    line = eras(mine[0]) if mine else []
    for day in sorted(days):
        known = bool(day_model.get(day))
        if not known and (not line or day < line[0][0]):
            continue
        model = day_model[day].most_common(1)[0][0] if known else line[bisect.bisect(line, (day, "~")) - 1][1]
        main_days[model] += 1
        inferred += not known
        timeline.append([day, nice(model), int(known)])
    first_use = {}
    for day in sorted(day_model):
        for model in day_model[day]:
            first_use.setdefault(model, day)
    runs = [s for s in spans if s[2] - s[1] <= 3 * 3600]
    work = collections.Counter()
    for _, a, b, _ in runs:
        work[day_of(a)] += (b - a) / 3600
    workday = None  # the busiest day hour by hour, from 6 AM, with the times of the prompts sent in it
    if work:
        top_day = work.most_common(1)[0][0]
        six = dt.datetime.fromisoformat(top_day + "T06:00:00+00:00").timestamp() - exports[0]["utc_offset_minutes"] * 60
        workday = {"from": six, "spans": [[a, b] for _, a, b, _ in runs if day_of(a) == top_day], "prompts": [p["at"] for p in typed if day_of(p["at"]) == top_day]}
    sessions_only = [s for s in runs if not s[3]]
    tried = {}
    # The day from which tokens have dates of their own. Before it, a model may have been used without a trace.
    estimated_until = max([d for d, _, _, known in tokens if not known], default=None)
    logs_from = estimated_until or (min(day_model) if day_model else "9999")
    pairs = collections.Counter()
    for export in exports:
        parts = list(export["tools"].values())
        for model, at in [pair for data in parts for pair in (data.get("first_use") or {}).items()]:
            if model in LAUNCH_HOUR:
                launch = dt.datetime.fromisoformat(LAUNCH_HOUR[model] + ":00:00+00:00").timestamp()
                if at >= launch and LAUNCHED[model] > logs_from:
                    tried[model] = min(tried.get(model, 1e9), (at - launch) / 3600)
        asked = collections.defaultdict(list)
        for p in [p for data in parts for p in data["prompts"]]:
            if p["m"]:
                asked[p["s"]].append((p["at"], p["m"]))
        for session, at, model in [h for data in parts for h in data.get("helpers") or []]:
            before = [m for t, m in sorted(asked[session]) if t <= at]
            if before:
                pairs[(nice(before[-1]), nice(model))] += 1
    longest = threads.most_common(1)[0][0]
    long_days = collections.Counter(day_of(p["at"]) for p in typed if p["s"] == longest)
    month_days, month_prompts = collections.Counter(d[:7] for d in days), collections.Counter()
    for p in typed:
        month_prompts[day_of(p["at"])[:7]] += 1
    most, most_at = peak(runs)
    alone, alone_at = peak(sessions_only)
    big_day, big_count = days.most_common(1)[0]
    total = sum(model_tokens.values())
    report = {
        "year": YEAR, "name": owner, "exports_merged": len(exports), "tools_used": sorted({p["tool"] for p in typed}), "calibration": notes,
        "prompts": len(typed), "of_which_own_commands": sum(1 for p in typed if p.get("skill")),
        "app_controls_not_counted": sum(1 for p in prompts if p.get("cmd")), "words_typed": words,
        "prompts_by_month": dict(sorted(collections.Counter(day_of(p["at"])[:7] for p in typed).items())),
        "started": min([data.get("started") or "9999" for _, _, data in every] + [min(days)]),
        "active_days": len(days), "longest_streak_days": streak, "threads": len(threads),
        "busiest_day": [big_day, big_count], "most_prompts_in_one_thread": threads.most_common(1)[0][1],
        "busiest_hour": hours.most_common(1)[0][0], "hours": [hours[h] for h in range(24)],
        "day_curve": day_curve([p["at"] for p in typed]),
        "after_midnight": sum(hours[h] for h in range(5)),
        "after_midnight_share": round(sum(hours[h] for h in range(5)) / len(typed), 3),
        "early_share": round(sum(hours[h] for h in range(5, 9)) / len(typed), 3),
        "weekend_share": round(sum(n for d, n in days.items() if dt.date.fromisoformat(d).weekday() > 4) / len(typed), 3),
        "tokens_total": round(total), "tokens_range": [round(total + u) for u in unsure],
        "utc_offset_minutes": exports[0]["utc_offset_minutes"], "tokens_placed_in_month_by_estimate": round(guessed),
        "tokens_by_month": {m: {k: round(v) for k, v in c.items()} for m, c in sorted(month_tokens.items())},
        "tokens_by_family": {k: round(v) for k, v in by_family.most_common()},
        "tokens_by_model": {nice(k): round(v) for k, v in model_tokens.most_common()},
        "tokens_placed_by_estimate_until": estimated_until,
        "models_without_a_price": {m: round(v) for m, v in unpriced.most_common() if m != "other" and v},
        "api_price_usd": round(sum(model_usd.values())),
        "api_price_by_model": {nice(k): round(v) for k, v in model_usd.most_common() if v >= 1},
        "main_model_days": {nice(k): v for k, v in main_days.most_common()}, "main_model_days_inferred": inferred,
        "first_use_of_new_models": {nice(m): {"launched": LAUNCHED[m], "first_seen": d} for m, d in first_use.items()
                                    if LAUNCHED.get(m, "") > logs_from},
        "helpers_at_once": peak([s for s in runs if s[3]])[0],
        "peak_moment": {"on": day_of(most_at) if most else None,
                        "main": sum(1 for r in runs if not r[3] and r[1] <= most_at < r[2]),
                        "helpers": sum(1 for r in runs if r[3] and r[1] <= most_at < r[2])},
        "agents_at_once": {"with_subagents": most, "on": when(most_at).isoformat() if most else None,
                           "sessions_only": alone, "sessions_on": when(alone_at).isoformat() if alone else None},
        "most_agent_hours_in_one_day": [work.most_common(1)[0][0], round(work.most_common(1)[0][1], 1)] if work else None,
        "busiest_work_day": workday,
        "agent_hours_logged": round(sum(work.values())),
        "subagents_launched": handoffs, "tool_calls": dict(tools.most_common(12)),
        "hours_to_try": {nice(m): round(h, 1) for m, h in sorted(tried.items(), key=lambda x: x[1])},
        "model_handoffs": [[a, b, n] for (a, b), n in pairs.most_common()],
        "away": busiest_break(typed, runs),
        "longest_thread_days": sorted(long_days.items()),
        "months": [{"month": m, "prompts": n, "days": month_days[m],
                    "token_days": sum(1 for d in days if d[:7] == m and sum(day_family[d].values())),
                    "families": {k: round(v) for k, v in month_tokens[m].items()},
                    "tokens": round(sum(month_tokens[m].values()))} for m, n in sorted(month_prompts.items())],
        "main_model_timeline": timeline, "week_hours": week_hours, "actions": dict(actions.most_common()),
        "tokens_by_day": [[d, round(sum(c.values())), c.most_common(1)[0][0]] for d, c in sorted(day_family.items()) if sum(c.values())],
        "daily": dict(sorted(days.items())),
    }
    with open(os.path.join(HERE, "report.json"), "w") as handle:
        json.dump(report, handle, indent=1)
    for key, value in report.items():
        if key not in ("daily", "main_model_timeline", "away", "tokens_by_day", "busiest_work_day", "day_curve", "week_hours", "hours", "longest_thread_days"):
            print("%s: %s" % (key, json.dumps(value)))
    if report["models_without_a_price"]:
        print("\nWARNING: no price in models.json for %s. Look each one up on the provider's own pricing page, add it, and build again."
              % ", ".join(report["models_without_a_price"]))
    return report


if __name__ == "__main__":
    main(sys.argv[1:] or sys.exit(__doc__))
