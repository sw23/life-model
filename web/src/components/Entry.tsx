import type { ReactNode } from "react";

/** Something with more fields than fit in a row: a heading that opens to them. */
export function Entry(props: { title: string; detail: string; onRemove(): void; children: ReactNode }) {
  return (
    <details className="entry">
      <summary>
        {props.title} <small>{props.detail}</small>
      </summary>
      <div className="entry-fields">
        {props.children}
        <button type="button" className="link" aria-label={`Remove ${props.title}`} onClick={props.onRemove}>
          Remove
        </button>
      </div>
    </details>
  );
}

/** A menu that adds what is picked and goes back to its label. */
export function AddMenu<T extends string>(props: { label: string; choices: Partial<Record<T, string>>; onAdd(choice: T): void }) {
  return (
    <select className="link" aria-label={props.label} value="" onChange={({ target }) => props.onAdd(target.value as T)}>
      <option value="" disabled>
        + {props.label}
      </option>
      {(Object.entries(props.choices) as [T, string][]).map(([choice, label]) => (
        <option key={choice} value={choice}>
          {label}
        </option>
      ))}
    </select>
  );
}
