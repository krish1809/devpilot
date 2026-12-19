// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import PrivacyPage from "./page";

afterEach(cleanup);

describe("PrivacyPage", () => {
  it("states what is stored and how to delete it", () => {
    render(<PrivacyPage />);
    expect(screen.getByRole("heading", { name: "Privacy", level: 1 })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "What we store" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Deleting your data" })).toBeTruthy();
  });
});
