import { useState } from "react";
import { merge, owedOn } from "../household/edit";
import type { HomeExpenses, Housing, LifeEvent, Mortgage } from "../household/types";
import { NumberField, TextField } from "./fields";

interface Props {
  item: Housing;
  /** What its shared costs are called where it is. */
  fees?: string;
  onChange(change: Partial<Housing>): void;
}

interface OwnedHomeProps extends Props {
  onEditText(): void;
}

/** The rental's rent when it starts: now, or in the money that `when` names. */
export function RentalFields({ item, when, onChange }: Props & { when?: string }) {
  return (
    <div className="row">
      <TextField label="Rental name" value={item.name ?? ""} onChange={(name) => onChange({ name })} />
      <NumberField
        label={when ? `Monthly rent ${when}` : "Monthly rent"}
        money
        value={item.rent_monthly}
        onChange={(rent_monthly) => onChange({ rent_monthly })}
      />
    </div>
  );
}

/** A home someone has when the simulation starts. */
export function OwnedHomeFields({ item, fees, onChange, onEditText }: OwnedHomeProps) {
  const { mortgage } = item;
  const owed = mortgage && owedOn(mortgage);
  const setMortgage = (change: Partial<Mortgage>) => mortgage && onChange({ mortgage: merge(mortgage, change) });
  return (
    <>
      <TextField label="Home name" value={item.name ?? ""} onChange={(name) => onChange({ name })} />
      <div className="row">
        <NumberField
          label="Price paid"
          money
          value={item.purchase_price}
          onChange={(purchase_price) => onChange({ purchase_price })}
        />
        <NumberField
          label="Worth today"
          money
          value={item.current_value}
          placeholder="Price paid"
          onChange={(current_value) => onChange({ current_value })}
          onClear={() => onChange({ current_value: undefined })}
        />
      </div>
      <label className="check">
        <input
          type="checkbox"
          checked={mortgage !== undefined}
          onChange={({ target }) =>
            onChange({
              mortgage: target.checked
                ? { balance: Math.round((item.purchase_price ?? 0) * 0.6), rate_pct: 6, remaining_months: 300 }
                : undefined,
            })
          }
        />
        Has a mortgage
      </label>
      {mortgage && owed === undefined && (
        <p className="note">
          This mortgage has its own terms.{" "}
          <button type="button" className="link" onClick={onEditText}>
            Edit as text
          </button>
        </p>
      )}
      {mortgage && owed !== undefined && (
        <>
          <div className="row">
            <NumberField
              label="Still owed"
              money
              value={owed}
              onChange={(balance) => setMortgage({ balance })}
            />
            <NumberField
              label="Interest rate"
              suffix="%"
              value={mortgage.rate_pct}
              onChange={(rate_pct) => setMortgage({ rate_pct })}
            />
          </div>
          {mortgage.remaining_months !== undefined && (
            <NumberField
              label="Years left"
              value={Math.round((mortgage.remaining_months / 12) * 100) / 100}
              min={1 / 12}
              onChange={(years) => setMortgage({ remaining_months: Math.max(1, Math.round(years * 12)) })}
            />
          )}
        </>
      )}
      <ExpenseFields {...{ item, fees, onChange }} />
    </>
  );
}

interface PurchaseProps {
  event: LifeEvent;
  /** The home the event buys. */
  home: Housing;
  /** What its shared costs are called where it is. */
  fees?: string;
  /** Whose money the amounts are in, such as "in 2031 money". */
  when: string;
  onChange(change: Partial<LifeEvent>): void;
}

/** The purchase of a home. The loan is whatever the down payment does not cover. */
export function PurchaseFields({ event, home, fees, when, onChange: onChangeEvent }: PurchaseProps) {
  const { mortgage, purchase_price: price = 0 } = home;
  const { down_payment: down = 0 } = event;
  const onChange = (change: Partial<Housing>) => onChangeEvent({ home: merge(home, change) });
  /** The terms of the loan that a price and a down payment have left no need for, in case another price needs one. */
  const [unused, setUnused] = useState<{ price: number; down: number; terms: Mortgage } | null>(null);
  const kept = unused?.price === price && unused.down === down ? unused.terms : { rate_pct: 6, term_years: 30 };
  const finance = (purchase_price: number, down_payment: number) => {
    const loan = Math.max(0, purchase_price - down_payment);
    const terms = mortgage ?? kept;
    if (loan === 0) setUnused({ price: purchase_price, down: down_payment, terms });
    const financed = { purchase_price, mortgage: loan > 0 ? { ...terms, original_amount: loan } : undefined };
    onChangeEvent({ down_payment, home: merge(home, financed) });
  };
  return (
    <>
      <TextField label="Home" value={home.name ?? ""} onChange={(name) => onChange({ name })} />
      <div className="row">
        <NumberField label={`Price ${when}`} money value={price} onChange={(value) => finance(value, down)} />
        <NumberField label={`Down payment ${when}`} money value={down} onChange={(value) => finance(price, value)} />
      </div>
      {mortgage && (
        <div className="row">
          <NumberField
            label="Mortgage rate"
            suffix="%"
            value={mortgage.rate_pct}
            onChange={(rate_pct) => onChange({ mortgage: { ...mortgage, rate_pct } })}
          />
          {mortgage.term_years !== undefined && (
            <NumberField
              label="Mortgage years"
              whole
              min={1}
              value={mortgage.term_years}
              onChange={(term_years) => onChange({ mortgage: { ...mortgage, term_years } })}
            />
          )}
        </div>
      )}
      <ExpenseFields item={home} {...{ fees, onChange }} />
    </>
  );
}

/** Tax and insurance are percentages of the home's value unless the household gives yearly bills. */
function ExpenseFields({ item, fees = "Shared costs", onChange }: Props) {
  const expenses = item.expenses ?? {};
  const set = (change: Partial<HomeExpenses>) => onChange({ expenses: merge(expenses, change) });
  return (
    <>
      <div className="row">
        {expenses.property_tax_annual !== undefined ? (
          <NumberField
            label="Property tax a year"
            money
            value={expenses.property_tax_annual}
            onChange={(property_tax_annual) => set({ property_tax_annual })}
          />
        ) : (
          <NumberField
            label="Property tax"
            suffix="% of value"
            value={expenses.property_tax_pct ?? 0}
            onChange={(property_tax_pct) => set({ property_tax_pct })}
          />
        )}
        {expenses.insurance_annual !== undefined ? (
          <NumberField
            label="Insurance a year"
            money
            value={expenses.insurance_annual}
            onChange={(insurance_annual) => set({ insurance_annual })}
          />
        ) : (
          <NumberField
            label="Insurance"
            suffix="% of value"
            value={expenses.insurance_pct ?? 0}
            onChange={(insurance_pct) => set({ insurance_pct })}
          />
        )}
      </div>
      <div className="row">
        <NumberField
          label="Maintenance a year"
          money
          value={expenses.maintenance_annual ?? 0}
          onChange={(maintenance_annual) => set({ maintenance_annual })}
        />
        <NumberField
          label={`${fees} a month`}
          money
          value={expenses.hoa_monthly ?? 0}
          onChange={(hoa_monthly) => set({ hoa_monthly })}
        />
      </div>
    </>
  );
}
