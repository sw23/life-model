import type { Difference } from "../comparison";

interface Props {
  /** Null when the two sides cannot be compared. */
  differences: Difference[] | null;
  /** Whether the household is still the one from before. */
  unchanged: boolean;
  onGoBack(): void;
  onStop(): void;
}

/** What a change to the household comes to, beside what it was before. */
export function Comparison({ differences, unchanged, onGoBack, onStop }: Props) {
  return (
    <section id="comparison" className="card comparison" aria-label="Comparison">
      <header>
        <h2>Before and now</h2>
        {!unchanged && (
          <button type="button" onClick={onGoBack}>
            Go back to before
          </button>
        )}
        <button type="button" onClick={onStop}>
          Stop comparing
        </button>
      </header>
      {unchanged && <p className="note">Change anything in the form to see what difference it makes.</p>}
      {differences === null ? (
        <p className="note">
          The household now starts in another year or uses another currency, so its amounts cannot be compared with those
          from before.
        </p>
      ) : (
        // The roles keep it a table for screen readers where the styles lay it out as a grid.
        <table role="table">
          <thead role="rowgroup">
            <tr role="row">
              <td role="cell" />
              {["Before", "Now", "Difference"].map((heading) => (
                <th role="columnheader" scope="col" key={heading}>
                  {heading}
                </th>
              ))}
            </tr>
          </thead>
          <tbody role="rowgroup">
            {differences.map(({ label, before, now, difference }) => (
              <tr role="row" key={label}>
                <th role="rowheader" scope="row">
                  {label}
                </th>
                <td role="cell">{before}</td>
                <td role="cell">{now}</td>
                <td role="cell">
                  <strong>{difference}</strong>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

/** The first difference, in view while a phone shows the form instead of the results. */
export function ComparisonBar({ differences, unchanged }: Pick<Props, "differences" | "unchanged">) {
  const [first] = differences ?? [];
  return (
    <button
      type="button"
      className="comparison-bar"
      onClick={() => document.getElementById("comparison")?.scrollIntoView({ behavior: "smooth" })}
    >
      {unchanged || !first ? (
        <span>Comparing: change anything in the form</span>
      ) : (
        <span>
          {first.label}: <strong>{first.difference}</strong>
        </span>
      )}
      <span aria-hidden="true">Compare ↓</span>
    </button>
  );
}
