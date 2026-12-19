// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import TaskDetailPage from "./page";
import { api } from "@/lib/api";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useParams: () => ({ id: "9" }),
}));
vi.mock("@/lib/auth", () => ({
  useAuth: () => ({ user: { id: 1, email: "a@b.com" }, loading: false, demoMode: true }),
}));
vi.mock("@/components/ui/toast", () => ({ useToast: () => vi.fn() }));
vi.mock("@/lib/api", async (orig) => {
  const actual = await orig<typeof import("@/lib/api")>();
  return {
    ...actual,
    api: {
      getTask: vi.fn(),
      listTaskRuns: vi.fn(),
      getRun: vi.fn(),
      streamRun: vi.fn(),
      getRunTrace: vi.fn(),
      listRunCheckpoints: vi.fn(),
    },
  };
});
const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

const TASK = {
  id: 9,
  owner_id: 1,
  repo_url: "https://github.com/example/weather",
  base_commit: null,
  base_branch: "main",
  repo_full_name: "example/weather",
  issue_number: 3,
  issue_title: "Fix the weather parser",
  issue_url: null,
  test_command: "pytest -q",
  target_path: null,
  description: null,
  created_at: "2026-12-01T00:00:00Z",
};

const RUN = {
  id: 42,
  task_id: 9,
  status: "validated",
  model: "test-model",
  base_commit: null,
  plan: "Fix it",
  attempts: 1,
  llm_calls: 2,
  prompt_tokens: 10,
  completion_tokens: 5,
  cancel_requested: false,
  use_rag: true,
  target_path: null,
  retrieval: null,
  review_warnings: null,
  diff: null,
  test_passed: true,
  sandbox_output: null,
  error: null,
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
  events: [],
  pull_request: null,
};

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("TaskDetailPage loading", () => {
  it("never shows 'No runs yet' while the runs of a task are still loading", async () => {
    let releaseRuns: (value: unknown) => void = () => undefined;
    mocked.getTask.mockResolvedValue(TASK);
    mocked.listTaskRuns.mockReturnValue(new Promise((r) => (releaseRuns = r)));
    mocked.getRun.mockResolvedValue(RUN);
    mocked.getRunTrace.mockResolvedValue({ spans: [] });
    mocked.listRunCheckpoints.mockResolvedValue([]);

    render(<TaskDetailPage />);
    await waitFor(() => expect(mocked.getTask).toHaveBeenCalled());
    // The task has loaded but its runs have not: the empty state must not flash.
    expect(screen.queryByText("No runs yet")).toBeNull();

    releaseRuns([{ ...RUN, events: undefined }]);
    await waitFor(() => expect(mocked.getRun).toHaveBeenCalledWith(42));
    await waitFor(() =>
      expect(screen.getAllByText(/Fix the weather parser/).length).toBeGreaterThan(0),
    );
    expect(screen.queryByText("No runs yet")).toBeNull();
  });

  it("shows 'No runs yet' once a task is known to have no runs", async () => {
    mocked.getTask.mockResolvedValue(TASK);
    mocked.listTaskRuns.mockResolvedValue([]);

    render(<TaskDetailPage />);
    expect(await screen.findByText("No runs yet")).toBeTruthy();
    expect(mocked.getRun).not.toHaveBeenCalled();
  });
});
