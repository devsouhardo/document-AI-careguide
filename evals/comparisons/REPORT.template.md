# Planted differences

Made by `make comparisons SAVE=1`. [README.md](README.md) explains it.

{totals}

Certain differences that nobody planted, in invoices that do have a planted one: {made_up}.

## Invoices that are the same

{same_totals}

## Questions about equal invoices whose values are all confirmed

{questions}

Nothing else was a question while every value was confirmed. When some aren't, every invoice with one in a compared field is `unsure`, and so is one that could belong to it. That is the rule, and it is what review is for.

## Reported, but not as certain

While every value is confirmed, a planted difference is only `unsure` in these cases:

- **An invoice twice.** Nobody can say which of the two is the extra one, so all three are shown.
- **Another digit in the invoice number**, or two invoices that only differ in it. Supplier, date and total agree, so it may be a mistake or another invoice.
- **An invoice without a number, when one side leaves out its supplier, date or total.** Nothing is left that proves that the two belong together. Both are shown, with everything else that changed in them.

## Couldn't be compared

The other file is a spreadsheet without such a column. The answer names each of these fields in `not_compared`, but it doesn't count as a question. So an invoice can be `matched` although a value that only the PDF has is wrong.

## Everything that was planted

{planted}

## Everything that was the same

{same}
