# The labelled files

50 files with the right answers beside them, in two sets. [`files.csv`](files.csv) lists every file with its set, layout, kind and source.

| Set | Files | For |
| --- | --- | --- |
| `tuning` | 20 | Improving the system. Look at these as often as you like |
| `unseen` | 30 | Measuring it. **Never look at a mistake here to decide what to change** |

- 15 of the 30 unseen files are real: photos of paper receipts. The rest are samples written by other people, so the layouts aren't ours.
- The sets share no file and no layout. `api/tests/test_eval_data.py` fails if they do.
- `unseen.lock` holds a fingerprint of every unseen file and label, and the same test fails when one changes. Correcting a wrong label is allowed: write a new lock with `make evals-lock`, and say why in the PR.

Nothing here is a private or customer document. Samples that showed a real person's details were left out.

## Labels

`<file>.label.json` holds what is printed. Null means the value isn't printed, or has more than one meaning, such as `$`. Fields in `not_labelled` are never scored.

| Files | Who labelled them |
| --- | --- |
| Public samples and `boat-hire.xlsx` | By hand, every field, then checked by a person before any result was seen |
| `cord-*` | The dataset. It has no number, date, supplier or customer, because they are blurred, and no currency. Two names in `cord-16.jpg` were corrected by hand: the dataset has `IVANGGO` and `IVINERAL` for a badly printed `MANGGO` and `MINERAL` |
| `fatura-*` | The dataset. It doesn't give the text of the lines |
| `fixtures/*` | Our own generator, which knows what it drew |

Choices that apply everywhere:

- The customer is who the invoice is billed to, even when another name is printed as the customer.
- A date such as `03/01/2026` is labelled when the rest of the page shows which order it uses.
- The total leaves out earlier balances and amounts already paid.
- Extras on a receipt, such as a topping, are lines of their own.

## Sources and licences

| Source | Where from | Licence |
| --- | --- | --- |
| `cord` | [CORD v2](https://huggingface.co/datasets/naver-clova-ix/cord-v2), by Seunghyun Park and others, Clova AI: *CORD: A Consolidated Receipt Dataset for Post-OCR Parsing* (2019). Saved again as smaller JPEGs, and prices written as plain numbers | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| `fatura` | [FATURA](https://zenodo.org/records/10371464), by Mahmoud Limam, Marwa Dhiaf and Yousri Kessentini: *FATURA: A Multi-Layout Invoice Image Dataset* (2023). Pictures unchanged, labels rewritten in our format | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| `azure-sdk` | [azure-sdk-for-python](https://github.com/Azure/azure-sdk-for-python), © Microsoft | MIT |
| `azure-rest-samples` | [cognitive-services-REST-api-samples](https://github.com/Azure-Samples/cognitive-services-REST-api-samples), © Microsoft | MIT |
| `markitdown` | [markitdown](https://github.com/microsoft/markitdown), © Microsoft | MIT |
| `google-samples` | [document-ai-samples](https://github.com/GoogleCloudPlatform/document-ai-samples), © Google | Apache 2.0 |
| `textractor` | [amazon-textract-textractor](https://github.com/aws-samples/amazon-textract-textractor), © Amazon | Apache 2.0 |
| `drafthorse` | [python-drafthorse](https://github.com/pretix/python-drafthorse), © Raphael Michel | Apache 2.0 |
| `zugferd-corpus` | [ZUGFeRD corpus](https://github.com/ZUGFeRD/corpus), © its contributors | Apache 2.0 |
| `horstoeko` | [zugferd](https://github.com/horstoeko/zugferd), © Daniel Erling | MIT |
| `factur-x` | [factur-x](https://github.com/akretion/factur-x), © Alexis de Lattre, Akretion | BSD 3-Clause |
| `careguide` | Made for this project, with invented names | This repo's own |

Each licence allows copying the file with this credit. The files are unchanged unless the table says so.
