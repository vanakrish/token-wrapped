# For agents

If someone gave you this repo's link and asked for their Token Wrapped, follow [PROMPT.md](PROMPT.md) from the top. This page covers how the kit works.

`collect.py` reads local logs and writes `data/<label>.json`. `build.py` merges everything in `data/`, writes `report.json`, and fills `design/template.html` to make `token-wrapped.html`. `images.py` saves the slides with a headless browser.

- Edit `design/template.html`, never the built HTML. Titles are worked out from the numbers, so don't type numbers into the template.
- Changed the counting in `collect.py`? Collect again on every computer, or the parts won't match.
- `models.json` holds prices and launch times. `build.py` prints a warning for any model it can't price.
- To see one slide, open `token-wrapped.html?still&only=cost`. To try a change without real logs, use `python3 demo.py light --out data` in a copy of the folder.

## Counting rules that are easy to break

- Claude Code writes one line per content block and repeats the token usage on each. Count each request once.
- `stats-cache.json` outlives deleted logs, but older versions count every block. `report.py` measures how much it over-counts on that computer and scales it back.
- Codex's token counter is a running total for the session. Only the increases count, and copied sessions repeat old rows.
- Resumed sessions repeat old prompts. Each one counts once.
- Prompts sent while Claude is still working are stored as attachments, not as user messages.
- Scheduled runs, scripts and messages between agents are not prompts. App controls such as `/exit` aren't either, but a command that starts work is.
- A day starts at 6 AM. An agent run longer than three hours is left out, because it may be waiting for an answer.
- Missing logs are not zero use. Months without logs are left out of the token slides and the slide says so.
