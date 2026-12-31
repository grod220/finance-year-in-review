# Collecting the records

Start with balances. A person can finish the first report in one sitting with only year-end statements.

## Ask about each of these

Read the list aloud, one group at a time. People forget the last four most often.

- Checking, savings, CDs, cash at home
- Credit cards, store cards, car loans, mortgage, home equity line, money owed to family
- Brokerage accounts, savings bonds, shares held directly
- IRAs, Roth IRAs, 401(k), 403(b) and 457 plans, old workplace plans, annuities
- Health savings accounts, 529 plans
- Home, land, vehicles, anything else worth listing
- Small businesses and rentals
- Accounts opened or closed during the year
- Tax owed for this year that is not paid yet

Leave a pension or Social Security benefit off the balance sheet. It is income, not something with a balance.

## The two tables for stop 1

`accounts.csv` has one row per account. Use plain ids such as `checking_01`, never an account number.

| Column | Meaning |
| --- | --- |
| `account` | The id used everywhere else |
| `label` | The name people see on the report |
| `scope` | `household` or `business` |
| `tracking` | `transactions` if you will import every row, `valued` if you only have balances, as with most investments and property |

`balances.csv` has one row per account per date.

| Column | Meaning |
| --- | --- |
| `date` | Year-end, as `2025-12-31` |
| `owner` | A first name, or `Joint` |
| `kind` | `cash`, `taxable`, `pretax`, `annuity`, `roth`, `hsa`, `education`, `property`, `vehicle`, `other`, `card`, `loan`, `mortgage` or `clearing` |
| `currency` | The same for every row. Convert foreign accounts first and note the rate in `source` |
| `value` | Debts are negative, belongings are positive |
| `standing` | See below |
| `source` | Where it came from. Never blank |

Standings, from strongest to weakest, are `Matched` (two separate records agree), `Observed` (read from one record), `Calculated` (worked out from other records), `Estimated` (a reasoned estimate) and `Rough` (a memory or guess).

If a card was overpaid, its balance can be positive. Write `credit balance` in the source. If a bank account was overdrawn, write `overdrawn`.

## Downloads for stop 2

Ask for CSV files covering January 1 to December 31 for each bank account and card. Banks often keep only 12 to 24 months online, so fetch early in the year. Last year's file too gives a comparison. A PDF works for reading a balance, but not for a year of transactions.

Year-end papers worth having are SSA-1099, 1099-R, W-2 or last pay stub, 1098, 1099-INT, 1099-DIV and the December statement for each investment account. Ask the person to read out the one box you need instead of opening the whole form.

## Mapping a download

`scan --write-map` drafts `data/imports.json`. Settle each `CONFIRM`.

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
- Use `legs` for benefit and pay statements. See the gross pay section of accounting.md.
- Overlapping files for one account are safe. A row found in both is counted once. Two identical rows inside one file are both kept.
