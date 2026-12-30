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
| receipt, wrong unit price | `line_items.unit_price` | 62 | 62 |
| receipt, wrong unit price | `quantity and unit_price` | 30 | 30 |
| removed value | `currency` | 27 | 27 |
| removed value | `customer` | 29 | 29 |
| removed value | `invoice_date` | 35 | 35 |
| removed value | `invoice_number` | 27 | 27 |
| removed value | `line_items.amount` | 77 | 77 |
| removed value | `line_items.description` | 79 | 79 |
| removed value | `line_items.quantity` | 73 | 73 |
| removed value | `line_items.unit_price` | 63 | 63 |
| removed value | `subtotal` | 30 | 30 |
| removed value | `supplier` | 31 | 31 |
| removed value | `tax` | 26 | 26 |
| removed value | `total` | 40 | 40 |
| repeated line | `line_items` | 77 | 77 |
| swapped fields | `quantity and amount` | 77 | 77 |
| swapped fields | `quantity and unit_price` | 75 | 75 |
| swapped fields | `subtotal and tax` | 32 | 32 |
| swapped fields | `subtotal and total` | 35 | 35 |
| swapped fields | `supplier and customer` | 35 | 35 |
| swapped fields | `tax and total` | 40 | 40 |
| swapped fields | `unit_price and amount` | 73 | 73 |
| wrong digit | `invoice_date` | 35 | 35 |
| wrong digit | `invoice_number` | 36 | 36 |
| wrong digit | `line_items.amount` | 77 | 77 |
| wrong digit | `line_items.quantity` | 73 | 73 |
| wrong digit | `line_items.unit_price` | 63 | 63 |
| wrong digit | `subtotal` | 30 | 30 |
| wrong digit | `tax` | 26 | 26 |
| wrong digit | `total` | 40 | 40 |
| wrong digit in OCR | `invoice_date` | 3 | 3 |
| wrong digit in OCR | `invoice_number` | 7 | 7 |
| wrong digit in OCR | `line_items.amount` | 14 | 14 |
| wrong digit in OCR | `line_items.quantity` | 16 | 16 |
| wrong digit in OCR | `line_items.unit_price` | 4 | 4 |
| wrong digit in OCR | `subtotal` | 4 | 4 |
| wrong digit in OCR | `tax` | 4 | 4 |
| wrong digit in OCR | `total` | 7 | 7 |
| wrong digit in both readings | `invoice_date` | 4 | 2 |
| wrong digit in both readings | `invoice_number` | 7 | 0 |
| wrong digit in both readings | `line_items.amount` | 14 | 14 |
| wrong digit in both readings | `line_items.quantity` | 12 | 12 |
| wrong digit in both readings | `line_items.unit_price` | 6 | 6 |
| wrong digit in both readings | `subtotal` | 7 | 7 |
| wrong digit in both readings | `tax` | 7 | 7 |
| wrong digit in both readings | `total` | 10 | 10 |

2400 mistakes in all.

| Right value | Read | Flagged anyway |
| --- | --- | --- |
| `currency` | 36 | 9 |
| `customer` | 34 | 1 |
| `invoice_date` | 35 | 2 |
| `invoice_number` | 36 | 0 |
| `line_items.amount` | 215 | 5 |
| `line_items.description` | 215 | 9 |
| `line_items.quantity` | 215 | 9 |
| `line_items.unit_price` | 215 | 9 |
| `subtotal` | 40 | 4 |
| `supplier` | 35 | 3 |
| `tax` | 40 | 4 |
| `total` | 40 | 5 |
