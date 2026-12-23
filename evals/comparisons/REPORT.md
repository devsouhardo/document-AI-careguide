# Planted differences

Made by `make comparisons SAVE=1`. [README.md](README.md) explains it.

| Values | The other file is | Planted | Certain | Unsure | Couldn't be compared | **Missed** |
| --- | --- | --- | --- | --- | --- | --- |
| every value confirmed | a PDF | 1238 | 1154 | 84 | 0 | 0 |
| every value confirmed | a sheet with a row for each line | 1233 | 940 | 84 | 209 | 0 |
| every value confirmed | a sheet with a row for each invoice | 1227 | 562 | 84 | 581 | 0 |
| some values not confirmed | a PDF | 1238 | 729 | 509 | 0 | 0 |
| some values not confirmed | a sheet with a row for each line | 1233 | 624 | 400 | 209 | 0 |
| some values not confirmed | a sheet with a row for each invoice | 1227 | 378 | 268 | 581 | 0 |

Certain differences that nobody planted, in invoices that do have a planted one: 0.

## Invoices that are the same

| Values | The other file is | Equal invoices | Matched | Unsure | **Different or missing** |
| --- | --- | --- | --- | --- | --- |
| every value confirmed | a PDF | 5998 | 5963 | 35 | 0 |
| every value confirmed | a sheet with a row for each line | 5960 | 5925 | 35 | 0 |
| every value confirmed | a sheet with a row for each invoice | 5917 | 5882 | 35 | 0 |
| some values not confirmed | a PDF | 5998 | 1204 | 4794 | 0 |
| some values not confirmed | a sheet with a row for each line | 5960 | 1700 | 4260 | 0 |
| some values not confirmed | a sheet with a row for each invoice | 5917 | 4225 | 1692 | 0 |

## Questions about equal invoices whose values are all confirmed

| What | Equal invoices | Unsure | Why |
| --- | --- | --- | --- |
| invoice number after the word Invoice | 96 | 75 | `NW-1042` and `Invoice NW-1042` have other letters. So have `INV-1` and `CR-1`, and two confirmed numbers with other letters are never taken for the same. Left as it is: to skip the word would also match `INV-1` with `Invoice 1`, which the comparison asks about on purpose |
| invoice number with spaces | 96 | 3 | The number is written differently and one invoice prints no supplier. Only supplier, date and total together can then prove that it is the same |
| invoice number without its letters | 96 | 3 | The same invoice without a supplier |
| the same invoice twice in both files | 108 | 24 | Two that are equal fit two others equally well, and none is chosen. An invoice that is in a file twice is worth a look |

Nothing else was a question while every value was confirmed. When some aren't, every invoice with one in a compared field is `unsure`, and so is one that could belong to it. That is the rule, and it is what review is for.

## Reported, but not as certain

While every value is confirmed, a planted difference is only `unsure` in these cases:

- **An invoice twice.** Nobody can say which of the two is the extra one, so all three are shown.
- **Another digit in the invoice number**, or two invoices that only differ in it. Supplier, date and total agree, so it may be a mistake or another invoice.
- **An invoice without a number, when one side leaves out its supplier, date or total.** Nothing is left that proves that the two belong together. Both are shown, with everything else that changed in them.

## Couldn't be compared

The other file is a spreadsheet without such a column. The answer names each of these fields in `not_compared`, but it doesn't count as a question. So an invoice can be `matched` although a value that only the PDF has is wrong.

## Everything that was planted

| What | Where | Planted | Certain | Unsure | Certain, some not confirmed | Unsure, some not confirmed | Couldn't be compared | Missed |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| another currency | `currency` | 96 | 32 | 0 | 18 | 14 | 32 | 0 |
| another date | `invoice_date` | 108 | 54 | 0 | 26 | 28 | 0 | 0 |
| another name | `customer` | 114 | 19 | 0 | 6 | 13 | 76 | 0 |
| another name | `line_items.description` | 132 | 44 | 0 | 20 | 24 | 44 | 0 |
| another name | `supplier` | 144 | 72 | 0 | 25 | 47 | 0 | 0 |
| another one of two similar invoices (other date and number) in each file | `invoice` | 108 | 54 | 0 | 54 | 0 | 0 | 0 |
| another one of two similar invoices (other date, and no number) in each file | `invoice` | 144 | 72 | 0 | 65 | 7 | 0 | 0 |
| another one of two similar invoices (other number) in each file | `invoice` | 108 | 0 | 54 | 0 | 54 | 0 | 0 |
| another quantity, same amount | `line_items.quantity` | 126 | 42 | 0 | 18 | 24 | 42 | 0 |
| day and month swapped | `invoice_date` | 72 | 36 | 0 | 14 | 22 | 0 | 0 |
| extra invoice | `invoice` | 672 | 336 | 0 | 313 | 23 | 0 | 0 |
| extra line | `line_items` | 72 | 24 | 0 | 20 | 4 | 24 | 0 |
| invoice twice | `invoice` | 258 | 0 | 129 | 0 | 129 | 0 | 0 |
| line twice | `line_items` | 72 | 24 | 0 | 18 | 6 | 24 | 0 |
| missing invoice | `invoice` | 630 | 315 | 0 | 285 | 30 | 0 | 0 |
| missing line | `line_items` | 72 | 24 | 0 | 20 | 4 | 24 | 0 |
| moved decimal point | `line_items.amount` | 120 | 38 | 3 | 20 | 21 | 38 | 0 |
| moved decimal point | `line_items.unit_price` | 138 | 23 | 0 | 14 | 9 | 92 | 0 |
| moved decimal point | `subtotal` | 102 | 17 | 0 | 7 | 10 | 68 | 0 |
| moved decimal point | `tax` | 144 | 48 | 0 | 30 | 18 | 48 | 0 |
| moved decimal point | `total` | 132 | 66 | 0 | 33 | 33 | 0 | 0 |
| one cent in one of two similar invoices (other date and number) | `total` | 54 | 27 | 0 | 16 | 11 | 0 | 0 |
| one cent in one of two similar invoices (other date, and no number) | `total` | 72 | 36 | 0 | 12 | 24 | 0 | 0 |
| one cent in one of two similar invoices (other number) | `total` | 54 | 27 | 0 | 12 | 15 | 0 | 0 |
| one cent | `line_items.amount` | 162 | 54 | 0 | 30 | 24 | 54 | 0 |
| one cent | `line_items.unit_price` | 108 | 18 | 0 | 9 | 9 | 72 | 0 |
| one cent | `subtotal` | 96 | 16 | 0 | 9 | 7 | 64 | 0 |
| one cent | `tax` | 120 | 40 | 0 | 18 | 22 | 40 | 0 |
| one cent | `total` | 108 | 54 | 0 | 25 | 29 | 0 | 0 |
| one digit | `invoice_number` | 78 | 3 | 36 | 2 | 37 | 0 | 0 |
| one letter | `customer` | 96 | 16 | 0 | 8 | 8 | 64 | 0 |
| one letter | `line_items.description` | 132 | 44 | 0 | 14 | 30 | 44 | 0 |
| one letter | `supplier` | 138 | 69 | 0 | 35 | 34 | 0 | 0 |
| one of two similar invoices (other date and number) missing | `invoice` | 108 | 54 | 0 | 54 | 0 | 0 | 0 |
| one of two similar invoices (other date, and no number) missing | `invoice` | 144 | 72 | 0 | 48 | 24 | 0 | 0 |
| one of two similar invoices (other number) missing | `invoice` | 108 | 54 | 0 | 49 | 5 | 0 | 0 |
| one of two similar lines missing | `line_items` | 72 | 24 | 0 | 22 | 2 | 24 | 0 |
| swapped digits | `line_items.amount` | 132 | 44 | 0 | 28 | 16 | 44 | 0 |
| swapped digits | `line_items.unit_price` | 114 | 19 | 0 | 12 | 7 | 76 | 0 |
| swapped digits | `subtotal` | 132 | 22 | 0 | 12 | 10 | 88 | 0 |
| swapped digits | `tax` | 96 | 32 | 0 | 16 | 16 | 32 | 0 |
| swapped digits | `total` | 150 | 75 | 0 | 42 | 33 | 0 | 0 |
| value left out | `currency` | 114 | 38 | 0 | 22 | 16 | 38 | 0 |
| value left out | `customer` | 120 | 20 | 0 | 9 | 11 | 80 | 0 |
| value left out | `invoice_date` | 102 | 45 | 6 | 27 | 24 | 0 | 0 |
| value left out | `invoice_number` | 78 | 39 | 0 | 13 | 26 | 0 | 0 |
| value left out | `line_items.amount` | 120 | 40 | 0 | 16 | 24 | 40 | 0 |
| value left out | `line_items.description` | 168 | 57 | 0 | 31 | 26 | 54 | 0 |
| value left out | `line_items.quantity` | 150 | 51 | 0 | 32 | 19 | 48 | 0 |
| value left out | `line_items.unit_price` | 126 | 21 | 0 | 12 | 9 | 84 | 0 |
| value left out | `subtotal` | 108 | 18 | 0 | 6 | 12 | 72 | 0 |
| value left out | `supplier` | 174 | 69 | 18 | 32 | 55 | 0 | 0 |
| value left out | `tax` | 150 | 50 | 0 | 30 | 20 | 50 | 0 |
| value left out | `total` | 114 | 51 | 6 | 17 | 40 | 0 | 0 |
| zero instead of nothing | `subtotal` | 10 | 5 | 0 | 1 | 4 | 0 | 0 |
| zero instead of nothing | `tax` | 24 | 12 | 0 | 4 | 8 | 0 | 0 |

## Everything that was the same

| What | Equal invoices | Matched | Unsure | Matched, some not confirmed | Unsure, some not confirmed | Different or missing |
| --- | --- | --- | --- | --- | --- | --- |
| beside a difference | 31034 | 15517 | 0 | 6225 | 9292 | 0 |
| invoice number after the word Invoice | 192 | 21 | 75 | 6 | 90 | 0 |
| invoice number in small letters | 192 | 96 | 0 | 46 | 50 | 0 |
| invoice number with spaces | 192 | 93 | 3 | 36 | 60 | 0 |
| invoice number without its letters | 192 | 93 | 3 | 35 | 61 | 0 |
| invoices in another order | 576 | 288 | 0 | 105 | 183 | 0 |
| lines in another order | 576 | 288 | 0 | 114 | 174 | 0 |
| nothing changed | 192 | 96 | 0 | 41 | 55 | 0 |
| similar invoices (other date and number) | 486 | 243 | 0 | 94 | 149 | 0 |
| similar invoices (other date, and no number) | 648 | 324 | 0 | 142 | 182 | 0 |
| similar invoices (other number) | 486 | 243 | 0 | 104 | 139 | 0 |
| the same invoice twice in both files | 216 | 84 | 24 | 31 | 77 | 0 |
| written differently: 1,234.50 and 14 March 2026 | 192 | 96 | 0 | 38 | 58 | 0 |
| written differently: 1.234,50 and 14.03.2026 | 192 | 96 | 0 | 35 | 61 | 0 |
| written differently: 1234.5 and Mar 14, 2026 | 192 | 96 | 0 | 42 | 54 | 0 |
| written differently: names in capitals | 192 | 96 | 0 | 35 | 61 | 0 |
