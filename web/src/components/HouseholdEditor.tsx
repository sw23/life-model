import {
  addAccount,
  addItem,
  addJob,
  addPerson,
  areMarried,
  birthMonth,
  canRemoveAccount,
  contributionTo,
  type Country,
  countryOf,
  freeId,
  homeState,
  householdCountry,
  lacksBenefit,
  NEW_ACCOUNTS,
  type NewAccount,
  NEW_DEBTS,
  newChild,
  newDebt,
  newHome,
  newRental,
  ownInsurance,
  removeItem,
  removePerson,
  savingsChoices,
  setAge,
  setBenefit,
  setBirthMonth,
  setClaimAge,
  setHomeState,
  setMarried,
  setRetirementAge,
  setSavings,
  setYears,
  socialSecurity,
  takesContribution,
  updateItem,
  updatePerson,
} from "../household/edit";
import { setCountry } from "../household/country";
import type { Catalog } from "../engine/types";
import type { Account, Household, Person, PersonLists } from "../household/types";
import { money } from "../format";
import { CanadaFields, CanadaHealthNote, YearsInCanada } from "./CanadaFields";
import { DebtEntry } from "./DebtEntry";
import { AddMenu, Entry } from "./Entry";
import { EventsCard } from "./EventsCard";
import { GrowthFields } from "./GrowthFields";
import { HealthFields } from "./HealthFields";
import { ACCOUNT_NAMES, RetirementAccount } from "./RetirementAccount";
import { OwnedHomeFields, RentalFields } from "./HousingFields";
import { NumberField, SelectField, TextField, YearField } from "./fields";

/** The oldest the simulator takes. */
const MAX_AGE = 119;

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

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

interface Props {
  household: Household;
  catalog: Catalog;
  onChange(household: Household): void;
  /** Say something, and offer to go back to a household if there is one. */
  onNotice(message: string, undo?: Household): void;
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
              onChange={({ target }) => onChange(setMarried(household, first.id, second.id, target.checked))}
            />
            {first.name} and {second.name} are married
          </label>
        )}
        <CountryField {...props} />
        <GrowthFields {...props} />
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

const COUNTRIES: Record<Country, string> = { US: "United States", CA: "Canada (Ontario)" };

/** Where the household lives: its taxes, public pensions, accounts and currency. */
function CountryField({ household, onChange, onNotice }: Props) {
  const country = householdCountry(household);
  const move = (next: Country) => {
    const { household: moved, lost } = setCountry(household, next);
    onChange(moved);
    const names = [
      ...new Set([
        ...lost.accounts.map(({ kind }) => ACCOUNT_NAMES[kind] ?? kind),
        ...(lost.insurance.length > 0 ? ["insurance"] : []),
        ...(lost.events.length > 0 ? [count(lost.events.length, "event", "events")] : []),
        ...(lost.randomDeaths ? ["random ages at death"] : []),
      ]),
    ];
    const check = ["public pensions", ...(moved.people.some(({ children = [] }) => children.length > 0) ? ["children's costs"] : [])];
    onNotice(
      `Amounts are now in ${next === "CA" ? "Canadian" : "U.S."} dollars, with the same numbers as before.` +
        (names.length > 0 ? ` Removed, since the simulator has them for ${next === "CA" ? "the U.S." : "Canada"} only: ${names.join(", ")}.` : "") +
        ` Check the ${check.join(" and ")}.`,
      household,
    );
  };
  return (
    <>
      <SelectField
        label="Country"
        value={country ?? ""}
        options={[
          ...(country === undefined ? [{ value: "", label: "Set as text" }] : []),
          ...Object.entries(COUNTRIES).map(([value, label]) => ({ value, label })),
        ]}
        onChange={(next) => next !== "" && move(next as Country)}
      />
      {country === "CA" && (
        <p className="note">Amounts are in Canadian dollars. Other provinces cannot be simulated yet.</p>
      )}
    </>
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
  const state = homeState(person);
  const country = countryOf(household, person);
  const inUS = country === "US";
  const inCanada = country === "CA";
  const pension = socialSecurity(person);
  const householdState = household.meta.default_state;
  const unsetState =
    typeof householdState === "string" && householdState !== "DEFAULT"
      ? `${householdState} (household)`
      : `Other (${catalog.flatStateRate}% flat)`;
  const contributions = (person.accounts ?? []).filter((account) => {
    const contribution = takesContribution(account) ? contributionTo(person, account) : undefined;
    return contribution !== undefined && contribution !== "other";
  }).length;
  /** How many of the other items the form does have fields for. */
  const shown: Record<string, number> = {
    debts: (person.debts ?? []).filter(({ kind }) => kind in NEW_DEBTS).length,
    public_pensions: inCanada
      ? (person.public_pensions ?? []).filter(({ program }) => program === "ca_cpp" || program === "ca_oas").length
      : Number(pension !== undefined),
    contribution_plans: contributions,
    insurance: Number(inUS && ownInsurance(person) !== undefined),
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
        {pension && (
          <NumberField
            label="Social Security at"
            whole
            min={62}
            max={70}
            value={pension.claim_age}
            placeholder="When they retire"
            onChange={(claim_age) => onChange(setClaimAge(household, index, claim_age))}
          />
        )}
        {inCanada && <YearsInCanada {...{ household, index, onChange }} />}
      </div>
      {pension && <BenefitField {...{ household, index, person, onChange }} />}
      {inCanada && <CanadaFields {...{ household, index, onChange }} />}
      <div className="row">
        <NumberField
          label="Yearly spending"
          prefix="$"
          value={person.spending?.amount_annual}
          onChange={(amount_annual) =>
            set({ spending: person.spending ? { ...person.spending, amount_annual } : { amount_annual, growth_pct: "economy" } })
          }
        />
        {inUS && state !== undefined && (
          <SelectField
            label="State"
            value={state}
            options={[
              { value: "", label: unsetState },
              ...[...new Set([...catalog.states, ...(state ? [state] : [])])].map((code) => ({
                value: code,
                label: code,
              })),
            ]}
            onChange={(code) => onChange(setHomeState(household, index, code))}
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
      {(person.accounts ?? []).map((account, a) => {
        const onRemove = () => drop("accounts", a, ACCOUNT_NAMES[account.kind] ?? "this account");
        const key = `${account.kind}-${a}`; // an edit can give an account an id, which must not close it
        return account.kind === "401k" || takesContribution(account) ? (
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
        choices={NEW_ACCOUNTS[inCanada ? "CA" : "US"] as Partial<Record<NewAccount, string>>}
        onAdd={(kind) => onChange(addAccount(household, index, kind))}
      />
      <SavingsFields person={person} onChange={(savings) => onChange(setSavings(household, index, savings))} />

      <h3>Debts</h3>
      {(person.debts ?? []).map(
        (debt, d) =>
          debt.kind in NEW_DEBTS && (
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

      {inUS && <HealthFields {...{ household, index, onChange, onEditText }} />}
      {inCanada && <CanadaHealthNote />}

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
            <Fields item={item} inCanada={inCanada} onChange={(change) => update("housing", h, change)} />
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
              prefix="$"
              value={child.cost_override_annual}
              placeholder={inCanada ? undefined : "Typical"}
              onChange={(cost_override_annual) => update("children", c, { cost_override_annual })}
              onClear={inCanada ? undefined : () => update("children", c, { cost_override_annual: undefined })}
            />
            <NumberField
              label="Yearly college cost"
              prefix="$"
              value={child.college_cost_annual}
              placeholder={inCanada ? undefined : "Typical"}
              onChange={(college_cost_annual) => update("children", c, { college_cost_annual })}
              onClear={inCanada ? undefined : () => update("children", c, { college_cost_annual: undefined })}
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

/** Social Security as the person's statement has it, instead of estimated from their pay. */
function BenefitField(props: Pick<EditorProps, "household" | "onChange"> & { index: number; person: Person }) {
  const { household, index, person, onChange } = props;
  const pension = socialSecurity(person);
  const collecting = person.age > (pension?.claim_age ?? person.retirement_age);
  // Close to full retirement age, at which the benefit is neither reduced nor raised.
  const fullAge = household.meta.start_year - person.age <= 1956 ? 66 : 67;
  const missing = lacksBenefit(person);
  return (
    <>
      <NumberField
        label="Social Security at full retirement age"
        prefix="$"
        suffix="a month"
        value={pension?.pia_override_monthly}
        placeholder={missing ? "Nothing" : "Estimated from earnings"}
        onChange={(monthly) => onChange(setBenefit(household, index, monthly))}
        onClear={() => onChange(setBenefit(household, index, undefined))}
      />
      {missing && (
        <p className="note">
          ⚠ With no job to estimate it from, the results have no Social Security for {person.name || "this person"}. Enter
          the amount on their Social Security statement
          {collecting && `, or set “Social Security at” to ${fullAge} and enter what they get now`}.
        </p>
      )}
    </>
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
          prefix="$"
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
