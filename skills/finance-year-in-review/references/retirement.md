# Retirement and living off savings

Turn this on with `init --retirement`, or set `retirement` to true under `modules` in `state.json`. Tax rules change, so confirm anything marked with a year against the source before relying on it.

## Social Security and pensions

The SSA-1099 shows the full benefit in box 5. Medicare premiums and any tax withheld come out before the deposit. Record all of it with a `clearing` account, as accounting.md explains. The full benefit is income, the premium is Health spending, and the withholding is tax. Using the bank deposit alone understates income, spending and tax together.

## Reading a 1099-R

A 1099-R does not always mean money was spent, or even taxed.

| What happened | How to record it |
| --- | --- |
| Withdrawal to checking | Transfer, plus a `tax` row for anything withheld |
| Required withdrawal moved to a brokerage account | Transfer, plus tax. It is not spending |
| Direct rollover, often code G | Transfer between two retirement accounts. Not income |
| Roth conversion | Transfer from pre-tax to Roth. Still yours, but taxable that year |
| Gift straight from an IRA to a charity | Spending under Family and giving, from the IRA |

If a rollover was paid to the person instead of directly, there is a 60-day limit and tax is usually withheld. Suggest they speak to the plan or a tax preparer now.

## Required minimum distributions

Most people must start at 73. The amount is usually the account's value on the previous December 31 divided by a factor from the IRS Uniform Lifetime Table. At 75 the factor is 24.6. A different table applies when the only beneficiary is a spouse more than ten years younger. A required amount cannot itself be rolled over or converted. See IRS Publication 590-B.

Take the amount from the custodian's letter. Do not work it out for the person as if it were official. Record it, and the factor if you want the cross-check.

| Key in `facts.csv` | Unit | Example |
| --- | --- | --- |
| `rmd_required:ira_01` | money | 24878.45 |
| `rmd_factor:ira_01` | number | 24.6 |
| `market_change:ira_01` | money | 52914.66 |
| `survivor_pct:pension_01` | pct | 50 |
| `survivor_spending_pct` | pct | 80 |
| `planned_withdrawal` | money | 30000 |

The engine compares accounts one by one. Required amounts from several IRAs may be combined, but those from most workplace plans may not. If a person took it all from one IRA, note that and put the whole requirement on that account.

## Needed and taken are different

The gap is spending plus tax plus unexplained money out, less income from outside. The withdrawal is what left the investment accounts. They differ when extra money sat in checking, paid down a loan, or was forced out by a required withdrawal. The report shows both. Judge spending by the gap.

## What can be used, and how soon

The report sorts assets into cash, investments that can be sold in days, Roth, pre-tax money that is taxed on the way out, money set aside for health or school, and property. Before age 59 and a half, retirement money may also carry a penalty, so say so if anyone is younger.

## If one person dies

The household usually keeps the larger of the two Social Security benefits and loses the other. A pension may continue in part, or stop. Ask for the survivor share in the award letter. If it is unknown, leave the fact out. The health check will then say `Insufficient evidence`, which is true.

The table assumes the person left needs 80 percent of current spending unless they give another figure. It leaves out two things worth mentioning, which are the higher tax rates for a single filer and any life insurance. Raise this gently, and skip it if they ask.

## Poor years first

Two people can earn the same average return and end up far apart, because losses hurt most when money is also being taken out. The report runs one invented set of returns in two orders with the same yearly withdrawal. It uses `planned_withdrawal` if given, otherwise this year's actual withdrawal. It is an illustration. Never read out the ending figure as a prediction.

## Worth asking, not answering

- Is next year's required amount scheduled?
- Is tax withheld enough to avoid a surprise in April?
- Are the beneficiaries on each account still right?
- Does someone else know where all this is?
