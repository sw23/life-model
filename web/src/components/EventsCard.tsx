import {
  addEvent,
  EVENT_ACTIONS,
  type EventAction,
  eventChoices,
  eventYear,
  housingChoices,
  jobChoices,
  type Named,
  priceGrowth,
  removeEvent,
  salaryAt,
  updateEvent,
} from "../household/edit";
import { countryOf, formOf, placeOf } from "../household/countries";
import type { EventTime, Household, Housing, LifeEvent } from "../household/types";
import { AddMenu, Entry } from "./Entry";
import type { EditorProps } from "./HouseholdEditor";
import { PurchaseFields, RentalFields } from "./HousingFields";
import { NumberField, SelectField, useMoney, YearField } from "./fields";

export function EventsCard({ household, catalog, onChange, onRemove, onNotice, onEditText }: EditorProps) {
  const events = household.events ?? [];
  const add = (action: EventAction) => {
    const next = addEvent(household, action, catalog.regions, catalog.rates);
    if (typeof next === "string") onNotice(next);
    else onChange(next);
  };
  return (
    <section className="card" aria-label="Events">
      <h2>Events</h2>
      {events.length === 0 && <p className="note">Plan what changes along the way, such as buying a home.</p>}
      {events.map((event, position) => {
        const title = eventTitle(event);
        return (
          <Entry
            key={event.id ?? position}
            title={title}
            detail={describeTime(event.at, events)}
            onRemove={() => onRemove(title, removeEvent(household, position), 1)}
          >
            <EventFields
              {...{ household, catalog, event, onEditText }}
              onChange={(change) => onChange(updateEvent(household, position, change, catalog.rates))}
            />
          </Entry>
        );
      })}
      <AddMenu label="Add an event" choices={eventChoices(household, catalog.regions)} onAdd={add} />
    </section>
  );
}

const isEditable = (action: string): action is EventAction => Object.hasOwn(EVENT_ACTIONS, action);

const actionName = (action: string) =>
  isEditable(action) ? EVENT_ACTIONS[action] : action.replaceAll("_", " ").replace(/^./, (first) => first.toUpperCase());

function eventTitle(event: LifeEvent): string {
  if (event.name) return event.name;
  if (event.action === "change_job" && !event.new_job) return event.stop ? "Job ends" : "Salary changes";
  return actionName(event.action);
}

function describeTime(at: EventTime, events: LifeEvent[]): string {
  if (at.year !== undefined) return `${at.year}`;
  if (at.age !== undefined) return `at ${at.age}`;
  const other = events.find(({ id }) => id !== undefined && id === at.relative?.after);
  const name = other ? eventTitle(other) : "another event";
  const years = at.relative?.years ?? 0;
  return years === 0 ? `with “${name}”` : `${years} ${years === 1 ? "year" : "years"} after “${name}”`;
}

interface FieldsProps {
  household: Household;
  catalog: EditorProps["catalog"];
  event: LifeEvent;
  onChange(change: Partial<LifeEvent>): void;
  onEditText(): void;
}

function EventFields({ household, catalog, event, onChange, onEditText }: FieldsProps) {
  if (!isEditable(event.action))
    return (
      <p className="note">
        {actionName(event.action)}.{" "}
        <button type="button" className="link" onClick={onEditText}>
          Edit as text
        </button>
      </p>
    );
  return (
    <>
      <TimeFields {...{ household, event, onChange }} />
      <Details {...{ household, catalog, event, onChange }} />
      <MoneyNote {...{ household, catalog, event }} />
    </>
  );
}

function TimeFields({ household, event, onChange }: Pick<FieldsProps, "household" | "event" | "onChange">) {
  const { people, meta } = household;
  const { at } = event;
  const age = people.find(({ id }) => id === event.person)?.age ?? 0;
  const { relative: _r, year, age: atAge, ...rest } = at; // a month, say, stays as it is
  const byAge = atAge !== undefined;
  return (
    <>
      {people.length > 1 && event.action !== "change_job" && (
        <SelectField
          label="Who"
          value={event.person}
          options={people.map(({ id, name }) => ({ value: id, label: name }))}
          onChange={(person) => onChange({ person })}
        />
      )}
      {at.relative ? (
        <p className="note">Timed {describeTime(at, household.events ?? [])}.</p>
      ) : (
        <div className="row">
          <SelectField
            label="When"
            value={byAge ? "age" : "year"}
            options={[
              { value: "year", label: "In the year" },
              { value: "age", label: "At the age of" },
            ]}
            onChange={(kind) => {
              const inYear = year ?? meta.start_year + (atAge ?? age) - age;
              onChange({ at: kind === "age" ? { ...rest, age: age + inYear - meta.start_year } : { ...rest, year: inYear } });
            }}
          />
          {byAge ? (
            <NumberField label="Age" whole value={atAge} onChange={(age) => onChange({ at: { ...rest, age } })} />
          ) : (
            <YearField label="Year" value={year} onChange={(year) => onChange({ at: { ...rest, year } })} />
          )}
        </div>
      )}
    </>
  );
}

/** Whose money an event's amounts are in, for their labels: the simulator does not adjust them for inflation. */
function moneyOf(household: Household, event: LifeEvent): string {
  const year = Number.isInteger(event.at.relative?.years ?? 0) ? eventYear(household, event) : undefined;
  return year === undefined ? "in that year's money" : `in ${year} money`;
}

/** What an amount of today comes to by the time of an event that has one. */
function MoneyNote({ household, catalog, event }: Pick<FieldsProps, "household" | "catalog" | "event">) {
  const money = useMoney();
  const year = eventYear(household, event);
  const growth = year === undefined ? undefined : priceGrowth(household, year, catalog.rates);
  const hasAmount = [event.amount, event.amount_annual, event.salary_annual, event.down_payment, event.rental].some(
    (value) => value !== undefined && typeof value !== "string",
  );
  if (!hasAmount || growth === undefined || growth === 1) return null;
  const today = household.meta.start_year;
  return (
    <p className="note">
      What costs {money(10000)} in {today} costs about {money(Math.round(growth * 100) * 100)} in {year}.
      {event.action === "recurring_expense" && " This expense stays the same every year, so it does not keep up with prices."}
      {event.action === "buy_home" && ` What the home costs a year is in ${year} money too.`}
    </p>
  );
}

const asOptions = (choices: Named[]) => choices.map(({ id, label }) => ({ value: id, label }));

function Details({ household, catalog, event, onChange }: Omit<FieldsProps, "onEditText">) {
  const buyer = household.people.find(({ id }) => id === event.person);
  const fees = buyer && formOf(countryOf(household, buyer))?.homeFees;
  const money = moneyOf(household, event);
  switch (event.action as EventAction) {
    case "one_time_expense":
      return <NumberField label={`Amount ${money}`} money value={event.amount} onChange={(amount) => onChange({ amount })} />;
    case "recurring_expense":
      return (
        <div className="row">
          <NumberField
            label={`Amount a year ${money}`}
            money
            value={event.amount_annual}
            onChange={(amount_annual) => onChange({ amount_annual })}
          />
          {(event.until === undefined || event.until.year !== undefined) && (
            <YearField
              label="Until the year"
              value={event.until?.year}
              placeholder="No end"
              onChange={(year) => onChange({ until: { ...event.until, year } })}
              onClear={() => onChange({ until: undefined })}
            />
          )}
        </div>
      );
    case "change_spending":
      return event.change_pct !== undefined ? (
        <NumberField
          label="Change (a minus sign for less)"
          suffix="%"
          min={-100}
          value={event.change_pct}
          onChange={(change_pct) => onChange({ change_pct })}
        />
      ) : (
        <NumberField
          label={`New yearly spending ${money}`}
          money
          value={event.amount_annual}
          onChange={(amount_annual) => onChange({ amount_annual })}
        />
      );
    case "change_job":
      return <JobChange {...{ household, catalog, event, onChange }} />;
    case "buy_home":
      return typeof event.home === "object" ? (
        <PurchaseFields {...{ event, fees, onChange }} home={event.home} when={money} />
      ) : null;
    case "sell_home":
      return (
        <SelectField
          label="Home"
          value={String(event.home)}
          options={asOptions(housingChoices(household, "home"))}
          onChange={(home) => onChange({ home })}
        />
      );
    case "start_rental":
      return typeof event.rental === "object" ? (
        <RentalFields
          item={event.rental}
          when={money}
          onChange={(change) => onChange({ rental: { ...(event.rental as Housing), ...change } })}
        />
      ) : null;
    case "end_rental":
      return (
        <SelectField
          label="Rental"
          value={String(event.rental)}
          options={asOptions(housingChoices(household, "rental"))}
          onChange={(rental) => onChange({ rental })}
        />
      );
    case "move": {
      const { country, region } = placeOf(event);
      const field = formOf(country)?.region.field;
      return country !== undefined && field !== undefined && region !== undefined ? (
        <SelectField
          label="To"
          value={region}
          options={[...new Set([...(catalog.regions[country] ?? []), region])].map((code) => ({ value: code, label: code }))}
          onChange={(next) => onChange({ [field]: next })}
        />
      ) : (
        <p className="note">This move is to another country; edit it as text.</p>
      );
    }
  }
}

function JobChange({ household, catalog, event, onChange }: Omit<FieldsProps, "onEditText">) {
  if (event.new_job !== undefined) return <p className="note">This starts a new job; edit it as text.</p>;
  const jobs = household.people.flatMap((person) =>
    jobChoices(person).map(({ id, label }) => ({ value: id, label: `${person.name}: ${label}`, person })),
  );
  return (
    <>
      {event.job !== undefined && (
        <SelectField
          label="Job"
          value={event.job}
          options={jobs}
          onChange={(job) => onChange({ job, person: jobs.find(({ value }) => value === job)?.person.id })}
        />
      )}
      <label className="check">
        <input
          type="checkbox"
          checked={event.stop === true}
          onChange={({ target }) =>
            onChange(
              target.checked
                ? { stop: true, salary_annual: undefined }
                : { stop: undefined, salary_annual: salaryAt(household, event, catalog.rates) },
            )
          }
        />
        The job ends
      </label>
      {!event.stop && (
        <NumberField
          label={`New yearly salary ${moneyOf(household, event)}`}
          money
          value={event.salary_annual}
          onChange={(salary_annual) => onChange({ salary_annual })}
        />
      )}
    </>
  );
}
