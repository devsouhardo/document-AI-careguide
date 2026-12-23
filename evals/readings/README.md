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

- **The one difference:** OCR misread a supplier's logo as `SIMPDEHY` (`fatura-18.jpg`). Shown that text, the AI copied it as the supplier's name; from the picture alone it read the name right. The wrong name was flagged.
- **17 of the mistakes are the same in both:** receipts that print `63.000`, which we call unclear on purpose. The other two are descriptions where the dataset's label looks misread (`IVANGGO` for `MANGGO`).
- **No silent error in 58 values** still leaves room for a rate of up to 31%, because the values come from so few documents.

## Why it can't decide more

Only one document gave a different result, and one can always be chance. Telling the two ways apart takes many more scans, and worse ones. Until then, [`planted/`](../planted/README.md) shows the other half: when only one of the two readings is wrong, the comparison notices it.

## How chance is worked out

Mistakes come together in bad documents, so each document counts once. The two results of each document are swapped in every possible way, and "p" is the share of those in which the difference is at least as large.
