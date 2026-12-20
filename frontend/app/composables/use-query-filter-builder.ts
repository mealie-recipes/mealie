import { Organizer } from "~/lib/api/types/non-generated";
import type {
  LogicalOperator,
  PlaceholderKeyword,
  QueryFilterJSON,
  QueryFilterJSONPart,
  RecipeOrganizer,
  RelationalKeyword,
  RelationalOperator,
} from "~/lib/api/types/non-generated";
import type { OrganizerStore } from "~/composables/store";
import { formatDuration } from "~/composables/recipes/use-recipe-time";

export interface FieldLogicalOperator {
  label: string;
  value: LogicalOperator;
}

export interface FieldRelationalOperator {
  label: string;
  value: RelationalKeyword | RelationalOperator;
}

export interface FieldPlaceholderKeyword {
  label: string;
  value: PlaceholderKeyword;
}

export interface OrganizerBase {
  id: string;
  name: string;
  /** Users have a full name instead of a name. */
  fullName?: string | null;
}

export type FieldType
  = | "string"
    | "number"
    | "boolean"
    | "date"
    | "relativeDate"
    | "duration" // seconds
    | RecipeOrganizer;

export type FieldValue
  = | string
    | number
    | boolean
    | Date
    | Organizer;

export interface SelectableItem {
  label: string;
  value: FieldValue;
};

export interface FieldDefinition {
  name: string;
  label: string;
  type: FieldType;
  icon?: string;

  // Select/Organizer
  fieldChoices?: SelectableItem[];
}

export interface Field extends FieldDefinition {
  leftParenthesis?: string;
  logicalOperator?: FieldLogicalOperator;
  value: FieldValue;
  relationalOperatorValue: FieldRelationalOperator;
  relationalOperatorChoices: FieldRelationalOperator[];
  rightParenthesis?: string;

  // Select/Organizer
  values: FieldValue[];
  organizers: OrganizerBase[];
}

function tokenizeQueryFilter(filter: string): string[] {
  const tokens: string[] = [];
  let i = 0;
  while (i < filter.length) {
    const char = filter[i]!;
    if (/\s/.test(char)) {
      i++;
    }
    else if (char === "(" || char === ")") {
      tokens.push(char);
      i++;
    }
    else if (char === "\"" || char === "[") {
      const close = char === "[" ? "]" : "\"";
      let end = i + 1;
      let inQuotes = false;
      while (end < filter.length && (filter[end] !== close || inQuotes)) {
        if (char === "[" && filter[end] === "\"") {
          inQuotes = !inQuotes;
        }
        end++;
      }
      if (end >= filter.length) {
        throw new Error(`Invalid query filter; unclosed ${char}`);
      }
      tokens.push(filter.slice(i, end + 1));
      i = end + 1;
    }
    else {
      let end = i;
      while (end < filter.length && !/[\s()"[]/.test(filter[end]!)) {
        end++;
      }
      tokens.push(filter.slice(i, end));
      i = end;
    }
  }
  return tokens;
}

function unquote(value: string): string {
  return value.length >= 2 && value.startsWith("\"") && value.endsWith("\"") ? value.slice(1, -1) : value;
}

/**
 * Parse a date, falling back to today at midnight when the input isn't a valid date.
 */
export function safeNewDate(input: string): Date {
  const date = new Date(input);
  if (isNaN(date.getTime())) {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    return today;
  }
  return date;
}

/**
 * Format a date as `YYYY-MM-DD` in local time, the format query filters use for dates.
 */
export function toFilterDate(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

/**
 * The value a new filter of this type starts with, or `undefined` when it starts empty.
 */
export function getDefaultFieldValue(type: FieldType): FieldValue | undefined {
  switch (type) {
    case "date":
      return toFilterDate(safeNewDate(""));
    case "relativeDate":
      return "$NOW-30d";
    case "duration":
      return 30 * 60;
    default:
      return undefined;
  }
}

/**
 * Whether the filter can't be shown as one chip per field: it uses OR, grouping,
 * or more than one rule for the same field.
 */
export function isAdvancedFilter(fields: Field[]): boolean {
  const names = new Set(fields.map(field => field.name));
  return names.size < fields.length || fields.some((field, index) =>
    (index > 0 && field.logicalOperator?.value === "OR") || !!field.leftParenthesis || !!field.rightParenthesis,
  );
}

export function useQueryFilterBuilder() {
  const i18n = useI18n();

  const logOps = computed<Record<LogicalOperator, FieldLogicalOperator>>(() => {
    const AND = {
      label: i18n.t("query-filter.logical-operators.and"),
      value: "AND",
    } as FieldLogicalOperator;

    const OR = {
      label: i18n.t("query-filter.logical-operators.or"),
      value: "OR",
    } as FieldLogicalOperator;

    return {
      AND,
      OR,
    };
  });

  const relOps = computed<Record<RelationalKeyword | RelationalOperator, FieldRelationalOperator>>(() => {
    const EQ = {
      label: i18n.t("query-filter.relational-operators.equals"),
      value: "=",
    } as FieldRelationalOperator;

    const NOT_EQ = {
      label: i18n.t("query-filter.relational-operators.does-not-equal"),
      value: "<>",
    } as FieldRelationalOperator;

    const GT = {
      label: i18n.t("query-filter.relational-operators.is-greater-than"),
      value: ">",
    } as FieldRelationalOperator;

    const GTE = {
      label: i18n.t("query-filter.relational-operators.is-greater-than-or-equal-to"),
      value: ">=",
    } as FieldRelationalOperator;

    const LT = {
      label: i18n.t("query-filter.relational-operators.is-less-than"),
      value: "<",
    } as FieldRelationalOperator;

    const LTE = {
      label: i18n.t("query-filter.relational-operators.is-less-than-or-equal-to"),
      value: "<=",
    } as FieldRelationalOperator;

    const IS = {
      label: i18n.t("query-filter.relational-operators.has-no-value"),
      value: "IS",
    } as FieldRelationalOperator;

    const IS_NOT = {
      label: i18n.t("query-filter.relational-operators.has-a-value"),
      value: "IS NOT",
    } as FieldRelationalOperator;

    const IN = {
      label: i18n.t("query-filter.relational-keywords.is-one-of"),
      value: "IN",
    } as FieldRelationalOperator;

    const NOT_IN = {
      label: i18n.t("query-filter.relational-keywords.is-not-one-of"),
      value: "NOT IN",
    } as FieldRelationalOperator;

    const CONTAINS_ALL = {
      label: i18n.t("query-filter.relational-keywords.contains-all-of"),
      value: "CONTAINS ALL",
    } as FieldRelationalOperator;

    const LIKE = {
      label: i18n.t("query-filter.relational-keywords.is-like"),
      value: "LIKE",
    } as FieldRelationalOperator;

    const NOT_LIKE = {
      label: i18n.t("query-filter.relational-keywords.is-not-like"),
      value: "NOT LIKE",
    } as FieldRelationalOperator;

    return {
      "=": EQ,
      "<>": NOT_EQ,
      ">": GT,
      ">=": GTE,
      "<": LT,
      "<=": LTE,
      "IS": IS,
      "IS NOT": IS_NOT,
      "IN": IN,
      "NOT IN": NOT_IN,
      "CONTAINS ALL": CONTAINS_ALL,
      "LIKE": LIKE,
      "NOT LIKE": NOT_LIKE,
    };
  });

  const placeholderKeywords = computed<Record<PlaceholderKeyword, FieldPlaceholderKeyword>>(() => {
    const NOW = {
      label: "Now",
      value: "$NOW",
    } as FieldPlaceholderKeyword;

    return {
      $NOW: NOW,
    };
  });

  const relativeDateRelOps = computed<Record<RelationalKeyword | RelationalOperator, FieldRelationalOperator>>(() => {
    const ops = { ...relOps.value };

    ops[">="] = { ...relOps.value[">="], label: i18n.t("query-filter.relational-operators.is-newer-than") };
    ops["<="] = { ...relOps.value["<="], label: i18n.t("query-filter.relational-operators.is-older-than") };

    return ops;
  });

  function getRelOps(fieldType: FieldType): typeof relOps | typeof relativeDateRelOps {
    switch (fieldType) {
      case "relativeDate":
        return relativeDateRelOps;

      default:
        return relOps;
    }
  }

  function isNullOperator(operator: FieldRelationalOperator | undefined): boolean {
    return operator?.value === "IS" || operator?.value === "IS NOT";
  }

  function updateRelationalOperator(field: Field, value: RelationalKeyword | RelationalOperator): void {
    const nextOperator = getRelOps(field.type).value[value];

    if (isNullOperator(field.relationalOperatorValue) && !isNullOperator(nextOperator)) {
      if (field.type === "relativeDate" || field.type === "duration") {
        field.value = getDefaultFieldValue(field.type)!;
      }
    }

    field.relationalOperatorValue = nextOperator;
  }

  function isOrganizerType(type: FieldType): type is Organizer {
    return (
      type === Organizer.Category
      || type === Organizer.Tag
      || type === Organizer.Tool
      || type === Organizer.Food
      || type === Organizer.Label
      || type === Organizer.Household
      || type === Organizer.User
    );
  };

  function getFieldFromFieldDef(field: Field | FieldDefinition, resetValue = false): Field {
    const updatedField = {
      logicalOperator: logOps.value.AND,
      ...field,
    } as Field;

    let operatorChoices: FieldRelationalOperator[];
    if (updatedField.fieldChoices?.length || isOrganizerType(updatedField.type)) {
      operatorChoices = [
        relOps.value["IN"],
        relOps.value["NOT IN"],
        relOps.value["CONTAINS ALL"],
      ];
    }
    else {
      switch (updatedField.type) {
        case "string":
          operatorChoices = [
            relOps.value["="],
            relOps.value["<>"],
            relOps.value["LIKE"],
            relOps.value["NOT LIKE"],
            relOps.value.IS,
            relOps.value["IS NOT"],
          ];
          break;
        case "number":
          operatorChoices = [
            relOps.value["="],
            relOps.value["<>"],
            relOps.value[">"],
            relOps.value[">="],
            relOps.value["<"],
            relOps.value["<="],
            relOps.value.IS,
            relOps.value["IS NOT"],
          ];
          break;
        case "boolean":
          operatorChoices = [relOps.value["="]];
          break;
        case "date":
          operatorChoices = [
            relOps.value["="],
            relOps.value["<>"],
            relOps.value[">"],
            relOps.value[">="],
            relOps.value["<"],
            relOps.value["<="],
          ];
          break;
        case "relativeDate":
          operatorChoices = [
            // "<=" is first since "older than" is the most common operator
            relativeDateRelOps.value["<="],
            relativeDateRelOps.value[">="],
            relativeDateRelOps.value.IS,
            relativeDateRelOps.value["IS NOT"],
          ];
          break;
        case "duration":
          operatorChoices = [
            // "<=" is first since "at most" is the most common operator
            relOps.value["<="],
            relOps.value[">="],
            relOps.value["<"],
            relOps.value[">"],
            relOps.value.IS,
            relOps.value["IS NOT"],
          ];
          break;
        default:
          operatorChoices = [relOps.value["="], relOps.value["<>"]];
      }
    }
    updatedField.relationalOperatorChoices = operatorChoices;
    if (!operatorChoices.includes(updatedField.relationalOperatorValue)) {
      updatedField.relationalOperatorValue = operatorChoices[0]!;
    }

    if (resetValue) {
      updatedField.value = "";
      updatedField.values = [];
      updatedField.organizers = [];
    }
    else {
      updatedField.value = updatedField.value || "";
      updatedField.values = updatedField.values || [];
      updatedField.organizers = updatedField.organizers || [];
    }

    return updatedField;
  };

  function buildQueryFilterString(fields: Field[], useParenthesis: boolean): string {
    let isValid = true;
    let lParenCounter = 0;
    let rParenCounter = 0;

    const parts: string[] = [];
    fields.forEach((field, index) => {
      if (index) {
        if (!field.logicalOperator) {
          field.logicalOperator = logOps.value.AND;
        }
        parts.push(field.logicalOperator.value);
      }

      if (field.leftParenthesis && useParenthesis) {
        lParenCounter += field.leftParenthesis.length;
        parts.push(field.leftParenthesis);
      }

      if (field.label) {
        parts.push(field.name);
      }
      else {
        isValid = false;
      }

      if (field.relationalOperatorValue) {
        parts.push(field.relationalOperatorValue.value);
      }
      else if (field.type !== "boolean") {
        isValid = false;
      }

      if (isNullOperator(field.relationalOperatorValue)) {
        parts.push("NULL");
      }
      else if (field.fieldChoices?.length || isOrganizerType(field.type)) {
        if (field.values?.length) {
          let val: string;
          if (field.type === "string" || field.type === "date" || isOrganizerType(field.type)) {
            val = field.values.map(value => `"${value.toString()}"`).join(",");
          }
          else {
            val = field.values.join(",");
          }
          parts.push(`[${val}]`);
        }
        else {
          isValid = false;
        }
      }
      else if (field.name === "nutrition.calories_kcal") {
        const value = String(field.value ?? "");
        if (!/^\d{1,9}(?:\.\d{1,6})?$/.test(value)) {
          isValid = false;
        }
        parts.push(value);
      }
      else if (field.value) {
        if (field.type === "string" || field.type === "date") {
          parts.push(`"${field.value.toString()}"`);
        }
        else {
          parts.push(field.value.toString());
        }
      }
      else if (field.type === "boolean") {
        parts.push("false");
      }
      else {
        isValid = false;
      }

      if (field.rightParenthesis && useParenthesis) {
        rParenCounter += field.rightParenthesis.length;
        parts.push(field.rightParenthesis);
      }
    });

    if (lParenCounter !== rParenCounter) {
      isValid = false;
    }

    return isValid ? parts.join(" ") : "";
  }

  async function hydrateOrganizers(field: Field, stores: Partial<Record<Organizer, OrganizerStore>>): Promise<void> {
    if (!field.values?.length || !isOrganizerType(field.type)) {
      return;
    }

    const organizerStore = stores[field.type];
    if (!organizerStore) {
      return;
    }

    const { store, actions } = organizerStore;
    if (!store.value.length) {
      await actions.refresh();
    }

    field.organizers = field.values.flatMap((value) => {
      const organizer = store.value.find(item => item?.id?.toString() === value);
      if (!organizer) {
        console.error(`Could not find organizer with id ${value}`);
        return [];
      }
      return [organizer as OrganizerBase];
    });
  }

  /**
   * Turn a saved query filter into editable fields, looking up organizer names from `stores`.
   *
   * Throws if a part uses an attribute that isn't in `fieldDefs` or has a value that can't be parsed.
   */
  async function fieldsFromJSON(
    queryFilter: QueryFilterJSON,
    fieldDefs: FieldDefinition[],
    stores: Partial<Record<Organizer, OrganizerStore>>,
  ): Promise<Field[]> {
    const fields: Field[] = [];

    for (const part of queryFilter.parts ?? []) {
      const fieldDef = fieldDefs.find(fieldDef => fieldDef.name === part.attributeName);
      if (!fieldDef) {
        throw new Error(`Invalid query filter; unknown attribute name "${part.attributeName || ""}"`);
      }

      const field = getFieldFromFieldDef(fieldDef);
      const relOps = getRelOps(field.type);

      field.leftParenthesis = part.leftParenthesis || field.leftParenthesis;
      field.rightParenthesis = part.rightParenthesis || field.rightParenthesis;
      field.logicalOperator = part.logicalOperator
        ? logOps.value[part.logicalOperator]
        : field.logicalOperator;
      field.relationalOperatorValue = part.relationalOperator
        ? relOps.value[part.relationalOperator]
        : field.relationalOperatorValue;

      if (isNullOperator(field.relationalOperatorValue)) {
        field.value = "";
      }
      else if (field.fieldChoices?.length || isOrganizerType(field.type)) {
        if (typeof part.value === "string") {
          field.values = part.value ? [part.value] : [];
        }
        else {
          field.values = part.value || [];
        }

        await hydrateOrganizers(field, stores);
      }
      else if (field.type === "boolean") {
        const boolString = (part.value as string) || "false";
        field.value = (
          boolString[0]!.toLowerCase() === "t"
          || boolString[0]!.toLowerCase() === "y"
          || boolString[0] === "1"
        );
      }
      else if (field.type === "number" || field.type === "duration") {
        field.value = Number(part.value as string || "0");
        if (isNaN(field.value)) {
          throw new Error(`Invalid query filter; invalid number value "${(part.value || "").toString()}"`);
        }
      }
      else if (field.type === "date") {
        field.value = part.value as string || "";
        if (isNaN(new Date(field.value).getTime())) {
          throw new Error(`Invalid query filter; invalid date value "${(part.value || "").toString()}"`);
        }
      }
      else {
        field.value = part.value as string || "";
      }

      fields.push(field);
    }

    return fields;
  }

  function fieldsToJSON(fields: Field[]): QueryFilterJSON {
    const parts = fields.map((field) => {
      const part: QueryFilterJSONPart = {
        attributeName: field.name,
        leftParenthesis: field.leftParenthesis,
        rightParenthesis: field.rightParenthesis,
        logicalOperator: field.logicalOperator?.value,
        relationalOperator: field.relationalOperatorValue?.value,
      };

      if (isNullOperator(field.relationalOperatorValue)) {
        part.value = null;
      }
      else if (field.fieldChoices?.length || isOrganizerType(field.type)) {
        part.value = field.values.map(value => value.toString());
      }
      else if (field.type === "boolean") {
        part.value = field.value ? "true" : "false";
      }
      else {
        part.value = field.name === "nutrition.calories_kcal" && field.value === 0 ? "0" : (field.value || "").toString();
      }

      return part;
    });

    return { parts };
  }

  /**
   * Parse a query filter string, such as one built by `buildQueryFilterString`, back into its parts.
   *
   * Throws if the string isn't a valid query filter.
   */
  function parseQueryFilterString(filter: string): QueryFilterJSON {
    const tokens = tokenizeQueryFilter(filter);
    const parts: QueryFilterJSONPart[] = [];
    let i = 0;

    while (i < tokens.length) {
      const part: QueryFilterJSONPart = {};

      if (parts.length) {
        const logical = tokens[i]?.toUpperCase();
        if (logical !== "AND" && logical !== "OR") {
          throw new Error(`Invalid query filter; expected AND or OR, got "${tokens[i]}"`);
        }
        part.logicalOperator = logical;
        i++;
      }

      while (tokens[i] === "(") {
        part.leftParenthesis = (part.leftParenthesis || "") + "(";
        i++;
      }

      part.attributeName = tokens[i++];
      if (!part.attributeName) {
        throw new Error("Invalid query filter; missing attribute name");
      }

      const operators = Object.keys(relOps.value) as (RelationalKeyword | RelationalOperator)[];
      const twoWords = `${tokens[i] ?? ""} ${tokens[i + 1] ?? ""}`.toUpperCase();
      const operator = operators.find(op => op === twoWords)
        ?? operators.find(op => op === tokens[i]?.toUpperCase());
      if (!operator) {
        throw new Error(`Invalid query filter; unknown operator "${tokens[i]}"`);
      }
      part.relationalOperator = operator;
      i += operator.includes(" ") ? 2 : 1;

      const value = tokens[i++];
      if (value === undefined) {
        throw new Error(`Invalid query filter; missing value for "${part.attributeName}"`);
      }
      if (value.startsWith("[")) {
        part.value = (value.slice(1, -1).match(/"[^"]*"|[^,]+/g) ?? [])
          .map(item => unquote(item.trim()))
          .filter(item => item);
      }
      else if (value.toUpperCase() === "NULL") {
        part.value = null;
      }
      else {
        part.value = unquote(value);
      }

      while (tokens[i] === ")") {
        part.rightParenthesis = (part.rightParenthesis || "") + ")";
        i++;
      }

      parts.push(part);
    }

    return { parts };
  }

  /**
   * Format a single saved value for display, e.g. "$NOW-30d" becomes "30 days ago".
   */
  function formatFieldValue(fieldDef: FieldDefinition | undefined, value: string): string {
    if (fieldDef?.type === "date") {
      const date = new Date(value + "T00:00:00");
      return isNaN(date.getTime()) ? value : i18n.d(date);
    }

    if (fieldDef?.type === "relativeDate") {
      // Relative dates are stored as a negative offset in days, e.g. "$NOW-30d"
      const match = value.match(/^\$NOW-(\d+)d$/);
      if (match) {
        const days = parseInt(match[1]!);
        return `${days} ${i18n.t("query-filter.dates.days-ago", days)}`;
      }
    }

    if (fieldDef?.type === "duration") {
      const seconds = Number(value);
      if (seconds > 0) {
        return formatDuration(seconds, i18n.locale.value);
      }
    }

    return value;
  }

  /** The fields a filter applies. Unless the filter is advanced, chips still being filled in are left out so they don't invalidate the rest. */
  function getAppliedFields(fields: Field[]): Field[] {
    return isAdvancedFilter(fields) ? fields : fields.filter(field => !!buildQueryFilterString([field], false));
  }

  /** The query filter string for the applied fields. */
  function buildAppliedQueryFilterString(fields: Field[]): string {
    return buildQueryFilterString(getAppliedFields(fields), isAdvancedFilter(fields));
  }

  return {
    logOps,
    placeholderKeywords,
    formatFieldValue,
    getRelOps,
    buildQueryFilterString,
    buildAppliedQueryFilterString,
    getAppliedFields,
    fieldsFromJSON,
    fieldsToJSON,
    parseQueryFilterString,
    getFieldFromFieldDef,
    isOrganizerType,
    isNullOperator,
    updateRelationalOperator,
  };
}
