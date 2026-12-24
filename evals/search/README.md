# Known searches

Does the search find what a person means?

```
make searches                               # run them again, without any AI
make searches SAVE=1                        # keep the result in results.json
doppler run -- make searches ASK=1          # after changing a search or the text of an invoice
```

## Result

24 invoices from 9 made-up suppliers in `sample.pdf`, `mixed-10.pdf` and `mixed-15.pdf`, on 24 December 2026.

| Kind | Search | Right ones found | By words alone | Right ones first | Others |
| --- | --- | --- | --- | --- | --- |
| words | “NW-1042” | 1 of 1 | 1 | yes | 0 |
| words | “1042” | 1 of 1 | 1 | yes | 0 |
| words | “Bluepeak” | 1 of 1 | 1 | yes | 0 |
| words | “banana bread” | 1 of 1 | 1 | yes | 0 |
| words | “toner cartridge alder” | 2 of 2 | 2 | yes | 0 |
| meaning | “coffee and cake” | 1 of 1 | 0 | yes | 0 |
| meaning | “fixing a leaking sink” | 1 of 1 | 0 | yes | 0 |
| meaning | “equipment for a laboratory” | 1 of 1 | 0 | yes | 0 |
| meaning | “fontanero” | 1 of 1 | 0 | yes | 0 |
| meaning | “food delivered for a meeting” | 4 of 4 | 0 | **no** | 2 |
| meaning | “car insurance” | 0 of 0 | 0 | yes | 0 |
| meaning | “fixing a leaking pipe” | 1 of 1 | 0 | yes | 1 |
| filters | supplier alder, currency EUR | 2 of 2 | 2 | yes | 0 |
| filters | date_from 2026-03-01, date_to 2026-03-31, amount_min 1000.00 | 3 of 3 | 3 | yes | 0 |
| filters | “desk lamp”, amount_max 820.80, currency EUR | 2 of 2 | 2 | yes | 0 |
| filters | “someone to look after the hedges”, supplier fernhill | 1 of 1 | 0 | yes | 0 |
| meaning, new | “plumber” | 1 of 1 | 0 | yes | 0 |
| meaning, new | “courier service” | 4 of 4 | 4 | yes | 0 |
| meaning, new | “print shop” | 4 of 4 | 4 | yes | 2 |
| meaning, new | “gardener” | 1 of 1 | 0 | yes | 8 |
| meaning, new | “breakfast” | 1 of 1 | 0 | yes | 0 |
| meaning, new | “hotel stay” | 0 of 0 | 0 | yes | 1 |

- **By words and with filters: all 9 are right**, with nothing else in the results.
- **By meaning: all the right ones are found, but not always alone or first.** In "food delivered for a meeting" a courier comes before two of the caterer's invoices. That courier's invoice does have a "Lunch platter" on it, but it isn't the supplier we meant. "print shop" also finds a paper supplier and a caterer with leaflets. "gardener" finds the garden company first, and then 8 others, all with "Hedge trimming" on them.
- **"hotel stay" should find nothing, and finds a cafe.** The search by meaning can't say "there is none" reliably.
- **Words alone find none of the first 7 by meaning**, nor "plumber", "gardener" and "breakfast". For "courier service" and "print shop" they do, because the suppliers' names have those words.

The last six, marked "new", were written after the two limits in [`find.py`](../../api/app/search/find.py) were chosen, and the limits weren't changed for them. The others were used to choose them, so they flatter the search. "car insurance" also led to a rule: "car" no longer finds "care", because only four letters or more may be the start of a word. "fixing a leaking pipe" was added later, because it found a lab supplier with "Pipette tips" before the plumber. Since then, an invoice with only some of the words comes after those found by meaning.

## How it is measured

[`searches.json`](searches.json) names the right invoices of each search. [`measure.py`](measure.py) saves the known answers of the files in an empty database, for two people, and runs the real search as one of them. The vectors are the real ones from `gemini-embedding-2`, saved in `vectors.json`.

"By words alone" is the same search without AI. "Others" are results that aren't among the right ones.

[`test_search.py`](../../api/tests/test_search.py) fails in CI when a result changes.

## What it doesn't show

- The invoices are drawn, with the same few things on many of them. Real ones differ more, which makes them easier to tell apart, but they also have longer and stranger descriptions.
- 24 invoices are few. With thousands, more unrelated ones will be alike enough.
