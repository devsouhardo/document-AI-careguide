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

Both answer with the invoice as it is now. The [sums](extraction.md#does-it-add-up) and the search for duplicates have run again, so a change that breaks another sum shows at once. Checks of how the old text was read are dropped with that text. The [search](search.md) no longer finds the old text either.

The value then has a `decision` with what was read before, who decided and when, and counts as `confirmed`. The first reading stays the original, however often it is changed.

What the [layout of a receipt](extraction.md#lines-without-column-headings) proved is taken back when a value it rested on changes, and is asked about again:

| Changed | No longer confirmed by the layout |
| --- | --- |
| Any value of a line, the subtotal, the tax or the total | Every value of the lines, and a missing invoice number or customer |
| The supplier, customer, number or date | A missing invoice number or customer |
| The currency | Nothing. The sign was read, and only its meaning was missing |

Accepting a value changes nothing here, and what a person decided stays decided.

## The same supplier on several invoices

A supplier in a letterhead has no label, so nothing confirms it. `POST /documents/{id}/accept-supplier` accepts it on several invoices of the file with one answer:

```json
{"invoices": [{"id": "…", "revision": 3}, {"id": "…", "revision": 1}]}
```

The first is the one that the person looked at. The answer is all of these invoices as they are now.

- **Only exactly the same name counts.** The check [`as_printed`](extraction.md#does-the-label-fit) compares what was read with the page's own words, letter by letter. `ACME LTD`, `Acme Ltd.` and `Acme Limited` are other names than `Acme Ltd`. White space doesn't count, because where a line ends is the page's layout. But `AcmeLtd` isn't `Acme Ltd`.
- **A name that may go on isn't exact.** A line right below or above, in about the same size, could be the rest of the name, such as `Holdings Ltd`. No list of company words decides this, because it would only know some languages. A line with a digit or an `@` is taken for an address, so a name whose next line has a digit, such as `54 Ltd`, isn't noticed. An address line without a digit costs a question.
- **On several pages, each page that has the name must show it in the same letters.** Only "continued" may follow it there.
- **Only values that lack nothing but a confirmation.** A supplier with a failed check, such as one that the AI and OCR read differently, needs an answer of its own. So does one from a spreadsheet, and one that was read before this check existed, until its file is read again.
- **All or nothing.** If one of the invoices has changed, the answer is `409`. If one doesn't fit, it is `422`. Nothing is saved then. Invoices that aren't named stay open.
- **Each gets a decision of its own.** Those after the first have `because_of` in it, the ID of the first one's decision. So it always shows whose answer settled a value, and that nobody looked at it on that invoice.
- **Accepting one with `PATCH` covers only that one, and so does every change.** A wrong name on one invoice says nothing certain about the others.

When the person changes the supplier they had accepted, the invoices that rested on that answer are asked about again. Their `revision` goes up, so load them again. The old decisions stay in the table, with `dismissed_at`. An invoice that was corrected by itself since then keeps its correction, and correcting one changes no other. Giving the same answer again changes nothing.

## Suggestions of agents

An [agent](mcp.md#suggesting-a-correction) can suggest another value for one that is open. Each invoice in the results lists them in `suggestions`, with the name of the key. [`suggestions.py`](../api/app/corrections/suggestions.py) keeps these rules:

- **Only a person accepts one**, on the website: with `PATCH /invoices/{id}`, as any other change, and the suggestion's ID.

  ```json
  {"revision": 3, "field": "total", "line": null, "action": "change", "value": "24.00", "suggestion": "…"}
  ```

  If the suggestion isn't there any more or says something else, the answer is `409` and nothing is saved. The decision then has the person in `by`, as always, and the name of the key in `suggested_by`.
- **It is about one value of one invoice.** Accepting one for a supplier that is on several invoices changes only that one.
- **It isn't shown while its value is settled** in any way, or isn't what the agent saw. If the value is open again and the same, so is the suggestion.
- **It is gone when the file is read again** or its pages are joined in another way, also if the value looks the same. The invoices are new ones then, so a suggestion could end up on another value. The agent can look again.
- `DELETE /suggestions/{id}` dismisses one. The value stays open.

A suggestion never counts in `to_review`.

## When the file is read again

Reading a file again, or joining its pages in another way, replaces its invoices. The decisions stay in `corrections` and are put back in the transaction that saves the new result. So one that is made while a worker is busy isn't lost either.

[`spots.py`](../api/app/corrections/spots.py) finds the value by its spot in the file, never by its position in a list:

1. **By its own box or cell.** The boxes must overlap by more than half.
2. **Without a place**, because nothing was printed, by another value of the same line or invoice.
3. **Without any place at all**, by its page, if only one invoice is on it.

If the value is gone, the correction is listed in `lost_corrections` and counts for review. A person makes it again where it belongs, and removes the old one with `DELETE /corrections/{id}`. It stays in the table.

Doubts about an invoice as a whole stay accepted only while no new one appears. In the same way, a supplier that was [settled by an answer about another invoice](#the-same-supplier-on-several-invoices) stays so only while the page shows the same name, nothing is wrong with it, and that answer still has its own value. So it can always be taken back for all of them. Otherwise it is asked about again, and isn't listed as lost, because nobody had decided about it by itself.
