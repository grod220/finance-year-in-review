# Collecting the records

Give the user a clear, comprehensive brief of what information makes a complete review, while making clear they do **not** need everything in one sitting or in one specific file format. Accept whatever they already have: PDF statements, Excel spreadsheets, CSV downloads, Quicken/OFX/QFX exports, screenshots or photos of portals and paper letters, or numbers read aloud.

When a user is about to download fresh files and has a choice, CSVs are fastest to tie out. When they already have PDFs, spreadsheets, or paper statements, work from those instead of sending them back to download another format.

## Comprehensive brief: what to look for

Share this full picture up front (tailored to whether they are retired or working) so they know everything that belongs in a complete year-in-review, then gather it one group at a time. People forget the last four most often.

### 1. Year-end balances (for Stop 1: What we own and owe)
- Checking, savings, high-yield savings, CDs, cash at home
- Credit cards, store cards, auto loans, mortgages, HELOCs, personal or family loans
- Brokerage accounts, treasury/savings bonds, directly held shares
- Retirement plans: Traditional IRA, Roth IRA, 401(k), 403(b), 457, old workplace plans, annuities
- Health savings accounts (HSA) and education plans (529)
- Major property: home, land, vehicles, other significant assets
- Side businesses, consulting accounts, or rental properties
- Accounts opened or closed during the year (note the zero balance at the other end)
- Unpaid taxes still owed for the review year

Leave a defined-benefit pension or Social Security benefit off the balance sheet. Those are income streams, not account balances.

### 2. Full-year activity (for Stop 2: Money in and out)
- Full-year transaction history (Jan 1 to Dec 31, plus prior year if available for comparison) for checking, savings, credit cards, and payment apps
- Year-end income and tax forms: W-2 or final pay stubs, SSA-1099 (showing gross benefit, Medicare premiums, and tax withheld), 1099-R (distinguishing distributions, rollovers, and Roth conversions), pension statements, 1099-INT/DIV/B, and Form 1098 (mortgage interest)
- Work or insurance reimbursement records (employer expense payouts, health/dental insurance claim repayments)

### 3. Deeper context (for Stop 3: Full review)
- Year-end investment statements with holdings or asset-class breakdowns
- Retirement details (if applicable): Required Minimum Distribution (RMD) notices or custodian worksheets, pension survivor percentages, Medicare/health premiums, and planned annual withdrawal
- Most recent filed tax return (for carryovers, estimated tax schedules, or prior-year refunds)

## Handling any file format flexibly

Never turn away a user's file because it is not a CSV. Adapt to what is in `inbox/` or shared in chat:

| What the user provides | What the agent does |
| --- | --- |
| **CSV, TSV, or delimited text** | Run `scan --write-map`, confirm `data/imports.json`, and run `import`. |
| **Excel (`.xlsx` / `.xls`)** | Convert sheets locally into clean CSVs for `import` (or extract balances directly), keeping the original file untouched in `inbox/`. |
| **PDF statements (digital or scanned)** | Read balances, summary boxes, or transaction tables locally (using available PDF/document tools or local extraction). For transaction PDFs, normalize extracted rows into a clean CSV for `import` and verify against the statement's printed opening and closing balances. |
| **Screenshots or photos of paper/apps** | Read the image directly, transcribe balances or key tax-form boxes into `data/` tables, cite the filename in `source`, and confirm the transcribed figures with the user. |
| **Quicken / OFX / QFX / QBO exports** | Parse transaction entries locally into a clean CSV for `import`. |
| **Typed or spoken numbers** | Record them directly in `data/balances.csv`, `data/facts.csv`, or `data/taxes.csv` with the honest `standing` (`Observed`, `Estimated`, or `Rough`). |

If a credit card statement closes mid-month (no Dec 31 statement), take the two statements bracketing Dec 31 and roll the balance using posted activity.

## The two tables for Stop 1

`accounts.csv` has one row per account. Use plain ids such as `checking_01`, never an account number.

| Column | Meaning |
| --- | --- |
| `account` | The id used everywhere else |
| `label` | The name people see on the report |
| `scope` | `household` or `business` |
| `tracking` | `transactions` for bank accounts, cards, and clearing accounts; `valued` for investments, property, or loans tracked mainly by balance |

`balances.csv` has one row per account per date.

| Column | Meaning |
| --- | --- |
| `date` | Year-end, as `2025-12-31` |
| `owner` | A first name, or `Joint` |
| `kind` | `cash`, `taxable`, `pretax`, `annuity`, `roth`, `hsa`, `education`, `property`, `vehicle`, `other`, `card`, `loan`, `mortgage` or `clearing` |
| `currency` | The same for every row. Convert foreign accounts first and note the rate in `source` |
| `value` | Debts are negative, belongings are positive |
| `standing` | `Matched` (two records agree), `Observed` (one record), `Calculated` (rolled from ledger), `Estimated` (reasoned estimate), or `Rough` (memory/guess) |
| `source` | Where it came from. Never blank |

If a card was overpaid, its balance can be positive; write `credit balance` in `source`. If a bank account was overdrawn, write `overdrawn`.

## Mapping tabular downloads for `import`

For CSV/TSV files (or CSVs you converted from Excel, PDF, or OFX), `scan --write-map` drafts `data/imports.json`. Settle each `CONFIRM`.

```json
{"files": [
  {"file": "bank.csv", "account": "checking_01", "skip_rows": 3,
   "date": "Posted Date", "date_format": "%m/%d/%Y",
   "description": ["Description"], "amount": "Amount", "sign": "as_is",
   "skip_if": {"Status": ["Pending"]}},
  {"file": "bank (1).csv", "ignore": true}
]}
```

- Use the posted date, not the purchase date, so the year ties to the statement.
- Set `sign` to `flip` when a card shows purchases as positive. If you choose wrong, the tie-out says so.
- Use `debit` and `credit` in place of `amount` when a file has two columns.
- Set `"header": false` for headerless exports (`col1`, `col2`, ...).
- Use `legs` for benefit and pay statements. See the gross pay section of `accounting.md`.
- Overlapping files for one account are safe. A row found in both is counted once. Two identical rows inside one file are both kept.
