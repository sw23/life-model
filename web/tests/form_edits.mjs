// Reads {examples: {name: household}, regions: {country: codes}, rates: {name: percent}}, and prints what each edit the
// form offers makes of each example, of a new household in each country and of those in linked_households.mjs, as
// {"household: edit": household}.
// test_form_edits.py gives the results to the simulator.
import * as ca from "../src/household/countries/ca.ts";
import { accountChoices, accountKind, COUNTRIES, COUNTRY_CODES, countryOf, householdCountry } from "../src/household/countries/index.ts";
import * as us from "../src/household/countries/us.ts";
import { setCountry } from "../src/household/country.ts";
import * as edit from "../src/household/edit.ts";
import { linked } from "./linked_households.mjs";

const { examples, regions, rates } = JSON.parse(await new Response(process.stdin).text());
const results = {};

/** `household` with a country and a currency on everything that can have them. */
function withPlaces(household, country) {
  const place = { country, currency: COUNTRIES[country].currency.code };
  const lists = ["accounts", "jobs", "debts", "housing", "insurance"];
  const placed = (person) =>
    lists.flatMap((list) => (person[list] ? [[list, person[list].map((item) => ({ ...item, ...place }))]] : []));
  return { ...household, people: household.people.map((person) => ({ ...person, ...Object.fromEntries(placed(person)) })) };
}

/** Someone's edits that only one country's fields make: [label, household] each. */
const countryEdits = {
  US: function* (start, p) {
    const person = start.people[p];
    const withoutJobs = (household) => (person.jobs ?? []).reduce((h) => edit.removeItem(h, p, "jobs", 0), household);
    if (us.socialSecurity(person)) {
      for (const age of [62, 70]) yield [`claim at ${age}`, us.setClaimAge(start, p, age)];
      const stated = us.setBenefit(start, p, 2200);
      yield ["benefit from the statement", stated];
      yield ["benefit from the statement, then none", us.setBenefit(stated, p, undefined)];
      yield ["benefit from the statement, then no jobs", withoutJobs(stated)];
      // An event at an age they have passed would be an error.
      if (!start.events) yield ["retired at 68", edit.setAge(withoutJobs(stated), p, 68)];
    }
    for (const costs of [undefined, "typical", 2000]) yield [`medical bills ${costs}`, us.setMedicalCosts(start, p, costs)];
    for (const pays of [true, false]) yield [`Medicare ${pays}`, us.setMedicare(start, p, pays)];
    yield ["insurance from pay", us.setPayrollPremium(start, p, 150)];
    if (person.age < 60) {
      const early = edit.setRetirementAge(start, p, 60);
      yield ["retire at 60", early];
      const insured = us.setOwnInsurance(early, p, 9000);
      yield ["add insurance until Medicare", insured];
      yield ["add marketplace insurance until Medicare", us.setMarketplace(insured, p, 750)];
      yield ["insurance, then retire at 67", edit.setRetirementAge(insured, p, 67)];
      yield ["insurance, then no jobs", withoutJobs(insured)];
    }
  },
  CA: function* (start, p) {
    const person = start.people[p];
    for (const age of [60, 70]) yield [`CPP at ${age}`, ca.setCanadaPensionAge(start, p, age)];
    for (const age of [66, 70]) yield [`OAS at ${age}`, ca.setOldAgeSecurityAge(start, p, age)];
    yield ["no CPP", ca.setCanadaPension(start, p, undefined)];
    yield ["new in Canada", ca.setYearsInCanada(start, p, 0)];
    // An RRSP has to be a RRIF by then, which the simulator says.
    if (person.accounts.some(({ kind }) => kind === "rrsp")) return;
    const retired = edit.setAge((person.jobs ?? []).reduce((h) => edit.removeItem(h, p, "jobs", 0), start), p, 72);
    yield ["retired at 72", retired];
    yield ["retired at 72, CPP from 60", ca.setCanadaPensionAge(retired, p, 60)];
  },
};

for (const [name, start] of Object.entries({
  ...Object.fromEntries(COUNTRY_CODES.map((code) => [`new in ${code}`, edit.newHousehold(2026, code)])),
  ...examples,
  ...linked,
})) {
  const add = (label, household) => {
    if (typeof household !== "string") results[`${name}: ${label}`] = household; // a string says why it cannot be done
  };
  add("unchanged", start);
  add("starts a year later", edit.setYears(start, { start_year: start.meta.start_year + 1 }));
  const country = householdCountry(start);
  for (const other of COUNTRY_CODES.filter((code) => code !== country)) {
    const abroad = setCountry(start, other).household;
    add(`move to ${other}`, abroad);
    add(`move to ${other} and back`, setCountry(abroad, country).household);
    if (country !== undefined) add(`items say where they are: move to ${other}`, setCountry(withPlaces(start, country), other).household);
  }
  // Canada's tax rules start in 2026.
  if (country !== "CA") add("starts a year earlier", edit.setYears(start, { start_year: start.meta.start_year - 1 }));
  add("add a person", edit.addPerson(start));
  const { id } = edit.addPerson(start).people.at(-1);
  if (start.people.length === 1) add("add a spouse", edit.setMarried(edit.addPerson(start), start.people[0].id, id, true));
  if (country === "CA" && start.people.length === 1) {
    const tax_history = { canada: { last_lived_in_own_home: start.meta.start_year - 1 } };
    const both = [0, 1].reduce((household, p) => edit.updatePerson(household, p, { tax_history }), edit.addPerson(start));
    const tax_elections = [{ election: "child_benefit_recipient", person: id }];
    add("a spouse who sold a home, removed", edit.removePerson({ ...both, tax_elections }, 1));
  }
  if (start.people.length >= 2) {
    const [a, b] = start.people.map(({ id }) => id);
    add("divorce", edit.setMarried(start, a, b, false));
    add("divorce, then married", edit.setMarried(edit.setMarried(start, a, b, false), a, b, true));
  }
  if (edit.canEditRates(start))
    for (const rate of Object.keys(edit.RATES)) {
      for (const percent of [0, 2.5, 20]) add(`${rate} ${percent}%`, edit.setRate(start, rate, percent));
      add(`usual ${rate}`, edit.setRate(start, rate, undefined));
    }
  for (const action of Object.keys(edit.eventChoices(start, regions))) add(`add ${action}`, edit.addEvent(start, action, regions, rates));

  start.people.forEach((person, p) => {
    const addTo = (label, household) => add(`${person.name}: ${label}`, household);
    if (start.people.length > 1) addTo("remove", edit.removePerson(start, p));
    addTo("three years older", edit.setAge(start, p, person.age + 3));
    addTo("three years younger", edit.setAge(start, p, person.age - 3));
    addTo("born in December", edit.setBirthMonth(start, p, 12));
    if (edit.homeRegion(start, person) !== undefined)
      for (const region of regions[country].slice(0, 2)) addTo(`live in ${region}`, edit.setHomeRegion(start, p, region));
    if (country === "US" && edit.homeRegion(start, person) !== undefined)
      addTo("live in the household's state", edit.setHomeRegion(start, p, ""));
    addTo("add a job", edit.addJob(start, p));
    for (const [label, household] of countryEdits[country]?.(start, p) ?? []) addTo(label, household);
    // Someone with a home has no first one to withdraw for.
    if (!start.events?.some(({ action }) => action === "fhsa_withdrawal")) addTo("add a home", edit.addItem(start, p, "housing", edit.newHome(edit.freeId(start, "home"))));
    addTo("add a rental", edit.addItem(start, p, "housing", edit.newRental(edit.freeId(start, "rental"))));
    addTo("add a child", edit.addItem(start, p, "children", edit.newChild(start, countryOf(start, person))));
    for (const kind of Object.keys(accountChoices(country))) addTo(`add ${kind}`, edit.addAccount(start, p, kind));
    for (const kind of Object.keys(edit.NEW_DEBTS)) addTo(`add ${kind} debt`, edit.addItem(start, p, "debts", edit.newDebt(start, kind)));
    (person.debts ?? []).forEach((debt, i) => {
      const change = (label, fields) => addTo(`debt ${i} ${label}`, edit.updateItem(start, p, "debts", i, fields));
      if (debt.kind === "credit_card")
        for (const strategy of ["minimum", "full_balance", "fixed"]) change(`paid ${strategy}`, edit.cardPayment(strategy));
      if (edit.loanTerms(debt)) {
        change("owes more", edit.loanChange(debt, { balance: 30000 }));
        change("owes nothing", edit.loanChange(debt, { balance: 0 }));
        change("costs less interest", edit.loanChange(debt, { rate_pct: 0 }));
        change("is paid faster", edit.loanChange(debt, { payment_monthly: 2000 }));
      }
    });
    for (const age of [55, 70]) addTo(`retire at ${age}`, age >= person.age ? edit.setRetirementAge(start, p, age) : "no");
    for (const kind of Object.keys(accountChoices(country)).filter((kind) => accountKind(kind).yearly)) {
      const opened = edit.addAccount(start, p, kind);
      const position = opened.people[p].accounts.length - 1;
      if (!edit.canContribute(opened.people[p], opened.people[p].accounts[position])) continue;
      for (const amount of [3000, "limit"]) {
        const saving = edit.setContribution(opened, p, position, amount);
        addTo(`add ${kind} saving ${amount}`, saving);
        addTo(`${kind} saving ${amount}, then retire at 50`, person.age < 50 ? edit.setRetirementAge(saving, p, 50) : "no");
        addTo(`${kind} saving ${amount}, then no jobs`, (person.jobs ?? []).reduce((h) => edit.removeItem(h, p, "jobs", 0), saving));
      }
    }
    (person.accounts ?? []).forEach(({ kind, job }, i) => {
      if (kind === "401k" && job !== undefined) addTo(`leave the job of account ${i}`, edit.setPlanJob(start, p, i, undefined));
    });
    addTo("stop investing", edit.setSavings(start, p, undefined));
    for (const { position } of edit.savingsChoices(person))
      addTo(`invest in account ${position}`, edit.setSavings(start, p, { position, cash_floor: 5000 }));
    (person.housing ?? []).forEach((home, i) => home.mortgage && addTo(`remove the mortgage of housing ${i}`, edit.removeMortgage(start, p, i)));
    for (const list of ["jobs", "accounts", "debts", "housing", "children"])
      (person[list] ?? []).forEach((_, i) => {
        if (list !== "accounts" || edit.canRemoveAccount(person, i))
          addTo(`remove ${list} ${i}`, edit.removeItem(start, p, list, i));
      });
  });

  // A purchase from a file need not say what is paid down.
  const buys = edit.addEvent(start, "buy_home", regions, rates);
  const bought = buys.events.length - 1;
  const { down_payment: _, home: planned, ...purchase } = buys.events[bought];
  for (const [how, home] of [["with a loan", planned], ["without a loan", edit.merge(planned, { mortgage: undefined })]]) {
    const event = { ...purchase, home };
    const unsaid = { ...start, events: [...(start.events ?? []), event] };
    const label = `buy_home ${how}, not saying what is paid`;
    const change = (what, amounts) =>
      add(`${label}, then ${what}`, edit.updateEvent(unsaid, bought, edit.financed(event, amounts, { rate_pct: 6, term_years: 30 })));
    add(label, unsaid);
    change("the price", { purchase_price: 320000 });
    change("what is paid", { down_payment: 90000 });
  }

  const raised = edit.addEvent(start, "change_job", regions, rates);
  if (typeof raised !== "string") {
    const last = raised.events.length - 1;
    const { job, person } = raised.events[last];
    const p = start.people.findIndex(({ id }) => id === person);
    const j = raised.people[p].jobs.findIndex(({ id }) => id === job);
    /** Another edit, as `HouseholdEditor` makes each. */
    const then = (label, before, make) => {
      const next = edit.followPay(before, make(before), rates);
      add(`change_job added, ${label}`, next);
      return next;
    };
    const changed = (change) => (household) => edit.updateEvent(household, last, change);
    then("two years later", raised, changed({ at: { year: start.meta.start_year + 7 } }));
    const ended = then("the job ends", raised, changed({ stop: true, salary_annual: undefined }));
    then("the job goes on", ended, changed({ stop: undefined, salary_annual: edit.salaryAt(ended, ended.events[last], rates) }));
    const paid = then("then the salary", raised, (h) => edit.updateItem(h, p, "jobs", j, { salary_annual: 120000 }));
    then("then the salary, two years later", paid, changed({ at: { year: start.meta.start_year + 7 } }));
    then("then the raise", raised, (h) => edit.updateItem(h, p, "jobs", j, { raise_pct: 1 }));
    if (edit.canEditRates(start)) then("then growth of pay", raised, (h) => edit.setRate(h, "wage_growth", 5));
    then("then the first year", raised, (h) => edit.setYears(h, { start_year: start.meta.start_year + 1 }));
    const atAge = then("at an age", raised, changed({ at: { age: raised.people[p].age + 5 } }));
    then("at an age, then the age", atAge, (h) => edit.setAge(h, p, h.people[p].age - 2));
    const another = edit.addItem(raised, p, "jobs", { ...edit.newJob("another_job"), salary_annual: 30000 });
    then("for another job", another, changed({ job: "another_job" }));
    const again = edit.addEvent(raised, "change_job", regions, rates);
    const twice = edit.updateEvent(again, last + 1, { at: { year: start.meta.start_year + 8 } });
    then("twice, then the salary", edit.followPay(again, twice, rates), (h) => edit.updateItem(h, p, "jobs", j, { salary_annual: 120000 }));
    then("then no job", raised, (h) => edit.removeItem(h, p, "jobs", j));
    for (const other of COUNTRY_CODES.filter((code) => code !== country)) then(`then ${other}`, raised, (h) => setCountry(h, other).household);
  }

  (start.events ?? []).forEach((event, i) => {
    add(`remove event ${i}`, edit.removeEvent(start, i));
    for (const { id, name } of start.people)
      if (event.action !== "change_job" && Object.hasOwn(edit.EVENT_ACTIONS, event.action)) add(`event ${i} is ${name}'s`, edit.updateEvent(start, i, { person: id }));
  });
}

// A new salary goes by the household's own growth of pay: that of each scenario, or one that it sets itself.
const paths = { wage_growth_pct: { 2027: 9, 2029: -1 }, inflation_pct: { 2028: 6 } };
const economies = Object.keys(rates.scenarios).map((scenario) => [scenario, { scenario }]);
for (const [name, more, economy] of [
  ...economies,
  ["rates by year", {}, { mode: "path", wage_growth_pct: 1, paths }],
  ["high_inflation, and rates by year", { scenario: "high_inflation" }, { mode: "path", paths }],
  ["recession, at its own rates", { scenario: "recession" }, { mode: "fixed", wage_growth_pct: 5 }],
]) {
  const fresh = edit.newHousehold(2026);
  const start = { ...fresh, meta: { ...fresh.meta, end_year: 2040, ...more }, ...(economy && { economy }) };
  const raised = edit.addEvent(start, "change_job", regions, rates);
  const growth = edit.priceGrowth(start, 2034, rates);
  results[`paid with ${name}`] = { household: raised, growth };
}

// An event told by the age of its person, or by the year, is in the same year.
for (const [birth, start] of [[1, 1], [6, 1], [12, 1], [3, 6], [6, 6], [9, 6]]) {
  const fresh = edit.newHousehold(2026);
  const begun = { ...fresh, meta: { ...fresh.meta, end_year: 2035, start: `2026-${String(start).padStart(2, "0")}` } };
  const born = edit.setBirthMonth(begun, 0, birth);
  const event = { ...edit.addEvent(born, "one_time_expense", regions, rates).events[0] };
  for (const year of [2026, 2031]) {
    const timed = (at) => ({ ...born, events: [{ ...event, at }] });
    const byAge = timed(edit.timedBy(timed({ year }), { ...event, at: { year } }, "age"));
    const back = timed(edit.timedBy(byAge, byAge.events[0], "year"));
    results[`timed in ${year}: born in ${birth}, from ${start}`] = { byAge, back, year };
  }
}
console.log(JSON.stringify(results));
