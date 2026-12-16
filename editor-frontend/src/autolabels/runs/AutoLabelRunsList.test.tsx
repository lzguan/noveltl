import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import type { AutoLabelRunStatus } from "@/api/models";
import type { AutoLabelRunEntry } from "./autoLabelRunsState";
import { AutoLabelRunsList } from "./AutoLabelRunsList";
import type { AutoLabelRunControl } from "./useAutoLabelRuns";

const RUN_A_ID = "11111111-0000-0000-0000-000000000001";
const RUN_B_ID = "22222222-0000-0000-0000-000000000002";

function makeEntry(
	runId: string,
	createdAt: string,
	status: AutoLabelRunStatus = "active",
): AutoLabelRunEntry {
	return {
		run: {
			createdAt,
			modelName: "do_nothing",
			modelParams: {},
			novelId: "00000000-0000-0000-0000-000000000003",
			runId,
			status,
			triggeredBy: "00000000-0000-0000-0000-000000000004",
		},
		status: "idle",
	};
}

const RUNS: readonly AutoLabelRunEntry[] = [
	makeEntry(RUN_A_ID, "2026-01-02T00:00:00Z", "active"),
	makeEntry(RUN_B_ID, "2026-01-01T00:00:00Z", "paused"),
];

function Harness({
	runs = RUNS,
	onSelectRun,
	onDeselectRun,
	onReloadRun,
	onInspectRun = () => undefined,
	onControlRun = () => undefined,
	onPromoteRun = () => undefined,
}: {
	runs?: readonly AutoLabelRunEntry[];
	onSelectRun: (runId: string) => void;
	onDeselectRun: () => void;
	onReloadRun: (runId: string) => void;
	onInspectRun?: (runId: string) => void;
	onControlRun?: (runId: string, action: AutoLabelRunControl) => void;
	onPromoteRun?: Parameters<typeof AutoLabelRunsList>[0]["onPromoteRun"];
}) {
	const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
	return (
		<AutoLabelRunsList
			runs={runs}
			selectedRunId={selectedRunId}
			refreshing={false}
			pendingAction={null}
			actionError={null}
			openChapterContentIds={new Map()}
			currentChapterId={null}
			onSelectRun={(runId) => {
				setSelectedRunId(runId);
				onSelectRun(runId);
			}}
			onDeselectRun={() => {
				setSelectedRunId(null);
				onDeselectRun();
			}}
			onRefreshAllRuns={() => undefined}
			onCreateRun={() => undefined}
			onReloadRun={onReloadRun}
			onInspectRun={onInspectRun}
			onControlRun={onControlRun}
			canPromote
			onPromoteRun={onPromoteRun}
		/>
	);
}

describe("AutoLabelRunsList", () => {
	it("selects and deselects preview via radio buttons independently of details and reload", () => {
		const onSelectRun = vi.fn();
		const onDeselectRun = vi.fn();
		const onReloadRun = vi.fn();
		const onInspectRun = vi.fn();
		render(
			<Harness
				onSelectRun={onSelectRun}
				onDeselectRun={onDeselectRun}
				onReloadRun={onReloadRun}
				onInspectRun={onInspectRun}
			/>,
		);

		const runARadio = screen.getByRole("radio", { name: "Select Run 11111111 for preview" });
		const runBRadio = screen.getByRole("radio", { name: "Select Run 22222222 for preview" });
		expect(runARadio).toHaveAttribute("aria-checked", "false");

		fireEvent.click(runARadio);
		expect(onSelectRun).toHaveBeenCalledWith(RUN_A_ID);
		expect(runARadio).toHaveAttribute("aria-checked", "true");
		expect(runBRadio).toHaveAttribute("aria-checked", "false");

		fireEvent.click(screen.getByRole("button", { name: "Show details for Run 22222222" }));
		expect(onInspectRun).toHaveBeenCalledWith(RUN_B_ID);
		expect(runARadio).toHaveAttribute("aria-checked", "true");

		// Clicking the already selected radio deselects it.
		fireEvent.click(runARadio);
		expect(onDeselectRun).toHaveBeenCalledOnce();
		expect(runARadio).toHaveAttribute("aria-checked", "false");

		fireEvent.click(screen.getByRole("button", { name: "Reload Run 11111111" }));
		expect(onReloadRun).toHaveBeenCalledWith(RUN_A_ID);
	});

	it("enables Pause, Resume, Cancel, and Promote buttons according to run status", () => {
		const onControlRun = vi.fn();
		const onPromoteRun = vi.fn();
		render(
			<Harness
				onSelectRun={vi.fn()}
				onDeselectRun={vi.fn()}
				onReloadRun={vi.fn()}
				onControlRun={onControlRun}
				onPromoteRun={onPromoteRun}
			/>,
		);

		const [activeCard, pausedCard] = screen.getAllByRole("article");

		// Active run: Pause + Cancel enabled, Resume disabled.
		expect(within(activeCard).getByRole("button", { name: "Pause" })).toBeEnabled();
		expect(within(activeCard).getByRole("button", { name: "Resume" })).toBeDisabled();
		expect(within(activeCard).getByRole("button", { name: "Cancel" })).toBeEnabled();
		fireEvent.click(within(activeCard).getByRole("button", { name: "Pause" }));
		expect(onControlRun).toHaveBeenCalledWith(RUN_A_ID, "pause");

		// Paused run: Resume + Cancel enabled, Pause disabled.
		expect(within(pausedCard).getByRole("button", { name: "Pause" })).toBeDisabled();
		expect(within(pausedCard).getByRole("button", { name: "Resume" })).toBeEnabled();
		expect(within(pausedCard).getByRole("button", { name: "Cancel" })).toBeEnabled();
		fireEvent.click(within(pausedCard).getByRole("button", { name: "Resume" }));
		expect(onControlRun).toHaveBeenCalledWith(RUN_B_ID, "resume");

		fireEvent.click(within(pausedCard).getByRole("button", { name: "Promote" }));
		expect(onPromoteRun).toHaveBeenCalledWith(expect.objectContaining({ runId: RUN_B_ID }));
	});
});
