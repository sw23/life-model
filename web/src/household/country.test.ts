import { describe, expect, it } from "vitest";
import { accountKind, accountName, COUNTRIES, COUNTRY_CODES, formOf, householdCountry, isCountry } from "./countries";
import type { CountryForm } from "./countries/form";
import { adultYears } from "./countries/ca";
import { setOwnInsurance } from "./countries/us";
import { foreignTo, setCountry } from "./country";
import { addAccount, addItem, addPerson, newChild, newDebt, newHome, newHousehold, setContribution, setHomeRegion, setSavings, updatePerson } from "./edit";
import type { Household } from "./types";

const american = newHousehold(2026);
const canadian = newHousehold(2026, "CA");

describe("changing the country", () => {
  it("makes a new household the other country's new one, whichever they are", () => {
    for (const from of COUNTRY_CODES)
      for (const to of COUNTRY_CODES) {
        const { household, lost } = setCountry(newHousehold(2026, from), to);
        expect(household, `${from} to ${to}`).toEqual(newHousehold(2026, to));
        expect(lost).toEqual({
          accounts: [],
          insurance: [],
          events: [],
          records: [],
          randomDeaths: false,
          lumpSums: false,
          lotFigures: false,
        });
      }
  });

  it("tells what is another country's, however many there are", () => {
    const third: CountryForm = {
      ...COUNTRIES.CA,
      accounts: { isa: { name: "ISA" }, tfsa: { name: "TFSA" } },
      pensions: ["state_pension"],
      insurance: ["ltc"],
      fields: ["third"],
      lifeTable: true,
    };
    const there = foreignTo(third, [COUNTRIES.US, COUNTRIES.CA]);
    expect(there.pensions).toEqual(["social_security", "ca_cpp", "ca_oas"]);
    expect(there.insurance).toEqual(["health"]); // it has long-term care insurance too
    const foreign = ["401k", "rrsp", "tfsa", "isa", "bank", "annuity"].filter((kind) => there.isAccount({ kind }));
    expect(foreign).toEqual(["401k", "rrsp"]);
    const inCanada = foreignTo(COUNTRIES.CA, [COUNTRIES.US, third]);
    expect(inCanada.fields).toEqual([...COUNTRIES.US.fields, "third"]);
    expect(["401k", "rrsp", "tfsa", "isa", "bank", "annuity"].filter((kind) => inCanada.isAccount({ kind }))).toEqual(["401k", "isa", "annuity"]);
  });

  it("moves everyone, from whatever state", () => {
    const { people, meta } = setCountry(setHomeRegion(addPerson(american), 1, "TX"), "CA").household;
    expect(people.map(({ residency }) => residency)).toEqual([[{ country: "CA", province: "ON" }], [{ country: "CA", province: "ON" }]]);
    expect(meta.default_country).toBe("CA");
  });

  it("drops what only the old country has, with what depends on it, and says so", () => {
    let household = addAccount(american, 0, "roth_ira");
    household = setContribution(household, 0, 2, 3000);
    household = setSavings(household, 0, { position: 2, cash_floor: 5000 });
    household = setOwnInsurance(household, 0, 9000);
    const id = household.people[0].accounts?.[2].id;
    household.events = [
      { id: "ny", action: "move", person: "person_1", state: "NY", at: { year: 2030 } },
      { id: "after", action: "one_time_expense", person: "person_1", amount: 1, at: { relative: { after: "ny", years: 1 } } },
      { id: "gift", action: "contribute", person: "person_1", account: id, amount: 1, at: { year: 2031 } },
      { id: "trip", action: "one_time_expense", person: "person_1", amount: 1, at: { year: 2032 } },
    ];
    const { household: next, lost } = setCountry(household, "CA");
    const [person] = next.people;
    expect(person.accounts?.map(({ kind }) => kind)).toEqual(["bank", "brokerage"]);
    for (const field of ["contribution_plans", "savings_policy", "insurance", "healthcare"]) expect(person).not.toHaveProperty(field);
    expect(next.events?.map(({ id }) => id)).toEqual(["trip"]);
    expect(lost.accounts.map(({ kind }) => kind)).toEqual(["roth_ira"]);
    expect(lost.insurance).toHaveLength(1);
    expect(lost.events.map(({ id }) => id)).toEqual(["ny", "after", "gift"]);
  });

  it("says that random ages at death go, for want of a Canadian life table", () => {
    const { household, lost } = setCountry(updatePerson(american, 0, { mortality: "stochastic" }), "CA");
    expect(household.people[0]).not.toHaveProperty("mortality");
    expect(lost.randomDeaths).toBe(true);
    const fixed = updatePerson(american, 0, { mortality: "fixed_age", death_age: 90 });
    expect(setCountry(fixed, "CA")).toMatchObject({ household: { people: [{ death_age: 90 }] }, lost: { randomDeaths: false } });
  });

  it("gives children the costs the simulator needs, and keeps those they have", () => {
    const own = { ...newChild(american), id: "child_2", cost_override_annual: 0 };
    const family = addItem(addItem(american, 0, "children", newChild(american)), 0, "children", own);
    const children = setCountry(family, "CA").household.people[0].children;
    expect(children?.map(({ cost_override_annual }) => cost_override_annual)).toEqual([12000, 0]);
  });

  it("leaves no Canadian fields behind", () => {
    const { people, ...rest } = addAccount(canadian, 0, "tfsa");
    const housing = [{ kind: "home", id: "h", municipality: "Toronto" }];
    const household: Household = {
      ...updatePerson({ people, ...rest }, 0, { housing, last_lived_in_own_home: 2024, tax_history: { canada: { designated_years: [2020] } } }),
      tax_elections: [{ election: "rrif_spouse_age", person: "person_1" }],
      events: [
        { action: "buy_home", person: "person_1", at: { year: 2030 }, home: { ...housing[0], id: "n", municipality: "Toronto" }, first_time_buyer: true },
      ],
    };
    const text = JSON.stringify(setCountry(household, "US").household);
    for (const word of ["canada", "CA", "tfsa", "tax_history", "tax_elections", "municipality", "first_time_buyer", "last_lived"]) expect(text).not.toContain(word);
  });

  it("keeps what someone's returns from before leave for the new country only", () => {
    const tax_history = { us: { ira_deducted_after_70_half: 9000 }, canada: { designated_years: [2020] } };
    const household = updatePerson(american, 0, { tax_history });
    expect(setCountry(household, "CA").household.people[0].tax_history).toEqual({ canada: tax_history.canada });
    expect(setCountry(household, "US").household.people[0].tax_history).toEqual({ us: tax_history.us });
  });

  it("leaves no term of U.S. law behind, in what people have or in what is planned", () => {
    const mortgage = { original_amount: 1000, rate_pct: 4, term_years: 25, pmi: false, acquisition_debt: 900, upfront_insurance: 9 };
    const home = { kind: "home", id: "h", purchase_price: 2000, expenses: {}, community_property: true, mortgage };
    const bond = { kind: "fixed_income", id: "bond", instrument: "i_bond", face: 100, rate_pct: 1, state_tax_exempt: true };
    const option = { kind: "iso", exercise_year: 2030, exercise_cost: 1, value: 2 };
    const [job] = american.people[0].jobs ?? [];
    const household: Household = {
      ...updatePerson(american, 0, {
        accounts: [...(american.people[0].accounts ?? []), bond],
        housing: [home],
        jobs: [{ ...job, stock_plan: { options: [option] } }],
        giving: [{ kind: "donation", charity: "Food Bank", amount_annual: 10, donation_type: "qcd" }],
      } as Partial<Household["people"][number]>),
      events: [{ action: "buy_home", person: "person_1", at: { year: 2030 }, home: { ...home, id: "n" } }],
    };
    const next = setCountry(household, "CA").household;
    const text = JSON.stringify([next.people, next.events]);
    for (const word of COUNTRIES.US.fields) expect(text).not.toContain(`"${word}"`);
    expect(next.people[0]).toMatchObject({ giving: [{ donation_type: "cash" }], jobs: [{ stock_plan: { options: [{ ...option, kind: "nso" }] } }] });
    expect(next.people[0].accounts?.at(-1)).toMatchObject({ id: "bond", instrument: "cd", face: 100 });
    expect(next.people[0].housing?.[0]).toMatchObject({ kind: "home", mortgage: { original_amount: 1000 } });
  });

  it("leaves no U.S. figures of a tax lot behind, and says so", () => {
    const lots = [{ value: 800, cost_basis: 100, us: { included: 500 } }];
    const household = updatePerson(newHousehold(2026, "US"), 0, { accounts: [{ kind: "brokerage", id: "fund", lots }] });
    const { household: next, lost } = setCountry(household, "CA");
    expect(next.people[0].accounts?.[0].lots).toEqual([{ value: 800, cost_basis: 100 }]);
    expect(lost.lotFigures).toBe(true);
    const plain = updatePerson(household, 0, { accounts: next.people[0].accounts });
    expect(setCountry(plain, "CA").lost.lotFigures).toBe(false);
  });

  it("moves what says where it is, here and in what is planned", () => {
    const [us, ca] = [{ country: "US", currency: "USD" }, { country: "CA", currency: "CAD" }];
    for (const [from, to, place] of [["US", "CA", us], ["CA", "US", ca]] as const) {
      const start = newHousehold(2026, from);
      const [person] = start.people;
      const household: Household = {
        ...updatePerson(start, 0, {
          accounts: person.accounts?.map((account) => ({ ...account, ...place })),
          jobs: person.jobs?.map((job) => ({ ...job, ...place })),
          debts: [{ ...newDebt(start, "car"), ...place }],
          housing: [{ ...newHome("home"), ...place }],
          insurance: [{ kind: "life", ...place }],
        }),
        events: [{ action: "buy_home", person: "person_1", at: { year: 2030 }, home: { ...newHome("new"), ...place } }],
      };
      const next = setCountry(household, to).household;
      const { residency: _r, prior_residence: _p, ...rest } = next.people[0];
      expect(JSON.stringify([rest, next.events]), `${from} to ${to}`).not.toMatch(/"(country|currency)"/);
    }
  });

  it("does not change its argument", () => {
    const before = structuredClone(american);
    setCountry(american, "CA");
    expect(american).toEqual(before);
  });
});

describe("a name that every object has", () => {
  it("is no country and no kind of account", () => {
    for (const name of ["toString", "constructor", "__proto__"]) {
      expect(isCountry(name), name).toBe(false);
      expect(formOf(name)).toBeUndefined();
      expect(householdCountry({ ...american, meta: { ...american.meta, default_country: name } })).toBeUndefined();
      expect(accountKind(name)).toBeUndefined();
      expect(accountName(name)).toBe(name);
    }
  });
});

it("takes no more years in a country than the simulator does", () => {
  expect([adultYears(10), adultYears(50), adultYears(119)]).toEqual([0, 32, 100]);
});
