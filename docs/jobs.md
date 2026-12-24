# Background work

Reading a file is split into small tasks, usually one for each page. They wait in the `jobs` table, and a worker does a few of them at the same time. Each result is saved as soon as it exists, so a crash loses only the pages under way.

## A task's life

1. **Added** with `add(...)`. Adding the same task again does nothing.
2. **Claimed.** One statement picks a due task and marks it `running` for 3 minutes. It skips rows another worker holds, so two workers never take the same task. The oldest goes first, but the vectors for the [search](search.md) only when nothing else is due.
3. **Done.** The slow part, such as an AI call, runs with no transaction open.
4. **Saved.** The result and `done` are written in one transaction, only if the claim is still ours. A task that ran twice therefore leaves one result.

If a worker dies, its claim runs out and the next worker takes the task, alone: see [below](#several-tasks-at-once). If a step fails, it waits 2 seconds, then 15, then 60, and after the fourth try it is `failed` with a plain reason. The other pages carry on.

When a file has no task left, it becomes `done`. Its `error` names any pages that failed. It becomes `failed` only when the whole file failed or no page could be read.

## The worker

`start_worker()` runs when an upload finishes. On the live site it starts the Cloud Run job named in `WORKER_JOB`; with `WORKER_JOB=local` it starts a process on your machine. Two uploads may start two workers, which is safe.

The worker exits when no work is left or the rest waits for a daily limit, so nothing keeps the database awake. After 20 minutes it starts its own replacement and exits, because Cloud Run stops a job after 30. `make worker` runs one by hand.

Beside the tasks, every worker [deletes old files](security.md#deleting).

## Several tasks at once

One worker has 4 threads (`tasks_at_once` in [`settings.py`](../api/app/settings.py)). Each one claims a task, does it and saves it, then takes the next.

- **Why 4.** The limit is 15 AI requests a minute. In the [first live run](../evals/runs/live-2026-12-23-mixed-15.md) an answer took 6 seconds on average and 12 at most, so 3 requests at a time reach the limit even when the AI is slow. The fourth thread opens files. More threads would only wait for the limit, and a crash would lose more pages.
- **Some steps never run side by side** in one worker, because it has 1 GB of memory. They are the steps that open a file, and those that load every page of one: 1,000 full pages take over 400 MB. `ALONE` in [`worker.py`](../api/app/worker.py) lists them. The other threads take other tasks meanwhile.
- **All threads go home together.** While one has a task, the others wait, because that task may add more work. So a handover never happens in the middle of a task.
- **A task whose worker died runs alone.** It may be a page that needs too much memory and ends every worker that reads it. So a worker finishes what it has, then does that task with nothing beside it. That stays so until the task is done or has failed, also when it pauses or is tried again in between. After four deaths the page fails, and the pages that were under way the first time have lost one try, not all of them. The vectors for the search still come after all other tasks, also when their worker died, and then make one vector before the other tasks get their turn again.
- **Locks are always taken in the same order**: the file first, then its tasks. A worker that holds a task never waits for a file, and counting a request is a transaction of its own. So threads can't block each other for good.

In a test, `run(steps, threads=1)` does one task after another.

## Staying inside the free limits

[`limits.py`](../api/app/jobs/limits.py) counts every AI request before it is sent. All workers and their threads share the counts, so together they never go over.

| Limit | Default | Counted |
| --- | --- | --- |
| Requests in a minute | 15 for each Flash-Lite model, 5 for 3.8 Flash, 100 for the search | Over the last 60 seconds |
| Requests in a day | 500 for each Flash-Lite model, 20 for 3.8 Flash, 1,000 for the search | From midnight in California, as Google does |
| Pages in a day for each person | 200 | From the same midnight |

They are `ai_limits` and `pages_a_day_each` in [`settings.py`](../api/app/settings.py), and the environment can change them.

When a limit is reached, the task goes back to `waiting` until the limit resets. This isn't a failure and doesn't use up a try. Pages that were already read aren't read again.

- **A minute's limit** only slows the work. Nobody is told.
- **A day's limit** pauses the file. `paused_until` and `paused_why` say when it goes on and why, and the website shows both. The worker exits, so the database can sleep. Every day at 00:05 in California, Cloud Scheduler starts one worker to go on. On your machine, run `make worker`.
- **When Google itself says that a limit is reached**, everyone stops for as long as it says, or for a minute if it names no time. If Google names the daily limit, or refuses 3 times in a row without a time, they stop until tomorrow. So a limit that Google lowers also only pauses the work.
- **A second reading** never pauses a file until tomorrow. The page goes to a person instead.
- **The vectors for the [search](search.md#keeping-it-up-to-date)** never pause a file. They wait on their own.
- **The monthly limit for scans** is different: a scan fails with a reason, because waiting could take weeks.

## Adding a step

Write a function that takes a `Job`, does the slow part and returns a function that saves the result, then add it to `STEPS` in [`app/worker.py`](../api/app/worker.py):

```python
def count_words(job: Job) -> Save:
    words = slow_work(job.document_id, job.page_number)
    return lambda db: save_words(db, job, words)
```

- It must finish well inside the 3-minute claim, so give every outside call a timeout.
- It runs beside other steps, so it can't keep anything in a global. If it opens the file or loads every page, add it to `ALONE`.
- It may run more than once. Anything it writes outside the database must be safe to repeat, and belongs in the file's `folder(...)`, or it would stay when the file is deleted.
- Call `limits.take_call(model)` before any AI request. Let its `Paused` through.
- Raise `JobError("plain words", retry=...)` for a failure a person should understand. Never quote the file in it.
- To queue the next step, call `add(...)` in the function that saves.
- Three steps are for the whole file and take turns: `check_result`, `check_again`, then `build_result`. Each is only taken when the file has no earlier task left. The first two may add more pages to [read again](extraction.md#reading-a-page-again).
- `embed_invoices` isn't part of reading a file. Nothing waits for it, and the file's status ignores it.
- A step listed in `OPTIONAL` can fail without the file being marked as partly done.

## What a stop can cost

[`api/tests/crash/`](../api/tests/crash/) stops the worker at every point of every step: after the claim, before the save, inside it and right after it. The file must end exactly like one that was read without a stop. A new step needs a line in `CASES` there, or the tests fail.

- **A paid reply is lost** only when the stop falls between the reply and saving it, which takes a few milliseconds. The page is then asked about once more. Both requests are in `usage_counts`, so the limits still hold.
- **A page may be missing from its person's daily count** when the stop falls right between the claim and the count. Nobody loses anything by it.
- **Everything else** is saved in one transaction or done again, so no page is lost or doubled.
