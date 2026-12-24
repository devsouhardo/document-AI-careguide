# Use of AI

Where AI is in the product, how AI helped to build it, and whose data was used.

## In the product

| Model | What it does | Its instructions |
| --- | --- | --- |
| `gemini-3.1-flash-lite` | Copies the values from each page | [`read-invoice-v1.md`](../api/prompts/read-invoice-v1.md), and [`read-scan-v1.md`](../api/prompts/read-scan-v1.md) for a scan |
| `gemini-3.1-flash-lite` | Matches the column headings of a spreadsheet that our own list doesn't know | [`match-headings-v1.md`](../api/prompts/match-headings-v1.md) |
| `gemini-3.5-flash-lite` | [Reads a page again](extraction.md#reading-a-page-again) when a check failed | The same as the first reading |
| `gemini-3.8-flash` | Reads it a third time when those two disagree | The same |
| `gemini-embedding-2` | Makes the vectors for the [search by meaning](search.md#by-meaning) | None |
| Google Document AI | Reads the text of [scans and photos](files.md#scans-and-photos) | None |

No AI decides that a value is right. Our own code checks it, and a person answers the rest. An [agent](mcp.md) that is connected can look and suggest, and [can't approve anything](security.md#who-sees-what).

What the user should know about privacy is in [security.md](security.md#what-is-not-protected).

## In building it

Most of this repo was written by AI: code, tests, documentation and pull requests. The tool was [Claude Code](https://claude.com/claude-code), run in T3 Code.

| Model | What it did |
| --- | --- |
| Claude Opus 5.6 | Wrote the code, tests and documentation, one issue at a time |
| Claude Sonnet 5.6 | Checked many of the pull requests in a separate session |
| Claude Haiku 5.5 | Looked up facts in the documentation of outside services |

- **A person** set the goals and the order of work, and chose what was built.
- **No pull request has a written review by a person on GitHub.** What stands in for it are the checks that every one had to pass, and the measurements in [architecture.md](architecture.md#what-was-tested). Read the code with that in mind.
- **AI also judged AI in one place:** the answers in [`evals/agents/`](../evals/agents/REPORT.md) were read by Claude Opus 5.6, and the report says so at each one. The accuracy in [`evals/report.md`](../evals/report.md) is counted by [code](../evals/score.py) against labels.

The models are from the history of the tool, which isn't public. All else can be checked here.

## Data

The labelled files are public samples and drawings of our own. [`SOURCES.md`](../evals/data/SOURCES.md) names each source, its authors and its licence, and says who labelled what. The largest are:

- **CORD**, photos of receipts: Seunghyun Park and others, Clova AI, 2019. CC BY 4.0.
- **FATURA**, pictures of invoices: Mahmoud Limam, Marwa Dhiaf and Yousri Kessentini, 2023. CC BY 4.0.

No model was trained on them, or on anything else.
