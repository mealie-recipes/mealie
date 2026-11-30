import { flushPromises, mount } from "@vue/test-utils";
import { describe, expect, test, vi } from "vitest";
import RecipeExplorerPageFilters from "./RecipeExplorerPageFilters.vue";
import type { Field, FieldDefinition } from "~/composables/use-query-filter-builder";

vi.mock("~/composables/store", () => ({ useOrganizerStores: () => ({}) }));

const fieldDefs: FieldDefinition[] = [
  { name: "rating", label: "Rating", type: "number" },
  { name: "total_time_seconds", label: "Total Time", type: "duration" },
  { name: "updated_at", label: "Date Updated", type: "date" },
];

const passthrough = { template: "<div><slot /></div>" };

function mountFilters(fields: Field[] = []) {
  const wrapper = mount(RecipeExplorerPageFilters, {
    props: {
      fieldDefs,
      fields,
      // Pass the new list back down the way a parent v-model does
      "onUpdate:fields": (fields: Field[]) => wrapper.setProps({ fields }),
    },
    global: {
      mocks: { $globals: { icons: {} } },
      stubs: {
        VMenu: { template: "<div><slot name=\"activator\" :props=\"{}\" /><slot /></div>" },
        VListItem: { props: ["title"], emits: ["click"], template: "<button class=\"field-item\" @click=\"$emit('click')\">{{ title }}</button>" },
        RecipeExplorerPageFilterChip: { props: ["field", "open"], template: "<div class=\"chip\" :data-name=\"field.name\" :data-open=\"String(!!open)\" />" },
        VBtn: passthrough,
        VList: passthrough,
        VDivider: true,
        VChip: passthrough,
        VTooltip: true,
        VCardText: passthrough,
        BaseDialog: true,
        QueryFilterBuilder: true,
        QueryFilterSummary: true,
      },
    },
  });
  return wrapper;
}

async function pick(wrapper: ReturnType<typeof mountFilters>, label: string) {
  await wrapper.findAll(".field-item").find(item => item.text() === label)!.trigger("click");
  await flushPromises();
}

function chips(wrapper: ReturnType<typeof mountFilters>) {
  return wrapper.findAll(".chip").map(chip => ({ name: chip.attributes("data-name"), open: chip.attributes("data-open") }));
}

describe("RecipeExplorerPageFilters", () => {
  test("adds a chip for a new field and opens its editor", async () => {
    const wrapper = mountFilters();

    await pick(wrapper, "Total Time");

    expect(chips(wrapper)).toEqual([{ name: "total_time_seconds", open: "true" }]);
    expect(wrapper.props("fields")[0]!.value).toBe(1800);
  });

  test("opens the existing chip instead of adding a second one for the same field", async () => {
    const wrapper = mountFilters();
    await pick(wrapper, "Rating");
    await pick(wrapper, "Total Time");

    await pick(wrapper, "Rating");

    expect(chips(wrapper)).toEqual([
      { name: "rating", open: "true" },
      { name: "total_time_seconds", open: "false" },
    ]);
  });

  test("leaves advanced-only fields out of the menu but still shows them as chips", () => {
    const wrapper = mountFilters([{ name: "updated_at", label: "Date Updated", type: "date", value: "2026-01-01" } as Field]);

    expect(wrapper.findAll(".field-item").map(item => item.text())).not.toContain("Date Updated");
    expect(chips(wrapper)).toEqual([{ name: "updated_at", open: "false" }]);
  });
});
