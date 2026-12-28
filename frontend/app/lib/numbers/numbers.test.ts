import { describe, expect, test } from "vitest";
import { formatNumber, parseNumber } from "./numbers";

const EN = { decimal: ".", group: "," };
const NL = { decimal: ",", group: "." };
const FR = { decimal: ",", group: " " };
const AR = { decimal: "٫", group: "٬" };

describe("parseNumber", () => {
  test.each([
    ["0", 0],
    ["2", 2],
    ["02", 2],
    [" 2 ", 2],
    ["1.5", 1.5],
    ["1,5", 1.5],
    [".5", 0.5],
    [",5", 0.5],
    ["1.", 1],
    ["-1.5", -1.5],
    ["−1.5", -1.5],
    ["1/2", 0.5],
    ["1 / 2", 0.5],
    ["1 1/2", 1.5],
    ["1  1/2", 1.5],
    ["1 1/2", 1.5],
    ["10 3/4", 10.75],
    ["-1 1/2", -1.5],
    ["1⁄2", 0.5],
    ["½", 0.5],
    ["1½", 1.5],
    ["1 ½", 1.5],
    ["⅛", 0.125],
    ["1/3", 0.333333],
  ])("reads %j the same in every locale", (text, expected) => {
    for (const separators of [EN, NL, FR, AR]) {
      expect(parseNumber(text, separators)).toBe(expected);
    }
  });

  test.each([
    ["1,000", EN, 1000],
    ["1,000.5", EN, 1000.5],
    ["1,000,000", EN, 1000000],
    ["1.000", EN, 1],
    ["0,125", EN, 0.125],
    ["1.000", NL, 1000],
    ["1.000,5", NL, 1000.5],
    ["1,000", NL, 1],
    ["0.125", NL, 0.125],
    ["1 000", FR, 1000],
    ["1 000,5", FR, 1000.5],
    ["1٫5", AR, 1.5],
  ])("reads %j using the locale's separators %j", (text, separators, expected) => {
    expect(parseNumber(text, separators)).toBe(expected);
  });

  test.each([
    "",
    " ",
    ".",
    "-",
    "1/",
    "/2",
    "1 1/",
    "1/0",
    "1/2/3",
    "1.5 1/2",
    "1 2",
    "½½",
    "1..5",
    "1,5,2",
    "1,00,5",
    "--1",
    "1e3",
    "0x10",
    "two",
    "2 cups",
    "Infinity",
    "9".repeat(400),
  ])("rejects %j", (text) => {
    expect(parseNumber(text, EN)).toBeNull();
  });
});

describe("formatNumber", () => {
  test.each([
    [1.5, EN, "1.5"],
    [1.5, NL, "1,5"],
    [1000, EN, "1000"],
    [1 / 3, EN, "0.333333"],
    [0.1 + 0.2, EN, "0.3"],
  ])("formats %d with %j as %j", (value, separators, expected) => {
    expect(formatNumber(value, separators)).toBe(expected);
  });

  test("round-trips decimals that look like thousands in another locale", () => {
    for (const separators of [EN, NL, FR, AR]) {
      expect(parseNumber(formatNumber(1.125, separators), separators)).toBe(1.125);
    }
  });
});
