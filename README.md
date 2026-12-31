# Finance year in review

This is a skill for an AI agent that can read files on your computer, such as Claude Code, Codex or Antigravity. Give it whatever financial records you already have, including PDF statements, Excel files, CSV downloads, screenshots of paper forms or numbers you read out loud. The agent briefs you on everything to gather, adapts to whatever formats you provide, checks the arithmetic, and builds one offline web page showing what you own, what came in, where it went and how sure you can be of each number.

It was written so that a retired parent can use it, and it works for a household with paychecks too. To see a finished one, open [`examples/retired-household/index.html`](examples/retired-household/index.html). The people in it are invented.

## Before you start, who sees what

**On your computer.** Your downloads, the tables and the finished report all stay in one folder. The scripts never use the internet. The report is a single file that is blocked from making network requests, so opening it sends nothing anywhere.

**With the AI company.** Anything the agent reads or prints in the chat goes to the company that runs the model, under that company's privacy terms. That is how these agents work, and this skill cannot change it. What it can do is keep that amount small. The scripts read your full statements on your computer and show the agent file names, column names, dates, counts, totals and a couple of sample rows with long numbers hidden. You can leave the samples out with `scan --no-samples`. Names of shops, account nicknames and balances will still be seen.

**Never needed.** The agent should not ask for passwords, Social Security numbers or full account numbers. If a PDF shows one, type the balance yourself instead of handing over the file.

Keep your folder off shared drives and out of any git repository. The `doctor` command warns you about both.

## Getting started

You need Python 3.9 or newer, and nothing else. Many Macs and Linux computers already have it. On Windows, get it from python.org.

1. Download this repository (or install the skill folder below).
2. Open your AI agent and paste this, with the real location filled in if you did not install the skill globally.

```text
Read skills/finance-year-in-review/SKILL.md in <where I saved the repository>.
Help me make a review of my money for 2025. Start with step one only.
```

You do not need to create a folder first. The assistant checks the folder you opened it in, recommends a fresh private folder outside cloud sync and Git (such as `Money 2025` in your home folder) if needed, asks where you want it to live, and creates it for you.

If your agent supports installed skills, copy `skills/finance-year-in-review` into its skills folder and ask for a year in review:

| Agent | Personal skills folder |
| --- | --- |
| Claude Code | `~/.claude/skills/finance-year-in-review` |
| Codex | `~/.agents/skills/finance-year-in-review` |
| Antigravity | `~/.agents/skills/finance-year-in-review` (or `~/.gemini/config/skills/finance-year-in-review`) |

**macOS / Linux:**
```bash
mkdir -p ~/.agents/skills && cp -R skills/finance-year-in-review ~/.agents/skills/
mkdir -p ~/.claude/skills && cp -R skills/finance-year-in-review ~/.claude/skills/
```

**Windows (PowerShell):**
```powershell
New-Item -ItemType Directory -Force "$HOME\.agents\skills" | Out-Null
Copy-Item -Recurse -Force ".\skills\finance-year-in-review" "$HOME\.agents\skills\"

# Claude Code on Windows
New-Item -ItemType Directory -Force "$HOME\.claude\skills" | Out-Null
Copy-Item -Recurse -Force ".\skills\finance-year-in-review" "$HOME\.claude\skills\"
```

## You can stop at three points

Each one ends with a finished report, so there is no need to do it all.

| Stop | What you need | What you get |
| --- | --- | --- |
| 1. What we own and owe | Year-end balances (PDFs, statements, screenshots or typed numbers) | Net worth, how easily each part can be used, and taxes coming due |
| 2. Money in and out | A year of activity from each bank and card (CSV, Excel, PDF, OFX or statement summaries) | Where the money came from, where it went, and what changed |
| 3. The full review | Investment statements, tax/benefit forms and a few facts | Retirement income, required withdrawals, a survivor view, a poor-years test and an optional health check |

Come back whenever you like. `STATUS.md` in your folder remembers where you were. Next January, `rollover` starts a new folder from this year's closing balances.

## Why you can trust it, and where you should not

- Every account is tied out by itself, to the cent, before anything is added together. Two mistakes that cancel out still get caught.
- A second calculation, written separately, has to agree with the first.
- The words on the page cannot contain a typed amount. Every number is filled in from your data, and a missing one stops the build.
- What is unknown is shown as `Untraced` or `Not sorted yet`, never guessed.
- `audit.md` marks each check as Pass, Fail, Unverified, Estimated or Not applicable. It also gives you five numbers to look up on paper.

The checks can prove that the numbers agree with each other. They cannot tell you that a statement is missing altogether, or that a shop was put under the wrong heading. That is why the last step is yours. This is a record of your year, not financial, tax or legal advice.

## For people who like the details

```text
skills/finance-year-in-review/
  SKILL.md        what the agent follows
  references/     short guides it opens when needed
  scripts/        the engine, fyr.py and fyrlib/
  assets/         page style, charts, page text, limits and blank tables
examples/         a fictional retired household, and the script that builds it
tests/            the example build, planted errors and chart checks
```

The commands are `doctor`, `init`, `scan`, `import`, `unsorted`, `check`, `build`, `audit`, `status` and `rollover`. Run `python3 skills/finance-year-in-review/scripts/fyr.py --help` to see them.

```bash
python3 -m unittest discover -s tests
python3 examples/make_retired_household.py --replace
```

The chart tests use Node if you have it and are skipped if you do not.

One review uses one currency, and it follows United States account types and tax rules. The balance sheet and spending parts work anywhere.

MIT license.
