import { Info, LoaderCircle, RefreshCw } from "lucide-react";
import type { AutoLabelRun } from "@/api/models";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import {
	AutoLabelRunControls,
	AutoLabelRunProgress,
	formatRunCreatedAt,
	MatchDot,
	runStatusVariant,
} from "./AutoLabelRunDetailDialog";
import {
	formatRunLabel,
	getChapterMatchStatus,
	type AutoLabelRunEntry,
	type ChapterMatchStatus,
} from "./autoLabelRunsState";
import type { AutoLabelRunControl, PendingRunAction } from "./useAutoLabelRuns";

function countDone(entry: AutoLabelRunEntry): string | null {
	if (entry.status !== "ready") return null;
	const done = entry.autolabels.filter(
		(al) => al.autoLabelMeta.autoLabelStatus === "done",
	).length;
	return `${done}/${entry.autolabels.length} done`;
}

function AutoLabelRunCard({
	entry,
	selected,
	currentStatus,
	pendingAction,
	canPromote,
	onSelectRun,
	onDeselectRun,
	onReloadRun,
	onInspectRun,
	onControlRun,
	onPromote,
}: {
	entry: AutoLabelRunEntry;
	selected: boolean;
	currentStatus: ChapterMatchStatus | undefined;
	pendingAction: PendingRunAction | null;
	canPromote: boolean;
	onSelectRun: (runId: string) => void;
	onDeselectRun: () => void;
	onReloadRun: (runId: string) => void;
	onInspectRun: (runId: string) => void;
	onControlRun: (runId: string, action: AutoLabelRunControl) => void;
	onPromote: () => void;
}) {
	const runLabel = formatRunLabel(entry.run);
	const doneSummary = countDone(entry);

	return (
		<article
			className={cn(
				"rounded-lg border bg-card p-3 space-y-2.5",
				selected
					? "border-primary/60 bg-accent/30 ring-1 ring-primary/20"
					: "border-border",
			)}
		>
			<div className="flex items-center gap-1.5">
				<button
					type="button"
					role="radio"
					aria-checked={selected}
					aria-label={`Select ${runLabel} for preview`}
					title={selected ? "Click to deselect preview" : "Select run for preview"}
					className={cn(
						"flex size-4 shrink-0 cursor-pointer items-center justify-center rounded-full border transition-colors",
						selected
							? "border-primary"
							: "border-muted-foreground/60 hover:border-foreground",
					)}
					onClick={() => {
						if (selected) {
							onDeselectRun();
						} else {
							onSelectRun(entry.run.runId);
						}
					}}
				>
					{selected && <span className="size-2 rounded-full bg-primary" />}
				</button>
				<MatchDot status={currentStatus} />
				<h3 className="min-w-0 flex-1 truncate text-xs font-medium text-foreground">
					{runLabel}
				</h3>
				<Badge variant={runStatusVariant(entry.run.status)}>{entry.run.status}</Badge>
				{entry.run.status === "active" && (
					<LoaderCircle
						aria-label="Running"
						className="size-3.5 shrink-0 animate-spin will-change-transform text-muted-foreground"
					/>
				)}
				<Button
					type="button"
					size="icon-xs"
					variant="ghost"
					onClick={() => onReloadRun(entry.run.runId)}
					aria-label={`Reload ${runLabel}`}
				>
					<RefreshCw />
				</Button>
				<Button
					type="button"
					size="icon-xs"
					variant="ghost"
					onClick={() => onInspectRun(entry.run.runId)}
					aria-label={`Show details for ${runLabel}`}
				>
					<Info />
				</Button>
			</div>

			<p className="text-xs text-muted-foreground">
				{entry.run.modelName}
				{doneSummary !== null && ` · ${doneSummary}`} ·{" "}
				{formatRunCreatedAt(entry.run.createdAt)}
			</p>

			<AutoLabelRunProgress entry={entry} />

			<AutoLabelRunControls
				run={entry.run}
				pendingAction={pendingAction}
				canPromote={canPromote}
				onControl={onControlRun}
				onPromote={onPromote}
			/>
		</article>
	);
}

export function AutoLabelRunsList({
	runs,
	selectedRunId,
	refreshing,
	previewLoading = false,
	pendingAction,
	actionError,
	openChapterContentIds,
	currentChapterId,
	onSelectRun,
	onDeselectRun,
	onRefreshAllRuns,
	onReloadRun,
	onInspectRun,
	onControlRun,
	canPromote,
	onPromoteRun,
}: {
	runs: readonly AutoLabelRunEntry[];
	selectedRunId: string | null;
	refreshing: boolean;
	previewLoading?: boolean;
	pendingAction: PendingRunAction | null;
	actionError: string | null;
	openChapterContentIds: ReadonlyMap<string, string | null>;
	currentChapterId: string | null;
	onSelectRun: (runId: string) => void;
	onDeselectRun: () => void;
	onRefreshAllRuns: () => void;
	onReloadRun: (runId: string) => void;
	onInspectRun: (runId: string) => void;
	onControlRun: (runId: string, action: AutoLabelRunControl) => void;
	canPromote: boolean;
	onPromoteRun: (run: AutoLabelRun) => void;
}) {
	return (
		<section className="flex flex-col gap-2">
			<div className="flex items-center justify-between gap-2">
				<div className="flex items-center gap-2">
					<span className="text-xs font-medium text-muted-foreground">Runs</span>
					{previewLoading && (
						<span role="status" className="text-xs text-muted-foreground">
							Loading preview...
						</span>
					)}
				</div>
				<Button
					type="button"
					size="xs"
					variant="outline"
					onClick={onRefreshAllRuns}
					disabled={refreshing}
				>
					<RefreshCw data-icon="inline-start" />
					{refreshing ? "Reloading" : "Reload All"}
				</Button>
			</div>

			{actionError !== null && (
				<Alert variant="destructive">
					<AlertDescription>{actionError}</AlertDescription>
				</Alert>
			)}

			{runs.length === 0 ? (
				<div className="rounded-lg border border-dashed p-6 text-center text-xs text-muted-foreground">
					No autolabel runs yet.
				</div>
			) : (
				<div
					role="radiogroup"
					aria-label="Selected autolabel run"
					className="flex flex-col gap-2"
				>
					{runs.map((entry) => {
						const selected = selectedRunId === entry.run.runId;
						const currentAutoLabel =
							currentChapterId !== null && entry.status === "ready"
								? entry.autolabels.find((al) => al.chapterId === currentChapterId)
								: undefined;
						const currentStatus = currentAutoLabel
							? getChapterMatchStatus(
									currentAutoLabel.chapterId,
									currentAutoLabel.autoLabelMeta.chapterContentId,
									openChapterContentIds,
								)
							: undefined;
						return (
							<AutoLabelRunCard
								key={entry.run.runId}
								entry={entry}
								selected={selected}
								currentStatus={currentStatus}
								pendingAction={pendingAction}
								canPromote={canPromote}
								onSelectRun={onSelectRun}
								onDeselectRun={onDeselectRun}
								onReloadRun={onReloadRun}
								onInspectRun={onInspectRun}
								onControlRun={onControlRun}
								onPromote={() => onPromoteRun(entry.run)}
							/>
						);
					})}
				</div>
			)}
		</section>
	);
}
