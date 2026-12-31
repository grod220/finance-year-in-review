# Checking the report

A report can be neat and wrong. Treat your own work as a stranger's. There are four layers, and only the first two are automatic.

## 1. Mechanical checks

`check` prints them and `audit` saves them. A failure in the data stops `build`, and the previous report stays as it was.

- Rows are complete, signs are right, and one currency is used
- Every account ties by itself, and errors that cancel out are named
- Transfers have two sides, and none is hiding in spending or income
- Money in equals money out, using balances for one side and transactions for the other
- `transactions.csv` still matches the original downloads
- Holdings add up to their accounts, and required withdrawals are plausible
- Every number in the text comes from data, and the page cannot reach the network

## 2. A second calculation

`independent.py` shares no code with the main engine. It reads the tables again, adds them up another way, and works out spending backwards from how the balances moved. Any difference fails.

Both routes read the same tables. If a whole account is missing, or a shop is under the wrong heading, both will agree and both will be wrong. The next two layers exist for that.

## 3. A fresh chat, without the answers

Ask the person to open a new chat in the same folder and paste the text from the end of `audit.md`. The new chat has not seen your reasoning or the report. It fills in `review/blind_check.csv` from the tables with its own script. Do not fill this in yourself, and do not tell the new chat what to expect. An agent that already knows the answer is not checking it.

## 4. Five numbers on paper

`review/spot_check.csv` lists five things to look up on a statement or the bank's website. Ask one at a time. Do not say what the report shows until they have answered. Write in what they tell you, exactly.

Then ask one more question. "Is there an account, a loan or a big payment that you do not see here?"

Run `audit` again. Answers must agree within a dollar.

## What the results mean

| Result | Meaning |
| --- | --- |
| Pass | Tested, and it held |
| Fail | Tested, and it did not. Fix it before relying on the report |
| Unverified | Not tested, or not enough evidence. Say so |
| Estimated | The figure is a reasoned estimate, such as a home value |
| Not applicable | This household or this stage does not need it |

## When something fails

Fix the cause in the tables or rules, then build again. Do not loosen a check, relabel an estimate as `Observed`, or edit `audit.md`. If a disagreement cannot be settled, leave it failing, write it under Notes in `STATUS.md`, and tell the person plainly.

If numbers changed after the person answered, the old answers are compared with the new figures automatically. Ask the fresh chat again if the tables changed in any large way.
