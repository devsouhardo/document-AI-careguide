# Background work

Reading a file is split into small tasks, usually one for each page. They wait in the `jobs` table, and a worker does them one by one. Each result is saved as soon as it exists, so a crash loses at most one page of work.

## A task's life

1. **Added** with `add(...)`. Adding the same task again does nothing.
2. **Claimed.** One statement picks a due task and marks it `running` for 3 minutes. It skips rows another worker holds, so two workers never take the same task.
3. **Done.** The slow part, such as an AI call, runs with no transaction open.
4. **Saved.** The result and `done` are written in one transaction, only if the claim is still ours. A task that ran twice therefore leaves one result.

If a worker dies, its claim runs out and the next worker takes the task. If a step fails, it waits 2 seconds, then 15, then 60, and after the fourth try it is `failed` with a plain reason. The other pages carry on.

When a file has no task left, it becomes `done`. Its `error` names any pages that failed. It becomes `failed` only when the whole file failed or no page could be read.

## The worker

`start_worker()` runs when an upload finishes. On the live site it starts the Cloud Run job named in `WORKER_JOB`; with `WORKER_JOB=local` it starts a process on your machine. Two uploads may start two workers, which is safe.

The worker exits when no work is left or the rest waits for a daily limit, so nothing keeps the database awake. After 20 minutes it starts its own replacement and exits, because Cloud Run stops a job after 30. `make worker` runs one by hand.

## Staying inside the free limits

[`limits.py`](../api/app/jobs/limits.py) counts every AI request before it is sent. All workers share the counts, so together they never go over.

| Limit | Default | Counted |
| --- | --- | --- |
| Requests in a minute | 15 for each Flash-Lite model, 5 for 3.8 Flash | Over the last 60 seconds |
| Requests in a day | 500 for each Flash-Lite model, 20 for 3.8 Flash | From midnight in California, as Google does |
| Pages in a day for each person | 200 | From the same midnight |

They are `ai_limits` and `pages_a_day_each` in [`settings.py`](../api/app/settings.py), and the environment can change them.

When a limit is reached, the task goes back to `waiting` until the limit resets. This isn't a failure and doesn't use up a try. Pages that were already read aren't read again.

- **A minute's limit** only slows the work. Nobody is told.
- **A day's limit** pauses the file. `paused_until` and `paused_why` say when it goes on and why, and the website shows both. The worker exits, so the database can sleep. Every day at 00:05 in California, Cloud Scheduler starts one worker to go on. On your machine, run `make worker`.
- **When Google itself says that a limit is reached**, everyone stops for a minute, or until tomorrow if Google names the daily limit or refuses 3 times in a row. So a limit that Google lowers also only pauses the work.
- **A second reading** never pauses a file until tomorrow. The page goes to a person instead.
- **The monthly limit for scans** is different: a scan fails with a reason, because waiting could take weeks.

## Adding a step

Write a function that takes a `Job`, does the slow part and returns a function that saves the result, then add it to `STEPS` in [`app/worker.py`](../api/app/worker.py):

```python
def count_words(job: Job) -> Save:
    words = slow_work(job.document_id, job.page_number)
    return lambda db: save_words(db, job, words)
```

- It must finish well inside the 3-minute claim, so give every outside call a timeout.
- It may run more than once. Anything it writes outside the database must be safe to repeat.
- Call `limits.take_call(model)` before any AI request. Let its `Paused` through.
- Raise `JobError("plain words", retry=...)` for a failure a person should understand. Never quote the file in it.
- To queue the next step, call `add(...)` in the function that saves.
- Three steps are for the whole file and take turns: `check_result`, `check_again`, then `build_result`. Each is only taken when the file has no earlier task left. The first two may add more pages to [read again](extraction.md#reading-a-page-again).
- A step listed in `OPTIONAL` can fail without the file being marked as partly done.
