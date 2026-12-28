import {
  addAccount,
  addItem,
  addJob,
  addPerson,
  areMarried,
  birthMonth,
  canRemoveAccount,
  freeId,
  merge,
  NEW_ACCOUNTS,
  newChild,
  newHome,
  newRental,
  removeItem,
  removePerson,
  savingsChoices,
  setAge,
  setBirthMonth,
  setMarried,
  setSavings,
  setYears,
  updateItem,
  updatePerson,
} from "../household/edit";
import type { Catalog } from "../engine/types";
import type { Account, Household, Person, PersonLists } from "../household/types";
import { money } from "../format";
import { AddMenu, Entry } from "./Entry";
import { EventsCard } from "./EventsCard";
import { OwnedHomeFields, RentalFields } from "./HousingFields";
import { NumberField, SelectField, TextField, YearField } from "./fields";

const ACCOUNT_NAMES: Record<string, string> = {
  bank: "Bank account",
  brokerage: "Brokerage account",
  "401k": "401(k)",
  traditional_ira: "Traditional IRA",
  roth_ira: "Roth IRA",
  hsa: "HSA",
  "529": "529 plan",
  pension: "Pension",
  annuity: "Annuity",
  trust: "Trust",
  daf: "Donor-advised fund",
  fixed_income: "Fixed income",
  cash_reserve: "Cash reserve",
  inherited_pretax: "Inherited IRA",
};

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

const BALANCES = [
  ["balance", "Balance"],
  ["pretax_balance", "Pre-tax balance"],
  ["roth_balance", "Roth balance"],
] as const;

/** Lists the form does not edit: [field, one, many]. */
const OTHER_ITEMS = [
  ["debts", "debt", "debts"],
  ["insurance", "insurance policy", "insurance policies"],
  ["public_pensions", "public pension", "public pensions"],
  ["dependents", "other dependent", "other dependents"],
  ["contribution_plans", "contribution plan", "contribution plans"],
  ["giving", "donation", "donations"],
] as const;

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

interface Props {
  household: Household;
  catalog: Catalog;
  onChange(household: Household): void;
  onNotice(message: string): void;
  onEditText(): void;
}

export interface EditorProps extends Props {
  /** Change to `next`, asking first when that drops more than `expected` events. */
  onRemove(what: string, next: Household, expected?: number): void;
}

export function HouseholdEditor(props: Props) {
  const { household, onChange } = props;
  const onRemove: EditorProps["onRemove"] = (what, next, expected = 0) => {
    const lost = (household.events?.length ?? 0) - (next.events?.length ?? 0) - expected;
    const also = `${count(lost, "event that depends", "events that depend")} on it`;
    if (lost === 0 || confirm(`Remove “${what}”, and ${also}?`)) onChange(next);
  };
  const { meta, people } = household;
  const [first, second] = people;
  return (
    <div className="editor">
      <section className="card">
        <h2>Household</h2>
        <TextField label="Name" value={meta.name} onChange={(name) => onChange({ ...household, meta: { ...meta, name } })} />
        <div className="row">
          <YearField
            label="First year"
            value={meta.start_year}
            onChange={(start_year) => onChange(setYears(household, { start_year }))}
          />
          <YearField
            label="Last year"
            value={meta.end_year}
            onChange={(end_year) => onChange(setYears(household, { end_year }))}
          />
        </div>
        {people.length === 2 && (
          <label className="check">
            <input
              type="checkbox"
              checked={areMarried(household, first.id, second.id)}
              onChange={({ target }) => onChange(setMarried(household, first.id, second.id, target.checked))}
            />
            {first.name} and {second.name} are married
          </label>
        )}
      </section>
      {people.map((person, index) => (
        <PersonCard key={person.id} {...props} {...{ person, index, onRemove }} />
      ))}
      <button type="button" className="add" onClick={() => onChange(addPerson(household))}>
        + Add a person
      </button>
      <EventsCard {...props} onRemove={onRemove} />
    </div>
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
    onRemove(what, removeItem(household, index, list, position));
  // A person who lives in another country, or moves, has a residence the state list cannot describe.
  const picksState = !person.country && !person.province && !person.residency;
  const pensions = person.public_pensions ?? [];
  const pension = pensions.findIndex(({ program }) => program === "social_security");
  const setClaimAge = (claim_age: number | undefined) =>
    set({ public_pensions: pensions.map((item, i) => (i === pension ? merge(item, { claim_age }) : item)) });
  const householdState = household.meta.default_state;
  const unsetState =
    typeof householdState === "string" && householdState !== "DEFAULT"
      ? `${householdState} (household)`
      : `Other (${catalog.flatStateRate}% flat)`;
  const others = OTHER_ITEMS.flatMap(([field, one, many]) => {
    const items = person[field];
    // The form has a field for Social Security.
    const n = Array.isArray(items) ? items.length - (field === "public_pensions" && pension >= 0 ? 1 : 0) : 0;
    return n > 0 ? [count(n, one, many)] : [];
  });
  const startJob = () => {
    const next = addJob(household, index);
    if (typeof next === "string") onNotice(next);
    else onChange(next);
  };
  const remove = () => {
    if (confirm(`Remove ${person.name}, with their jobs, accounts and events?`)) onChange(removePerson(household, index));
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
      <TextField label="Name" value={person.name} onChange={(name) => set({ name })} />
      <div className="row">
        <NumberField
          label={`Age in ${household.meta.start_year}`}
          whole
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
          value={person.retirement_age}
          onChange={(retirement_age) => set({ retirement_age })}
        />
        {pension >= 0 && (
          <NumberField
            label="Social Security at"
            whole
            value={pensions[pension].claim_age}
            placeholder="Full retirement age"
            onChange={(claim_age) => setClaimAge(claim_age)}
            onClear={() => setClaimAge(undefined)}
          />
        )}
      </div>
      <div className="row">
        <NumberField
          label="Yearly spending"
          prefix="$"
          value={person.spending?.amount_annual}
          onChange={(amount_annual) =>
            set({ spending: person.spending ? { ...person.spending, amount_annual } : { amount_annual, growth_pct: "economy" } })
          }
        />
        {picksState && (
          <SelectField
            label="State"
            value={person.state ?? ""}
            options={[
              { value: "", label: unsetState },
              ...[...new Set([...catalog.states, ...(person.state ? [person.state] : [])])].map((code) => ({
                value: code,
                label: code,
              })),
            ]}
            onChange={(state) => set({ state: state || undefined })}
          />
        )}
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
                prefix="$"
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
      {(person.accounts ?? []).map((account, a) => (
        <AccountRow
          key={account.id ?? `${account.kind}-${a}`}
          account={account}
          onChange={(change) => update("accounts", a, change)}
          onRemove={
            canRemoveAccount(person, a)
              ? () => drop("accounts", a, ACCOUNT_NAMES[account.kind] ?? "this account")
              : undefined
          }
        />
      ))}
      <AddMenu
        label="Add an account"
        choices={NEW_ACCOUNTS}
        onAdd={(kind) => onChange(addAccount(household, index, kind))}
      />
      <SavingsFields person={person} onChange={(savings) => onChange(setSavings(household, index, savings))} />

      <h3>Housing</h3>
      {(person.housing ?? []).map((item, h) => {
        const owned = item.kind === "home";
        const Fields = owned ? OwnedHomeFields : RentalFields;
        const title = item.name || (owned ? "Home" : "Apartment");
        const value = item.current_value ?? item.purchase_price ?? 0;
        return (
          <Entry
            key={item.id ?? h}
            title={title}
            detail={owned ? money(value) : `${money(item.rent_monthly ?? 0)} a month`}
            onRemove={() => drop("housing", h, title)}
          >
            <Fields item={item} onChange={(change) => update("housing", h, change)} />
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
            <TextField label="Name" value={child.name} onChange={(name) => update("children", c, { name })} />
            <YearField
              label="Birth year"
              value={child.birth_year}
              onChange={(birth_year) => update("children", c, { birth_year })}
            />
          </div>
          <div className="row">
            <NumberField
              label="Yearly cost to 18"
              prefix="$"
              value={child.cost_override_annual}
              placeholder="Typical"
              onChange={(cost_override_annual) => update("children", c, { cost_override_annual })}
              onClear={() => update("children", c, { cost_override_annual: undefined })}
            />
            <NumberField
              label="Yearly college cost"
              prefix="$"
              value={child.college_cost_annual}
              placeholder="Typical"
              onChange={(college_cost_annual) => update("children", c, { college_cost_annual })}
              onClear={() => update("children", c, { college_cost_annual: undefined })}
            />
          </div>
        </Entry>
      ))}
      <button
        type="button"
        className="link"
        onClick={() => add("children", newChild(household))}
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
            label: account.company ?? `${ACCOUNT_NAMES[account.kind]}${choices.length > 1 ? ` ${i + 1}` : ""}`,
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
          prefix="$"
          value={policy.cash_floor}
          onChange={(cash_floor) => onChange({ position: chosen.position, cash_floor })}
        />
      )}
    </div>
  );
}

function AccountRow(props: { account: Account; onChange(change: Partial<Account>): void; onRemove?(): void }) {
  const { account, onChange, onRemove } = props;
  const name = ACCOUNT_NAMES[account.kind] ?? account.kind;
  // A 401(k) or an IRA at zero leaves its balance out of the spec.
  const main = account.kind === "401k" ? "pretax_balance" : "balance";
  const editable = !account.lots && !["pension", "annuity", "trust", "daf", "fixed_income"].includes(account.kind);
  const balances = BALANCES.filter(([field]) => account[field] !== undefined || (editable && field === main));
  return (
    <div className="item">
      <div className="item-name">
        {name}
        {account.company && <small>{account.company}</small>}
      </div>
      {balances.length > 0 ? (
        <div className="stack">
          {balances.map(([field, label]) => (
            <NumberField
              key={field}
              label={label}
              prefix="$"
              value={account[field] ?? 0}
              onChange={(value) => onChange({ [field]: value })}
            />
          ))}
          {account.kind === "401k" && account.job !== undefined && (
            <NumberField
              label="Pre-tax contribution"
              suffix="% of pay"
              value={account.pretax_contrib_pct ?? 0}
              onChange={(pretax_contrib_pct) => onChange({ pretax_contrib_pct })}
            />
          )}
        </div>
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
