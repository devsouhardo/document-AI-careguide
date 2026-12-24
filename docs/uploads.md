# Uploads

Files go from the browser straight to the private bucket. The API never carries them.

1. The website works out each file's SHA-256 and sends the names, sizes and hashes to `POST /documents`, up to 20 at once.
2. The API answers for each file, in the same order: an ID and an upload link, or the reason this one can't be uploaded. One bad file never stops the others.
3. The browser sends each file to its link with `PUT`, using exactly the headers it was given.
4. `POST /documents/{id}/complete` checks what is stored and starts processing. A second call changes nothing.

`GET /documents/{id}` then gives the status until it is `done` or `failed`.

An [agent](mcp.md#uploading) with a full key does the same through one tool.

## What a link allows

One new file, of exactly the promised size and type, for 15 minutes. Google refuses anything else, and refuses a second upload once the file exists. Only the owner can complete it.

## What is checked afterwards

The browser's word is never enough. `complete` reads the stored file and compares:

| Check | If it fails |
| --- | --- |
| Size | "The stored file has a different size" |
| SHA-256 | "The stored file isn't the one you chose" |
| First bytes against the file's ending | "This file isn't really a PDF file", or "This file is a program" |

A file that fails is deleted from storage, and its document is `failed` with that reason.

## Limits

- PDF, JPG, PNG, TIFF, XLSX, XLS and CSV, up to 50 MB each.
- A file you already uploaded isn't stored again, and the answer names the earlier document. A file that failed before can be tried again.
- 100 files a day for each person.
- Beginning the same upload again (same person, name, size and hash) goes on with the unfinished one and isn't counted again. If the file had arrived, the answer has an ID and no link, and only `complete` is left.
- An upload nobody finishes is removed after a day, the next time a worker runs.
- Every file is [deleted for good](security.md#deleting) 7 days after its upload.

File names are only shown, never used to find a file.
