#!/usr/bin/env python3
"""Invent a person's exports, to try the kit without anyone's history.

    python3 demo.py busy|light|codex|gemini --out FOLDER
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import random

from collect import YEAR

PEOPLE = {  # tools, first day with prompts, first day with token logs, prompts on a normal day, usual hours
    "busy": ({"claude": ["claude-opus-4-6", "claude-opus-5-5", "claude-fable-5-2"], "codex": ["gpt-5.4", "gpt-6.3-astra"], "gemini": ["gemini-3.1-pro-preview"]}, 5, 5, 45, (9, 23)),
    "light": ({"claude": ["claude-sonnet-5-5"]}, 200, 334, 7, (6, 11)),
    "codex": ({"codex": ["gpt-5.4", "gpt-6.2-sol"]}, 90, 90, 18, (10, 19)),
    "gemini": ({"gemini": ["gemini-3-flash-preview", "gemini-3.1-pro-preview"]}, 40, 40, 5, (18, 24)),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("person", choices=PEOPLE)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    tools, begin, logs, usual, (early, late) = PEOPLE[args.person]
    pick, start = random.Random(args.person), dt.datetime(YEAR, 1, 1)
    out = {"format": 1, "label": args.person, "year": YEAR, "exported": "", "token_columns": [], "tools": {},
           "utc_offset_minutes": int(dt.datetime.now().astimezone().utcoffset().total_seconds() // 60)}
    for tool, models in tools.items():
        prompts, spans, usage, helpers, first, calls = [], [], [], [], {}, 0
        for d in range(begin, 364):
            weekend = (start + dt.timedelta(d)).weekday() > 4
            if pick.random() < (.65 if weekend else .15):
                continue
            grow = (d / 364) ** 2 * 3 + .3
            model = models[min(len(models) - 1, int((d - begin) / (364 - begin) * len(models)))]
            thread, sent = hashlib.sha256(b"%d %s" % (d // 3, tool.encode())).hexdigest()[:12], max(1, int(pick.gauss(usual * min(grow, 1.6), usual / 4)))
            for _ in range(sent):
                at = (start + dt.timedelta(d, 3600 * pick.uniform(early, late))).timestamp()
                prompts.append({"s": thread, "at": round(at, 1), "m": model if d >= logs else None, "words": pick.randint(3, 60)})
                if d >= logs:
                    spans.append([thread, round(at), round(at + pick.uniform(40, 900) * grow), 0])
                    calls += pick.randint(1, 14)
                    if args.person == "busy" and pick.random() < .08:
                        for k in range(pick.randint(1, 5)):
                            helpers.append([thread, round(at) + 5 + k, "claude-haiku-5-5"])
                            spans.append([thread, round(at) + 5 + k, round(at + pick.uniform(300, 2500)), 1])
            if d >= logs:
                first.setdefault(model, round(at))
                read = int(sent * grow * pick.uniform(4e5, 1.6e6))
                usage.append([(start + dt.timedelta(d)).date().isoformat(), model, read // 40, read // 90, read, read // 30, 0, sent * 8, read])
        out["tools"][tool] = {"prompts": prompts, "spans": spans, "usage_daily": usage, "helpers": helpers, "first_use": first, "block_ratio": [],
                              "agent_launches": [h[1] for h in helpers], "tools": {"Bash": calls // 2, "Read": calls // 4, "Edit": calls // 6, "Other": calls // 12}}
    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, args.person + ".json")
    with open(path, "w") as handle:
        json.dump(out, handle)
    print("Wrote", path)


if __name__ == "__main__":
    main()
