import { describe, expect, it } from "vitest";
import { setCountry } from "./country";
import { addPerson, newHousehold, removeEvent, removeItem, removePerson, setMarried, updatePerson } from "./edit";
import type { Account, Household, Person } from "./types";

const [ALEX, DANA] = ["person_1", "person_2"];
const BANK: Account = { kind: "bank", balance: 5 };

/** Alex and Dana, married, with changes to each. */
function couple(alex: Partial<Person> = {}, dana: Partial<Person> = {}): Household {
  const two = setMarried(addPerson(newHousehold(2026)), ALEX, DANA, true);
  return updatePerson(updatePerson(two, 0, alex), 1, { name: "Dana", ...dana });
}

/** The household after an edit, and what the edit says of itself. */
function after(edit: (notes: string[]) => Household) {
  const notes: string[] = [];
  const household = edit(notes);
  return { household, people: household.people, notes };
}

describe("ending a marriage", () => {
  const shared = couple(
    { accounts: [{ ...BANK, joint: true }, { kind: "brokerage", id: "fund", company: "Example Brokerage", joint: true, community_property: true }] },
    { accounts: [{ kind: "brokerage", balance: 7 }] },
  );

  it("leaves what was joint to its holder, and gives a spouse without a bank account one", () => {
    const { people, notes } = after((notes) => setMarried(shared, ALEX, DANA, false, notes));
    expect(people[0].accounts).toEqual([BANK, { kind: "brokerage", id: "fund", company: "Example Brokerage" }]);
    expect(people[1].accounts).toEqual([{ kind: "bank", balance: 0 }, { kind: "brokerage", balance: 7 }]);
    expect(notes).toEqual([
      "The joint Bank account and Brokerage account at Example Brokerage are only Alex's now.",
      "Dana has a bank account of their own now, with nothing in it.",
    ]);
  });

  it("by removing the holder of the joint bank account leaves it to a spouse who has no other", () => {
    const { people, notes } = after((notes) => removePerson(shared, 0, notes));
    expect(people).toHaveLength(1);
    const fund = { kind: "brokerage", id: "fund", company: "Example Brokerage" };
    expect(people[0].accounts).toEqual([BANK, fund, { kind: "brokerage", balance: 7 }]);
    expect(notes).toEqual(["The joint Bank account and Brokerage account at Example Brokerage are only Dana's now."]);
  });

  it("says nothing where nothing was shared", () => {
    expect(after((notes) => setMarried(couple(), ALEX, DANA, false, notes)).notes).toEqual([]);
    expect(after((notes) => removePerson(couple({}, { accounts: [] }), 1, notes)).notes).toEqual([]);
  });

  it("makes an annuity on two lives pay for one", () => {
    const annuity = { kind: "annuity", annuity_type: "deferred", payout_type: "joint_and_survivor" };
    for (const joint_annuitant of [undefined, DANA]) {
      const paid = couple({ accounts: [BANK, { ...annuity, ...(joint_annuitant && { joint_annuitant }) }] });
      const { people, notes } = after((notes) => removePerson(paid, 1, notes));
      expect(people[0].accounts?.[1]).toEqual({ ...annuity, payout_type: "life_only" });
      expect(notes).toEqual(["Dana's Bank account and Brokerage account went too.", "Alex's Annuity pays for one life now."]);
    }
  });

  it("drops a withdrawal for a home that the spouse buys, and not the purchase", () => {
    const at = { year: 2030 };
    const planned: Household = {
      ...couple(),
      events: [
        { id: "a", person: ALEX, action: "buy_home", at, home: { kind: "home", id: "condo" } },
        { id: "b", person: DANA, action: "hbp_withdrawal", at, home: "condo" },
        { id: "c", person: ALEX, action: "fhsa_withdrawal", at, home: "condo" },
      ],
    };
    const { household, notes } = after((notes) => setMarried(planned, ALEX, DANA, false, notes));
    expect(household.events?.map(({ id }) => id)).toEqual(["a", "c"]);
    expect(notes).toEqual(["1 event that no longer applies went too."]);
  });
});

it("marries two people once, and to nobody else", () => {
  const three = addPerson(couple({ accounts: [{ ...BANK, joint: true }] }));
  const wedding = { id: "wedding", person: DANA, action: "marry", at: { year: 2030 }, spouse: "person_3" };
  const { household, notes } = after((notes) => setMarried({ ...three, events: [wedding] }, DANA, "person_3", true, notes));
  expect(household.relationships?.marriages).toEqual([{ spouses: [DANA, "person_3"] }]);
  expect(household.events).toBeUndefined();
  expect(household.people[0].accounts).toEqual([BANK]);
  expect(notes).toEqual(["The joint Bank account is only Alex's now.", "1 event that no longer applies went too."]);
});

describe("removing a person", () => {
  it("takes them out of policies, trusts and records", () => {
    const start: Household = {
      ...couple({
        accounts: [BANK, { kind: "trust", beneficiaries: [DANA, "person_3"] }],
        insurance: [{ kind: "life", beneficiary: DANA }, { kind: "ltc" }],
        children: [{ name: "Casey", birth_year: 2020, other_parent: DANA }],
      }),
      tax_elections: [{ election: "x", person: DANA }, { election: "x", person: ALEX }],
      estimated_payments: [{ person: DANA, quarterly: 1 }],
    };
    const widowed = { ...start, relationships: { ...start.relationships, widowed: [{ person: DANA, year: 2020 }] } };
    const { household, people, notes } = after((notes) => removePerson(widowed, 1, notes));
    expect(people[0].accounts?.[1].beneficiaries).toEqual(["person_3"]);
    expect(people[0].insurance).toEqual([{ kind: "life" }, { kind: "ltc" }]);
    expect(people[0].children).toEqual([{ name: "Casey", birth_year: 2020 }]);
    expect(household.tax_elections).toEqual([{ election: "x", person: ALEX }]);
    expect(household).not.toHaveProperty("estimated_payments");
    expect(household).not.toHaveProperty("relationships");
    expect(notes).toEqual([
      "Dana's Bank account and Brokerage account went too.",
      "The tax elections and estimated tax payments that name what you removed are gone too.",
      "Alex's Trust has fewer beneficiaries now.",
      "Alex's life insurance names no beneficiary now.",
    ]);
  });
});

describe("removing an item", () => {
  it("takes the loans on a home, and what draws on them", () => {
    const line = { kind: "heloc", id: "line", home: "house", balance: 1 };
    const start: Household = {
      ...updatePerson(newHousehold(2026), 0, { housing: [{ kind: "home", id: "house" }], debts: [line, { kind: "car" }] }),
      events: [{ id: "draw", person: ALEX, action: "heloc_draw", at: { year: 2030 }, heloc: "line" }],
    };
    const { household, people, notes } = after((notes) => removeItem(start, 0, "housing", 0, notes));
    expect(people[0].debts).toEqual([{ kind: "car" }]);
    expect(household).not.toHaveProperty("events");
    expect(notes).toEqual(["Alex's home equity line on the home went with it."]);
  });

  it("ends the conversions out of an account, and sends those into it elsewhere", () => {
    const accounts = [BANK, { kind: "traditional_ira", id: "ira" }, { kind: "roth_ira", id: "roth" }];
    const start = updatePerson(newHousehold(2026), 0, { accounts, roth_conversion: { amount_annual: 9, source: "ira", target: "roth" } });
    const ended = after((notes) => removeItem(start, 0, "accounts", 1, notes));
    expect(ended.people[0]).not.toHaveProperty("roth_conversion");
    expect(ended.notes[0]).toContain("Roth conversions stop");
    const elsewhere = after((notes) => removeItem(start, 0, "accounts", 2, notes));
    expect(elsewhere.people[0].roth_conversion).toEqual({ amount_annual: 9, source: "ira" });
    expect(elsewhere.notes[0]).toContain("Roth conversions go to another Roth IRA");
  });

  it("unlinks a pension from the job and from the IRA its lump sum goes to", () => {
    const pension = { kind: "pension", job: "person_1_job_1", lump_sum_option: true, rollover_account: "ira" };
    const start = updatePerson(newHousehold(2026), 0, { accounts: [BANK, { kind: "traditional_ira", id: "ira" }, pension] });
    const { rollover_account: _, ...taxed } = pension;
    const { people, notes } = after((notes) => removeItem(start, 0, "accounts", 1, notes));
    expect(people[0].accounts?.[1]).toEqual(taxed);
    expect(notes).toEqual(["The lump sum of Alex's Pension goes to the bank now, and is taxed."]);
    expect(removeItem(start, 0, "jobs", 0).people[0].accounts?.[2]).not.toHaveProperty("job");
  });

  it("stops what an employer puts into the last HSA", () => {
    const payroll = { hsa_employee_annual: 1000, hsa_employer_annual: 500, health_premium_monthly: 50 };
    const [job] = newHousehold(2026).people[0].jobs ?? [];
    const accounts = [BANK, { kind: "hsa" }, { kind: "hsa" }];
    const start = updatePerson(newHousehold(2026), 0, { accounts, jobs: [{ ...job, payroll }] });
    const one = removeItem(start, 0, "accounts", 2);
    expect(one.people[0].jobs?.[0].payroll).toEqual(payroll);
    expect(removeItem(one, 0, "accounts", 1).people[0].jobs?.[0].payroll).toEqual({ health_premium_monthly: 50 });
  });

  it("leaves a word that is not a link, though something removed has it as its id", () => {
    const plans = [{ account: "ira", source: "bank", amount_annual: 9 }];
    const accounts = [BANK, { kind: "bank", id: "bank" }, { kind: "traditional_ira", id: "ira" }];
    const start = updatePerson(newHousehold(2026), 0, { accounts, contribution_plans: plans });
    expect(removeItem(start, 0, "accounts", 1).people[0].contribution_plans).toEqual(plans);
  });
});

it("ends the savings in an account that a removed event was to open", () => {
  const start: Household = {
    ...updatePerson(newHousehold(2026), 0, { contribution_plans: [{ account: "later", amount_annual: 9 }] }),
    events: [{ person: ALEX, action: "add_account", at: { year: 2030 }, account: { kind: "roth_ira", id: "later" } }],
  };
  expect(removeEvent(start, 0).people[0]).not.toHaveProperty("contribution_plans");
});

it("pays a pension by the month in a country without a life table", () => {
  const pension = { kind: "pension", benefit_annual: 9 };
  const lump = { ...pension, lump_sum_option: true, lump_sum_amount: 100, rollover_account: "ira" };
  const { household, lost } = setCountry(updatePerson(newHousehold(2026), 0, { accounts: [BANK, lump] }), "CA");
  expect(household.people[0].accounts).toEqual([BANK, pension]);
  expect(lost.lumpSums).toBe(true);
});
