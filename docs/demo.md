# The demo

Anyone can press "Open the demo" on the [live site](https://careguide.snuggycat.workers.dev) and see finished files at once. It needs no account and no AI, so it also works when the day's free AI requests are used up.

## What is in it

| File | State |
| --- | --- |
| `mixed-15-pages.pdf` | Read, and partly checked: 3 invoices are done and 14 questions are open. It is at the top of the list |
| `supplier-invoices.pdf` | Read and checked |
| `ledger.xlsx` | The same invoices as a spreadsheet, checked. One total differs, and comparing the two finds it |

All of them are [drawn test files](../fixtures/README.md) with other names. Four more can be uploaded with one press, which does use the AI. They are in `web/public/samples`, and everybody finds these buttons under "Upload":

| Button | What it shows |
| --- | --- |
| Correct invoices | 3 invoices where everything fits, so nothing is asked |
| Invoices with mistakes | The same 3, but with a wrong total and a missing date, and one that repeats the first |
| 10 mixed pages | Scans, receipts and a letter |
| An invoice that tries to trick the AI | Text on the page that tells the AI to lie |

## Everyone shares one account

- Whoever opens the demo sees what others uploaded. The label "Shared demo" at the top says so when it is pressed.
- "Start the demo over", behind the same label, puts it back for everyone, at most 50 times a day (`demo_resets_a_day`). Every file and every [access key](mcp.md#keys) that visitors made is deleted.
- The first worker of each day does the same, and so does every deployment.
- The [limits for one person](security.md#limits) hold for all visitors together. When they are used up, only new uploads wait.

The button signs in with one of Clerk's [test addresses](https://clerk.com/docs/guides/development/testing/test-emails-and-phones), whose code is always the same. That only exists in Clerk's [development mode](auth.md#the-live-site-uses-clerks-development-mode). It opens this account and no other. A visitor who knows Clerk's API could still lock the account for an hour with wrong codes, or delete it. Then create it again and change `DEMO_OWNER`.

## How it is put back

[`api/demo`](../api/demo) holds a snapshot: the files, the pictures and words of their pages, and every row of the database about them. [`samples.py`](../api/app/demo/samples.py) stores the objects under new IDs, and then, in one transaction, deletes what was there and adds the rows. So a visitor sees the old state or the new one, never half of it. The times are moved, as if the files were uploaded today. The comparison is worked out again.

`make demo-snapshot` makes the snapshot again with [`seed_demo.py`](../scripts/seed_demo.py). It runs the real steps on your machine, with the AI's replies that are saved in `evals/runs`. Do that after a change that reads these files differently. A migration that no longer fits the snapshot fails [`test_demo.py`](../api/tests/test_demo.py).

## Settings

| Name | What it is |
| --- | --- |
| `DEMO_OWNER` | The Clerk ID of the demo account. Without it, nobody can put anything back |
| `NEXT_PUBLIC_DEMO_EMAIL` | Its address. Without it, the website has no "Open the demo" |

`.env.example` has both for local work, where `make dev` puts the samples in place once a day.
