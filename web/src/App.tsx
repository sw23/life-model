import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { canCompare, compare } from "./comparison";
import { Comparison, ComparisonBar } from "./components/Comparison";
import type { Draft } from "./components/fields";
import { Findings } from "./components/Findings";
import { HouseholdEditor } from "./components/HouseholdEditor";
import { Message, Messages } from "./components/Message";
import { Results } from "./components/Results";
import { TextEditor } from "./components/TextEditor";
import { ThemeButton } from "./components/ThemeButton";
import { UndoButtons } from "./components/UndoButtons";
import { YearDetail } from "./components/YearDetail";
import { type EngineStatus, startBrowserEngine } from "./engine/browser";
import type { Catalog, Engine, WarmStart } from "./engine/types";
import { same } from "./history";
import { householdCountry } from "./household/countries";
import { newHousehold } from "./household/edit";
import { type Before, loadBefore, loadResults, loadSaved, saveBefore, savedText, saveResults } from "./household/storage";
import { supportsAgents, useAgentTools } from "./useAgentTools";
import type { Household } from "./household/types";
import { useHistory } from "./useHistory";
import { useSaved } from "./useSaved";
import { useSimulation } from "./useSimulation";

const NEW = "new";

interface Notice {
  message: string;
  /** The household to go back to. */
  undo?: Household;
  /** Whether that is another tab's, which may run another version of the page. */
  fromElsewhere?: boolean;
}

async function fetchWarmStart(): Promise<WarmStart> {
  return (await fetch(`${import.meta.env.BASE_URL}wheels/start.json`)).json();
}

function useEngine() {
  const [attempt, setAttempt] = useState(0);
  const [engine, setEngine] = useState<Engine | null>(null);
  const [status, setStatus] = useState<EngineStatus>({ state: "loading", message: "Starting" });
  useEffect(() => {
    setStatus({ state: "loading", message: "Starting" });
    const started = startBrowserEngine(setStatus);
    setEngine(started);
    return () => started.dispose();
  }, [attempt]);
  return { engine, status, retry: () => setAttempt((n) => n + 1) };
}

export function App() {
  const { engine, status, retry } = useEngine();
  const ready = status.state === "ready";
  const [catalog, setCatalog] = useState<Catalog>({ examples: [], regions: {}, flatRates: {}, rates: __RATES__ });
  const [savedBefore] = useState(loadSaved);
  const history = useHistory<Household>(() => savedBefore ?? newHousehold(new Date().getFullYear()));
  const household = history.value;
  // The household as it was opened: while it is unchanged, opening another one loses nothing.
  const opened = useRef<Household | null>(savedBefore ? null : household);
  // Whether the household is known to be in the format that this version of the simulator reads.
  const [upgraded, setUpgraded] = useState(opened.current !== null);
  const [year, setYear] = useState<number | null>(null);
  const [startYearMoney, setStartYearMoney] = useState(true);
  const [text, setText] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [before, setBefore] = useState<Before | null>(loadBefore);
  const file = useRef<HTMLInputElement>(null);
  const draft = useRef<Draft | null>(null);
  // What this page last read from the browser: while it is unchanged, another tab's can take its place.
  const loaded = useRef(household);
  // What a household was compared with when another took its place, to come back with it.
  const comparisons = useRef(new WeakMap<Household, Before | null>());
  const { saved, keep } = useSaved(household, draft, () => followOther());
  const elsewhere = saved === "elsewhere";
  // The household for which the visitor closed the question about another tab's: an edit asks again.
  const [putOff, setPutOff] = useState<Household | null>(null);
  const asking = elsewhere && putOff !== household;
  const simulation = useSimulation(upgraded ? engine : null, household);
  // Results to show until the simulator has run: those of the last visit, or those the site has for a new household.
  const [early, setEarly] = useState(() => {
    const outcome = loadResults(household);
    return outcome && { household, outcome };
  });

  useEffect(() => {
    // Without the file, as in development, the page waits for the simulator.
    fetchWarmStart().then(({ catalog, runs }) => {
      setCatalog((known) => (known.examples.length > 0 ? known : catalog));
      setEarly((known) => known ?? runs.find((run) => same(run.household, household)) ?? null);
    }, () => {});
  }, []);
  useEffect(() => {
    if (simulation.completed && !elsewhere) saveResults(simulation.completed);
  }, [simulation.completed, elsewhere]);
  useEffect(() => {
    engine?.catalog().then(setCatalog, () => {}); // a failed start is shown by its status
  }, [engine]);
  useEffect(() => {
    if (!elsewhere) saveBefore(before);
  }, [before, elsewhere]);
  useEffect(() => {
    if (!elsewhere) setPutOff(null);
  }, [elsewhere]);
  const last = useRef(household);
  useEffect(() => {
    const left = last.current;
    last.current = household;
    const itsOwn = comparisons.current.get(household);
    if (left === household || itsOwn === undefined) return;
    comparisons.current.delete(household);
    comparisons.current.set(left, before);
    setBefore(itsOwn);
  }, [household]);
  useEffect(() => {
    if (!engine || !before || before.outcome) return;
    let wanted = true;
    const simulate = async () => {
      const household = await engine.upgrade(before.household);
      const outcome = await engine.runAside(household);
      if (wanted) setBefore(outcome.nominal ? { household, outcome } : null);
    };
    simulate().catch(() => {}); // it is still saved for the next visit
    return () => {
      wanted = false;
    };
  }, [engine, before]);
  useEffect(() => {
    // A simulator that could not start says nothing about the household.
    if (!engine || upgraded || !ready) return;
    let edited = false;
    // A number that is half typed is no start for the rest of it.
    const beforeTyping = () => draft.current?.household ?? household;
    const upgrade = async () => {
      let old: Household;
      let next: Household;
      do {
        old = beforeTyping();
        next = await engine.upgrade(old).catch(() => old); // the simulator then says what is wrong with it
        if (edited) return; // this runs again with the edit
      } while (old !== beforeTyping()); // the field was left meanwhile
      if (!same(next, old)) {
        // The steps before an upgrade are in the older format, which cannot be simulated.
        if (loaded.current === household) loaded.current = next;
        flushSync(() => history.reset(next));
        draft.current?.retype();
      }
      setUpgraded(true);
    };
    upgrade();
    return () => {
      edited = true;
    };
  }, [engine, household, upgraded, ready]);

  useAgentTools({
    engine,
    failure: status.state === "failed" ? status.message : null,
    household,
    simulation: upgraded ? simulation : null,
    rates: catalog.rates,
    draft,
    onReplace: (next, isAnother) => {
      setNotice((last) => ({
        message: "An AI agent in your browser changed this household.",
        undo: last?.undo ?? household, // what it was before the agent's first change
      }));
      history.set(next);
      if (isAnother) {
        comparisons.current.set(household, before);
        setYear(null);
        setBefore(null);
      }
    },
  });

  const open = (next: Household) => {
    opened.current = next;
    comparisons.current.set(household, before);
    history.set(next);
    setYear(null);
    setNotice(null);
    setBefore(null);
    setUpgraded(true);
  };
  const edit = (next: Household) => {
    history.type(next);
    setNotice(null);
  };
  const undoNotice = () => {
    if (!notice?.undo) return;
    edit(notice.undo);
    if (notice.fromElsewhere) setUpgraded(false);
  };
  const step = (go: () => void) => () => {
    go();
    setNotice(null);
  };
  const undoButtons = (
    <UndoButtons
      canUndo={history.canUndo}
      canRedo={history.canRedo}
      onUndo={step(history.undo)}
      onRedo={step(history.redo)}
    />
  );
  const mayReplace = () =>
    (opened.current === household && (before === null || before.household === household)) ||
    confirm(`Replace "${household.meta.name}"? Save it to a file first to keep it.`);
  /** Show what another tab saved, which `show` puts in the place of this page's. */
  const load = (show: (next: Household) => void): Household => {
    const [next, itsBefore] = [loadSaved() ?? newHousehold(new Date().getFullYear()), loadBefore()];
    loaded.current = next;
    show(next);
    setBefore(itsBefore);
    setUpgraded(false); // the other tab may run another version of the page
    return next;
  };
  const loadOther = () => {
    draft.current?.finish();
    comparisons.current.set(household, before);
    setPutOff(load(history.set)); // the question is answered
    setYear(null);
    setNotice({ message: "This is the household from the other tab.", undo: household });
  };
  /** Go on from what another tab saved without a question, if this page has changed nothing that would be lost. */
  const followOther = () => {
    const isEdited = household !== loaded.current || draft.current !== null || text !== null;
    const losesComparison = before !== null && !same(before.household, loadBefore()?.household);
    // Nothing is stored after the visitor has cleared the browser's data too: this page may have the last copy.
    if (isEdited || losesComparison || savedText() === null) return false;
    flushSync(() => load(history.replace));
    return true;
  };
  const keepThis = () => {
    const itsBefore = loadBefore();
    const other = keep();
    if (!other) return;
    comparisons.current.set(other, itsBefore);
    setNotice({ message: "This household is saved in place of the one from the other tab.", undo: other, fromElsewhere: true });
  };
  const say = (message: string, undo?: Household) => setNotice({ message, undo });
  const attemptTo = async (action: (engine: Engine) => Promise<void>) => {
    if (!engine) return;
    try {
      await action(engine);
    } catch (error) {
      say((error as Error).message);
    }
  };

  const startFrom = (choice: string) =>
    attemptTo(async (engine) => {
      if (!mayReplace()) return;
      open(choice === NEW ? newHousehold(new Date().getFullYear(), householdCountry(household)) : await engine.example(choice));
    });
  const openFile = (picked: File) =>
    attemptTo(async (engine) => {
      const { household: read, findings } = await engine.parse(await picked.text());
      if (read) {
        if (mayReplace()) open(read);
      } else say(`${picked.name}: ${findings.map(({ path, message }) => (path ? `${path}: ${message}` : message)).join("; ")}`);
    });
  const saveFile = () =>
    attemptTo(async (engine) => {
      const url = URL.createObjectURL(new Blob([await engine.toYaml(household)], { type: "application/yaml" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `${household.meta.name.toLowerCase().replace(/[^a-z0-9]+/g, "-") || "household"}.yaml`;
      link.click();
      URL.revokeObjectURL(url);
      opened.current = household;
    });
  const editText = () =>
    // JSON is YAML too, and shows a household that does not match the schema.
    attemptTo(async (engine) => setText(await engine.toYaml(household).catch(() => JSON.stringify(household, null, 2))));

  const shown = simulation.completed ?? early;
  const stale =
    shown !== null &&
    (simulation.completed
      ? shown.household !== household
      : simulation.outcome !== null || !same(shown.household, household));
  const findings = simulation.outcome?.findings ?? (stale ? [] : (shown?.outcome.findings ?? []));
  const summary = startYearMoney ? shown?.outcome.real : shown?.outcome.nominal;
  const shownYear = summary && year !== null && year >= summary.years[0] && year <= summary.years[1] ? year : null;
  const failures = summary?.conservation_failures ?? [];

  const past = startYearMoney ? before?.outcome?.real : before?.outcome?.nominal;
  const comparable = past && summary && canCompare(past, summary);
  const side = comparable && before?.outcome ? { summary: past, deaths: before.outcome.deaths } : null;
  const differences = side && summary && shown ? compare(side, { summary, deaths: shown.outcome.deaths }) : null;
  const unchanged = before !== null && same(before.household, household);
  const goBack = () => {
    if (!before) return;
    history.set(before.household);
    setNotice({ message: "The household is as it was before your changes.", undo: household });
  };

  return (
    <>
      <header className="top">
        <h1>
          <img src={`${import.meta.env.BASE_URL}logo.svg`} alt="" width="28" height="28" />
          life-model
        </h1>
        <select aria-label="Start from" value="" disabled={!ready} onChange={({ target }) => startFrom(target.value)}>
          <option value="" disabled>
            Start from…
          </option>
          <option value={NEW}>A new household</option>
          {catalog.examples.map(({ name, title }) => (
            <option key={name} value={name}>
              Example: {title}
            </option>
          ))}
        </select>
        <button type="button" disabled={!ready} onClick={() => file.current?.click()}>
          Open file
        </button>
        <button type="button" disabled={!ready} onClick={saveFile}>
          Save file
        </button>
        <button type="button" disabled={!ready} onClick={editText}>
          Edit as text
        </button>
        {undoButtons}
        <input
          ref={file}
          type="file"
          accept=".yaml,.yml,.json"
          hidden
          onChange={({ target }) => {
            const picked = target.files?.[0];
            target.value = ""; // so that the same file can be opened again
            if (picked) openFile(picked);
          }}
        />
        <a href="https://life-model.readthedocs.io/">Documentation</a>
        <ThemeButton />
      </header>

      <main>
        <HouseholdEditor household={household} catalog={catalog} onChange={edit} onNotice={say} onEditText={editText} draft={draft} />
        {(history.canUndo || history.canRedo || past) && (
          <div className="dock">
            {(history.canUndo || history.canRedo) && undoButtons}
            {past && summary && <ComparisonBar {...{ differences, unchanged }} />}
          </div>
        )}
        <div className="results">
          {status.state === "loading" && (
            <section className={shown ? "card status over" : "card status"} role="status">
              <span className="spinner" aria-hidden="true" />
              {shown ? (
                <p>
                  <strong>{status.message}…</strong> Edits show in the results once it has started.
                </p>
              ) : (
                <p>
                  <strong>{status.message}…</strong> The first visit downloads about 26 MB. You can edit the household
                  meanwhile.
                </p>
              )}
            </section>
          )}
          {status.state === "failed" && (
            <section className="card problem" role="alert">
              <h2>⚠ {status.wasReady ? "The simulator stopped working" : "The simulator could not start"}</h2>
              <p>{status.message}</p>
              {status.wasReady && <p>Your household is still here. Undo the last change if this happens again.</p>}
              <button type="button" onClick={retry}>
                Try again
              </button>
            </section>
          )}
          {simulation.error && status.state !== "failed" && (
            <section className="card problem" role="alert">
              <h2>⚠ The simulation stopped</h2>
              <p>{simulation.error}</p>
            </section>
          )}
          <Findings findings={findings} />
          {summary && shown && (
            <div className={stale ? "output stale" : "output"} aria-busy={stale}>
              <fieldset className="filters">
                <legend>Show money in</legend>
                <label>
                  <input type="radio" name="money" checked={startYearMoney} onChange={() => setStartYearMoney(true)} />
                  {summary.years[0]} dollars
                </label>
                <label>
                  <input type="radio" name="money" checked={!startYearMoney} onChange={() => setStartYearMoney(false)} />
                  Each year's own dollars
                </label>
                {!before && (
                  <button
                    type="button"
                    disabled={stale || !shown.outcome.nominal}
                    onClick={() => setBefore({ household, outcome: shown.outcome })}
                  >
                    Compare a change
                  </button>
                )}
              </fieldset>
              {failures.length > 0 && (
                <p className="card problem">
                  ⚠ Money did not add up in {failures.join(", ")}. This is a bug in the simulator.
                </p>
              )}
              <Results
                summary={summary}
                deaths={shown.outcome.deaths}
                selected={shownYear}
                onSelect={setYear}
                before={side}
                comparison={past && <Comparison {...{ differences, unchanged }} onGoBack={goBack} onStop={() => setBefore(null)} />}
              >
              {shownYear === null ? (
                <p className="note">Click a year on a chart to see what happened in it.</p>
              ) : (
                <YearDetail
                  engine={simulation.completed && engine}
                  outcome={shown.outcome}
                  year={shownYear}
                  years={summary.years}
                  comparing={side !== null}
                  onSelect={setYear}
                />
              )}
              </Results>
            </div>
          )}
        </div>
      </main>

      <Messages>
        {asking && (
          <Message problem takesFocus={putOff === null} typing={draft} onClose={() => setPutOff(household)}>
            <p>
              Another tab has changed your household, so this page no longer saves it. Load the household from the other tab,
              or keep the one on this page in its place?
            </p>
            <div className="buttons">
              <button type="button" onClick={loadOther}>
                Load the other one
              </button>
              <button type="button" onClick={keepThis}>
                Keep this one
              </button>
            </div>
          </Message>
        )}
        {notice && (
          <Message about={notice} problem={!notice.undo} onClose={() => setNotice(null)}>
            <p>{notice.message}</p>
            <div className="buttons">
              {notice.undo && (
                <button type="button" onClick={undoNotice}>
                  Undo
                </button>
              )}
              <button type="button" onClick={() => setNotice(null)}>
                Dismiss
              </button>
            </div>
          </Message>
        )}
      </Messages>

      <footer>
        {
          {
            saved: "Your household is saved in this browser and is never uploaded.",
            pending:
              "The number you are typing is saved once you leave its field, press Enter or stop for a second. Your household is never uploaded.",
            refused: "This browser is not saving your household: save it to a file to keep it. It is never uploaded.",
            elsewhere: "This page is not saving your household, since another tab has changed it. It is never uploaded.",
          }[saved]
        }{" "}
        {elsewhere && !asking && (
          <>
            <button type="button" className="link" onClick={() => setPutOff(null)}>
              Choose which to go on with
            </button>
            .{" "}
          </>
        )}
        {supportsAgents() && "If you have an AI agent in your browser use this page, what it reads goes to that agent's provider. "}
        life-model is beta software, and its results are not financial advice.
      </footer>

      {text !== null && engine && (
        <TextEditor
          engine={engine}
          text={text}
          onApply={(next) => {
            edit(next);
            setText(null);
          }}
          onClose={() => setText(null)}
        />
      )}
    </>
  );
}
