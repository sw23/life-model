# life-model web app

A web interface for life-model: build a household, simulate it, and see what happened in any year. The
Python package itself runs in the visitor's browser through [Pyodide](https://pyodide.org), so there is no server, and
a household never leaves the browser. [Using the web app](../docs/web-app.md) is the guide for its visitors: update it when
the form or the results change, and the short how-to under the app, in `index.html`, when it no longer fits them.

The `Web app` workflow (`.github/workflows/app.yml`) publishes it to <https://sw23.github.io/life-model/> with each
release. `public/404.html` sends links to the documentation that used to be there to Read the Docs.

## Run it

You need Python 3.12 or later and Node 22.18 or later. From `web/`:

```bash
npm install
python scripts/build_wheels.py   # builds life-model from this checkout; repeat after changing src/life_model
npm run warm-start               # optional: lets the app start sooner; run it after build_wheels.py and before a build
npm run dev
```

Then open <http://localhost:5173/life-model/>. Pyodide and its packages come from the jsDelivr CDN.

## Check it

```bash
npm test                      # household edits and formatting
npm run build                 # type check and production build, in web/dist
npm run smoke                 # runs the build in your installed Chrome, and types into the form
python -m pytest web/tests    # the Python bridge, and every edit the form offers; from the repository root
```

`web/tests/form_edits.mjs` applies each edit to a new household, to every example and to those in `linked_households.mjs`,
whose parts name each other in every way that a spec allows. `test_form_edits.py` checks that the simulator accepts the
results. When the form gains an edit, add it there. When a spec gains a field that holds the id of something, a test asks
for it in `linked_households.mjs`: an edit that removes what is named has to clean the field up (`src/household/links.ts`), and
say so when it changes more than was asked.

An edit can depend on what it changes: a new age moves the years someone has lived in Canada. So a `NumberField` makes each
text typed in it an edit of the household as it was before the first one, and typing 46 over 45 never goes through an age
of 4. `typeInForm` in `scripts/smoke.mjs` types a digit at a time to check it.

`HouseholdEditor` keeps each new salary that nobody has entered at what the job would pay, after every edit (`followPay`).

What the simulator finds wrong with a household is written for its text, and what it warns of while it runs is for its developers.
`findingText.ts` has the page's own words for each code that the form can lead to. The details they name come from `bridge.py`: from
the household where it can tell them (`_DETAILS`), or else from the message (`_CODES`), whose words can change. Anything else is
shown in the simulator's words, with its place in the text. Tests fail when `src/life_model` gains a warning of a run without a
code, or edits of the form lead to a finding without the page's words. `web/tests/visitor_edits.mjs` makes those edits: each one the
form offers, with numbers at their limits and events in any order, and several in a row picked at random (always the same ones).
When the form gains a field, add it there too.

`src/useSaved.ts` keeps the household in the browser. A number being typed is saved once its field is left, on Enter, after a second,
or when the page is hidden or left, and the footer says so until then. If the page ends in the middle of a number on which others
depend, such as an age, only the digits are saved, and the household from before them is kept beside it: the edit that finishes the
number on the next visit is again one of that household (`src/household/unfinished.ts`, which lists these numbers).

A household that another tab has saved since is never overwritten. Beside the household, under a key of its own that other versions
of the page ignore, `src/household/storage.ts` stores its `origin`: each edit saved keeps it, and a household that takes the place of
the last one gets a new one, as when an example or a file is opened, when "Keep this one" is chosen, and when Undo goes back over
either. By that, a page whose own changes are all saved goes on silently from another tab's further edits, and shows another
household with a message and a way back. A page with something that would be lost asks. A page does not write what is stored
already: it hears of another tab's edits a moment later, and writing one of them back would undo the next. The comparison is written
only by the page on which it changed.

`src/components/Message.tsx` is what the page says over the form: the question takes the focus, though not from a number that is being
typed until that is finished, and anything else is a Tab away until the visitor goes elsewhere. `scripts/smoke_saving.mjs`, part of
`npm run smoke`, checks all of this in Chrome.

`node scripts/screenshots.mjs` makes the pictures of the guide from the build, and prints the amounts that the guide quotes.
Run it when the page looks different.

## AI agents

The page offers tools to an AI agent in the browser through [WebMCP](https://developer.chrome.com/docs/ai/webmcp):

| Tool | What it does |
|---|---|
| `get_household` | The household on the page, as YAML |
| `get_results` | Net worth by year, taxes, unpaid bills and the assumptions to check |
| `explain_year` | What happened in a year |
| `get_household_format` | The fields of a household or of one of its sections |
| `change_household` | Apply a JSON merge patch, and return the new results |
| `replace_household` | Start from YAML, an example or a new household in any country the form knows |

A change that the simulator would refuse is not made, nor is one while the visitor is typing a number. The page offers to undo
one that is made, until it is closed or reloaded. The tools are only for agents that the visitor runs: the page sends nothing
itself, but an agent sends what it reads to its provider.

WebMCP is experimental. On <https://sw23.github.io> Chrome has it through an origin trial, whose token is in `index.html`
and expires on March 30, 2027. Anywhere else, such as on localhost, turn on `chrome://flags/#enable-webmcp-testing`. Other
browsers show the page as usual, without the tools.

## How it fits together

- `src/household/` holds a household spec and the edits the form makes to it. `countries/` has all
  that is particular to a country, one file each, and `country.ts` moves a household from one to another. The form covers people, jobs, common
  accounts and what goes into them, loans and credit cards, health costs, housing, children, common events and growth
  rates; everything else in a spec is kept as it is, and can be edited as YAML.
- `src/engine/types.ts` is the interface to the simulator. `browser.ts` implements it with a Web Worker (`worker.ts`)
  that runs Pyodide and calls `bridge.py`, a thin layer over `life_model.api`.
- `src/components/` is the interface. `countries/` in it has the fields that one country's people have.
- `src/agentTools.ts` has the tools for AI agents, and `src/useAgentTools.ts` offers them to the browser.

## Add a country

The form treats every country alike, the U.S. included. For one that has a [country pack](../docs/countries.md) in the
simulator:

1. Describe it in `src/household/countries/<code>.ts`: a `CountryForm` (`form.ts` explains each part), and the edits that only its
   fields make. List it in `index.ts`.
2. Put its fields for pensions, health and the like in `src/components/countries/<code>.tsx`, and list them in the `index.ts` there.
3. Add the edits its fields make to `countryEdits` in `web/tests/form_edits.mjs`.
4. Describe its fields in [Using the web app](../docs/web-app.md).

The type check fails until steps 1 and 2 are both done. The menus, the move to and from every other country, the currency, the
tools for AI agents, the warm start and most tests read the list, so they need no change. `test_countries.py` checks the
description against the pack, so it also fails when a pack gains an account or an event that the form does not know about. A
region that the pack learns to simulate appears in the form by itself.

## How it starts

A page load starts Python again, which takes seconds. `scripts/warm_start.mjs` prepares what shortens that, in the
Pyodide that the browser runs:

- the modules the app imports, already compiled, so that the browser does not compile them on each load;
- what the form offers and the results of a new household, which the page shows while Python starts. The build also has the
  usual growth rates from it: in one made without them, a new salary added before Python has started has no raises.

The page also saves its last results in the browser, and shows them on the next visit if the household and the build
are the same.

Pyodide's version is exact in `package.json`, and the CDN never changes the files of a version, so the live site keeps
the one it was built and tested with. Dependabot proposes a new version in a pull request of its own.

The worker replaces SciPy with a stand-in: Mesa imports it for spatial grids that life-model does not use, and it is a
14 MB download. NetworkX, which Mesa can do without, is left out.
