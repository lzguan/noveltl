import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { vi } from "vitest";
import { RightPanelTabActiveContext } from "../rightPanelTabActive";
import { TranslationsPanel } from "./TranslationsPanel";
import type {
	TranslationBatchDetail,
	TranslationJobSummary,
	TranslationTaskFailureRead,
} from "@/api/models";

const job: TranslationJobSummary = {
	jobId: "job-1",
	config: {},
	stages: [
		{
			stageId: "stage-1",
			stageNum: 0,
			action: "translate",
			config: {},
			stagedChapterCount: 0,
		},
	],
	progress: {
		totalTasks: 6,
		completedTasks: 1,
		totalBatches: 6,
		completedBatches: 1,
		activeBatches: 1,
		failedBatches: 1,
		cancelledBatches: 0,
		startableBatches: 3,
		resumableBatches: 4,
		retryableBatches: 5,
	},
};
const batches: TranslationBatchDetail[] = Array.from({ length: 6 }, (_, index) => ({
	batchId: `batch-${index}`,
	batchNum: index,
	tasks: [
		{
			taskId: `task-${index}`,
			batchId: `batch-${index}`,
			stageId: "stage-1",
			status: index === 0 ? "complete" : index === 2 ? "finalizing" : "ready",
			failedAt: index === 2 ? "2026-09-18T00:00:00Z" : null,
			error: index === 2 ? "Missing chapter" : null,
			claimExpiresAt: null,
			requestFileId: null,
			outputFileId: null,
		},
	],
}));
// The viewer serves operators with persisted progress and scoped controls. Mock
// only HTTP to simulate queue failures and changing snapshots; keep clients/UI real.
afterEach(() => {
	vi.unstubAllGlobals();
	vi.useRealTimers();
});
function setup(
	jobOverrides: Partial<TranslationJobSummary> = {},
	options: {
		failuresByTaskId?: Record<string, TranslationTaskFailureRead[]>;
		failFailures?: boolean;
		onSelectChapter?: (chapterId: string) => void;
	} = {},
) {
	const activeJob: TranslationJobSummary = { ...job, ...jobOverrides };
	const reads: string[] = [];
	const posts: string[] = [];
	const onSelectChapter = options.onSelectChapter ?? vi.fn();
	let readFails = false;
	let release: (() => void) | undefined;
	vi.stubGlobal(
		"fetch",
		vi.fn(async (url: string, fetchOptions?: RequestInit) => {
			const parsed = new URL(url, "http://localhost");
			if (fetchOptions?.method === "POST") {
				posts.push(parsed.pathname);
				await new Promise<void>((resolve) => {
					release = resolve;
				});
				return Response.json({
					affectedBatchIds: ["batch-1"],
					dispatchedTaskIds: [],
					dispatchFailedTaskIds: ["task-1"],
				});
			}
			reads.push(url);
			const failureMatch = parsed.pathname.match(/\/tasks\/([^/]+)\/failures$/);
			if (failureMatch) {
				if (options.failFailures) {
					return Response.json({ detail: "Failures unavailable" }, { status: 503 });
				}
				const taskId = failureMatch[1];
				return Response.json({
					taskId,
					failures: options.failuresByTaskId?.[taskId] ?? [],
				});
			}
			if (readFails) return Response.json({ detail: "Read unavailable" }, { status: 503 });
			if (parsed.pathname.endsWith("/outputs")) {
				return Response.json({
					selectedStageId: parsed.searchParams.get("stageId") ?? "stage-1",
					items: [],
					unstagedBatches: [],
					targetNovels: [],
					defaultTargetNovelId: null,
				});
			}
			if (parsed.pathname.endsWith("/batches")) {
				const offset = Number(parsed.searchParams.get("offset"));
				return Response.json({
					job: activeJob,
					items: batches.slice(offset, offset + 5),
					total: 6,
					observedAt: "2026-09-18T00:00:00Z",
				});
			}
			return Response.json({
				items: parsed.searchParams.get("offset") === "5" ? [] : [activeJob],
				total: 6,
			});
		}),
	);
	// Rendered as right-panel tab content so tests can hide the tab without remounting.
	const panel = (active: boolean) => (
		<RightPanelTabActiveContext value={active}>
			<TranslationsPanel
				novelId="novel-1"
				sourceWorkId="work-1"
				currentChapterId="ch-1"
				chapterNumbers={[1, 2]}
				onSelectChapter={onSelectChapter}
			/>
		</RightPanelTabActiveContext>
	);
	const view = render(panel(true));
	return {
		view,
		setTabActive: (active: boolean) => view.rerender(panel(active)),
		reads,
		posts,
		onSelectChapter,
		failReads: () => {
			readFails = true;
		},
		release: () => release?.(),
	};
}
it("loads paged history and fetches batches only when their dialog is open", async () => {
	const { reads } = setup();
	await screen.findByRole("heading", { name: "Job job-1" });
	expect(reads.every((url) => !url.includes("/batches"))).toBe(true);
	expect(reads[0]).toContain("novelId=novel-1");
	fireEvent.click(screen.getByRole("button", { name: "Show details for job job-1" }));
	await screen.findByRole("heading", { name: "Batch 5" });
	const dialog = within(screen.getByRole("dialog"));
	expect(dialog.queryByRole("heading", { name: "Batch 6" })).not.toBeInTheDocument();
	fireEvent.click(dialog.getByRole("button", { name: "Next" }));
	await dialog.findByRole("heading", { name: "Batch 6" });
	expect(dialog.queryByRole("heading", { name: "Batch 1" })).not.toBeInTheDocument();
	expect(reads.some((url) => url.includes("/batches?offset=5"))).toBe(true);
	fireEvent.click(dialog.getByRole("button", { name: "Close" }));
	fireEvent.click(screen.getByRole("button", { name: "Next" }));
	await screen.findByText("No jobs on this page.");
	expect(reads.some((url) => url.includes("novelId=novel-1&offset=5"))).toBe(true);
});
it("scopes batch controls, prevents duplicate requests, and reports partial dispatch failures", async () => {
	const { posts, release } = setup();
	fireEvent.click(await screen.findByRole("button", { name: "Show details for job job-1" }));
	const heading = await screen.findByRole("heading", { name: "Batch 2" });
	const batch = within(heading.closest("section")!);
	expect(batch.getByRole("button", { name: "Retry" })).toBeDisabled();
	expect(batch.queryByRole("button", { name: "Resume" })).not.toBeInTheDocument();
	const failedBatch = within(
		screen.getByRole("heading", { name: "Batch 3" }).closest("section")!,
	);
	expect(failedBatch.getByRole("button", { name: "Retry" })).toBeEnabled();
	expect(failedBatch.getByRole("button", { name: "Resume" })).toBeDisabled();
	expect(failedBatch.queryByRole("button", { name: "Start" })).not.toBeInTheDocument();
	fireEvent.click(batch.getByRole("button", { name: "Start" }));
	fireEvent.click(batch.getByRole("button", { name: "Start" }));
	expect(batch.getByRole("button", { name: "Start" })).toBeDisabled();
	expect(posts).toEqual(["/api/translation-jobs/job-1/batches/batch-1/start"]);
	release();
	await within(screen.getByRole("dialog")).findByText(/tasks could not be queued/);
	await waitFor(() => expect(batch.getByRole("button", { name: "Start" })).toBeEnabled());
});
it("retains the previous snapshot and shows a refresh error", async () => {
	const { failReads } = setup();
	await screen.findByRole("heading", { name: "Job job-1" });
	failReads();
	fireEvent.click(screen.getByRole("button", { name: "Refresh jobs" }));
	await screen.findByRole("alert");
	expect(screen.getByRole("alert")).toHaveTextContent("Read unavailable");
	expect(screen.getByRole("heading", { name: "Job job-1" })).toBeInTheDocument();
});

it("polls the current page and stops polling when the viewer unmounts", async () => {
	vi.useFakeTimers();
	const harness = await act(async () => setup());
	expect(harness.reads).toHaveLength(1);
	await act(async () => {
		await vi.advanceTimersByTimeAsync(5000);
	});
	expect(harness.reads).toHaveLength(2);
	harness.view.unmount();
	await act(async () => {
		await vi.advanceTimersByTimeAsync(10000);
	});
	expect(harness.reads).toHaveLength(2);
});

it("pauses polling while its tab is hidden and reloads when shown again", async () => {
	vi.useFakeTimers();
	const harness = await act(async () => setup());
	expect(harness.reads).toHaveLength(1);
	await act(async () => harness.setTabActive(false));
	await act(async () => {
		await vi.advanceTimersByTimeAsync(15000);
	});
	expect(harness.reads).toHaveLength(1);
	expect(screen.getByRole("heading", { name: "Job job-1", hidden: true })).toBeInTheDocument();
	await act(async () => harness.setTabActive(true));
	expect(harness.reads).toHaveLength(2);
	await act(async () => {
		await vi.advanceTimersByTimeAsync(5000);
	});
	expect(harness.reads).toHaveLength(3);
});

it("disables Review and hints when completed batches have no staged outputs", async () => {
	setup({
		stages: [
			{
				stageId: "stage-1",
				stageNum: 0,
				action: "translate",
				config: {},
				stagedChapterCount: 0,
			},
		],
	});
	await screen.findByRole("heading", { name: "Job job-1" });
	expect(screen.getByText("Outputs not staged")).toBeInTheDocument();
	expect(screen.getByRole("button", { name: "Review" })).toBeDisabled();

	fireEvent.click(screen.getByRole("button", { name: "Show details for job job-1" }));
	const dialog = within(await screen.findByRole("dialog"));
	await dialog.findByRole("heading", { name: "Batch 1" });
	expect(dialog.getByText("Outputs not staged")).toBeInTheDocument();
	expect(dialog.getByRole("button", { name: "Review" })).toBeDisabled();
});

it("enables Review and opens the inline right-panel review view when outputs are staged", async () => {
	setup({
		stages: [
			{
				stageId: "stage-1",
				stageNum: 0,
				action: "translate",
				config: {},
				stagedChapterCount: 3,
			},
		],
	});
	await screen.findByRole("heading", { name: "Job job-1" });
	expect(screen.getByText(/3 staged/)).toBeInTheDocument();
	expect(screen.queryByText("Outputs not staged")).not.toBeInTheDocument();

	const reviewButton = screen.getByRole("button", { name: "Review" });
	expect(reviewButton).toBeEnabled();
	fireEvent.click(reviewButton);

	expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
	expect(screen.getByRole("region", { name: "Review translation outputs" })).toBeInTheDocument();
	await screen.findByText("No staged translated chapters are available for this job yet.");

	fireEvent.click(screen.getByRole("button", { name: "Jobs" }));
	await screen.findByRole("heading", { name: "Job job-1" });
});

it("lazy-loads task failure attempts, links errored chapters, and collapses salvaged chapters", async () => {
	const { reads, onSelectChapter } = setup(
		{},
		{
			failuresByTaskId: {
				"task-2": [
					{
						failureId: "fail-1",
						attemptNum: 1,
						createdAt: "2026-09-18T03:10:00Z",
						providerBatchId: "batch_abc123",
						error: "Batch item failed",
						salvagedChapterNums: [1, 2],
						errors: [
							{
								source: "provider_error",
								chapterId: "ch-4",
								chapterNum: 4,
								code: "data_inspection_failed",
								error: "Input data may contain inappropriate content.",
							},
							{
								source: "missing",
								chapterId: "ch-5",
								chapterNum: 5,
								error: "Missing output record",
							},
						],
					},
				],
			},
		},
	);
	fireEvent.click(await screen.findByRole("button", { name: "Show details for job job-1" }));
	const failedBatch = within(
		(await screen.findByRole("heading", { name: "Batch 3" })).closest("section")!,
	);
	expect(reads.some((url) => url.includes("/failures"))).toBe(false);

	fireEvent.click(failedBatch.getByRole("button", { name: "Show error" }));
	await failedBatch.findByText("Attempt 1");
	expect(reads.filter((url) => url.includes("/tasks/task-2/failures"))).toHaveLength(1);
	expect(failedBatch.getByText("batch_abc123")).toBeInTheDocument();
	expect(failedBatch.getByText("data_inspection_failed")).toBeInTheDocument();
	expect(
		failedBatch.getByText("Input data may contain inappropriate content."),
	).toBeInTheDocument();
	expect(failedBatch.getByText("missing")).toBeInTheDocument();
	expect(failedBatch.getByText("2 salvaged chapters")).toBeInTheDocument();

	fireEvent.click(failedBatch.getByRole("button", { name: "Ch. 4" }));
	expect(onSelectChapter).toHaveBeenCalledWith("ch-4");
	expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("keeps task summary error visible when fetching archived failures fails", async () => {
	setup({}, { failFailures: true });
	fireEvent.click(await screen.findByRole("button", { name: "Show details for job job-1" }));
	const failedBatch = within(
		(await screen.findByRole("heading", { name: "Batch 3" })).closest("section")!,
	);

	fireEvent.click(failedBatch.getByRole("button", { name: "Show error" }));
	expect(failedBatch.getByText("Missing chapter")).toBeInTheDocument();
	await failedBatch.findByRole("alert");
	expect(failedBatch.getByRole("alert")).toHaveTextContent("Failures unavailable");
});

it("displays final-stage staged counts on job cards and per-stage counts in details", async () => {
	setup({
		chapterCount: 99,
		stages: [
			{
				stageId: "stage-0",
				stageNum: 0,
				action: "load_inputs",
				config: {},
				stagedChapterCount: null,
			},
			{
				stageId: "stage-1",
				stageNum: 1,
				action: "translate",
				config: {},
				stagedChapterCount: 99,
			},
			{
				stageId: "stage-2",
				stageNum: 2,
				action: "translate",
				config: {},
				stagedChapterCount: 95,
			},
		],
	});
	await screen.findByRole("heading", { name: "Job job-1" });
	expect(screen.getByText(/95 \/ 99 staged/)).toBeInTheDocument();

	fireEvent.click(screen.getByRole("button", { name: "Show details for job job-1" }));
	const dialog = within(await screen.findByRole("dialog"));
	await dialog.findByText("load inputs → translate (99/99) → translate (95/99)");
});
