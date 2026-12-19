import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { EvalConfigSummary, EvalOutcome } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Why each attempt ended as it did — mirrors app.evals.swebench.OUTCOMES. */
export const OUTCOMES: { key: EvalOutcome; label: string; short: string; swatch: string }[] = [
  { key: "resolved", label: "Resolved", short: "resolved", swatch: "bg-success" },
  {
    key: "wrong_fix",
    label: "Wrong fix — right file, tests still fail",
    short: "wrong fix",
    swatch: "bg-destructive",
  },
  {
    key: "wrong_file",
    label: "Wrong file — retrieval missed the bug",
    short: "wrong file",
    swatch: "bg-warning",
  },
  {
    key: "edit_failed",
    label: "Edit didn't apply to the file",
    short: "edit failed",
    swatch: "bg-primary",
  },
  {
    key: "patch_not_applied",
    label: "Patch didn't apply in the harness",
    short: "patch rejected",
    swatch: "bg-info",
  },
  {
    key: "agent_error",
    label: "Agent stopped without a patch",
    short: "no patch",
    swatch: "bg-destructive/50",
  },
  {
    key: "infra",
    label: "Infrastructure — network, checkout or quota; never reached the agent",
    short: "infra",
    swatch: "bg-muted-foreground/40",
  },
  { key: "pending", label: "Not scored yet", short: "pending", swatch: "bg-muted" },
];

export const outcomeShort = (key: string) => OUTCOMES.find((o) => o.key === key)?.short ?? key;

const pct = (x: number) => `${Math.round(x * 100)}%`;

export function OutcomeBreakdown({
  summary,
  labels,
}: {
  summary: EvalConfigSummary[];
  labels: Record<string, string>;
}) {
  const rows = summary.filter((s) => s.config !== "gold" && s.generated > 0);
  if (rows.length === 0) return null;
  const used = OUTCOMES.filter((o) => rows.some((s) => (s.outcomes[o.key] ?? 0) > 0));

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Why attempts failed</CardTitle>
        <p className="text-xs text-muted-foreground">
          Every attempt is classified by its most fundamental cause. Infrastructure failures never
          reached the agent, so the rate over real attempts leaves them out.
        </p>
      </CardHeader>
      <CardContent className="space-y-5">
        <ul className="space-y-4">
          {rows.map((s) => (
            <li key={s.config} className="space-y-1.5">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
                <span className="font-medium">{labels[s.config] ?? s.config}</span>
                <span className="text-muted-foreground">
                  <span className="font-mono text-foreground">
                    {s.resolved}/{s.attempted}
                  </span>{" "}
                  real attempts resolved
                  {s.attempted_resolve_rate !== null && ` (${pct(s.attempted_resolve_rate)})`}
                </span>
              </div>
              <div
                className="flex h-3 gap-px overflow-hidden rounded-full bg-muted"
                role="img"
                aria-label={`${labels[s.config] ?? s.config}: ${used
                  .map((o) => `${s.outcomes[o.key] ?? 0} ${o.short}`)
                  .join(", ")}`}
              >
                {used.map((o) => {
                  const n = s.outcomes[o.key] ?? 0;
                  return n > 0 ? (
                    <div
                      key={o.key}
                      className={cn("h-full", o.swatch)}
                      style={{ width: `${(n / s.generated) * 100}%` }}
                      title={`${o.label}: ${n}`}
                    />
                  ) : null;
                })}
              </div>
            </li>
          ))}
        </ul>
        <div className="relative overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">Attempts per outcome and configuration</caption>
            <thead className="text-left text-xs text-muted-foreground">
              <tr>
                <th scope="col" className="py-1 pr-3 font-medium">
                  Outcome
                </th>
                {rows.map((s) => (
                  <th
                    key={s.config}
                    scope="col"
                    className="whitespace-nowrap py-1 pr-3 font-medium"
                  >
                    {s.config}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {used.map((o) => (
                <tr key={o.key} className="border-t border-border">
                  <th scope="row" className="py-1.5 pr-3 text-left font-normal">
                    <span className="inline-flex items-center gap-2">
                      <span
                        className={cn("h-2.5 w-2.5 shrink-0 rounded-sm", o.swatch)}
                        aria-hidden
                      />
                      {o.label}
                    </span>
                  </th>
                  {rows.map((s) => (
                    <td key={s.config} className="py-1.5 pr-3 font-mono">
                      {s.outcomes[o.key] ?? 0}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}
