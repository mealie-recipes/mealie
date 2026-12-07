import { describe, expect, test } from "vitest";
import { compareCookbooksByPosition, findHttpUrl, normalize, normalizeFilter } from "../use-utils";

describe("test normalize", () => {
  test("base case", () => {
    expect(normalize("banana")).not.toEqual(normalize("Potatoes"));
  });
  test("diacritics", () => {
    expect(normalize("Rátàtôuile")).toEqual("ratatouile");
  });
  test("ligatures", () => {
    expect(normalize("Ĳ")).toEqual("ij");
    expect(normalize("æ")).toEqual("ae");
    expect(normalize("œ")).toEqual("oe");
    expect(normalize("ﬀ")).toEqual("ff");
    expect(normalize("ﬁ")).toEqual("fi");
    expect(normalize("ﬆ")).toEqual("st");
  });
});

describe("test normalize filter", () => {
  test("base case", () => {
    const patternA = "Escargots persillés";
    const patternB = "persillés";

    expect(normalizeFilter(patternA, patternB)).toBeTruthy();
    expect(normalizeFilter(patternB, patternA)).toBeFalsy();
  });
  test("normalize", () => {
    const value = "Cœur de bœuf";
    const query = "coeur";
    expect(normalizeFilter(value, query)).toBeTruthy();
  });
});

describe("test compareCookbooksByPosition", () => {
  test("orders cookbooks by position, not by the order the API returns", () => {
    // the cookbook store fetches them sorted by name (the API default)
    const cookbooks = [
      { name: "Breakfast", position: 2 },
      { name: "Desserts", position: 0 },
      { name: "Mains", position: 1 },
      { name: "Snacks", position: 3 },
      { name: "Vegan", position: 4 },
    ];
    expect(cookbooks.sort(compareCookbooksByPosition).map(c => c.name))
      .toEqual(["Desserts", "Mains", "Breakfast", "Snacks", "Vegan"]);
  });
  test("keeps a valid comparator contract", () => {
    const a = { position: 0 };
    const b = { position: 1 };
    expect(compareCookbooksByPosition(a, b)).toBeLessThan(0);
    expect(compareCookbooksByPosition(b, a)).toBeGreaterThan(0);
    expect(compareCookbooksByPosition(a, a)).toBe(0);
  });
  test("a missing position counts as 0", () => {
    const cookbooks = [{ position: 2 }, { position: 1 }, { name: "no position" }];
    expect(cookbooks.sort(compareCookbooksByPosition).map(c => c.position ?? 0))
      .toEqual([0, 1, 2]);
  });
});

describe("test findHttpUrl", () => {
  test("text is only a URL", () => {
    expect(findHttpUrl("https://fooby.ch/de/rezepte/16252/")).toEqual("https://fooby.ch/de/rezepte/16252/");
  });
  test("URL after a title on a new line", () => {
    expect(findHttpUrl("Schau mal: Spaghetti aglio e olio\nhttps://fooby.ch/de/rezepte/16252/"))
      .toEqual("https://fooby.ch/de/rezepte/16252/");
  });
  test("URL between other words", () => {
    expect(findHttpUrl("Try this http://example.com/recipe tonight")).toEqual("http://example.com/recipe");
  });
  test("first URL wins", () => {
    expect(findHttpUrl("https://a.example/1 https://b.example/2")).toEqual("https://a.example/1");
  });
  test("no URL", () => {
    expect(findHttpUrl("Spaghetti aglio e olio")).toBeNull();
    expect(findHttpUrl("")).toBeNull();
  });
  test("other protocols are ignored", () => {
    expect(findHttpUrl("mailto:chef@example.com ftp://example.com/file")).toBeNull();
  });
});
