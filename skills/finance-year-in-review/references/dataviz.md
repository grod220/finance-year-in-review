# The page, its words and its charts

`page.html` in the person's folder holds the words. `build` fills in the numbers and joins it with the style and charts into one `index.html`.

## Placeholders

| Write | Get |
| --- | --- |
| `{{money:net_worth}}` | $1,643,561 |
| `{{cents:net_worth}}` | $1,643,560.74 |
| `{{short:net_worth}}` | $1.64M |
| `{{abs:net_worth_change}}` | The size, without a sign |
| `{{signed:investment_growth}}` | With a plus or minus |
| `{{pct:withdrawal_rate}}` | 2.8% |
| `{{num:cash_months}}` | 9.1 |
| `{{date:closing_date}}` | December 31, 2025 |
| `{{text:top1_purpose}}` | Home |
| `{{word:net_worth_change|rose|fell|held steady}}` | The word that fits the number |
| `{{standing:net_worth}}` | A label such as Estimated |
| `{{chart:spent}}`, `{{table:tieout}}` | A chart with its table, or a table alone |
| `{{#if has_prior}}...{{/if}}`, `{{#if !has_prior}}...{{/if}}` | Shown only when true, or only when not |

Typed dollar amounts and percentages stop the build, and so do misspelled keys and the wrong kind of format. This keeps words and numbers from drifting apart. Use `word` for up and down too, so the sentence stays true if a figure changes.

Useful keys include `income`, `spending`, `taxes_paid`, `left_over`, `monthly_spending`, `portfolio`, `funding_need`, `portfolio_withdrawal`, `spent_<purpose>`, `paid_<merchant>`, `balance_<account>` and `fact_<key>`. Names become lower case with underscores, as in `paid_slate_and_gable_roofing`.

Conditions are `stage2`, `stage3`, `retirement`, `working`, `health_check`, `stress_runs_out`, and these after `has_`: `opening`, `history`, `taxes`, `prior`, `unmatched`, `unsorted`, `untraced`, `statements`, `social`, `portfolio`, `holding`, `rmd`, `rollover`, `conversion`, `survivor`, `stress`, `gap`, `business`, `estimates`.

## Charts

| Name | Renderer | Answers |
| --- | --- | --- |
| `assets` | `treemap` | What do we own? |
| `access` | `waffle` | How much could we actually use? |
| `history` | `netWorthHistory` | How has it changed over years? |
| `flow` | `flow` | Where did money come from and go? |
| `bridge` | `waterfall` | Why did net worth change? |
| `monthly`, `stress` | `lines` | How did it move over time? |
| `spent` | `spent` | What did we spend on, and is that more than last year? |
| `merchants`, `largest` | `ranked` | Who got the most? |
| `mix` | `pies` | What is it invested in, and how is it taxed? |
| `health` | `reportCard` | What deserves a look? |

`flow` and `waterfall` add up their own numbers and refuse to draw if they do not balance. If one chart fails, a message takes its place and the table below still shows the figures. Colors carry meaning across every chart. Green is income, warm tones are spending, teal is cash, blue and violet are investments, ochre is property, brick is debt and gray is unknown.

## Writing for the person

- Lead with what happened. "The roof made this an expensive year" beats "Spending analysis".
- Say what was unusual and whether it will repeat. Ask them, since the data cannot know.
- Growth in markets is not a result of budgeting. Keep the two apart.
- Name a reason only if someone told you or a record shows it.
- Use short sentences and no jargon. Say "taxed when withdrawn" before "tax-deferred".
- For one person, change "we" to "I" throughout `page.html`.

Open the finished page yourself if you can, at a phone's width too. A printed copy includes only the tables that were open at the time.
