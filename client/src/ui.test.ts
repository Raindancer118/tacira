import { describe, expect, it } from "vitest";
import { initialView, reduce } from "./ui";

describe("reduce", () => {
  it("enables the button once the engine is ready", () => {
    const v = reduce(initialView, { kind: "status", state: "idle", message: "Bereit" });
    expect(v.canToggle).toBe(true);
    expect(v.listening).toBe(false);
  });

  it("stays disabled while offline", () => {
    expect(reduce(initialView, { kind: "status", state: "offline", message: "weg" }).canToggle).toBe(false);
  });

  it("marks listening states", () => {
    for (const state of ["listening", "speaking", "finishing"] as const) {
      expect(reduce(initialView, { kind: "status", state, message: "" }).listening).toBe(true);
    }
  });

  it("shows partials, then the typed text, and counts words", () => {
    let v = reduce(initialView, { kind: "partial", text: "Der Pat" });
    expect(v.previewIsPartial).toBe(true);
    v = reduce(v, { kind: "typed", text: " Der Patient kommt." });
    expect(v.preview).toBe("Der Patient kommt.");
    expect(v.previewIsPartial).toBe(false);
    expect(v.words).toBe(3);
  });

  it("does not count punctuation-only input as words", () => {
    expect(reduce(initialView, { kind: "typed", text: "." }).words).toBe(0);
  });

  it("drops a stale partial when going idle", () => {
    let v = reduce(initialView, { kind: "partial", text: "halb" });
    v = reduce(v, { kind: "status", state: "idle", message: "Bereit" });
    expect(v.preview).toBe("");
  });
});
