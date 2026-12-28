import { type ReactNode, useId, useState } from "react";

const format = (value: number | undefined) =>
  value === undefined ? "" : value.toLocaleString("en-US", { maximumFractionDigits: 2 });

function read(text: string): number | null {
  const cleaned = text.replace(/[,$%\s]/g, "");
  return cleaned !== "" && Number.isFinite(Number(cleaned)) ? Number(cleaned) : null;
}

interface NumberFieldProps {
  label: string;
  value: number | undefined;
  onChange(value: number): void;
  prefix?: string;
  suffix?: string;
  whole?: boolean;
  min?: number;
  max?: number;
  /** Shown while there is no value. */
  placeholder?: string;
  /** Makes the field optional: called when it is emptied. */
  onClear?(): void;
}

/** A number typed as text, so it can show separators. Text that is not a number is marked and not passed on. */
export function NumberField({ label, value, onChange, prefix, suffix, whole, min = 0, max = Infinity, placeholder, onClear }: NumberFieldProps) {
  const [draft, setDraft] = useState<string | null>(null);
  const id = useId();
  const accepts = (number: number | null) =>
    number !== null && number >= min && number <= max && (!whole || Number.isInteger(number));
  const emptied = (text: string) => onClear !== undefined && text.trim() === "";
  const invalid = draft !== null && !emptied(draft) && !accepts(read(draft));
  return (
    <Labeled label={label} id={id}>
      <span className="affixed">
        {prefix && <span aria-hidden="true">{prefix}</span>}
        <input
          id={id}
          inputMode={whole ? "numeric" : "decimal"}
          autoComplete="off"
          placeholder={placeholder}
          value={draft ?? (whole ? String(value ?? "") : format(value))}
          aria-invalid={invalid}
          title={invalid ? "Enter a number" : undefined}
          onChange={({ target }) => {
            setDraft(target.value);
            if (emptied(target.value)) return onClear?.();
            const number = read(target.value);
            if (number !== null && accepts(number) && number !== value) onChange(number);
          }}
          onBlur={() => setDraft(null)}
        />
        {suffix && <span aria-hidden="true">{suffix}</span>}
      </span>
    </Labeled>
  );
}

export function TextField({ label, value, onChange }: { label: string; value: string; onChange(value: string): void }) {
  const id = useId();
  return (
    <Labeled label={label} id={id}>
      <input id={id} autoComplete="off" value={value} onChange={({ target }) => onChange(target.value)} />
    </Labeled>
  );
}

export function SelectField(props: {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange(value: string): void;
}) {
  const id = useId();
  return (
    <Labeled label={props.label} id={id}>
      <select id={id} value={props.value} onChange={({ target }) => props.onChange(target.value)}>
        {props.options.map(({ value, label }) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
    </Labeled>
  );
}

/** A year. The limits keep a half-typed one from being used. */
export function YearField(props: Pick<NumberFieldProps, "label" | "value" | "onChange" | "placeholder" | "onClear">) {
  return <NumberField {...props} whole min={1900} max={2200} />;
}

function Labeled({ label, id, children }: { label: string; id: string; children: ReactNode }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children}
    </div>
  );
}
