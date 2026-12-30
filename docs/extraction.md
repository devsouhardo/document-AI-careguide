# Reading values with AI

After a page has been [read](files.md), an AI copies the values from it. It may only copy: our own code turns the text into dates and numbers, finds it on the page, and refuses what isn't there.

| Step | What it does |
| --- | --- |
| `extract_page` | Sends one page to the AI and saves the reply |
| `scan_page` | Only when the AI saw an amount that the page's own text doesn't have. OCR reads the page, and `extract_page` runs again. See [files.md](files.md#digital-text-or-ocr) |
| `build_result` | Runs once, after every page. Joins the pages into invoices in the [result format](result-format.md) and saves it |

`GET /documents/{id}/results` returns it, see [documents.md](documents.md). `extract_page` also saves what each page says on its own, so there is something to show before the last page is read.

## The request

[`gemini.py`](../api/app/extraction/gemini.py) sends one page at a time to Gemini 3.1 Flash-Lite: the picture, the page's text, and the instructions. A scan has only the picture, see [below](#two-readings-of-a-scan). The reply must fit [`reply.py`](../api/app/extraction/reply.py), which holds, for each value, the text as printed, the label beside it, and why it is empty. There is no field for a converted or calculated value.

A page can have several invoices, or none.

The reply is streamed. Google's free tier is sometimes busy: requests are refused or go silent. After 20 silent seconds we stop and ask again, up to four times in all.

## What is refused

- **A cut-off reply.** It is a failure, even if the part that arrived looks complete.
- **A reply in another shape.** It is saved and asked for again.
- **A number that isn't in the page's own text.** The AI worked it out or made it up. The value becomes empty, with a failed `on_page` check that says what the AI gave.
- **Text with two meanings.** `03/04/2026`, `$` and `1.234` stay `unclear`, unless the invoice's other numbers show which decimal mark it uses. Money has two decimals or none, so when two or more amounts all end in three digits, such as `38.000` and `63.000`, those are thousands. Only amounts and sums are asked, never quantities or prices for one unit, and never on a page that names a currency with three decimals, such as KWD. **A known limit:** a receipt in such a currency that names none is read a thousand times too large, until a person sets the currency.

## Two readings of a scan

[OCR](files.md#scans-and-photos) gives a scan its text, and OCR misreads digits. If the AI saw that text it could copy the mistake, and finding the value in the same text would then prove nothing. So a scan is sent to the AI **as a picture only**, and [`readings.py`](../api/app/checks/readings.py) compares what it copied with OCR's words at the same spot:

| The `two_readings` check | When |
| --- | --- |
| Passes | Both read the same, and OCR is at least 80% sure |
| Fails, "The AI read 8,150, but OCR read 3,150" | They differ, or OCR has nothing there. The AI's reading is kept, because either may be wrong |
| Fails, "both read 3,150, but OCR is only 61% sure" | They could be making the same mistake |

A pass says the text was read right, not that it is the right text for the field, so it doesn't confirm a value alone. Both can still misread the same digit. Sums show that in an amount, but nothing shows it in an **invoice number or date**. On a scan, those two are confirmed only when their label fits, both readings agree and OCR is at least 95% sure of every word.

**A known risk:** when both misread the same digit there and OCR is that sure, nobody is asked. [The planted mistakes](../evals/planted/REPORT.md) count it. Asking about every scan caught it, but nearly all of those questions were about right values. On a tilted scan, rows are followed at the angle that OCR's words show.

[`evals/readings/`](../evals/readings/README.md) compared this with sending OCR's text too. Neither way made a silent error on 11 scans, so the readings stay separate.

## Does the label fit

A value that stands somewhere on the page proves little: a due date is there too. [`evidence.py`](../api/app/checks/evidence.py) looks at what the page itself prints beside each value. It finds the label by its position, so the label the AI claims doesn't count.

| Check | Passes | Fails | `not_checked` |
| --- | --- | --- | --- |
| `label` | The label beside or above the value, or its column heading, fits the field | It fits something else, such as "Due date" for the invoice date, or we don't know it | There is no label |
| `position` | The whole text stands here. This finds faults only, so it confirms nothing | It is part of a longer number | |
| `one_value` | | The page shows another value with a fitting label, which can't be a part of this one | |
| `smaller_value` | | The page shows only others that can be a part of it, as in a table by tax rate: they are smaller, and stand in a row with nothing but several amounts, or above the tax or subtotal. A smaller total alone in its row can be the one after a discount, and is `one_value` | Subtotal and tax make exactly this total |
| `thousandths` | | The invoice's currency has three decimals, or a person chose such a one, and its amounts don't say whether `3.250` is 3,250 | |
| `label_absent` | An empty tax or subtotal has no label on the page. An empty cell has nothing under its heading | Something does stand there, or the line shows a number that nobody read | It could be printed without a label, like most names |
| `layout`, for a supplier | See [below](#a-supplier-without-a-label) | | |
| `as_printed`, only for a supplier | What was read is the whole name exactly as the page shows it, letter by letter. This confirms nothing | | A letter, case or mark differs, the name may go on in the row or in the next line, or the invoice's pages show it in different ways |

- When a value stands in several places, one with a fitting label is enough.
- A date, number or sum that two invoices on one page both claim fails `position` in both.
- A currency is also confirmed by an amount beside it. When none stands anywhere on the page, and no unknown letters beside its sums and payments or in their labels, none is missing.
- **A receipt often has no number and no customer**, so a missing one is asked about only when the page has a label for it, a label we don't know with a full name behind it, such as `Holder: Ana Example`, or a long number that no label directly before it explains. A receipt is a page that doesn't call itself an invoice, nor a `Rechnung`, `Facture` or the like. A customer's name without any label can be missed this way.
- `Balance due` can be what is left after a payment, so only the sums can confirm it as the total.
- `Amount` heads the quantities when a price and another column of amounts come after it.
- In a spreadsheet, the cell's own heading is the label.

The labels are in [`labels.py`](../api/app/checks/labels.py), in English only. When a good label is flagged as unknown, add it there with a test.

### A supplier without a label

A letterhead says nothing about whose name it is. It is confirmed when the whole name was read [exactly as printed](corrections.md#the-same-supplier-on-several-invoices), is the first name on the page, also above the customer, stands alone on its row above every line and sum, and one of these holds:

- The page's own label says who the customer is, and that is another name.
- It is a receipt without a customer.

A page with a label for the supplier, such as `Sold by`, or `Sold and shipped by Acme`, proves nothing this way, because the first name can be a marketplace.

When the pages of an invoice don't agree about either name, this proof is taken back.

**A known limit:** other text at the top, such as the name of a project, looks just like a supplier when the AI takes it for one.

Any other needs a person. [One answer](corrections.md#the-same-supplier-on-several-invoices) settles the same name on every invoice of a file.

## Lines without column headings

A till receipt prints `3 Flat white 13.50` with no headings above it, so no label can confirm those values. [`layout.py`](../api/app/checks/layout.py) looks at what else the page proves. Its `layout` check passes only when all of this holds:

- The amounts add up to a printed subtotal or total. So these rows are the lines.
- Every word in each of those rows was read as one of its values and understood, and no description was put together from words far apart. Only a symbol, or the invoice's own currency beside an amount, may be left over.
- Nothing unexplained stands between the lines, or between the last line and the first sum, however far away. The row above the first line was confirmed as something else or has a label we know, such as the date. A count such as `2 items` below the lines is no part of them.
- No other check of these values failed, such as two readings that differ.

This holds for a scan too. Its words are OCR's, and the AI read the picture without them, so both would have to overlook the same thing.

| Value | Then confirmed when |
| --- | --- |
| Description | It has no number of its own, such as `7 Up`, and isn't a label we know. Only a size such as `A4` or `500ml` is fine, but not `0.485kg`, which was weighed. It is all the words of the line |
| Unit price or quantity that isn't printed | The line has no other number, or only a whole number before the name and an amount such as `13.50` or `38.000`, so the whole number is no price |
| Quantity | It stands before the name, or a price such as `4.50` stands there too. And the number can't be that of a line or an item: two different items have the same one, or the same item stands there twice and its amounts differ in just the proportion of these numbers. A `1` in the only line counts too. Three digits or more are never taken as a quantity |

**A known limit:** pack sizes under 100 that cost in proportion, such as 2 and 4 litres of the same milk, look just like quantities and are confirmed as such. So does a code for the tax or the department that stands before several items.

Everything else is `not_checked` with the reason. When a person [changes a value](corrections.md#making-one) that a proof rested on, the proof is taken back. A person is then asked [once for each receipt](review.md), and sees every value that the answer covers.

## Which pages make one invoice

Each page is read alone. [`grouping.py`](../api/app/extraction/grouping.py) then joins them, without asking an AI:

| Joined with the page before | Kept separate |
| --- | --- |
| The same invoice number | Another invoice number |
| "Page 2 of 3" after page 1 | "Page 1 of 3" |
| "Continued", "carried forward" or "brought forward" | Both have their own supplier and total |
| No number, but two smaller signs: the same supplier, the same columns, or no total yet | Two on the same page |

With less than that, the page is still joined, or left alone, but the invoice gets a failed `pages_joined` check that says why. So a page without a heading is never dropped.

- **Pages that disagree** about the number, date, supplier or an amount flag that value, and name both pages.
- **Amounts** come from the last page that shows them.
- **Rows that only repeat** the headings or carry a sum forward aren't lines. When a page begins with the same line that ended the page before, both are kept and the second is flagged, because someone can buy the same thing twice.
- **A person decides last.** `PUT /documents/{id}/pages/{n}/start` with `{"choice": "join"}` or `{"choice": "split"}` puts the file together again without any new reading. The choice is kept in `page_choices`.

Pages in a mixed-up order aren't sorted. Their pieces are flagged.

## Does it add up

[`sums.py`](../api/app/checks/sums.py) uses printed numbers only and never corrects anything. It allows a difference of one cent, except between the lines and their sum when every amount is exactly quantity times price, because then nothing was rounded.

| Check | Compares |
| --- | --- |
| `line_adds_up` | Quantity times unit price, with the amount |
| `lines_add_up` | All the amounts, with the subtotal. Without a subtotal, with the total |
| `total_adds_up` | Subtotal and tax, with the total |

- **Discounts, shipping, tips and rounding** that the page prints beside a known label may be part of a sum.
- **Prices with tax** also pass, but that confirms nothing: a subtotal read as the total looks the same.
- **When a sum is wrong, every number in it is flagged**, because any of them may be the wrong one.
- **When a number is missing**, such as on a receipt that shows only a total, it is `not_checked`.

[`required.py`](../api/app/checks/required.py) flags what a document should have and doesn't. An invoice needs a number, a date, a supplier and a total. A receipt needs no number. A receipt names no customer and doesn't call itself an invoice.

## Is anything missing

[`coverage.py`](../api/app/checks/coverage.py) accounts for every page and row.

**Rows** are counted by amount, not by line of text, so a description over two lines is still one row. A row with an amount needs a value we returned on it, or a label we know. Otherwise the invoice gets a failed `every_row_used` check that quotes the row, even when no subtotal is printed. Skipped are sums carried forward, page numbers, tables by tax rate, and what stands below the total.

**Pages** each end in `page_outcomes`, and `GET /documents/{id}/status` returns them:

| Outcome | Meaning |
| --- | --- |
| `used` | It is part of an invoice |
| `irrelevant` | It is empty, or has no invoice |
| `flagged` | It has a total or a column of amounts but no invoice was found, a row is missing, or a scan shows nothing |
| `failed` | It couldn't be read, with the reason |

A file with failed pages is `done`, and its `error` says "Partly done" and names them. If the page after an invoice failed and the invoice has no total yet, the invoice is flagged too.

## Reading a page again

When a check fails, the AI may have misread the page, so another model reads it too. [`reread.py`](../api/app/extraction/reread.py) decides which pages and what to keep.

1. `gemini-3.5-flash-lite` reads every page with a failed check that a misreading could cause, up to 10 in a file.
2. `gemini-3.8-flash` reads the pages where those two disagree on a number and a check still fails, up to 3 in a file. Google allows 20 a day. When none are left, a person checks the page.

- **The other model gets no hint.** Its request is made from the page alone, just as the first one was. It never holds an earlier value or what failed.
- **Only the page can settle a value.** A new value replaces one with a failed check, and only when its own label confirms it, or when OCR agrees with it on a scan. Making the maths come out is never a reason. A reading that saw nothing never deletes a value.
- **When two readings agree on every number and a sum is still wrong**, the invoice gets a failed `inconsistent` check: the document itself is wrong. Its printed total stays as it is.
- **Every reading is kept** in `ai_calls`. `pages.reread_hashes` names the later ones in order.
- **It can only help.** If another model can't answer, the first result stands and the file isn't marked as failed.

## Was it uploaded before

An invoice with the same supplier, number, date and total as an earlier one is flagged with `duplicate`, even in another file or format. The number alone is never enough, because suppliers share them. [`duplicates.py`](../api/app/checks/duplicates.py) works this out when a result is shown, so the flag goes away when the first one is deleted.

## Instructions hidden in a document

The page's text is sent as one JSON string, apart from our instructions, and the prompt says that it is only material to copy. `trap-text-for-the-ai.pdf` tests this. Even if an AI did obey, a total that isn't printed is refused.

## Prompts

[`api/prompts/`](../api/prompts/) has one file per version. **Never edit a version that has been used.** Copy it to the next number and change `PROMPT` in `gemini.py`.

## Saved replies

Every reply goes into `ai_calls`, and `pages.request_hash` names the one in use. The unusable ones are kept too. Each has its prompt version, model and size. A usable one is found again by a fingerprint of the whole request, so the same page, prompt and model never cost a second call.

The tests never call the AI. They use real replies saved in [`api/tests/replies/`](../api/tests/replies/).

## Privacy

Careguide uses Gemini's free tier. Under [Google's terms](https://ai.google.dev/gemini-api/terms#data-use-unpaid), content sent through it may be used to improve Google's products, and people may read it. So **no private invoice should be uploaded** until the key belongs to a paid project, where this doesn't apply.
