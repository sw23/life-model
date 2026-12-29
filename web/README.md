# life-model web app

A web interface for life-model: build a household, simulate it, and see what happened in any year. The
Python package itself runs in the visitor's browser through [Pyodide](https://pyodide.org), so there is no server, and
a household never leaves the browser.

The `Web app` workflow (`.github/workflows/app.yml`) publishes it to <https://sw23.github.io/life-model/> with each
release. `public/404.html` sends links to the documentation that used to be there to Read the Docs.

## Run it

You need Python 3.12 or later and Node 22.18 or later. From `web/`:

```bash
npm install
python scripts/build_wheels.py   # builds life-model from this checkout; repeat after changing src/life_model
npm run dev
```

Then open <http://localhost:5173/life-model/>. Pyodide and its packages come from the jsDelivr CDN.

## Check it

```bash
npm test                      # household edits and formatting
npm run build                 # type check and production build, in web/dist
npm run smoke                 # runs the build in your installed Chrome
python -m pytest web/tests    # the Python bridge, and every edit the form offers; from the repository root
```

`web/tests/form_edits.mjs` applies each edit to a new household and to every example, and `test_form_edits.py` checks
that the simulator accepts the results. When the form gains an edit, add it there.

## AI agents

The page offers tools to an AI agent in the browser through [WebMCP](https://developer.chrome.com/docs/ai/webmcp):

| Tool | What it does |
|---|---|
| `get_household` | The household on the page, as YAML |
| `get_results` | Net worth by year, taxes, unpaid bills and the assumptions to check |
| `explain_year` | What happened in a year |
| `get_household_format` | The fields of a household or of one of its sections |
| `change_household` | Apply a JSON merge patch, and return the new results |
| `replace_household` | Start from YAML, an example or a new household |

A change that the simulator would refuse is not made, and the page offers to undo one that is. The tools are only for
agents that the visitor runs: the page sends nothing itself, but an agent sends what it reads to its provider.

WebMCP is experimental. On <https://sw23.github.io> Chrome has it through an origin trial, whose token is in `index.html`
and expires on March 30, 2027. Anywhere else, such as on localhost, turn on `chrome://flags/#enable-webmcp-testing`. Other
browsers show the page as usual, without the tools.

## How it fits together

- `src/household/` holds a household spec and the edits the form makes to it. The form covers people, jobs, common
  accounts and what goes into them, loans and credit cards, health costs, housing, children, common events and growth
  rates; everything else in a spec is kept as it is, and can be edited as YAML.
- `src/engine/types.ts` is the interface to the simulator. `browser.ts` implements it with a Web Worker (`worker.ts`)
  that runs Pyodide and calls `bridge.py`, a thin layer over `life_model.api`.
- `src/components/` is the interface.
- `src/agentTools.ts` has the tools for AI agents, and `src/useAgentTools.ts` offers them to the browser.

The worker replaces SciPy with a stand-in: Mesa imports it for spatial grids that life-model does not use, and it is a
14 MB download.
