import { useMemo, useState } from "react";
import type { AutoLabelRun } from "@/api/models";
import { PromotionJobsList } from "@/autolabels/promotions/PromotionJobsList";
import { MAX_TRACKED_PROMOTIONS } from "@/autolabels/promotions/promotionJobsState";
import {
	type QueuePromotionResult,
	usePromotionJobs,
} from "@/autolabels/promotions/usePromotionJobs";
import { AutoLabelRunDetailDialog } from "@/autolabels/runs/AutoLabelRunDetailDialog";
import { AutoLabelRunsList } from "@/autolabels/runs/AutoLabelRunsList";
import {
	formatRunLabel,
	type ChapterFilter,
	type SelectedAutoLabelRun,
} from "@/autolabels/runs/autoLabelRunsState";
import { CreateAutoLabelPanel } from "@/autolabels/runs/CreateAutoLabelPanel";
import { useAutoLabelModels } from "@/autolabels/runs/useAutoLabelModels";
import {
	type AutoLabelRunControl,
	type CreateAutoLabelRunResult,
	useAutoLabelRuns,
} from "@/autolabels/runs/useAutoLabelRuns";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { LGProvId } from "../../controller/types/idTypes";
import type { LabelGroupView } from "../../hooks/useTrackedLabelGroups";
import { PromoteAutoLabelDialog } from "./PromoteAutoLabelDialog";

const QUEUE_ERRORS: Record<Exclude<QueuePromotionResult, { ok: true }>["reason"], string> = {
	tooMany: `At most ${MAX_TRACKED_PROMOTIONS} promotions can run at once.`,
	alreadyActive: "This run is already being promoted into that label group.",
	notFound: "The run or label group no longer exists, or you cannot edit it.",
	failed: "Could not start the promotion.",
};

const CREATE_ERRORS: Record<Exclude<CreateAutoLabelRunResult, { ok: true }>["reason"], string> = {
	badRequest: "Invalid autolabel parameters or chapter range.",
	notFound: "This novel was not found, or you cannot run autolabels on it.",
	unavailable: "The NER service is currently unavailable.",
	failed: "Could not start the autolabel run.",
};

type AutoLabelView = "runs" | "create";

function isAutoLabelView(value: string): value is AutoLabelView {
	return value === "runs" || value === "create";
}

export function AutoLabelPanel({
	novelId,
	labelGroupServerId,
	onLabelGroupPromoted,
	chapterNumByServerId,
	currentChapterId,
	openChapterContentIds,
	labelGroups,
	activeId,
	setActive,
	previewLoading,
	onSelectedRunChange,
}: {
	novelId: string;
	labelGroupServerId: (labelGroupId: LGProvId) => string | null;
	onLabelGroupPromoted: (labelGroupServId: string) => void;
	chapterNumByServerId: ReadonlyMap<string, number>;
	currentChapterId: string | null;
	openChapterContentIds: ReadonlyMap<string, string | null>;
	labelGroups: [LGProvId, LabelGroupView][];
	activeId: LGProvId | null;
	setActive: (id: LGProvId | null) => void;
	previewLoading: boolean;
	onSelectedRunChange: (selection: SelectedAutoLabelRun) => void;
}) {
	const [view, setView] = useState<AutoLabelView>("runs");
	const [promotingRun, setPromotingRun] = useState<AutoLabelRun | null>(null);
	const [detailRunId, setDetailRunId] = useState<string | null>(null);
	const [runActionError, setRunActionError] = useState<string | null>(null);
	const models = useAutoLabelModels();
	const runs = useAutoLabelRuns({
		novelId,
		onSelectedRunChange,
	});
	const promotions = usePromotionJobs({
		novelId,
		onJobFinished: (job) => onLabelGroupPromoted(job.labelGroupId),
	});
	const runNames = useMemo(
		() =>
			new Map(
				runs.runs.map((entry) => [entry.run.runId, formatRunLabel(entry.run)] as const),
			),
		[runs.runs],
	);
	const detailEntry =
		detailRunId === null
			? null
			: (runs.runs.find((entry) => entry.run.runId === detailRunId) ?? null);
	// Not memoized: a group's server ID can appear after it syncs without labelGroups changing.
	const labelGroupNames = new Map(
		labelGroups.flatMap(([id, group]) => {
			const servId = labelGroupServerId(id);
			return servId === null ? [] : [[servId, group.labelGroup.labelGroupName] as const];
		}),
	);

	const promote = async (
		run: AutoLabelRun,
		labelGroupId: LGProvId,
		filter: ChapterFilter,
		skipExistingLabels: boolean,
	): Promise<string | null> => {
		const labelGroupServId = labelGroupServerId(labelGroupId);
		if (labelGroupServId === null) {
			return "This label group has not finished saving yet.";
		}
		const result = await promotions.queue(labelGroupServId, {
			runId: run.runId,
			start: filter.start ?? null,
			end: filter.end ?? null,
			skipExistingLabels,
		});
		return result.ok ? null : QUEUE_ERRORS[result.reason];
	};

	const inspectRun = (runId: string) => {
		setDetailRunId(runId);
		const entry = runs.runs.find((candidate) => candidate.run.runId === runId);
		if (entry && (entry.status === "idle" || entry.status === "error")) {
			runs.reloadRun(runId);
		}
	};

	const controlRun = (runId: string, action: AutoLabelRunControl) => {
		setRunActionError(null);
		void runs.controlRun(runId, action).then((result) => {
			if (!result.ok) {
				setRunActionError(result.message);
			}
		});
	};

	return (
		<Tabs
			value={view}
			onValueChange={(value) => {
				if (!isAutoLabelView(value)) return;
				setView(value);
				if (value === "create" && models.state.status === "idle") {
					void models.load();
				}
			}}
			className="h-full min-h-0 gap-0"
		>
			<TabsList
				variant="line"
				className="w-full shrink-0 justify-start border-b px-2 group-data-horizontal/tabs:h-auto"
			>
				<TabsTrigger value="runs" className="flex-none">
					Runs
				</TabsTrigger>
				<TabsTrigger value="create" className="flex-none">
					Create
				</TabsTrigger>
			</TabsList>
			<TabsContent
				value="runs"
				forceMount
				hidden={view !== "runs"}
				className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-3"
			>
				<AutoLabelRunsList
					runs={runs.runs}
					selectedRunId={runs.selectedRunId}
					refreshing={runs.refreshing}
					previewLoading={previewLoading}
					pendingAction={runs.pendingAction}
					actionError={runActionError}
					openChapterContentIds={openChapterContentIds}
					currentChapterId={currentChapterId}
					onSelectRun={runs.selectRun}
					onDeselectRun={runs.deselectRun}
					onRefreshAllRuns={runs.refreshAll}
					onReloadRun={runs.reloadRun}
					onInspectRun={inspectRun}
					onControlRun={controlRun}
					canPromote={labelGroups.length > 0}
					onPromoteRun={setPromotingRun}
				/>
				<PromotionJobsList
					jobs={promotions.jobs}
					runNames={runNames}
					labelGroupNames={labelGroupNames}
				/>
				{detailEntry !== null && (
					<AutoLabelRunDetailDialog
						key={detailEntry.run.runId}
						entry={detailEntry}
						openChapterContentIds={openChapterContentIds}
						chapterNumById={chapterNumByServerId}
						pendingAction={runs.pendingAction}
						actionError={runActionError}
						canPromote={labelGroups.length > 0}
						onReloadRun={runs.reloadRun}
						onControlRun={controlRun}
						onPromote={() => {
							setDetailRunId(null);
							setPromotingRun(detailEntry.run);
						}}
						onClose={() => setDetailRunId(null)}
					/>
				)}
				{promotingRun !== null && (
					<PromoteAutoLabelDialog
						run={promotingRun}
						labelGroups={labelGroups}
						defaultLabelGroupId={activeId}
						submitting={promotions.submitting}
						onPromote={async (labelGroupId, filter, skipExistingLabels) => {
							const error = await promote(
								promotingRun,
								labelGroupId,
								filter,
								skipExistingLabels,
							);
							if (error !== null) return error;
							// The chosen group becomes active so its promoted labels are shown.
							setActive(labelGroupId);
							setPromotingRun(null);
							return null;
						}}
						onClose={() => setPromotingRun(null)}
					/>
				)}
			</TabsContent>
			{/* Kept mounted so the form keeps its values when switching tabs. */}
			<TabsContent
				value="create"
				forceMount
				hidden={view !== "create"}
				className="min-h-0 flex-1 overflow-y-auto p-3"
			>
				<CreateAutoLabelPanel
					modelsState={models.state}
					onReloadModels={() => void models.load()}
					submitting={runs.creating}
					onCreateRun={async (modelName, params, filter) => {
						const result = await runs.createRun(modelName, params, filter);
						if (!result.ok) return CREATE_ERRORS[result.reason];
						setView("runs");
						return null;
					}}
				/>
			</TabsContent>
		</Tabs>
	);
}
