import type { Finding } from "../engine/types";

/**
 * What to do about a finding where the form has a field for it: the simulator's own advice is about the text. Names in braces
 * are among the finding's details; `{field}` is the field it is about.
 */
export const FORM_FIXES: Record<string, string> = {
  birth_assumed: "Choose the birth month next to the age.",
  birth_age_mismatch: "Enter the age again, or choose the birth month next to it.",
  cash_not_invested:
    "To invest it, add a brokerage account under Accounts if there is none, then choose it under “Spare cash goes to”.",
  loan_never_paid: "Check what is owed, the interest rate and the payment.",
  loan_terms: "Check what is owed, the interest rate and the payment.",
  no_health_coverage: "Enter these costs under Health.",
  default_child_costs: "To use other amounts, fill in the costs under Children: 0 if your yearly spending has them already.",
  unmarried_adults: "If they are married, say so under Household.",
  child_cost_not_given: "Fill in the costs under Children: 0 if your yearly spending has them already.",
  opening_room_not_given: "Enter the room under Accounts.",
  // The simulator's advice is for whoever adds the missing part to a country.
  country_data_incomplete: "Remove it to simulate the household.",
  country_data_partial: "The results leave this out.",
  country_year_not_published: "Choose a later first year under Household.",
  retirement_before_age: "Raise “Retires at”, or remove the job of someone who has already retired.",
  years: "Change one of the two under Household.",
  event_after_end: "Change when it happens, or the last year under Household.",
  event_before_start: "Change when it happens, or the first year under Household.",
  event_until_before_at: "Change when it starts, or the year it lasts until.",
  acquired_after_start: "Choose a later first year under Household.",
  spouses_in_different_regions: "Choose the same one for both.",
  supplement_not_paid: "They could apply for it, so they may have more than the results show.",
  ss_estimate_assumes_work: "For an early retirement, enter the lower amount that ssa.gov shows for it.",
  ss_claim_too_early:
    "Enter {earliest} or more at “Social Security at”. Someone without an age there claims it when they retire.",
  claim_age_out_of_range: "Change the age at which the pension starts.",
  no_bank_account: "Add a bank account under Accounts, for pay to go into and bills to come out of.",
  only_reserve_banks: "Add another bank account under Accounts.",
  no_primary_bank: "To choose it, add “primary: true” to that account with “Edit as text”.",
  joint_without_spouse: "If they are married, say so under Household.",
  ira_without_compensation: "Save in a brokerage account instead, or set what the IRA saves each year to nothing.",
  fraction_percent: "Enter 4.5 for 4.5%, not 0.045. If {value}% is right, leave it.",
  financed_fee: "If the loan pays no such fee, change the price or the down payment under Events.",
  financed_fee_insurance:
    "If the loan pays no such fee, change the price or the down payment under Events. If the fee is a charge of the lender, add “upfront_insurance: 0” to the mortgage with “Edit as text”.",
  purchase_price_not_covered: "Change the price or the down payment under Events.",
  down_payment_below_minimum: "Raise the down payment under Events.",
  cpp_statement_above_maximum: "Enter only the pension at 65, a month, as their statement has it.",
  earlier_returns_not_given: "“Edit as text” can add them, under “canada”.",
  oas_residence_not_given: "Enter the years at “Years in Canada since 18”.",
  prior_residence_too_long: "Correct “Years in Canada since 18”.",
  public_pension_not_claimed: "Enter the age at which it starts, if they will claim it.",
  rrsp_past_conversion_age: "Remove the RRSP under Accounts, and add a RRIF with what it holds.",
};

/** Findings whose own message is about the text as well, or about how the simulator works. */
export const FORM_MESSAGES: Record<string, string> = {
  birth_assumed: "{name} has no birth month, so the simulator takes January.",
  cash_not_invested: "Income that is not spent stays in the bank for the whole simulation, where it hardly grows.",
  loan_never_paid: "A payment of {payment} a month is less than the interest, so the loan is never paid off.",
  loan_terms: "The terms of a loan or a mortgage do not fit together.",
  no_health_coverage: "{name} retires before Medicare, and the household has {gaps}.",
  default_child_costs: "{child} costs what is typical, on top of {parent}'s yearly spending: {costs}.",
  unmarried_adults: "{names} are not married, so each files a tax return of their own.",
  child_cost_not_given: "The simulator has no typical cost for a child in Canada, and {child} is {ages} in this household.",
  opening_room_not_given: "{account} has no room entered, so {known} can go into it in the first year.",
  country_data_incomplete: "The simulator does not have this for {country} yet: {what}.",
  country_data_partial: "Not everything is simulated for {country}: {what}.",
  retirement_before_age: "Someone who is {age} retires at {retires}, but still has a job.",
  years: "The last year, {end}, is before the first year, {start}.",
  event_after_end: "An event in {year} comes after the last year, {end}, so it does not happen.",
  event_before_start: "An event in {year} comes before the simulation starts, in {start}, so it cannot happen.",
  event_until_before_at: "An event lasts until {until}, which is before it starts, in {at}.",
  spouses_in_different_regions:
    "The spouses live in different states, and the simulator taxes all of their income in one of them: {region}.",
  supplement_not_paid:
    "In at least one year, {names} may have an income low enough for {benefit}. The simulator does not pay it, so the results leave it out.",
  ss_estimate_assumes_work:
    "The amount on {name}'s Social Security statement is for someone who works until {full}, but they retire at {retires}, so it is too high.",
  ss_claim_too_early: "Social Security starts at {earliest} at the earliest, not at {age}.",
  no_bank_account: "{name} has no bank account.",
  only_reserve_banks: "{name}'s only bank accounts are set aside for emergencies.",
  no_primary_bank: "{name} has {number} bank accounts, and the simulator pays income into only one of them.",
  joint_without_spouse: "{name} has a joint account, but no spouse to share it with.",
  ira_without_compensation:
    "Nothing goes into {name}'s IRA in some years: only someone with pay from work, or whose spouse has some, can save in one.",
  fraction_percent: "A percentage, the “{field}”, is only {value}%.",
  financed_fee:
    "The mortgage and the down payment come to {more} more than the price of a home, {price}. The simulator takes that as a fee that the loan pays.",
  financed_fee_insurance:
    "The mortgage and the down payment come to {more} more than the price of a home, {price}. The simulator takes that as a fee that the loan pays, and for mortgage insurance, which can lower taxes.",
  earlier_returns_not_given:
    "The family benefits and credits of the first months are not paid, since the household does not have the tax returns that set them: {whose}.",
  oas_residence_not_given: "{name} has no years in Canada from before the simulation, so Old Age Security counts only those in it.",
  prior_residence_too_long: "{years} years in Canada since 18 are more than {name} can have at {age}.",
  // What the simulator warned of in words that are not for visitors, and that has no text here.
  run: "The simulator warned of something in this household that this page has no words for, so check the results with care. To read the warning, save the household to a file and run it with the command line.",
};

export interface FindingText {
  message: string;
  advice: string | null;
  /** Where the finding is in the household's text, for one that the page has no advice for. */
  path: string;
}

/** `text` with the details it names; null when one is missing. */
function filled(text: string | undefined, details: Record<string, string>): string | null {
  if (text === undefined || [...text.matchAll(/\{(\w+)\}/g)].some(([, name]) => !details[name])) return null;
  return text.replace(/\{(\w+)\}/g, (_, name) => details[name]);
}

const asSentence = (text: string) => text.replace(/^\p{Ll}(?![\p{L}\d]*_)/u, (first) => first.toUpperCase());

/** What the page says of a finding: its own words, or else the simulator's. */
export function textOf({ path, code, message, fix, details = {} }: Finding): FindingText {
  const field = path.match(/(\w+)$/)?.[1].replace(/_pct$/, "").replaceAll("_", " ") ?? "";
  const known = { field, ...details };
  const advice = filled(FORM_FIXES[code], known);
  return {
    message: filled(FORM_MESSAGES[code], known) ?? asSentence(message),
    advice: advice ?? (fix && asSentence(fix)),
    path: advice === null ? path : "",
  };
}
