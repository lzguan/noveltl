import {
	readMemoryJobSummariesMemoryAgentJobSummariesGet,
	readMemoryJobSummaryMemoryAgentJobSummariesMemoryJobIdGet,
	readMemoryTasksMemoryAgentJobsMemoryJobIdTasksGet,
	retryFailedMemoryTasksMemoryAgentJobsMemoryJobIdRetryFailedPost,
	retryMemoryTaskMemoryAgentJobsMemoryJobIdTasksChapterIdRetryPost,
} from "@/api/endpoints/default/default";
import type { MemoryChapterTask, MemoryJobSummary } from "@/api/models";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryJobBrowser } from "./MemoryJobBrowser";

beforeAll(() => {
	Object.defineProperties(HTMLElement.prototype, {
		hasPointerCapture: { configurable: true, value: () => false },
		releasePointerCapture: { configurable: true, value: () => undefined },
		scrollIntoView: { configurable: true, value: () => undefined },
		setPointerCapture: { configurable: true, value: () => undefined },
	});
});

// Replace HTTP only; keep the browser, job cards, tasks dialog, pagination, and hooks real.
vi.mock("@/api/endpoints/default/default", () => ({
	abortMemoryJobMemoryAgentJobsMemoryJobIdAbortPost: vi.fn(),
	readMemoryJobSummariesMemoryAgentJobSummariesGet: vi.fn(),
	readMemoryJobSummaryMemoryAgentJobSummariesMemoryJobIdGet: vi.fn(),
	readMemoryTasksMemoryAgentJobsMemoryJobIdTasksGet: vi.fn(),
	removeMemoryJobMemoryAgentJobsMemoryJobIdDelete: vi.fn(),
	removeMemoryTaskMemoryAgentJobsMemoryJobIdTasksChapterIdDelete: vi.fn(),
	retryFailedMemoryTasksMemoryAgentJobsMemoryJobIdRetryFailedPost: vi.fn(),
	retryMemoryTaskMemoryAgentJobsMemoryJobIdTasksChapterIdRetryPost: vi.fn(),
	startMemoryJobMemoryAgentJobsMemoryJobIdStartPost: vi.fn(),
	startMemoryTaskMemoryAgentJobsMemoryJobIdTasksChapterIdStartPost: vi.fn(),
}));

function makeSummary(
	memoryJobId: string,
	createdAt: string,
	taskCounts = { completed: 20, pending: 0, processing: 0, failed: 1 },
): MemoryJobSummary {
	return {
		job: {
			memoryJobId,
			memoryGroupId: "group-1",
			claimExpiresAt: null,
			createdAt,
			updatedAt: createdAt,
			jobParams: {
				version: 3,
				stages: [
					{
						stageName: "record_memories",
						modelName: "deepseek:deepseek-v4-flash-low",
						toolsets: {},
					},
					{
						stageName: "translate_terms",
						modelName: "deepseek:deepseek-v4-flash-low",
					},
				],
			},
		},
		taskCounts,
		isClaimed: false,
	};
}

function makeTask(
	memoryJobId: string,
	chapterNum: number,
	overrides: Partial<MemoryChapterTask> = {},
): MemoryChapterTask {
	return {
		memoryJobId,
		chapterId: `${memoryJobId}-chapter-${chapterNum}`,
		chapterNum,
		stageNum: 0,
		taskStatus: "completed",
		attemptCount: 1,
		createdAt: "2026-11-01T00:00:00Z",
		updatedAt: "2026-11-01T00:00:00Z",
		...overrides,
	};
}

describe("MemoryJobBrowser", () => {
	beforeEach(() => {
		vi.resetAllMocks();
	});

	it("opens job tasks in a dialog with pinned pagination, status filtering, and per-task retry", async () => {
		const jobOne = makeSummary("job-1", "2026-11-01T10:00:00Z");
		const failedNaming = makeTask("job-1", 21, { stageNum: 1, taskStatus: "failed" });
		vi.mocked(readMemoryJobSummariesMemoryAgentJobSummariesGet).mockResolvedValue({
			status: 200,
			data: { summaries: [jobOne], serverTime: "2026-11-02T10:05:00Z" },
			headers: new Headers(),
		});
		vi.mocked(readMemoryJobSummaryMemoryAgentJobSummariesMemoryJobIdGet).mockResolvedValue({
			status: 200,
			data: { summary: jobOne, serverTime: "2026-11-02T10:06:00Z" },
			headers: new Headers(),
		});
		vi.mocked(readMemoryTasksMemoryAgentJobsMemoryJobIdTasksGet)
			.mockResolvedValueOnce({
				status: 200,
				data: { count: 21, rows: [makeTask("job-1", 1)] },
				headers: new Headers(),
			})
			.mockResolvedValueOnce({
				status: 200,
				data: { count: 21, rows: [makeTask("job-1", 21)] },
				headers: new Headers(),
			})
			.mockResolvedValueOnce({
				status: 200,
				data: { count: 1, rows: [failedNaming] },
				headers: new Headers(),
			})
			.mockResolvedValueOnce({
				status: 200,
				data: { count: 0, rows: [] },
				headers: new Headers(),
			});
		vi.mocked(
			retryMemoryTaskMemoryAgentJobsMemoryJobIdTasksChapterIdRetryPost,
		).mockResolvedValue({
			status: 202,
			data: { ...failedNaming, taskStatus: "pending" },
			headers: new Headers(),
		});

		render(<MemoryJobBrowser memoryGroupId="group-1" />);

		fireEvent.click(await screen.findByRole("button", { name: "Inspect job tasks" }));
		const dialog = await screen.findByRole("dialog");
		expect(await within(dialog).findByText(/Chapter 1 · Record memories/)).toBeVisible();

		const pagination = within(dialog).getByRole("navigation", { name: "Pagination" });
		expect(pagination).toBeVisible();
		expect(pagination.closest(".overflow-y-auto")).toBeNull();
		expect(pagination).toHaveTextContent("1–1 of 21");

		fireEvent.click(within(dialog).getByRole("button", { name: "Next" }));
		expect(await within(dialog).findByText(/Chapter 21 · Record memories/)).toBeVisible();
		expect(readMemoryTasksMemoryAgentJobsMemoryJobIdTasksGet).toHaveBeenLastCalledWith(
			"job-1",
			{ skip: 20, limit: 20 },
			expect.objectContaining({ signal: expect.any(AbortSignal) }),
		);

		const statusSelect = within(dialog).getByRole("combobox", {
			name: "Filter tasks by status",
		});
		fireEvent.pointerDown(statusSelect, { button: 0, ctrlKey: false, pointerType: "mouse" });
		fireEvent.click(screen.getByRole("option", { name: "Failed (1)" }));
		expect(await within(dialog).findByText(/Chapter 21 · Translate terms/)).toBeVisible();
		expect(readMemoryTasksMemoryAgentJobsMemoryJobIdTasksGet).toHaveBeenLastCalledWith(
			"job-1",
			{ skip: 0, limit: 20, status: "failed" },
			expect.objectContaining({ signal: expect.any(AbortSignal) }),
		);

		fireEvent.click(within(dialog).getByRole("button", { name: "Retry" }));
		await waitFor(() =>
			expect(
				retryMemoryTaskMemoryAgentJobsMemoryJobIdTasksChapterIdRetryPost,
			).toHaveBeenCalledWith("job-1", "job-1-chapter-21", { stageNum: 1 }),
		);
	});

	it("retries all failed tasks from inside the job tasks dialog", async () => {
		const jobOne = makeSummary("job-1", "2026-11-01T10:00:00Z", {
			completed: 10,
			pending: 5,
			processing: 0,
			failed: 2,
		});
		vi.mocked(readMemoryJobSummariesMemoryAgentJobSummariesGet).mockResolvedValue({
			status: 200,
			data: { summaries: [jobOne], serverTime: "2026-11-02T10:05:00Z" },
			headers: new Headers(),
		});
		vi.mocked(readMemoryJobSummaryMemoryAgentJobSummariesMemoryJobIdGet).mockResolvedValue({
			status: 200,
			data: { summary: jobOne, serverTime: "2026-11-02T10:06:00Z" },
			headers: new Headers(),
		});
		vi.mocked(readMemoryTasksMemoryAgentJobsMemoryJobIdTasksGet).mockResolvedValue({
			status: 200,
			data: { count: 1, rows: [makeTask("job-1", 11, { taskStatus: "failed" })] },
			headers: new Headers(),
		});
		vi.mocked(
			retryFailedMemoryTasksMemoryAgentJobsMemoryJobIdRetryFailedPost,
		).mockResolvedValue({
			status: 202,
			data: jobOne.job,
			headers: new Headers(),
		});

		render(<MemoryJobBrowser memoryGroupId="group-1" />);

		fireEvent.click(await screen.findByRole("button", { name: "Inspect job tasks" }));
		const dialog = await screen.findByRole("dialog");
		expect(await within(dialog).findByText(/Chapter 11 · Record memories/)).toBeVisible();

		fireEvent.click(within(dialog).getByRole("button", { name: "Retry failed" }));
		await waitFor(() =>
			expect(
				retryFailedMemoryTasksMemoryAgentJobsMemoryJobIdRetryFailedPost,
			).toHaveBeenCalledWith("job-1"),
		);
	});
});
