# The Larkspur household

Wendell and Odette Larkspur are invented, and so is every institution, account and amount in this folder. Open `index.html` to see the finished report, then `audit.md` to see how far each part can be trusted.

Useful things to look at.

- `inbox/` has untidy downloads. Two checking files overlap in July, one card file was downloaded twice, one starts with a bank heading, and one store shows purchases as positive numbers.
- `data/` holds the small tables an agent fills in with the household, plus `transactions.csv`, which `import` writes.
- `review/` holds the two question sheets. Their answers come from the running totals in `examples/make_retired_household.py`, not from the engine. In a real folder, a person and a fresh chat fill these in.

Rebuild everything with `python3 examples/make_retired_household.py --replace`.
