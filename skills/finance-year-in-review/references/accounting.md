# Accounting and reconciliation

## One sign rule

Positive raises the account's balance. Negative lowers it. This holds for every account, including debts, whose balances are negative numbers.

| What happened | Account | Amount |
| --- | --- | --- |
| Paycheck arrives | checking_01 | 2000.00 |
| Groceries on a card | card_01 | -80.00 |
| Card payment leaves the bank | checking_01 | -500.00 |
| The same payment reaches the card | card_01 | 500.00 |
| Mortgage interest is added | mortgage_01 | -140.00 |

So for every account, opening balance plus all posted rows equals closing balance, to the cent. Each account is tested alone before anything is combined, because errors in two accounts can cancel out in a total.

## When an account does not tie

1. Read the hint in the check. It spots a flipped sign and a row equal to the gap.
2. Compare the first and last dates with the statement. A purchase made on December 30 and posted January 2 belongs to next year.
3. Look for a missing month, a fee, or interest that the download leaves out.
4. Halve the year. Compare the balance at the end of June, then keep halving to find the month.

Never add a balancing row. If the cause cannot be found on a cash or card account, leave the check failing and use `build --draft`, and explain the gap in Notes. Never switch a cash, card or clearing account to `valued`, because missing transactions would otherwise look like investment losses.

Investments and property are usually `valued`. Their change, apart from deposits and withdrawals, is treated as growth. That stays `Unverified` until you add the statement's own figure to `facts.csv` under the key `market_change:<account>`.

## What each row can be

Rules set the `flow`. It decides how a row is counted, and `purpose` is only its heading.

| Flow | Use it for |
| --- | --- |
| `income` | Money from outside, such as wages, benefits, pensions and interest |
| `spending` | Money that bought something. A refund uses the same purpose and lowers it |
| `tax` | Income tax paid or withheld, less refunds. Property tax is spending on the home |
| `reimbursement` | An insurer or employer paid you back. Give it the purpose it repaid |
| `transfer` | A move between your own accounts, including card payments, loan payments, IRA withdrawals, rollovers and Roth conversions |
| `business` | A business cost paid from a household account |
| `valuation` | Growth inside an account whose every row you import |
| `untraced` | Cash machines and checks nobody can place |
| `unsorted` | Not looked at yet. Anything without a rule lands here |

Good purposes are few and plain. Home, Food, Health, Car, Insurance, Travel, Family and giving, and Fun and hobbies cover most households. Use `Social Security`, `Pension`, `Wages` and `Interest` for income, because the retirement section looks for the first three by name.

## rules.csv

The first matching row wins, so put special cases first.

| Column | Meaning |
| --- | --- |
| `match` | `contains`, `exact`, `regex`, or `id` for one single transaction |
| `pattern` | The text to look for. Capital letters do not matter |
| `account` | Limit the rule to one account, or leave blank |
| `sign` | `+` for money in, `-` for money out, or blank for either |
| `flow`, `purpose`, `merchant` | What to record |
| `counter` | For transfers, the account on the other side |
| `note` | Why, in a few words |

Corrections go here, not in `transactions.csv`, so they survive the next import. To add a row that no download holds, put it in `transactions.csv` with a unique id and a source starting `manual:`.

## Transfers

Every transfer needs two sides that are equal, opposite and within seven days of each other. `import` pairs them. If the other account is `valued` and has no download, name it in `counter` and the other side is written for you. If the other account is `transactions`, both sides must come from downloads, so a missing one is reported.

Counting a card payment as spending doubles everything bought on the card. The checks look for this pattern even when both sides are sorted wrongly.

## Repayments

An insurer paying a claim is a `reimbursement`. It lowers Health spending. A withdrawal from your own health savings account is a `transfer`, because it was your money already. The dental bill it paid stays as spending.

## Gross pay and benefits

The bank sees only what is left after tax and premiums. To show the whole amount, give each pay or benefit source its own account with the kind `clearing`, a zero balance at both year-ends, and one statement row split into legs.

```json
{"file": "benefits.csv", "account": "ss_01", "date": "Payment Date", "date_format": "%Y-%m-%d", "description": [],
 "legs": [
  {"column": "Benefit", "sign": 1, "label": "Gross benefit"},
  {"column": "Medicare Part B", "sign": -1, "label": "Medicare premium"},
  {"column": "Federal Tax", "sign": -1, "label": "Federal tax withheld"},
  {"column": "Deposited", "sign": -1, "label": "Net deposited"}]}
```

Sort those as income, spending, tax and transfer. The net leg pairs with the bank deposit. For wages, add a leg for the workplace plan and make it a transfer. If the only record is a year-end form, make a small CSV with one row per payment.

## Business and personal

Mark a business account `business` in `accounts.csv`. It still has to tie, and it appears on the balance sheet, but its sales and costs stay out of household income and spending. An owner's draw is a transfer. A business cost on a family card uses the `business` flow.

## Comparing two years

Only accounts that tie in both years are compared. The report names the ones left out. Never compare all of this year with part of last year.

## Tax still to pay

List it in `taxes.csv` as positive amounts with status `unpaid`. The report shows it beside net worth and does not subtract it. Withheld or paid tax belongs in transactions.
