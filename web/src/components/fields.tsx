import { createContext, type ReactNode, useContext, useId, useState } from "react";

/**
 * Keeps browsers and password managers from offering to fill a field: the household's names and numbers are not the
 * visitor's sign-in or address. Password managers ignore `autoComplete`, and each has an attribute of its own.
 *
 * LastPass still shows its icon in a field whose label reads like the visitor's own details, such as "Name" or
 * "Birth year", so labels say whose name it is.
 */
export const noAutofill = {
  autoComplete: "off",
  "data-lpignore": "true", // LastPass
  "data-1p-ignore": "true", // 1Password
  "data-bwignore": "true", // Bitwarden
  "data-form-type": "other", // Dashlane
};

/** Goes before the amounts of whoever's fields these are. */
export const CurrencySymbol = createContext("$");

/** How the form shows an amount outside a field, to the whole unit. */
export function useMoney(): (value: number) => string {
  const symbol = useContext(CurrencySymbol);
  return (value) => symbol + Math.round(value).toLocaleString("en-US");
}

const format = (value: number | undefined) =>
  value === undefined ? "" : value.toLocaleString("en-US", { maximumFractionDigits: 2 });

function read(text: string): number | null {
  const cleaned = text.replace(/[,%\s\p{Sc}]/gu, "");
  return cleaned !== "" && Number.isFinite(Number(cleaned)) ? Number(cleaned) : null;
}

interface NumberFieldProps {
  label: string;
  value: number | undefined;
  onChange(value: number): void;
  /** Whether it is an amount of money, shown with the currency's symbol. */
  money?: boolean;
  suffix?: string;
  whole?: boolean;
  min?: number;
  max?: number;
  /** Shown while there is no value. */
  placeholder?: string;
  /** Makes the field optional: called when it is emptied. */
  onClear?(): void;
}

/** What a field takes, for the message about a number it does not. */
function describeRange({ whole, min = 0, max = Infinity }: Pick<NumberFieldProps, "whole" | "min" | "max">): string {
  const number = whole ? "a whole number" : "a number";
  if (max !== Infinity) return `Enter ${number} from ${min} to ${max}`;
  return min >= 0 && min < 1 ? `Enter ${number}, ${min === 0 ? "0 or more" : "more than 0"}` : `Enter ${number}, ${min} or more`;
}

/**
 * A number typed as text, so it can show separators. Text that is not a number the field takes is not passed on; it
 * stays when the field is left, with what is wrong with it and the number still in use.
 */
export function NumberField(props: NumberFieldProps) {
  const { label, value, onChange, money, suffix, whole, min = 0, max = Infinity, placeholder, onClear } = props;
  const [draft, setDraft] = useState<string | null>(null);
  const [refused, setRefused] = useState<{ text: string; value: number | undefined } | null>(null);
  const symbol = useContext(CurrencySymbol);
  const id = useId();
  const accepts = (number: number | null) =>
    number !== null && number >= min && number <= max && (!whole || Number.isInteger(number));
  const isInvalid = (text: string) => !(onClear !== undefined && text.trim() === "") && !accepts(read(text));
  const shown = whole ? String(value ?? "") : format(value);
  // A change from elsewhere, such as opening another household, takes the refused text away.
  const left = draft === null && refused !== null && refused.value === value ? refused.text : null;
  return (
    <Labeled label={label} id={id}>
      <span className="affixed">
        {money && <span aria-hidden="true">{symbol}</span>}
        <input
          id={id}
          inputMode={whole ? "numeric" : "decimal"}
          {...noAutofill}
          placeholder={placeholder}
          value={draft ?? left ?? shown}
          aria-invalid={left !== null || (draft !== null && isInvalid(draft))}
          aria-describedby={left !== null ? `${id}-problem` : undefined}
          onChange={({ target }) => {
            setDraft(target.value);
            setRefused(null);
            if (onClear !== undefined && target.value.trim() === "") return onClear();
            const number = read(target.value);
            if (number !== null && accepts(number) && number !== value) onChange(number);
          }}
          onBlur={() => {
            if (draft !== null && isInvalid(draft)) setRefused({ text: draft, value });
            setDraft(null);
          }}
        />
        {suffix && <span aria-hidden="true">{suffix}</span>}
      </span>
      {left !== null && (
        <small id={`${id}-problem`} className="refused" role="alert">
          {describeRange(props)}.{value !== undefined && ` Still using ${shown}.`}
        </small>
      )}
    </Labeled>
  );
}

interface TextFieldProps {
  label: string;
  value: string;
  onChange(value: string): void;
  /** Keeps the last text when the field is left empty. */
  required?: boolean;
}

export function TextField({ label, value, onChange, required }: TextFieldProps) {
  const [emptied, setEmptied] = useState(false);
  const id = useId();
  return (
    <Labeled label={label} id={id}>
      <input
        id={id}
        {...noAutofill}
        value={emptied ? "" : value}
        onChange={({ target }) => {
          const missing = required === true && target.value.trim() === "";
          setEmptied(missing);
          if (!missing) onChange(target.value);
        }}
        onBlur={() => setEmptied(false)}
      />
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
      <select id={id} {...noAutofill} value={props.value} onChange={({ target }) => props.onChange(target.value)}>
        {props.options.map(({ value, label }) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
    </Labeled>
  );
}

type YearFieldProps = Pick<NumberFieldProps, "label" | "value" | "onChange" | "min" | "placeholder" | "onClear">;

/** A year. The limits keep a half-typed one from being used. */
export function YearField({ min = 1900, ...props }: YearFieldProps) {
  return <NumberField {...props} whole min={min} max={2200} />;
}

function Labeled({ label, id, children }: { label: string; id: string; children: ReactNode }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children}
    </div>
  );
}
