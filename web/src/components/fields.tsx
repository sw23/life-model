import { createContext, type ReactNode, type RefObject, useContext, useId, useLayoutEffect, useRef, useState } from "react";
import { hasLeftWindow } from "../focus";
import type { Household } from "../household/types";
import { readNumber, showNumber } from "../numbers";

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
  return (value) => symbol + Math.round(value).toLocaleString("en-US", { signDisplay: "negative" });
}

/** The household that the fields are about, for a field to go back to what it was when its typing began. */
export interface Editing {
  household: Household;
  /** The household that the last edit made: `household`, unless something other than a field has changed it since. */
  edited: RefObject<Household>;
  /** Go back to a household, just as it was. */
  restore(household: Household): void;
  draft: DraftRef;
}

/** The number that is being typed in a field, until the field is left. */
export interface Draft {
  /** The household before the first text of it. */
  household: Household;
  /** Type it again, as an edit of the household that is now on the page. */
  retype(): void;
  /** Take it as it stands, as when the field is left. */
  finish(): void;
}
export type DraftRef = RefObject<Draft | null>;

export const EditingContext = createContext<Editing | null>(null);

/** The oldest the simulator takes. */
export const MAX_AGE = 119;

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

/** What a field takes, for the message about a text it does not. */
function describeProblem(text: string, { money, whole, min = 0, max = Infinity }: NumberFieldProps): string {
  if (money && text.includes(",")) return "Use commas only between thousands, as in 10,000, or leave them out.";
  if (money && readNumber(text) !== null && readNumber(text, true) === null)
    return "Use a point only before cents, as in 10.50, and commas between thousands, as in 10,000.";
  if (!whole && text.includes(",")) return "Use a point for decimals, as in 6.5.";
  const number = whole ? "a whole number" : "a number";
  if (max !== Infinity) return min > 0 && min < 1 ? `Enter ${number} above 0, up to ${max}.` : `Enter ${number} from ${min} to ${max}.`;
  return min >= 0 && min < 1 ? `Enter ${number}, ${min === 0 ? "0 or more" : "more than 0"}.` : `Enter ${number}, ${min} or more.`;
}

const isEmptied = (text: string, { onClear }: NumberFieldProps) => onClear !== undefined && text.trim() === "";

/** The number in `text`, if the field takes it. */
function numberFor(text: string, { money, whole, min = 0, max = Infinity }: NumberFieldProps): number | null {
  const number = readNumber(text, money);
  return number !== null && number >= min && number <= max && (!whole || Number.isInteger(number)) ? number : null;
}

/**
 * A number typed as text, so it can show separators. Text that is not a number the field takes is not passed on; it
 * stays when the field is left, with what is wrong with it and the number still in use.
 *
 * Every text is an edit of the household as it was before the first one, because an edit can depend on what it changes: to
 * type an age of 46 is to go from 45 to 46, not to 4 and then to 46. While the text is no number, the household is that
 * earlier one.
 */
export function NumberField(props: NumberFieldProps) {
  const { label, value, money, suffix, whole, placeholder } = props;
  const [draft, setDraft] = useState<string | null>(null);
  const [refused, setRefused] = useState<{ text: string; value: number | undefined } | null>(null);
  /** The field and the household before the first text typed since the field was entered. */
  const start = useRef<{ field: NumberFieldProps; household: Household | undefined } | null>(null);
  const editing = useContext(EditingContext);
  const drafts = editing?.draft;
  const own = useRef<Draft | null>(null);
  const symbol = useContext(CurrencySymbol);
  const id = useId();
  const isInvalid = (text: string) => !isEmptied(text, props) && numberFor(text, props) === null;
  const shown = showNumber(value, money);
  // A change from elsewhere, such as opening another household, takes the refused text away.
  const left = draft === null && refused !== null && refused.value === value ? refused.text : null;

  const type = (text: string) => {
    setDraft(text);
    setRefused(null);
    const changedElsewhere = editing?.household !== editing?.edited.current;
    if (start.current === null || changedElsewhere) start.current = { field: props, household: editing?.household };
    const { field, household } = start.current;
    if (isEmptied(text, field)) return field.onClear?.();
    const number = numberFor(text, field);
    if (number !== null && number !== field.value) field.onChange(number);
    else if (household && household !== editing?.household) editing?.restore(household);
  };
  const finish = () => {
    if (draft !== null && isInvalid(draft)) setRefused({ text: draft, value });
    setDraft(null);
    start.current = null;
  };
  useLayoutEffect(() => {
    if (!drafts) return;
    const household = start.current?.household;
    const last = own.current;
    own.current = draft !== null && household ? { household, retype: () => type(draft), finish } : null;
    // Another field may have its own by now.
    if (own.current !== null || drafts.current === last) drafts.current = own.current;
  });
  useLayoutEffect(
    () => () => {
      if (drafts && drafts.current === own.current) drafts.current = null;
    },
    [drafts],
  );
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
          onChange={({ target }) => type(target.value)}
          onBlur={({ target }) => {
            if (!hasLeftWindow(target)) finish();
          }}
        />
        {suffix && <span aria-hidden="true">{suffix}</span>}
      </span>
      {left !== null && (
        <small id={`${id}-problem`} className="refused" role="alert">
          {describeProblem(left, props)}
          {value !== undefined && ` Still using ${shown}.`}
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
