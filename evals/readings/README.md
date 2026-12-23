# Reading a scan with or without OCR's text

The AI reads a scan from the picture alone, and OCR reads it separately. Would it do better if it saw OCR's text too?

```
doppler run -- make readings          # any page without a saved reply is asked about
doppler run -- make readings SAVE=1   # keep the result in results.json
```

## Decision

**Keep the readings separate.** This test can't tell the two ways apart: neither made a silent error, and the one difference could be chance. Separate readings cost nothing extra, and they keep what the comparison needs: an AI that has seen OCR's text can copy its mistake, and the two then agree on a wrong value.

## Result

All 11 scanned pages of the tuning set, 163 values, read by the same model on 23 December 2026.

| | Picture alone | Picture and OCR text | Could be chance |
| --- | --- | --- | --- |
| Silent errors | 0 of 58 unflagged values | 0 of 58 | Yes |
| Wrong or missing values | 19 | 20 | Yes, p = 1 |
| Sent to review | 105 (64%) | 105 (64%) | Yes, p = 1 |

- **The one difference:** with OCR's text, the AI took a supplier's logo for its name (`fatura-18.jpg`). It was flagged.
- **17 of the mistakes are the same in both:** receipts that print `63.000`, which we call unclear on purpose. Two more are descriptions where the label itself has the dataset's own reading.
- **No silent error in 11 documents** still leaves room for up to about 24% of documents to have one.

## Why it can't decide more

OCR read no digit wrong on these scans in a way that reached a value, so there was no mistake for the AI to copy. That takes many more scans, and worse ones. Until then, [`planted/`](../planted/README.md) shows the other half: when only one of the two readings is wrong, the comparison notices it.

## How chance is worked out

Mistakes come together in bad documents, so each document counts once. The two results of each document are swapped in every possible way, and "p" is the share of those in which the difference is at least as large.
