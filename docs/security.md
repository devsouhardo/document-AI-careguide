# Security and privacy

What the app protects, how, and which test proves it. Each of these tests fails when its rule is removed. Then [what is not protected](#what-is-not-protected). This is not a formal audit.

## What is protected

### Who sees what

| Rule | Test |
| --- | --- |
| Every endpoint needs a valid token, made for our website. See [auth.md](auth.md) | `test_every_endpoint_refuses_a_bad_token` in [`test_auth.py`](../api/tests/test_auth.py) |
| Someone else's file, result or comparison is `404`, as if it didn't exist | `test_a_second_person_finds_nothing`, there too. For the search, `test_nobody_finds_someone_elses_invoices` in [`test_search.py`](../api/tests/test_search.py) |
| Only our website may call the API from a browser | `test_only_the_website_may_call_from_a_browser` in [`test_main.py`](../api/tests/test_main.py) |
| An upload link stores one new file, of one size and type, within 15 minutes | `test_the_link_is_for_one_file_size_and_type_for_a_short_time` in [`test_uploads.py`](../api/tests/test_uploads.py) |
| A link to the picture of a page works for 15 minutes, and only its owner can get one | `test_a_page_has_a_picture_that_fits_its_boxes` in [`test_documents.py`](../api/tests/test_documents.py) |

### Limits

| Limit | Default | Test |
| --- | --- | --- |
| Requests in a minute for each person | 300 in each API process. The website waits and sends the request again by itself | `test_one_person_can_only_send_so_many_requests_a_minute` in `test_auth.py` |
| Uploads in a day for each person | 100, at most 20 at once, 50 MB each | `test_one_person_can_only_upload_so_many_files_a_day` and `test_files_that_cannot_be_taken_say_why_without_stopping_the_rest` in `test_uploads.py` |
| Pages read in a day for each person | 200 | `test_a_persons_own_limit_stops_only_their_files` in [`test_limits.py`](../api/tests/test_limits.py) |
| Searches by meaning in a day for each person | 200 | `test_only_a_search_that_was_sent_counts_for_the_person` in `test_search.py` |

They are in [`settings.py`](../api/app/settings.py).

### Uploaded files

| Rule | Test |
| --- | --- |
| The stored file must have the promised size, hash and kind. A program is refused | `test_the_stored_file_is_checked` in `test_uploads.py` |
| A file name is only shown. Folders and hidden characters are cut off, and it never decides where a file is stored | `test_file_names_are_only_names` in `test_uploads.py` |
| A file is opened in a second process with limited time and memory | `test_a_file_that_hangs_or_crashes_the_reader_fails_and_the_worker_carries_on` and `test_a_file_that_needs_too_much_memory_is_refused` in [`test_inspect.py`](../api/tests/test_inspect.py) |
| A small file that unpacks into a huge one is refused | `test_a_small_file_that_unpacks_into_a_huge_one_is_refused` in [`test_sheets.py`](../api/tests/test_sheets.py) |
| A formula is never worked out. In a workbook, only the result that Excel saved is used, and in a CSV file it is plain text | `test_a_formula_without_a_saved_result_is_reported` and `test_a_cell_that_starts_a_formula_stays_text` in `test_sheets.py` |
| The text of a page is sent to the AI as data, apart from our instructions | `test_the_pages_text_cannot_leave_its_place_in_the_request` in [`test_extraction.py`](../api/tests/test_extraction.py) |
| An amount that the AI names but the page doesn't show is never taken as fact | `test_when_the_ai_sees_another_total_ocr_settles_it` in [`test_route.py`](../api/tests/test_route.py) |

There is no export to a spreadsheet yet. One that is added must keep a value such as `=2+3` from becoming a formula again.

### Deleting

Files are deleted for good **7 days** after their upload (`files_kept_days`), or when their owner presses "Delete this file". Both go through [`app/documents/deletion.py`](../api/app/documents/deletion.py):

1. In one transaction, the document leaves the database with everything that points at it: text, results, evidence, corrections, comparisons and their decisions, saved AI replies, vectors, tasks and history. Its ID goes into `deletions`. From here on nobody can open it.
2. A worker empties the file's folder in storage. It holds the file itself, the pictures and words of its pages, and what OCR said. If that fails or the worker stops, the ID is still there and the next worker tries again.
3. After a day the folder is emptied once more, because an upload link or a stopped worker could still have put something there. Then the ID goes too.

| Rule | Test in [`test_deletion.py`](../api/tests/test_deletion.py) |
| --- | --- |
| Nothing is left in any table or in storage. A new table or a new kind of object that isn't covered makes the test fail | `test_nothing_is_left_of_a_deleted_file` |
| Old files go without anyone visiting | `test_old_files_go_without_anyone_asking` |
| A stop halfway loses no file | `test_a_stop_right_after_the_database_loses_no_file` |
| Deleting while the file is being read leaves nothing, whatever the worker still writes | `test_deleting_while_a_file_is_read_leaves_nothing` |
| One failure doesn't stop the others, and many files don't keep a worker busy | `test_one_file_that_cannot_be_deleted_does_not_stop_the_others`, `test_many_old_files_do_not_keep_one_worker_busy` |

**When.** Every worker does this beside its other work, for at most 8 minutes. Cloud Scheduler starts one every day, so an old file goes at most a day after its 7 days, unless the deletion fails or there are too many for one worker.

**A second safety net.** Once somebody has applied [`file-cleanup.json`](../infra/file-cleanup.json) to the bucket, the bucket itself deletes every object after 10 days. `infra/setup.sh` applies it, a deployment doesn't. Everything above works without it. It catches what the app has lost track of, for example after the database was replaced or restored. It can't be the only way, because it knows nothing of the database and Google doesn't promise when it runs. A test keeps it at least 2 days behind the app's default. Raising `files_kept_days` means raising it too.

**What stays.** The history of a file (`processing_history`) goes with the file, also who corrected what. The counts for the limits stay: a person's ID, a day and a number. The bare ID of a deleted file stays for a day.

### Logs

| Rule | Test in [`test_logs.py`](../api/tests/test_logs.py) |
| --- | --- |
| Our logs hold no text from a file, no file name and no key | `test_reading_correcting_searching_and_deleting_logs_nothing_private` |
| The libraries that open a file may warn with words from it, so the process that runs them prints nothing | `test_opening_a_file_prints_nothing_from_it` |
| Of an error, only its type and where it happened are logged, because its message may quote a file | `test_a_request_that_breaks_is_logged_without_its_message`, `test_a_step_that_breaks_is_logged_without_its_message`, `test_a_worker_that_breaks_prints_no_message` |
| The address of a request to the API never holds words, only IDs and numbers. That is why the search is a `POST` | `test_an_address_never_holds_words` |

### Code

CI stops a deployment when it finds a secret anywhere in the git history (`make secrets`) or a known security bug in a dependency (`make audit`). [`test_scans.py`](../api/tests/test_scans.py) checks that both run and that a deployment waits for them. One bug in Pillow has no fix yet and is in a part that we don't use. The scan ignores it only until there is a fix.

## What is not protected

- **Google sees the documents.** Pages go to the free tier of the Gemini API. [Its terms](https://ai.google.dev/gemini-api/terms) say that Google uses the content to improve its products, that human reviewers may read it, and not to send anything sensitive, confidential or personal. Deleting a file here doesn't delete what Google has. The upload box says so. Scans also go to Document AI, which [doesn't store them or train on them](https://docs.cloud.google.com/document-ai/docs/security).
- **The database's own history.** Neon can restore an earlier moment. On its [free plan](https://neon.com/docs/introduction/restore-window) that is the last 6 hours, so a deleted text can be brought back for that long by whoever has access to the Neon account. A longer window or a snapshot made by hand would keep it longer. After restoring, the next worker deletes what is too old again, but not what a person had deleted.
- **Cloud Run's request logs.** Google keeps them for [30 days by default](https://docs.cloud.google.com/logging/quotas). They hold the address of every request with the IDs in it, the time, the person's IP address and their browser. We don't control what is in them. Searches made before the search became a `POST` are in there until they expire.
- **The website's address.** The search page keeps the words in its own address, so that a search can be reloaded and shared. They are in the browser's history, and reach Cloudflare when the page is opened or reloaded with them.
- **A link is for whoever has it.** Somebody who gets a copied link to a picture can open it for up to 15 minutes, or until the file is deleted.
- **Text can still mislead the AI.** Keeping it apart from our instructions makes that harder, not impossible. What protects a result are the [checks](extraction.md) and the person who answers the questions.
- **No scan for viruses.** The kind of a file is checked and it is opened with limits, but nobody looks for malware in it.
- **People with access to our accounts** at Google Cloud, Neon, Clerk or Doppler can read what is there. We don't encrypt files ourselves.
- **Deleting an account.** Clerk keeps the account. Its files here go after 7 days as all others do.
- **Clerk's development mode.** See [auth.md](auth.md#the-live-site-uses-clerks-development-mode).
- **A flood of requests from strangers.** They are refused without touching the database, but nothing slows them down. The API's two instances and the spend cap in [deploy.md](deploy.md#limits-on-cost) limit what it can cost.
