# One file of 1,000 pages

Puts [`fixtures/long-1000.pdf`](../../fixtures/README.md) through the upload, the reading, the grouping, the checks and the saving, and then opens its review in a browser. **It tests the processing, not the accuracy.** The AI is a stand-in that already knows what each page says.

```
make large                      # 1,000 pages with real delays and limits. Takes over an hour
make large PAGES=60 SPEED=20    # a rehearsal of a few minutes, which saves nothing
```

The latest run is in [`REPORT.md`](REPORT.md), and everything that was measured in [`results.json`](results.json). It needs Docker and runs by hand, never in CI.

## What is real

- **The code and its machine.** The image is the one the live site runs. The worker gets the same 1 CPU and 1 GB, and the API the same 1 CPU and 512 MB. Going over the memory ends it, as on Cloud Run.
- **The database and the storage.** Postgres and the storage stand-in run on this machine, with nothing else in them.
- **The upload.** It asks the API for a link and sends the file there, as the website does.
- **The AI's limit of 15 requests a minute.** It decides how long the file takes.
- **The shift of 20 minutes.** The worker hands over by itself, and the test starts the next one.

## What isn't

- **Gemini.** [`stand_in.py`](stand_in.py) answers with what is printed on the page. Its delays follow the live runs: 4 seconds in most cases, 27 at most.
- **Its failures.** Out of 1,000 requests 15 never get an answer, 10 get an error and 2 are refused because of the limit. One page is never answered in a usable way. On 20 of 1,000 pages the total is misread, so that there is something to review.
- **The way between the machines.** Each request to storage takes 40 ms longer, each new database connection 30 ms, and the start of a worker 20 seconds. These are estimates.
- **The limits of a day are lifted.** With them, the first reading of 1,000 pages takes 5 days at 200 pages a person.

## The restart

Once 40% of the pages have been read, the worker is killed without a warning, in the middle of its tasks. The next one has to go on from the last saved page. No page may be lost, and no answer that was saved may be asked for again.

## Not tested

1,000 scanned pages, and whether the values of such a file are right. The [final evaluation](../report.md) is about accuracy, on much shorter files.
