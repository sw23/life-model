import type { Finding } from "../engine/types";

/** What to do about a finding where the form has a field for it: the simulator's own advice is about the text. */
const FORM_FIXES: Record<string, string> = {
  birth_assumed: "Choose the birth month next to the age.",
  cash_not_invested:
    "To invest it, add a brokerage account under Accounts if there is none, then choose it under “Spare cash goes to”.",
  loan_terms: "Check what is owed, the interest rate and the payment.",
  no_health_coverage: "Enter these costs under Health.",
  default_child_costs: "To use other amounts, fill in the costs under Children: 0 if your yearly spending has them already.",
  unmarried_adults: "If they are married, say so under Household.",
  child_cost_not_given: "Fill in the costs under Children: 0 if your yearly spending has them already.",
  opening_room_not_given: "Enter the room under Accounts. The CRA's My Account shows it.",
  // Canada's: the simulator's advice is for whoever adds the missing part to it.
  country_data_incomplete: "Remove it to simulate the household.",
  country_data_partial: "The results leave this out.",
  retirement_before_age: "Raise “Retires at”, or remove the job of someone who has already retired.",
  ss_estimate_assumes_work: "For an early retirement, enter the lower amount that ssa.gov shows for it.",
};

/** Findings whose own message is about the text as well. */
const FORM_MESSAGES: Record<string, string> = {
  cash_not_invested: "Income that is not spent stays in the bank for the whole simulation, where it hardly grows.",
};

/** Errors in the open; warnings folded, since most are assumptions rather than mistakes. */
export function Findings({ findings }: { findings: Finding[] }) {
  const errors = findings.filter(({ level }) => level === "error");
  const warnings = findings.filter(({ level }) => level === "warning");
  return (
    <>
      {errors.length > 0 && (
        <section className="card problem" role="alert">
          <h2>⚠ Fix this to simulate the household</h2>
          <List findings={errors} />
        </section>
      )}
      {warnings.length > 0 && (
        <details className="card">
          <summary>
            {warnings.length} {warnings.length === 1 ? "assumption" : "assumptions"} to check
          </summary>
          <List findings={warnings} />
        </details>
      )}
    </>
  );
}

function List({ findings }: { findings: Finding[] }) {
  return (
    <ul className="findings">
      {findings.map(({ path, code, message, fix }) => {
        const advice = FORM_FIXES[code] ?? fix;
        return (
          <li key={`${path} ${code} ${message}`}>
            {FORM_MESSAGES[code] ?? message}
            {advice && <> {advice}</>}
            {path && !FORM_FIXES[code] && <code>{path}</code>}
          </li>
        );
      })}
    </ul>
  );
}
