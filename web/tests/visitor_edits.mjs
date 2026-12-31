// Reads what form_edits.mjs reads, and prints the households that a visitor comes to by several edits, one after another, with
// every number at its limits and events in any order: {"start: edit, edit, ...": household}. The simulator refuses some of them,
// or warns of them: test_visitor_edits.py checks what the page says then.
import * as ca from "../src/household/countries/ca.ts";
import { accountChoices, accountKind, COUNTRY_CODES, countryOf, formOf, householdCountry } from "../src/household/countries/index.ts";
import * as us from "../src/household/countries/us.ts";
import { setCountry } from "../src/household/country.ts";
import * as edit from "../src/household/edit.ts";
import { linked } from "./linked_households.mjs";

const { examples, regions, rates } = JSON.parse(await new Response(process.stdin).text());

/** How often to go on from each household by edits picked at random. */
const WALKS = Number(process.argv[2] ?? 20);

const MONEY = [0, 1, 1000, 250000, 5000000];
const SHARE = [0, 0.5, 1, 1.5, 50, 100];
const RATE = [0, 0.045, 1, 4.5, 100];

/** Those of `numbers` that a field with these limits takes. */
const within = (min, max, ...numbers) => [min, ...numbers.filter((number) => number > min && number < max), max];

/** Few enough amounts for the fields that no rule of the simulator is about. */
const FEW = [0, 5000000];

/** The edits of a text field that can be emptied. */
const texts = (item, ...fields) => fields.flatMap((field) => (item[field] === undefined ? [] : ["", "Another"].map((text) => [`${field} "${text}"`, { [field]: text }])));

/** The edits of the fields of an item, such as a loan: [label, change] each. `limits` has what can be typed in each field. */
const typed = (item, limits) =>
  Object.entries(limits).flatMap(([field, values]) => (item[field] === undefined ? [] : values.map((value) => [`${field} ${value}`, { [field]: value }])));

function* homeEdits(home) {
  yield* texts(home, "name");
  yield* typed(home, { rent_monthly: MONEY, current_value: MONEY });
  const expenses = { property_tax_pct: SHARE, property_tax_annual: MONEY, insurance_pct: SHARE, insurance_annual: MONEY, maintenance_annual: MONEY };
  for (const [label, change] of typed(home.expenses ?? {}, expenses)) yield [label, { expenses: { ...home.expenses, ...change } }];
}

/** Every edit that the form offers of a household, but for text: [label, household] each. An edit that cannot be made is a string. */
function* edits(h) {
  const { start_year, end_year } = h.meta;
  const country = householdCountry(h);
  for (const year of [start_year - 12, start_year - 1, start_year + 1, start_year + 9]) yield [`first year ${year}`, edit.setYears(h, { start_year: year })];
  for (const year of [start_year - 1, start_year, start_year + 3, 2200]) yield [`last year ${year}`, edit.setYears(h, { end_year: year })];
  for (const other of COUNTRY_CODES.filter((code) => code !== country)) yield [`move to ${other}`, setCountry(h, other).household];
  if (edit.canEditRates(h)) for (const rate of Object.keys(edit.RATES)) for (const percent of [0, 0.5, 1, 20]) yield [`${rate} ${percent}`, edit.setRate(h, rate, percent)];
  if (edit.canEditRates(h)) yield ["use the usual rates", Object.keys(edit.RATES).reduce((next, rate) => edit.setRate(next, rate, undefined), h)];
  yield ["another name", { ...h, meta: { ...h.meta, name: "Another" } }];
  if (h.people.length < 3) yield ["add a person", edit.addPerson(h)];
  if (h.people.length > 1) {
    const [a, b] = h.people.map(({ id }) => id);
    yield ["marry or part", edit.setMarried(h, a, b, !edit.areMarried(h, a, b))];
  }
  for (const [p, person] of h.people.entries()) for (const [label, next] of personEdits(h, p, person)) yield [`${person.id} ${label}`, next];

  for (const action of Object.keys(edit.eventChoices(h, regions))) yield [`add ${action}`, edit.addEvent(h, action, regions, rates)];
  for (const [i, event] of (h.events ?? []).entries()) {
    const set = (label, change) => [`event ${i} ${event.action} ${label}`, edit.updateEvent(h, i, change)];
    yield [`remove event ${i}`, edit.removeEvent(h, i)];
    if (!edit.isEditableEvent(event.action)) continue;
    if (!event.at.relative) {
      for (const year of [start_year - 2, start_year, start_year + 3, start_year + 12, (end_year ?? start_year) + 2]) yield set(`in ${year}`, { at: { year } });
      for (const age of [0, 40, 80, 119]) yield set(`at ${age}`, { at: { age } });
      for (const by of ["age", "year"]) yield set(`told by ${by}`, { at: edit.timedBy(h, event, by) });
    }
    if (event.action !== "change_job") for (const { id } of h.people) yield set(`of ${id}`, { person: id });
    for (const [label, change] of typed(event, { amount: MONEY, amount_annual: MONEY, change_pct: [-100, 0.5, 1000] })) yield set(label, change);
    if (event.action === "recurring_expense") for (const year of [start_year, 2100]) yield set(`until ${year}`, { until: { year } });
    if (event.until) yield set("without an end", { until: undefined });
    if (event.action === "move") for (const region of regions[country] ?? []) yield set(`to ${region}`, { [formOf(country).region.field]: region });
    if (event.action === "change_job") {
      for (const person of h.people) for (const { id } of edit.jobChoices(person)) yield set(`of ${id}`, { job: id, person: person.id });
      yield set("ends", { stop: true, salary_annual: undefined });
      if (!event.stop) for (const salary_annual of MONEY) yield set(`pays ${salary_annual}`, { salary_annual });
    }
    if (typeof event.home === "string") for (const { id } of edit.housingChoices(h, "home")) yield set(`of ${id}`, { home: id });
    if (typeof event.rental === "string") for (const { id } of edit.housingChoices(h, "rental")) yield set(`of ${id}`, { rental: id });
    if (event.action === "buy_home") {
      const terms = { rate_pct: 6, term_years: 30 };
      for (const purchase_price of MONEY) yield set(`price ${purchase_price}`, edit.financed(event, { purchase_price }, terms));
      for (const down_payment of MONEY) yield set(`down payment ${down_payment}`, edit.financed(event, { down_payment }, terms));
      for (const [label, change] of typed(event.home.mortgage ?? {}, { rate_pct: RATE, term_years: [1, 100] }))
        yield set(label, { home: { ...event.home, mortgage: { ...event.home.mortgage, ...change } } });
    }
    for (const part of ["home", "rental"]) {
      if (typeof event[part] === "object") for (const [label, change] of homeEdits(event[part])) yield set(label, { [part]: { ...event[part], ...change } });
    }
  }
}

function* personEdits(h, p, person) {
  const country = countryOf(h, person);
  for (const age of [0, 17, 30, 50, 62, 66, 70, 73, 90, 119]) yield [`is ${age}`, edit.setAge(h, p, age)];
  for (const name of ["", "Another"]) yield [`name "${name}"`, edit.updatePerson(h, p, { name })];
  for (const age of [0, 40, 45.01, 60, 62.5, 75, 119]) yield [`retires at ${age}`, edit.setRetirementAge(h, p, age)];
  yield ["is born in December", edit.setBirthMonth(h, p, 12)];
  for (const amount of MONEY) yield [`spends ${amount}`, edit.updatePerson(h, p, { spending: { ...person.spending, amount_annual: amount } })];
  if (edit.homeRegion(h, person) !== undefined) for (const region of regions[country].slice(0, 3)) yield [`lives in ${region}`, edit.setHomeRegion(h, p, region)];
  if (h.people.length > 1) yield ["remove", edit.removePerson(h, p)];
  yield ["add a job", edit.addJob(h, p)];
  for (const kind of Object.keys(accountChoices(country))) yield [`add ${kind}`, edit.addAccount(h, p, kind)];
  for (const kind of Object.keys(edit.NEW_DEBTS)) yield [`add ${kind} debt`, edit.addItem(h, p, "debts", edit.newDebt(h, kind))];
  yield ["add a home", edit.addItem(h, p, "housing", edit.newHome(edit.freeId(h, "home")))];
  yield ["add a rental", edit.addItem(h, p, "housing", edit.newRental(edit.freeId(h, "rental")))];
  yield ["add a child", edit.addItem(h, p, "children", edit.newChild(h, country))];

  for (const list of ["jobs", "accounts", "debts", "housing", "children"])
    for (const [i, item] of (person[list] ?? []).entries()) {
      const set = (label, change) => [`${list} ${i} ${label}`, edit.updateItem(h, p, list, i, change)];
      if (list !== "accounts" || edit.canRemoveAccount(person, i)) yield [`remove ${list} ${i}`, edit.removeItem(h, p, list, i)];
      if (list === "jobs") for (const [label, change] of [...typed(item, { salary_annual: MONEY, net_profit_annual: MONEY }), ...texts(item, "company", "business")]) yield set(label, change);
      if (list === "children")
        for (const [label, change] of [...typed(item, { birth_year: [1900, 1990, 2020, 2050, 2200], cost_override_annual: MONEY, college_cost_annual: MONEY }), ...texts(item, "name")]) yield set(label, change);
      if (list === "housing") {
        for (const [label, change] of homeEdits(item)) yield set(label, change);
        if (item.kind === "home") {
          for (const purchase_price of FEW) yield set(`price paid ${purchase_price}`, { purchase_price });
          yield set("worth what was paid", { current_value: undefined });
          yield set("mortgage", { mortgage: { balance: Math.round(item.purchase_price * 0.6), rate_pct: 6, remaining_months: 300 } });
          if (item.mortgage) yield [`${list} ${i} without a mortgage`, edit.removeMortgage(h, p, i)];
        }
        for (const [label, change] of typed(item.mortgage ?? {}, { balance: MONEY, rate_pct: RATE, remaining_months: [1, 1200] }))
          yield set(label, { mortgage: { ...item.mortgage, ...change } });
      }
      if (list === "debts" && item.kind === "credit_card") {
        for (const strategy of ["minimum", "full_balance", "fixed"]) yield set(strategy, edit.cardPayment(strategy));
        for (const [label, change] of typed(item, { balance: MONEY, rate_pct: RATE, credit_limit: MONEY, payment_monthly: MONEY })) yield set(label, change);
      } else if (list === "debts" && edit.loanTerms(item)) {
        for (const [label, change] of typed(edit.loanTerms(item), { balance: MONEY })) yield set(label, edit.loanChange(item, change));
        const interest = edit.monthlyInterest({ ...item, ...edit.loanTerms(item) });
        for (const payment_monthly of [Math.floor(interest * 100 + 1) / 100, 5000000]) yield set(`pays ${payment_monthly}`, edit.loanChange(item, { payment_monthly }));
        for (const rate_pct of RATE) yield set(`rate ${rate_pct}`, edit.loanChange(item, { rate_pct }));
      }
      if (list === "accounts") yield* accountEdits(h, p, person, item, i, set);
    }
  for (const { position } of edit.savingsChoices(person))
    for (const cash_floor of FEW) yield [`invest in ${position} above ${cash_floor}`, edit.setSavings(h, p, { position, cash_floor })];
  yield ["do not invest", edit.setSavings(h, p, undefined)];

  if (country === "US") {
    for (const age of [62, 70]) yield [`Social Security at ${age}`, us.setClaimAge(h, p, age)];
    for (const amount of [...MONEY.slice(0, 3), undefined]) yield [`a benefit of ${amount}`, us.setBenefit(h, p, amount)];
    for (const costs of [undefined, "typical", 0, 3000]) yield [`medical costs ${costs}`, us.setMedicalCosts(h, p, costs)];
    for (const pays of [true, false]) yield [`Medicare ${pays}`, us.setMedicare(h, p, pays)];
    for (const monthly of [undefined, 0, 150, 5000000]) yield [`insurance from pay ${monthly}`, us.setPayrollPremium(h, p, monthly)];
    if (us.needsInsurance(person) && us.ownInsurance(person) !== "other") {
      const insured = us.setOwnInsurance(h, p, 9000);
      for (const premium of [undefined, ...FEW, 9000]) yield [`their own insurance ${premium}`, us.setOwnInsurance(h, p, premium)];
      for (const price of [undefined, ...FEW, 750]) yield [`marketplace insurance ${price}`, us.setMarketplace(insured, p, price)];
    }
  }
  if (country === "CA") {
    for (const age of [60, 70]) yield [`CPP at ${age}`, ca.setCanadaPensionAge(h, p, age)];
    for (const age of [65, 70]) yield [`OAS at ${age}`, ca.setOldAgeSecurityAge(h, p, age)];
    for (const amount of [undefined, 0, 1, 1000]) yield [`CPP of ${amount}`, ca.setCanadaPension(h, p, amount)];
    for (const years of within(0, ca.adultYears(person.age), 5)) yield [`${years} years in Canada`, ca.setYearsInCanada(h, p, years)];
  }
}

function* accountEdits(h, p, person, account, i, set) {
  const kind = accountKind(account.kind);
  for (const [label, change] of typed(account, { balance: MONEY, pretax_balance: MONEY, roth_balance: FEW, opening_room: MONEY })) yield set(label, change);
  if (kind?.room) yield set("room", { opening_room: 5000 });
  if (account.kind === "hsa") for (const coverage of ["family", "individual"]) yield set(coverage, { coverage });
  if (kind?.plan) {
    yield set("Roth balance", { roth_balance: 1000 });
    yield [`accounts ${i} of an old job`, edit.setPlanJob(h, p, i, undefined)];
    const job = (person.jobs ?? []).findIndex((item) => item.kind !== "self_employed");
    if (job >= 0) yield [`accounts ${i} of job ${job}`, edit.setPlanJob(h, p, i, job)];
    if (account.job === undefined) return;
    for (const percent of SHARE) {
      yield set(`pretax ${percent}`, { pretax_contrib_pct: percent });
      yield set(`Roth ${percent}`, { roth_contrib_pct: percent });
    }
    if ((account.match_tiers ?? []).length > 1) return;
    const [tier] = account.match_tiers ?? [];
    yield set("no match", { match_tiers: undefined });
    for (const match_pct of [...SHARE, 1000]) yield set(`match ${match_pct}`, { match_tiers: [{ match_pct, up_to_pay_pct: tier?.up_to_pay_pct ?? 6 }] });
    if (tier) for (const up_to_pay_pct of SHARE) yield set(`match up to ${up_to_pay_pct}`, { match_tiers: [{ ...tier, up_to_pay_pct }] });
  } else if (kind?.yearly) {
    const saves = edit.contributionTo(person, account);
    if (saves !== "other" && (saves !== undefined || edit.canContribute(person, account)))
      for (const amount of [undefined, 0, 3000, 5000000, "limit"]) yield [`accounts ${i} saves ${amount}`, edit.setContribution(h, p, i, amount)];
  }
}

const results = {};
/** What an edit makes, as `HouseholdEditor` has it; undefined when it cannot be made. */
const made = (before, next) => (typeof next === "string" ? undefined : edit.followPay(before, next, rates));

/** One of everything that the form can add, for a couple. */
function withEverything(country) {
  const single = edit.newHousehold(2026, country);
  const two = edit.addPerson(single);
  let h = edit.setMarried(two, two.people[0].id, two.people[1].id, true);
  const add = (next) => {
    if (typeof next !== "string") h = next;
  };
  for (const [kind] of Object.entries(accountChoices(country)).filter(([kind]) => kind !== "bank")) {
    add(edit.addAccount(h, 0, kind));
    const position = h.people[0].accounts.length - 1;
    if (edit.canContribute(h.people[0], h.people[0].accounts[position])) add(edit.setContribution(h, 0, position, 3000));
  }
  for (const kind of Object.keys(edit.NEW_DEBTS)) add(edit.addItem(h, 0, "debts", edit.newDebt(h, kind)));
  add(edit.addItem(h, 0, "children", edit.newChild(h, country)));
  for (const action of ["buy_home", "sell_home", "start_rental", "end_rental", "recurring_expense", "change_spending", "change_job"])
    add(edit.addEvent(h, action, regions, rates));
  return h;
}

/** Two people and a child whose names were all emptied. */
function withoutNames(country) {
  const two = edit.addPerson(edit.newHousehold(2026, country));
  const parents = edit.addItem(two, 0, "children", edit.newChild(two, country));
  return { ...parents, people: parents.people.map((person) => ({ ...person, name: "", children: person.children?.map((child) => ({ ...child, name: "" })) })) };
}

const newOnes = COUNTRY_CODES.flatMap((code) => [
  [`new in ${code}`, edit.newHousehold(2026, code)],
  [`new in ${code} without names`, withoutNames(code)],
  [`everything in ${code}`, withEverything(code)],
]);
const starts = { ...Object.fromEntries(newOnes), ...examples, ...linked };
let seed = 7;
const random = (below) => {
  seed = (seed * 1103515245 + 12345) % 2147483648;
  return Math.floor((seed / 2147483648) * below);
};
for (const [name, start] of Object.entries(starts)) {
  results[`${name}: unchanged`] = start;
  for (const [label, next] of edits(start)) {
    const household = made(start, next);
    if (household) results[`${name}: ${label}`] = household;
  }
  for (let walk = 0; walk < WALKS; walk++) {
    let household = start;
    const steps = [];
    while (steps.length < 6) {
      const choices = [...edits(household)];
      const [label, next] = choices[random(choices.length)];
      steps.push(label);
      household = made(household, next) ?? household;
      results[`${name}: ${steps.join(", ")}`] = household;
    }
  }
}
console.log(JSON.stringify(results));
