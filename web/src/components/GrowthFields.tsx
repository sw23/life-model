import type { Catalog } from "../engine/types";
import { canEditRates, hasOwnRates, ownRate, RATES, type Rate, ratesVary, setRate } from "../household/edit";
import type { Household } from "../household/types";
import { NumberField } from "./fields";

const LABELS = Object.entries(RATES) as [Rate, string][];

interface Props {
  household: Household;
  catalog: Catalog;
  onChange(household: Household): void;
  onEditText(): void;
}

/** How fast investments, prices, pay and home values grow. */
export function GrowthFields({ household, catalog, onChange, onEditText }: Props) {
  const editText = (
    <button type="button" className="link" onClick={onEditText}>
      Edit as text
    </button>
  );
  if (!canEditRates(household))
    return <p className="note">Growth rates come from a scenario, or are set year by year. {editText}</p>;
  const rates = LABELS.map(([rate, label]) => ({
    rate,
    label,
    own: ownRate(household, rate),
    value: ownRate(household, rate) ?? catalog.rates[rate],
  }));
  const shown = rates.filter(({ rate, value }) => rate in FIRST && value !== undefined);
  const changed = rates.some(({ own }) => own !== undefined);
  const reset = () => onChange(rates.reduce((next, { rate }) => setRate(next, rate, undefined), household));
  return (
    <details className="entry">
      <summary>
        Yearly growth <small>{shown.map(({ rate, value }) => `${FIRST[rate]} ${value}%`).join(", ")}</small>
      </summary>
      <div className="entry-fields">
        <div className="row">
          {rates.map(({ rate, label, value }) => (
            <NumberField
              key={rate}
              label={label}
              suffix="%"
              max={20}
              value={value}
              onChange={(percent) => onChange(setRate(household, rate, percent))}
            />
          ))}
        </div>
        <p className="note">
          Small changes here make a large difference over decades.
          {ratesVary(household) && " In this household they are averages: each year is different."}
          {hasOwnRates(household.people) && <> Some items have rates of their own, which stay as they are. {editText}</>}
        </p>
        {changed && (
          <button type="button" className="link" onClick={reset}>
            Use the usual rates
          </button>
        )}
      </div>
    </details>
  );
}

/** The rates named in the heading. */
const FIRST: Partial<Record<Rate, string>> = { equity_return: "investments", inflation: "prices", wage_growth: "pay" };
