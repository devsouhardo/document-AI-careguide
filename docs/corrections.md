# Corrections

A person's decision outranks every reading. Nothing may overwrite it without a word.

## Making one

`PATCH /invoices/{id}` takes one decision about one value:

```json
{"revision": 3, "field": "total", "line": null, "action": "change", "value": "940.00"}
```

| Part | Meaning |
| --- | --- |
| `revision` | The one that came with the invoice. If it has changed since, the answer is `409` and nothing is saved |
| `field` | A field of the invoice, or of a line when `line` is set. Lines count from 1 |
| `action` | `accept` keeps what is there. `change` puts `value` in its place |
| `value` | The right value. `null` says that nothing is printed |

Two values stand for something larger, and can only be accepted: `checks` for the doubts about the invoice as a whole, and `line_items` for an invoice without lines.

`POST /invoices/{id}/accept` accepts several line values with one answer, for [lines without column headings](extraction.md#lines-without-column-headings):

```json
{"revision": 3, "values": [{"line": 1, "field": "quantity"}, {"line": 2, "field": "quantity"}]}
```

It takes only values that lack nothing but a heading, and refuses the whole answer with `422` if another is among them. Values that aren't named stay open. Each one gets a decision of its own, as if it had been accepted alone, so it can still be changed.

The answer is the invoice as it is now. The [sums](extraction.md#does-it-add-up) and the search for duplicates have run again, so a change that breaks another sum shows at once. Checks of how the old text was read are dropped with that text. The [search](search.md) no longer finds the old text either.

The value then has a `decision` with what was read before, who decided and when, and counts as `confirmed`. The first reading stays the original, however often it is changed.

What the [layout of a receipt](extraction.md#lines-without-column-headings) proved is taken back when a value it rested on changes, and is asked about again:

| Changed | No longer confirmed by the layout |
| --- | --- |
| Any value of a line, the subtotal, the tax or the total | Every value of the lines, and a missing invoice number or customer |
| The supplier, customer, number or date | A missing invoice number or customer |
| The currency | Nothing. The sign was read, and only its meaning was missing |

Accepting a value changes nothing here, and what a person decided stays decided.

## When the file is read again

Reading a file again, or joining its pages in another way, replaces its invoices. The decisions stay in `corrections` and are put back in the transaction that saves the new result. So one that is made while a worker is busy isn't lost either.

[`spots.py`](../api/app/corrections/spots.py) finds the value by its spot in the file, never by its position in a list:

1. **By its own box or cell.** The boxes must overlap by more than half.
2. **Without a place**, because nothing was printed, by another value of the same line or invoice.
3. **Without any place at all**, by its page, if only one invoice is on it.

If the value is gone, the correction is listed in `lost_corrections` and counts for review. A person makes it again where it belongs, and removes the old one with `DELETE /corrections/{id}`. It stays in the table.

Doubts about an invoice as a whole stay accepted only while no new one appears.
