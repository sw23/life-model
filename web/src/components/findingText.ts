import type { Finding } from "../engine/types";
import { accountName } from "../household/countries/index.ts";
import { actionName, averageOf, RATES, type Rate } from "../household/edit.ts";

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
  no_mortgage: "Remove the event, or enter the home's mortgage under Housing. A home that an event buys has one when its price is above the down payment.",
  no_bank_account: "Add a bank account under Accounts, for pay to go into and bills to come out of.",
  only_reserve_banks: "Add another bank account under Accounts.",
  no_primary_bank: "To choose it, add “primary: true” to that account with “Edit as text”.",
  joint_without_spouse: "If they are married, say so under Household.",
  ira_without_compensation: "Save in a brokerage account instead, or set what the IRA saves each year to nothing.",
  fraction_percent: "If you meant {meant}%, enter {meant}. If {value}% is right, leave it.",
  unused_match: "Fill in “Pre-tax savings” or “Roth savings”, or leave “Employer adds” empty.",
  event_order: "Change when “{event}” or “{source}” happens, under Events.",
  contribution_plan_never_runs:
    "Under Accounts, set “Saves each year” to “Nothing”. If they still work, raise “Retires at” instead.",
  actuals_outside_run: "They change nothing in the results.",
  bridge_without_repayment: "With “Edit as text”, add an event that pays it back.",
  election_without_marriage: "With “Edit as text”, remove it from the tax elections.",
  fixed_growth: "If that is not meant, take their own growth out with “Edit as text”.",
  married_twice: "Remove the wedding under Events, or say under Household that they are not married.",
  marriage_while_married: "Remove the wedding under Events if it is not meant to follow a death.",
  unmatched_accepted_warning: "With “Edit as text”, correct the place or remove it, under “accepted_warnings”.",
  no_us_return: "With “Edit as text”, remove the estimated payments.",
  after_the_start: "Choose a later first year under Household, or correct the year with “Edit as text”.",
  joint_return_differs:
    "With “Edit as text”, give the figures of their joint return on one of the two. If each filed their own, give one entry with both taxes added up and the higher income.",
  safe_harbor_without_return:
    "Change the first year under Household to the one after their last tax return, or add the return to their tax history with “Edit as text”.",
  release_after_run: "Choose a later last year under Household, or change the event with “Edit as text”.",
  widowed_after_start: "Choose a later first year under Household, or correct the year with “Edit as text”.",
  tfsa_before_eligibility_age: "Remove the TFSA under Accounts, or enter the age again.",
  fhsa_room_above_limit: "With “Edit as text”, enter the room that the CRA's My Account shows for the first year, not the lifetime limit.",
  fhsa_contributed_above_limits: "Choose a later first year under Household, or correct it with “Edit as text”.",
  first_home_field_misplaced: "Choose a later first year under Household, or correct it with “Edit as text”.",
  first_home_withdrawal_not_qualifying: "Remove the home they already have, or change the event with “Edit as text”.",
  event_after_rrsp_became_rrif: "Remove the event, or give it an earlier year with “Edit as text”.",
  earlier_return_year: "Change the first year under Household, or give the returns of the years before it with “Edit as text”.",
  financed_fee: "If the loan pays no such fee, change the price or the down payment under Events.",
  financed_fee_insurance:
    "If the loan pays no such fee, change the price or the down payment under Events. If the fee is a charge of the lender, add “upfront_insurance: 0” to the mortgage with “Edit as text”.",
  purchase_price_not_covered: "Change the price or the down payment under Events.",
  down_payment_below_minimum: "Raise the down payment under Events.",
  cpp_statement_above_maximum: "Enter only the pension at 65, a month, as their statement has it.",
  earlier_returns_not_given: "“Edit as text” can add them, as each person's tax history.",
  oas_residence_not_given: "Enter the years at “Years in Canada since 18”.",
  oas_residence_too_short: "If that is not right, correct “Years in Canada since 18”.",
  prior_residence_too_long: "Correct “Years in Canada since 18”.",
  public_pension_not_claimed: "Enter the age at which it starts, if they will claim it.",
  rrsp_past_conversion_age: "Remove the RRSP under Accounts, and add a RRIF with what it holds.",
  deferral_twice: "Keep one: set “{field}” to 0, or take the plan out with “Edit as text”.",
  "schema.extra_forbidden":
    "Check its spelling. If the household is from a later version of life-model, reload the page to get the newest one.",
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
  no_mortgage: "An event is about the mortgage of a home that has none.",
  no_bank_account: "{name} has no bank account.",
  only_reserve_banks: "{name}'s only bank accounts are set aside for emergencies.",
  no_primary_bank: "{name} has {number} bank accounts, and the simulator pays income into only one of them.",
  joint_without_spouse: "{name} has a joint account, but no spouse to share it with.",
  ira_without_compensation:
    "Nothing goes into {name}'s IRA in some years: only someone with pay from work, or whose spouse has some, can save in one.",
  fraction_percent: "A percentage, “{field}”, is only {value}%.",
  unused_match:
    "The employer adds nothing to a retirement plan: “Employer adds” is a share of what the person saves in it, and that is 0% of pay.",
  event_order: "“{event}” comes before “{source}”, so what it is about does not exist yet.",
  contribution_plan_never_runs:
    "Nothing goes into {name}'s {account}: its yearly savings end at an age that {name} has already passed.",
  actuals_outside_run: "The household has tax documents or balances for a year that is not simulated.",
  bridge_without_repayment: "A bridge loan is never paid back, so its interest grows until the end of the simulation.",
  fixed_growth: "The investments grow at rates of their own, so growth that varies from year to year does not change them.",
  married_twice: "Someone is to marry while they are married to another person.",
  marriage_while_married: "A wedding is planned for someone who is married, so it takes place only if their spouse has died by then.",
  unmatched_accepted_warning: "The household accepts a warning, “{entry}”, at a place that has no such warning.",
  no_us_return: "Someone pays estimated U.S. income tax, but has no U.S. tax return to pay it toward.",
  after_the_start: "Something from before the simulation has a year that is in it.",
  joint_return_differs: "A married couple files one tax return, but last year's has two different sets of figures.",
  safe_harbor_without_return:
    "Someone's estimated tax payments go by last year's tax, which is not given, so they pay none in the first year.",
  release_after_run: "The cash that an event sets aside is kept until after the last year.",
  widowed_after_start: "A spouse who died before the simulation has a year of death that is in it.",
  tfsa_before_eligibility_age: "Someone is too young to have a TFSA.",
  fhsa_room_above_limit: "The room of a First Home Savings Account is more than anyone can have in the first year.",
  fhsa_contributed_above_limits:
    "More has gone into a First Home Savings Account before the simulation than the limits of those years allow.",
  first_home_field_misplaced: "What an account for a first home had before the simulation does not fit the account or the first year.",
  first_home_withdrawal_not_qualifying:
    "A withdrawal for a first home does not count as one: they had a home already, or do not buy this one in time.",
  event_after_rrsp_became_rrif: "An event is about an RRSP that has become a RRIF by then, as it must when its owner is 71.",
  earlier_return_year: "A tax return from before the simulation is for a year that no benefit goes by.",
  election_without_marriage: "Someone who is not married chooses separate tax returns, which changes nothing.",
  financed_fee:
    "The mortgage and the down payment come to {more} more than the price of a home, {price}. The simulator takes that as a fee that the loan pays.",
  financed_fee_insurance:
    "The mortgage and the down payment come to {more} more than the price of a home, {price}. The simulator takes that as a fee that the loan pays, and for mortgage insurance, which can lower taxes.",
  earlier_returns_not_given:
    "The family benefits and credits of the first months are not paid, since the household does not have the tax returns that set them: {whose}.",
  oas_residence_not_given: "{name} has no years in Canada from before the simulation, so Old Age Security counts only those in it.",
  oas_residence_too_short: "{name} does not reach the {years} years in Canada that Old Age Security needs, so it pays nothing.",
  deferral_twice: "A 401(k) has two amounts for the same savings: “{field}”, and a contribution plan that would take its place.",
  "schema.extra_forbidden": "The household has a field that this version of the simulator does not know, at “{place}”.",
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

/** Text of the simulator's as a sentence, since others follow it. */
function asSentence(text: string): string {
  const begun = text.replace(/^\p{Ll}(?![\p{L}\d]*_)/u, (first) => first.toUpperCase());
  return /[.!?…:]["”)]*$/.test(begun) ? begun : `${begun}.`;
}

/** What the form calls the fields whose names in a household are others. */
export const LABELS: Record<string, string> = {
  match_pct: "Employer adds",
  up_to_pay_pct: "On savings up to",
  pretax_contrib_pct: "Pre-tax savings",
  roth_contrib_pct: "Roth savings",
  after_tax_contrib_pct: "After-tax savings",
  rate_pct: "Interest rate",
  property_tax_pct: "Property tax",
  insurance_pct: "Insurance",
  change_pct: "Change",
  ...Object.fromEntries(
    Object.entries(RATES).flatMap(([rate, label]) => [[`${rate}_pct`, label], [averageOf(rate as Rate), label]]),
  ),
};

/** The details that name people. */
const PEOPLE = ["name", "names", "child", "parent", "whose", "account"];

/** Names, or something of theirs, with a stand-in for each that was left empty. */
const named = (names: string) => names.split(/(, |; | and )/).map((name) => name.replace(/^(?='s |$)/, "Unnamed")).join("");

/** The code whose text fits: some fields that a household has no use for are in the form. */
const textCode = ({ code, path }: Finding) => (code === "unused_field" && path.endsWith(".match_tiers") ? "unused_match" : code);

/** What the page says of a finding: its own words, or else the simulator's. */
export function textOf(finding: Finding): FindingText {
  const { path, message, fix, details = {} } = finding;
  const code = textCode(finding);
  const name = path.match(/(\w+)$/)?.[1] ?? "";
  const known: Record<string, string> = { field: LABELS[name] ?? name.replace(/_pct$/, "").replaceAll("_", " "), ...details };
  for (const event of ["event", "source"]) if (known[event]) known[event] = actionName(known[event]);
  if (known.account_kind) known.account = accountName(known.account_kind);
  for (const field of PEOPLE) if (known[field] !== undefined) known[field] = named(known[field]);
  const advice = filled(FORM_FIXES[code], known);
  return {
    message: filled(FORM_MESSAGES[code], known) ?? asSentence(message),
    advice: advice ?? (fix && asSentence(fix)),
    path: advice === null ? path : "",
  };
}
