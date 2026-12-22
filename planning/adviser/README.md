# planning/adviser: the adviser

Takes a household spec and answers three questions: where the household stands, what to change next, and what to change
later. It works in this order:

1. **Evaluate** the household as written: how many of its simulated futures run short.
2. **Search** single steps (an account, a withdrawal order, a debt) and build a plan from those that hold up.
3. **Rules and trade-offs**: spend less only while savings are short, spend more when they are ample and, if asked, work
   longer.
4. **Check** what is left on futures nothing was chosen on, and withdraw what does not hold.

| Module | What it does |
|---|---|
| `advise.py` | `advise(spec, ...)` and `python -m planning.adviser`: the whole run, from a spec to an `Advice`. |
| `advise_result.py` | `Advice` and its parts: what a run returns, as JSON and back. |
| `advise_text.py` | The report: every step and number in words. |
| `steps.py` | The step vocabulary: `Step`, `Plan` and their tokens, `applicable_steps(spec, families=, vocabulary=)` (one-step candidates), the two kinds of family (`EFFICIENCY_FAMILIES`, `PREFERENCE_FAMILIES`), the vocabularies (`FAMILIES` is `base`, `EXTENDED_FAMILIES` is `extended`; see "Vocabularies" below) and the remedy and headroom ladders (`remedy_steps`, `combined_remedy`, `headroom_steps`). |
| `compile.py` | `compile_plan(spec, plan, vocabulary=None)`: a plan as a changed household spec (a step of any vocabulary; `vocabulary=` refuses steps outside one). Each step is checked against the household as the plan's earlier steps left it (a Roth conversion after a step that starts pre-tax saving applies). A `retire` step also moves the person's planned change of living spending at retirement: every event whose id is `retirement_spending_<person id>` or starts with `retirement_spending_<person id>__` is re-dated to the new retirement (the new age, or the first month for `now`), keeping its change and its owner; no other event moves. |
| `trials.py` | `run_trials` / `run_paired` / `run_jobs`: paired Monte Carlo trials, one `TrialRecord` each (consumption, living spending, debt interest, owner costs and home value per year, shortfalls, terminal wealth, deaths, work stops, and when each conditional step acted). A spec that names an economy scenario (`meta.scenario`) is never run under another silently: asking for a different one raises `ScenarioConflict`; `scenario=None` runs it under its own. |
| `rules.py` | `compile_with_rules(spec, plan)`: a plan with conditional (`if-<cond>`) steps split into a compiled spec and `Rule`s, and the `RuleExecutor` the trials run them with (see "State-contingent rules" below). |
| `objective.py` | `PreferenceProfile` and the named presets (`PROFILES`), `Reference` / `reference_from_records`, `utility(record, profile, reference)` and `efficiency_utility`: a trial's utility computed from its stored `TrialRecord` alone, so every profile is scored from the same trials. Pure functions returning Python floats. |
| `stats.py` | Paired and Welch t intervals with one-sided p-values, Holm's step-down procedure, and exact (Clopper-Pearson) intervals of a share of trials, all in the standard library (no SciPy). |
| `search.py` | `search_household(spec, profiles=, root_seed=, budget=, workers=, vocabulary=)`: the search oracle. Gives the household's status, proves efficiency steps with corrected screening and a confirmation on fresh seeds, then measures headroom or finds the smallest sufficient remedy, and returns a JSON round-tripping `SearchResult`. `python -m planning.lab.oracle` prints one. |
| `reactive.py` | `reactive_rules(spec, result, profile=, budget=, workers=)`: the reactive-rules stage after the search (see "The adviser" below): a spending guardrail for a household not on track, a rule to spend more when savings are ample for one on track, and, when turned on (`ReactiveBudget.with_retire_rules()`; off by default), a conditional retirement delay for a household not on track with someone still working, under its own trial allowance; each chosen on the screening seeds and measured on the evaluation seeds against the plan and the always-on change, as a JSON round-tripping `ReactiveResult`. It never changes the search or its result. |
| `tradeoffs.py` | The trade-off remedies: the spending bands and the retirement delay of the tuned rule `wide_s1` (its parameters copied in), played on a household's plan through the decision environment (`run_tradeoff`); used by `reactive_rules(..., tradeoffs=True)`. |
| `limits.py` | `HouseholdLimits`: what a household rules out (a deeper cut, working past an age, a kind of change), applied before anything is simulated. |
| `final_check.py` | The last check: the finished plan and every offer once on futures nothing was chosen on; it withdraws, never replaces. |
| `env.py` | `SpecEnv`: a household as a `gymnasium` environment, one decision a simulated year or month. The trade-off remedies are played through it, and the lab tunes rules on it. |
| `policies.py` | What can be played through `SpecEnv`: fixed rules, the threshold and wide rules the trade-offs come from, `play_episode`. |
| `levers` | Every decision a household can make, applied to a running model in any month ([levers](levers/README.md)). |
| `guards.py` | `require_synthetic_source`, `assert_seed_reproducible`, `network_disabled` / `offline`: the privacy and reproducibility guards above. Standard library only. |
| `spec_tools.py` | Conventions of every household written here (start year, run-to age, economy block) and `spec_digest`. |

## The adviser

`planning/adviser/advise.py` is the user-facing entry point: it takes any household spec, runs entirely on this machine,
and answers where the household stands, what the next step is and what the future steps are. Its result types are
in `advise_result.py` and its wording (each step token in words, and the report) in `advise_text.py`.

```bash
python -m planning.adviser path/to/household.yaml                       # a readable report on stdout
python -m planning.adviser h.yaml --profile security_first --workers 4  # another profile, 4 processes
python -m planning.adviser h.yaml --budget quick                        # a cheaper search (below)
python -m planning.adviser h.yaml --json --out my-models/advice.json    # the full Advice as JSON, to a file
python -m planning.adviser h.yaml --tradeoffs --latest-retirement-age 67 --max-spending-cut 10   # with limits (below)
```

**What it costs.** The advice needs a few thousand simulated lifetimes, and a core simulates one to four a second
depending on the household: 10 to 30 minutes on one core with `default`, about 8 with `quick` (the median of ten
households; 20 at most), divided by `--workers`. The first plan asked for under a minute a household; that is not
met and is no longer a target.

**Limits** (`limits.py`). A profile puts a price on working longer or spending less; it cannot say a change is out of the
question. `--latest-retirement-age`, `--max-spending-cut`, `--min-spending` and `--refuse FAMILY` can. They bind before
anything is simulated, so a large gain elsewhere never buys one back, and they bind the household's changes, not its
own plan (someone who already means to work past the age keeps that plan). A rule that may delay a retirement by up to
three years is tried only when three years fit.

**The last check** (`final_check.py`). The numbers that chose a plan, a rule or a trade-off are not an independent
measure of it: the search's first 64 confirmation futures *are* its evaluation futures, and the stage after it chooses
and confirms on the same ones. So 128 more futures (64 with `quick`) are kept aside, and once everything is settled the
plan and every offer are measured on them, once, each against its real alternative (a trade-off against the spending
rule when one is offered). A trade-off or a rule to spend more that does not hold there is withdrawn; nothing takes its
place, since choosing a substitute would spend the futures. A plan or a guardrail that does not hold is flagged. Beside
every count of added shortfalls stands how high the chance could still be: none in 128 futures leaves up to 2.3%, none
in 64 up to 4.6% (exact, one-sided 95%, one comparison at a time).

**Add-ons.** Once the plan is finished, paying a credit card in full is tried on top of it (`search.ADD_ONS`) and
confirmed like any step. In the extended vocabulary's pilot it was worth something every time and often very little, and
because a plan holds four steps it sometimes took the place of one worth more. Tried afterwards it takes nobody's place:
on the 121 `validation` households with a card not paid in full, adding it to the stored plan gained clearly in 98 and
lost clearly in 2 before any confirmation (mean +0.020, median +0.002 years of spending), and of 15,488 fresh futures it
made 2 short and kept 4 clear. A dataset's searches do not have it.

Options: `--profile NAME` (default `balanced`), `--workers K`, `--trial-seed N` (default 0), `--budget
default|quick`, `--json`, `--out FILE`, `--no-reactive` (skip the reactive rules below), `--retire-rules` (also try
the retirement delays below; off by default), `--tradeoffs` (also try the trade-off remedies of "Where the tuned
rule's gain comes from, and trade-off remedies"; off by default). The command prints
its wall time and the trials it simulated (the search's and the rules stage's).

From Python, `advise(spec, profile="balanced", steps=None, budget=None, workers=1, trial_seed=0, reactive=True,
retire_rules=False, tradeoffs=False)` runs one search (`search_household`), then the reactive-rules stage (`reactive=False` skips it;
`retire_rules=True` adds the retirement delays, `tradeoffs=True` the trade-off remedies), and returns an
`Advice`; `evaluate(spec, profile)`, `next_step(spec, profile)` and
`future_steps(spec, profile)` answer one question each (`evaluate` simulates only the household as written; the
other two run `advise`, so call `advise` when more than one answer is wanted). The same input, profile, steps,
budget and trial seed give the same `Advice.to_dict()` for any number of workers; `to_dict()` is JSON-safe and
`Advice.from_dict` rebuilds it. `to_text()` is the report the command prints.

**What the output means.**

| Part | What it is |
|---|---|
| `evaluation` | The household as written: its status (`on_track`, `at_risk`, `failing`, see "Status" below) with the 90% interval of the share of futures with a shortfall year, the 10th, 50th and 90th percentiles of wealth left at the end (after an heir's tax, start-year money), and, when some futures run short, when: the first short year and each person's age then, the busiest five-year stretch, how many short years come while someone still works, and in how many futures a death came first. These are counts over the trial records, not diagnoses. |
| `next_step` | The supported efficiency step that takes effect now with the largest gain, or none. |
| `future_steps` | The other supported steps, in the order they take effect. |
| each step | Its token, the step in words, when it takes effect, and its evidence: the marginal gain in years of living spending with its interval, level and number of paired futures, as the result records them (a step is accepted only on the whole evaluation set or more, 64 or 96 futures by default). |
| `plan_check` | The search's check of the whole plan against the household as written on the evaluation futures: its paired gain, the futures in which it removes a shortfall and those in which it adds one, and any step it dropped from the end because the whole plan did not come out ahead. The report says this in one sentence and names a dropped step; a result from a search without the check has none. |
| `basis` | `supported` (a step has evidence), `no_evidence` (nothing was shown to help but something was not ruled out: keep the household as written), `nothing_helps` (every step tried was shown not to help), `nothing_verified` (no step was simulated), `no_viable` (failing even with the largest remedy tried: no step is offered). The search's own basis is kept as `search_basis`. |
| `remedies` | When the household is not on track with the steps: the smallest sufficient change of spending or working years with its status, alternatives, or the closest level when nothing suffices; `not_worth_it` when the profile values the change below the risk it removes. |
| `headroom` | When it is on track: how much more it could spend, and how much earlier each worker could retire, and stay within the tolerance, with the next level's status; ladders the budget left out are listed as not measured, never as zero. |
| `reactive` | The reactive-rules stage (below): for a household not on track, the spending guardrail that brings it within its tolerance (or the closest one) with how often it cut spending, its status, and how the profile values it against the plan and against the always-on remedy, and, when someone still works, the retirement delay (`reactive.retirement`) with how often it fired, its status, and how the profile values it against the plan, the always-on later retirement and the guardrail; for one on track, a rule to spend more when savings are ample, offered only when it adds no shortfall; None when the stage was skipped. |
| `considered` | Which steps were considered, and the steps asked for that were not used and why. |
| `trials` | Futures the search simulated; the rules stage counts its own (`reactive.trials`). |

When no step has evidence the report says so in those words and recommends nothing; a `not_worth_it` remedy is
called not worth it for the profile.

**Reactive rules.** `planning/adviser/reactive.py`'s `reactive_rules(spec, result, profile=, budget=, workers=)`
runs after the search and never changes it or its result: it reads the proven plan, the status with it, the
remedies and the search's seeds, and simulates its own trials. Every rule it tries is a conditional `spend` or
`retire` step added to the plan.

- *Guardrails*, for a household not on track with its plan: living spending cut by `c`% in any year that starts with
  savings covering fewer than 10, 15 or 20 years of living spending (`fundlt10`, `fundlt15`, `fundlt20`) or with the
  stock market at least 20 or 30% below its real peak (`bearge20`, `bearge30`). The cuts are the search's smallest
  sufficient unconditional cut and the next size up (`guardrail_cuts`), or 20 and 25% when no cut on the grid
  sufficed.
- *Prosperity rules*, for a household on track: living spending raised by 10 or 20% in any year that starts with
  savings covering at least 15 or 20 years (`fundge15`, `fundge20`).
- *Retirement delays*, **off by default** (`--retire-rules`, `retire_rules=True` or
  `ReactiveBudget.with_retire_rules()` turn them on): on the generated households below a delay was confirmed for 1
  of 29 households not on track, and it was usually worse for the profile than the search's always-on later
  retirement. When on, for a household not on track with a working adult whose planned retirement is ahead (a job
  or business and a planned retirement age above the current age; `retire_rule_candidates`): `retire:<person>@if-fundltN`
  for N in 10, 15 and 20. In the January of the year the retirement is due, when savings cover fewer than N years of
  living spending, it moves a year later; the next January is checked the same way, at most 3 times
  (`RETIRE_DELAY_CAP_YEARS`), and the first January with savings at N years or more ends the delays. Each working
  adult is tried alone, and with two or more all of them together under the same condition (one `retire` step per
  person; the grammar allows one rule per family and target). A delay *fires* in a future when it moves a retirement
  at least once; its years are the delays summed over its people. A delay whose retirement falls after the run is
  listed with the reason and not simulated.

Selection and confirmation follow the search. The plan runs again on the screening seeds `A` and the evaluation
seeds `E` (the search does not keep those trials; the stage's status of the plan on `E` is the search's
`status_after`). Every candidate runs on the first half of `A`, the 4 best on all of `A`. A candidate is eligible
when its share of screening futures with a shortfall is at most the largest share an on-track plan can show on `E`
(and, for a prosperity rule, when it adds a shortfall to no screening future and has a positive mean gain in the
profile's full utility); eligible ones rank by that gain, the others (guardrails) by fewest futures short. The
first in that order is measured on `E`: a guardrail is *sufficient* when the plan with it is `on_track` there, by
the search's rule; a prosperity rule *qualifies* when it is on track, adds a shortfall to no future of `E` that had
none, and has a positive mean gain. When the first does not, the second is measured (at most 2); the first that
passes is offered. When no guardrail measured suffices, the one that removes a shortfall from the most futures of
`E` is reported as the closest. For the rule reported, everything comes from `E`: its status, the futures in which
it adds and removes a shortfall, the years per future in which it changed spending (mean and range, from
`rules_active`), the profile's full-utility difference against the plan, and for a guardrail against the search's
unconditional remedy (its chosen remedy, or the closest level when none sufficed), each paired with the plain 95%
interval.

The retirement delays go through the same steps after the guardrails, by the guardrails' rules (eligible and
sufficient by the same tests, ranked the same way, at most 2 measured), valued with the same full utility, which
charges for the years of retirement given up as well as for the spending. One difference: a delay that moved no
retirement in any screening future is the plan itself on those seeds and cannot pass, so it is not measured; when
none moved one, `reactive.retirement.stopped` is `never_fired` and nothing is measured. For the delay reported, the result
(`reactive.retirement`) gives from `E`: its status, the futures in which it adds and removes a shortfall, the futures
in which it fired and its years of delay (mean over all futures, mean over those it fired in, most), its
full-utility difference against the plan, against the search's always-on later retirement for the same people (the
retirement ladder's least severe sufficient level, or its level with the smallest upper end of the interval when
none sufficed; none when the search walked no such ladder), and against the guardrail the stage offers, when it
offers one, each paired on the same futures.

What this guarantees: no rule is chosen on the trials that measure it, except that a second candidate is measured
only because the first failed on `E` (the one selection on `E`, as the search's remedies choose among levers there).
Sufficiency carries the search's one-sided 5% error for the rule measured (10% with two measured, by the union
bound); a retirement delay is screened and confirmed separately and carries the same error on its own. The gain
intervals are not corrected for multiplicity. A prosperity rule that adds no shortfall on 64
futures can still add one in a rare future not among them (see "What the trials cannot see"), and the report says
so. A rule acts on its January measurement only, so a fall that starts in March is met the next year. Funding is
measured on written spending, so a guardrail's own cut never switches it off; the market condition reads the
economy alone, so unlike the household's own drawdown (`ddge`) it does not fire while a retiree spends savings down
as planned.

**Retirement delays on generated households.** On 30 `validation` households at risk (24) or failing (6) as
written, each with a working adult whose retirement is ahead (the record's profile, the default budget with the
delays turned on, trial seed 0; measured before delays that never fired on the screening seeds were skipped), 29
were not on track with their plan and got delays. One delay was offered (3%, exact 95% interval 0 to 18%),
against 7 guardrails (24%) and 16 sufficient unconditional remedies (55%) on the same households. The delay reported
(offered or closest) fired in 38% of the evaluation futures on average (household bootstrap 95% interval 24 to
52%), for 3.2 years when it did (2.7 to 3.7; summed over its people), never at all in 10 of the 29; it cut the share of futures short by 4.8
points (2.0 to 8.1; 89 futures fixed, none broken, of 1,856), not enough to reach the tolerance. Against the plan its
full-utility gain was +4.5 years of living spending (+2.4 to +6.9), but against the always-on later retirement for
the same people (in 21 of 29 the ladder's closest level, none sufficing) it was -4.2 (-6.7 to -2.1; below zero in 19 of 29,
above in 1): here the full utility values the earnings of extra working years above the leisure they cost (a delay
gains even in households where it fixes no future), so working longer in every future beats working up to 3 years
longer in some. Against an offered guardrail (7 households) it was -0.4 (-2.3 to +2.3). On 200 fresh futures
each, the offered delay kept the sign of all three comparisons, and of the 18 closest delays that fired, all kept the
sign of the gain against the plan and 16 the sign against the always-on change. Run again with delays that never
fired on the screening seeds skipped, the 10 households whose reported delay never fired got no delay either (9
stopped as `never_fired`), and their retirement part simulated 182 trials on average instead of 349.

The stage's budget (`ReactiveBudget`) caps the spending rules' trials at 30% of the search's `max_trials` (600 for
the default budget) and never passes the cap; a batch that does not fit is not run and the result says the budget
stopped it. When turned on, the retirement delays run after them under their own allowance, 20% of the search's
`max_trials` (400; `retire_share`, or `retire_max_trials`; `retire_share` is 0 by default, and then the stage, its
trials and its cap are what they are without the delays), which the spending rules never use, so the spending rules' answer is the
same with and without delays to try; `reactive.retirement.stopped` says when the allowance stopped them. `quick`
(with the quick search budget) screens on the first half of `A` only, measures one rule and caps the spending rules
at 20%; `off` runs nothing. `ReactiveResult` records the trials it used by part (`reference`, `screening`,
`confirmation`, `remedy`, `retire_reference`, `retire_screening`, `retire_confirmation`, `retire_remedy`), why it
stopped, and round-trips through JSON; `to_dict(timing=False)` is the same for any number of workers. The report's section
follows the remedies or the headroom: the rule in words ("Spend 10% less in any year that starts with savings
covering fewer than 15 years of living spending; spend normally otherwise"), how often it applied, what it did to
the share of futures that run short, how the profile values it against the always-on change, and its token. A
retirement delay has a section of its own after the guardrail's ("Alex keeps working a year past the planned
retirement (at 63) when that year starts with savings covering fewer than 15 years of living spending, and another
year each January that still does, at most 3 years; otherwise Alex retires as planned"), with in how many futures it
fired and for how many years, the same status and shortfall lines, and its value against the plan, the always-on
later retirement and the guardrail above. An `Advice` of version 2 (before the stage) still loads, with no
`reactive`; a stage result of version 1 (before retirement delays) loads with no `retirement`, and the advice's own
version is unchanged.

**What the evidence cannot see.** A supported step has passed paired tests on the evaluation futures, but a step
that harms only a small share of futures (roughly 1 in 64 or rarer) can still pass: the harmed futures may be
missing from those trials, or too few to move the interval. The plan check is the backstop on the same futures,
not a guarantee; "What the trials cannot see" in the search section above gives the odds.

**Shortfall timing.** The timing is counted from the search's own records of the household as written on the
evaluation seeds (`SearchResult.evaluation_records`), the same futures its status counts, so nothing is simulated
again. The records stay in memory: the advice holds the counts, never a trial record.

**Budgets.** `default` is `SearchBudget.for_profiles(1)`. `quick` keeps every statistical level of the default
(`alpha`, `status_level`, the evaluation and confirmation trials and looks, `max_steps`, `max_attempts`) and gives
up: the earlier-retirement headroom ladders (reported as not measured), all but one promising candidate per family
and target doubling its screening trials, and screening past 16 trials per candidate instead of 32 (a step whose
gain is small next to its noise is less likely to reach confirmation, and the reference consumption is the median
of 16 futures). Its per-profile allowance is 600 trials instead of 1000, so a long plan may stop for budget sooner;
the report says when the budget ran out. The evaluation seeds follow the screening seeds, so the two budgets measure
a household on different futures and their numbers differ by sampling. On one generated household
(`sample_household(3)`, a retired single person, 21 applicable steps, trial seed 0, `balanced`, 4 workers on a
shared machine) `default` simulated 688 trials in 23.4 s and `quick` 560 in 19.0 s; both found one supported step,
not the same one (a Roth conversion and an all-equity allocation, each worth a few hundredths of a year of
spending).

**Asking about certain steps.** `advise(spec, steps=[...])` considers only those steps (tokens or `Step`s) instead of every
one that applies. The simulator still decides: a step left out is missed, never one asked for made to look supported. A step
that does not parse, does not apply to the household, changes spending or working years (a preference, never a step) or
changes nothing is listed in `considered.rejected` with its reason and does not stop the run; with none usable the basis is
`nothing_verified`.

**Privacy and local-only rules.** The adviser is the one place a person may point the tools at their own household
file:

- It reads any path it is given and writes the household, or anything derived from it, nowhere but stdout and an
  explicit `--out FILE`: no cache, no temporary file, nothing under `planning/data/`.
- `--out` is refused inside this repository unless git ignores the path (a tracked file is not ignored), refused
  for the input file itself and for a directory, and allowed outside the repository; `my-models/` is ignored, so a
  real household's report belongs there.
- Every call runs under `network_disabled()`: a socket or name lookup raises, and an attempt a library swallowed
  still fails the call. No hosted API, download or telemetry. With `--workers` above 1, every worker process the
  adviser starts (the search's pool and `evaluate`'s) runs `disable_network_in_worker` first, so a worker cannot
  open a socket either; an attempt a library swallows inside a worker is refused but not reported back.
- Tuning, evaluation and dataset code take generated households only and refuse
  private paths (`require_synthetic_source`).

## Steps: three kinds of output

A step is one decision (a family, a target, grid parameters, a timing); a plan is an ordered tuple
of steps (`planning/adviser/steps.py` has the token grammar and every family's grid). The families come in
two kinds:

- **Efficiency families** (`k401`, `ira`, `hsa`, `sweep`, `alloc`, `extra`, `prepay`, `claim`,
  `roth`, `order`) change how the same living spending and the same working years are financed.
  Only these are searched for a plan, a next step and future steps.
- **Preference families** (`spend`, `retire`) change how much the household spends or how long
  anyone works. How a household uses slack (spending more, stopping work sooner, leaving more
  behind) is a preference, not something a simulation proves, so the search never proposes them
  as steps. They serve two other outputs:
  - **remedies** for a household that is not on track: spending cut by 5, 10, 15, 20 or 25%, each
    working adult retiring 1 to 5 years after the planned retirement (rounded up to a whole age;
    a retire event earlier than `retirement_age` counts as the plan), both adults together in a
    two-earner couple, and, when no single change is enough, the `i`-th cut together with everyone
    working the `i`-th number of years longer;
  - **headroom** for a household that is on track: spending 5, 10, 20, 30, 50, 75 or 100% higher, and,
    separately for each working adult, retiring 1, 2, 3 or 5 years earlier (or now, when that age
    has passed).

`spend` takes -25 to +100% (`-25, -20, -15, -10, -5, 5, 10, 15, 20, 25, 30, 40, 50, 75, 100`) so the ladders
are ordinary tokens (`spend:hh:-15@now`, `retire:alex@age67`); every family keeps its tokens and
compiles the same way whatever the search does with it. `applicable_steps` still lists `spend`
(-10, -5, 5, 10) and `retire` candidates; the search asks it for the efficiency families only.

### Vocabularies

A **vocabulary** is the set of families and grid values the candidates come from (`steps.VOCABULARIES`).
`base` (`FAMILIES`, the twelve families above) is the default of `applicable_steps`, the search and every
caller, and the one the stored datasets were made with. `extended` (`EXTENDED_FAMILIES`)
holds every base family and value unchanged and adds the values and families the live levers
(`planning/adviser/levers/`) act with, all efficiency:

| Family | Added | Target | Timings | Compiles to |
|---|---|---|---|---|
| `ira` | `off` | person | now, age, year | the person's IRA contribution plans dropped (`now`) or ended the month before |
| `hsa` | `0` | HSA | now, age, year | the HSA's contribution plans dropped or ended, as `ira:off` |
| `save` | `0`, `5`, `10`, `15` (% of W-2 pay) | person | now, age, year | a bank `pay_pct` plan into the first brokerage account (opened if needed); later, a `change_contribution` event; `0` stops |
| `extra` | `0`, `all` | loan | now | `extra_principal_monthly` 0, or at least the principal owed (paid off in the first month) |
| `card` | `min`, `fixed`, `full` | credit card | now | the card's `payment_strategy` (`fixed` needs its `payment_monthly`) |

A token means the same in every vocabulary: `Step.parse` accepts any family and value of any vocabulary
(`TOKEN_FAMILIES`) and `compile_plan` compiles it; the vocabulary decides only what is a candidate. A live
edit's token is the static step's token without `@timing` (`save:adult1:10` is `save:adult1:10@now`), and an edit
before the first month gives exactly the trial record of the compiled `@now` step
(`planning/tests/adviser/test_compile_vocabulary.py`, every added step on five generated households in the fast suite,
twenty full runs in the slow one). `lump` is **live only**: its amount is the owner's bank cash after the tax
holdback at the moment it acts, which at a later timing differs from trial to trial and at `now` needs the built
model's tax holdback and contribution room, which a spec patch cannot read.

`search_household(..., vocabulary="extended")` (or `python -m planning.lab.oracle --vocabulary extended`) draws its
default candidates from the extended vocabulary; a base search lists a given step outside the base vocabulary as
`invalid` and does not score it. The result records the vocabulary (`SearchResult.vocabulary`): a base result is
written exactly as before (no `vocabulary` field, the same `RESULT_VERSION`), an extended one carries
`"vocabulary": "extended"`. The dataset records (`records.py`) do not carry it yet, so a dataset of extended
searches would need a record field before it is generated.

**Measured: base against extended.** On 40 validation households (root 0, run trial seed 0), with the dataset
budget and the `balanced` profile, the extended search changed the plan of 15 households and gave no household a
plan the base search did not (37 have one either way); it accepted `card:full` 7 times, `save:15` 4 times and
`extra:all` 3 times. Re-scored on 200 fresh trials per household, every accepted added step kept a positive
marginal gain, but the whole plan gained no more than the base plan: extended minus base was +0.008 utility units
(household-bootstrap 90% interval -0.009 to +0.034) over the 40, +0.022 (-0.024 to +0.089) over the 15 whose plans
differ, driven by one card paid in full (+0.50; the adviser now tries that step after the plan, see "The adviser")
against one household whose extended search took another path with no added step (it lost a Roth IRA step: -0.16). It cost
6% more trials and 5% more CPU. The default stays `base`.

### How to add a family

1. **`steps.py`.** A `Family` (target kind, positional grid, timings, doc, `kind` efficiency or preference, `once`)
   in the vocabulary it belongs to: a new vocabulary, or `EXTENDED_FAMILIES` (never `FAMILIES`, which is pinned by
   the stored datasets; adding a value to a base family is a new vocabulary too). Keep `TOKEN_FAMILIES` holding
   every vocabulary's families and values. Only timings the spec can express (a standing field with no event to
   change it later is `now` and `condition` only).
2. **Candidates.** A `_candidates_<family>(data, family)` in `_CANDIDATES`: which targets, every grid value but the
   one in force, nothing that cannot apply. A widened base family must give the base list unchanged on the base
   grid. Update `EXTENDED_CANDIDATE_BOUNDS` (or the new vocabulary's bounds) and the `applicable_steps` docstring.
3. **`compile.py`.** A `_compile_<family>(data, step)` in `_COMPILERS` and its row in the module table: a pure spec
   patch, `StepNotApplicable` for a target the household does not have or a step the spec cannot carry, one id
   per item a change names (`_ensure_id`, `_add_account`).
4. **Tests.** In `test_steps_vocabulary.py`: the base pins still hold, the added values are listed in `ADDED`, the
   candidates and their round trip. In `test_compile_vocabulary.py`: the compiled spec validates and does what the
   doc says on a generated household, and now-equivalence with the live lever (add the value to `ADDED` there, and
   a household to `HOUSEHOLDS` if none has the target).
5. **The live counterpart.** A `LiveLever` in `planning/adviser/levers/` with the same family name, target references and
   values, and the family in `steps.LIVE_COUNTERPARTS` (`test_steps_vocabulary.py` checks that each listed family
   has a live lever taking exactly its extended grid). A live family with no static step is listed in
   `steps.LIVE_ONLY_FAMILIES` with the reason; one in neither list is named in a test warning. When a static family
   is added for a live-only one, move it from `LIVE_ONLY_FAMILIES` to `LIVE_COUNTERPARTS`. A family that cannot be
   a static step (its value is only known when it acts, as `lump`'s) stays live only.
6. **The search and the data.** Run the base checks (`python -m planning.lab.generate verify
   planning/data/sample_train.jsonl -k 2` must print `same`). Making a new vocabulary the default changes every
   result: bump `RESULT_VERSION`, regenerate the datasets, and retrain what reads them.

## State-contingent rules

A step timed `if-<cond>` (`spend:hh:-10@if-ddge25`: spend 10% less while the portfolio is 25% or more below its
high-water mark) is a **rule**. A household spec cannot express one, so `compile_plan` still raises
`ConditionalStepUnsupported` for a caller that wants a pure spec; `planning/adviser/rules.py`'s `compile_with_rules(spec,
plan)` splits the plan into the compiled spec (the unconditional steps, compiled as always) and the rules.
`run_paired` does the split itself for any plan with a conditional step, and `run_trials(spec, seeds, rules=...)`,
`run_jobs({key: (spec, seeds, rules)})` and `simulate_trial(spec, seed, rules=...)` take the rules directly; rules
pickle, so the process-pool paths carry them to the workers. The search never proposes a rule; the adviser's
reactive-rules stage (see "The adviser") tries a few after the search.

**When a rule is evaluated.** `simulate_trial` owns the month loop, so the rules run there, with no change to the
engine: once a simulated year, before the year's first month (before `model.step()` of January, or of the run's
first month in the first year). By then the previous December's year end (taxes, escalators, rebalancing) is done
and nothing of the new year has happened: not its economy draw, its income, its events or its bills.

**What a condition can see.** That moment's balances and spending budgets, and the earlier evaluations of the same
trial:

- *investable balances*: the nominal balances of every bank account (reserves included), fixed-income holding,
  brokerage account, 401(k), IRA, Roth IRA, HSA, inherited pre-tax and registered account a living household member
  holds, without 529 plans; homes, vehicles, donor-advised funds, annuities, pensions and insurance cash values are
  left out and debts are not netted; pre-tax money counts at face value;
- *drawdown*: real investable balances (divided by the price level at the start of the year) as a percent below
  their high-water mark, the highest real balance at any evaluation so far, this one included (0 at the first);
- *funding*: investable balances over the coming year's written living spending (every living member's base
  spending and active categorized lines, with a conditional `spend` step's own change taken out), in years;
- *market drawdown*: the stock market's real total-return level as a percent below its high-water mark. The level
  is the product, over the calendar years of the run already simulated (through last December), of `(1 + equity
  return) / (1 + inflation)` as the economy realized them; it is 1.0 at the first evaluation, so the drawdown is 0
  in the first simulated year (the run's first calendar year counts whole, as the deflator counts it). It reads the
  economy only, so a retiree spending savings down as planned does not move it, while it moves *drawdown*.

Only earlier years' inflation and equity returns are read from the economy, and nothing draws a random number, so
a trial's economy and mortality paths are the same with and without rules and plans with rules stay paired with
plans without them.

**Conditions** (`if-<cond>`; any lower-case name is a well-formed token, these are the ones that run):

| Token | Holds when |
|---|---|
| `ddge15`, `ddge25`, `ddge35` | drawdown is at least 15, 25 or 35 percent |
| `ddlt15`, `ddlt25`, `ddlt35` | drawdown is below 15, 25 or 35 percent |
| `fundlt10`, `fundlt15`, `fundlt20` | funding is under 10, 15 or 20 years |
| `fundge10`, `fundge15`, `fundge20` | funding is 10, 15 or 20 years or more (always, with no spending) |
| `bearge20`, `bearge30`, `bearge40` | market drawdown is at least 20, 30 or 40 percent |

No condition latches: each is decided afresh every year from that year's state, with no hysteresis band. The
reversible families follow their condition year by year; a band is not needed for them because funding is measured
on written spending (a cut cannot switch its own condition off), drawdown moves only with balances, and switching
a lever costs nothing in the engine; market drawdown moves only with the economy. The one-way families act once (`claim`) or a bounded number of times (`retire`).

**Families.** Each one, in a year its condition holds, has the effect of an unconditional step:

| Family | While the condition holds | Unconditional twin |
|---|---|---|
| `spend` | Every living person's base living spending is the written base times `1 + pct/100` (rounded to cents when the change starts); when the condition stops holding the written base comes back, with whatever growth, schedule steps, spending events and survivor shares applied in between. Categorized lines are not changed. | `spend:hh:<pct>@now` |
| `alloc` | Every account of the person that follows the economy at the start gets `e`% equity and the rest bonds; when it stops holding, each gets back its previous allocation. | `alloc:<person>:<e>@now` |
| `claim` | Social Security is claimed in the first year, from age 62 (`year - birth year`) to 70, whose January finds the condition holding and that is earlier than the planned claim, at that age (from the birth month; at 62, from the first month the person is 62 throughout, the engine's earliest month); otherwise the planned claim stands. | `claim:<person>@y<year>` |
| `retire` | In the January of the year retirement is due (`retirement_age`, or an earlier `retire` event), the retirement moves a year later; checked again the next year, at most 3 times (`RETIRE_DELAY_CAP_YEARS`). As for `retire` at an age, the person's `retire` events are dropped, `retirement_age` moves and the planned spending change at retirement (`retirement_spending_<person>` events) is re-dated with it; the Social Security claim stays. | `retire:<person>@age<planned + k>` |
| `roth` | The window and bracket compile into the spec as for `roth:...@now`; each January of the window in which the condition holds, that year's December conversion is skipped. Here the condition names the years to skip. | the plan without the step |

A record of a plan with rules carries `rules_active`: per rule, the years it acted (`spend` and `alloc`: each year
the change is in force; `claim`: the year it claims; `retire`: each year it delays; `roth`: each year it skips).
`TrialRecord.rule_years(token)` reads it. A record without rules has the field empty and serializes exactly as before
(the key is left out).

**Conflicts.** One rule per family and target: two conditional steps on one lever, or a conditional and an
unconditional one (`spend:hh:-5@now+spend:hh:-10@if-ddge25`), raise `ConflictingSteps`. Rules on different
levers combine and act in plan order on the same evaluation.

**What the tests hold** (`planning/tests/adviser/test_rules.py`):

- a trial in which a rule never acts gives exactly the record of the plan without it (for `roth`: of its
  `@now` twin), on a fixed economy for every family and on generated households and stochastic seeds;
- a trial in which a rule acts in every year it can gives exactly the record of its unconditional twin (`spend` and
  `alloc` from the first year, `claim` at the first eligible year, `retire` delayed to the cap, `roth` skipping
  every year: the plan without it); every comparison is exact, none needs a tolerance;
- the economy path, the economy digest and the death timings are the same with and without rules;
- an evaluation draws no random number and asks the economy for no year from the one being entered on; with every
  equity return after a year replaced, each decision up to the January after it is unchanged;
- records are the same for 1 and 2 worker processes and on repeated runs;
- every condition and conditional step token round-trips, and the conflicts above raise;
- the guardrail does what it says on a hand-checkable household (spending in a triggered year is the written
  spending times `1 - cut`, and the written spending returns when the condition stops holding), and so does a
  raise (`1 + pct`);
- the market level is the product of the past years' real equity returns, 1.0 in the first year; a crash in one
  year changes nothing up to its January and is seen in the January after; a cash-only retiree spending down
  triggers `ddge15` but never `bearge20`.

**Not supported** (`ConditionalStepUnsupported`): a condition outside the table; the families `k401`, `ira`,
`hsa`, `sweep`, `extra`, `prepay` and `order` (no rule runs them; `order` and `extra` would be cheap, the
contribution families would need the contribution plans moved mid-run); and a model with more than one currency
(the measures are read in one). A rule is evaluated only in January, so a condition that starts to hold in March
acts the next year; `roth` decides in January for a conversion made in December. Conditional steps are not
candidates of `applicable_steps` or the search; the adviser's reactive-rules stage (below) tries conditional `spend`
steps, and when asked for a household not on track conditional `retire` steps, after the search, on top of the
plan it proved.

## The objective

A plan is judged by the **utility** of each of its trials, computed afterwards from the trial's
record (`planning/adviser/trials.py`): consumption per year, shortfall years and their size, terminal
net worth after an heir's tax, deaths, and when each person stopped working. Nothing is simulated
to score a new profile.

**Consumption is living spending, with an owner's housing at its rental value.** A record keeps
each year's consumption (spending and housing outflows) split into `debt_interest` (mortgage
interest of every kind and private mortgage insurance) and `living` (the rest), and within `living`
the `owner_costs` (property tax, home insurance, upkeep, HOA dues, and the closing and selling costs
of a purchase or sale), with `home_value`, the value of the homes owned (a twelfth per month owned).
The objective's consumption (`consumption_of`) is `living - owner_costs + RENT_YIELD_PCT% x
home_value`: an owner consumes the rental value of the home (5% of its value a year,
`planning/adviser/objective.py`'s `RENT_YIELD_PCT`, the same constant the `sell` lever's rent uses) in place
of the costs of producing or trading that housing; a renter consumes its rent. So selling and
renting the same home is about neutral in consumption and shows its cost in wealth (the selling
costs, appreciation forgone), and a smaller home trades housing consumed for wealth. Paying a
mortgage down is not scored as consuming less: interest and principal stay out, and the benefit
shows in terminal wealth. Records made before the split fall back to their total, records made
before the owner costs to `living`. The reference below is measured with the same convention, so a
unit is still one year of the household's reference consumption.

**Money is scale-free.** Every amount is a ratio to the household's own reference, measured once
on the household as written (`Plan.EMPTY`) and shared by every plan of the household:

- `R`, the median over the unchanged household's trials of its real consumption (start-year
  money, as above) in its first full simulated year;
- the reference path, the median of each later year's consumption, so a year is measured
  against what the household as written expects to consume that year.

Scaling every dollar in a record and the reference by the same factor leaves the utility unchanged.
One utility unit is about one year of reference consumption.

**The four terms** (full formulas in the module docstring):

| Term | What it is |
|---|---|
| consumption | Each year's CRRA utility of consumption (living spending, an owned home's housing at its rental value) relative to the reference path; a year at the reference counts zero, so living longer at the expected consumption is neither a gain nor a loss. |
| shortfall | Minus a penalty per year with a shortfall (bills carried as new debt) and per log of their real total in years of `R`. Monotone in both; replaces a fixed bankruptcy threshold. |
| bequest | A concave function of terminal net worth after an heir's tax, in years of `R`. Zero or negative estates count zero: debt is never rewarded and never makes a NaN. |
| leisure | A value per year a living person is not working, until an age, counting the share of full time that part-time hours free and the years between retiring and going back to work. **A stated preference, not a fact**: without it working longer always wins; a profile may set it to zero. |

**The efficiency utility** (`efficiency_utility`) ranks efficiency steps. With living spending
and working years held fixed, two plans differ only in shortfalls, in terminal wealth and in when
and how much tax is paid, and taxes show up in the first two: a tax dollar paid is a dollar less
saved (compounded to the end), tax deferred past death is charged at the heir's rate, and a tax
bill the household cannot cover is a shortfall. So the efficiency utility is the shortfall term and
a wealth term alone; the consumption and leisure terms of two efficiency plans can differ only by
accounting, so leaving them out means no step wins by shifting what is counted as consumption. The
full utility (all four terms) ranks remedies, where spending and working years do change.

The wealth term values terminal wealth after the heir's tax against the household's own wealth:
`bequest_weight × u(max(W / M, 0.25))`, with `u` the CRRA function at curvature
`wealth_risk_aversion` (by default the profile's `risk_aversion`) and `M` the household's
reference wealth, the median terminal wealth of the household as written over the reference trials
(fixed before any candidate is scored, and at least one year of `R`). With spending and working
years fixed, wealth left over is the household's remaining spending capacity, so it carries the
risk attitude the profile applies to spending, not the estate preference (`bequest_curvature`,
which keeps its meaning in the full utility). Measured against `M`, a given percentage change in
terminal wealth weighs the same against the shortfall term in every household: 10% more than the
median is worth about `0.1 × bequest_weight`, against `shortfall_year_penalty` for a year short.
Because `u` is CRRA in `W / M`, the scale does not change how the term ranks a household's wealth
outcomes (above the floor). Terminal wealth that is zero, negative or below a quarter of `M`
counts as a quarter of `M` (finite, never a reward for debt); the term is increasing and concave,
bounded above by `bequest_weight / (curvature - 1)` for a curvature above 1, scale-free and
deterministic.

**Allocation advice follows from assumptions.** Which asset allocation wins follows from the
economy block's assumed returns and volatility and from the profile's risk aversion; the search
cannot discover a "right" allocation apart from them. With a log (curvature 1) wealth term the
search is close to growth-optimal and an equity premium makes all-equity win almost everywhere;
with the profile's risk aversion it trades expected wealth against its spread. Under the packaged
stochastic economy (equities 7% with 15% volatility, bonds 3% with 5%) the textbook equity share
for a curvature `g` is about `0.04 / (g × 0.0225) ≈ 1.8 / g`: all-equity at `g` = 1 or 1.5, about
90% at 2 and 60% at 3. On 20 generated households (generator version 4, `sample_households(20,
root_seed=7)`), the allocation with the best screening gain was 100% for 17 to 18 of the 26 adults
with allocation candidates under every profile with a log wealth term, against 17 (`spend_more`),
14 to 15 (`balanced`, `legacy`) and 6 (`security_first`, which mostly keeps its current 55-90%) with
the profile's risk aversion. A household's economy block that assumes other returns gets other
advice.

**Lifespan does not dominate.** A total over a lifetime mostly rewards living longer; this objective does not. Measured on 60 trials each of 10 generated households
(generator version 2, the household as written), years lived (summed over its adults) explain a
median of 10-16% of a household's utility variance, depending on the profile (72% at most, in one
household under `spend_more`), and 0.2-2% pooled within households. For the efficiency utility the
medians are 5-6% (28% for `spend_more`, whose 1% discount shrinks an estate left later) and
0.1-3% pooled.

**Profiles** (`PROFILES`; the parameters are design choices, recorded with every result):

| Profile | Risk aversion | Shortfall: per year / per log size | Bequest weight, curvature | Leisure per year (until 75) | Discount | Shortfall tolerance / failing from | In words |
|---|---|---|---|---|---|---|---|
| `security_first` | 3.0 | 8.0 / 2.0 | 2.0, 1.0 (log) | 0.05 | 0% | 5% / 25% | Never run short; keep a reserve; little value on time not working. |
| `balanced` (default) | 2.0 | 3.0 / 1.0 | 1.0, 1.0 (log) | 0.1 | 0% | 10% / 40% | Avoid shortfalls, steady consumption, an estate with diminishing returns, some value on retirement. |
| `spend_more` | 1.5 | 2.0 / 0.5 | 0.25, 1.0 (log) | 0.2 | 1% | 15% / 50% | Enjoy the money while alive; little weight on the estate. |
| `legacy` | 2.0 | 3.0 / 1.0 | 4.0, 0.5 | 0.05 | 0% | 10% / 40% | Leave as much as possible to heirs. |

Every profile floors the consumption ratio at 0.25 (years far below the path are mostly months in
a care facility that an insurer or Medicaid pays for, which the record does not see).

## Status

Every result says where the household stands, as written (`status_before`) and with the
efficiency plan (`status_after`), from the share of trials with any shortfall year on the
evaluation seeds (64 by default) and its exact (Clopper-Pearson) 90% interval, against the
profile's shortfall tolerance `t` and failing share `f` (table above):

- `on_track`: the interval's upper end is at most `t`. The trials have to show it: an interval that
  straddles the tolerance is `at_risk`, whatever the point estimate.
- `failing`: the interval's lower end is at least `f`.
- `at_risk`: everything else.

A share of trials can only be shown as small as the trials allow: with no shortfall in `n` trials
the upper end is `1 - 0.05^(1/n)`, 4.6% for 64 trials (recorded as `resolution`). So with 64
trials `balanced` is on track with at most 2 shortfalls (3.1%), `security_first` only with none,
`spend_more` with at most 4; a tolerance below the resolution is never reached, and the readable
output says so. Comparing two plans needs far fewer trials than this, which is why a status, a
remedy level and a headroom level are each measured on 64 trials while a confirmation uses 24.

## The search oracle

```bash
python -m planning.lab.oracle --seed 12 --workers 8                   # a generated household
python -m planning.lab.oracle --spec path/to/household.yaml --profile legacy --profile balanced
python -m planning.lab.oracle --spec h.yaml --scenario spec            # a spec under its own meta.scenario
python -m planning.lab.oracle --seed 12 --json                         # the full SearchResult
```

The command is also the inference-time verifier, so `--spec` accepts any path; the outputs of a
session for a real household belong in the user's private, git-ignored area, never in the repository.
`search_household(..., candidates=[...])` verifies a given list of steps instead of every applicable
one (a `spend` or `retire` step among them is listed as `preference` and not scored, and a step outside the
search's vocabulary as `invalid`). `vocabulary="extended"` (`--vocabulary extended`) takes the candidates from the
extended vocabulary (see "Vocabularies"); the default is `base`. The readable output leads with the status and headroom, then the
next step, the future steps and their evidence, then remedies, then what was ruled out.

**Seeds.** Screening seeds `A` (32), confirmation seeds `B` (24) and further evaluation seeds,
all disjoint; the evaluation set `E` is `B` and 40 more (64).

**Efficiency steps.**

1. The household as written runs on `A` (its trials give the reference) and on `E` (its status).
2. **Screening selects; it controls no error.** A candidate that compiles to exactly the household
   as written is `no_effect` without a trial. Every other efficiency candidate runs a pilot on the
   first 4 seeds of `A`; one with no effect (every paired difference exactly zero) or whose plain
   95% interval is below zero (ruled out) stops there. The rest run on 8 seeds and stop the same
   way. Promising candidates (positive mean, one-sided p below 0.25) double their trials, up to 32,
   unless already clearly ahead (p below 0.01); of the candidates of one family and target (which
   set the same thing, so at most one enters a plan) only the 2 with the largest gains keep
   doubling per profile. Then, per profile, up to 6 candidates are *carried* to confirmation
   (`screened_in`): those with a positive mean gain, not ruled out, with the smallest p-values, at
   most one per family and target and one per compiled spec.
3. **Confirmation controls the error.** Per profile, the carried steps are tried in order of
   screening gain by the efficiency utility. A conflicting step is skipped; after the first step
   the combined plan must still show a positive mean gain over the current plan on the screening
   seeds (a selection check). The combined plan's paired gain over the current plan is then tested
   on confirmation seeds disjoint from `A` (`E` and 32 more) at 24, 64 and 96 trials: the look at 24
   can only stop the test for futility (mean gain not positive); a step is accepted only at 64 or
   96 trials, when its two-sided `1 - alpha / (6 × 2)` interval lies above zero. So a step is
   always accepted on all 64 evaluation trials, the trials that give the status with the plan. The plan stage may
   use all of the profile's budget except what the plan's status needs, so leftover trials go to
   confirmation first. At most 4 steps and 6 tests. After a step is accepted, Roth conversion
   candidates that only the changed household has (a conversion of the pre-tax money a deferral
   step starts) are tried too; having no screening, each must show a positive mean gain on all of
   `A` before its confirmation, and it counts as one of the 6 tests. A step's reported gain and
   interval are those of the look that accepted it, on confirmation seeds only.
4. **Plan check.** The whole plan's paired gain over the household as written on the 64
   evaluation trials is recorded (`ProfileResult.plan_check`: mean, interval, trials, and the
   trials in which the plan adds or removes a shortfall). While that mean is not positive the last
   step is dropped (`dropped_by_plan_check` in `attempts`). Every prefix was already run on those
   trials, so this costs nothing; it never accepts anything.

**The guarantee.** Per household and profile, the family is that profile's confirmation tests (at
most 6), each of the hypothesis that adding the step to the plan accepted so far does not raise
the expected efficiency utility. Only the two accepting looks spend error (a futility stop cannot
accept anything); each has one-sided error at most `alpha / (2 × 6 × 2)`, so by the union bound the chance that the plan holds any step whose hypothesis is true is at most
`alpha / 2` = 2.5%, however many candidates were screened: selection uses the screening seeds and
earlier confirmation decisions only. It is nominal in two ways. It rests on the paired t-interval
at each look, which simulations confirm for do-nothing steps, normal and heavy-tailed symmetric
noise and positively skewed noise (family-wise rates 0 to 1.9%), but **not** for a step whose
gains are small and frequent and whose losses are large and rare. And later steps are tested on
the same confirmation seeds that accepted earlier ones, with the plan so far taken as given.

**What the trials cannot see.** A step that harms a small share of futures can still pass when
the harmed futures are missing from the accepting trials, or too few. The chance that 64 trials
hold no harmed future at all:

| Share of futures harmed | 1% | 2% | 5% | 10% |
|---|---|---|---|---|
| 64 trials see none | 53% | 27% | 3.7% | 0.1% |
| 96 trials see none | 38% | 14% | 0.7% | under 0.01% |

Seeing a harmed future does not settle it either. In simulation, a step whose gain is nothing on
average, made of a small gain in most trials and a large loss in the rest, is accepted by a
profile's confirmation stage (6 tests) with this frequency:

| Large losses in | 30% of trials | 10% | 3% |
|---|---|---|---|
| Accepting at 64 and 96 trials | 4.4% | 19% | 61% |
| Accepting from 24 trials (before) | 9% | 48% | 88% |

Raising the equity share or paying a mortgage down can have that shape (more wealth in most
futures, a shortfall in a rare bad one). No margin or family-specific rule is added for it; the
plan check is a backstop on the evaluation trials.

**Ladders.** Remedy and headroom levels are ordered so that a level can hold only if every level
before it does (a milder cut, more spending or less work never runs short less often). The search
checks the far end first (the most severe remedy, the largest headroom), then the near end, then
halves the gap, every level on the same 64 evaluation seeds with its own test at the full level;
a five-level ladder costs one check when the far end settles it and at most four otherwise. The
error bound rests on monotonicity in each trial: a trial short at one level is short at every later
level on the same seed (same economy, same deaths). Then the count short only grows along the
ladder, the answer is exactly what a walk from the near end gives (a fixed-sequence test), and a
ladder's answer is wrong with probability at most 5% whatever the number of checks; without it, a
union bound gives 5% per check on the path. Each ladder counts the breaks of that monotonicity it
can see (`violations`).

**Remedies** (when `status_after` is not `on_track`). Each lever's answer is its least severe level
that brings the plan on track (wrong with probability at most 5%, as above). When the chosen
remedy's gain under the profile's full utility has an interval entirely below zero, the result
says so (`Remedies.not_worth_it`): reaching the tolerance costs the profile more than the reduced
risk is worth to it. The levers' answers are ranked by the profile's full utility (paired against the plan on `E`); the
first is the remedy, the others are listed as alternatives with what each achieved. When no single
lever suffices the combination is walked the same way; when nothing on the grid suffices the
result says so and reports the best level found. A level whose first 32 trials already have more
shortfalls than an on-track level may have stops there, so a clearly failing level costs half.

**Headroom** (when `status_after` is `on_track`). For the spending ladder and each working adult's
retirement ladder the headroom is the largest level that stays on track (0 when the smallest does
not), reported with its shortfall share and interval and those of the next level up, so the reader
can see how sharp the limit is. It is beyond what holds with probability at most 5% per ladder, and
a share below the resolution is never claimed. When every level holds, the top of the grid is a
lower bound. A ladder the budget stops before any level settles it is reported as not evaluated
(value `None`), never as 0, and a ladder the budget leaves out is listed in `not_evaluated`.
Headroom is measured on the recommended plan and is never a step.

**Basis**, from the efficiency search:

- `clear`: an efficiency step is proven, or every candidate was shown not to help;
- `equivalent`: nothing proven, something not ruled out; the plan stays as written;
- `no_viable`: the household is `failing` even with the best remedy on the grid. Its proven steps
  are listed, but there is no next or future step.

**Budget.** `SearchBudget.max_trials` caps the trials per household and is never exceeded. Each
profile has its own allowance (`profile_allowance`, default 1000): the reference and screening
may use `max_trials - profiles × allowance` (1000 by default; `SearchBudget.for_profiles(n)` is the
default for `n` profiles), and profile `i` may use everything not reserved for the profiles after
it, so what screening or an earlier profile leaves passes on and no profile can leave a later one
without its confirmation runs. Within a profile the plan stage keeps back what the plan's status
needs. `SearchResult.budget_use` reports the trials each stage simulated (`reference`,
`screening`, and per profile `plan`, `status`, `remedies`, `headroom`). Trials are cached by
compiled spec and seed, so nothing is simulated twice and all profiles share them. Plans whose
trials did not meet the same random draws as the plan they are compared with get Welch's unpaired
interval, marked `paired: false`. One process pool serves the whole search, and
`to_dict(timing=False)` is identical for any number of workers. `SearchBudget.for_dataset(n)` is a
cheaper budget for generating a dataset: the same evidence settings, a smaller allowance per
profile (600), only the best promising candidate of each family and target doubling its screening
trials, and only the spending headroom ladder (the retirement ladders, the costliest part of a
two-earner couple's search, are listed as not evaluated, never as zero).

**A sample** (made before the cost changes below). On 40 generated training households (generator version 3, `sample_households(40,
root_seed=42)`, trial seed 0, `balanced`, default budget, 8 workers on a shared machine): 36 were
on track as written, 2 at risk and 2 failing; with the efficiency plan 37, 2 and 1; with a remedy
39 on track and 1 failing (`no_viable`). Bases: 31 `clear`, 8 `equivalent`, 1 `no_viable`. Plans
held 0 to 4 efficiency steps (8, 6, 8, 10 and 8 households), and 31 had a next step (sweep 10,
alloc 7, k401 4, roth 3, ira 3, extra 2, prepay 1, order 1). Some families sit at a grid edge most
of the time: `alloc` at 100% equity (16 of 17), `sweep` at the 3-month floor (16 of 16), `extra`
at 1000 a month (5 of 6), and `k401` at 15% of pay (8 of 11; 1 at the maximum). Three households needed a remedy: working 3
more years, spending 10% less, and one where nothing on the grid sufficed. Spending headroom was
+50%, the top of the grid, for 23 of the 37 households on track (0 for 3, +5 to +30% for 11);
retiring 5 years earlier stayed within tolerance on 22 of 36 retirement ladders. The search
simulated a median of 1388 trials (496 to 2000; 8 households, all two-earner couples, ran out of budget,
5 of them in a headroom ladder) and spent a median of 690 CPU seconds (60 to 3100, 0.10 to 1.7 a trial).
On the first generator's households (more fragile: 23 on track, 9 at risk, 8 failing) remedies
were needed by 17 and sufficed for 5.

**Cost.** On 20 generated households (generator version 4, `sample_households(20, root_seed=7)`,
trial seed 0, `balanced` with a log wealth term so that only the procedure differs), the ladder
search, the pilot look, the shared hypotheses and the per-target limit cut the trials per household
from a mean of 1416 (median 1516) to 942 (median 924): reference 96 and 96, screening 636 and 493,
plan 194 and 147, status 28 and 32, remedies 67 and 58, headroom 395 and 117. Bases were unchanged
(14 clear, 4 equivalent, 2 no viable), and 4 households hit the budget before against none after.
CPU time fell from a mean of 853 to 425 seconds a household on a machine shared with other jobs.
With the profile's own risk aversion the default budget used a mean of 948 trials and
`SearchBudget.for_dataset()` 797 (median 758). Across the 47 ladders searched no trial broke the
monotonicity the ladder search relies on.

**Selection, confirmation and the household's own wealth: a pilot.** On a 60-household pilot
(generator version 6, `python -m planning.lab.generate run --split train --root-seed 20261216
--households 60`, dataset budget, one profile per household), confirming carried candidates in
looks and measuring wealth against the household's own median turned 31 clear and 29 equivalent
results into 50 and 10; among households at risk as written, 2 of 19 clear became 11. Trials per
household rose from a median of 806 to 1028 of 1600 (CPU 354 to 440 seconds), most of it spent on
confirmation. The equivalent results left are mostly households at risk where the carried steps'
gains (a few tenths of a year) sit inside an interval widened by the trials in which a shortfall
appears or disappears: 96 confirmation trials at the per-look level are too few for them, and a
regression to the mean after screening (screening winners with a negative mean at the first look)
accounts for most of the other failed tests. With acceptance moved to the full 64 evaluation trials the same pilot gave
51 clear and 9 equivalent, a median of 1076 trials (CPU 420 seconds), the status stage no longer
simulating anything, and the plan check never removing a step; none of the 51 plans adds a
shortfall in any evaluation trial (they remove 79 in all).

**Reading a result.** `SearchResult.profiles[name]` holds `status_before`, `status_after`, the
`plan` (efficiency steps in the order added, each with its marginal gain and interval on `B`),
the `next_step` (the proven step that takes effect now with the largest gain, or none), the
`future_steps` (the rest, in the order they take effect), `headroom` or `remedies` (every ladder
walked, each level's status), and the `basis`. `SearchResult.candidates` lists every candidate
with its trials, gain and interval per profile, screening status, whether it was paired, and
readable outcomes (share of trials with a shortfall, 10th/50th/90th percentile after-tax terminal
net worth, median consumption relative to `R`). Gains are in years of reference consumption.
For a caller in the same process, `SearchResult.evaluation_records` holds the household as written
on the evaluation seeds (one `TrialRecord` each; `to_dict()` leaves them out unless
`records=True`), `search_seeds(root_seed, budget)` / `evaluation_seeds(...)` give the seeds the
search uses, and `search_household(..., initializer=, initargs=)` runs a function in each worker
of the pool it creates (`executor=` uses the caller's own pool instead).

## The decision environment

`planning/adviser/env.py` turns the simulator into a decision environment for decision rules. Its module
docstring is the full reference (every action slot, every observation feature with its scaling, both rewards); this
is the summary.

**An episode** is one simulated future of one household: `reset` picks the household, the trial seed (the economy
and mortality path) and the preference profile, and each `step` takes one decision and simulates one year. The
decision is taken where the rule executor evaluates its conditions (see "State-contingent rules"): before the first
simulated month of each year, after last December's year end. The month loop is `simulate_trial`'s, paused at each
year start. It is built from any generated household spec, not one fixed
household.

**Actions** (`MultiDiscrete`, index 0 of every slot is the household as written, so the all-zero action is the
reference policy):

| Slot | Values | Masked |
|---|---|---|
| `spend` | as written, -20, -10, +10, +20% of written living spending | when nobody has living spending |
| `alloc:<k>` | as written, 40, 60, 80, 100% equity in adult `k`'s accounts that follow the economy | without such accounts |
| `claim:<k>` | no, yes: claim Social Security now | unless alive, 62 to 70, not yet claimed, and earlier than planned |
| `retire:<k>` | no, yes: delay retirement another year | except in the January retirement is due, up to the rules' cap of 3 delays |
| `roth:<k>` | no, yes: skip this year's Roth conversion | when no conversion is scheduled that year |

Two adult slots are always laid out; a single household's second adult is masked. Each lever is the conditional
step's own (the environment's executor holds one rule per grid level and switches it with the action), so an
action's effect in a year is exactly what the conditional step does in a year its condition holds. `levers="spend"`,
`"spend_alloc"` or `"all"` restricts the action space. `action_masks()` gives a mask per slot and `info["action_mask"]`
their concatenation; an illegal value is played as written and named in `info["illegal_slots"]`
(`strict_actions=True` raises instead).

**Observations** are a fixed-length vector (`feature_names()`) of what the household can know that January: the rule
executor's measures (funding in years, drawdown, market drawdown and level), ages and each adult's state (alive,
working, retired, claimed, years to planned retirement), written spending relative to pay, debts and homes, the
shares of investable balances by tax class, last year's real stock return and inflation, the time index, last
year's choices and the profile's parameters. The table with each feature's scaling is in the module docstring.

**Rewards.** `paired` (the default) pays, at termination, the episode's utility (`objective.utility` under the
episode's profile) minus the utility of the reference policy, the household as written, on the same household,
trial seed and profile. A long life or a good economy lifts both, so the paired return measures what the decisions
changed. `absolute` pays the
utility in yearly increments: each year's consumption term and the change in the shortfall term, then at termination
the rest (the last year, the bequest and leisure terms, which exist only for the finished trial); the increments sum
to the utility up to float summation. `paired_dense` pays the paired return year by year: each year the `absolute`
increment minus the one the household as written earned in the same year of the same future (0 once that future has
ended), and at termination the rest, so the rewards sum to the `paired` return (within `1e-9`) and the household as
written earns exactly 0 every year; the as-written yearly path is simulated once per household and trial seed and
cached with its record. The household's `Reference` comes from 16 trials of the household as written
on the search's screening seeds for a fixed root (`REFERENCE_ROOT_SEED`), cached per household; an episode's trial
seed is never one of them. The reference policy's record is simulated once per household and trial seed and cached
(`SimulationCache`, shared by `make_vec_env`'s copies, which run in one process).

**What the tests hold** (`planning/tests/adviser/test_env.py`): an episode with every slot as written ends with exactly
`simulate_trial(spec, seed)`'s record (single and couple, retired and working households); `FixedRule` playing a
conditional step of each family through the environment ends with exactly `run_paired`'s record of that step and
acts in the same years; the absolute rewards sum to the utility within `1e-9`, a year without a shortfall pays
exactly its consumption term, the paired reward is the total minus the reference total and the reference policy
scores exactly 0; observations up to a year are unchanged when every later equity return is changed; masks and
illegal actions behave as above; the same household, trial seed, profile and actions give the same episode bit for
bit whatever ran before; an environment on the `train` split never draws another split's household; and gymnasium's
`check_env` passes. `planning/tests/lab/test_policy_eval.py` holds the `paired_dense` identities.

**Monthly decisions** (`EnvConfig(cadence="month")`; the default `"year"` is everything above, unchanged). The
trial pauses before every simulated month, and the policy may change any number of levers there through an *edit
loop*: the action is one `Discrete` index, `advance` (0) or an edit. An edit sets one lever of one target to one
value (`spend=-10`, `alloc:0=60`, `claim:0=yes`, `retire:0=delay`, `roth:0=skip`), takes no simulated time and pays
no reward; `advance` simulates the month. An edit **persists**: it is the setting in force until changed again
(`info["settings"]`), not the month's choice. With every lever there are 21 edits (22 actions).

| Lever | Monthly edit | Legal when |
|---|---|---|
| `spend` | as written, -20, -10, +10, +20% (the yearly grid), from this month | someone has living spending |
| `alloc:<k>` | as written, 40, 60, 80, 100% equity; the accounts are rebalanced to the target that month | adult `k` has accounts that follow the economy |
| `claim:<k>` | claim Social Security from this month, at the exact age | alive, 62 to 70 by exact age, from the first month the person is 62 throughout (the engine's `earliest_claim_period`), not yet paid, earlier than planned |
| `retire:<k>` | delay the due retirement a year (the yearly lever) | any month of the year it is due, up to its month; at most 3 delays |
| `roth:<k>` | skip this year's conversions that have not run (December for a bracket fill) | such a conversion is still ahead this year |

*Masks* (`action_masks()`, one boolean per action; `info["action_mask"]` the same):
`advance` is always legal; an edit is masked when its slot has no target in the household, when it sets the value in
force, when the lever does not allow it now, and when its slot was already edited this month. That last rule is what
ends every month's loop (at most one edit per slot, then only `advance`): masking only the value in force would not,
since a lever with three values could alternate forever. It costs nothing, as edits take no time. *An illegal edit*
(masked or out of range) is ignored and counts as `advance`, named in `info["illegal_edits"]` (`strict_actions=True`
raises), so an illegal choice never changes anything, it only ends the month early. *Rule policies* use
`env.step_month(edits)`, the month's edits as a list (an illegal one ends the list), then `advance`; `AsWritten`,
`FixedRule`, `Constant` and `ThresholdPolicy` give them (`month_edits`: their targets on the month's observation,
edits only where a target moved), `RandomPolicy` takes a random legal action every step, and
`YearlyReplay(policy)` plays a yearly rule-like policy monthly exactly as the yearly environment plays it (in each
year's first month, on `info["year_observation"]`, the yearly observation with marks over year starts only, and
`info["year_masks"]`; a yearly claim, which claims at the age reached that year in the birth month, is made in the
birth month).

*The observation* (`feature_names("month")`) is the 65 yearly features, with monthly definitions where the yearly one
reads a year end (the rule executor's measures at the start of the month: balances as of the end of last month, the
price level and the market's real level through last month, high-water marks over every month; the time features
by month; `prev_*` the settings in force; `roth_scheduled` and `claim_legal` for this month), then 11 month features
(`month_of_year`, `first_month_of_year`, `months_since_change`, `edits_this_month`, last month's real equity return
and inflation, the year-to-date real equity return, living spending and shortfall, and each adult's
`retire_legal`). The module docstring has each definition. *Rewards* are the yearly ones; `absolute` and
`paired_dense` pay a year's increment at the `advance` that closes the year. The spending grid is kept: a finer grid
is a separate question from timing, and keeping it lets the yearly and monthly environments be compared on the same
levers and the same saved rule format.

*More levers.* `EnvConfig(lever_providers=(...))` adds levers from a `LeverProvider`: a fixed layout of `EditSlot`s
(positional names stable across households, value tokens, one-way or not) bound per trial to a `BoundLevers` (each
slot's target or None, the setting in force, legality now, `apply`, features). Their edits follow the built-in ones
in the action space and their features follow the month features; the same masks, persistence and illegal-edit rule
apply.

*What the tests hold* (`planning/tests/adviser/test_env_monthly.py`): monthly with no edits gives exactly `simulate_trial`'s
record; a yearly action sequence replayed as edits in each year's first month gives exactly the yearly environment's
record (spend, alloc, retire and roth; a claim edit in January claims at January's exact age, so a yearly claim is
replayed in the birth month), and `YearlyReplay` does for every lever; edits never move the economy digest or the
deaths; for each lever family the engine's month-level ledger is unchanged before the edit's month and changes from
it (spending a tenth lower from that month, growth at the new mix, benefits from that month, wages continuing past
the due month, no December conversion), and a retirement delay decided in January, May or the due month itself gives
the same record; masks after every edit, the edit loop's end, persistence, the illegal-edit rule (both interfaces,
strict and not), determinism whatever ran before; observations up to a month unchanged when later months' returns
change; January funding, market level, yearly observation and masks equal the yearly environment's; the reward
identities; `check_env`; and a provider's edits, masks, features and persistence.

**Households.** The environment plays the household it is given (`options={"spec": ...}`).
`planning.lab.tuning.sampled_env.SampledEnv` draws generated ones by the dataset generator's split rule, so `split="train"`
never sees a validation, test or held-out household; a path goes through `require_synthetic_source`.

**Policies** (`planning/adviser/policies.py`): `AsWritten`, `FixedRule` (conditional-step tokens such as
`spend:hh:-10@if-fundlt15`), `Constant`, `RandomPolicy` and `ThresholdPolicy` (spending by funding band, equity by age
and funding; a flat parameter vector with bounds for a derivative-free tuner). `evaluate_policy(policy, households,
n, profile, trial_root_seed=)` returns one paired difference per episode on common random numbers; its summary gives
standard errors over episodes and over households and a household-bootstrap interval. Each household gets `n`
futures of its own (`household_trial_seeds`: a SHA-256 hash of the root trial seed, the household and an index,
never a reference seed). Households that share an economy block meet the same economy path on the same trial seed,
so one seed list for every household would make their outcomes move together while the household bootstrap treats
them as independent; a seed list is still accepted for replaying given futures and warns (`SharedFuturesWarning`)
when it covers several households. Every policy evaluated with the same root meets the same futures on a household.
