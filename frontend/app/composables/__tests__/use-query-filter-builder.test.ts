import { describe, expect, test, vi } from "vitest";
import { type Field, getDefaultFieldValue, isAdvancedFilter, useQueryFilterBuilder } from "../use-query-filter-builder";
import { Organizer } from "~/lib/api/types/non-generated";

vi.mock("vue-i18n", async (importOriginal) => {
  const actual = await importOriginal<typeof import("vue-i18n")>();
  return {
    ...actual,
    useI18n: () => ({ t: (key: string) => key }),
  };
});

const LABEL_ID = "a5f1c6d2-0000-4000-8000-000000000001";
const OTHER_LABEL_ID = "a5f1c6d2-0000-4000-8000-000000000002";

const FOOD_LABEL_FIELD_DEF = {
  name: "recipe_ingredient.food.label_id",
  label: "Food Label",
  type: Organizer.Label,
};

const RATING_FIELD_DEF = {
  name: "rating",
  label: "Rating",
  type: "number" as const,
};

describe("food label fields", () => {
  test("are handled as an organizer, so the shared picker and hydration apply", () => {
    const { isOrganizerType } = useQueryFilterBuilder();

    expect(isOrganizerType(Organizer.Label)).toBe(true);
  });

  test("default to the IN operator", () => {
    const { getFieldFromFieldDef } = useQueryFilterBuilder();

    const field = getFieldFromFieldDef(FOOD_LABEL_FIELD_DEF);

    expect(field.relationalOperatorValue.value).toBe("IN");
    expect(field.relationalOperatorChoices.map(choice => choice.value)).toEqual([
      "IN",
      "NOT IN",
      "CONTAINS ALL",
    ]);
  });

  test("build a quoted list query filter string", () => {
    const { getFieldFromFieldDef, buildQueryFilterString } = useQueryFilterBuilder();

    const field = getFieldFromFieldDef(FOOD_LABEL_FIELD_DEF);
    field.values = [LABEL_ID, OTHER_LABEL_ID];

    expect(buildQueryFilterString([field], false)).toBe(
      `recipe_ingredient.food.label_id IN ["${LABEL_ID}","${OTHER_LABEL_ID}"]`,
    );
  });

  test("can exclude a label", () => {
    const { getFieldFromFieldDef, buildQueryFilterString, getRelOps } = useQueryFilterBuilder();

    const field = getFieldFromFieldDef(FOOD_LABEL_FIELD_DEF);
    field.values = [LABEL_ID];
    field.relationalOperatorValue = getRelOps(Organizer.Label).value["NOT IN"];

    expect(buildQueryFilterString([field], false)).toBe(
      `recipe_ingredient.food.label_id NOT IN ["${LABEL_ID}"]`,
    );
  });

  test("are invalid without a selected label", () => {
    const { getFieldFromFieldDef, buildQueryFilterString } = useQueryFilterBuilder();

    const field = getFieldFromFieldDef(FOOD_LABEL_FIELD_DEF);

    expect(buildQueryFilterString([field], false)).toBe("");
  });
});

const TOTAL_TIME_FIELD_DEF = {
  name: "total_time_seconds",
  label: "Total Time",
  type: "duration" as const,
};

describe("duration fields", () => {
  test("default to the <= operator and offer comparisons and null checks", () => {
    const { getFieldFromFieldDef } = useQueryFilterBuilder();

    const field = getFieldFromFieldDef(TOTAL_TIME_FIELD_DEF);

    expect(field.relationalOperatorValue.value).toBe("<=");
    expect(field.relationalOperatorChoices.map(choice => choice.value)).toEqual(["<=", ">=", "<", ">", "IS", "IS NOT"]);
  });

  test("build an unquoted seconds query filter string", () => {
    const { getFieldFromFieldDef, buildQueryFilterString } = useQueryFilterBuilder();

    const field = getFieldFromFieldDef(TOTAL_TIME_FIELD_DEF);
    field.value = 1800;

    expect(buildQueryFilterString([field], false)).toBe("total_time_seconds <= 1800");
  });

  test("are invalid without a duration", () => {
    const { getFieldFromFieldDef, buildQueryFilterString } = useQueryFilterBuilder();

    const field = getFieldFromFieldDef(TOTAL_TIME_FIELD_DEF);

    expect(buildQueryFilterString([field], false)).toBe("");
  });

  test.each([
    ["IS", "total_time_seconds IS NULL"],
    ["IS NOT", "total_time_seconds IS NOT NULL"],
  ] as const)("build an %s filter without a duration", (operator, expected) => {
    const { getFieldFromFieldDef, buildQueryFilterString, getRelOps } = useQueryFilterBuilder();

    const field = getFieldFromFieldDef(TOTAL_TIME_FIELD_DEF);
    field.relationalOperatorValue = getRelOps(field.type).value[operator];

    expect(buildQueryFilterString([field], false)).toBe(expected);
  });
});

describe("null filters", () => {
  test("restores the Last Made default when switching from a saved null filter to a comparison", () => {
    const { getFieldFromFieldDef, getRelOps, updateRelationalOperator, buildQueryFilterString } = useQueryFilterBuilder();
    const field = getFieldFromFieldDef({ name: "last_made", label: "Last Made", type: "relativeDate" });
    field.relationalOperatorValue = getRelOps(field.type).value.IS;
    field.value = "";

    updateRelationalOperator(field, "IS NOT");
    expect(field.value).toBe("");

    updateRelationalOperator(field, "<=");
    expect(field.value).toBe("$NOW-30d");
    expect(buildQueryFilterString([field], false)).toBe("last_made <= $NOW-30d");
  });

  test("restores the Total Time default when switching from a null filter to a comparison", () => {
    const { getFieldFromFieldDef, getRelOps, updateRelationalOperator, buildQueryFilterString } = useQueryFilterBuilder();
    const field = getFieldFromFieldDef(TOTAL_TIME_FIELD_DEF);
    field.relationalOperatorValue = getRelOps(field.type).value.IS;
    field.value = "";

    updateRelationalOperator(field, "<=");
    expect(field.value).toBe(30 * 60);
    expect(buildQueryFilterString([field], false)).toBe("total_time_seconds <= 1800");
  });

  test("are not available for date fields", () => {
    const { getFieldFromFieldDef } = useQueryFilterBuilder();

    const field = getFieldFromFieldDef({ name: "created_at", label: "Created At", type: "date" });

    expect(field.relationalOperatorChoices.map(choice => choice.value)).not.toContain("IS");
    expect(field.relationalOperatorChoices.map(choice => choice.value)).not.toContain("IS NOT");
  });

  test("are available for number fields", () => {
    const { getFieldFromFieldDef } = useQueryFilterBuilder();

    const field = getFieldFromFieldDef(RATING_FIELD_DEF);

    expect(field.relationalOperatorChoices).toEqual(expect.arrayContaining([
      {
        label: "query-filter.relational-operators.has-no-value",
        value: "IS",
      },
      {
        label: "query-filter.relational-operators.has-a-value",
        value: "IS NOT",
      },
    ]));
  });

  test.each([
    ["IS", "rating IS NULL"],
    ["IS NOT", "rating IS NOT NULL"],
  ] as const)("builds an %s filter without a field value", (operator, expected) => {
    const { getFieldFromFieldDef, buildQueryFilterString, getRelOps } = useQueryFilterBuilder();

    const field = getFieldFromFieldDef(RATING_FIELD_DEF);
    field.relationalOperatorValue = getRelOps(field.type).value[operator];

    expect(buildQueryFilterString([field], false)).toBe(expected);
  });
});

describe("query filter JSON", () => {
  const labelStore = (items: object[]) => ({
    [Organizer.Label]: { store: { value: items }, actions: { refresh: vi.fn() } },
  }) as unknown as Parameters<ReturnType<typeof useQueryFilterBuilder>["fieldsFromJSON"]>[2];

  test("round-trips parts through fields", async () => {
    const { fieldsFromJSON, fieldsToJSON } = useQueryFilterBuilder();
    const queryFilter = {
      parts: [
        { attributeName: "recipe_ingredient.food.label_id", relationalOperator: "NOT IN" as const, value: [LABEL_ID], leftParenthesis: "(" },
        { attributeName: "rating", logicalOperator: "OR" as const, relationalOperator: ">=" as const, value: "4", rightParenthesis: ")" },
      ],
    };

    const fields = await fieldsFromJSON(queryFilter, [FOOD_LABEL_FIELD_DEF, RATING_FIELD_DEF], labelStore([]));

    expect(fieldsToJSON(fields)).toEqual({
      parts: [
        { ...queryFilter.parts[0], logicalOperator: "AND", rightParenthesis: undefined },
        { ...queryFilter.parts[1], leftParenthesis: undefined },
      ],
    });
  });

  test("looks up organizer names from the store", async () => {
    const { fieldsFromJSON } = useQueryFilterBuilder();
    const stores = labelStore([{ id: LABEL_ID, name: "Produce" }]);

    const [field] = await fieldsFromJSON(
      { parts: [{ attributeName: "recipe_ingredient.food.label_id", relationalOperator: "IN", value: [LABEL_ID, OTHER_LABEL_ID] }] },
      [FOOD_LABEL_FIELD_DEF],
      stores,
    );

    expect(field!.values).toEqual([LABEL_ID, OTHER_LABEL_ID]);
    expect(field!.organizers).toEqual([{ id: LABEL_ID, name: "Produce" }]);
  });

  test("keeps organizer ids when there's no store for the type", async () => {
    const { fieldsFromJSON } = useQueryFilterBuilder();

    const [field] = await fieldsFromJSON(
      { parts: [{ attributeName: "recipe_ingredient.food.label_id", relationalOperator: "IN", value: [LABEL_ID] }] },
      [FOOD_LABEL_FIELD_DEF],
      {},
    );

    expect(field!.values).toEqual([LABEL_ID]);
    expect(field!.organizers).toEqual([]);
  });

  test.each([
    [{ attributeName: "user_id", relationalOperator: "IN" as const, value: ["x"] }, "unknown attribute name"],
    [{ attributeName: "rating", relationalOperator: "=" as const, value: "abc" }, "invalid number value"],
  ])("rejects an invalid part", async (part, message) => {
    const { fieldsFromJSON } = useQueryFilterBuilder();

    await expect(fieldsFromJSON({ parts: [part] }, [FOOD_LABEL_FIELD_DEF, RATING_FIELD_DEF], {})).rejects.toThrow(message);
  });
});

describe("parseQueryFilterString", () => {
  test("reads back a string built from fields", async () => {
    const { fieldsFromJSON, buildQueryFilterString, parseQueryFilterString } = useQueryFilterBuilder();
    const queryFilter = {
      parts: [
        { attributeName: "recipe_ingredient.food.label_id", relationalOperator: "NOT IN" as const, value: [LABEL_ID, OTHER_LABEL_ID], leftParenthesis: "(" },
        { attributeName: "rating", logicalOperator: "OR" as const, relationalOperator: ">=" as const, value: "4", rightParenthesis: ")" },
        { attributeName: "total_time_seconds", logicalOperator: "AND" as const, relationalOperator: "IS NOT" as const, value: null },
      ],
    };
    const fields = await fieldsFromJSON(queryFilter, [FOOD_LABEL_FIELD_DEF, RATING_FIELD_DEF, TOTAL_TIME_FIELD_DEF], {});

    expect(parseQueryFilterString(buildQueryFilterString(fields, true))).toEqual(queryFilter);
  });

  test("accepts hand-written spacing and case", () => {
    const { parseQueryFilterString } = useQueryFilterBuilder();
    expect(parseQueryFilterString(`(tags.id contains all ["a", "b"]) and last_made <= "$NOW-30d"`)).toEqual({
      parts: [
        { attributeName: "tags.id", relationalOperator: "CONTAINS ALL", value: ["a", "b"], leftParenthesis: "(", rightParenthesis: ")" },
        { attributeName: "last_made", logicalOperator: "AND", relationalOperator: "<=", value: "$NOW-30d" },
      ],
    });
  });

  test.each([
    ["tags.id IN [\"a\"", "unclosed"],
    ["tags.id ~ 4", "unknown operator"],
    ["rating >= 4 rating", "expected AND or OR"],
    ["rating >=", "missing value"],
  ])("rejects %s", (filter, message) => {
    const { parseQueryFilterString } = useQueryFilterBuilder();
    expect(() => parseQueryFilterString(filter)).toThrow(message);
  });
});

describe("getDefaultFieldValue", () => {
  test("starts date filters on today as a local YYYY-MM-DD string", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 0, 5, 23, 30));

    expect(getDefaultFieldValue("date")).toBe("2026-01-05");

    vi.useRealTimers();
  });

  test.each([
    ["relativeDate", "$NOW-30d"],
    ["duration", 1800],
    ["number", undefined],
    [Organizer.Tag, undefined],
  ] as const)("starts %s filters at %s", (type, expected) => {
    expect(getDefaultFieldValue(type)).toBe(expected);
  });
});

describe("isAdvancedFilter", () => {
  function field(name: string, extra: object = {}) {
    return { name, label: name, type: "number", value: 1, values: [], organizers: [], ...extra } as unknown as Field;
  }

  test("shows AND rules for different fields as chips", () => {
    expect(isAdvancedFilter([field("rating"), field("total_time_seconds", { logicalOperator: { value: "AND" } })])).toBe(false);
  });

  test.each([
    ["an OR", [field("rating"), field("total_time_seconds", { logicalOperator: { value: "OR" } })]],
    ["grouping", [field("rating", { leftParenthesis: "(" }), field("total_time_seconds", { rightParenthesis: ")" })]],
    ["the same field twice", [field("rating"), field("rating")]],
  ])("needs the builder for %s", (_, fields) => {
    expect(isAdvancedFilter(fields)).toBe(true);
  });
});

describe("recipe calorie range", () => {
  const calorie = { name: "nutrition.calories_kcal", label: "Calories", type: "number" as const };

  test.each(["", -1, 0.0000001, 1000000000])("rejects an invalid calorie limit: %s", (value) => {
    const builder = useQueryFilterBuilder();
    const field = builder.getFieldFromFieldDef(calorie);
    field.value = value;
    expect(builder.buildQueryFilterString([field], false)).toBe("");
  });

  test.each([
    "nutrition.calories_kcal >= 300 AND nutrition.calories_kcal <= 500",
    "nutrition.calories_kcal >= 0 AND nutrition.calories_kcal <= 325.8",
    "nutrition.calories_kcal <= 100",
    "nutrition.calories_kcal >= 500 AND rating >= 4",
  ])("retains %s", async (query) => {
    const builder = useQueryFilterBuilder();
    const defs = [calorie, RATING_FIELD_DEF];
    const fields = await builder.fieldsFromJSON(builder.parseQueryFilterString(query), defs, {});
    expect(builder.buildAppliedQueryFilterString(fields)).toBe(query);
    const restored = await builder.fieldsFromJSON(builder.fieldsToJSON(fields), defs, {});
    expect(builder.buildAppliedQueryFilterString(restored)).toBe(query);
    expect(builder.buildAppliedQueryFilterString([])).toBe("");
  });
});
