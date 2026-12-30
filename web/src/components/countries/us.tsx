import { lacksBenefit, ownInsurance, setBenefit, setClaimAge, socialSecurity } from "../../household/countries/us";
import { NumberField } from "../fields";
import { HealthFields } from "./HealthFields";
import type { CountryFields, PersonProps } from "./fields";

function ClaimAge({ household, index, onChange }: PersonProps) {
  const pension = socialSecurity(household.people[index]);
  return (
    pension && (
      <NumberField
        label="Social Security at"
        whole
        min={62}
        max={70}
        value={pension.claim_age}
        placeholder="When they retire"
        onChange={(claim_age) => onChange(setClaimAge(household, index, claim_age))}
      />
    )
  );
}

/** Social Security as the person's statement has it, instead of estimated from their pay. */
function Benefit({ household, index, onChange }: PersonProps) {
  const person = household.people[index];
  const pension = socialSecurity(person);
  if (!pension) return null;
  const collecting = person.age > (pension.claim_age ?? person.retirement_age);
  // Close to full retirement age, at which the benefit is neither reduced nor raised.
  const fullAge = household.meta.start_year - person.age <= 1956 ? 66 : 67;
  const missing = lacksBenefit(person);
  return (
    <>
      <NumberField
        label="Social Security at full retirement age"
        money
        suffix="a month"
        value={pension.pia_override_monthly}
        placeholder={missing ? "Nothing" : "Estimated from earnings"}
        onChange={(monthly) => onChange(setBenefit(household, index, monthly))}
        onClear={() => onChange(setBenefit(household, index, undefined))}
      />
      {missing && (
        <p className="note">
          ⚠ With no job to estimate it from, the results have no Social Security for {person.name || "this person"}. Enter
          the amount on their Social Security statement
          {collecting && `, or set “Social Security at” to ${fullAge} and enter what they get now`}.
        </p>
      )}
    </>
  );
}

export const US: CountryFields = {
  BesideRetirement: ClaimAge,
  Pensions: Benefit,
  Health: HealthFields,
  policiesShown: (person) => Number(ownInsurance(person) !== undefined),
};
