import {
  adultYears,
  canadaPension,
  canadaPensionAmount,
  collectsCanadaPension,
  oldAgeSecurity,
  setCanadaPension,
  setCanadaPensionAge,
  setOldAgeSecurityAge,
  setYearsInCanada,
  yearsInCanada,
} from "../../household/countries/ca";
import { NumberField } from "../fields";
import type { CountryFields, PersonProps } from "./fields";

/** Canada's public pensions: the Canada Pension Plan and Old Age Security. */
function Pensions({ household, index, onChange }: PersonProps) {
  const person = household.people[index];
  const pension = canadaPension(person);
  const recorded = pension?.earnings_history !== undefined;
  return (
    <>
      <div className="row">
        {pension && (
          <NumberField
            label="CPP at"
            whole
            min={60}
            max={70}
            value={pension.claim_age}
            placeholder="Never"
            onChange={(age) => onChange(setCanadaPensionAge(household, index, age))}
          />
        )}
        <NumberField
          label="Old Age Security at"
          whole
          min={65}
          max={70}
          value={oldAgeSecurity(person)?.claim_age}
          placeholder="Never"
          onChange={(age) => onChange(setOldAgeSecurityAge(household, index, age))}
        />
      </div>
      <NumberField
        label={collectsCanadaPension(person) ? "CPP they get now, before tax" : "CPP at 65, from their statement"}
        money
        suffix="a month"
        value={canadaPensionAmount(person)}
        placeholder={recorded ? "From their earnings record" : "Nothing"}
        onChange={(monthly) => onChange(setCanadaPension(household, index, monthly))}
        onClear={() => onChange(setCanadaPension(household, index, undefined))}
      />
      {canadaPensionAmount(person) === undefined && !recorded && (
        <p className="note">
          ⚠ The results have no CPP for {person.name || "this person"}. Their My Service Canada Account shows the amount.
        </p>
      )}
    </>
  );
}

/** What Old Age Security depends on. */
function YearsInCanada({ household, index, onChange }: PersonProps) {
  const person = household.people[index];
  return (
    <NumberField
      label="Years in Canada since 18"
      max={adultYears(person.age)}
      value={yearsInCanada(person)}
      placeholder="None"
      onChange={(years) => onChange(setYearsInCanada(household, index, years))}
    />
  );
}

function Health() {
  return (
    <>
      <h3>Health</h3>
      <p className="note">
        The simulator has no health costs for Canada yet. Include what OHIP does not cover, such as drugs and dental care, in
        the yearly spending.
      </p>
    </>
  );
}

export const CA: CountryFields = { BesideRetirement: YearsInCanada, Pensions, Health, policiesShown: () => 0 };
