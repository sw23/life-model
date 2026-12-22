# planning: a local adviser for a household's finances

Give it a household spec, or a written description of one, and it says where the household stands, what to change next and
what to change later. Every recommendation is a change to the household that was simulated on the same possible futures as
the household left as it is, and kept only when the difference holds up. Everything runs on this machine.

```bash
python -m planning.adviser household.yaml            # advice for a household spec
python -m planning.intake description.txt            # from a plain-language description to the same advice
```

> **This is not financial advice.** Outputs are **simulation-grounded educational decision support**: they describe
> outcomes the life-model simulator projects for a household under stated assumptions and inherit the package's
> use-at-your-own-risk posture. They are not fiduciary or personalized advice and are not a recommendation to buy or sell
> any security. The simulator's return assumptions bound every answer.

## How it is organised

| Part | What it is | Start with |
|---|---|---|
| [`adviser/`](adviser/README.md) | The adviser: steps a household can take, paired simulation, the search, spending rules, the report | `adviser/advise.py` |
| [`intake/`](intake/README.md) | From a description to a household spec: a form, a reader, a review, the questions still open | `intake/session.py` |
| [`lab/`](lab/README.md) | What the adviser is built and tested with: generated households, datasets, benchmarks, tuned rules | `lab/generate.py` |

**A part imports itself and the ones above it in this table, never one below** (`tests/test_layers.py` checks it, imports
inside functions included). So the adviser runs without the lab, and without the language model's libraries: advice needs only
`life_model`, `numpy` and, for the trade-off remedies, `gymnasium`.

`planning/` is not part of the published `life-model` package. `data/`, `checkpoints/` and `reports/` hold local files
(`paths.py`); git ignores them except a small sample dataset.

## What the measurements say

- **Working longer and adjusting spending help households at risk.** A rule tuned on generated households beat the adviser
  there, so its useful parts became the trade-off remedies. They stay opt-in (`--tradeoffs`) until enough households have
  been measured ([Trade-off remedies](lab/tuning/README.md#where-the-tuned-rules-gain-comes-from-and-trade-off-remedies)).
- **Deciding every month instead of every year adds little**: 1 to 3% of what a rule itself gains
  ([Tuning](lab/tuning/README.md#tuning-and-scoring-a-rule)).
- **The language model reads the description and decides nothing.** A person confirms what it read, because unattended it
  invents a value in about one household in five ([Verdict](lab/intake/README.md#verdict-against-the-bar)).

All of it was measured on generated households. How well the adviser serves a real one is not known.

## Privacy and synthetic-only rules

Real household files live in the git-ignored `my-models/` directory. Two rules hold for
everything this package produces:

1. **Nothing from a real household reaches a tracked file, a dataset or a model.**
2. **Training and evaluation use generated households only**, so no model is fitted, tuned or
   judged on a real household. A real household is an input at inference time and nowhere else:
   never a training example, an evaluation case, a held-out set, or the basis for choosing a
   prior, a reward constant or a hyperparameter.

In practice:

- Generators take a seed and a configuration, never a file.
- Training, evaluation and data-generation entry points accept only generated specs and refuse a
  path inside `my-models/`.
- The adviser's runtime makes no network calls; a session for a real household writes its outputs
  only to the screen, under `my-models/`, or to a file outside the repository, never to a path git
  would track.
- Generated datasets, checkpoints and scratch reports stay local (`.gitignore`); only a small
  sample dataset (`planning/data/sample_*.jsonl`) and its datasheet are committed.

### How the rules are enforced

| Guard | Where | What it does |
|---|---|---|
| `require_synthetic_source(path)` | `planning/adviser/guards.py` | Raises `PrivateSourceError` for a path that is, or resolves through symlinks to, a location inside any `my-models` directory (any case, any depth) or inside this repo's private directory wherever its own symlinks lead. Lexical plus `os.path.realpath`: it never opens the file. Every entry point that trains, evaluates or generates data calls it on each path it is given. |
| `assert_seed_reproducible(generate, seed)` | `planning/adviser/guards.py` | Calls a generator twice with one seed and requires byte-identical serialized output, naming the first differing byte, line and column otherwise; `other_seed=` also requires a different seed to change the output. Generator tests use it to show the output is a function of the seed and the code alone. |
| `network_disabled()`, `@offline` | `planning/adviser/guards.py` | Inside the block, opening any non-`AF_UNIX` socket, connecting an existing one, or a name lookup raises `NetworkDisabledError` (an `OSError`), and every attempt is recorded on the yielded guard, even one a client swallowed. Local sockets, process pools, asyncio and file IO keep working; the previous state is restored on exit. It guards the current process only. |
| `scripts/check_private_leak.py` | pre-commit hook `check-private-leak` | Collects distinctive values from the files in `my-models/` and fails when one appears in a staged file, never printing the value. |

Where `my-models/` does not exist (CI, another machine) the leak check exits 0 with a one-line
note; the guards in `planning/adviser/guards.py` apply everywhere.

### The leak check

```bash
python scripts/check_private_leak.py                 # the staged files (read from the index)
python scripts/check_private_leak.py path/to/file.md # named files (read from disk; what pre-commit passes)
python scripts/check_private_leak.py --all-tracked   # every tracked file
```

It reads every file under `my-models/` (`--private-dir` names another directory) and collects:

- **strings**: the values of `key: value` and `key = value` lines, YAML list items, quoted strings,
  runs of two or more capitalized words, email addresses, JSON string values, CSV cells, notebook
  cell sources and text outputs, and the private files' and directories' own names. A whole value
  of one to six words counts when it has an uppercase letter, a space, both letters and digits, or
  an `@`; each word of four or more characters counts when it is capitalized or mixes letters and
  digits (and, in file names and `id`/`name`/`owner` values, when it is lowercase). Matching is by
  the sequence of letter/digit words, ignoring case and punctuation.
- **numbers**: a number with at least four significant digits that is not round and not a year
  (1900 to 2199), compared after dropping `$`, thousands separators and trailing fractional zeros.
  `98,765.43`, `12,540` and `4821` count; `52000`, `1,000,000`, `7.25` and `2025` do not.

A value found in at least three tracked files at HEAD other than the file being checked is treated
as common and not reported, which keeps ordinary words quiet without a word list. The limit: a
private value that is also an ordinary word in this repo is never reported, and neither is one
that has already leaked into three or more other committed files. To declare a value not private,
list it in `my-models/.leak-check-allow` (one per line), which stays private with the rest.

A finding names the file, line and column and a short id that is a keyed hash, random per run:

```text
docs/notes.md:12:5: matches a private string [id 3fa9c1d2]
```

It does not see binary files (only their names), values of three or fewer letters, numbers with
fewer than four significant digits or written another way (`98.8k`, rounded, spelled out), values
split across lines, or commit messages. The full rules are in the script's docstring.

## Setup and tests

```bash
pip install -e . -r requirements.txt -r requirements-dev.txt -r planning/requirements.txt
python -m pytest planning/tests -m "not slow" -n auto   # or: tox -e planning
```

`planning/requirements.txt` covers the tests and the lab. The language model that reads descriptions has its own
([Running it offline](intake/README.md#running-it-offline)); `--extractor pattern` needs none.

CI runs the fast tests on every pull request. The slow ones, searches and tuning runs of minutes each, are run by hand.
The tests build every private directory and git repository they need in a temporary directory; they never read
`my-models/`. Run from the repo root.
