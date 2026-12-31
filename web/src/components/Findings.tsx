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
  opening_room_not_given: "Enter the room under Accounts.",
  // The simulator's advice is for whoever adds the missing part to a country.
  country_data_incomplete: "Remove it to simulate the household.",
  country_data_partial: "The results leave this out.",
  retirement_before_age: "Raise “Retires at”, or remove the job of someone who has already retired.",
  event_after_end: "Change when it happens, or the last year under Household.",
  spouses_in_different_regions: "Choose the same one for both.",
  supplement_not_paid: "They could apply for it, so they may have more than the results show.",
  ss_estimate_assumes_work: "For an early retirement, enter the lower amount that ssa.gov shows for it.",
};

/** Findings whose own message is about the text as well, or about how the simulator works. `{year}` is among its details. */
const FORM_MESSAGES: Record<string, string> = {
  cash_not_invested: "Income that is not spent stays in the bank for the whole simulation, where it hardly grows.",
  event_after_end: "An event in {year} comes after the last year, {end}, so it does not happen.",
  spouses_in_different_regions:
    "The spouses live in different states, and the simulator taxes all of their income in one of them: {region}.",
  supplement_not_paid:
    "In at least one year, {names} may have an income low enough for {benefit}. The simulator does not pay it, so the results leave it out.",
  // What the simulator warned of in words that are not for visitors, and that has no text here.
  run: "The simulator warned of something in this household that this page has no words for, so check the results with care. To read the warning, save the household to a file and run it with the command line.",
};

/** What the page says of a finding. */
export function textOf({ path, code, message, fix, details = {} }: Finding): { message: string; advice: string | null; path: string } {
  const own = FORM_MESSAGES[code]?.replace(/\{(\w+)\}/g, (_, name) => details[name] ?? "");
  return { message: own ?? message, advice: FORM_FIXES[code] ?? fix, path: FORM_FIXES[code] ? "" : path };
}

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
      {findings.map((finding) => {
        const { message, advice, path } = textOf(finding);
        return (
          <li key={`${finding.path} ${finding.code} ${finding.message}`}>
            {message}
            {advice && <> {advice}</>}
            {path && <code>{path}</code>}
          </li>
        );
      })}
    </ul>
  );
}
