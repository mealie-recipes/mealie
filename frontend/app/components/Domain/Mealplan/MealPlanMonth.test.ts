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

const VBtn = { name: "VBtn", template: "<button type=\"button\" class=\"v-btn\"><slot /></button>" };

function mountMonth(mealsByDate: MealsByDate[]) {
  return mount(MealPlanMonth, {
    props: { mealsByDate, month },
    global: { stubs: { NuxtLink, VBtn } },
  });
}

/** Makes every media query match, so the grid uses its narrow screen layout */
function stubNarrowScreen() {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: true,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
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

  describe("on a narrow screen", () => {
    beforeEach(stubNarrowScreen);

    test("shows a dot for each meal instead of the meal names", () => {
      const wrapper = mountMonth(makeDays({
        2: [makePlanEntry({ id: 1 }), makePlanEntry({ id: 2 })],
        3: [1, 2, 3, 4].map(id => makePlanEntry({ id })),
      }));
      const cells = wrapper.findAll(".month-cell");

      expect(wrapper.find(".month-meal").exists()).toBe(false);
      expect(cells[2]!.findAll(".month-dot")).toHaveLength(2);
      expect(cells[3]!.findAll(".month-dot")).toHaveLength(3);
      expect(cells[3]!.find(".month-dots-more").exists()).toBe(true);
    });

    test("lists the meals of the day that is tapped, and opens its week from the list", async () => {
      const days = makeDays({
        4: [makePlanEntry({ id: 1, entryType: "dinner", recipe: makeRecipeSummary({ name: "Soup", slug: "soup" }) })],
      });
      const wrapper = mountMonth(days);

      await wrapper.findAll(".month-cell-select")[4]!.trigger("click");

      const detail = wrapper.find(".month-day-detail");
      expect(detail.find("h3").text()).toBe("Thursday, November 5");
      expect(detail.findAll(".month-detail-meal").map(meal => meal.text())).toEqual(["DinnerSoup"]);
      expect(wrapper.findAll(".month-cell")[4]!.classes()).toContain("is-selected");

      await detail.find(".v-btn").trigger("click");
      expect(wrapper.emitted("open-week")).toEqual([[days[4]!.date]]);
    });

    test("says so when the selected day has no meals", async () => {
      const wrapper = mountMonth(makeDays());

      await wrapper.findAll(".month-cell-select")[6]!.trigger("click");

      expect(wrapper.find(".month-day-detail").text()).toContain("No meals planned");
    });
  });
});
