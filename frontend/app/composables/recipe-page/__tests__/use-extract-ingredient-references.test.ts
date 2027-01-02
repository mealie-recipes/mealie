import { describe, expect, test, vi, beforeEach } from "vitest";
import { useExtractIngredientReferences } from "../use-extract-ingredient-references";
import { useLocales } from "../../use-locales";

vi.mock("../../use-locales");

const punctuationMarks = ["*", "?", "/", "!", "**", "&", "."];

describe("test use extract ingredient references", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useLocales).mockReturnValue({
      locales: [{ value: "en-US", pluralFoodHandling: "without-unit" }],
      locale: { value: "en-US", pluralFoodHandling: "without-unit" },
    } as any);
  });

  test("when text empty return empty", () => {
    const { extractIngredientReferences } = useExtractIngredientReferences();
    const result = extractIngredientReferences([{ note: "Onions", referenceId: "123" }], [], "");
    expect(result).toStrictEqual(new Set());
  });

  test("when and ingredient matches exactly and has a reference id, return the referenceId", () => {
    const { extractIngredientReferences } = useExtractIngredientReferences();
    const result = extractIngredientReferences([{ note: "Onions", referenceId: "123" }], [], "A sentence containing Onion");

    expect(result).toEqual(new Set(["123"]));
  });

  test.each(punctuationMarks)("when ingredient is suffixed by punctuation, return the referenceId", (suffix) => {
    const { extractIngredientReferences } = useExtractIngredientReferences();
    const result = extractIngredientReferences([{ note: "Onions", referenceId: "123" }], [], "A sentence containing Onion" + suffix);

    expect(result).toEqual(new Set(["123"]));
  });

  test.each(punctuationMarks)("when ingredient is prefixed by punctuation, return the referenceId", (prefix) => {
    const { extractIngredientReferences } = useExtractIngredientReferences();
    const result = extractIngredientReferences([{ note: "Onions", referenceId: "123" }], [], "A sentence containing " + prefix + "Onion");
    expect(result).toEqual(new Set(["123"]));
  });

  test("when ingredient is first on a multiline, return the referenceId", () => {
    const multilineSting = "lksjdlk\nOnion";

    const { extractIngredientReferences } = useExtractIngredientReferences();
    const result = extractIngredientReferences([{ note: "Onions", referenceId: "123" }], [], multilineSting);
    expect(result).toEqual(new Set(["123"]));
  });

  test("when the ingredient matches partially exactly and has a reference id, return the referenceId", () => {
    const { extractIngredientReferences } = useExtractIngredientReferences();
    const result = extractIngredientReferences([{ note: "Onions", referenceId: "123" }], [], "A sentence containing Onions");
    expect(result).toEqual(new Set(["123"]));
  });

  test("when the ingredient matches with different casing and has a reference id, return the referenceId", () => {
    const { extractIngredientReferences } = useExtractIngredientReferences();
    const result = extractIngredientReferences([{ note: "Onions", referenceId: "123" }], [], "A sentence containing oNions");
    expect(result).toEqual(new Set(["123"]));
  });

  test("when no ingredients, return empty", () => {
    const { extractIngredientReferences } = useExtractIngredientReferences();
    const result = extractIngredientReferences([], [], "A sentence containing oNions");
    expect(result).toEqual(new Set());
  });

  test("when and ingredient matches but in the existing referenceIds, do not return the referenceId", () => {
    const { extractIngredientReferences } = useExtractIngredientReferences();
    const result = extractIngredientReferences([{ note: "Onion", referenceId: "123" }], ["123"], "A sentence containing Onion");

    expect(result).toEqual(new Set());
  });

  test.each([
    ["양파 1개", "양파를 잘게 썬다"],
    ["玉ねぎ1個", "玉ねぎをみじん切りにする"],
    ["バター 大さじ1", "フライパンでバターを溶かす"],
    ["洋葱 2个", "把洋葱切碎"],
  ])("when the text has no spaces around the ingredient '%s', return the referenceId", (note, text) => {
    const { extractIngredientReferences } = useExtractIngredientReferences();
    const result = extractIngredientReferences([{ note, referenceId: "123" }], [], text);

    expect(result).toEqual(new Set(["123"]));
  });

  test("when a Chinese, Japanese, or Korean ingredient has a food, use the food name", () => {
    const { extractIngredientReferences } = useExtractIngredientReferences();
    const result = extractIngredientReferences(
      [
        { quantity: 2, unit: { name: "큰술" }, food: { name: "간장" }, note: "", referenceId: "123" },
        { quantity: 1, unit: { name: "큰술" }, food: { name: "식초" }, note: "", referenceId: "456" },
      ],
      [],
      "간장 2큰술을 넣는다",
    );

    expect(result).toEqual(new Set(["123"]));
  });

  test.each([
    ["식초 1큰술", "간장 2큰술을 넣는다"],
    ["米酢 大さじ2", "砂糖大さじ1を加える"],
  ])("when only the unit of the ingredient '%s' is in the text, it is ignored", (note, text) => {
    const { extractIngredientReferences } = useExtractIngredientReferences();
    const result = extractIngredientReferences([{ note, referenceId: "123" }], [], text);

    expect(result).toEqual(new Set());
  });

  test("when a Chinese, Japanese, or Korean ingredient has one character, it is ignored", () => {
    const { extractIngredientReferences } = useExtractIngredientReferences();
    const result = extractIngredientReferences([{ note: "파 1대", referenceId: "123" }], [], "양파를 볶는다");

    expect(result).toEqual(new Set());
  });

  test("when an word is 2 letter of shorter, it is ignored", () => {
    const { extractIngredientReferences } = useExtractIngredientReferences();
    const result = extractIngredientReferences([{ note: "Onion", referenceId: "123" }], [], "A sentence containing On");

    expect(result).toEqual(new Set());
  });
});
