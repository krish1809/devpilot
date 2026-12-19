// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { OutcomeBreakdown, outcomeShort } from "./EvalOutcomes";
import type { EvalConfigSummary } from "@/lib/types";

afterEach(cleanup);

const summary = (config: string, extra: Partial<EvalConfigSummary>): EvalConfigSummary => ({
  config,
  generated: 20,
  scored: 20,
  resolved: 4,
  resolve_rate: 0.2,
  ci95: [0.08, 0.42],
  infra_failures: [],
  outcomes: {},
  attempted: 15,
  attempted_resolve_rate: 4 / 15,
  with_patch: 12,
  localized: 15,
  avg_tokens: 1000,
  avg_llm_calls: 2,
  avg_seconds: 30,
  ...extra,
});

describe("OutcomeBreakdown", () => {
  it("shows the rate over real attempts and only the outcomes that occurred", () => {
    render(
      <OutcomeBreakdown
        labels={{ rag: "RAG" }}
        summary={[
          summary("rag", { outcomes: { resolved: 4, wrong_fix: 6, wrong_file: 5, infra: 5 } }),
          summary("gold", { outcomes: { resolved: 20 } }),
        ]}
      />,
    );
    expect(screen.getByText("4/15")).toBeTruthy();
    expect(screen.getByText(/\(27%\)/)).toBeTruthy();
    expect(screen.getByRole("rowheader", { name: /Infrastructure/ })).toBeTruthy();
    expect(screen.queryByText(/Not scored yet/)).toBeNull();
    // the gold calibration row is not an agent attempt
    expect(screen.queryByRole("columnheader", { name: "gold" })).toBeNull();
  });

  it("renders nothing without agent results", () => {
    const { container } = render(
      <OutcomeBreakdown labels={{}} summary={[summary("gold", { outcomes: { resolved: 20 } })]} />,
    );
    expect(container.innerHTML).toBe("");
  });

  it("has short labels for the grid", () => {
    expect(outcomeShort("wrong_file")).toBe("wrong file");
    expect(outcomeShort("unknown")).toBe("unknown");
  });
});
