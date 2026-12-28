// @vitest-environment node
import path from "node:path";
import { ESLint } from "eslint";
import { beforeAll, describe, expect, test } from "vitest";

const RULES = ["vue/no-restricted-html-elements", "vue/no-restricted-static-attribute"];

const eslint = new ESLint({
  cwd: path.resolve(__dirname, ".."),
  ruleFilter: ({ ruleId }) => RULES.includes(ruleId),
});

async function numberInputErrors(template: string) {
  const code = `<template>\n  ${template}\n</template>\n`;
  const [result] = await eslint.lintText(code, { filePath: "app/components/Domain/Foo.vue" });
  return result!.messages.map(({ ruleId, message }) => ({ ruleId, message }));
}

describe("number input lint rules", () => {
  // The first lint loads the whole Nuxt config and its parsers.
  beforeAll(() => numberInputErrors("<div />"), 60_000);

  test.each([
    ["<v-number-input />", "vue/no-restricted-html-elements"],
    ["<VNumberInput />", "vue/no-restricted-html-elements"],
    ["<input type=\"number\">", "vue/no-restricted-static-attribute"],
    ["<v-text-field type=\"number\" />", "vue/no-restricted-static-attribute"],
    ["<VTextField type=\"number\" />", "vue/no-restricted-static-attribute"],
  ])("flags %s", async (template, ruleId) => {
    expect(await numberInputErrors(template)).toEqual([
      { ruleId, message: expect.stringContaining("Use <BaseNumberInput>") },
    ]);
  });

  test.each([
    ["<BaseNumberInput />"],
    ["<v-text-field type=\"password\" />"],
    ["<input type=\"checkbox\">"],
    ["<FieldEditor type=\"number\" />"],
  ])("allows %s", async (template) => {
    expect(await numberInputErrors(template)).toEqual([]);
  });
});
