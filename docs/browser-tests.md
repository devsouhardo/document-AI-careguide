# Browser tests

`make e2e` builds the website and tests it in a real browser, at desktop and phone size. `make e2e E2E="-g reload"` runs only the tests with that in their name.

Everything is the real thing (website, API, database, storage, queue and worker) except three outside services:

| Service | In these tests |
| --- | --- |
| The AI and OCR | The real replies saved in `evals/runs`, found by the exact request |
| Clerk | [`web/e2e/clerk.tsx`](../web/e2e/clerk.tsx), which signs in whoever the test names |

[`scripts/e2e_api.py`](../scripts/e2e_api.py) puts these in place and starts the API with an empty database, `careguide_e2e`. The app itself has no test mode. A page without a saved reply fails, and never gets an invented one.

- Every test is a new person, so tests can't see each other's files and can run at the same time.
- `person.orders({ hold: [4], fail: [2] })` makes page 4 wait until told otherwise and page 2 fail. That is how a test looks at a file that is half read, without a fixed wait.
- Nothing is retried, and nothing waits for a fixed time: a test waits until what it expects is there.
- `person.step("upload", …)` names a step and keeps a screenshot of how it ended. In CI, the report with every step is in the `browser-tests` artifact for a week. When a test fails, the report also has the step it stopped at, its screenshot and a full trace. Locally they are in `web/e2e/results`.

| File | Tests |
| --- | --- |
| [`main.spec.ts`](../web/e2e/main.spec.ts) | The main paths: upload and progress, fixing a value, a corrupted file, retrying a page, a second person, deleting a file |
| [`review.spec.ts`](../web/e2e/review.spec.ts) | Clearing a file by keyboard, one answer for the same supplier, where the mark lands, and that every page works for everyone in light and dark |
| [`compare.spec.ts`](../web/e2e/compare.spec.ts) | Comparing a PDF with a spreadsheet: finding the planted difference, both sources, by keyboard, and in light and dark |
| [`search.spec.ts`](../web/e2e/search.spec.ts) | Finding an invoice, opening it at its page, and that a corrected text is no longer found |
| [`connect.spec.ts`](../web/e2e/connect.spec.ts) | Making a key by keyboard, using the copied setup, seeing the call, cancelling the key, and in light and dark |
| [`demo.spec.ts`](../web/e2e/demo.spec.ts) | Getting from the first screen of the demo to a flagged value, putting the demo back, uploading a sample, and in light and dark |
| [`theme.spec.ts`](../web/e2e/theme.spec.ts) | Choosing light or dark by keyboard, that a page never starts in the other colors, and that the head fits a small phone |
| [`agent.spec.ts`](../web/e2e/agent.spec.ts) | An agent uploads and suggests with a full key, and the person accepts or dismisses by keyboard |

The saved replies prove that the parts fit together, not that Google still answers the same. The [live check](deploy.md#the-check-after-each-deployment) after each deployment covers that.
