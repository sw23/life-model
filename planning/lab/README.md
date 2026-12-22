# planning/lab: what the adviser is built and tested with

Generated households, the datasets and benchmarks made from them, and the rules tuned on them. Nothing here runs when
someone asks for advice.

> The generated mix of households is chosen for coverage, not drawn from a population, so no result is a population
> statistic.

| Module | What it does |
|---|---|
| `scenarios` | The scenario generator (see "Scenario generator" below): `sample_household(seed, config)` / `sample_households(n, root_seed, split=)` return seeded synthetic households as validated household specs; `facets.py` (the facets and the impossible combinations), `ranges.py` (the design ranges), `build.py` (spec construction), `sampler.py`, `holdout.py` (held-out combinations and the held-out economy), `coverage.py` (`python -m planning.lab.scenarios.coverage`) and `calibration.py` (`python -m planning.lab.scenarios.calibration`: shortfall bands overall and by facet value, and the raised-spending pass; it runs the simulator, generation never does). |
| `generate.py` | `python -m planning.lab.generate`: the dataset generator (households by seed, the search on each, sharded and resumable, failures and a datasheet), the checked-in sample and the reproducibility check. |
| `records.py` | The dataset's record format (see "Dataset" below): one JSON line per (household, profile), `build_records`, `dump_record` / `load_record` / `read_records` with validation (an unknown `record_version` is refused), and `label_usability` (which outputs of a record were measured). |
| `benchmark.py` | `python -m planning.lab.benchmark`: the four-profile, full-budget comparison that decides whether the trade-offs are on by default, with its households, futures and verdict fixed in code. |
| `oracle.py` | `python -m planning.lab.oracle`: the search on one household, with everything it found. |
| `lever_measure.py` | What the timing of each lever is worth ([measurement](lever_measure.md)). |
| `lever_checks.py` | Comparisons of two trials on the engine's own monthly records. |
| `tuning` | Decision rules tuned on generated households, and what they add to the adviser ([tuning](tuning/README.md)). |
| `intake` | Generated descriptions, the scoring of readers, the fine-tuning ([intake](intake/README.md)). |

## Scenario generator

`planning/lab/scenarios/` turns a seed into a synthetic U.S. household spec. A household is one value of each
facet (household, children, life stage, income level and type, savings level, account mix, housing, debts,
state, health, insurance, an upcoming event, allocation, economy, spending pressure); the sampler draws the
facets uniformly among the combinations that can exist, then `build.py` draws every number from the design
ranges in `ranges.py`. The output is a function of the seed, the config and `GENERATOR_VERSION` alone: no
file, environment variable or clock is read, the same seed gives a byte-identical spec whatever else is drawn,
and the generator never runs the simulator. Every spec validates with no errors and no warnings.

**Design ranges, not a population.** Every range is chosen for coverage and coherence, not estimated from
real households, so no statistic of the generated mix describes a population.

**Coherent households.** Each amount is drawn from its range and then held to what the household's income
carries: housing, debt payments, children's costs and premiums each to a share of income, all fixed costs
together to a share of take-home pay (scaled down alike past it), a saving plan to what is left, planned
costs (a down payment, a large expense, college) partly saved or budgeted ahead. A household with little saved
plans to retire, retires early and claims Social Security only when it can.

**Spending pressure.** The `spending_pressure` facet (`comfortable`, `balanced`, `stretched`,
`overextended`) sets how hard living spending presses on what the household can sustain. A worker
household's spending is a drawn share of what its expected retirement resources carry over its life
(Social Security, a pension, a lasting draw on savings that grow at a real return set by its allocation, its
planned saving and employer match), held to a ceiling of its take-home budget after fixed costs; past the
ceiling a balanced, stretched or overextended household funds the difference by saving less. A retiree's is a
drawn share of its income and lasting draw on savings. The caps above hold for every value, so an
overextended household spends too much, not on things it cannot carry. Two combinations cannot exist: a
household with nothing saved retiring early, and a retiree with nothing saved spending past its income.

**Planned retirement spending.** A worker household writes the step down as a person would: a
`change_spending` event with a percent change (`RETIREMENT_SPENDING_RATIO`, a 70-90% design range of the
working-years level) dated to each earner's retirement age (the early-retirement age when an early retirement
moves it), split between two earners by pay so the steps multiply to the drawn ratio. Each holder of the
household's spending gets each earner's event: ids `retirement_spending_<earner>` for a single person and
`retirement_spending_<earner>__<holder>` for a couple. A retired household's spending is already its retired
level.

**Couples.** Each adult holds half of the household's living spending (`SPOUSE_SPENDING_SHARE`) and both
carry the same `spending.survivor_pct`, so whichever spouse dies first the survivor keeps a drawn share of
the couple's spending (`SURVIVOR_SPENDING_SHARE`, a 60-80% design range: well over half, less than all).
After a death the deceased's own planned step-down events are skipped by the engine and the survivor's apply
to their whole, enlarged budget. An earner who dies before retiring still has their planned step applied to
the survivor's budget at the date they would have retired (the engine fires an event dated by a person's age
whether or not that person is alive); a spec cannot condition it on the earner being alive.

**Calibration.** As written, on the stochastic economy, the training mix targets: at most 5% of households
short in at least 90% of trials, at most 12% in at least half, 20-30% in at least 10% (at risk or worse), and
35-55% in any; and of the comfortable households (short in under 5% of trials), 30-60% short in at least 10%
once their living spending is raised 30%. `python -m planning.lab.scenarios.calibration --n 320 --trials 32
--workers 6` reports the bands overall and by facet value; a slow test (`test_scenarios_calibration.py`)
checks the targets on a fixed sample. The raised-spending target is not met: about 22% of the comfortable
households cross into risk at +30% spending, and pressing the mix hard enough to reach 30% puts more than 30%
of households at risk as written; the slow test holds that share above a floor of 15%.

**Held out.** Four facet combinations never appear in training (`split="heldout"` draws only them), and
`with_held_out_economy(spec)` gives a household the held-out economy: the levels of the engine's
high-inflation scenario written into its `economy` block (fixed rates and stochastic means alike), so its
trials still draw random economies.

## Dataset

`python -m planning.lab.generate` turns generated households into records by running the search
oracle on each. Its inputs are seeds and counts only (root seed, number of households, split, profile
policy, budget name, trial seed, workers, output directory): there is no option for a household spec,
so nothing in the dataset path reads a user-supplied household. Every path it is given goes through
`require_synthetic_source`, and the run executes under `network_disabled` in the parent and in every
worker.

The datasets in `planning/data/` other than the checked-in sample were made with result version 5, before
the engine and objective changes of result version 6 (phase-out MAGI, HSA months, mid-year `max` 401(k),
the mortgage-rate series, conversions after the required distribution, the earliest Social Security
month, an owned home's housing in the objective). `generate verify` reports their records as stale; a
reader tells them apart by `search.result_version`. The sample is regenerated with the current code.

```bash
python -m planning.lab.generate run --split train --root-seed 1 --households 1000 --workers 4 --out planning/data
python -m planning.lab.generate run --split validation --root-seed 1 --households 150 --workers 4 --out planning/data
python -m planning.lab.generate run --split heldout_combo --root-seed 1 --households 100 --profiles all --out planning/data
python -m planning.lab.generate verify planning/data/train.jsonl -k 5    # regenerate 5 records, compare bytes
python -m planning.lab.generate sample --workers 4                      # regenerate the checked-in sample
```

A run writes `<name>.jsonl` (the records, sorted), `<name>.datasheet.json` and `.txt`, and, when a search
raised, `<name>.failures.jsonl`, with its shards and manifest in `<out>/.work-<name>/` (`--work-dir`
moves them). `--name` sets the file stem (default: the split).

### Splits

Every household seed belongs to exactly one split, by a hash of the seed alone (`split_of_seed`, a bucket
in 0..999): `train` 0-699, `validation` 700-799, `test` 800-899, `heldout_combo` 900-949,
`heldout_economy` 950-999. A split's households are the seeds of the stream
`household_seed(root_seed, i)`, `i = 0, 1, ...` (the stream `sample_households` uses), that fall in its
bucket, in stream order. So the first `n` households of a split do not depend on how many are drawn, and
no two splits share a household seed whatever root seeds they are drawn from. Then:

| Split | Household |
|---|---|
| `train`, `validation`, `test` | `sample_household(seed)`: the sampler's training split, which never draws a held-out facet combination; the household's own economy. |
| `heldout_combo` | `sample_household(seed, SamplerConfig(split="heldout"))`: held-out facet combinations only. |
| `heldout_economy` | The training-split household of the seed with `with_held_out_economy` applied (the held-out economy block; `meta` names no scenario, so trials still draw a random economy around it). Its records say `economy: held_out`. |

Every search runs under the `stochastic` scenario.

### Trial seeds

Each household is searched on simulated economies of its own. Its search's root seed is
`household_trial_root(trial_seed, household_seed)` (`planning/lab/records.py`): the first 8 bytes of the
SHA-256 of `life-model-dataset:trial-root:<trial seed>:<household seed>`, as a 63-bit integer, where the
trial seed is the run's `--trial-seed` (default 0). Two households of a run share no trial economy but by
chance, so statistics across households do not see one set of economies repeated; a household's root depends on the two seeds alone, not on how many households the run has, the
worker count or resumes. The search itself is unchanged: only the root it is given differs per household.

Files of record version 2 were made by a dataset tool that gave every household the run's trial seed as
its root, so all their households were searched on the same simulated economies. Each record is still a
valid result for its household and still loads, but statistics across those households are correlated through the shared economies, and this version cannot regenerate them (see `verify` below).

### Profiles and budget

`--profiles one` (the default) searches each household under one profile, chosen from its seed
uniformly over `security_first`, `balanced`, `spend_more` and `legacy`; `--profiles all` searches the
four in one call (they share the reference and screening trials, so it costs less than four searches)
and writes four records. `--budget dataset` (the default when the search offers it,
`SearchBudget.for_dataset`) or `default` (`SearchBudget.for_profiles`); the record keeps the name and
every budget field.

### Records

One JSON line per (household, profile), written canonically (sorted keys, no spaces, UTF-8) and sorted
by (split, household seed, profile). The full layout is in the `planning/lab/records.py` docstring:

- `record_version`, `split`;
- `household`: `scenario_id`, `seed`, `generator_version`, `economy`, `facets`, `spec_digest`
  (SHA-256 of the canonical spec) and the full `spec` as searched;
- `profile`: `name` and its `params` as used;
- `search`: `result_version`, `run_trial_seed` (the run's `--trial-seed`), `trial_root_seed` (the
  household's own root, `household_trial_root(run_trial_seed, household seed)`, the root the search ran
  with; a record whose two seeds disagree is refused on load), `budget_name`, `budget`, the `profiles`
  searched together (they share the household's budget, so they are part of how a record is reproduced),
  `scenario` and the search's own household summary;
- `result`: the profile's result (`basis`, `status_before`, `status_after`, `plan` with each step's
  evidence, `plan_token`, `next_step`, `future_steps`, `attempts`, `outcomes`, `headroom`, `remedies`),
  every candidate's score under this profile, the reference, the baseline, the household's trials,
  whether it hit its budget, `budget_use` (reference, screening, this profile's stages, total) and
  `budget_stopped` (`screening` and this profile's `plan`, `status`, `remedies` and `headroom`: whether the
  budget stopped each before it finished, as the search reported it);
- `stages`: per stage (`screening`, `plan`, `status`, `remedies`, `headroom`) `complete`, `budget` (the
  budget stopped it), `left_out` (headroom only: the budget's `headroom` setting left out a ladder, and the
  ladders that ran finished) or `not_applicable`, read from `budget_stopped` and checked on load.

Records hold no timing, CPU time, worker count, host, path, user name or date: a record is a function of
its seeds and the code. The layout is record version 3; version 2 is the same without
`search.run_trial_seed`, its `trial_root_seed` being the run's trial seed for every household
(`trial_seeding(record)` gives `per_household` or `shared`). `verify` picks `k` records at random
(`--pick-seed`) and, without searching, reports a version-2 record as `stale` with the message that the
file predates per-household trial seeds and cannot be regenerated by this version (never as a byte
difference), a record made by other code versions as `stale`, and `differs` when the seed now draws a
different household under the same generator version; otherwise it reruns the search with the record's
run trial seed (so the household's own root) and compares the bytes (`same` or the first difference).
`load_record` reads versions 2 and 3 and refuses any other `record_version` with a message to regenerate.

`label_usability(record)` says, per output kind, whether the record holds a measured answer: `usable`,
`not_evaluated` (unknown, never zero) or `not_applicable`; a `not_evaluated` one also gives its
`cause`, `budget` (the budget stopped the stage it comes from) or `left_out` (the budget's
`headroom` setting left the ladder out, so it never ran). A `clear` plan is usable when
screening and the plan stage finished; `equivalent` ("no step has evidence") under the same
condition; `no_viable` when the remedy walk finished; remedies and each headroom ladder when their walks
finished.

The stage states come from what the search reports (`SearchResult.budget_stopped`), not from reading the
numbers: a result without it (made before the search reported it) is refused with a message to rerun
the search and regenerate, never guessed at. On load a record is refused when its flags disagree with the
result they describe: the plan flag with a plan attempt the budget stopped, the remedies and headroom
flags with their ladders' `complete`, and any flag with `budget_exhausted` false. A ladder left out by the
budget's `headroom` setting is named in `headroom.not_evaluated` and is not a stop. A headroom ladder the
budget cut short before any level settled it has the value `null`: not evaluated, never zero (`0` means
the first level is already outside the tolerance, a measured answer); a finished ladder without a value is
refused. Each ladder also carries `violations`, the trials short at an earlier level but not at a later
one on the same seed (breaks of the monotonicity the ladder walk relies on).

### Resuming and failures

Finished households go to shards in the work directory (written to a temporary file, then renamed), and
`manifest.json` lists every completed household seed. Run the same command again to resume: what is
done is skipped, a stray temporary file is removed, and a work directory made with other parameters or
other code versions is refused. A kill or a sleep loses at most the households in flight and those not
yet flushed (`--shard-size`, default 8, or 60 seconds). The final dataset is rebuilt from the shards and
sorted, so its bytes do not depend on the worker count, the shard boundaries or the number of resumes;
asking for more households extends a run and fewer gives the first `n`.

A household whose search raises is written to the failures file (seed, exception type and message, and
the innermost frame as `module:function:line`) and the run carries on; `--retry-failures` searches them
again. A worker process that dies (not a search that raises) is restarted and its household rerun once,
then recorded as `WorkerDied`. The command exits 1 when more than `--max-failure-share` of the
households failed (default 2%: a few failures in a thousand are bugs to look at, more means the dataset
no longer samples the generator), 2 on a usage or path error, and 130 when interrupted (Ctrl-C or
SIGTERM flushes what has finished first).

### Datasheet

Next to the data: versions (record, generator, result), the trial seeding (`trial_seeding.rule`:
`per_household`, or `shared` for version-2 records; a datasheet written before the field existed is of a
version-2 file and so `shared`), the run's parameters and the split rule,
counts, profile counts, records and clear-basis records per facet value, basis shares, status shares
as written and with the plan, plan sizes, next-step families, the share needing a remedy and the share
of those with a sufficient one, the headroom distribution (ladders the budget cut short counted as
`not_evaluated`, never as a value), the headroom ladders left out by the budget's `headroom` setting
(count, share of all headroom ladders, by lever) and those cut short, the ladders with monotonicity
`violations` above zero (count and share of every headroom and remedy ladder walked, and the trials
involved), per stage the records in each state and the share of records, of the records where the stage
applies and of households the budget stopped, usable outputs per kind and the `not_evaluated` ones
by cause, failures, and trials and CPU-seconds per household (the CPU time stays out of the records). Three gates are reported as PASS or FAIL without
stopping the run: `equivalent` basis under 25% of records, at least 200 clear-basis records for every
facet value (79 values, so passing takes well over 2,000 clear records), and `no_viable` under 3%.

### The sample

`planning/data/sample_train.jsonl` (with `sample_train.datasheet.json` and `.txt`) holds 12
training households (root seed 0, one profile each, the `dataset` budget). The generator and the search still change,
so it is regenerated with one command, `python -m planning.lab.generate sample --workers 4`; a test fails
with that instruction when its versions differ from the code's.

As generated (record version 3 with per-household trial seeds from trial seed 0, generator 6, result
5, the `dataset` budget of 1600 trials): one profile per household (balanced 4, security_first 4,
spend_more 3, legacy 1); 11 bases `clear` and 1 `equivalent`; 6 on track, 5 at risk and 1 failing
both as written and with the plan; 6 needed a remedy, 3 had a sufficient one and 1 remedy search was
cut short by the budget; plans of 0 to 4 steps (1, 5, 2, 3 and 1 households) and next steps sweep 4,
alloc 2, extra 2, k401 1, roth 1, none 2. Spending headroom for the 6 on track ran from +5% to +100%;
the `dataset` budget leaves the retirement ladders out, so no `headroom_retirement` output is usable. No
search failed; a search simulated a median of 808 trials (260 to 1588). Twelve records are far too few
for the per-facet gate, which fails (no facet value with 200 clear records); the other two pass.
Regenerating it took 22 minutes at 3 workers (3,276 CPU-seconds).

### Throughput

Measured on a 60-household pilot (training split, one profile each, the `dataset` budget, 8 workers,
on a shared 18-core laptop): 36,541 CPU-seconds in all, a median of 420 per household and a mean of
609, because a few households cost several times the median. A long run keeps every worker busy except
at its very end, so its wall time is close to households x mean CPU-seconds / workers. With the same
mix of households:

| Households | CPU-hours | Wall time at 4 workers | at 10 workers |
|---|---|---|---|
| 1,000 | 170 | 42 hours | 17 hours |
| 3,000 | 510 | 5.3 days | 2.1 days |
| 10,000 | 1,690 | 18 days | 7 days |

A mean from 60 households whose costs span two orders of magnitude is uncertain by roughly 25% either
way; `--profiles all` costs more per household (a 3,400-trial budget), CPU time on a busy machine runs
higher than on an idle one, and workers beyond the machine's performance cores run slower.

**A pool across households, not inside each search.** On 4 households with a reduced budget (400
trials), the two layouts used the same CPU (685 and 671 seconds) and wrote byte-identical records. A
pool inside each search (households in turn) kept 92% of 4 workers busy; a pool across households (4
single-process searches at once) only 48%, because with as many households as workers the run lasts as
long as its slowest household. The pool across households wins only on long runs: its idle time is at
most one household at the very end (under 1% of a 1,000-household run at 4 workers), while a pool inside
each search loses its sequential stages (confirmations, ladder levels walked one after another, early
stops) on every household, 8% at 4 workers here and more with more workers. For a few households,
`python -m planning.lab.oracle --workers` finishes sooner.
