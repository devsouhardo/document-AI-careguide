# Walkthrough

**[Watch the recording](https://careguide.snuggycat.workers.dev/walkthrough.mp4)** (3 minutes, no sound). The text at the bottom says what happens.

It shows the live site on 24 December 2026, with invoices we made up, in an account that was made for the recording. The [demo](demo.md) has the same files, so all of this can be tried there without an account.

## Script

| Scene | What to see |
| --- | --- |
| Upload | [`sample.pdf`](../fixtures/README.md) as `received-invoices.pdf`: five pages, one of them a tilted scan. With it, `sample.xlsx` as `our-list.xlsx`, a list of the same invoices |
| Progress | Each page is read on its own, and its values appear as soon as it is finished. This part runs 8 times faster than it was, and says so |
| Review | One question at a time, with its place on the page and the reason, answered with the keyboard |
| Correction | The receipt shows only `$`, which many countries use. The system doesn't guess, and a person types `USD` |
| **A mistake it catches** | The receipt's total is 26.00, but its lines add up to 24.00. It says so and changes nothing |
| Comparison | One total is 372.60 on the invoice and 327.60 in the list. Both open at the exact place |
| Search | "fixing a leaking sink" finds the plumber who replaced a tap, although none of these words is on the invoice |
| An agent | `gemini-3.5-flash-lite` is asked what is different, and finds the planted difference through the [MCP server](mcp.md). The site then lists its calls |
| The numbers | The main results of the [final evaluation](../evals/report.md) |
| **One limit** | It asks too much: 88% of the values in the final evaluation went to a person, and only 1 of 15 totals on photos of receipts was right |

## What was cut

Nothing was edited except for simple cuts between the scenes:

- Signing in, and making the agent's key, because a key is shown once and is a secret. It was cancelled after the recording.
- The agent's own window. Its real conversation with the live site was saved, and is replayed on a plain page. It asked the tools as the replay shows, and the answer is complete.

## Recording it again

1. Make a new account, or empty the one from before.
2. Upload the two files from `fixtures/` under the names above, and follow the script. It takes about 8 AI requests and one page of OCR.
3. Save the video as `web/public/walkthrough.mp4`, below the 25 MB that Cloudflare takes for one file.

If the day's AI requests are used up, the [demo](demo.md) has the same files, already read. Only the upload and the agent then have to wait.
