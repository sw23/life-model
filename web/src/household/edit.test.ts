import { describe, expect, it } from "vitest";
import { accountChoices, countryOf, householdCountry } from "./countries";
import {
  canadaPension,
  setCanadaPension,
  setCanadaPensionAge,
  setOldAgeSecurityAge,
  setYearsInCanada,
  yearsInCanada,
} from "./countries/ca";
import {
  lacksBenefit,
  medicalCosts,
  needsInsurance,
  ownInsurance,
  payrollPremium,
  setBenefit,
  setMarketplace,
  setMedicalCosts,
  setMedicare,
  setOwnInsurance,
  setPayrollPremium,
  socialSecurity,
} from "./countries/us";
import {
  addAccount,
  addEvent,
  addItem,
  addJob,
  addPerson,
  areMarried,
  canContribute,
  canRemoveAccount,
  contributionTo,
  EVENT_ACTIONS,
  eventChoices,
  downPayment,
  eventYear,
  financed,
  followPay,
  type EventAction,
  freeId,
  homeRegion,
  housingChoices,
  loanChange,
  loanTerms,
  merge,
  neverPaidOff,
  newHome,
  newChild,
  newHousehold,
  newJob,
  newRental,
  owedOn,
  ownRate,
  removeEvent,
  removeItem,
  removePerson,
  salaryAt,
  savingsChoices,
  setAge,
  setBirthMonth,
  setContribution,
  setHomeRegion,
  setMarried,
  setPlanJob,
  setRate,
  setRetirementAge,
  setSavings,
  setYears,
  updateEvent,
  updateItem,
  updatePerson,
} from "./edit";
import { setCountry } from "./country";
import type { Household, Housing, LifeEvent, Mortgage, Residence } from "./types";

const REGIONS = { US: ["CA", "NY"], CA: ["ON"] };

const couple: Household = {
  spec_version: 2,
  meta: { name: "Test", start_year: 2026 },
  people: [
    {
      id: "john",
      name: "John",
      age: 44,
      birth: "1981-06",
      retirement_age: 60,
      jobs: [{ id: "john_job", company: "A", salary_annual: 1 }],
      accounts: [
        { kind: "401k", job: "john_job", pretax_balance: 5, pretax_contrib_pct: 10, match_tiers: [{ match_pct: 50, up_to_pay_pct: 6 }] },
        { kind: "bank", id: "john_bank", balance: 7 },
      ],
    },
    { id: "jane", name: "Jane", age: 45, retirement_age: 60 },
  ],
  relationships: { marriages: [{ spouses: ["john", "jane"] }] },
  events: [
    { id: "raise", person: "john", action: "change_job", job: "john_job", at: { year: 2030 } },
    { id: "later", person: "jane", action: "claim_social_security", at: { relative: { after: "raise", years: 1 } } },
    { id: "trip", person: "jane", name: "john", action: "one_time_expense", at: { year: 2030 } },
    { id: "save", person: "jane", action: "contribute", account: "john_bank", at: { year: 2030 } },
  ],
};
const eventIds = (household: Household) => (household.events ?? []).map(({ id }) => id);

describe("household edits", () => {
  it("moves the birth year with the age", () => {
    expect(setAge(couple, 0, 50).people[0]).toMatchObject({ age: 50, birth: "1975-06" });
    expect(setAge(couple, 1, 50).people[1]).not.toHaveProperty("birth");
  });

  it("keeps ages when the first year or a birth month changes", () => {
    expect(setYears(couple, { start_year: 2030 }).people[0]).toMatchObject({ age: 44, birth: "1985-06" });
    expect(setYears(couple, { end_year: 2060 }).people).toBe(couple.people);
    expect(setBirthMonth(couple, 0, 1).people[0].birth).toBe("1982-01"); // 44 on the first day
    const july = { ...couple, meta: { ...couple.meta, start: "2026-07" } };
    expect(setBirthMonth(july, 0, 7).people[0].birth).toBe("1982-07");
    expect(setBirthMonth(july, 0, 8).people[0].birth).toBe("1981-08");
    expect(setYears(july, { start_year: 2027 }).meta.start).toBe("2027-07");
  });

  it("invests spare cash in an account, giving it an id, until the account is removed", () => {
    let household = addItem(couple, 0, "accounts", { kind: "brokerage", balance: 1 });
    expect(savingsChoices(household.people[0]).map(({ position }) => position)).toEqual([2]);
    household = setSavings(household, 0, { position: 2, cash_floor: 5 });
    const { accounts, savings_policy } = household.people[0];
    expect(savings_policy).toEqual({ cash_floor: 5, sweep_to: accounts?.[2].id });
    expect(accounts?.[2].id).toBeTypeOf("string");
    expect(removeItem(household, 0, "accounts", 2).people[0]).not.toHaveProperty("savings_policy");
    expect(setSavings(household, 0, undefined).people[0]).not.toHaveProperty("savings_policy");
  });

  it("removes the contributions that a removed job or account leaves without a source or target", () => {
    const plans = [
      { account: "john_401k", source: "payroll", pay_pct: 5 },
      { account: "john_bank", source: "bank", amount_annual: 5 },
    ];
    const accounts = couple.people[0].accounts?.map((account, i) => (i === 0 ? { ...account, id: "john_401k" } : account));
    const [john, jane] = couple.people;
    const household = { ...couple, people: [{ ...john, accounts, contribution_plans: plans }, jane] };
    expect(removeItem(household, 0, "jobs", 0).people[0].contribution_plans).toEqual([plans[1]]);
    expect(removeItem(household, 0, "accounts", 1).people[0].contribution_plans).toEqual([plans[0]]);
  });

  it("adds a 401(k) to the first job without one, then as an old employer's", () => {
    const start = newHousehold(2026);
    const once = addAccount(start, 0, "401k");
    expect(once.people[0].accounts?.[2]).toMatchObject({ job: "person_1_job_1", pretax_contrib_pct: 6 });
    expect(addAccount(once, 0, "401k").people[0].accounts?.[3]).toEqual({ kind: "401k", pretax_balance: 10000 });
    const left = setPlanJob(once, 0, 2, undefined);
    expect(left.people[0].accounts?.[2]).toEqual({ kind: "401k", pretax_balance: 10000 });
    expect(setPlanJob(left, 0, 2, 0)).toEqual(once);
  });

  it("keeps the terms of a 401(k) that moves to another job", () => {
    const household = setPlanJob(addItem(couple, 0, "jobs", { company: "B", salary_annual: 1 }), 0, 0, 1);
    const [plan] = household.people[0].accounts ?? [];
    expect(plan).toMatchObject({ job: household.people[0].jobs?.[1].id, pretax_contrib_pct: 10 });
    expect(plan.job).toBeTypeOf("string");
  });

  it("sets, changes and clears a yearly contribution that stops at retirement", () => {
    const start = addAccount(newHousehold(2026), 0, "roth_ira");
    const at = (household: Household) => contributionTo(household.people[0], household.people[0].accounts![2]);
    let household = setContribution(start, 0, 2, 3000);
    expect(at(household)).toBe(3000);
    expect(household.people[0].contribution_plans).toMatchObject([{ source: "bank", until_age: 65 }]);
    household = setRetirementAge(household, 0, 60);
    household = setContribution(household, 0, 2, "limit");
    expect(at(household)).toBe("limit");
    expect(household.people[0].contribution_plans).toMatchObject([{ until_age: 60, max_out: true }]);
    expect(household.people[0].contribution_plans?.[0]).not.toHaveProperty("amount_annual");
    expect(setContribution(household, 0, 2, undefined).people[0]).not.toHaveProperty("contribution_plans");
  });

  it("pays into an HSA from payroll, until 65 at the latest", () => {
    const start = setRetirementAge(addAccount(newHousehold(2026), 0, "hsa"), 0, 70);
    const household = setContribution(start, 0, 2, 2000);
    expect(household.people[0].contribution_plans).toMatchObject([{ source: "payroll", until_age: 65 }]);
    expect(setRetirementAge(household, 0, 62).people[0].contribution_plans).toMatchObject([{ until_age: 62 }]);
  });

  it("leaves a contribution with its own terms to the text editor", () => {
    const account = { kind: "traditional_ira", id: "sep" };
    const person = { ...couple.people[0], accounts: [account], contribution_plans: [{ account: "sep", profit_pct: 15 }] };
    expect(contributionTo(person, account)).toBe("other");
    expect(canContribute({ ...person, age: 60 }, account)).toBe(false);
  });

  it("covers the years between a job and Medicare, wherever they move", () => {
    const start = setRetirementAge(newHousehold(2026), 0, 60);
    const [alex] = start.people;
    expect(needsInsurance(alex)).toBe(true);
    expect(needsInsurance({ ...alex, retirement_age: 65 })).toBe(false);
    expect(needsInsurance({ ...alex, retirement_age: 65, jobs: [] })).toBe(true);
    const household = setOwnInsurance(start, 0, 9000);
    const dates = ({ people: [person] }: Household) => {
      const policy = ownInsurance(person);
      return typeof policy === "object" ? [policy.coverage_start_age, policy.coverage_end_age] : policy;
    };
    expect(dates(household)).toEqual([60, 64]);
    expect(dates(setRetirementAge(household, 0, 62.5))).toEqual([62, 64]);
    // It costs nothing past 65, and is still there if they change their mind.
    expect(dates(setRetirementAge(setRetirementAge(household, 0, 67), 0, 58))).toEqual([58, 64]);
    const jobless = removeItem(household, 0, "jobs", 0);
    expect(dates(jobless)).toEqual([undefined, 64]);
    expect(dates(addJob(jobless, 0) as Household)).toEqual([60, 64]);
    expect(dates(setAge(household, 0, 61))).toEqual([undefined, 64]);
    expect(setOwnInsurance(household, 0, undefined)).toEqual(start);
  });

  it("keeps a marketplace plan's other terms, and the other policies", () => {
    const life = { kind: "life", death_benefit: 1 };
    const start = newHousehold(2026);
    let household: Household = { ...start, people: [{ ...start.people[0], insurance: [life] }] };
    household = setMarketplace(setOwnInsurance(household, 0, 9000), 0, 750);
    household = setOwnInsurance(household, 0, 9600);
    expect(household.people[0].insurance).toMatchObject([
      life,
      { premium_annual: 9600, marketplace: { slcsp_monthly: 750, advance_monthly: "estimate" } },
    ]);
    expect(ownInsurance(setMarketplace(household, 0, undefined).people[0])).not.toHaveProperty("marketplace");
    expect(setOwnInsurance(household, 0, undefined).people[0].insurance).toEqual([life]);
  });

  it("leaves insurance with its own terms to the text editor", () => {
    expect(ownInsurance({ ...couple.people[0], insurance: [{ kind: "health", premium_annual: 1 }] })).toBe("other");
  });

  it("sets medical bills, Medicare and what an employer takes from pay", () => {
    const start = newHousehold(2026);
    expect(medicalCosts(start.people[0])).toBe("typical");
    const amount = setMedicalCosts(start, 0, 2000);
    expect(amount.people[0].healthcare).toEqual({ medical_costs_annual: 2000, medicare: true });
    expect(setMedicare(setMedicalCosts(amount, 0, undefined), 0, false).people[0]).not.toHaveProperty("healthcare");
    const insured = setPayrollPremium(start, 0, 150);
    expect(payrollPremium(insured.people[0])).toBe(150);
    expect(setPayrollPremium(insured, 0, undefined)).toEqual(start);
    expect(setPayrollPremium(removeItem(start, 0, "jobs", 0), 0, 150).people[0].jobs).toEqual([]);
  });

  it("keeps the last bank account", () => {
    expect([0, 1].map((position) => canRemoveAccount(couple.people[0], position))).toEqual([true, false]);
  });

  it("does not give a job to someone who has retired", () => {
    expect(addJob(setAge(couple, 0, 61), 0)).toMatch(/^John has already retired/);
    expect(addJob(setAge(couple, 0, 60), 0)).toBeTypeOf("object");
  });

  it("ends what an event brings after that event", () => {
    const household = { ...newHousehold(2026), events: [
      { id: "flat", action: "start_rental", person: "person_1", at: { age: 45 }, rental: newRental("rental_9") },
    ] };
    const next = addEvent(household, "end_rental", REGIONS) as Household;
    expect(next.events?.[1].at).toEqual({ year: 2041 });
  });

  it("removes a person with their marriage and every event that depends on them", () => {
    const next = removePerson(couple, 0);
    expect(next.people.map(({ id }) => id)).toEqual(["jane"]);
    expect(next).not.toHaveProperty("relationships");
    expect(eventIds(next)).toEqual(["trip"]); // a name is not a reference
  });

  it("removes a removed person's choices on a tax return, and leaves the other's history alone", () => {
    const tax_history = { canada: { designated_years: [2020] } };
    const tax_elections = ["john", "jane"].map((person) => ({ election: "child_benefit_recipient", person }));
    const household = { ...updatePerson(couple, 1, { tax_history, last_lived_in_own_home: 2024 }), tax_elections };
    const next = removePerson(household, 0);
    expect(next.tax_elections).toEqual([tax_elections[1]]);
    expect(next.people[0]).toMatchObject({ tax_history, last_lived_in_own_home: 2024 });
    expect(removePerson({ ...household, tax_elections: [tax_elections[0]] }, 0)).not.toHaveProperty("tax_elections");
  });

  it("keeps a removed job's 401(k) balance and stops its contributions", () => {
    const next = removeItem(couple, 0, "jobs", 0);
    expect(next.people[0].jobs).toEqual([]);
    expect(next.people[0].accounts?.[0]).toEqual({ kind: "401k", pretax_balance: 5 });
    expect(eventIds(next)).toEqual(["trip", "save"]);
  });

  it("removes the events that name a removed account", () => {
    expect(eventIds(removeItem(couple, 0, "accounts", 1))).toEqual(["raise", "later", "trip"]);
  });

  it("gives new people and jobs unused ids", () => {
    let household = addPerson(addPerson(newHousehold(2026)));
    household = addPerson(removePerson(household, 1));
    household = addItem(household, 0, "jobs", newJob(freeId(household, "person_1_job")));
    const ids = household.people.flatMap((person) => [person.id, ...(person.jobs ?? []).map(({ id }) => id)]);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("marries and unmarries two people", () => {
    const household = addPerson(newHousehold(2026));
    const [a, b] = household.people.map(({ id }) => id);
    const married = setMarried(household, a, b, true);
    expect(areMarried(married, a, b)).toBe(true);
    expect(setMarried(married, b, a, false)).toEqual(household);
  });

  it("keeps a removed child's 529 plan without its beneficiary", () => {
    let household = addItem(newHousehold(2026), 0, "children", { id: "kid", name: "Kid", birth_year: 2020 });
    household = addItem(household, 0, "accounts", { kind: "529", beneficiary: "kid", balance: 9 });
    const next = removeItem(household, 0, "children", 0);
    expect(next.people[0].children).toEqual([]);
    expect(next.people[0].accounts?.at(-1)).toEqual({ kind: "529", balance: 9 });
  });

  it("adds every kind of event, with ids for what they name", () => {
    let household = addItem(newHousehold(2026), 0, "housing", { ...newHome("x"), id: undefined });
    household = addItem(household, 0, "housing", newRental("flat"));
    for (const action of Object.keys(EVENT_ACTIONS) as EventAction[]) {
      const next = addEvent(household, action, REGIONS);
      if (typeof next === "string") throw new Error(next);
      household = next;
    }
    expect(household.events).toHaveLength(Object.keys(EVENT_ACTIONS).length);
    const sale = household.events?.find(({ action }) => action === "sell_home");
    expect(sale?.home).toBe(household.people[0].housing?.[0].id);
    expect(sale?.home).toBeTypeOf("string");
  });

  describe("a new salary", () => {
    const rates = { wage_growth: 3 };
    const start = newHousehold(2026);
    const add = (household: Household) => addEvent(household, "change_job", REGIONS, rates) as Household;
    const salaries = (household: Household) => household.events?.map(({ salary_annual }) => salary_annual);
    /** `household` after an edit, as the form makes it. */
    const edited = (household: Household, edit: (household: Household) => Household) =>
      followPay(household, edit(household), rates);
    const change = (household: Household, position: number, fields: Partial<LifeEvent>) =>
      edited(household, (h) => updateEvent(h, position, fields));
    const pay = (household: Household, salary_annual: number) =>
      edited(household, (h) => updateItem(h, 0, "jobs", 0, { salary_annual }));

    it("starts from what the job pays by then, with its raises", () => {
      expect(salaries(add(start))).toEqual([81149]); // 70,000 with five raises of 3%
      expect(salaries(add(setRate(start, "wage_growth", 0)))).toEqual([70000]);
      expect(salaries(add(updateItem(start, 0, "jobs", 0, { raise_pct: 1 })))).toEqual([73571]);
      expect(salaries(add(updateItem(start, 0, "jobs", 0, { raise_pct: undefined, raises: [[2030, 10]] })))).toEqual([77000]);
    });

    it("follows the event to another year until it is changed", () => {
      const later = change(add(start), 0, { at: { year: 2045 } });
      expect(salaries(later)).toEqual([122745]);
      expect(salaries(change(later, 0, { at: { age: 36 } }))).toEqual([72100]);
      const own = change(later, 0, { salary_annual: 90000 });
      expect(salaries(change(own, 0, { at: { year: 2031 } }))).toEqual([90000]);
    });

    it("follows whatever else changes what the job pays by then", () => {
      const added = add(start);
      expect(salaries(pay(added, 120000))).toEqual([139113]);
      expect(salaries(edited(added, (h) => updateItem(h, 0, "jobs", 0, { raise_pct: 1 })))).toEqual([73571]);
      expect(salaries(edited(added, (h) => setRate(h, "wage_growth", 5)))).toEqual([89340]);
      expect(salaries(edited(added, (h) => setYears(h, { start_year: 2027 })))).toEqual([78786]);
      const byAge = change(added, 0, { at: { age: 40 } });
      expect(salaries(byAge)).toEqual([81149]);
      expect(salaries(edited(byAge, (h) => setAge(h, 0, 38)))).toEqual([74263]);
      expect(salaries(change(pay(added, 120000), 0, { at: { year: 2040 } }))).toEqual([181511]);
    });

    it("follows the event to another job, and goes with its job", () => {
      const two = addItem(start, 0, "jobs", { id: "second", company: "B", salary_annual: 20000 });
      const moved = change(add(two), 0, { job: "second" });
      expect(salaries(moved)).toEqual([20000]);
      expect(salaries(edited(moved, (h) => updateItem(h, 0, "jobs", 1, { salary_annual: 30000 })))).toEqual([30000]);
      expect(edited(moved, (h) => removeItem(h, 0, "jobs", 1)).events).toBeUndefined();
      expect(salaries(edited(moved, (h) => removeItem(h, 0, "jobs", 0)))).toEqual([20000]);
    });

    it("keeps its number, as the job does, in another country", () => {
      const { household } = setCountry(add(start), "CA");
      expect(salaries(followPay(add(start), household, rates))).toEqual([81149]);
    });

    it("starts from an earlier event's salary", () => {
      const promoted = change(add(start), 0, { salary_annual: 100000 });
      const both = change(add(promoted), 1, { at: { year: 2033 } });
      expect(salaries(both)).toEqual([100000, 106090]);
      expect(salaries(change(both, 0, { salary_annual: 110000 }))).toEqual([110000, 116699]);
      expect(salaries(pay(both, 120000))).toEqual([100000, 106090]);
    });

    it("follows an earlier event that follows the job, in whatever order they are listed", () => {
      const both = change(add(add(start)), 0, { at: { year: 2036 } });
      expect(salaries(both)).toEqual([94074, 81149]);
      expect(salaries(pay(both, 140000))).toEqual([188148, 162298]);
    });

    it("stays when it was entered", () => {
      const own = change(add(start), 0, { salary_annual: 90000 });
      expect(salaries(pay(own, 120000))).toEqual([90000]);
      expect(salaries(edited(own, (h) => setRate(h, "wage_growth", 5)))).toEqual([90000]);
      expect(salaries(followPay(add(start), pay(own, 120000), rates))).toEqual([90000]);
    });

    it("stays when an edit says so, though it is what the job would pay", () => {
      const next = updateItem(add(start), 0, "jobs", 0, { salary_annual: 120000 });
      expect(salaries(followPay(add(start), next, rates, () => true))).toEqual([81149]);
    });

    it("is found by its place without an id", () => {
      const added = add(start);
      const nameless = { ...added, events: added.events?.map(({ id: _, ...event }) => event) };
      expect(salaries(pay(nameless, 120000))).toEqual([139113]);
    });

    it("comes back when the job no longer ends", () => {
      const ends = change(add(start), 0, { stop: true, salary_annual: undefined });
      expect(salaryAt(ends, ends.events?.[0] as LifeEvent, rates)).toBe(81149);
      expect(salaries(pay(ends, 120000))).toEqual([undefined]);
    });
  });

  it("knows the year someone reaches an age", () => {
    const at40 = (household: Household) =>
      eventYear(household, { action: "one_time_expense", person: "person_1", at: { age: 40 } });
    const start = newHousehold(2026); // 35 in January 2026
    expect(at40(start)).toBe(2031);
    expect(at40(setBirthMonth(start, 0, 6))).toBe(2030); // born in June 1990
    expect(at40(updatePerson(start, 0, { birth: undefined }))).toBe(2031);
  });

  it("explains why an event cannot be added", () => {
    expect(addEvent(newHousehold(2026), "sell_home", REGIONS)).toBe("Add a home first.");
  });

  it("removes the sale of a home with the event that buys it", () => {
    const bought = addEvent(newHousehold(2026), "buy_home", REGIONS) as Household;
    expect(housingChoices(bought, "home")).toHaveLength(1);
    expect(bought.events?.[0].down_payment).toBe(60000);
    const sold = addEvent(bought, "sell_home", REGIONS) as Household;
    expect(removeEvent(sold, 0)).toEqual(newHousehold(2026));
  });

  describe("the purchase of a home", () => {
    const cash = { id: "e", person: "john", action: "buy_home", at: { year: 2031 }, home: { kind: "home", id: "h", purchase_price: 300000 } };
    const loan = { original_amount: 240000, rate_pct: 5, term_years: 15 };
    const buys = (more: Partial<LifeEvent>, mortgage?: Mortgage): LifeEvent => ({
      ...cash,
      ...more,
      home: { ...cash.home, ...(mortgage && { mortgage }) },
    });
    const usual = { rate_pct: 6, term_years: 30 };

    it("is paid with what the loan leaves when nobody says how much", () => {
      expect(downPayment(buys({}))).toBe(300000);
      expect(downPayment(buys({}, loan))).toBe(60000);
      expect(downPayment(buys({}, { balance: 200000, rate_pct: 5, remaining_months: 120 }))).toBe(100000);
      expect(downPayment(buys({ down_payment: 0 }, loan))).toBe(0);
      expect(downPayment(buys({}, { ...loan, origination: "2025-01" }))).toBeUndefined(); // partly paid back
      expect(downPayment(buys({ cash_funding: { rate_pct: 5 } }))).toBeUndefined(); // the bank balance decides
    });

    it("has a loan for what the down payment does not cover", () => {
      const home = { ...cash.home, purchase_price: 400000, mortgage: { ...loan, original_amount: 340000 } };
      expect(financed(buys({}, loan), { purchase_price: 400000 }, usual)).toEqual({ down_payment: 60000, home });
      expect(financed(buys({ down_payment: 60000 }, loan), { purchase_price: 400000 }, usual)).toEqual({ down_payment: 60000, home });
      expect(financed(buys({}, loan), { down_payment: 300000 }, usual)).toEqual({ down_payment: 300000, home: cash.home });
      expect(financed(buys({}), { down_payment: 200000 }, usual)).toEqual({
        down_payment: 200000,
        home: { ...cash.home, mortgage: { ...usual, original_amount: 100000 } },
      });
    });

    it("stays without a loan at another price when it has none and nobody says how much is paid", () => {
      const home = { ...cash.home, purchase_price: 350000 };
      expect(financed(buys({}), { purchase_price: 350000 }, usual)).toEqual({ down_payment: 350000, home });
    });

    it("drops the terms that another amount contradicts, and keeps how long the loan takes", () => {
      const given = { balance: 200000, rate_pct: 5, remaining_months: 120, payment_monthly: 2121 };
      expect(financed(buys({}, given), { purchase_price: 350000 }, usual).home).toMatchObject({
        mortgage: { original_amount: 250000, rate_pct: 5, term_months: 120 },
      });
      const { home } = financed(buys({}, given), { purchase_price: 350000 }, usual);
      expect(Object.keys((home as Housing).mortgage ?? {}).sort()).toEqual(["original_amount", "rate_pct", "term_months"]);
    });

    it("changes only the price when the form cannot tell what is paid", () => {
      const begun = { ...loan, origination: "2025-01" };
      const home = { ...cash.home, purchase_price: 350000, mortgage: begun };
      expect(financed(buys({}, begun), { purchase_price: 350000 }, usual)).toEqual({ home });
    });
  });

  it("does not change its argument", () => {
    const before = structuredClone(couple);
    removePerson(couple, 0);
    removeItem(couple, 0, "jobs", 0);
    addItem(couple, 1, "accounts", { kind: "bank" });
    expect(couple).toEqual(before);
  });
});

describe("where a person lives", () => {
  it("is the household's state until they have one", () => {
    expect(homeRegion(couple, couple.people[0])).toBe("");
    const texan = setHomeRegion(couple, 0, "TX");
    expect(texan.people[0].residency).toEqual([{ state: "TX" }]);
    expect(homeRegion(texan, texan.people[0])).toBe("TX");
    expect(setHomeRegion(texan, 0, "").people[0]).not.toHaveProperty("residency");
  });

  it("is not a single one for someone who moves, or lives in a country the form does not know", () => {
    const living = (residency: Residence[]) => homeRegion(couple, { ...couple.people[0], residency });
    expect(living([{ state: "CA" }, { from: "2030-01", state: "NY" }])).toBeUndefined();
    expect(living([{ from: "2030-01", state: "NY" }])).toBeUndefined();
    expect(living([{ country: "FR" }])).toBeUndefined();
    expect(living([{ country: "CA", province: "ON" }])).toBe("ON"); // a province, for someone in Canada
  });

  it("is in the U.S. unless the first residence is abroad", () => {
    const starts = (residency?: Residence[], default_country?: string) =>
      countryOf({ ...couple, meta: { ...couple.meta, default_country } }, { ...couple.people[0], residency });
    expect(starts()).toBe("US");
    expect(starts([{ country: "US" }, { from: "2030-01", country: "CA", province: "ON" }])).toBe("US");
    expect(starts([{ from: "2030-01", country: "CA", province: "ON" }])).toBe("US");
    expect(starts([{ country: "CA", province: "ON" }])).toBe("CA");
    expect(starts([{ province: "ON" }])).toBe("CA");
    expect(starts(undefined, "CA")).toBe("CA");
    expect(starts([{ state: "TX" }], "CA")).toBe("US");
  });

  it("is a country of the household only when everyone shares it", () => {
    expect(householdCountry(couple)).toBe("US");
    expect(householdCountry(newHousehold(2026, "CA"))).toBe("CA");
    const [first, second] = couple.people;
    expect(householdCountry({ ...couple, people: [first, { ...second, residency: [{ country: "CA" }] }] })).toBeUndefined();
    expect(householdCountry({ ...couple, people: [{ ...first, residency: [{ country: "FR" }] }] })).toBeUndefined();
  });
});

describe("a household in Canada", () => {
  const start = newHousehold(2026, "CA");
  const pension = (household: Household) => canadaPension(household.people[0]);

  it("adds people and children who live there", () => {
    const [first, second] = addPerson(start).people;
    expect(second).toMatchObject({ residency: first.residency, public_pensions: first.public_pensions });
    expect(second).not.toHaveProperty("healthcare");
    expect(newChild(start, "CA").cost_override_annual).toBeGreaterThan(0); // the simulator refuses one without
    expect(newChild(couple)).not.toHaveProperty("cost_override_annual");
  });

  it("offers a move only where there is another region to move to", () => {
    expect(eventChoices(start, REGIONS)).not.toHaveProperty("move");
    expect(eventChoices(couple, REGIONS)).toEqual({ ...EVENT_ACTIONS, move: "Move to another state" });
    const regions = { CA: ["BC", "ON"] };
    expect(eventChoices(start, regions).move).toBe("Move to another province");
    expect(addEvent(start, "move", regions)).toMatchObject({ events: [{ country: "CA", province: "BC" }] });
  });

  it("offers the country's accounts", () => {
    expect(Object.keys(accountChoices("CA"))).toEqual(["bank", "brokerage", "rrsp", "tfsa", "rrif"]);
    expect(Object.keys(accountChoices("FR"))).toEqual(["bank", "brokerage"]);
  });

  it("can have someone in another country, whose region says which", () => {
    const [first, second] = addPerson(start).people;
    const mixed = { ...start, people: [first, { ...second, residency: [{ state: "TX" }] }] };
    expect(setHomeRegion(mixed, 1, "NY").people[1].residency).toEqual([{ country: "US", state: "NY" }]);
    expect(setHomeRegion(mixed, 1, "").people[1].residency).toEqual([{ country: "US" }]);
  });

  it("names a CPP amount for whether it is paid yet", () => {
    expect(pension(setCanadaPension(start, 0, 1200))).toEqual({ program: "ca_cpp", claim_age: 65, statement_at_65_monthly: 1200 });
    const older = setAge(start, 0, 70);
    expect(pension(older)).toEqual({ program: "ca_cpp", claim_age: 65, pension_paid_monthly: 1000 });
    expect(pension(setCanadaPensionAge(older, 0, 70))).toEqual({ program: "ca_cpp", claim_age: 70, statement_at_65_monthly: 1000 });
    expect(pension(setAge(older, 0, 35))).toEqual(pension(start));
  });

  it("keeps an earnings record until an amount replaces it", () => {
    const pensions = [{ program: "ca_cpp", claim_age: 65, earnings_history: { 2025: 60000 } }];
    const recorded = updatePerson(start, 0, { public_pensions: pensions });
    expect(pension(setAge(recorded, 0, 40))).toEqual(pensions[0]);
    expect(pension(setCanadaPension(recorded, 0, 900))).not.toHaveProperty("earnings_history");
  });

  it("can do without a CPP or an OAS pension, and get them back", () => {
    const without = setCanadaPension(start, 0, undefined);
    expect(pension(without)).toBeUndefined();
    expect(pension(setCanadaPension(without, 0, 800))).toMatchObject({ claim_age: 65, statement_at_65_monthly: 800 });
    const neither = updatePerson(without, 0, { public_pensions: undefined });
    expect(setOldAgeSecurityAge(neither, 0, 67).people[0].public_pensions).toEqual([{ program: "ca_oas", claim_age: 67 }]);
  });

  it("moves the years in Canada of someone who has always lived there", () => {
    const years = (household: Household) => yearsInCanada(household.people[0]);
    expect(years(start)).toBe(17);
    expect(years(setAge(start, 0, 50))).toBe(32);
    expect(years(setAge(start, 0, 10))).toBe(0);
    const immigrant = setYearsInCanada(start, 0, 5);
    expect(years(setAge(immigrant, 0, 50))).toBe(5);
    expect(years(setAge(immigrant, 0, 20))).toBe(2);
  });

  it("stops RRSP contributions by 71", () => {
    const saving = setContribution(addAccount(setRetirementAge(start, 0, 75), 0, "rrsp"), 0, 2, "limit");
    expect(saving.people[0].contribution_plans?.[0].until_age).toBe(71);
  });
});

describe("Social Security and state", () => {
  const start = newHousehold(2026);

  it("takes an amount instead of an assumed career, and goes back", () => {
    const stated = setBenefit(start, 0, 2200);
    expect(socialSecurity(stated.people[0])).toMatchObject({ pia_override_monthly: 2200 });
    expect(socialSecurity(stated.people[0])).not.toHaveProperty("assumed_career_start_age");
    expect(setBenefit(stated, 0, undefined)).toEqual(start);
  });

  it("knows when there is nothing to pay it from", () => {
    const retired = removeItem(start, 0, "jobs", 0);
    expect(lacksBenefit(start.people[0])).toBe(false);
    expect(lacksBenefit(retired.people[0])).toBe(true);
    expect(lacksBenefit(setBenefit(retired, 0, 2200).people[0])).toBe(false);
  });

  it("moves a married couple to another state together", () => {
    const states = (household: Household) => household.people.map((person) => homeRegion(household, person));
    const two = addPerson(setHomeRegion(start, 0, "CA"));
    expect(states(two)).toEqual(["CA", "CA"]);
    expect(states(setHomeRegion(two, 0, "NY"))).toEqual(["NY", "CA"]); // not married
    const couple = setMarried(two, two.people[0].id, two.people[1].id, true);
    expect(states(setHomeRegion(couple, 1, "NY"))).toEqual(["NY", "NY"]);
  });
});

describe("debts", () => {
  const loan = { kind: "car", id: "car", original_amount: 28000, balance: 19500, rate_pct: 6.9, term_years: 5 };

  it("shows what a loan with original terms costs a month, and replaces them with an edit", () => {
    expect(loanTerms(loan)).toEqual({ balance: 19500, payment_monthly: 553.11 });
    expect(merge(loan, loanChange(loan, { balance: 30000 }))).toEqual({
      kind: "car",
      id: "car",
      balance: 30000,
      rate_pct: 6.9,
      payment_monthly: 553.11,
    });
  });

  it("knows what is owed on a mortgage, unless only the simulator can work it out", () => {
    const mortgage = { original_amount: 300000, rate_pct: 4, term_years: 30 };
    expect(owedOn(mortgage)).toBe(300000);
    expect(owedOn({ ...mortgage, balance: 212000, origination: "2014-01" })).toBe(212000);
    expect(owedOn({ ...mortgage, origination: "2014-01" })).toBeUndefined();
    expect(owedOn({ ...mortgage, payments_made: 144 })).toBeUndefined();
  });

  it("works out a payment from the months left, also without interest", () => {
    const left = { kind: "student", balance: 12000, rate_pct: 0, remaining_months: 48 };
    expect(loanTerms(left)?.payment_monthly).toBe(250);
  });

  it("leaves a loan that is not simply paid back to text", () => {
    expect(loanTerms({ ...loan, balance: undefined, origination: "2024-03" })).toBeUndefined();
    expect(loanTerms({ ...loan, kind: "student", in_deferment: true })).toBeUndefined();
    expect(loanTerms({ ...loan, kind: "student", repayment_plan: "repayment_assistance_plan" })).toBeUndefined();
    expect(loanTerms({ kind: "heloc", balance: 1000, payment_monthly: 100 })).toBeUndefined();
  });

  it("knows when a card's payment does not cover its interest", () => {
    const card = { kind: "credit_card", balance: 12000, rate_pct: 22, payment_strategy: "fixed" };
    expect(neverPaidOff({ ...card, payment_monthly: 220 })).toBe(true);
    expect(neverPaidOff({ ...card, payment_monthly: 221 })).toBe(false);
    expect(neverPaidOff({ ...card, payment_strategy: "minimum" })).toBe(false);
  });
});

describe("growth rates", () => {
  const start = newHousehold(2026);

  it("are the usual ones until the household has its own", () => {
    expect(ownRate(start, "inflation")).toBeUndefined();
    const own = setRate(start, "inflation", 2);
    expect(own.economy).toEqual({ inflation_pct: 2 });
    expect(ownRate(own, "inflation")).toBe(2);
    expect(setRate(own, "inflation", undefined)).toEqual(start);
  });

  it("are averages when the years vary", () => {
    const varying = { ...start, economy: { mode: "stochastic" } };
    const own = setRate(varying, "equity_return", 5);
    expect(own.economy).toEqual({ mode: "stochastic", stochastic: { equity_mean_pct: 5 } });
    expect(ownRate(own, "equity_return")).toBe(5);
    expect(setRate(own, "equity_return", undefined)).toEqual(varying);
  });
});
