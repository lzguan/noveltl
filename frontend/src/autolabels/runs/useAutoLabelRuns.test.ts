import { act, renderHook } from "@testing-library/react";
import {
	cancelAutolabelRunAutoLabelRunsRunIdCancelPost,
	createAutolabelsAutoLabelsPost,
	pauseAutolabelRunAutoLabelRunsRunIdPausePost,
	readAutoLabelRunsAutoLabelRunsGet,
	readAutoLabelsByRunAutoLabelRunsRunIdAutoLabelsGet,
	resumeAutolabelRunAutoLabelRunsRunIdResumePost,
} from "@/api/endpoints/default/default";
import type {
	AutoLabelMetaWithCid,
	AutoLabelProgress,
	AutoLabelRun,
	AutoLabelRunStatus,
} from "@/api/models";
import {
	AUTO_LABEL_RUN_POLL_INTERVAL_MS,
	MAX_IDLE_POLL_INTERVAL_MS,
	useAutoLabelRuns,
} from "./useAutoLabelRuns";

vi.mock("@/api/endpoints/default/default", () => ({
	cancelAutolabelRunAutoLabelRunsRunIdCancelPost: vi.fn(),
	createAutolabelsAutoLabelsPost: vi.fn(),
	pauseAutolabelRunAutoLabelRunsRunIdPausePost: vi.fn(),
	readAutoLabelRunsAutoLabelRunsGet: vi.fn(),
	readAutoLabelsByRunAutoLabelRunsRunIdAutoLabelsGet: vi.fn(),
	resumeAutolabelRunAutoLabelRunsRunIdResumePost: vi.fn(),
}));

const readRuns = vi.mocked(readAutoLabelRunsAutoLabelRunsGet);
const readRunAutoLabels = vi.mocked(readAutoLabelsByRunAutoLabelRunsRunIdAutoLabelsGet);
const createAutoLabels = vi.mocked(createAutolabelsAutoLabelsPost);
const pauseRun = vi.mocked(pauseAutolabelRunAutoLabelRunsRunIdPausePost);
const resumeRun = vi.mocked(resumeAutolabelRunAutoLabelRunsRunIdResumePost);
const cancelRun = vi.mocked(cancelAutolabelRunAutoLabelRunsRunIdCancelPost);

function makeRun(runId: string, minute = 0, status: AutoLabelRunStatus = "active"): AutoLabelRun {
	return {
		runId,
		novelId: "novel-1",
		triggeredBy: "user-1",
		modelName: "do_nothing",
		modelParams: {},
		status,
		createdAt: `2026-11-22T10:${String(minute).padStart(2, "0")}:00Z`,
	};
}

function makeAutoLabel(
	autoLabelId: string,
	runId: string,
	status: AutoLabelProgress,
): AutoLabelMetaWithCid {
	return {
		chapterId: "chapter-1",
		autoLabelMeta: {
			autoLabelId,
			runId,
			chapterContentId: "cc-1",
			autoLabelStatus: status,
			autoLabelMessage: null,
			autoLabelLastJobId: null,
		},
	};
}

function runsResponse(data: AutoLabelRun[]) {
	return { status: 200 as const, data, headers: new Headers() };
}

function autoLabelsResponse(data: AutoLabelMetaWithCid[]) {
	return { status: 200 as const, data, headers: new Headers() };
}

async function advance(ms: number) {
	await act(async () => {
		await vi.advanceTimersByTimeAsync(ms);
	});
}

beforeEach(() => {
	vi.useFakeTimers();
	readRuns.mockReset();
	readRunAutoLabels.mockReset();
	createAutoLabels.mockReset();
	pauseRun.mockReset();
	resumeRun.mockReset();
	cancelRun.mockReset();
});

afterEach(() => {
	vi.useRealTimers();
});

test("seeds runs on mount, loads selected run on demand, and polls active runs until complete", async () => {
	const runActive = makeRun("run-a", 1, "active");
	const runComplete = makeRun("run-a", 1, "complete");
	readRuns
		.mockResolvedValueOnce(runsResponse([runActive]))
		.mockResolvedValueOnce(runsResponse([runComplete]));
	readRunAutoLabels
		.mockResolvedValueOnce(autoLabelsResponse([makeAutoLabel("al-1", "run-a", "processing")]))
		.mockResolvedValueOnce(autoLabelsResponse([makeAutoLabel("al-1", "run-a", "done")]));
	const onSelectedRunChange = vi.fn();

	const { result } = renderHook(() =>
		useAutoLabelRuns({ novelId: "novel-1", onSelectedRunChange }),
	);
	await advance(0);

	expect(readRuns).toHaveBeenCalledTimes(1);
	expect(result.current.runs.map((entry) => entry.run.runId)).toEqual(["run-a"]);
	expect(result.current.runs[0].status).toBe("idle");

	act(() => {
		result.current.selectRun("run-a");
	});
	await advance(0);

	expect(readRunAutoLabels).toHaveBeenCalledTimes(1);
	expect(result.current.selectedRunId).toBe("run-a");
	expect(result.current.runs[0].status).toBe("ready");
	expect(onSelectedRunChange).toHaveBeenLastCalledWith({
		runId: "run-a",
		status: "ready",
		autolabels: [makeAutoLabel("al-1", "run-a", "processing")],
	});

	await advance(AUTO_LABEL_RUN_POLL_INTERVAL_MS);
	expect(readRunAutoLabels).toHaveBeenCalledTimes(2);
	expect(result.current.runs[0].run.status).toBe("complete");
	expect(onSelectedRunChange).toHaveBeenLastCalledWith({
		runId: "run-a",
		status: "ready",
		autolabels: [makeAutoLabel("al-1", "run-a", "done")],
	});

	// Polling stops once no runs remain active.
	await advance(AUTO_LABEL_RUN_POLL_INTERVAL_MS * 5);
	expect(readRunAutoLabels).toHaveBeenCalledTimes(2);
});

test("createRun adds and selects the new run, then polls it until finished", async () => {
	const createdRun = makeRun("run-created", 5, "active");
	const finishedRun = makeRun("run-created", 5, "complete");
	readRuns
		.mockResolvedValueOnce(runsResponse([]))
		.mockResolvedValueOnce(runsResponse([finishedRun]));
	const pendingAl = makeAutoLabel("al-1", "run-created", "pending");
	const doneAl = makeAutoLabel("al-1", "run-created", "done");
	createAutoLabels.mockResolvedValueOnce({
		status: 200,
		data: { run: createdRun, autolabels: [pendingAl] },
		headers: new Headers(),
	});
	readRunAutoLabels.mockResolvedValueOnce(autoLabelsResponse([doneAl]));
	const onSelectedRunChange = vi.fn();

	const { result } = renderHook(() =>
		useAutoLabelRuns({ novelId: "novel-1", onSelectedRunChange }),
	);
	await advance(0);

	await act(async () => {
		const res = await result.current.createRun("do_nothing", {}, { start: 1, end: 5 });
		expect(res).toEqual({ ok: true, run: createdRun });
	});

	expect(createAutoLabels).toHaveBeenCalledWith({
		novelId: "novel-1",
		modelName: "do_nothing",
		params: {},
		start: 1,
		end: 5,
		isPublic: null,
		chapterIds: null,
	});
	expect(result.current.selectedRunId).toBe("run-created");
	expect(onSelectedRunChange).toHaveBeenLastCalledWith({
		runId: "run-created",
		status: "ready",
		autolabels: [pendingAl],
	});

	await advance(AUTO_LABEL_RUN_POLL_INTERVAL_MS);
	expect(readRunAutoLabels).toHaveBeenCalledTimes(1);
	expect(onSelectedRunChange).toHaveBeenLastCalledWith({
		runId: "run-created",
		status: "ready",
		autolabels: [doneAl],
	});
});

test("createRun returns typed error reasons without mutating state", async () => {
	readRuns.mockResolvedValueOnce(runsResponse([]));
	createAutoLabels.mockResolvedValueOnce({
		status: 503,
		data: { detail: "NER unavailable" },
		headers: new Headers(),
	});

	const { result } = renderHook(() => useAutoLabelRuns({ novelId: "novel-1" }));
	await advance(0);

	await act(async () => {
		expect(await result.current.createRun("do_nothing", {}, {})).toEqual({
			ok: false,
			reason: "unavailable",
		});
	});
	expect(result.current.runs).toEqual([]);
	expect(result.current.creating).toBe(false);
});

test("controlRun pauses, resumes, cancels, and stops polling while paused", async () => {
	const active = makeRun("run-a", 1, "active");
	const paused = makeRun("run-a", 1, "paused");
	const cancelled = makeRun("run-a", 1, "cancelled");
	readRuns.mockResolvedValue(runsResponse([active]));
	readRunAutoLabels.mockResolvedValue(
		autoLabelsResponse([makeAutoLabel("al-1", "run-a", "processing")]),
	);
	pauseRun.mockResolvedValueOnce({ status: 200, data: paused, headers: new Headers() });
	resumeRun.mockResolvedValueOnce({ status: 200, data: active, headers: new Headers() });
	cancelRun.mockResolvedValueOnce({ status: 200, data: cancelled, headers: new Headers() });

	const { result } = renderHook(() => useAutoLabelRuns({ novelId: "novel-1" }));
	await advance(0);

	await act(async () => {
		expect(await result.current.controlRun("run-a", "pause")).toEqual({
			ok: true,
			run: paused,
		});
	});
	await advance(0);
	expect(result.current.runs[0].run.status).toBe("paused");

	const callsWhilePaused = readRunAutoLabels.mock.calls.length;
	await advance(AUTO_LABEL_RUN_POLL_INTERVAL_MS * 5);
	expect(readRunAutoLabels).toHaveBeenCalledTimes(callsWhilePaused);

	await act(async () => {
		expect(await result.current.controlRun("run-a", "resume")).toEqual({
			ok: true,
			run: active,
		});
	});
	await advance(0);
	expect(result.current.runs[0].run.status).toBe("active");

	await act(async () => {
		expect(await result.current.controlRun("run-a", "cancel")).toEqual({
			ok: true,
			run: cancelled,
		});
	});
	await advance(0);
	expect(result.current.runs[0].run.status).toBe("cancelled");
});

test("a poll that changes nothing does not trigger extra re-renders", async () => {
	const runA = makeRun("run-a", 1, "active");
	readRuns.mockResolvedValue(runsResponse([runA]));
	readRunAutoLabels.mockResolvedValue(
		autoLabelsResponse([makeAutoLabel("al-1", "run-a", "processing")]),
	);
	let renders = 0;

	const { result } = renderHook(() => {
		renders += 1;
		return useAutoLabelRuns({ novelId: "novel-1" });
	});
	await advance(0);
	act(() => {
		result.current.selectRun("run-a");
	});
	await advance(0);
	const rendersAfterFirstLoad = renders;

	await advance(AUTO_LABEL_RUN_POLL_INTERVAL_MS * 3);
	expect(readRunAutoLabels.mock.calls.length).toBeGreaterThanOrEqual(3);
	expect(renders).toBe(rendersAfterFirstLoad);
});

test("refreshAll reloads the run list and re-fetches the selected run", async () => {
	const runA = makeRun("run-a", 1, "complete");
	const runB = makeRun("run-b", 2, "complete");
	readRuns
		.mockResolvedValueOnce(runsResponse([runA]))
		.mockResolvedValueOnce(runsResponse([runA, runB]));
	readRunAutoLabels
		.mockResolvedValueOnce(autoLabelsResponse([makeAutoLabel("al-1", "run-a", "done")]))
		.mockResolvedValueOnce(autoLabelsResponse([makeAutoLabel("al-1", "run-a", "done")]));

	const { result } = renderHook(() => useAutoLabelRuns({ novelId: "novel-1" }));
	await advance(0);

	act(() => {
		result.current.selectRun("run-a");
	});
	await advance(0);
	expect(readRunAutoLabels).toHaveBeenCalledTimes(1);

	act(() => {
		result.current.refreshAll();
	});
	await advance(0);

	expect(readRuns).toHaveBeenCalledTimes(2);
	expect(readRunAutoLabels).toHaveBeenCalledTimes(2);
	expect(result.current.refreshing).toBe(false);
	expect(result.current.runs.map((entry) => entry.run.runId)).toEqual(["run-b", "run-a"]);
});

test("backs off polling on unchanged responses and resets to base interval on progress", async () => {
	const runA = makeRun("run-a", 1, "active");
	const processing = [makeAutoLabel("al-1", "run-a", "processing")];
	const partialDone = [
		makeAutoLabel("al-1", "run-a", "done"),
		makeAutoLabel("al-2", "run-a", "processing"),
	];
	readRuns.mockResolvedValue(runsResponse([runA]));
	readRunAutoLabels
		.mockResolvedValueOnce(autoLabelsResponse(processing)) // initial select load
		.mockResolvedValueOnce(autoLabelsResponse(processing)) // poll 1 (2s): unchanged -> next 4s
		.mockResolvedValueOnce(autoLabelsResponse(processing)) // poll 2 (4s): unchanged -> next 8s
		.mockResolvedValueOnce(autoLabelsResponse(partialDone)) // poll 3 (8s): changed -> next 2s
		.mockResolvedValueOnce(autoLabelsResponse(partialDone)); // poll 4 (2s)

	const { result } = renderHook(() => useAutoLabelRuns({ novelId: "novel-1" }));
	await advance(0);

	act(() => {
		result.current.selectRun("run-a");
	});
	await advance(0);
	expect(readRunAutoLabels).toHaveBeenCalledTimes(1);

	await advance(AUTO_LABEL_RUN_POLL_INTERVAL_MS);
	expect(readRunAutoLabels).toHaveBeenCalledTimes(2);

	// Next poll waits 4s (not 2s).
	await advance(AUTO_LABEL_RUN_POLL_INTERVAL_MS);
	expect(readRunAutoLabels).toHaveBeenCalledTimes(2);
	await advance(AUTO_LABEL_RUN_POLL_INTERVAL_MS);
	expect(readRunAutoLabels).toHaveBeenCalledTimes(3);

	// Next poll waits 8s (capped at MAX_IDLE_POLL_INTERVAL_MS) and receives progress.
	const thirdDelay = Math.min(AUTO_LABEL_RUN_POLL_INTERVAL_MS * 4, MAX_IDLE_POLL_INTERVAL_MS);
	await advance(thirdDelay - 1);
	expect(readRunAutoLabels).toHaveBeenCalledTimes(3);
	await advance(1);
	expect(readRunAutoLabels).toHaveBeenCalledTimes(4);

	// Progress resets backoff to base 2s interval.
	await advance(AUTO_LABEL_RUN_POLL_INTERVAL_MS);
	expect(readRunAutoLabels).toHaveBeenCalledTimes(5);
});
