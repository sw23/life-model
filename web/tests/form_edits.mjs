// Prints what each edit the form offers makes of each household on stdin, as {"household: edit": household}.
// test_form_edits.py gives the results to the simulator.
import * as edit from "../src/household/edit.ts";

const examples = JSON.parse(await new Response(process.stdin).text());
const results = {};

for (const [name, start] of Object.entries({ new: edit.newHousehold(2026), ...examples })) {
  const add = (label, household) => {
    if (typeof household !== "string") results[`${name}: ${label}`] = household; // a string says why it cannot be done
  };
  add("unchanged", start);
  add("starts a year later", edit.setYears(start, { start_year: start.meta.start_year + 1 }));
  add("starts a year earlier", edit.setYears(start, { start_year: start.meta.start_year - 1 }));
  add("add a person", edit.addPerson(start));
  const { id } = edit.addPerson(start).people.at(-1);
  if (start.people.length === 1) add("add a spouse", edit.setMarried(edit.addPerson(start), start.people[0].id, id, true));
  if (start.people.length === 2) add("divorce", edit.setMarried(start, start.people[0].id, start.people[1].id, false));
  for (const action of Object.keys(edit.EVENT_ACTIONS)) add(`add ${action}`, edit.addEvent(start, action, "CA"));

  start.people.forEach((person, p) => {
    const addTo = (label, household) => add(`${person.name}: ${label}`, household);
    if (start.people.length > 1) addTo("remove", edit.removePerson(start, p));
    addTo("three years older", edit.setAge(start, p, person.age + 3));
    addTo("three years younger", edit.setAge(start, p, person.age - 3));
    addTo("born in December", edit.setBirthMonth(start, p, 12));
    addTo("add a job", edit.addJob(start, p));
    addTo("add a home", edit.addItem(start, p, "housing", edit.newHome(edit.freeId(start, "home"))));
    addTo("add a rental", edit.addItem(start, p, "housing", edit.newRental(edit.freeId(start, "rental"))));
    addTo("add a child", edit.addItem(start, p, "children", edit.newChild(start)));
    for (const kind of Object.keys(edit.NEW_ACCOUNTS)) addTo(`add ${kind}`, edit.addAccount(start, p, kind));
    addTo("stop investing", edit.setSavings(start, p, undefined));
    for (const { position } of edit.savingsChoices(person))
      addTo(`invest in account ${position}`, edit.setSavings(start, p, { position, cash_floor: 5000 }));
    for (const list of ["jobs", "accounts", "housing", "children"])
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
