import { describe, expect, it } from "vitest";

import { fallbackSlug, isValidSlug, slugify } from "./blog";

describe("slugify", () => {
  it("builds ascii slugs from english titles", () => {
    expect(slugify("Firmware to SBOM")).toBe("firmware-to-sbom");
    expect(slugify("  Hello,   World! ")).toBe("hello-world");
    expect(slugify("A--B")).toBe("a-b");
  });

  it("returns empty string for chinese-only titles", () => {
    expect(slugify("纯中文标题")).toBe("");
  });

  it("limits length", () => {
    expect(slugify("a".repeat(200)).length).toBeLessThanOrEqual(128);
  });
});

describe("isValidSlug", () => {
  it("accepts backend-compatible slugs", () => {
    expect(isValidSlug("firmware-to-sbom")).toBe(true);
    expect(isValidSlug("a1")).toBe(true);
  });

  it("rejects invalid slugs", () => {
    expect(isValidSlug("Bad_Slug")).toBe(false);
    expect(isValidSlug("-leading")).toBe(false);
    expect(isValidSlug("trailing-")).toBe(false);
    expect(isValidSlug("中文")).toBe(false);
    expect(isValidSlug("a")).toBe(false);
  });
});

describe("fallbackSlug", () => {
  it("uses first 8 hex chars of the id", () => {
    expect(fallbackSlug("0b1c2d3e-4567-4890-abcd-ef0123456789")).toBe("note-0b1c2d3e");
  });
});
