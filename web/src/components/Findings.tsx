import type { Finding } from "../engine/types";

/** Errors in the open; warnings folded, since most are assumptions rather than mistakes. */
export function Findings({ findings }: { findings: Finding[] }) {
  const errors = findings.filter(({ level }) => level === "error");
  const warnings = findings.filter(({ level }) => level === "warning");
  return (
    <>
      {errors.length > 0 && (
        <section className="card problem" role="alert">
          <h2>⚠ Fix this to simulate the household</h2>
          <List findings={errors} />
        </section>
      )}
      {warnings.length > 0 && (
        <details className="card">
          <summary>
            {warnings.length} {warnings.length === 1 ? "assumption" : "assumptions"} to check
          </summary>
          <List findings={warnings} />
        </details>
      )}
    </>
  );
}

function List({ findings }: { findings: Finding[] }) {
  return (
    <ul className="findings">
      {findings.map(({ path, code, message, fix }) => (
        <li key={`${path} ${code} ${message}`}>
          {message}
          {fix && <> {fix}</>}
          {path && <code>{path}</code>}
        </li>
      ))}
    </ul>
  );
}
