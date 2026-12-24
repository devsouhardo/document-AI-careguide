# Agents

An AI agent such as Claude Code or Cursor can search and compare a person's files at `/mcp`, with the [Model Context Protocol](https://modelcontextprotocol.io). The person makes a key on the website's page `/connect`, which also has the setup for both agents.

## Tools

| Tool | Answers | Same as on the website |
| --- | --- | --- |
| `search_invoices` | Invoices by words, meaning and filters | `POST /search` |
| `get_document` | A file: how far it has got, its invoices, what wasn't read | `GET /documents/{id}` and its results |
| `get_invoice` | One invoice with its lines and doubts | the results of the file |
| `list_review_items` | What a person should still check, in one file or all | the review page |
| `compare_documents` | The differences between two files | `POST /comparisons` |

Each one in [`tools.py`](../api/app/mcp/tools.py) calls the functions behind the website's own endpoints, so the answers and a person's limits are the same. **No tool can approve or change a value**, also not [one supplier for several invoices](corrections.md#the-same-supplier-on-several-invoices). A test tries every tool while the database refuses each write to a value.

`compare_documents` saves its comparison, as the website does, so it is the only tool that isn't marked as read-only (`readOnlyHint`). It overwrites nothing. Asking again for the same unchanged files gives the saved one. A read-only key can use it, because it changes nothing that was read.

## What an answer says

[`answers.py`](../api/app/mcp/answers.py) keeps these rules for every tool:

- **An unconfirmed value can't be mistaken for a fact.** It is called `unconfirmed_value`, never `value`, and says `why`: for example, that the lines don't add up to the total. Each answer counts them in `unconfirmed_values`. The text and the structured content are the same JSON, because some agents read only one of them.
- **A value that nobody looked at says so.** When a person's answer about [another invoice with the same supplier](corrections.md#the-same-supplier-on-several-invoices) settled it, it is confirmed and `settled_by_answer_on` has the ID of that invoice. The results of `POST /search` have it too.
- **One question is one item.** `list_review_items` has as many items as `to_review` [counts](documents.md#the-list). A supplier that several invoices share is one, `same_supplier`, and `same_on` lists every invoice that the answer settles. Over 300, `same_on_not_shown` says how many more there are. Its link opens that one question on the website.
- **An empty value has its reason**, in `empty_because`.
- **Every value has its place**, in `found_at`: page and box, or sheet and cell. `open` is a link that shows it on the website. Discounts and charges have only their amount, as `unconfirmed_value`: the [result format](result-format.md) keeps no place for them, and no check is about one alone.
- **What a file says is data.** All of it is inside `from_documents`, as JSON strings, so it can't change the shape of an answer. Each answer begins with a `notice` that says so. Errors are only in our own words.
- **Nothing is hidden.** A document can hide a message for an AI in characters that nobody can see, or turn its text around. Each such character becomes `�`, which the notice explains, so a changed text never looks like the original. The website shows the text as it was read. [`hidden.py`](../api/app/mcp/hidden.py) does this for every text of every answer, in one place. It keeps what languages need: a single joiner after a letter or emoji that takes one, as in Bengali and Persian, and a single mark of direction in Arabic or Hebrew text.
- **Nothing is cut without a word.** An answer has at most 40,000 characters, because Claude Code moves a longer one than 50,000 out of the conversation. `next` holds the arguments that get the rest. It counts by position, so when a person answers or a file changes between two calls, something can be left out or come twice. The tools say so. A text over 300 characters ends with a note that it was cut.
- **Someone else's file is "not found"**, exactly like one that doesn't exist.

## Keys

- A key is `cgk_` and 192 random bits. It is shown once. The database has only its SHA-256 hash, which is enough because a random key can't be guessed from it.
- The hash is what gets looked up, so the time an answer takes says nothing about the key.
- That a key works is never remembered: every call looks it up again. A cancelled one gets `401` on the next call.
- A person has at most 10. `full` allows no more than `read_only` until there are tools that upload or suggest (#49).
- `make secrets` finds a key that was committed.
- Nobody can guess 192 bits, but a stranger's tries could keep the database awake. One with the wrong shape never reaches it, and neither does one that was wrong before. An address can try 20 other wrong keys a minute in each process, and then gets `429`. A key that worked in this process is never held back. A good key that is new to the process can have to wait up to a minute, if someone at the same address is trying keys. Someone with very many addresses isn't stopped.

## Limits and history

All keys of a person together may make 2,000 calls a day (`agent_calls_a_day_each` in [`settings.py`](../api/app/settings.py)). Every call counts, also one of a tool that doesn't exist. The limits on searches count as well, and so does the limit on requests in a minute, which the website and all keys share: over it, the answer is `429` and says how long to wait.

Each call is kept in `agent_calls` with its key, tool, outcome and time, before the answer is given. What was asked, what was answered and which file it was about aren't kept. Of the calls over the limit, only the first of a day is kept. After 90 days a call is removed, by the next ones that anyone's agent makes. The logs hold only the kind of an error and where in the code it happened. That goes for the SDK too, whose own log lines are replaced. The page shows the latest 50.

## Transport

The official Python SDK, `mcp`, speaks the protocol over streamable HTTP. It serves the current version of the specification and the one before it, which is what agents use today. It has a fixed version, and adds about 30 MB of memory.

- **There are no sessions**, because Cloud Run may send the next one to another instance.
- **The `Origin` is checked**: another website gets `403`. Agents send none.
- The origin and the key are checked before the body is read, which can have at most 64 KB.

## Adding a tool

1. Write a function in `tools.py` that takes the owner and a model of its arguments, and calls what the website calls. Put what comes from files inside `from_documents`, and make values with `Spot`, so that their status, place and reason come along. Set `saves` if it writes anything.
2. Add it to `TOOLS`. Its description must say that only `confirmed` values are facts.
3. Test its answer, wrong input and another person's document in [`test_mcp.py`](../api/tests/test_mcp.py), which asks through the SDK's own client over HTTP.
