# Agents

An AI agent such as Claude Code or Cursor can search and compare a person's files at `/mcp`, upload new ones and suggest corrections, with the [Model Context Protocol](https://modelcontextprotocol.io). The person makes a key on the website's page `/connect`, which also [connects the agent](#connecting).

## Connecting

The person presses the icon of their agent on `/connect`. The website makes a key and shows one thing to do:

| Agent | What the person does | How it was tried |
| --- | --- | --- |
| Claude Code, Codex, Gemini CLI | Pastes one command into a terminal | With the programs themselves |
| VS Code | Presses a link that opens it | Its settings with `code --add-mcp`. The link is as its documentation says |
| Cursor | Presses a link that opens it | Not tried. The link is as its documentation says |
| Another agent | Copies the address and key into its settings | |

The same setup by hand is below each one. A website can't write to a program's settings, so one press or paste is always left. The page then waits for the first call with the key, and says "Connected" by itself when it comes. The commands for Claude Code and Codex first remove an earlier `careguide`, because neither works with two. [`agents.ts`](../web/src/lib/agents.ts) has every command and link.

The key is part of the command or link, so a terminal's history may keep it. Cancelling the key on the page ends that.

## Tools

| Tool | Answers | Same as on the website |
| --- | --- | --- |
| `search_invoices` | Invoices by words, meaning and filters | `POST /search` |
| `get_document` | A file: how far it has got, its invoices, what wasn't read | `GET /documents/{id}` and its results |
| `get_invoice` | One invoice with its lines and doubts | the results of the file |
| `list_review_items` | What a person should still check, in one file or all | the review page |
| `compare_documents` | The differences between two files | `POST /comparisons` |
| `start_upload` | A private link for one new file, and then that it is being read. Needs a full key | `POST /documents` and its `complete` |
| `suggest_correction` | That a suggestion now waits for a person. Needs a full key | Nothing. A person doesn't need it |

Each one in [`tools.py`](../api/app/mcp/tools.py) calls the functions behind the website's own endpoints, so the answers and a person's limits are the same. **No tool can approve or change a value, clear a flag or delete anything.** That includes [one supplier for several invoices](corrections.md#the-same-supplier-on-several-invoices). `test_no_tool_approves_or_changes_a_value` tries every tool that the server lists while the database refuses each write to a value. It fails when a new tool isn't tried there.

`compare_documents` saves its comparison, as the website does. It overwrites nothing, and asking again for the same unchanged files gives the saved one. A read-only key can use it, because it changes nothing that was read.

What each tool says about itself (`annotations`) helps a client decide when to ask first:

| | `readOnlyHint` | `idempotentHint` | `openWorldHint` |
| --- | --- | --- | --- |
| The first four | yes | yes | no |
| `compare_documents`, `suggest_correction` | no | yes | no |
| `start_upload` | no | no, the second call starts the reading | yes, Google's AI reads the file |

None is destructive.

## Uploading

A file never goes through `/mcp`. The agent calls `start_upload` twice with the same name, size and SHA-256:

1. The first answer has a link, with a finished `curl` command. The agent runs it as it is, in the file's folder. The name is in it already, quoted for the shell, because a file's name can hold commands and whoever sent the file chose it.
2. The second call checks what arrived, exactly as the [website's `complete`](uploads.md), and starts the reading. If the file hasn't arrived, the answer is a link again. So an agent can't take a file for uploaded that isn't, and gets a new link when 15 minutes are over.

There is no second tool for this and no ID to remember. After that, `get_document` says how far the file is.

This suits agents that can run commands where the file is, such as Claude Code and Cursor. They work out the size and hash there too. An agent without a shell or a way to send a `PUT` can't upload.

- **The limits are those of the website**, and shared with it: kinds, 50 MB, 100 files a day, no file twice, and a link that stores one new file of exactly this size and type.
- **The warning is that of the upload box**, in the tool's description and in each answer: Google's free AI reads the files and people may see them, so no private documents, and when a file is deleted.
- **The link is a secret.** It is only in the answer. It isn't logged or kept, and the answer tells the agent not to show it. An agent's own program may still keep what it was told, and the link then works for up to 15 minutes, to store that one file.

## Suggesting a correction

`suggest_correction` takes one value (`invoice_id`, `field`, `line`), what it should be, a reason, and the `revision` that `get_invoice` gave. It adds a row to `suggestions` and changes nothing else: not the value, its status, a check, `to_review`, the revision, a comparison or the search. [corrections.md](corrections.md#suggestions-of-agents) says what becomes of it.

These are refused, with the reason:

- **A confirmed value**, whether checks or a person confirmed it. A suggestion there would ask about something that is settled. An agent that finds a mistake in one tells the person, who can change it.
- What was read already. Agreeing would look like approving.
- An invoice that has changed since the agent looked, or whose file is being read.
- What the field can't hold. It is understood [as a person's own correction is](corrections.md), and an amount must be text, so it stays exact.
- A value with a character that nobody can see. In a reason, each becomes `�`. A reason has at most 300 characters.

**An agent can't flood the review.** The same suggestion again is joined with the first one, from any key. One that the person dismissed isn't taken again. A value can have 3 different ones, 50 can wait in a file, and a person's agents can make 200 in a day (`suggestions_a_day_each`). **Cancelling a key takes away everything it suggested** that wasn't accepted, so one click ends a flood. A new key can suggest it again.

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
- **A search says how many it found.** `invoices_so_far` counts those skipped and those in the answer. When `next` is null, that is all of them, so no agent has to count a long list.
- **Someone else's file is "not found"**, exactly like one that doesn't exist.

## Keys

- A key is `cgk_` and 192 random bits. It is shown once. The database has only its SHA-256 hash, which is enough because a random key can't be guessed from it.
- The hash is what gets looked up, so the time an answer takes says nothing about the key.
- That a key works is never remembered: every call looks it up again. A cancelled one gets `401` on the next call.
- A person has at most 10. A `read_only` key can look, search and compare. A `full` one can also upload and suggest. When a read-only key tries, the answer says so and where to make another, and the history shows it as refused.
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

1. Write a function in `tools.py` that takes the owner and a model of its arguments, and calls what the website calls. Put what comes from files inside `from_documents`, and make values with `Spot`, so that their status, place and reason come along. Set `saves` if it writes anything, and `needs_full` if a read-only key shouldn't have it.
2. Add it to `TOOLS`. If it shows values, its description must say that only `confirmed` ones are facts.
3. Add it to the tries in `test_no_tool_approves_or_changes_a_value`, which fails until then.
4. Test its answer, wrong input and another person's document in [`test_mcp.py`](../api/tests/test_mcp.py), which asks through the SDK's own client over HTTP.
5. Run `make agents SAVE=1`. The report then says that the saved answers are out of date, also after a changed description. [`evals/agents/`](../evals/agents/README.md) says how to ask a live agent again.
