import { mount } from "@vue/test-utils";
import { addDays } from "date-fns";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { ref } from "vue";
import MealPlanMonth from "./MealPlanMonth.vue";
import type { MealsByDate } from "~/composables/use-group-mealplan";
import { makePlanEntry, makeRecipeSummary } from "~/tests/factories";

const NuxtLink = {
  name: "NuxtLink",
  props: { to: { type: String, required: true } },
  template: "<a :href=\"to\"><slot /></a>",
};

// November 2026 starts on a Sunday and ends on a Monday, so the grid runs from Sunday Nov 1 to Saturday Dec 5
const firstDay = new Date(2026, 10, 1);
const month = new Date(2026, 10, 15);

function makeDays(meals: Record<number, MealsByDate["meals"]> = {}): MealsByDate[] {
  return Array.from({ length: 35 }, (_, i) => ({ date: addDays(firstDay, i), meals: meals[i] ?? [] }));
}

function mountMonth(mealsByDate: MealsByDate[]) {
  return mount(MealPlanMonth, {
    props: { mealsByDate, month },
    global: { stubs: { NuxtLink } },
  });
}

describe("MealPlanMonth", () => {
  beforeEach(() => {
    vi.stubGlobal("useMealieAuth", () => ({ user: ref({ groupSlug: "home" }) }));
    vi.stubGlobal("useRoute", () => ({ params: {} }));
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  test("shows one cell for each day and starts the headers on the first day of the grid", () => {
    const wrapper = mountMonth(makeDays());

    expect(wrapper.findAll(".month-cell")).toHaveLength(35);
    const headers = wrapper.findAll(".month-weekday").map(header => header.text());
    expect(headers).toHaveLength(7);
    expect(headers[0]).toBe("Sun");
  });

  test("dims the days outside the month", () => {
    const wrapper = mountMonth(makeDays());
    const cells = wrapper.findAll(".month-cell");

    expect(cells[0]!.classes()).not.toContain("other-month");
    expect(cells[29]!.classes()).not.toContain("other-month");
    expect(cells[30]!.classes()).toContain("other-month");
  });

  test("sorts the meals of a day by meal type and links recipes with their scale", () => {
    const wrapper = mountMonth(makeDays({
      2: [
        makePlanEntry({ id: 1, entryType: "dinner", recipe: makeRecipeSummary({ name: "Tacos", slug: "tacos" }), recipeScale: 2 }),
        makePlanEntry({ id: 2, entryType: "breakfast", recipe: null, recipeId: null, title: "Eggs", text: "" }),
      ],
    }));
    const meals = wrapper.findAll(".month-cell")[2]!.findAll(".month-meal");

    expect(meals.map(meal => meal.text())).toEqual(["Eggs", "Tacos"]);
    expect(meals[0]!.find(".month-meal-note").exists()).toBe(true);
    expect(meals[1]!.find("a").attributes("href")).toBe("/g/home/r/tacos?scale=2");
  });

  test("emits open-week with the date when the day number is clicked", async () => {
    const days = makeDays();
    const wrapper = mountMonth(days);

    await wrapper.findAll(".month-day-number")[9]!.trigger("click");

    expect(wrapper.emitted("open-week")).toEqual([[days[9]!.date]]);
  });
});
