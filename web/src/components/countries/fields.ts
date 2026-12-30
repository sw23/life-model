import type { ComponentType } from "react";
import type { Household, Person } from "../../household/types";

export interface PersonProps {
  household: Household;
  /** Whose fields they are. */
  index: number;
  onChange(household: Household): void;
  onEditText(): void;
}

/** What a person's card has for one country only. */
export interface CountryFields {
  /** One field, beside the retirement age. */
  BesideRetirement: ComponentType<PersonProps>;
  Pensions: ComponentType<PersonProps>;
  Health: ComponentType<PersonProps>;
  /** How many of someone's insurance policies these fields show; the card says how many others there are. */
  policiesShown(person: Person): number;
}
