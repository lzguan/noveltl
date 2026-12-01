import { useMemo, useState } from "react";
import { LoaderCircle, RefreshCw } from "lucide-react";
import type { AutoLabelProgress, AutoLabelRun, AutoLabelRunStatus } from "@/api/models";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
	Dialog,
	DialogContent,
	DialogDescription,
	DialogHeader,
	DialogTitle,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import { PageNavigation } from "@/memory/components/PageNavigation";
import {
	formatRunLabel,
	getChapterMatchStatus,
	type AutoLabelRunEntry,
	type ChapterMatchStatus,
} from "./autoLabelRunsState";
import type { AutoLabelRunControl, PendingRunAction } from "./useAutoLabelRuns";

export function runStatusVariant(status: AutoLabelRunStatus) {
	if (status === "failed") return "destructive";
	if (status === "complete") return "secondary";
	if (status === "active") return "default";
	return "outline";
}

function itemStatusVariant(status: AutoLabelProgress) {
	if (status === "failed") return "destructive";
	if (status === "done") return "secondary";
	return "outline";
}

export function formatRunCreatedAt(value: string): string {
	const date = new Date(value);
	if (Number.isNaN(date.getTime())) return value;
	return date.toLocaleString(undefined, {
		month: "short",
		day: "numeric",
		hour: "numeric",
		minute: "2-digit",
	});
}

export function MatchDot({ status }: { status: ChapterMatchStatus | undefined }) {
	if (!status) return <span className="size-2 shrink-0" aria-hidden="true" />;
	return (
		<span
			className={cn(
				"size-2 shrink-0 rounded-full",
				status === "match" ? "bg-primary" : "border border-muted-foreground",
			)}
			title={status === "match" ? "Current chapter matches" : "Current chapter is outdated"}
		/>
	);
}

export function AutoLabelRunProgress({ entry }: { entry: AutoLabelRunEntry }) {
	if (entry.status !== "ready" || entry.autolabels.length === 0) return null;
	const total = entry.autolabels.length;
	const done = entry.autolabels.filter(
		(al) => al.autoLabelMeta.autoLabelStatus === "done",
	).length;
	const failed = entry.autolabels.filter(
		(al) => al.autoLabelMeta.autoLabelStatus === "failed",
	).length;
	const finished = done + failed;
	const percent = Math.round((finished / total) * 100);
	return (
		<div className="flex items-center gap-2">
			<progress
				aria-label="Completed chapters"
				className="h-1.5 w-full accent-primary"
				value={finished}
				max={total}
			/>
			<span className="text-xs tabular-nums text-muted-foreground">{percent}%</span>
		</div>
	);
}

export function AutoLabelRunControls({
	run,
	pendingAction,
	canPromote,
	onControl,
	onPromote,
}: {
	run: AutoLabelRun;
	pendingAction: PendingRunAction | null;
	canPromote: boolean;
	onControl: (runId: string, action: AutoLabelRunControl) => void;
	onPromote: () => void;
}) {
	const busy = pendingAction !== null;
	const isPending = (action: AutoLabelRunControl) =>
		pendingAction?.runId === run.runId && pendingAction.action === action;
	const canPause = run.status === "active";
	const canResume = run.status === "paused";
	const canCancel = run.status === "active" || run.status === "paused";

	return (
		<div className="flex flex-wrap items-center gap-1">
			<Button
				type="button"
				size="xs"
				variant="outline"
				disabled={busy || !canPause}
				onClick={() => onControl(run.runId, "pause")}
			>
				{isPending("pause") && (
					<LoaderCircle data-icon="inline-start" className="animate-spin" />
				)}
				Pause
			</Button>
			<Button
				type="button"
				size="xs"
				variant="outline"
				disabled={busy || !canResume}
				onClick={() => onControl(run.runId, "resume")}
			>
				{isPending("resume") && (
					<LoaderCircle data-icon="inline-start" className="animate-spin" />
				)}
				Resume
			</Button>
			<Button
				type="button"
				size="xs"
				variant="outline"
				disabled={busy || !canCancel}
				onClick={() => onControl(run.runId, "cancel")}
			>
				{isPending("cancel") && (
					<LoaderCircle data-icon="inline-start" className="animate-spin" />
				)}
				Cancel
			</Button>
			<Button
				type="button"
				size="xs"
				variant="secondary"
				disabled={!canPromote}
				onClick={onPromote}
			>
				Promote
			</Button>
		</div>
	);
}

const DETAIL_PAGE_SIZE = 50;

export function AutoLabelRunDetailDialog({
	entry,
	openChapterContentIds,
	chapterNumById,
	pendingAction,
	actionError,
	canPromote,
	onReloadRun,
	onControlRun,
	onPromote,
	onClose,
}: {
	entry: AutoLabelRunEntry;
	openChapterContentIds: ReadonlyMap<string, string | null>;
	chapterNumById: ReadonlyMap<string, number>;
	pendingAction: PendingRunAction | null;
	actionError: string | null;
	canPromote: boolean;
	onReloadRun: (runId: string) => void;
	onControlRun: (runId: string, action: AutoLabelRunControl) => void;
	onPromote: () => void;
	onClose: () => void;
}) {
	const [page, setPage] = useState(0);

	const runLabel = formatRunLabel(entry.run);
	const paramEntries = Object.entries(entry.run.modelParams);
	const autolabels = entry.status === "ready" ? entry.autolabels : null;

	const { sortedRows, counts } = useMemo(() => {
		if (autolabels === null) return { sortedRows: [], counts: null };
		let done = 0;
		let processing = 0;
		let pending = 0;
		let failed = 0;
		for (const al of autolabels) {
			const status = al.autoLabelMeta.autoLabelStatus;
			if (status === "done") done += 1;
			else if (status === "processing") processing += 1;
			else if (status === "pending") pending += 1;
			else failed += 1;
		}
		const sorted = [...autolabels].sort((a, b) => {
			const aNum = chapterNumById.get(a.chapterId) ?? Number.MAX_SAFE_INTEGER;
			const bNum = chapterNumById.get(b.chapterId) ?? Number.MAX_SAFE_INTEGER;
			return aNum - bNum;
		});
		return { sortedRows: sorted, counts: { done, processing, pending, failed } };
	}, [autolabels, chapterNumById]);

	const totalRows = sortedRows.length;
	const maxPage = Math.max(0, Math.ceil(totalRows / DETAIL_PAGE_SIZE) - 1);
	const currentPage = Math.min(page, maxPage);
	const pageStart = currentPage * DETAIL_PAGE_SIZE;
	const visibleRows = sortedRows.slice(pageStart, pageStart + DETAIL_PAGE_SIZE);

	return (
		<Dialog
			open
			onOpenChange={(open) => {
				if (!open) onClose();
			}}
		>
			<DialogContent className="flex max-h-[85vh] flex-col sm:max-w-lg">
				<DialogHeader>
					<div className="flex items-center gap-2 pr-6">
						<DialogTitle>{runLabel}</DialogTitle>
						<Badge variant={runStatusVariant(entry.run.status)}>
							{entry.run.status}
						</Badge>
						{entry.run.status === "active" && (
							<LoaderCircle
								aria-label="Running"
								className="size-3.5 animate-spin text-muted-foreground"
							/>
						)}
					</div>
					<DialogDescription>
						{entry.run.modelName} · {formatRunCreatedAt(entry.run.createdAt)}
					</DialogDescription>
				</DialogHeader>

				<div className="flex flex-wrap items-center justify-between gap-2">
					<AutoLabelRunControls
						run={entry.run}
						pendingAction={pendingAction}
						canPromote={canPromote}
						onControl={onControlRun}
						onPromote={onPromote}
					/>
					<Button
						type="button"
						size="xs"
						variant="outline"
						onClick={() => onReloadRun(entry.run.runId)}
					>
						<RefreshCw data-icon="inline-start" />
						Reload details
					</Button>
				</div>

				{actionError !== null && (
					<Alert variant="destructive">
						<AlertDescription>{actionError}</AlertDescription>
					</Alert>
				)}

				{paramEntries.length > 0 && (
					<div className="flex flex-wrap gap-1">
						{paramEntries.map(([key, value]) => (
							<Badge key={key} variant="outline" className="max-w-full font-normal">
								<span className="truncate">
									{key}:{" "}
									{typeof value === "object" && value !== null
										? JSON.stringify(value)
										: String(value)}
								</span>
							</Badge>
						))}
					</div>
				)}

				{counts !== null && (
					<div className="space-y-1.5">
						<AutoLabelRunProgress entry={entry} />
						<p className="text-xs text-muted-foreground">
							{counts.done} done · {counts.processing} processing · {counts.pending}{" "}
							pending · {counts.failed} failed
						</p>
					</div>
				)}

				<div className="min-h-0 flex-1 overflow-y-auto rounded-md border bg-muted/20">
					{entry.status === "loading" ? (
						<div className="px-3 py-4 text-xs text-muted-foreground">
							Loading chapter statuses...
						</div>
					) : entry.status === "error" ? (
						<div className="flex items-center justify-between gap-2 px-3 py-4 text-xs text-destructive">
							<span>Failed to load chapter statuses.</span>
							<Button
								type="button"
								size="xs"
								variant="outline"
								onClick={() => onReloadRun(entry.run.runId)}
							>
								Retry
							</Button>
						</div>
					) : entry.status !== "ready" ? (
						<div className="px-3 py-4 text-xs text-muted-foreground">
							Reload this run to load chapter statuses.
						</div>
					) : sortedRows.length === 0 ? (
						<div className="px-3 py-4 text-xs text-muted-foreground">
							This run has no chapters.
						</div>
					) : (
						<>
							<div className="divide-y">
								{visibleRows.map((al) => (
									<div
										key={al.autoLabelMeta.autoLabelId}
										className="flex items-center gap-2 px-3 py-2 text-xs"
									>
										<MatchDot
											status={getChapterMatchStatus(
												al.chapterId,
												al.autoLabelMeta.chapterContentId,
												openChapterContentIds,
											)}
										/>
										<span className="min-w-12 shrink-0 text-muted-foreground">
											Ch. {chapterNumById.get(al.chapterId) ?? "?"}
										</span>
										<Badge
											variant={itemStatusVariant(
												al.autoLabelMeta.autoLabelStatus,
											)}
										>
											{al.autoLabelMeta.autoLabelStatus}
										</Badge>
										{al.autoLabelMeta.autoLabelMessage && (
											<span className="min-w-0 flex-1 truncate text-muted-foreground">
												{al.autoLabelMeta.autoLabelMessage}
											</span>
										)}
									</div>
								))}
							</div>
							{totalRows > DETAIL_PAGE_SIZE && (
								<PageNavigation
									start={pageStart + 1}
									end={Math.min(pageStart + DETAIL_PAGE_SIZE, totalRows)}
									total={totalRows}
									hasPrevious={currentPage > 0}
									hasNext={currentPage < maxPage}
									onPrevious={() => setPage((p) => Math.max(0, p - 1))}
									onNext={() => setPage((p) => Math.min(maxPage, p + 1))}
								/>
							)}
						</>
					)}
				</div>
			</DialogContent>
		</Dialog>
	);
}
