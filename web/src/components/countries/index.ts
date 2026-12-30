import type { Country } from "../../household/countries";
import { CA } from "./ca";
import type { CountryFields } from "./fields";
import { US } from "./us";

export const COUNTRY_FIELDS: Record<Country, CountryFields> = { US, CA };
