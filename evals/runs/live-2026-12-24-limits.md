# The same 15 pages, after waiting only as long as Google says

[`mixed-15.pdf`](../../fixtures/mixed-15.pdf) was uploaded to the live site twice on 24 December 2026 (UTC), with #131 live. The second upload was called `again-15.pdf`. The pages are the same as in the [earlier runs](live-2026-12-23-again.md).

| | Before | [First run](live-2026-12-24-1254-mixed-15.json) | [Second run](live-2026-12-24-1256-again-15.json) |
| --- | --- | --- | --- |
| Seconds of reading, with starting the worker | 114 | 91 | 63 |
| AI requests for the pages | 16 | 17 | 15 |
| Refused by Google | 1 | 0 | 0 |
| Failed for another reason | 0 | 2 | 0 |
| Values read right | 480 of 480 | 480 of 480 | 480 of 480 |
| Silent errors | 0 of 456 | 0 of 456 | 0 of 456 |

- **In the second run, nothing had to wait.** All 15 requests were sent within 25 seconds.
- **In the first run, our own limit made two pages wait.** Two requests failed and were sent again, as the 16th and 17th. They waited until a minute after the first one.
- **Google refused nothing, so these runs don't show the new wait after a refusal.** Tests do, with what Google really answered to a request over the limit.

## Why Google can still refuse a 15-page file

The free limit is 15 requests in a minute, and this file needs all 15. So one request more is too many, such as a second try or one from outside the live site, which can't count it.

Google's count isn't exact either. In the last run of 23 December it refused one of 15, and nothing else was sent by the live site in that minute. In a test on 24 December with another model, 15 requests in 24 seconds were accepted four times out of four. But after a refusal it accepted only 3 more in the new minute, and then refused again.

Sending at most 14 in a minute wouldn't help: the 15th page would then always wait. So a refusal now costs only the time that Google names, which was 0.6 seconds once and 53 seconds another time.
