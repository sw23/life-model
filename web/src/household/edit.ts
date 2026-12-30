import type {
  Account,
  Child,
  Debt,
  Economy,
  Healthcare,
  Household,
  Housing,
  InsurancePolicy,
  Job,
  LifeEvent,
  Marriage,
  Meta,
  Person,
  PersonLists,
  PublicPension,
} from "./types";

/** Edits to a household. Each returns a new one and leaves its argument alone. */

/** The age the simulator assumes someone started work at, to estimate their Social Security from their pay. */
const CAREER_START = 22;

// The amounts below are picked so that a new household can afford any one of the things it can add.

/** The countries the form knows. In Canada people live in Ontario, the only province the simulator has. */
export type Country = "US" | "CA";

export function newHousehold(startYear: number, country: Country = "US"): Household {
  const meta: Meta = { name: "My household", start_year: startYear, end_year: startYear + 50 };
  if (country !== "US") meta.default_country = country;
  return { spec_version: 2, meta, people: [newPerson("person_1", "Alex", meta, country)] };
}

/** What a person has because of where they live. */
export function countryTerms(country: Country, age: number): Partial<Person> {
  if (country === "CA")
    return {
      residency: [{ country, province: "ON" }],
      prior_residence: [{ country, years: adultYears(age) }],
      public_pensions: [
        { program: "ca_cpp", claim_age: 65, statement_at_65_monthly: 1000 },
        { program: "ca_oas", claim_age: 65 },
      ],
    };
  return {
    healthcare: { medical_costs: true, medicare: true },
    // Without this they would pay Social Security tax and never get a benefit.
    public_pensions: [{ program: "social_security", claim_age: 67, assumed_career_start_age: CAREER_START, fra_from_birth_year: true }],
  };
}

/** A person whose spec leaves nothing for the simulator to assume, so it has no warnings. */
function newPerson(id: string, name: string, meta: Meta, country: Country): Person {
  const age = 35;
  return {
    id,
    name,
    age,
    birth: birthFor(meta, age, 1),
    retirement_age: 65,
    spending: { amount_annual: 30000, growth_pct: "economy" },
    jobs: [newJob(`${id}_job_1`)],
    accounts: [
      { kind: "bank", balance: 10000 },
      { kind: "brokerage", id: `${id}_brokerage`, balance: 10000 },
    ],
    savings_policy: { cash_floor: 10000, sweep_to: `${id}_brokerage` },
    ...countryTerms(country, age),
  };
}

export function newJob(id: string): Job {
  return { id, company: "Employer", salary_annual: 70000, raise_pct: "economy" };
}

export function newHome(id: string): Housing {
  return {
    kind: "home",
    id,
    name: "Home",
    purchase_price: 300000,
    mortgage: { balance: 180000, rate_pct: 6, remaining_months: 300 },
    expenses: newHomeExpenses(),
  };
}

function newHomeExpenses() {
  return {
    property_tax_pct: 1,
    insurance_pct: 0.5,
    maintenance_annual: 3000,
    maintenance_growth_pct: "economy",
    hoa_growth_pct: "economy",
  };
}

export function newRental(id: string): Housing {
  return { kind: "rental", id, name: "Apartment", rent_monthly: 1200, rent_growth_pct: "economy" };
}

export function newChild(household: Household, country = "US"): Child {
  const child = { id: freeId(household, "child"), name: "Child", birth_year: household.meta.start_year };
  return country === "CA" ? { ...child, ...CANADIAN_CHILD_COSTS } : child;
}

/** The simulator has no typical cost of a child in Canada, and refuses one without an amount. */
export const CANADIAN_CHILD_COSTS = { cost_override_annual: 12000, college_cost_annual: 10000 };

/** Debts the form can add, and the only kinds it edits. */
export const NEW_DEBTS = { car: "Car loan", student: "Student loan", credit_card: "Credit card" } as const;

export function newDebt(household: Household, kind: keyof typeof NEW_DEBTS): Debt {
  const id = freeId(household, "debt");
  if (kind === "car") return { kind, id, name: "Car", balance: 15000, rate_pct: 7, payment_monthly: 350 };
  if (kind === "student") return { kind, id, school: "School", balance: 25000, rate_pct: 6, payment_monthly: 280 };
  const card = { balance: 2000, credit_limit: 10000, rate_pct: 22 };
  return { kind, id, name: "Credit card", ...card, ...cardPayment("fixed") };
}

/** Accounts the form can add for someone in each country. */
export const NEW_ACCOUNTS = {
  US: {
    bank: "Bank account",
    brokerage: "Brokerage account",
    "401k": "401(k)",
    traditional_ira: "Traditional IRA",
    roth_ira: "Roth IRA",
    hsa: "HSA",
  },
  CA: { bank: "Bank account", brokerage: "Brokerage account", rrsp: "RRSP", tfsa: "TFSA", rrif: "RRIF" },
} as const;
export type NewAccount = keyof (typeof NEW_ACCOUNTS)["US"] | keyof (typeof NEW_ACCOUNTS)["CA"];

/** `item` with `change`; a field changed to undefined is removed. */
export function merge<T extends object>(item: T, change: Partial<T>): T {
  return Object.fromEntries(Object.entries({ ...item, ...change }).filter(([, value]) => value !== undefined)) as T;
}

const replaceAt = <T>(items: T[], index: number, item: T): T[] => items.map((old, i) => (i === index ? item : old));
const removeAt = <T>(items: T[], index: number): T[] => items.filter((_, i) => i !== index);

/** Every id in `value`, however deep. Ids are unique across a household. */
export function idsIn(value: unknown, found = new Set<string>()): Set<string> {
  if (Array.isArray(value)) for (const item of value) idsIn(item, found);
  else if (value !== null && typeof value === "object") {
    for (const [field, item] of Object.entries(value)) {
      if (field === "id" && typeof item === "string") found.add(item);
      else idsIn(item, found);
    }
  }
  return found;
}

/** The first of `prefix_1`, `prefix_2`, ... that nothing in the household uses. */
export function freeId(household: Household, prefix: string): string {
  const used = idsIn(household);
  let n = 1;
  while (used.has(`${prefix}_${n}`)) n++;
  return `${prefix}_${n}`;
}

export function updatePerson(household: Household, index: number, change: Partial<Person>): Household {
  return { ...household, people: replaceAt(household.people, index, merge(household.people[index], change)) };
}

/** The state a person lives in throughout: "" for the household's, or undefined when a list of states cannot say
 * where they live (they move, or live in another country). */
export function homeState(person: Person): string | undefined {
  const residency = person.residency ?? [];
  if (residency.length === 0) return "";
  const { state, ...rest } = residency[0];
  return residency.length === 1 && state && Object.keys(rest).length === 0 ? state : undefined;
}

/** The code of the country a person lives in when the simulation starts. */
export function countryOf({ meta }: Household, person: Person): string {
  const first = (person.residency ?? []).find(({ from }) => from === undefined);
  if (first?.country !== undefined) return first.country;
  if (first?.state !== undefined) return "US";
  return first?.province !== undefined ? "CA" : (meta.default_country ?? "US");
}

/** The country everyone starts in, if it is one the form knows. */
export function householdCountry(household: Household): Country | undefined {
  const [first, ...others] = new Set(household.people.map((person) => countryOf(household, person)));
  return others.length === 0 && (first === "US" || first === "CA") ? first : undefined;
}

/** Set where someone lives, and a spouse who lives in the same state. */
export function setHomeState(household: Household, index: number, state: string): Household {
  const before = homeState(household.people[index]);
  const moves = (person: Person, i: number) =>
    i === index || (homeState(person) === before && areMarried(household, person.id, household.people[index].id));
  const residency = state ? [{ state }] : undefined;
  return { ...household, people: household.people.map((person, i) => (moves(person, i) ? merge(person, { residency }) : person)) };
}

/** The month (1-12) in a YYYY-MM date. */
function monthOf(date: unknown): number | undefined {
  const month = typeof date === "string" ? date.match(/^\d{4}-(\d{2})/) : null;
  return month ? Number(month[1]) : undefined;
}

export const birthMonth = (person: Person) => monthOf(person.birth);

/** The YYYY-MM birth of someone who is `age` when the simulation starts. The simulator rejects any other. */
function birthFor(meta: Meta, age: number, month: number): string {
  const hadBirthday = month <= (monthOf(meta.start) ?? 1);
  return `${meta.start_year - age - (hadBirthday ? 0 : 1)}-${String(month).padStart(2, "0")}`;
}

/** `person` with a birth year that agrees with their age; unchanged without a birth month. */
function withBirth(person: Person, meta: Meta, month = birthMonth(person)): Person {
  if (month === undefined) return person;
  const born = { ...person, birth: birthFor(meta, person.age, month) };
  // Full retirement age is 67 only for those born since 1960.
  return changePension(born, "social_security", { fra_from_birth_year: true });
}

type Program = "social_security" | "ca_cpp" | "ca_oas";

const pensionOf = ({ public_pensions }: Person, program: Program) =>
  public_pensions?.find((item) => item.program === program);

export const socialSecurity = (person: Person) => pensionOf(person, "social_security");
export const canadaPension = (person: Person) => pensionOf(person, "ca_cpp");
export const oldAgeSecurity = (person: Person) => pensionOf(person, "ca_oas");

/** `person` with a change to a pension; unchanged without that pension. */
function changePension(person: Person, program: Program, change: Partial<PublicPension>): Person {
  if (!pensionOf(person, program)) return person;
  return {
    ...person,
    public_pensions: person.public_pensions?.map((item) => (item.program === program ? merge(item, change) : item)),
  };
}

const withPension = (person: Person, pension: PublicPension): Person => ({
  ...person,
  public_pensions: [...(person.public_pensions ?? []), pension],
});

export function setClaimAge(household: Household, index: number, claim_age: number): Household {
  return updatePerson(household, index, changePension(household.people[index], "social_security", { claim_age }));
}

/** Set the monthly Social Security benefit at full retirement age, or have it estimated from earnings. */
export function setBenefit(household: Household, index: number, monthly: number | undefined): Household {
  const person = household.people[index];
  const estimated = monthly === undefined && socialSecurity(person)?.earnings_history === undefined;
  return updatePerson(
    household,
    index,
    // The simulator takes an amount or an assumed career, not both.
    changePension(person, "social_security", {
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

/** Whether someone claimed the Canada Pension Plan before the simulation. */
export function collectsCanadaPension(person: Person): boolean {
  const claimed = canadaPension(person)?.claim_age;
  return claimed !== undefined && person.age > claimed;
}

/** What the Canada Pension Plan pays a month: now, or by the statement at 65. */
export function canadaPensionAmount(person: Person): number | undefined {
  const pension = canadaPension(person);
  return pension?.pension_paid_monthly ?? pension?.statement_at_65_monthly;
}

/** `person` with a CPP amount under the name it goes by: the simulator refuses one paid before it is claimed. */
function withCanadaPension(person: Person, monthly = canadaPensionAmount(person)): Person {
  if (monthly === undefined) return person;
  const paid = collectsCanadaPension(person);
  return changePension(person, "ca_cpp", {
    pension_paid_monthly: paid ? monthly : undefined,
    statement_at_65_monthly: paid ? undefined : monthly,
    // These go with one of the two.
    earnings_history: undefined,
    children_raised: undefined,
    ...(!paid && { post_retirement_paid_monthly: undefined }),
  });
}

/** Set the monthly CPP pension. Without one there is nothing to pay it on, so the pension goes. */
export function setCanadaPension(household: Household, index: number, monthly: number | undefined): Household {
  const person = household.people[index];
  if (monthly !== undefined) {
    const claimed = canadaPension(person) ? person : withPension(person, { program: "ca_cpp", claim_age: 65 });
    return updatePerson(household, index, withCanadaPension(claimed, monthly));
  }
  const others = (person.public_pensions ?? []).filter(({ program }) => program !== "ca_cpp");
  return updatePerson(household, index, { public_pensions: others.length > 0 ? others : undefined });
}

export function setCanadaPensionAge(household: Household, index: number, claim_age: number): Household {
  return updatePerson(household, index, withCanadaPension(changePension(household.people[index], "ca_cpp", { claim_age })));
}

export function setOldAgeSecurityAge(household: Household, index: number, claim_age: number): Household {
  const person = household.people[index];
  const claimed = oldAgeSecurity(person)
    ? changePension(person, "ca_oas", { claim_age })
    : withPension(person, { program: "ca_oas", claim_age });
  return updatePerson(household, index, claimed);
}

/** The most years someone can have lived anywhere since they were 18. */
export const adultYears = (age: number) => Math.max(0, age - 18);

export const yearsInCanada = ({ prior_residence }: Person) => prior_residence?.find(({ country }) => country === "CA")?.years;

export function setYearsInCanada(household: Household, index: number, years: number): Household {
  return updatePerson(household, index, withYearsInCanada(household.people[index], years));
}

function withYearsInCanada(person: Person, years: number): Person {
  const others = (person.prior_residence ?? []).filter(({ country }) => country !== "CA");
  return { ...person, prior_residence: [...others, { country: "CA", years }] };
}

/** `after` with the years in Canada of someone who has always lived there, or no more than they can have. */
function withAdultYears(before: Person, after: Person): Person {
  const years = yearsInCanada(before);
  const most = adultYears(after.age);
  return years !== undefined && (years === adultYears(before.age) || years > most) ? withYearsInCanada(after, most) : after;
}

/** Set an age, moving the birth year with it. */
export function setAge(household: Household, index: number, age: number): Household {
  const before = household.people[index];
  const older = withAdultYears(before, withInsuranceDates(before, { ...before, age }));
  // Only an amount changes its name with age.
  const pensioner = collectsCanadaPension(older) === collectsCanadaPension(before) ? older : withCanadaPension(older);
  return updatePerson(household, index, withBirth(pensioner, household.meta));
}

export function setBirthMonth(household: Household, index: number, month: number): Household {
  return updatePerson(household, index, withBirth(household.people[index], household.meta, month));
}

/** Set the first or last year. Ages are those at the start, so a new first year moves the birth years. */
export function setYears(household: Household, change: { start_year?: number; end_year?: number }): Household {
  const meta: Meta = { ...household.meta, ...change };
  if (meta.start_year === household.meta.start_year) return { ...household, meta };
  const month = monthOf(meta.start);
  if (month !== undefined) meta.start = `${meta.start_year}-${String(month).padStart(2, "0")}`;
  return { ...household, meta, people: household.people.map((person) => withBirth(person, meta)) };
}

/** Add a person, who lives where the first does. */
export function addPerson(household: Household): Household {
  const id = freeId(household, "person");
  const [first] = household.people;
  const country = countryOf(household, first) === "CA" ? "CA" : "US";
  const state = homeState(first);
  const person = newPerson(id, `Person ${household.people.length + 1}`, household.meta, country);
  if (state) person.residency = [{ state }];
  return { ...household, people: [...household.people, person] };
}

/** Remove a person, their marriage and the events that depend on them. */
export function removePerson(household: Household, index: number): Household {
  const person = household.people[index];
  const next = withoutUsesOf(household, idsIn(person));
  return setMarriages(
    { ...next, people: removeAt(next.people, index) },
    (next.relationships?.marriages ?? []).filter(({ spouses }) => !spouses.includes(person.id)),
  );
}

export function addItem<L extends keyof PersonLists>(
  household: Household,
  index: number,
  list: L,
  item: PersonLists[L],
): Household {
  const items = [...(household.people[index][list] ?? []), item];
  return updatePerson(household, index, { [list]: items } as Partial<Person>);
}

export function updateItem<L extends keyof PersonLists>(
  household: Household,
  index: number,
  list: L,
  position: number,
  change: Partial<PersonLists[L]>,
): Household {
  const items = (household.people[index][list] ?? []) as PersonLists[L][];
  const changed = replaceAt(items, position, merge(items[position], change));
  return updatePerson(household, index, { [list]: changed } as Partial<Person>);
}

/** Add a job, or the reason there cannot be one. */
export function addJob(household: Household, index: number): Household | string {
  const { id, name, age, retirement_age } = household.people[index];
  if (retirement_age < age)
    return `${name || "This person"} has already retired. To add a job, first raise “Retires at” to ${age} or more.`;
  const next = addItem(household, index, "jobs", newJob(freeId(household, `${id}_job`)));
  return updatePerson(next, index, withInsuranceDates(household.people[index], next.people[index]));
}

/** Add an account. A 401(k) goes with the first job that has none, or else is one from an old employer. */
export function addAccount(household: Household, index: number, kind: NewAccount): Household {
  if (kind === "rrsp" || kind === "tfsa" || kind === "rrif")
    return addItem(household, index, "accounts", { kind, country: "CA", balance: 10000 });
  if (kind === "hsa") return addItem(household, index, "accounts", { kind, coverage: "individual", balance: 2000 });
  if (kind !== "401k") return addItem(household, index, "accounts", { kind, balance: 10000 });
  const { jobs = [], accounts = [] } = household.people[index];
  const job = jobs.findIndex(
    ({ id, kind }) => kind !== "self_employed" && !accounts.some((account) => id !== undefined && account.job === id),
  );
  const next = addItem(household, index, "accounts", { kind, pretax_balance: 10000 });
  return job < 0 ? next : setPlanJob(next, index, accounts.length, job);
}

/** Say which job, by position, a 401(k) comes with. One from an old employer (undefined) takes no contributions. */
export function setPlanJob(household: Household, index: number, position: number, job: number | undefined): Household {
  if (job === undefined) {
    const left = updateItem(household, index, "accounts", position, NO_JOB);
    return updatePerson(left, index, withoutSavingsUsing(left.people[index], new Set()));
  }
  const person = household.people[index];
  const id = person.jobs?.[job].id ?? freeId(household, `${person.id}_job`);
  const starting = person.accounts?.[position].job === undefined;
  return updateItem(updateItem(household, index, "jobs", job, { id }), index, "accounts", position, {
    job: id,
    ...(starting && { pretax_contrib_pct: 6, match_tiers: [{ match_pct: 50, up_to_pay_pct: 6 }] }),
  });
}

/** What a 401(k) loses with its job; it keeps its balances. */
const NO_JOB: Partial<Account> = {
  job: undefined,
  pretax_contrib_pct: undefined,
  roth_contrib_pct: undefined,
  after_tax_contrib_pct: undefined,
  match_tiers: undefined,
};

/** The accounts that take a yearly contribution. */
export const takesContribution = ({ kind }: Account) => ["traditional_ira", "roth_ira", "hsa", "rrsp", "tfsa"].includes(kind);

/** The age an account stops taking contributions: an HSA with Medicare, and an RRSP when it has to be a RRIF. */
export const LAST_CONTRIBUTION: Record<string, number | undefined> = { hsa: 65, rrsp: 71 };

/** The age contributions stop at: retirement, since an IRA or an RRSP needs earnings, or the account's last age. */
const contributionEnd = ({ retirement_age }: Person, kind: string) =>
  Math.min(retirement_age, LAST_CONTRIBUTION[kind] ?? Infinity);

export const canContribute = (person: Person, account: Account) =>
  takesContribution(account) && contributionEnd(person, account.kind) > person.age;

/** What is put into an account each year: dollars, the most allowed ("limit"), or something only text can edit. */
export type Contribution = number | "limit" | "other" | undefined;

export function contributionTo(person: Person, account: Account): Contribution {
  const plans = (person.contribution_plans ?? []).filter((plan) => account.id !== undefined && plan.account === account.id);
  if (plans.length === 0) return undefined;
  const [{ account: _a, source: _s, until_age: _u, amount_annual, max_out, ...rest }] = plans;
  if (plans.length > 1 || Object.keys(rest).length > 0) return "other";
  return max_out ? "limit" : (amount_annual ?? "other");
}

/** Whether what is put into an account stops when the form would stop it. */
export function stopsAtRetirement(person: Person, account: Account): boolean {
  const plan = person.contribution_plans?.find((plan) => plan.account === account.id);
  return plan?.until_age === contributionEnd(person, account.kind);
}

export function setContribution(
  household: Household,
  index: number,
  position: number,
  contribution: number | "limit" | undefined,
): Household {
  const person = household.people[index];
  const { id = freeId(household, `${person.id}_account`), kind } = person.accounts?.[position] ?? { kind: "" };
  const plans = person.contribution_plans ?? [];
  const old = plans.find(({ account }) => account === id);
  const others = plans.filter((plan) => plan !== old);
  if (contribution === undefined)
    return updatePerson(household, index, { contribution_plans: others.length > 0 ? others : undefined });
  // Payroll contributions to an HSA are free of payroll tax too.
  const payroll = kind === "hsa" && person.jobs?.some((job) => job.kind !== "self_employed");
  const plan = merge(old ?? { account: id, source: payroll ? "payroll" : "bank", until_age: contributionEnd(person, kind) }, {
    amount_annual: contribution === "limit" ? undefined : contribution,
    max_out: contribution === "limit" ? true : undefined,
  });
  return updatePerson(updateItem(household, index, "accounts", position, { id }), index, {
    contribution_plans: old ? plans.map((item) => (item === old ? plan : item)) : [...plans, plan],
  });
}

/** Set a retirement age, moving the contributions that stop then. */
export function setRetirementAge(household: Household, index: number, retirement_age: number): Household {
  const before = household.people[index];
  const after = { ...before, retirement_age };
  const contribution_plans = before.contribution_plans?.map((plan) => {
    const kind = before.accounts?.find(({ id }) => id === plan.account)?.kind ?? "";
    return plan.until_age === contributionEnd(before, kind) ? { ...plan, until_age: contributionEnd(after, kind) } : plan;
  });
  return updatePerson(household, index, withInsuranceDates(before, { ...after, contribution_plans }));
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
    { kind: "health", premium_annual, coverage_amount: 1000000, coverage_end_age: MEDICARE_AGE - 1 },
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

const isLoan = ({ kind }: Debt) => kind === "car" || kind === "student";

/** The monthly payment that pays off `amount` in `months`, to the cent. */
function paymentFor(amount: number, rate_pct: number, months: number): number {
  const rate = rate_pct / 1200;
  const payment = rate === 0 ? amount / months : (amount * rate) / (1 - (1 + rate) ** -months);
  return Math.round(payment * 100) / 100;
}

/** What is owed on a loan and paid each month; undefined when only text can say how it is paid back. */
export function loanTerms(debt: Debt): { balance: number; payment_monthly: number } | undefined {
  const { original_amount: borrowed, rate_pct = 0, term_years, remaining_months } = debt;
  const { term_months = term_years && term_years * 12, origination, payments_made } = debt;
  const special = debt.in_deferment || (debt.repayment_plan ?? "standard") !== "standard" || debt.schedule === "statement";
  // Partly paid back, by an amount that only the simulator works out.
  const begun = origination !== undefined || payments_made !== undefined;
  const balance = debt.balance ?? (begun ? undefined : borrowed);
  if (!isLoan(debt) || special || balance === undefined) return undefined;
  const payment_monthly =
    debt.payment_monthly ??
    (remaining_months
      ? paymentFor(balance, rate_pct, remaining_months)
      : term_months
        ? paymentFor(borrowed ?? balance, rate_pct, term_months)
        : undefined);
  return payment_monthly === undefined ? undefined : { balance, payment_monthly };
}

/** A change to a loan the form edits. Its original terms go, since they could contradict the new ones. */
export function loanChange(debt: Debt, change: Partial<Debt>): Partial<Debt> {
  return {
    ...loanTerms(debt),
    original_amount: undefined,
    term_years: undefined,
    term_months: undefined,
    remaining_months: undefined,
    origination: undefined,
    payments_made: undefined,
    ...change,
  };
}

export function cardPayment(strategy: string): Partial<Debt> {
  return { payment_strategy: strategy, payment_monthly: strategy === "fixed" ? 150 : undefined };
}

/** The interest a debt gathers in a month. */
export const monthlyInterest = ({ balance = 0, rate_pct = 0 }: Debt) => (balance * rate_pct) / 1200;

/** Whether a card is paid so little that what is owed keeps growing. */
export const neverPaidOff = (debt: Debt) =>
  debt.kind === "credit_card" &&
  debt.payment_strategy === "fixed" &&
  (debt.balance ?? 0) > 0 &&
  (debt.payment_monthly ?? 0) <= monthlyInterest(debt);

/** The growth rates the form edits. */
export const RATES = {
  equity_return: "Investments",
  inflation: "Prices",
  wage_growth: "Pay",
  home_appreciation: "Home values",
  cash_yield: "Bank interest",
} as const;
export type Rate = keyof typeof RATES;

const averageOf = (rate: Rate) => `${rate === "equity_return" ? "equity" : rate}_mean_pct`;

const varies = (economy: Economy | undefined) => economy?.mode === "stochastic";

/** Whether the rates change from year to year, around the ones in the form. */
export const ratesVary = ({ economy }: Household) => varies(economy);

/** Whether the form can edit the growth rates: a named scenario or rates by year are left to text. */
export const canEditRates = ({ economy, meta }: Household) => !meta.scenario && economy?.mode !== "path";

/** The household's own rate, in percent a year; undefined for the usual one. */
export function ownRate({ economy }: Household, rate: Rate): number | undefined {
  const value = varies(economy) ? economy?.stochastic?.[averageOf(rate)] : economy?.[`${rate}_pct`];
  return typeof value === "number" ? value : undefined;
}

/** Set a growth rate, or go back to the usual one. */
export function setRate(household: Household, rate: Rate, percent: number | undefined): Household {
  const { economy = {} } = household;
  const orNothing = <T extends object>(fields: T) => (Object.keys(fields).length > 0 ? fields : undefined);
  const next = varies(economy)
    ? merge(economy, { stochastic: orNothing(merge(economy.stochastic ?? {}, { [averageOf(rate)]: percent })) })
    : merge(economy, { [`${rate}_pct`]: percent });
  return merge(household, { economy: orNothing(next) });
}

const RATE_FIELDS = new Set(["growth_pct", "raise_pct", "rent_growth_pct", "value_growth_pct", "interest_pct"]);

/** Whether any pay, account, home or cost has a growth rate of its own, which the household's does not change. */
export function hasOwnRates(value: unknown): boolean {
  if (Array.isArray(value)) return value.some(hasOwnRates);
  if (value === null || typeof value !== "object") return false;
  return Object.entries(value).some(
    ([field, item]) => (RATE_FIELDS.has(field) && typeof item === "number") || hasOwnRates(item),
  );
}

const holdsPay = ({ kind, reserve }: Account) => kind === "bank" && !reserve;

/** Whether the simulator can do without an account: pay and bills need a bank account. */
export function canRemoveAccount(person: Person, position: number): boolean {
  return (person.accounts ?? []).some((account, i) => i !== position && holdsPay(account));
}

/** The accounts, by position, that a person's spare cash can be invested in: brokerages, and the one it goes to. */
export function savingsChoices(person: Person): { position: number; account: Account }[] {
  return (person.accounts ?? []).flatMap((account, position) =>
    account.kind === "brokerage" || (account.id !== undefined && account.id === person.savings_policy?.sweep_to)
      ? [{ position, account }]
      : [],
  );
}

/** Invest what a person's bank accounts hold above `cash_floor` in the account at `position`; without one, stop. */
export function setSavings(
  household: Household,
  index: number,
  savings: { position: number; cash_floor: number } | undefined,
): Household {
  if (!savings) return updatePerson(household, index, { savings_policy: undefined });
  const { position, cash_floor } = savings;
  const person = household.people[index];
  const id = person.accounts?.[position].id ?? freeId(household, `${person.id}_account`);
  return updatePerson(updateItem(household, index, "accounts", position, { id }), index, {
    savings_policy: { ...person.savings_policy, cash_floor, sweep_to: id },
  });
}

/**
 * Remove an item and what depends on it. A removed job's 401(k) keeps its balance and stops its
 * contributions; a removed child's 529 plan keeps its balance and has no beneficiary.
 */
export function removeItem(household: Household, index: number, list: keyof PersonLists, position: number): Household {
  const items = (household.people[index][list] ?? []) as PersonLists[typeof list][];
  const next = updatePerson(household, index, { [list]: removeAt(items, position) } as Partial<Person>);
  const person = withInsuranceDates(household.people[index], next.people[index]);
  return withoutUsesOf(updatePerson(next, index, person), idsIn(items[position]));
}

/** Without the events, contributions and links to accounts that depend on any of `ids`, which are gone. */
export function withoutUsesOf(household: Household, ids: Set<string>): Household {
  const next = withoutEventsNaming(household, ids);
  return { ...next, people: next.people.map((person) => withoutSavingsUsing(withoutLinksTo(person, ids), ids)) };
}

function withoutLinksTo(person: Person, ids: Set<string>): Person {
  const gone = (id: unknown) => typeof id === "string" && ids.has(id);
  if (!person.accounts?.some(({ job, beneficiary }) => gone(job) || gone(beneficiary))) return person;
  const accounts = person.accounts.map((account) => {
    if (gone(account.beneficiary)) return merge(account, { beneficiary: undefined });
    return gone(account.job) ? merge(account, NO_JOB) : account;
  });
  return { ...person, accounts };
}

/** Without the contributions that have lost their account, or the job or business that paid them. */
function withoutSavingsUsing(person: Person, ids: Set<string>): Person {
  const { contribution_plans: plans, savings_policy: policy, jobs = [], accounts = [] } = person;
  const change: Partial<Person> = {};
  if (plans) {
    const hasBusiness = jobs.some(({ kind }) => kind === "self_employed");
    const hasPayroll = jobs.some(({ kind }) => kind !== "self_employed");
    const kept = plans.filter(({ account, profit_pct, source }) => {
      if (ids.has(account) || (profit_pct !== undefined && !hasBusiness) || (source === "payroll" && !hasPayroll))
        return false;
      const target = accounts.find(({ id }) => id === account);
      return !(target?.kind === "401k" && target.job === undefined);
    });
    if (kept.length < plans.length) change.contribution_plans = kept.length > 0 ? kept : undefined;
  }
  if (policy && ids.has(policy.sweep_to)) change.savings_policy = undefined;
  else if (policy?.source_bank !== undefined && ids.has(policy.source_bank))
    change.savings_policy = merge(policy, { source_bank: undefined });
  return Object.keys(change).length > 0 ? merge(person, change) : person;
}

export function areMarried(household: Household, a: string, b: string): boolean {
  return (household.relationships?.marriages ?? []).some(({ spouses }) => spouses.includes(a) && spouses.includes(b));
}

export function setMarried(household: Household, a: string, b: string, married: boolean): Household {
  const others = (household.relationships?.marriages ?? []).filter(
    ({ spouses }) => !(spouses.includes(a) && spouses.includes(b)),
  );
  return setMarriages(household, married ? [...others, { spouses: [a, b] }] : others);
}

function setMarriages(household: Household, marriages: Marriage[]): Household {
  const relationships = merge(household.relationships ?? {}, { marriages: marriages.length > 0 ? marriages : undefined });
  return merge(household, { relationships: Object.keys(relationships).length > 0 ? relationships : undefined });
}

/** Give every job, home and rental an id, so that an event can name it. */
function withIds(household: Household): Household {
  let next = household;
  household.people.forEach((person, index) => {
    for (const list of ["jobs", "housing"] as const) {
      (person[list] ?? []).forEach((item, position) => {
        // Only a 401(k) or an employee's job can be named; a business has no use for an id.
        if (item.id === undefined && item.kind !== "self_employed")
          next = updateItem(next, index, list, position, { id: freeId(next, `${person.id}_${list === "jobs" ? "job" : "home"}`) });
      });
    }
  });
  return next;
}

export interface Named {
  id: string;
  label: string;
}

/** The homes or rentals an event can end: the ones people have, and the ones earlier events bring. */
export function housingChoices(household: Household, kind: "home" | "rental"): Named[] {
  const owned = household.people.flatMap((person) => person.housing ?? []);
  const planned = (household.events ?? []).flatMap(({ home, rental }) =>
    [home, rental].filter((item): item is Housing => typeof item === "object" && item !== null),
  );
  return [...owned, ...planned].flatMap((item) =>
    item.kind === kind && item.id !== undefined ? [{ id: item.id, label: item.name ?? item.id }] : [],
  );
}

export function jobChoices(person: Person | undefined): Named[] {
  return (person?.jobs ?? []).flatMap((job) =>
    job.id !== undefined && job.kind !== "self_employed" ? [{ id: job.id, label: job.company ?? job.id }] : [],
  );
}

/** Events the form can add and edit. The rest are shown, and edited as text. */
export const EVENT_ACTIONS = {
  one_time_expense: "One-time expense",
  recurring_expense: "Yearly expense",
  change_spending: "Spending changes",
  change_job: "Salary changes or job ends",
  buy_home: "Buy a home",
  sell_home: "Sell a home",
  start_rental: "Start renting",
  end_rental: "Stop renting",
  move: "Move to another state",
} as const;
export type EventAction = keyof typeof EVENT_ACTIONS;

/** The events to offer: the only move in the form is to another state. */
export function eventChoices(household: Household): Partial<typeof EVENT_ACTIONS> {
  const { move: _, ...others } = EVENT_ACTIONS;
  return householdCountry(household) === "CA" ? others : EVENT_ACTIONS;
}

/** The year an event happens; undefined when that cannot be told. */
function eventYear(household: Household, event: LifeEvent, seen: LifeEvent[] = []): number | undefined {
  const { year, age, relative } = event.at;
  if (year !== undefined) return year;
  if (age !== undefined) {
    const person = household.people.find(({ id }) => id === event.person);
    return person && household.meta.start_year + Math.ceil(age - person.age);
  }
  const other = household.events?.find(({ id }) => id !== undefined && id === relative?.after);
  if (!other || seen.includes(other)) return undefined;
  const from = eventYear(household, other, [...seen, event]);
  return from === undefined ? undefined : from + Math.ceil(relative?.years ?? 0);
}

/** Five years after the start, or after the event that brings the home or rental `id`. */
function yearToEnd(household: Household, id: string): number {
  const bringsIt = ({ home, rental }: LifeEvent) =>
    [home, rental].some((item) => typeof item === "object" && item?.id === id);
  const source = household.events?.find(bringsIt);
  return ((source && eventYear(household, source)) ?? household.meta.start_year) + 5;
}

/** The household with a new event, or the reason there cannot be one. */
export function addEvent(original: Household, action: EventAction, defaultState: string): Household | string {
  const household = withIds(original);
  const { people, meta } = household;
  const worker = people.find((person) => jobChoices(person).length > 0);
  const homes = housingChoices(household, "home");
  const rentals = housingChoices(household, "rental");
  if (action === "change_job" && !worker) return "Add a job first.";
  if (action === "sell_home" && homes.length === 0) return "Add a home first.";
  if (action === "end_rental" && rentals.length === 0) return "Add a rental first.";

  const details: Record<EventAction, () => Partial<LifeEvent>> = {
    one_time_expense: () => ({ amount: 10000 }),
    recurring_expense: () => ({ amount_annual: 5000 }),
    change_spending: () => ({ change_pct: -10 }),
    change_job: () => {
      const job = jobChoices(worker)[0].id;
      const { salary_annual = 0 } = worker?.jobs?.find(({ id }) => id === job) ?? {};
      return { person: worker?.id, job, salary_annual };
    },
    buy_home: () => ({
      home: {
        kind: "home",
        id: freeId(household, "home"),
        name: "New home",
        purchase_price: 300000,
        mortgage: { original_amount: 240000, rate_pct: 6, term_years: 30 },
        expenses: newHomeExpenses(),
      },
      down_payment: 60000,
    }),
    sell_home: () => ({ home: homes[0].id, at: { year: yearToEnd(household, homes[0].id) } }),
    start_rental: () => ({ rental: newRental(freeId(household, "rental")) }),
    end_rental: () => ({ rental: rentals[0].id, at: { year: yearToEnd(household, rentals[0].id) } }),
    move: () => ({ state: defaultState }),
  };
  const event: LifeEvent = {
    id: freeId(household, "event"),
    at: { year: meta.start_year + 5 },
    person: people[0].id,
    action,
    ...details[action](),
  };
  return { ...household, events: [...(household.events ?? []), event] };
}

export function updateEvent(household: Household, position: number, change: Partial<LifeEvent>): Household {
  const events = household.events ?? [];
  return { ...household, events: replaceAt(events, position, merge(events[position], change)) };
}

/** Remove an event and the events that depend on it: timed after it, or about a home it buys. */
export function removeEvent(household: Household, position: number): Household {
  const events = household.events ?? [];
  return withoutEventsNaming(setEvents(household, removeAt(events, position)), idsIn(events[position]));
}

function setEvents(household: Household, events: LifeEvent[]): Household {
  return merge(household, { events: events.length > 0 ? events : undefined });
}

/** Without the events that name any of `ids`, or anything that those events would have brought. */
function withoutEventsNaming(household: Household, ids: Set<string>): Household {
  const gone = new Set(ids);
  let kept = household.events ?? [];
  for (;;) {
    const dropped = kept.filter((event) => namesAny(event, gone));
    if (dropped.length === 0) return household.events ? setEvents(household, kept) : household;
    idsIn(dropped, gone);
    kept = kept.filter((event) => !dropped.includes(event));
  }
}

/** Fields of an event that hold prose or something's own id, not a reference. */
const NOT_REFERENCES = new Set(["id", "name", "action", "kind", "company"]);

function namesAny(value: unknown, ids: Set<string>): boolean {
  if (typeof value === "string") return ids.has(value);
  if (Array.isArray(value)) return value.some((item) => namesAny(item, ids));
  if (value === null || typeof value !== "object") return false;
  return Object.entries(value).some(([field, item]) => !NOT_REFERENCES.has(field) && namesAny(item, ids));
}
