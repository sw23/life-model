import { addItem, freeId, idsIn, merge, removeAt, replaceAt, updateItem, updatePerson } from "./base.ts";
import {
  accountKind,
  type Country,
  COUNTRY_CODES,
  countryOf,
  DEFAULT_COUNTRY,
  followed,
  formOf,
  isCountry,
  placeOf,
  residencyIn,
  termsIn,
} from "./countries/index.ts";
import type {
  Account,
  Child,
  Debt,
  Economy,
  Household,
  Housing,
  Job,
  LifeEvent,
  Marriage,
  Meta,
  Mortgage,
  Person,
  PersonLists,
} from "./types";
import { diedIn, withoutTaxesOf, withoutYearOf } from "./yearToDate.ts";

export { addItem, freeId, idsIn, merge, updateItem, updatePerson };

/** Edits to a household. Each returns a new one and leaves its argument alone. */

// The amounts below are picked so that a new household can afford any one of the things it can add.

export function newHousehold(startYear: number, country: Country = DEFAULT_COUNTRY): Household {
  const meta: Meta = { name: "My household", start_year: startYear, end_year: startYear + 50 };
  if (country !== DEFAULT_COUNTRY) meta.default_country = country;
  return { spec_version: 2, meta, people: [newPerson("person_1", "Alex", meta, country)] };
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
    ...termsIn(meta, country, age),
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

export function newChild(household: Household, country: string = DEFAULT_COUNTRY): Child {
  const child = { id: freeId(household, "child"), name: "Child", birth_year: household.meta.start_year };
  return { ...child, ...formOf(country)?.childCosts };
}

/** Debts the form can add, and the only kinds it edits. */
export const NEW_DEBTS = { car: "Car loan", student: "Student loan", credit_card: "Credit card" } as const;

export const isEditableDebt = (kind: string): kind is keyof typeof NEW_DEBTS => Object.hasOwn(NEW_DEBTS, kind);

export function newDebt(household: Household, kind: keyof typeof NEW_DEBTS): Debt {
  const id = freeId(household, "debt");
  if (kind === "car") return { kind, id, name: "Car", balance: 15000, rate_pct: 7, payment_monthly: 350 };
  if (kind === "student") return { kind, id, school: "School", balance: 25000, rate_pct: 6, payment_monthly: 280 };
  const card = { balance: 2000, credit_limit: 10000, rate_pct: 22 };
  return { kind, id, name: "Credit card", ...card, ...cardPayment("fixed") };
}

/** The state, province or the like that a person lives in throughout: "" when they give none, or undefined when a list of
 * regions cannot say where they live (they move, or live in a country the form does not know). */
export function homeRegion(household: Household, person: Person): string | undefined {
  const field = formOf(countryOf(household, person))?.region.field;
  const [first = {}, ...moves] = person.residency ?? [];
  const others = Object.keys(first).filter((key) => key !== "country" && key !== field);
  return field === undefined || moves.length > 0 || others.length > 0 ? undefined : (placeOf(first).region ?? "");
}

/** Set the region someone lives in, and that of a spouse who lives in the same one. */
export function setHomeRegion(household: Household, index: number, region: string): Household {
  const { meta, people } = household;
  const chosen = people[index];
  const country = countryOf(household, chosen);
  const together = (person: Person) =>
    person === chosen ||
    (areMarried(household, person.id, chosen.id) &&
      countryOf(household, person) === country &&
      homeRegion(household, person) === homeRegion(household, chosen));
  const residency = residencyIn(meta, country, region);
  return { ...household, people: people.map((person) => (together(person) ? merge(person, { residency }) : person)) };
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
  return { ...person, birth: birthFor(meta, person.age, month) };
}

/** Set an age, moving the birth year with it. */
export function setAge(household: Household, index: number, age: number): Household {
  const before = household.people[index];
  return updatePerson(household, index, followed(before, withBirth({ ...before, age }, household.meta)));
}

export function setBirthMonth(household: Household, index: number, month: number): Household {
  const before = household.people[index];
  return updatePerson(household, index, followed(before, withBirth(before, household.meta, month)));
}

/** Set the first or last year. Ages are those at the start, so a new first year moves the birth years. */
export function setYears(household: Household, change: { start_year?: number; end_year?: number }): Household {
  const meta: Meta = { ...household.meta, ...change };
  if (meta.start_year === household.meta.start_year) return { ...household, meta };
  const month = monthOf(meta.start);
  if (month !== undefined) meta.start = `${meta.start_year}-${String(month).padStart(2, "0")}`;
  const moved = diedIn(household, meta.start_year);
  return { ...moved, meta, people: household.people.map((person) => followed(person, withBirth(person, meta))) };
}

/** Add a person, who lives where the first does. */
export function addPerson(household: Household): Household {
  const id = freeId(household, "person");
  const [first] = household.people;
  const country = countryOf(household, first);
  const region = homeRegion(household, first);
  const person = newPerson(id, `Person ${household.people.length + 1}`, household.meta, isCountry(country) ? country : DEFAULT_COUNTRY);
  if (region) person.residency = residencyIn(household.meta, country, region);
  return { ...household, people: [...household.people, person] };
}

/** Remove a person, their marriage and the events that depend on them. */
export function removePerson(household: Household, index: number): Household {
  const person = household.people[index];
  const next = withoutUsesOf(withoutRecordsOf(household, person.id), idsIn(person));
  return setMarriages(
    { ...next, people: removeAt(next.people, index) },
    (next.relationships?.marriages ?? []).filter(({ spouses }) => !spouses.includes(person.id)),
  );
}

/** Without what a country's block of the household says of a person, such as a home they sold: `{person: id, ...}` items. */
function withoutRecordsOf(household: Household, id: string): Household {
  const change: Partial<Household> = {};
  for (const field of new Set(COUNTRY_CODES.flatMap((code) => formOf(code)?.fields ?? []))) {
    const block = household[field];
    if (typeof block !== "object" || block === null) continue;
    const kept = Object.entries(block).flatMap(([name, records]) => {
      if (!Array.isArray(records)) return [[name, records]];
      const others = records.filter((record) => record?.person !== id);
      return others.length > 0 || records.length === 0 ? [[name, others]] : [];
    });
    change[field] = kept.length > 0 ? Object.fromEntries(kept) : undefined;
  }
  return merge(household, change);
}

/** Add a job, or the reason there cannot be one. */
export function addJob(household: Household, index: number): Household | string {
  const { id, name, age, retirement_age } = household.people[index];
  if (retirement_age < age)
    return `${name || "This person"} has already retired. To add a job, first raise “Retires at” to ${age} or more.`;
  const next = addItem(household, index, "jobs", newJob(freeId(household, `${id}_job`)));
  return updatePerson(next, index, followed(household.people[index], next.people[index]));
}

/** Add an account. An employer's plan goes with the first job that has none, or else is one from an old employer. */
export function addAccount(household: Household, index: number, kind: string): Household {
  const { start, plan } = accountKind(kind) ?? {};
  const next = addItem(household, index, "accounts", { kind, ...start });
  const { jobs = [], accounts = [] } = household.people[index];
  const job = plan
    ? jobs.findIndex(({ id, kind }) => kind !== "self_employed" && !accounts.some((account) => id !== undefined && account.job === id))
    : -1;
  return job < 0 ? next : setPlanJob(next, index, accounts.length, job);
}

/** Say which job, by position, an employer's plan comes with. One from an old employer (undefined) takes no contributions. */
export function setPlanJob(household: Household, index: number, position: number, job: number | undefined): Household {
  if (job === undefined) {
    const left = updateItem(household, index, "accounts", position, NO_JOB);
    return updatePerson(left, index, withoutSavingsUsing(left.people[index], new Set()));
  }
  const person = household.people[index];
  const id = person.jobs?.[job].id ?? freeId(household, `${person.id}_job`);
  const account = person.accounts?.[position];
  const starting = account && account.job === undefined;
  return updateItem(updateItem(household, index, "jobs", job, { id }), index, "accounts", position, {
    job: id,
    ...(starting && accountKind(account.kind)?.plan),
  });
}

/** What an employer's plan loses with its job; it keeps its balances. */
const NO_JOB: Partial<Account> = {
  job: undefined,
  pretax_contrib_pct: undefined,
  roth_contrib_pct: undefined,
  after_tax_contrib_pct: undefined,
  match_tiers: undefined,
};

/** The accounts that take a yearly contribution. */
export const takesContribution = ({ kind }: Account) => accountKind(kind)?.yearly !== undefined;

/** The age contributions stop at: retirement, since most need earnings, or the last age the account takes them. */
const contributionEnd = ({ retirement_age }: Person, kind: string) =>
  Math.min(retirement_age, accountKind(kind)?.yearly?.until ?? Infinity);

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
  const payroll = accountKind(kind)?.yearly?.payroll && person.jobs?.some((job) => job.kind !== "self_employed");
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
  return updatePerson(household, index, followed(before, { ...after, contribution_plans }));
}

const isLoan = ({ kind }: Debt) => kind === "car" || kind === "student";

/** The monthly payment that pays off `amount` in `months`, to the cent. */
function paymentFor(amount: number, rate_pct: number, months: number): number {
  const rate = rate_pct / 1200;
  const payment = rate === 0 ? amount / months : (amount * rate) / (1 - (1 + rate) ** -months);
  return Math.round(payment * 100) / 100;
}

/** What is owed on a loan or a mortgage; undefined when it is partly paid back, by an amount that only the simulator
 * works out. */
export function owedOn({ balance, original_amount, origination, payments_made }: Debt | Mortgage): number | undefined {
  const begun = origination !== undefined || payments_made !== undefined;
  return balance ?? (begun ? undefined : original_amount);
}

const homeIn = ({ home }: LifeEvent): Partial<Housing> => (typeof home === "object" ? home : {});

/** Whether a purchase takes its down payment and loan from what the bank holds by then, which only text can edit. */
export const paidFromBank = ({ cash_funding }: LifeEvent) => cash_funding !== undefined;

/** What is paid down on the home that an event buys: the price less the loan when the event does not say. Undefined when only
 * the simulator can work it out. */
export function downPayment(event: LifeEvent): number | undefined {
  const { purchase_price = 0, mortgage } = homeIn(event);
  if (event.down_payment !== undefined || paidFromBank(event)) return event.down_payment;
  const owed = mortgage ? owedOn(mortgage) : 0;
  return owed === undefined ? undefined : Math.max(0, purchase_price - owed);
}

/**
 * The change to a purchase that a new price or down payment makes. The loan is whatever the down payment does not cover, on
 * `terms` when there was none. A home bought without a loan, by an event that does not say what is paid, stays without.
 */
export function financed(
  event: LifeEvent,
  change: { purchase_price?: number; down_payment?: number },
  terms: Mortgage,
): Partial<LifeEvent> {
  const home = homeIn(event) as Housing;
  const { purchase_price: price = 0 } = { ...home, ...change };
  const inFull = event.down_payment === undefined && !paidFromBank(event) && home.mortgage === undefined;
  const down_payment = change.down_payment ?? (inFull ? price : downPayment(event));
  if (down_payment === undefined) return { home: { ...home, purchase_price: price } };
  const loan = Math.max(0, price - down_payment);
  const mortgage = loan > 0 ? newLoan(home.mortgage ?? terms, loan) : undefined;
  return { down_payment, home: merge(home, { purchase_price: price, mortgage }) };
}

/** A loan of `original_amount` on the terms of another, without those that another amount contradicts. */
function newLoan(terms: Mortgage, original_amount: number): Mortgage {
  const { balance: _b, origination: _o, payments_made: _m, payment_monthly, remaining_months, ...rest } = terms;
  const hasTerm = rest.term_years !== undefined || rest.term_months !== undefined;
  const term = remaining_months !== undefined ? { term_months: remaining_months } : { payment_monthly };
  return merge(rest as Mortgage, { original_amount, ...(!hasTerm && term) });
}

/** What is owed on a loan and paid each month; undefined when only text can say how it is paid back. */
export function loanTerms(debt: Debt): { balance: number; payment_monthly: number } | undefined {
  const { original_amount: borrowed, rate_pct = 0, term_years, remaining_months } = debt;
  const { term_months = term_years && term_years * 12 } = debt;
  const special = debt.in_deferment || (debt.repayment_plan ?? "standard") !== "standard" || debt.schedule === "statement";
  const balance = owedOn(debt);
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

/** The usual growth rates, in percent a year. */
export type UsualRates = Partial<Record<Rate, number>>;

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

/**
 * How many times as high prices are in `year` as at the start; undefined when they do not grow by one rate that the form
 * knows.
 */
export function priceGrowth(household: Household, year: number, usual: UsualRates): number | undefined {
  const rate = ownRate(household, "inflation") ?? usual.inflation;
  if (!canEditRates(household) || rate === undefined) return undefined;
  return (1 + rate / 100) ** Math.max(0, year - household.meta.start_year);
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
  const followedPay = followed(household.people[index], next.people[index]);
  const person = list === "jobs" ? withoutTaxesOf(followedPay, items[position] as Job) : followedPay;
  return withoutUsesOf(updatePerson(next, index, person), idsIn(items[position]));
}

/** Without the events, contributions and links to accounts that depend on any of `ids`, which are gone. */
export function withoutUsesOf(household: Household, ids: Set<string>): Household {
  const next = withoutEventsNaming(household, ids);
  const people = next.people.map((person) => withoutSavingsUsing(withoutLinksTo(person, ids), ids));
  return withoutYearOf({ ...next, people }, ids);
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
      return !(target && accountKind(target.kind)?.plan && target.job === undefined);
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
        // Only an employee's job can be named; a business has no use for an id.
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
  move: "Move",
} as const;
export type EventAction = keyof typeof EVENT_ACTIONS;

/** The regions that can be simulated, by country. */
export type Regions = Record<string, string[] | undefined>;

/** The events to offer. The only move in the form is to another region of the first person's country, if it has one. */
export function eventChoices(household: Household, regions: Regions): Partial<Record<EventAction, string>> {
  const { move: _, ...others } = EVENT_ACTIONS;
  const country = countryOf(household, household.people[0]);
  const form = formOf(country);
  return form && (regions[country]?.length ?? 0) > 1 ? { ...others, move: `Move to another ${form.region.name}` } : others;
}

/** The year an event happens; undefined when that cannot be told. */
export function eventYear(household: Household, event: LifeEvent, seen: LifeEvent[] = []): number | undefined {
  const { year, age, relative } = event.at;
  if (year !== undefined) return year;
  if (age !== undefined) {
    const person = household.people.find(({ id }) => id === (event.at.person ?? event.person));
    if (!person) return undefined;
    const born = Number(person.birth?.slice(0, 4) ?? household.meta.start_year - person.age);
    return born + Math.ceil(age);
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

/**
 * What the job that `event` changes would pay in that year without it: today's salary, or that of an event in between,
 * with each year's raise. Where the household's growth of pay is not one rate, the raises are the usual ones.
 */
export function salaryAt(household: Household, event: LifeEvent, usual: UsualRates): number {
  const { people, events = [], meta } = household;
  const job = people.flatMap(({ jobs = [] }) => jobs).find(({ id }) => id !== undefined && id === event.job);
  const yearly = job?.raise_pct === "economy" ? (ownRate(household, "wage_growth") ?? usual.wage_growth) : job?.raise_pct;
  const raises = new Map((job?.raises ?? []) as [number, number][]);
  const changes = events.filter((other) => other !== event && other.job === event.job && other.salary_annual !== undefined);
  const last = eventYear(household, event) ?? meta.start_year;
  let salary = job?.salary_annual ?? 0;
  for (let year = meta.start_year; year < last; year++) {
    salary = changes.find((change) => eventYear(household, change) === year)?.salary_annual ?? salary;
    salary *= 1 + (raises.get(year + 1) ?? Number(yearly ?? 0)) / 100;
  }
  return Math.round(salary);
}

/** The household with a new event, or the reason there cannot be one. */
export function addEvent(
  original: Household,
  action: EventAction,
  regions: Regions,
  usual: UsualRates = {},
): Household | string {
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
    change_job: () => ({ person: worker?.id, job: jobChoices(worker)[0].id }),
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
    move: () => {
      const country = countryOf(household, people[0]);
      const to = regions[country]?.find((region) => region !== homeRegion(household, people[0]));
      return residencyIn(meta, country, to)?.[0] ?? {};
    },
  };
  const event: LifeEvent = {
    id: freeId(household, "event"),
    at: { year: meta.start_year + 5 },
    person: people[0].id,
    action,
    ...details[action](),
  };
  if (action === "change_job") event.salary_annual = salaryAt(household, event, usual);
  return { ...household, events: [...(household.events ?? []), event] };
}

export function updateEvent(household: Household, position: number, change: Partial<LifeEvent>): Household {
  const events = household.events ?? [];
  return { ...household, events: replaceAt(events, position, merge(events[position], change)) };
}

/**
 * `next`, an edit of `before`, with each new salary that nobody has entered kept at what the job would pay: one that was
 * that before the edit, and that the edit leaves alone. `isSet` tells an event whose salary the edit gives, though it is
 * the same as before.
 */
export function followPay(
  before: Household,
  next: Household,
  usual: UsualRates,
  isSet: (event: LifeEvent) => boolean = () => false,
): Household {
  const [earlier = [], events = []] = [before.events, next.events];
  const sameEvent = (event: LifeEvent, position: number) =>
    event.id !== undefined
      ? earlier.find(({ id }) => id === event.id)
      : earlier.length === events.length
        ? earlier[position]
        : undefined;
  const follows = events.flatMap((event, position) => {
    const was = sameEvent(event, position);
    const unchanged = event.salary_annual !== undefined && was?.salary_annual === event.salary_annual && !isSet(event);
    return unchanged && event.action === "change_job" && was.salary_annual === salaryAt(before, was, usual) ? [position] : [];
  });
  const yearOf = (position: number) => eventYear(next, events[position]) ?? Infinity;
  let household = next;
  // What a job pays depends on the events before.
  for (const position of follows.sort((one, other) => yearOf(one) - yearOf(other))) {
    const event = household.events?.[position] as LifeEvent;
    const salary_annual = salaryAt(household, event, usual);
    if (salary_annual !== event.salary_annual) household = updateEvent(household, position, { salary_annual });
  }
  return household;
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
