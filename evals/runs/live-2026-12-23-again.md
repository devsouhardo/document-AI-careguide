# The same 15 pages, twice more

[`mixed-15.pdf`](../../fixtures/mixed-15.pdf) was uploaded to the live site again on 23 December 2026 (UTC), after each of two changes. A comment was added after the end of the file, because the site refuses a file it already has. The pages are the same as in the [first run](live-2026-12-23-mixed-15.md).

| | First run | [After #100](live-2026-12-23-2019-mixed-15.json) | [After #101](live-2026-12-23-2047-mixed-15.json) |
| --- | --- | --- | --- |
| Changed | | Several pages at once | Fewer questions about receipts |
| Values read right | 480 of 480 | 480 of 480 | 480 of 480 |
| Silent errors | 0 of 434 | 0 of 434 | 0 of 456 |
| Sent to review | 46 (9.6%) | 46 (9.6%) | 24 (5.0%) |
| Questions | 46 | 46 | 20 |
| Seconds of reading, with starting the worker | 153 | 143 | 114 |

## Where the time goes now

Reading pages side by side works: 14 pages were read within 30 seconds of the file being opened. In both runs Google then refused one request, although no more than 15 were sent in a minute, and the worker waited a full minute before it went on. In the run after #100, one request also went unanswered, and its second try took 27 seconds.

So the limit now takes about half of the time, and #106 is about that. Each number is from a single run, and Google's speed differs from run to run.
