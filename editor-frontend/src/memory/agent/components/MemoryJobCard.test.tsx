import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import {
	retryFailedMemoryTasksMemoryAgentJobsMemoryJobIdRetryFailedPost,
	startMemoryJobMemoryAgentJobsMemoryJobIdStartPost,
} from "@/api/endpoints/default/default";
import type { MemoryJobSummary } from "@/api/models";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryJobCard } from "./MemoryJobCard";

// Replace the HTTP boundary; keep the card and its job-level controls real.
vi.mock("@/api/endpoints/default/default", () => ({
	abortMemoryJobMemoryAgentJobsMemoryJobIdAbortPost: vi.fn(),
	removeMemoryJobMemoryAgentJobsMemoryJobIdDelete: vi.fn(),
	retryFailedMemoryTasksMemoryAgentJobsMemoryJobIdRetryFailedPost: vi.fn(),
	startMemoryJobMemoryAgentJobsMemoryJobIdStartPost: vi.fn(),
}));

const summary: MemoryJobSummary = {
	job: {
		memoryJobId: "job-1",
		memoryGroupId: "group-1",
		claimExpiresAt: null,
		createdAt: "2026-11-01T00:00:00Z",
		updatedAt: "2026-11-01T00:00:00Z",
		jobParams: {
			version: 3,
			stages: [
				{
					stageName: "record_memories",
					modelName: "deepseek:deepseek-v4-flash-low",
					toolsets: {},
				},
				{ stageName: "translate_terms", modelName: "deepseek:deepseek-v4-flash-low" },
			],
		},
	},
	taskCounts: { completed: 1, pending: 2, processing: 0, failed: 1 },
	isClaimed: false,
};

describe("MemoryJobCard", () => {
	beforeEach(() => {
		vi.clearAllMocks();
	});

	it("retries all failed tasks from the card and notifies dispatch", async () => {
		const onReloadSummary = vi.fn(async () => true);
		const onWatchDispatch = vi.fn();
		vi.mocked(
			retryFailedMemoryTasksMemoryAgentJobsMemoryJobIdRetryFailedPost,
		).mockResolvedValue({
			data: summary.job,
			status: 202,
			headers: new Headers(),
		});

		render(
			<MemoryJobCard
				summary={summary}
				claimed={false}
				refreshingSummary={false}
				onOpenTasks={() => {}}
				onReloadSummary={onReloadSummary}
				onRemoveJob={() => {}}
				onWatchDispatch={onWatchDispatch}
			/>,
		);

		fireEvent.click(screen.getByRole("button", { name: "Retry failed (1)" }));

		await waitFor(() =>
			expect(
				retryFailedMemoryTasksMemoryAgentJobsMemoryJobIdRetryFailedPost,
			).toHaveBeenCalledWith("job-1"),
		);
		expect(onWatchDispatch).toHaveBeenCalledOnce();
		expect(onReloadSummary).toHaveBeenCalledOnce();
	});

	it("shows job-level action errors directly on the card", async () => {
		vi.mocked(startMemoryJobMemoryAgentJobsMemoryJobIdStartPost).mockResolvedValue({
			data: { detail: "Another job is already running." },
			status: 409,
			headers: new Headers(),
		});

		render(
			<MemoryJobCard
				summary={{
					...summary,
					taskCounts: { completed: 0, pending: 2, processing: 0, failed: 0 },
				}}
				claimed={false}
				refreshingSummary={false}
				onOpenTasks={() => {}}
				onReloadSummary={async () => true}
				onRemoveJob={() => {}}
				onWatchDispatch={() => {}}
			/>,
		);

		fireEvent.click(screen.getByRole("button", { name: "Start memory-agent job" }));

		expect(await screen.findByRole("alert")).toHaveTextContent(
			"Another job is already running.",
		);
		expect(screen.getByRole("button", { name: "Inspect job tasks" })).toBeVisible();
	});
});
