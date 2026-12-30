# Token Wrapped

Your year with Claude Code, Codex and Gemini CLI, as slides you can post. Made from the logs already on your computer. The scripts upload nothing.

![Krishna's Token Wrapped main card](docs/main-card.jpg)

## Make yours

**Agents:** if someone sent you here for their Token Wrapped, follow [PROMPT.md](PROMPT.md).

Open Claude Code, Codex, Gemini CLI or any coding agent on your computer and say:

```
Make my Token Wrapped by following https://github.com/vanakrish/token-wrapped
```

Or paste the whole of [PROMPT.md](PROMPT.md). You get up to 24 images and a PDF. See mine on [whyvanamali.com](https://whyvanamali.com/scratchpad/token-wrapped).

## Do it yourself

You need Python 3.9 or newer and Chrome, Edge, Brave or Chromium. There is nothing to install.

```
git clone https://github.com/vanakrish/token-wrapped.git
cd token-wrapped
python3 collect.py
python3 build.py --name Maya
python3 images.py
```

Used two computers? Run `python3 collect.py --label second` on the other one and copy its file from `data/` into yours. They are merged into one set of numbers.

## What it reads

| Tool | Where | Good to know |
|---|---|---|
| Claude Code | `~/.claude` | Deletes logs after 30 days by default. Typed prompts and token totals usually go back further, so the kit uses those too |
| Codex | `~/.codex` | Full session logs |
| Gemini CLI | `~/.gemini` | Saved chats |

The export holds times, counts, token totals and public model names. It never holds your prompts, replies, or file and project names. Open `data/this-computer.json` and check.

## What is an estimate

- **Cost** is what your tokens would have cost at API prices, not what you paid.
- **Tokens from deleted Claude Code logs** come from its own running totals. When a number is an estimate, the slide says so.
- **Helpers, actions and agent hours** count only the logs that are left, so the real numbers are higher.

It has been run on macOS. Windows and Linux are supported in the code but untested.

## Thanks

The idea, several counting rules and the model colours come from [T3 Code](https://github.com/pingdotgg/t3code)'s Wrapped 2026. [Coding Agent Wrapped](https://github.com/konaito/codingagentwrapped) by konaito showed that it could work outside T3 Code. Both are MIT licensed, and worth a look.

This is an independent project. It is not affiliated with or endorsed by T3 Code, Anthropic, OpenAI or Google. Their names and logos belong to them.

## Licence

[MIT](LICENSE). Notices for the parts that come from elsewhere are in [NOTICE.md](NOTICE.md).
