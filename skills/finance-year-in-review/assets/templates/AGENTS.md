# Money review folder

This folder holds one household's private money review for one year. Use the `finance-year-in-review` skill. If the skill is not loaded, find its `SKILL.md` and read that first. Its engine is `scripts/fyr.py` inside the skill folder.

## Pick up where we left off

1. Read `STATUS.md`, including the notes at the bottom.
2. Run `python3 <skill folder>/scripts/fyr.py status --home .` and tell the person the next step in one or two sentences.
3. Before you stop for the day, add open questions and decisions under Notes in `STATUS.md`.

## House rules

- Never delete or overwrite anything in `inbox/`. Those are the originals.
- Do not print whole files from `inbox/` into the chat. Use `scan` and `unsorted`, which mask numbers and show totals.
- Never ask for passwords, full account numbers or Social Security numbers, and never write them down.
- Do not edit `transactions.csv` rows that came from `inbox/`. Put corrections in `data/rules.csv` and run `import` again.
- Never type a dollar amount or percentage into `page.html`. Use placeholders.
- Do not send anything in this folder to a website, connector or other service.
- `index.html` is finished only when `build` says so. Say plainly what is Unverified or Estimated.
