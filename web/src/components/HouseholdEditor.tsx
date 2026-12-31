import { type RefObject, useRef } from "react";
import { followAccepted } from "../household/accepted";
import {
  addAccount,
  addItem,
  addJob,
  addPerson,
  areMarried,
  birthMonth,
  canRemoveAccount,
  contributionTo,
  count,
  followPay,
  freeId,
  homeRegion,
  isEditableDebt,
  NEW_DEBTS,
  newChild,
  newDebt,
  newHome,
  newRental,
  questionToRemove,
  removeItem,
  removeMortgage,
  removePerson,
  savingsChoices,
  setAge,
  setBirthMonth,
  setHomeRegion,
  setMarried,
  setRetirementAge,
  setSavings,
  setYears,
  takesContribution,
  updateItem,
  updatePerson,
} from "../household/edit";
import { type Lost, setCountry } from "../household/country";
import type { Notes } from "../household/links";
import {
  accountChoices,
  accountKind,
  accountName,
  COUNTRIES,
  COUNTRY_CODES,
  type Country,
  countryOf,
  formOf,
  householdCountry,
  isCountry,
} from "../household/countries";
import type { Catalog } from "../engine/types";
import type { Account, Household, Housing, Person, PersonLists } from "../household/types";
import { goOn, type Unfinished } from "../household/unfinished";
import { COUNTRY_FIELDS } from "./countries";
import { DebtEntry } from "./DebtEntry";
import { AddMenu, Entry } from "./Entry";
import { EventsCard } from "./EventsCard";
import { GrowthFields } from "./GrowthFields";
import { RetirementAccount } from "./RetirementAccount";
import { OwnedHomeFields, RentalFields } from "./HousingFields";
import { CurrencySymbol, type DraftRef, EditingContext, MAX_AGE, NumberField, SelectField, TextField, useMoney, YearField } from "./fields";

const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
].map((label, i) => ({ value: String(i + 1), label }));

/** Lists the form does not edit, or not all of: [field, one, many]. */
const OTHER_ITEMS = [
  ["debts", "other debt", "other debts"],
  ["insurance", "insurance policy", "insurance policies"],
  ["public_pensions", "public pension", "public pensions"],
  ["dependents", "other dependent", "other dependents"],
  ["contribution_plans", "contribution plan", "contribution plans"],
  ["giving", "donation", "donations"],
] as const;

interface Props {
  household: Household;
  catalog: Catalog;
  onChange(household: Household): void;
  /** Say something, and offer to go back to a household if there is one. */
  onNotice(message: string, undo?: Household): void;
  onEditText(): void;
  /** Holds the number that is being typed. */
  draft: DraftRef;
  /** The number that the last visit left half typed. */
  unfinished: RefObject<Unfinished | null>;
}

export interface EditorProps extends Props {
  /** Change to `next`, which `remove` makes with notes of what else changed, asking first when that drops more than `expected`
   * events. */
  onRemove(what: string, remove: (notes: Notes) => Household, expected?: number): void;
}

export function HouseholdEditor(props: Props) {
  const { household, catalog, draft, unfinished } = props;
  const edited = useRef(household);
  const restore = (next: Household) => {
    edited.current = next;
    props.onChange(next);
  };
  const change = (edit: Household) => {
    const { from, next } = goOn(unfinished.current, household, edit);
    restore(followAccepted(from, followPay(from, next, catalog.rates)));
  };
  return (
    <EditingContext value={{ household, edited, restore, draft }}>
      <Cards {...props} onChange={change} />
    </EditingContext>
  );
}

function Cards(props: Props) {
  const { household, onChange, onNotice } = props;
  const tell = (what: string, next: Household, notes: Notes) => {
    onChange(next);
    if (notes.length > 0) onNotice([what, ...notes].join(" "), household);
  };
  const onRemove: EditorProps["onRemove"] = (what, remove, expected = 0) => {
    const notes: Notes = [];
    const next = remove(notes);
    const lost = (household.events?.length ?? 0) - (next.events?.length ?? 0) - expected;
    const also = `${count(lost, "event that depends", "events that depend")} on it`;
    if (lost <= 0 || confirm(`Remove “${what}”, and ${also}?`)) tell(`Removed “${what}”.`, next, notes);
  };
  const marry = (married: boolean) => {
    const notes: Notes = [];
    const next = setMarried(household, first.id, second.id, married, notes);
    tell(`${first.name} and ${second.name} are ${married ? "married" : "no longer married"}.`, next, notes);
  };
  const { meta, people } = household;
  const [first, second] = people;
  const lastYear = meta.end_year ?? meta.start_year + 50; // as the simulator has it
  return (
    <div className="editor">
      <section className="card">
        <h2>Household</h2>
        <TextField label="Household name" required value={meta.name} onChange={(name) => onChange({ ...household, meta: { ...meta, name } })} />
        <div className="row">
          <YearField
            label="First year"
            min={2000}
            value={meta.start_year}
            onChange={(start_year) => onChange(setYears(household, { start_year }))}
          />
          <YearField
            label="Last year"
            value={meta.end_year}
            onChange={(end_year) => onChange(setYears(household, { end_year }))}
          />
        </div>
        <p className="note">
          In {lastYear}:{" "}
          {people.map(({ name, age }) => `${name || "Unnamed"} at ${age + lastYear - meta.start_year}`).join(", ")}.
        </p>
        {people.length >= 2 && (
          <label className="check">
            <input
              type="checkbox"
              checked={areMarried(household, first.id, second.id)}
              onChange={({ target }) => marry(target.checked)}
            />
            {first.name} and {second.name} are married
          </label>
        )}
        <CountryField {...props} />
        <GrowthFields {...props} />
      </section>
      {people.map((person, index) => (
        <CurrencySymbol key={person.id} value={formOf(countryOf(household, person))?.currency.symbol ?? "$"}>
          <PersonCard {...props} {...{ person, index, onRemove }} />
        </CurrencySymbol>
      ))}
      <button type="button" className="add" onClick={() => onChange(addPerson(household))}>
        + Add a person
      </button>
      <CurrencySymbol value={formOf(countryOf(household, first))?.currency.symbol ?? "$"}>
        <EventsCard {...props} onRemove={onRemove} />
      </CurrencySymbol>
    </div>
  );
}

/** Where the household lives: its taxes, public pensions, accounts and currency. */
function CountryField({ household, catalog, onChange, onNotice }: Props) {
  const country = householdCountry(household);
  const [only, ...others] = (country && catalog.regions[country]) ?? [];
  const move = (next: Country) => {
    const { household: moved, lost } = setCountry(household, next);
    onChange(moved);
    onNotice(describeMove(country, next, moved, lost), household);
  };
  return (
    <>
      <SelectField
        label="Country"
        value={country ?? ""}
        options={[
          ...(country === undefined ? [{ value: "", label: "Set as text" }] : []),
          ...COUNTRY_CODES.map((code) => ({ value: code, label: COUNTRIES[code].name })),
        ]}
        onChange={(next) => isCountry(next) && move(next)}
      />
      {country && only && others.length === 0 && (
        <p className="note">
          {only} is the only {COUNTRIES[country].region.name} that can be simulated so far.
        </p>
      )}
    </>
  );
}

/** What to know about a household that has just moved: its currency, what it lost and what to check. */
function describeMove(from: Country | undefined, to: Country, moved: Household, lost: Lost): string {
  const { currency, inText } = COUNTRIES[to];
  const names = new Set([
    ...lost.accounts.map(({ kind }) => accountName(kind)),
    ...(lost.insurance.length > 0 ? ["insurance"] : []),
    ...(lost.events.length > 0 ? [count(lost.events.length, "event", "events")] : []),
    ...lost.records,
    ...(lost.randomDeaths ? ["random ages at death"] : []),
    ...(lost.lumpSums ? ["what a pension works out from a life table, such as a lump sum"] : []),
    ...(lost.lotFigures ? ["tax figures of investment lots"] : []),
  ]);
  const hasChildren = moved.people.some(({ children = [] }) => children.length > 0);
  return [
    ...(from !== undefined && COUNTRIES[from].currency.code === currency.code
      ? []
      : [`Amounts are now in ${currency.name}, with the same numbers as before.`]),
    ...(names.size > 0 ? [`Removed, since the simulator does not have them for ${inText}: ${[...names].join(", ")}.`] : []),
    `Check the public pensions${hasChildren ? " and children's costs" : ""}.`,
  ].join(" ");
}

/** The state, province or the like that someone lives in, of those the simulator has. */
function RegionField({ household, index, catalog, onChange }: Pick<Props, "household" | "catalog" | "onChange"> & { index: number }) {
  const person = household.people[index];
  const country = countryOf(household, person);
  const form = formOf(country);
  const region = homeRegion(household, person);
  if (!form || region === undefined) return null;
  const rate = catalog.flatRates[country];
  const { default_state } = household.meta;
  const unset =
    rate === undefined
      ? "Not set"
      : typeof default_state === "string" && default_state !== "DEFAULT"
        ? `${default_state} (household)`
        : `Other (${rate}% flat)`;
  const codes = new Set([...(catalog.regions[country] ?? []), ...(region ? [region] : [])]);
  return (
    <SelectField
      label={form.region.label}
      value={region}
      options={[
        // Without a rate for the others, a region has to be one of these.
        ...(rate !== undefined || region === "" ? [{ value: "", label: unset }] : []),
        ...[...codes].map((code) => ({ value: code, label: code })),
      ]}
      onChange={(code) => onChange(setHomeRegion(household, index, code))}
    />
  );
}

function PersonCard({
  household,
  person,
  index,
  catalog,
  onChange,
  onRemove,
  onNotice,
  onEditText,
}: EditorProps & { person: Person; index: number }) {
  const set = (change: Partial<Person>) => onChange(updatePerson(household, index, change));
  const add = <L extends keyof PersonLists>(list: L, item: PersonLists[L]) =>
    onChange(addItem(household, index, list, item));
  const update = <L extends keyof PersonLists>(list: L, position: number, change: Partial<PersonLists[L]>) =>
    onChange(updateItem(household, index, list, position, change));
  const drop = (list: keyof PersonLists, position: number, what: string) =>
    onRemove(what, (notes) => removeItem(household, index, list, position, notes));
  const country = countryOf(household, person);
  const form = formOf(country);
  const Fields = isCountry(country) ? COUNTRY_FIELDS[country] : undefined;
  const mine = { household, index, onChange, onEditText };
  const money = useMoney();
  const contributions = (person.accounts ?? []).filter((account) => {
    const contribution = takesContribution(account) ? contributionTo(person, account) : undefined;
    return contribution !== undefined && contribution !== "other";
  }).length;
  /** How many of the other items the form does have fields for. */
  const shown: Record<string, number> = {
    debts: (person.debts ?? []).filter(({ kind }) => isEditableDebt(kind)).length,
    public_pensions: (person.public_pensions ?? []).filter(({ program }) => form?.pensions.includes(program)).length,
    contribution_plans: contributions,
    insurance: Fields?.policiesShown(person) ?? 0,
  };
  const others = OTHER_ITEMS.flatMap(([field, one, many]) => {
    const items = person[field];
    const n = Array.isArray(items) ? items.length - (shown[field] ?? 0) : 0;
    return n > 0 ? [count(n, one, many)] : [];
  });
  const startJob = () => {
    const next = addJob(household, index);
    if (typeof next === "string") onNotice(next);
    else onChange(next);
  };
  const remove = () => {
    if (!confirm(questionToRemove(household, index))) return;
    onRemove(person.name || "Unnamed", (notes) => removePerson(household, index, notes), Infinity);
  };
  return (
    <section className="card" aria-label={person.name}>
      <header>
        <h2>{person.name || "Unnamed"}</h2>
        {household.people.length > 1 && (
          <button type="button" className="link" onClick={remove}>
            Remove
          </button>
        )}
      </header>
      <TextField label="Person's name" value={person.name} onChange={(name) => set({ name })} />
      <div className="row">
        <NumberField
          label={`Age in ${household.meta.start_year}`}
          whole
          max={MAX_AGE}
          value={person.age}
          onChange={(age) => onChange(setAge(household, index, age))}
        />
        <SelectField
          label="Birth month"
          value={String(birthMonth(person) ?? "")}
          options={birthMonth(person) === undefined ? [{ value: "", label: "Not set" }, ...MONTHS] : MONTHS}
          onChange={(month) => month && onChange(setBirthMonth(household, index, Number(month)))}
        />
      </div>
      <div className="row">
        <NumberField
          label="Retires at"
          max={MAX_AGE}
          value={person.retirement_age}
          onChange={(retirement_age) => onChange(setRetirementAge(household, index, retirement_age))}
        />
        {Fields && <Fields.BesideRetirement {...mine} />}
      </div>
      {Fields && <Fields.Pensions {...mine} />}
      <div className="row">
        <NumberField
          label="Yearly spending"
          money
          value={person.spending?.amount_annual}
          onChange={(amount_annual) =>
            set({ spending: person.spending ? { ...person.spending, amount_annual } : { amount_annual, growth_pct: "economy" } })
          }
        />
        <RegionField {...{ household, index, catalog, onChange }} />
      </div>

      <h3>Work</h3>
      {(person.jobs ?? []).map((job, j) => {
        const selfEmployed = job.kind === "self_employed";
        return (
          <div className="item" key={job.id ?? j}>
            <TextField
              label={selfEmployed ? "Business" : "Employer"}
              value={(selfEmployed ? job.business : job.company) ?? ""}
              onChange={(name) =>
                update("jobs", j, selfEmployed ? { business: name } : { company: name })
              }
            />
            {selfEmployed && job.net_profit_annual === undefined ? (
              <span />
            ) : (
              <NumberField
                label={selfEmployed ? "Yearly profit" : "Yearly salary"}
                money
                value={selfEmployed ? job.net_profit_annual : job.salary_annual}
                onChange={(amount) =>
                  update("jobs", j, selfEmployed ? { net_profit_annual: amount } : { salary_annual: amount })
                }
              />
            )}
            <RemoveButton
              what={(selfEmployed ? job.business : job.company) ?? "job"}
              onClick={() => drop("jobs", j, (selfEmployed ? job.business : job.company) ?? "this job")}
            />
          </div>
        );
      })}
      <button type="button" className="link" onClick={startJob}>
        + Add a job
      </button>

      <h3>Accounts</h3>
      {(person.accounts ?? []).map((account, a) => {
        const onRemove = () => drop("accounts", a, accountName(account.kind));
        const key = `${account.kind}-${a}`; // an edit can give an account an id, which must not close it
        return accountKind(account.kind)?.plan || takesContribution(account) ? (
          <RetirementAccount key={key} {...{ household, index, position: a, onChange, onRemove, onEditText }} />
        ) : (
          <AccountRow
            key={key}
            account={account}
            onChange={(change) => update("accounts", a, change)}
            onRemove={canRemoveAccount(person, a) ? onRemove : undefined}
          />
        );
      })}
      <AddMenu
        label="Add an account"
        choices={accountChoices(country)}
        onAdd={(kind) => onChange(addAccount(household, index, kind))}
      />
      <SavingsFields person={person} onChange={(savings) => onChange(setSavings(household, index, savings))} />

      <h3>Debts</h3>
      {(person.debts ?? []).map(
        (debt, d) =>
          isEditableDebt(debt.kind) && (
            <DebtEntry
              key={debt.id ?? d}
              debt={debt}
              onChange={(change) => update("debts", d, change)}
              onRemove={() => drop("debts", d, debt.name ?? debt.school ?? "this debt")}
              onEditText={onEditText}
            />
          ),
      )}
      <AddMenu label="Add a debt" choices={NEW_DEBTS} onAdd={(kind) => add("debts", newDebt(household, kind))} />

      {Fields && <Fields.Health {...mine} />}

      <h3>Housing</h3>
      {(person.housing ?? []).map((item, h) => {
        const owned = item.kind === "home";
        const title = item.name || (owned ? "Home" : "Apartment");
        const value = item.current_value ?? item.purchase_price ?? 0;
        const change = (fields: Partial<Housing>) => update("housing", h, fields);
        return (
          <Entry
            key={item.id ?? h}
            title={title}
            detail={owned ? money(value) : `${money(item.rent_monthly ?? 0)} a month`}
            onRemove={() => drop("housing", h, title)}
          >
            {owned ? (
              <OwnedHomeFields
                item={item}
                fees={form?.homeFees}
                onChange={change}
                onRemoveMortgage={() =>
                  onRemove(`${title}: mortgage`, (notes) => removeMortgage(household, index, h, notes), Infinity)
                }
                onEditText={onEditText}
              />
            ) : (
              <RentalFields item={item} onChange={change} />
            )}
          </Entry>
        );
      })}
      <AddMenu
        label="Add housing"
        choices={{ home: "A home they own", rental: "A home they rent" }}
        onAdd={(kind) =>
          add("housing", kind === "home" ? newHome(freeId(household, "home")) : newRental(freeId(household, "rental")))
        }
      />

      <h3>Children</h3>
      {(person.children ?? []).map((child, c) => (
        <Entry
          key={child.id ?? c}
          title={child.name || "Child"}
          detail={`born ${child.birth_year}`}
          onRemove={() => drop("children", c, child.name || "this child")}
        >
          <div className="row">
            <TextField label="Child's name" value={child.name} onChange={(name) => update("children", c, { name })} />
            <YearField
              label="Born in"
              value={child.birth_year}
              onChange={(birth_year) => update("children", c, { birth_year })}
            />
          </div>
          <div className="row">
            <NumberField
              label="Yearly cost to 18"
              money
              value={child.cost_override_annual}
              placeholder={form?.childCosts ? undefined : "Typical"}
              onChange={(cost_override_annual) => update("children", c, { cost_override_annual })}
              onClear={form?.childCosts ? undefined : () => update("children", c, { cost_override_annual: undefined })}
            />
            <NumberField
              label="Yearly college cost"
              money
              value={child.college_cost_annual}
              placeholder={form?.childCosts ? undefined : "Typical"}
              onChange={(college_cost_annual) => update("children", c, { college_cost_annual })}
              onClear={form?.childCosts ? undefined : () => update("children", c, { college_cost_annual: undefined })}
            />
          </div>
        </Entry>
      ))}
      <button
        type="button"
        className="link"
        onClick={() => add("children", newChild(household, country))}
      >
        + Add a child
      </button>

      {others.length > 0 && (
        <p className="note">
          Also {others.join(", ")}.{" "}
          <button type="button" className="link" onClick={onEditText}>
            Edit as text
          </button>
        </p>
      )}
    </section>
  );
}

function SavingsFields(props: { person: Person; onChange(savings: Parameters<typeof setSavings>[2]): void }) {
  const { person, onChange } = props;
  const policy = person.savings_policy;
  const choices = savingsChoices(person);
  if (choices.length === 0) return null;
  const chosen = choices.find(({ account }) => policy !== undefined && account.id === policy.sweep_to);
  return (
    <div className="row">
      <SelectField
        label="Spare cash goes to"
        value={String(chosen?.position ?? "")}
        options={[
          { value: "", label: "The bank" },
          ...choices.map(({ position, account }, i) => ({
            value: String(position),
            label: account.company ?? `${accountName(account.kind)}${choices.length > 1 ? ` ${i + 1}` : ""}`,
          })),
        ]}
        onChange={(position) =>
          onChange(
            position === "" ? undefined : { position: Number(position), cash_floor: policy?.cash_floor ?? 10000 },
          )
        }
      />
      {policy && chosen && (
        <NumberField
          label="Above a bank balance of"
          money
          value={policy.cash_floor}
          onChange={(cash_floor) => onChange({ position: chosen.position, cash_floor })}
        />
      )}
    </div>
  );
}

function AccountRow(props: { account: Account; onChange(change: Partial<Account>): void; onRemove?(): void }) {
  const { account, onChange, onRemove } = props;
  const name = accountName(account.kind);
  const editable = !account.lots && !["pension", "annuity", "trust", "daf", "fixed_income"].includes(account.kind);
  return (
    <div className="item">
      <div className="item-name">
        {name}
        {account.company && <small>{account.company}</small>}
      </div>
      {editable || account.balance !== undefined ? (
        <NumberField
          label="Balance"
          money
          value={account.balance ?? 0}
          onChange={(balance) => onChange({ balance })}
        />
      ) : (
        <small className="note">{account.lots ? "Holds tax lots" : "Has its own terms"}; edit it as text.</small>
      )}
      {onRemove ? <RemoveButton what={name} onClick={onRemove} /> : <span />}
    </div>
  );
}

function RemoveButton({ what, onClick }: { what: string; onClick(): void }) {
  return (
    <button type="button" className="remove" aria-label={`Remove ${what}`} title="Remove" onClick={onClick}>
      ×
    </button>
  );
}
