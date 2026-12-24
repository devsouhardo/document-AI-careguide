# Result format

The one shape that reading, checking, review, search and scoring share. The code is [`api/app/schema/result.py`](../api/app/schema/result.py), and it rejects anything that breaks a rule on this page, including unknown fields.

A result covers one file: a `schema_version` and a list of `invoices`, which is empty when the file has none. Each invoice has `invoice_number`, `invoice_date`, `supplier`, `customer`, `currency`, `subtotal`, `tax`, `total` and `line_items`. Each line has `description`, `quantity`, `unit_price` and `amount`. Every one of these must be present.

## Three kinds of value

| `kind` | Meaning | Fields |
| --- | --- | --- |
| `printed` | Read from the document | `printed`, `value`, `label`, `place`, `checks` |
| `empty` | No value, and why | `reason`, `printed`, `label`, `place`, `checks` |
| `calculated` | Worked out by us. Numbers only | `value`, `reason` |

- `printed` is the text exactly as it appears; `value` is what it means.
- `label` is the label or column heading beside it, or `null` when there is none.
- Numbers are strings holding an exact decimal, such as `"1250.00"`. JSON numbers are rejected.
- Dates are `YYYY-MM-DD`. Currencies are three capital letters.
- An empty value is never zero. A printed `0.00` is a `printed` value.
- When there are no lines, `line_items` is an `empty` value instead of a list.
- A calculated value has no place and no checks, so it always needs review. Checks must not use one as evidence for another value.

| `reason` | Meaning |
| --- | --- |
| `not_printed` | The document doesn't show it |
| `unreadable` | Something is there, but it can't be made out |
| `unclear` | The text is readable but has more than one meaning, such as `03/04/2026` or `$`. Needs `printed` and `place` |
| `not_read` | The page or sheet that may hold it couldn't be processed |

## Decision

Any value can have a `decision`, once a person accepted or changed it: `before` is what had been read, `by` and `at` say who decided and when. `suggested_by` is there only when they accepted what an agent had suggested, and names its key. `because_of` is there when an [answer about another invoice](corrections.md#the-same-supplier-on-several-invoices) settled it. The `decision` is left out when there is none. A value that a person added has a `null` place, because it was never read. See [corrections.md](corrections.md).

## Place

- **Page:** `{"kind": "page", "page": 1, "box": {...}}`. Pages count from 1. The box is `left`, `top`, `right` and `bottom`, as fractions of the page as displayed (after rotation), from its top left corner. `box` is `null` when the value was read but not found on the page; such a value always needs review.
- **Cell:** `{"kind": "cell", "sheet": "March", "cell": "C7"}`. `sheet` is `null` for a CSV file.

## Checks and status

Each check has a `name`, a `result`, `confirms`, and a `detail` in plain words, required unless the result is `pass`.

| `result` | Meaning |
| --- | --- |
| `pass` | It ran and found nothing wrong |
| `fail` | It ran and found a problem |
| `not_checked` | It couldn't run. **Never counts as a pass** |

`confirms` says whether a pass is evidence for the value. It is `true` for a check against something other than the reading itself, such as the label printed beside the value. It is `false` for a check that can only find faults, such as a valid date format, or that the text does stand on the page. The checks themselves are in [extraction.md](extraction.md#does-the-label-fit).

`status` is worked out from the checks and can't be set:

- `confirmed`: at least one confirming check passed and none failed.
- `needs_review`: everything else, including no checks, or only `not_checked`.

A value with a [`decision`](corrections.md) is `confirmed`, whatever its checks say.

Without one, an empty value can be confirmed only when its reason is `not_printed`. A saved result whose `status` doesn't match its checks is rejected.

## The invoice as a whole

- `pages` lists the pages the invoice was read from, in order. It is empty for a spreadsheet.
- `checks` holds checks that aren't about one value, such as how its pages were joined. When one fails, a person should look at the whole invoice, even if every value is confirmed.

- `extras` lists the discounts, shipping and such that the document prints and that may be part of the total. It is left out when there are none.
- `decision` is set once a person has looked at the failed checks in `checks`.

All have defaults, so results saved before they existed still load.

## Versions

`schema_version` is `1`. Raise it whenever a saved result would stop loading or change meaning, and say here what changed.

## Example

The total is flagged because the lines don't add up to it. No tax is printed, so it is empty, not zero. The subtotal isn't printed either, so it is calculated.

```json
{
  "schema_version": 1,
  "invoices": [
    {
      "invoice_number": {
        "kind": "printed",
        "printed": "INV-1042",
        "value": "INV-1042",
        "label": "Invoice no.",
        "place": {
          "kind": "page",
          "page": 1,
          "box": {"left": 0.72, "top": 0.08, "right": 0.86, "bottom": 0.1}
        },
        "checks": [{"name": "label", "result": "pass", "confirms": true, "detail": null}],
        "status": "confirmed"
      },
      "invoice_date": {
        "kind": "printed",
        "printed": "14 March 2026",
        "value": "2026-03-14",
        "label": "Invoice date",
        "place": {
          "kind": "page",
          "page": 1,
          "box": {"left": 0.72, "top": 0.11, "right": 0.9, "bottom": 0.13}
        },
        "checks": [
          {"name": "label", "result": "pass", "confirms": true, "detail": null},
          {"name": "date_format", "result": "pass", "confirms": false, "detail": null}
        ],
        "status": "confirmed"
      },
      "supplier": {
        "kind": "printed",
        "printed": "Northwind Paper Co.",
        "value": "Northwind Paper Co.",
        "label": null,
        "place": {
          "kind": "page",
          "page": 1,
          "box": {"left": 0.08, "top": 0.05, "right": 0.36, "bottom": 0.08}
        },
        "checks": [
          {
            "name": "label",
            "result": "not_checked",
            "confirms": true,
            "detail": "There is no label beside this value"
          }
        ],
        "status": "needs_review"
      },
      "customer": {
        "kind": "printed",
        "printed": "Example Clinic",
        "value": "Example Clinic",
        "label": "Bill to",
        "place": {
          "kind": "page",
          "page": 1,
          "box": {"left": 0.08, "top": 0.2, "right": 0.27, "bottom": 0.22}
        },
        "checks": [{"name": "label", "result": "pass", "confirms": true, "detail": null}],
        "status": "confirmed"
      },
      "currency": {
        "kind": "printed",
        "printed": "USD",
        "value": "USD",
        "label": "Currency",
        "place": {
          "kind": "page",
          "page": 1,
          "box": {"left": 0.72, "top": 0.14, "right": 0.77, "bottom": 0.16}
        },
        "checks": [{"name": "label", "result": "pass", "confirms": true, "detail": null}],
        "status": "confirmed"
      },
      "subtotal": {
        "kind": "calculated",
        "value": "940.00",
        "reason": "not_printed",
        "status": "needs_review"
      },
      "tax": {
        "kind": "empty",
        "reason": "not_printed",
        "printed": null,
        "label": null,
        "place": null,
        "checks": [
          {
            "name": "label_absent",
            "result": "pass",
            "confirms": true,
            "detail": "No tax label appears on the page"
          }
        ],
        "status": "confirmed"
      },
      "total": {
        "kind": "printed",
        "printed": "950.00",
        "value": "950.00",
        "label": "Total",
        "place": {
          "kind": "page",
          "page": 1,
          "box": {"left": 0.82, "top": 0.6, "right": 0.92, "bottom": 0.62}
        },
        "checks": [
          {"name": "label", "result": "pass", "confirms": true, "detail": null},
          {
            "name": "lines_add_up",
            "result": "fail",
            "confirms": true,
            "detail": "The lines add up to 940.00, not 950.00"
          }
        ],
        "status": "needs_review"
      },
      "line_items": [
        {
          "description": {
            "kind": "printed",
            "printed": "Copy paper, A4",
            "value": "Copy paper, A4",
            "label": "Description",
            "place": {
              "kind": "page",
              "page": 1,
              "box": {"left": 0.08, "top": 0.4, "right": 0.4, "bottom": 0.42}
            },
            "checks": [{"name": "label", "result": "pass", "confirms": true, "detail": null}],
            "status": "confirmed"
          },
          "quantity": {
            "kind": "printed",
            "printed": "20",
            "value": "20",
            "label": "Qty",
            "place": {
              "kind": "page",
              "page": 1,
              "box": {"left": 0.52, "top": 0.4, "right": 0.55, "bottom": 0.42}
            },
            "checks": [{"name": "label", "result": "pass", "confirms": true, "detail": null}],
            "status": "confirmed"
          },
          "unit_price": {
            "kind": "printed",
            "printed": "42.00",
            "value": "42.00",
            "label": "Unit price",
            "place": {
              "kind": "page",
              "page": 1,
              "box": {"left": 0.64, "top": 0.4, "right": 0.72, "bottom": 0.42}
            },
            "checks": [{"name": "label", "result": "pass", "confirms": true, "detail": null}],
            "status": "confirmed"
          },
          "amount": {
            "kind": "printed",
            "printed": "840.00",
            "value": "840.00",
            "label": "Amount",
            "place": {
              "kind": "page",
              "page": 1,
              "box": {"left": 0.82, "top": 0.4, "right": 0.92, "bottom": 0.42}
            },
            "checks": [{"name": "label", "result": "pass", "confirms": true, "detail": null}],
            "status": "confirmed"
          }
        },
        {
          "description": {
            "kind": "printed",
            "printed": "Delivery",
            "value": "Delivery",
            "label": "Description",
            "place": {
              "kind": "page",
              "page": 1,
              "box": {"left": 0.08, "top": 0.43, "right": 0.4, "bottom": 0.45}
            },
            "checks": [{"name": "label", "result": "pass", "confirms": true, "detail": null}],
            "status": "confirmed"
          },
          "quantity": {
            "kind": "printed",
            "printed": "1",
            "value": "1",
            "label": "Qty",
            "place": {
              "kind": "page",
              "page": 1,
              "box": {"left": 0.52, "top": 0.43, "right": 0.55, "bottom": 0.45}
            },
            "checks": [{"name": "label", "result": "pass", "confirms": true, "detail": null}],
            "status": "confirmed"
          },
          "unit_price": {
            "kind": "printed",
            "printed": "100.00",
            "value": "100.00",
            "label": "Unit price",
            "place": {
              "kind": "page",
              "page": 1,
              "box": {"left": 0.64, "top": 0.43, "right": 0.72, "bottom": 0.45}
            },
            "checks": [{"name": "label", "result": "pass", "confirms": true, "detail": null}],
            "status": "confirmed"
          },
          "amount": {
            "kind": "printed",
            "printed": "100.00",
            "value": "100.00",
            "label": "Amount",
            "place": {
              "kind": "page",
              "page": 1,
              "box": {"left": 0.82, "top": 0.43, "right": 0.92, "bottom": 0.45}
            },
            "checks": [{"name": "label", "result": "pass", "confirms": true, "detail": null}],
            "status": "confirmed"
          }
        }
      ],
      "pages": [1],
      "checks": []
    }
  ]
}
```
