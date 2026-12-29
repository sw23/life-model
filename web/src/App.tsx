import { useEffect, useRef, useState } from "react";
import { Findings } from "./components/Findings";
import { HouseholdEditor } from "./components/HouseholdEditor";
import { Results } from "./components/Results";
import { TextEditor } from "./components/TextEditor";
import { YearDetail } from "./components/YearDetail";
import { type EngineStatus, startBrowserEngine } from "./engine/browser";
import type { Catalog, Engine } from "./engine/types";
import { newHousehold } from "./household/edit";
import { loadSaved, save } from "./household/storage";
import { supportsAgents, useAgentTools } from "./useAgentTools";
import type { Household } from "./household/types";
import { useSimulation } from "./useSimulation";

const NEW = "new";

interface Notice {
  message: string;
  /** The household to go back to. */
  undo?: Household;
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
  const [catalog, setCatalog] = useState<Catalog>({ examples: [], states: [], flatStateRate: 0, rates: {} });
  const [household, setHousehold] = useState<Household>(() => loadSaved() ?? newHousehold(new Date().getFullYear()));
  // The household as it was opened: while it is unchanged, opening another one loses nothing.
  const opened = useRef<Household | null>(loadSaved() ? null : household);
  // Whether the household is known to be in the format that this version of the simulator reads.
  const [upgraded, setUpgraded] = useState(opened.current !== null);
  const [saved, setSaved] = useState(true);
  const [year, setYear] = useState<number | null>(null);
  const [startYearMoney, setStartYearMoney] = useState(true);
  const [text, setText] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const simulation = useSimulation(upgraded ? engine : null, household);

  useEffect(() => {
    engine?.catalog().then(setCatalog, () => {}); // a failed start is shown by its status
  }, [engine]);
  useEffect(() => setSaved(save(household)), [household]);
  useEffect(() => {
    if (!engine || upgraded) return;
    let edited = false;
    const finish = (next: Household) => {
      if (edited) return; // this runs again with the edit
      setHousehold(next);
      setUpgraded(true);
    };
    engine.upgrade(household).then(finish, () => finish(household)); // the simulator then says what is wrong with it
    return () => {
      edited = true;
    };
  }, [engine, household, upgraded]);

  useAgentTools({
    engine,
    failure: status.state === "failed" ? status.message : null,
    household,
    simulation: upgraded ? simulation : null,
    onReplace: (next) => {
      setNotice((last) => ({
        message: "An AI agent in your browser changed this household.",
        undo: last?.undo ?? household, // what it was before the agent's first change
      }));
      setHousehold(next);
    },
  });

  const ready = status.state === "ready";
  const open = (next: Household) => {
    opened.current = next;
    setHousehold(next);
    setYear(null);
    setNotice(null);
    setUpgraded(true);
  };
  const edit = (next: Household) => {
    setHousehold(next);
    setNotice(null);
  };
  const mayReplace = () =>
    opened.current === household || confirm(`Replace "${household.meta.name}"? Save it to a file first to keep it.`);
  const say = (message: string) => setNotice({ message });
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
      open(choice === NEW ? newHousehold(new Date().getFullYear()) : await engine.example(choice));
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

  const summary = startYearMoney ? simulation.results?.real : simulation.results?.nominal;
  const shownYear = summary && year !== null && year >= summary.years[0] && year <= summary.years[1] ? year : null;
  const failures = summary?.conservation_failures ?? [];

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
      </header>

      <main>
        <HouseholdEditor household={household} catalog={catalog} onChange={edit} onNotice={say} onEditText={editText} />
        <div className="results">
          {status.state === "loading" && (
            <section className="card status" role="status">
              <span className="spinner" aria-hidden="true" />
              <p>
                <strong>{status.message}…</strong> The first visit downloads about 16 MB. You can edit the household
                meanwhile.
              </p>
            </section>
          )}
          {status.state === "failed" && (
            <section className="card problem" role="alert">
              <h2>⚠ The simulator could not start</h2>
              <p>{status.message}</p>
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
          {simulation.outcome && <Findings findings={simulation.outcome.findings} />}
          {summary && simulation.results && engine && (
            <div className={simulation.stale ? "output stale" : "output"} aria-busy={simulation.stale}>
              <fieldset className="filters">
                <legend>Show money in</legend>
                <label>
                  <input type="radio" checked={startYearMoney} onChange={() => setStartYearMoney(true)} />
                  {summary.years[0]} dollars
                </label>
                <label>
                  <input type="radio" checked={!startYearMoney} onChange={() => setStartYearMoney(false)} />
                  Each year's own dollars
                </label>
              </fieldset>
              {failures.length > 0 && (
                <p className="card problem">
                  ⚠ Money did not add up in {failures.join(", ")}. This is a bug in the simulator.
                </p>
              )}
              <Results summary={summary} deaths={simulation.results.deaths} selected={shownYear} onSelect={setYear}>
              {shownYear === null ? (
                <p className="note">Click a year on a chart to see what happened in it.</p>
              ) : (
                <YearDetail
                  engine={engine}
                  outcome={simulation.results}
                  year={shownYear}
                  years={summary.years}
                  onSelect={setYear}
                />
              )}
              </Results>
            </div>
          )}
        </div>
      </main>

      {notice && (
        <section className={`card notice${notice.undo ? "" : " problem"}`} role="alert">
          <p>{notice.message}</p>
          <div className="buttons">
            {notice.undo && (
              <button type="button" onClick={() => notice.undo && edit(notice.undo)}>
                Undo
              </button>
            )}
            <button type="button" onClick={() => setNotice(null)}>
              Dismiss
            </button>
          </div>
        </section>
      )}

      <footer>
        {saved
          ? "Your household is saved in this browser and is never uploaded."
          : "This browser is not saving your household: save it to a file to keep it. It is never uploaded."}{" "}
        {supportsAgents() && "If you have an AI agent in your browser use this page, what it reads goes to that agent's provider. "}
        life-model is beta software, and its results are not financial advice.
      </footer>

      {text !== null && engine && (
        <TextEditor
          engine={engine}
          text={text}
          onApply={(next) => {
            setHousehold(next);
            setText(null);
          }}
          onClose={() => setText(null)}
        />
      )}
    </>
  );
}
