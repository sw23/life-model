import type { Finding } from "../engine/types";
import { textOf } from "./findingText";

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
      {findings.map((finding) => {
        const { message, advice, path } = textOf(finding);
        return (
          <li key={`${finding.path} ${finding.code} ${finding.message}`}>
            {message}
            {advice && <> {advice}</>}
            {path && (
              <small>
                With “Edit as text”, it is at <code>{path}</code>
              </small>
            )}
          </li>
        );
      })}
    </ul>
  );
}
