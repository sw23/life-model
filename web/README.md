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

## How it fits together

- `src/household/` holds a household spec and the edits the form makes to it. The form covers people, jobs, common
  accounts and what goes into them, loans and credit cards, health costs, housing, children, common events and growth
  rates; everything else in a spec is kept as it is, and can be edited as YAML.
- `src/engine/types.ts` is the interface to the simulator. `browser.ts` implements it with a Web Worker (`worker.ts`)
  that runs Pyodide and calls `bridge.py`, a thin layer over `life_model.api`.
- `src/components/` is the interface.

The worker replaces SciPy with a stand-in: Mesa imports it for spatial grids that life-model does not use, and it is a
14 MB download.
