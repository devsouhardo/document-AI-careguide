# Planted mistakes

Made by `make planted SAVE=1`. [README.md](README.md) explains it.

| Mistake | Where | Planted | Noticed |
| --- | --- | --- | --- |
| another date | `invoice_date` | 18 | 18 |
| another number | `invoice_number` | 72 | 72 |
| another number | `line_items.amount` | 77 | 77 |
| another number | `line_items.unit_price` | 63 | 63 |
| another number | `subtotal` | 60 | 60 |
| another number | `tax` | 50 | 50 |
| another number | `total` | 73 | 73 |
| dropped line | `line_items` | 77 | 77 |
| merged invoices | `on one page` | 2 | 2 |
| merged invoices | `over two pages` | 16 | 16 |
| receipt, line of the other one | `copied` | 36 | 36 |
| receipt, line of the other one | `moved` | 36 | 36 |
| receipt, wrong description | `line_items.description` | 185 | 185 |
| receipt, wrong quantity | `line_items.quantity` | 56 | 56 |
| receipt, wrong unit price | `line_items.unit_price` | 53 | 53 |
| receipt, wrong unit price | `quantity and unit_price` | 30 | 30 |
| removed value | `currency` | 27 | 27 |
| removed value | `customer` | 29 | 29 |
| removed value | `invoice_date` | 35 | 35 |
| removed value | `invoice_number` | 27 | 27 |
| removed value | `line_items.amount` | 70 | 70 |
| removed value | `line_items.description` | 79 | 79 |
| removed value | `line_items.quantity` | 71 | 71 |
| removed value | `line_items.unit_price` | 63 | 63 |
| removed value | `subtotal` | 28 | 28 |
| removed value | `supplier` | 31 | 31 |
| removed value | `tax` | 24 | 24 |
| removed value | `total` | 36 | 36 |
| repeated line | `line_items` | 77 | 77 |
| swapped fields | `quantity and amount` | 75 | 75 |
| swapped fields | `quantity and unit_price` | 75 | 75 |
| swapped fields | `subtotal and tax` | 30 | 30 |
| swapped fields | `subtotal and total` | 31 | 31 |
| swapped fields | `supplier and customer` | 35 | 35 |
| swapped fields | `tax and total` | 36 | 36 |
| swapped fields | `unit_price and amount` | 66 | 66 |
| wrong digit | `invoice_date` | 35 | 35 |
| wrong digit | `invoice_number` | 36 | 36 |
| wrong digit | `line_items.amount` | 70 | 70 |
| wrong digit | `line_items.quantity` | 71 | 71 |
| wrong digit | `line_items.unit_price` | 63 | 63 |
| wrong digit | `subtotal` | 28 | 28 |
| wrong digit | `tax` | 24 | 24 |
| wrong digit | `total` | 36 | 36 |
| wrong digit in OCR | `line_items.amount` | 6 | 6 |
| wrong digit in OCR | `line_items.quantity` | 10 | 10 |
| wrong digit in OCR | `line_items.unit_price` | 4 | 4 |
| wrong digit in OCR | `subtotal` | 2 | 2 |
| wrong digit in OCR | `tax` | 2 | 2 |
| wrong digit in OCR | `total` | 3 | 3 |
| wrong digit in both readings | `invoice_date` | 4 | 4 |
| wrong digit in both readings | `invoice_number` | 7 | 7 |
| wrong digit in both readings | `line_items.amount` | 7 | 7 |
| wrong digit in both readings | `line_items.quantity` | 12 | 12 |
| wrong digit in both readings | `line_items.unit_price` | 6 | 6 |
| wrong digit in both readings | `subtotal` | 5 | 5 |
| wrong digit in both readings | `tax` | 5 | 5 |
| wrong digit in both readings | `total` | 6 | 6 |

2291 mistakes in all.

| Right value | Read | Flagged anyway |
| --- | --- | --- |
| `currency` | 36 | 9 |
| `customer` | 34 | 4 |
| `invoice_date` | 35 | 7 |
| `invoice_number` | 36 | 10 |
| `line_items.amount` | 206 | 8 |
| `line_items.description` | 213 | 17 |
| `line_items.quantity` | 213 | 30 |
| `line_items.unit_price` | 215 | 19 |
| `subtotal` | 38 | 4 |
| `supplier` | 35 | 33 |
| `tax` | 38 | 5 |
| `total` | 36 | 7 |
