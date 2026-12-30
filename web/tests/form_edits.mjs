// Prints what each edit the form offers makes of each household on stdin, as {"household: edit": household}.
// test_form_edits.py gives the results to the simulator.
import { setCountry } from "../src/household/country.ts";
import * as edit from "../src/household/edit.ts";

const examples = JSON.parse(await new Response(process.stdin).text());
const results = {};

for (const [name, start] of Object.entries({
  new: edit.newHousehold(2026),
  "new in Canada": edit.newHousehold(2026, "CA"),
  ...examples,
})) {
  const add = (label, household) => {
    if (typeof household !== "string") results[`${name}: ${label}`] = household; // a string says why it cannot be done
  };
  add("unchanged", start);
  add("starts a year later", edit.setYears(start, { start_year: start.meta.start_year + 1 }));
  const inCanada = edit.householdCountry(start) === "CA";
  const abroad = setCountry(start, inCanada ? "US" : "CA").household;
  add("move to the other country", abroad);
  add("move to the other country and back", setCountry(abroad, inCanada ? "CA" : "US").household);
  // Canada's tax rules start in 2026.
  if (!inCanada) add("starts a year earlier", edit.setYears(start, { start_year: start.meta.start_year - 1 }));
  add("add a person", edit.addPerson(start));
  const { id } = edit.addPerson(start).people.at(-1);
  if (start.people.length === 1) add("add a spouse", edit.setMarried(edit.addPerson(start), start.people[0].id, id, true));
  if (start.people.length === 2) add("divorce", edit.setMarried(start, start.people[0].id, start.people[1].id, false));
  if (edit.canEditRates(start))
    for (const rate of Object.keys(edit.RATES)) {
      for (const percent of [0, 2.5, 20]) add(`${rate} ${percent}%`, edit.setRate(start, rate, percent));
      add(`usual ${rate}`, edit.setRate(start, rate, undefined));
    }
  for (const action of Object.keys(edit.eventChoices(start))) add(`add ${action}`, edit.addEvent(start, action, "CA"));

  start.people.forEach((person, p) => {
    const addTo = (label, household) => add(`${person.name}: ${label}`, household);
    if (start.people.length > 1) addTo("remove", edit.removePerson(start, p));
    addTo("three years older", edit.setAge(start, p, person.age + 3));
    addTo("three years younger", edit.setAge(start, p, person.age - 3));
    addTo("born in December", edit.setBirthMonth(start, p, 12));
    if (!inCanada && edit.homeState(person) !== undefined)
      for (const state of ["NY", ""]) addTo(`live in ${state || "the household's state"}`, edit.setHomeState(start, p, state));
    addTo("add a job", edit.addJob(start, p));
    if (edit.socialSecurity(person)) {
      for (const age of [62, 70]) addTo(`claim at ${age}`, edit.setClaimAge(start, p, age));
      const stated = edit.setBenefit(start, p, 2200);
      addTo("benefit from the statement", stated);
      addTo("benefit from the statement, then none", edit.setBenefit(stated, p, undefined));
      addTo("benefit from the statement, then no jobs", (person.jobs ?? []).reduce((h) => edit.removeItem(h, p, "jobs", 0), stated));
      // An event at an age they have passed would be an error.
      if (!start.events) addTo("retired at 68", edit.setAge((person.jobs ?? []).reduce((h) => edit.removeItem(h, p, "jobs", 0), stated), p, 68));
    }
    if (inCanada) {
      for (const age of [60, 70]) addTo(`CPP at ${age}`, edit.setCanadaPensionAge(start, p, age));
      for (const age of [66, 70]) addTo(`OAS at ${age}`, edit.setOldAgeSecurityAge(start, p, age));
      addTo("no CPP", edit.setCanadaPension(start, p, undefined));
      addTo("new in Canada", edit.setYearsInCanada(start, p, 0));
      const retired = edit.setAge((person.jobs ?? []).reduce((h) => edit.removeItem(h, p, "jobs", 0), start), p, 72);
      addTo("retired at 72", retired);
      addTo("retired at 72, CPP from 60", edit.setCanadaPensionAge(retired, p, 60));
    }
    addTo("add a home", edit.addItem(start, p, "housing", edit.newHome(edit.freeId(start, "home"))));
    addTo("add a rental", edit.addItem(start, p, "housing", edit.newRental(edit.freeId(start, "rental"))));
    addTo("add a child", edit.addItem(start, p, "children", edit.newChild(start, inCanada ? "CA" : "US")));
    for (const kind of Object.keys(edit.NEW_ACCOUNTS[inCanada ? "CA" : "US"])) addTo(`add ${kind}`, edit.addAccount(start, p, kind));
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
    for (const kind of inCanada ? ["rrsp", "tfsa"] : ["traditional_ira", "roth_ira", "hsa"]) {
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
    if (!inCanada) for (const costs of [undefined, "typical", 2000]) addTo(`medical bills ${costs}`, edit.setMedicalCosts(start, p, costs));
    if (!inCanada) for (const pays of [true, false]) addTo(`Medicare ${pays}`, edit.setMedicare(start, p, pays));
    if (!inCanada) addTo("insurance from pay", edit.setPayrollPremium(start, p, 150));
    if (!inCanada && person.age < 60) {
      const early = edit.setRetirementAge(start, p, 60);
      addTo("retire at 60", early);
      const insured = edit.setOwnInsurance(early, p, 9000);
      addTo("add insurance until Medicare", insured);
      addTo("add marketplace insurance until Medicare", edit.setMarketplace(insured, p, 750));
      addTo("insurance, then retire at 67", edit.setRetirementAge(insured, p, 67));
      addTo("insurance, then no jobs", (person.jobs ?? []).reduce((h) => edit.removeItem(h, p, "jobs", 0), insured));
    }
    (person.accounts ?? []).forEach(({ kind, job }, i) => {
      if (kind === "401k" && job !== undefined) addTo(`leave the job of account ${i}`, edit.setPlanJob(start, p, i, undefined));
    });
    addTo("stop investing", edit.setSavings(start, p, undefined));
    for (const { position } of edit.savingsChoices(person))
      addTo(`invest in account ${position}`, edit.setSavings(start, p, { position, cash_floor: 5000 }));
    for (const list of ["jobs", "accounts", "debts", "housing", "children"])
      (person[list] ?? []).forEach((_, i) => {
        if (list !== "accounts" || edit.canRemoveAccount(person, i))
          addTo(`remove ${list} ${i}`, edit.removeItem(start, p, list, i));
      });
  });

  (start.events ?? []).forEach((event, i) => {
    add(`remove event ${i}`, edit.removeEvent(start, i));
    for (const { id, name } of start.people)
      if (event.action !== "change_job") add(`event ${i} is ${name}'s`, edit.updateEvent(start, i, { person: id }));
  });
}
console.log(JSON.stringify(results));
