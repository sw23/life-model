import {
  hasEmployer,
  insuranceStart,
  medicalCosts,
  needsInsurance,
  ownInsurance,
  payrollPremium,
  setMarketplace,
  setMedicalCosts,
  setMedicare,
  setOwnInsurance,
  setPayrollPremium,
} from "../household/edit";
import type { Household } from "../household/types";
import { NumberField, SelectField } from "./fields";

interface Props {
  household: Household;
  index: number;
  onChange(household: Household): void;
  onEditText(): void;
}

/** What a person pays for care and health insurance: from an employer, their own until Medicare, and Medicare. */
export function HealthFields({ household, index, onChange, onEditText }: Props) {
  const person = household.people[index];
  const costs = medicalCosts(person);
  const own = ownInsurance(person);
  const from = insuranceStart(person);
  return (
    <>
      <h3>Health</h3>
      <div className="row">
        <SelectField
          label="Medical bills"
          value={costs === undefined ? "" : typeof costs === "number" ? "amount" : "typical"}
          options={[
            { value: "typical", label: "Typical for age" },
            { value: "amount", label: "An amount" },
            { value: "", label: "Not included" },
          ]}
          onChange={(choice) =>
            onChange(
              setMedicalCosts(household, index, choice === "" ? undefined : choice === "amount" ? 2000 : "typical"),
            )
          }
        />
        {typeof costs === "number" && (
          <NumberField
            label="Amount a year"
            prefix="$"
            value={costs}
            onChange={(amount) => onChange(setMedicalCosts(household, index, amount))}
          />
        )}
      </div>
      {hasEmployer(person) && (
        <NumberField
          label="Insurance taken out of their pay"
          prefix="$"
          suffix="a month"
          value={payrollPremium(person)}
          placeholder="Nothing"
          onChange={(monthly) => onChange(setPayrollPremium(household, index, monthly))}
          onClear={() => onChange(setPayrollPremium(household, index, undefined))}
        />
      )}
      {own === "other" ? (
        <p className="note">
          Their own health insurance has its own terms.{" "}
          <button type="button" className="link" onClick={onEditText}>
            Edit as text
          </button>
        </p>
      ) : needsInsurance(person) ? (
        <>
          <NumberField
            label={`Their own insurance ${from === undefined ? "until" : `from ${from} to`} 65, at today's price`}
            prefix="$"
            suffix="a year"
            value={own?.premium_annual}
            placeholder="Nothing"
            onChange={(premium) => onChange(setOwnInsurance(household, index, premium))}
            onClear={() => onChange(setOwnInsurance(household, index, undefined))}
          />
          {own ? (
            <>
              <label className="check">
                <input
                  type="checkbox"
                  checked={own.marketplace !== undefined}
                  onChange={({ target }) =>
                    onChange(
                      setMarketplace(
                        household,
                        index,
                        target.checked ? Math.round((own.premium_annual ?? 0) / 12) : undefined,
                      ),
                    )
                  }
                />
                From the ACA marketplace, with its tax credit
              </label>
              {own.marketplace && (
                <>
                  <NumberField
                    label="Benchmark plan"
                    prefix="$"
                    suffix="a month"
                    value={own.marketplace.slcsp_monthly}
                    onChange={(monthly) => onChange(setMarketplace(household, index, monthly))}
                  />
                  <p className="note">
                    The second-cheapest silver plan where they live, for their age. HealthCare.gov or the state's
                    marketplace shows it, and the tax credit depends on it.
                  </p>
                </>
              )}
            </>
          ) : (
            <p className="note">
              ⚠ {person.name || "This person"} has no insurance cost {from === undefined ? "before" : `from ${from} until`}{" "}
              Medicare at 65, so these results may look too good.
            </p>
          )}
        </>
      ) : null}
      <label className="check">
        <input
          type="checkbox"
          checked={person.healthcare?.medicare === true}
          onChange={({ target }) => onChange(setMedicare(household, index, target.checked))}
        />
        Pays Medicare premiums from 65
      </label>
    </>
  );
}
