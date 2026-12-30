Make my Token Wrapped: a set of slides about my year with Claude Code, Codex and Gemini CLI, made from the logs already on this computer.

The finished kit is at https://github.com/vanakrish/token-wrapped. The counting, charts, design and image export are already worked out and tested there, so run it as it is and don't rebuild it. It needs Python 3.9 or newer and Chrome (Edge, Brave or Chromium also work). There is nothing else to install.

## Rules

- Everything stays on this computer. Don't upload, publish or commit my logs, the exports or the images.
- My history is read-only. Never change, move or delete anything in `~/.claude`, `~/.codex` or `~/.gemini`.
- Never print or repeat my prompts, or the names of my projects, files or clients.
- Every number on a slide comes from the scripts. Don't type one in, and don't round one up.

## Steps

1. Ask me these in one message, then carry on: my first name for the main card (or none), which of the three tools to include, and whether I also used another computer this year.
2. Clone the repo into a new `token-wrapped` folder, or download its ZIP if git isn't there. Read `collect.py` before you run it and tell me in one line what it reads and what it saves.
3. Run `python3 collect.py`. Add `--tools claude,codex` to leave one out, and `--year 2026` to pick a year. It writes `data/this-computer.json`, which holds times, counts and model names, and no text.
4. If I used another computer, tell me to run `python3 collect.py --label second` there and copy `data/second.json` into this `data` folder. Everything in the folder is merged into one set of numbers.
5. Run `python3 build.py --name MyName`. If it says a model has no price, look that model up on the provider's own pricing page, add it to `models.json`, and build again.
6. Run `python3 images.py`. It saves 4:5 images and one PDF in `images/`. For landscape and story sizes too, add `--shapes all`.
7. Look at every image yourself. If words are cut off or overlap, fix `design/template.html`, then build and save the images again.
8. Open the `images` folder for me. Give me one line on each slide, say which numbers are estimates, and say what is missing because older logs were already deleted.
9. Then ask whether I want to keep my logs for next year. Claude Code deletes them after 30 days unless `cleanupPeriodDays` in `~/.claude/settings.json` is higher. Change it only if I say yes.

On Windows, use `python` or `py` if `python3` isn't found.

## The slides

A slide hides itself when there isn't enough data for it, so I may get fewer than 24. That is expected. Don't fill the gaps.

1. Main card: the whole year on one image
2. Prompts: how many I sent, adding up day by day
3. Tokens: how many I used, month by month
4. Cost: what it would have cost at API prices
5. Tokens and cost: each model's share of both
6. Main model: the one I used on the most days
7. Model families: such as Opus or GPT, month by month
8. New models: how soon I tried each one after launch
9. Hours: when I prompt, and when I don't
10. Busiest slot: the weekday and hour I use most
11. Active days: the calendar, and my longest streak
12. Prompts a day: my average, month by month
13. Time of day: morning, afternoon, evening and night
14. Habit: late nights, early mornings, weekends or weekdays, whichever is truest for me
15. Helpers: how many agents my agents called in
16. Actions: commands run, files read, files written
17. Agent hours: the most work my agents did in one day
18. While away: the most they did while I was gone
19. One thread: my longest conversation
20. Growth: the first month next to the last
21. One prompt: how much work a single prompt sets off now
22. Biggest day: every day of the year around a circle
23. Half the year: how few days made up half of my tokens
24. Title: the one my year earned

## If something goes wrong

- Can't reach GitHub: ask me to download the ZIP from the link above. Don't write your own version from memory.
- A tool shows no prompts: I may not have used it this year, or its logs were deleted. Say so and carry on with the others.
- Cursor, web chats and phone apps aren't counted, because their logs aren't in these folders.
