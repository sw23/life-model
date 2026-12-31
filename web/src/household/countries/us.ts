import { changePension, merge, pensionOf, updateItem, updatePerson } from "../base.ts";
import type { Healthcare, Household, InsurancePolicy, Job, Person } from "../types";
import type { CountryForm } from "./form";

const PENSION = "social_security";

/** The age the simulator assumes someone started work at, to estimate their Social Security from their pay. */
const CAREER_START = 22;

export const US: CountryForm = {
  name: "United States",
  inText: "the U.S.",
  currency: { code: "USD", name: "U.S. dollars", symbol: "$" },
  region: { field: "state", name: "state", label: "State" },
  terms: () => ({
    healthcare: { medical_costs: true, medicare: true },
    // Without this they would pay Social Security tax and never get a benefit.
    public_pensions: [{ program: PENSION, claim_age: 67, assumed_career_start_age: CAREER_START }],
  }),
  homeFees: "HOA",
  lifeTable: true,
  accounts: {
    "401k": {
      name: "401(k)",
      start: { pretax_balance: 10000 },
      plan: { pretax_contrib_pct: 6, match_tiers: [{ match_pct: 50, up_to_pay_pct: 6 }] },
    },
    traditional_ira: { name: "Traditional IRA", start: { balance: 10000 }, yearly: {} },
    roth_ira: { name: "Roth IRA", start: { balance: 10000 }, yearly: {} },
    // Medicare ends contributions, and those from pay are free of payroll tax too.
    hsa: { name: "HSA", start: { coverage: "individual", balance: 2000 }, yearly: { until: 65, payroll: true } },
    "529": { name: "529 plan" },
    inherited_pretax: { name: "Inherited IRA" },
    inherited_roth: { name: "Inherited Roth IRA" },
  },
  pensions: [PENSION],
  events: ["claim_social_security", "convert_to_roth", "expatriate"],
  insurance: ["health", "ltc"],
  fields: [
    "healthcare", "roth_conversion", "payroll", "sstb", "estimated_payments", "us", "marketplace", "state_tax_exempt", "tax_exempt",
    "community_property", "qualifying_payments", "acquisition_debt", "grandfathered_debt", "pmi", "pmi_monthly",
    "upfront_insurance", "upfront_insurance_kind",
  ],
  values: { kind: { iso: "nso" }, instrument: { i_bond: "cd" }, donation_type: { qcd: "cash" } },
  follow(before, after) {
    return withoutPayForNoHsa(before, withInsuranceDates(before, after));
  },
};

export const socialSecurity = (person: Person) => pensionOf(person, PENSION);

export function setClaimAge(household: Household, index: number, claim_age: number): Household {
  return updatePerson(household, index, changePension(household.people[index], PENSION, { claim_age }));
}

/** Set the monthly Social Security benefit at full retirement age, or have it estimated from earnings. */
export function setBenefit(household: Household, index: number, monthly: number | undefined): Household {
  const person = household.people[index];
  const estimated = monthly === undefined && socialSecurity(person)?.earnings_history === undefined;
  return updatePerson(
    household,
    index,
    // The simulator takes an amount or an assumed career, not both.
    changePension(person, PENSION, {
      pia_override_monthly: monthly,
      assumed_career_start_age: estimated ? CAREER_START : undefined,
    }),
  );
}

/** Whether Social Security would pay someone nothing for want of an amount or any earnings to estimate it from. */
export function lacksBenefit(person: Person): boolean {
  const pension = socialSecurity(person);
  return (
    pension !== undefined &&
    pension.pia_override_monthly === undefined &&
    pension.earnings_history === undefined &&
    (person.jobs ?? []).length === 0
  );
}

const MEDICARE_AGE = 65;
const isEmployed = ({ kind }: Job) => kind !== "self_employed";

/** The age someone's own insurance starts: when an employer's ends, or undefined for from the first year. */
export function insuranceStart({ jobs = [], age, retirement_age }: Person): number | undefined {
  return jobs.some(isEmployed) && retirement_age > age ? Math.floor(retirement_age) : undefined;
}

/** Whether someone has years without either an employer's insurance or Medicare. */
export const needsInsurance = (person: Person) => (insuranceStart(person) ?? person.age) < MEDICARE_AGE;

/** The health insurance someone buys until Medicare; "other" when only text can edit it. */
export function ownInsurance({ insurance = [] }: Person): InsurancePolicy | "other" | undefined {
  const policies = insurance.filter(({ kind }) => kind === "health");
  if (policies.length === 0) return undefined;
  return policies.length === 1 && policies[0].coverage_end_age === MEDICARE_AGE - 1 ? policies[0] : "other";
}

/** Set the yearly premium, in today's prices, of the insurance someone buys until Medicare. */
export function setOwnInsurance(household: Household, index: number, premium_annual: number | undefined): Household {
  const person = household.people[index];
  const old = ownInsurance(person);
  const others = (person.insurance ?? []).filter((policy) => policy !== old);
  if (premium_annual === undefined)
    return updatePerson(household, index, { insurance: others.length > 0 ? others : undefined });
  if (typeof old === "object") return changeOwnInsurance(household, index, { premium_annual });
  const policy = merge<InsurancePolicy>(
    { kind: "health", premium_annual, coverage_end_age: MEDICARE_AGE - 1 },
    { coverage_start_age: insuranceStart(person) },
  );
  return updatePerson(household, index, { insurance: [...others, policy] });
}

/**
 * Say that someone's own insurance is from the ACA marketplace, whose tax credit depends on the monthly price of a
 * benchmark plan; or, without one, that it is not.
 */
export function setMarketplace(household: Household, index: number, slcsp_monthly: number | undefined): Household {
  const old = ownInsurance(household.people[index]);
  const terms = typeof old === "object" ? old.marketplace : undefined;
  return changeOwnInsurance(household, index, {
    marketplace: slcsp_monthly === undefined ? undefined : { advance_monthly: "estimate", ...terms, slcsp_monthly },
  });
}

function changeOwnInsurance(household: Household, index: number, change: Partial<InsurancePolicy>): Household {
  const person = household.people[index];
  const old = ownInsurance(person);
  const insurance = person.insurance?.map((policy) => (policy === old ? merge(policy, change) : policy));
  return updatePerson(household, index, { insurance });
}

/** `after` with their own insurance starting when they now need it, if that is when it started `before`. */
function withInsuranceDates(before: Person, after: Person): Person {
  const policy = ownInsurance(after);
  if (typeof policy !== "object" || policy.coverage_start_age !== insuranceStart(before)) return after;
  const moved = merge(policy, { coverage_start_age: insuranceStart(after) });
  return { ...after, insurance: after.insurance?.map((item) => (item === policy ? moved : item)) };
}

/** What someone pays for care beyond insurance: a yearly amount, or what is typical for their age. */
export function medicalCosts({ healthcare }: Person): number | "typical" | undefined {
  return healthcare?.medical_costs_annual ?? (healthcare?.medical_costs ? "typical" : undefined);
}

export function setMedicalCosts(household: Household, index: number, costs: number | "typical" | undefined): Household {
  return changeHealthcare(household, index, {
    medical_costs: costs === "typical" ? true : undefined,
    medical_costs_annual: typeof costs === "number" ? costs : undefined,
  });
}

export function setMedicare(household: Household, index: number, medicare: boolean): Household {
  return changeHealthcare(household, index, { medicare: medicare || undefined });
}

function changeHealthcare(household: Household, index: number, change: Partial<Healthcare>): Household {
  const healthcare = merge(household.people[index].healthcare ?? {}, change);
  return updatePerson(household, index, { healthcare: Object.keys(healthcare).length > 0 ? healthcare : undefined });
}

/** The position of the job whose pay covers health insurance; -1 without an employer. */
function insuringJob({ jobs = [] }: Person): number {
  const paying = jobs.findIndex(({ payroll }) => payroll?.health_premium_monthly);
  return paying >= 0 ? paying : jobs.findIndex(isEmployed);
}

export const hasEmployer = (person: Person) => insuringJob(person) >= 0;

export const payrollPremium = (person: Person) => person.jobs?.[insuringJob(person)]?.payroll?.health_premium_monthly;

/** Set what an employer takes out of someone's pay each month for health insurance. */
export function setPayrollPremium(household: Household, index: number, monthly: number | undefined): Household {
  const position = insuringJob(household.people[index]);
  if (position < 0) return household;
  const payroll = merge(household.people[index].jobs?.[position].payroll ?? {}, { health_premium_monthly: monthly });
  return updateItem(household, index, "jobs", position, {
    payroll: Object.keys(payroll).length > 0 ? payroll : undefined,
  });
}

/** `after` without what an employer pays into an HSA, or takes out of pay for one, when the last of `before` is gone. */
function withoutPayForNoHsa(before: Person, after: Person): Person {
  const hasHsa = ({ accounts = [] }: Person) => accounts.some(({ kind }) => kind === "hsa");
  if (!hasHsa(before) || hasHsa(after)) return after;
  const jobs = after.jobs?.map((job) => {
    if (job.payroll?.hsa_employee_annual === undefined && job.payroll?.hsa_employer_annual === undefined) return job;
    const payroll = merge(job.payroll, { hsa_employee_annual: undefined, hsa_employer_annual: undefined });
    return merge(job, { payroll: Object.keys(payroll).length > 0 ? payroll : undefined });
  });
  return jobs ? { ...after, jobs } : after;
}
