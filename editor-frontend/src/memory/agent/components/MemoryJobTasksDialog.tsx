import {
	abortMemoryJobMemoryAgentJobsMemoryJobIdAbortPost,
	removeMemoryTaskMemoryAgentJobsMemoryJobIdTasksChapterIdDelete,
	retryFailedMemoryTasksMemoryAgentJobsMemoryJobIdRetryFailedPost,
	retryMemoryTaskMemoryAgentJobsMemoryJobIdTasksChapterIdRetryPost,
	startMemoryJobMemoryAgentJobsMemoryJobIdStartPost,
	startMemoryTaskMemoryAgentJobsMemoryJobIdTasksChapterIdStartPost,
} from "@/api/endpoints/default/default";
import { JobStatus, type MemoryChapterTask, type MemoryJobSummary } from "@/api/models";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from "@/components/ui/dialog";
import {
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { useLoadEffect } from "@/lib/hooks/useLoadEffect";
import { usePollEffect } from "@/lib/hooks/usePollEffect";
import { useMemoryTasks } from "@/memory/agent/hooks/useMemoryTasks";
import { MEMORY_STAGE_LABELS, MEMORY_STAGE_TASK_NOUNS } from "@/memory/agent/stages";
import { PageNavigation } from "@/memory/components/PageNavigation";
import { LoaderCircleIcon, PlayIcon, RefreshCwIcon, RotateCcwIcon, SquareIcon } from "lucide-react";
import { useState } from "react";
import { MemoryTaskRow } from "./MemoryTaskRow";

const TASK_POLL_INTERVAL_MS = 2_500;

type PendingDialogAction =
	| { kind: "start-job" | "retry-failed" | "abort-job" }
	| { kind: "start-task" | "retry-task" | "delete-task"; chapterId: string; stageNum: number };

const ALL_STATUSES = "all";

const STATUS_FILTER_OPTIONS = [
	{ value: ALL_STATUSES, status: null, label: "All statuses" },
	{ value: JobStatus.failed, status: JobStatus.failed, label: "Failed" },
	{ value: JobStatus.pending, status: JobStatus.pending, label: "Pending" },
	{ value: JobStatus.processing, status: JobStatus.processing, label: "Processing" },
	{ value: JobStatus.completed, status: JobStatus.completed, label: "Completed" },
] as const;

function parseStatusFilter(value: string): JobStatus | null {
	const match = STATUS_FILTER_OPTIONS.find((option) => option.value === value);
	return match?.status ?? null;
}

export function MemoryJobTasksDialog({
	summary,
	claimed,
	watchingDispatch,
	refreshingSummary,
	onClose,
	onReloadSummary,
	onWatchDispatch,
}: {
	summary: MemoryJobSummary;
	claimed: boolean;
	watchingDispatch: boolean;
	refreshingSummary: boolean;
	onClose: () => void;
	onReloadSummary: () => Promise<boolean>;
	onWatchDispatch: () => void;
}) {
	const tasks = useMemoryTasks(summary.job.memoryJobId);
	const [pendingAction, setPendingAction] = useState<PendingDialogAction | null>(null);
	const [deleteTarget, setDeleteTarget] = useState<MemoryChapterTask | null>(null);
	const [actionError, setActionError] = useState<string | null>(null);

	useLoadEffect(tasks.loadTasks);

	usePollEffect(tasks.reloadTasks, {
		enabled:
			(claimed || watchingDispatch) && !tasks.refreshing && tasks.tasks.status === "ready",
		intervalMs: TASK_POLL_INTERVAL_MS,
	});

	const stages = summary.job.jobParams.stages;
	const toolsets = stages.flatMap((stage) =>
		stage.stageName === "record_memories" ? Object.keys(stage.toolsets) : [],
	);
	const counts = summary.taskCounts;
	const total = counts.pending + counts.processing + counts.completed + counts.failed;
	const progress = total === 0 ? 0 : Math.round((counts.completed / total) * 100);
	const controlsDisabled = pendingAction !== null || refreshingSummary || tasks.refreshing;
	const canStartJob = !claimed && (counts.pending > 0 || counts.processing > 0);
	const canRetryFailed = !claimed && counts.failed > 0;
	const statusLabel = claimed
		? "Running"
		: counts.processing > 0
			? "Interrupted"
			: counts.failed > 0
				? "Failed"
				: counts.pending > 0
					? "Ready"
					: "Complete";

	const createdAt = new Date(summary.job.createdAt).toLocaleString(undefined, {
		dateStyle: "medium",
		timeStyle: "short",
	});

	async function refreshAll() {
		await Promise.all([onReloadSummary(), tasks.reloadTasks()]);
	}

	async function startJob() {
		setPendingAction({ kind: "start-job" });
		setActionError(null);
		try {
			const response = await startMemoryJobMemoryAgentJobsMemoryJobIdStartPost(
				summary.job.memoryJobId,
			);
			if (response.status !== 202) {
				setActionError(apiErrorMessage(response.data, "Could not start the job."));
				return;
			}
			onWatchDispatch();
			await refreshAll();
		} catch (error) {
			setActionError(requestErrorMessage(error));
		} finally {
			setPendingAction(null);
		}
	}

	async function retryFailed() {
		setPendingAction({ kind: "retry-failed" });
		setActionError(null);
		try {
			const response = await retryFailedMemoryTasksMemoryAgentJobsMemoryJobIdRetryFailedPost(
				summary.job.memoryJobId,
			);
			if (response.status !== 202) {
				setActionError(apiErrorMessage(response.data, "Could not retry failed tasks."));
				return;
			}
			onWatchDispatch();
			await refreshAll();
		} catch (error) {
			setActionError(requestErrorMessage(error));
		} finally {
			setPendingAction(null);
		}
	}

	async function abortJob() {
		setPendingAction({ kind: "abort-job" });
		setActionError(null);
		try {
			const response = await abortMemoryJobMemoryAgentJobsMemoryJobIdAbortPost(
				summary.job.memoryJobId,
			);
			if (response.status !== 200) {
				setActionError(apiErrorMessage(response.data, "Could not abort the job."));
				return;
			}
			await refreshAll();
		} catch (error) {
			setActionError(requestErrorMessage(error));
		} finally {
			setPendingAction(null);
		}
	}

	async function startTask(task: MemoryChapterTask) {
		setPendingAction({
			kind: "start-task",
			chapterId: task.chapterId,
			stageNum: task.stageNum,
		});
		setActionError(null);
		try {
			const response = await startMemoryTaskMemoryAgentJobsMemoryJobIdTasksChapterIdStartPost(
				summary.job.memoryJobId,
				task.chapterId,
				{ stageNum: task.stageNum },
			);
			if (response.status !== 202) {
				setActionError(apiErrorMessage(response.data, "Could not start the task."));
				return;
			}
			onWatchDispatch();
			await refreshAll();
		} catch (error) {
			setActionError(requestErrorMessage(error));
		} finally {
			setPendingAction(null);
		}
	}

	async function retryTask(task: MemoryChapterTask) {
		setPendingAction({
			kind: "retry-task",
			chapterId: task.chapterId,
			stageNum: task.stageNum,
		});
		setActionError(null);
		try {
			const response = await retryMemoryTaskMemoryAgentJobsMemoryJobIdTasksChapterIdRetryPost(
				summary.job.memoryJobId,
				task.chapterId,
				{ stageNum: task.stageNum },
			);
			if (response.status !== 202) {
				setActionError(apiErrorMessage(response.data, "Could not retry the task."));
				return;
			}
			onWatchDispatch();
			await refreshAll();
		} catch (error) {
			setActionError(requestErrorMessage(error));
		} finally {
			setPendingAction(null);
		}
	}

	async function deleteTask(task: MemoryChapterTask) {
		setPendingAction({
			kind: "delete-task",
			chapterId: task.chapterId,
			stageNum: task.stageNum,
		});
		setActionError(null);
		try {
			const response = await removeMemoryTaskMemoryAgentJobsMemoryJobIdTasksChapterIdDelete(
				summary.job.memoryJobId,
				task.chapterId,
				{ stageNum: task.stageNum },
			);
			if (response.status !== 204) {
				setActionError(apiErrorMessage(response.data, "Could not delete the task."));
				return;
			}
			await Promise.all([tasks.reloadTasksAfterDelete(), onReloadSummary()]);
			setDeleteTarget(null);
		} catch (error) {
			setActionError(requestErrorMessage(error));
		} finally {
			setPendingAction(null);
		}
	}

	function pendingTaskAction(task: MemoryChapterTask) {
		if (pendingAction === null || !("chapterId" in pendingAction)) return null;
		if (pendingAction.chapterId !== task.chapterId || pendingAction.stageNum !== task.stageNum)
			return null;
		if (pendingAction.kind === "start-task") return "start" as const;
		if (pendingAction.kind === "retry-task") return "retry" as const;
		return "delete" as const;
	}

	function filterCount(status: JobStatus | null): number {
		if (status === null) return total;
		if (status === JobStatus.failed) return counts.failed;
		if (status === JobStatus.pending) return counts.pending;
		if (status === JobStatus.processing) return counts.processing;
		return counts.completed;
	}

	const emptyMessage =
		tasks.statusFilter === null
			? "This job has no chapter tasks."
			: `No ${tasks.statusFilter} chapter tasks.`;

	const stageSummary = [
		...stages.map((stage) => `${MEMORY_STAGE_LABELS[stage.stageName]} (${stage.modelName})`),
		...(toolsets.length > 0 ? [`Toolsets: ${toolsets.join(", ")}`] : []),
	].join(" · ");

	return (
		<>
			<Dialog
				open
				onOpenChange={(open) => {
					if (!open && deleteTarget === null) onClose();
				}}
			>
				<DialogContent className="flex h-[85vh] max-h-[85vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-2xl">
					<div className="shrink-0 space-y-2.5 border-b px-5 pt-5 pb-3 pr-12">
						<DialogHeader className="gap-1">
							<div className="flex flex-wrap items-center gap-2">
								<DialogTitle>Memory agent · {createdAt}</DialogTitle>
								<Badge variant={claimed ? "default" : "outline"}>
									{statusLabel}
								</Badge>
							</div>
							<DialogDescription>
								{counts.completed} complete · {counts.pending} pending ·{" "}
								{counts.processing} processing · {counts.failed} failed
							</DialogDescription>
						</DialogHeader>

						<div
							role="progressbar"
							aria-label="Job progress"
							aria-valuemin={0}
							aria-valuemax={total}
							aria-valuenow={counts.completed}
							className="h-1.5 overflow-hidden rounded-full bg-muted"
						>
							<div
								className="h-full bg-primary transition-[width]"
								style={{ width: `${progress}%` }}
							/>
						</div>

						<p className="truncate text-xs text-muted-foreground" title={stageSummary}>
							{stageSummary}
						</p>

						{actionError !== null && (
							<Alert variant="destructive" className="w-auto">
								<AlertDescription>{actionError}</AlertDescription>
							</Alert>
						)}
					</div>

					<div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b bg-muted/30 px-5 py-2">
						<Select
							value={tasks.statusFilter ?? ALL_STATUSES}
							onValueChange={(value) =>
								void tasks.setStatusFilter(parseStatusFilter(value))
							}
						>
							<SelectTrigger
								size="sm"
								aria-label="Filter tasks by status"
								className="w-44 bg-background"
							>
								<SelectValue />
							</SelectTrigger>
							<SelectContent>
								{STATUS_FILTER_OPTIONS.map((option) => (
									<SelectItem key={option.value} value={option.value}>
										{option.label} ({filterCount(option.status)})
									</SelectItem>
								))}
							</SelectContent>
						</Select>

						<div className="flex shrink-0 flex-wrap items-center gap-1.5">
							{canRetryFailed && (
								<Button
									variant="secondary"
									size="sm"
									disabled={controlsDisabled}
									onClick={() => void retryFailed()}
								>
									{pendingAction?.kind === "retry-failed" ? (
										<LoaderCircleIcon className="animate-spin" />
									) : (
										<RotateCcwIcon />
									)}
									Retry failed
								</Button>
							)}
							{canStartJob && (
								<Button
									variant="outline"
									size="sm"
									disabled={controlsDisabled}
									onClick={() => void startJob()}
								>
									{pendingAction?.kind === "start-job" ? (
										<LoaderCircleIcon className="animate-spin" />
									) : (
										<PlayIcon />
									)}
									Start
								</Button>
							)}
							{claimed && (
								<Button
									variant="destructive"
									size="sm"
									disabled={controlsDisabled}
									onClick={() => void abortJob()}
								>
									{pendingAction?.kind === "abort-job" ? (
										<LoaderCircleIcon className="animate-spin" />
									) : (
										<SquareIcon />
									)}
									Abort
								</Button>
							)}
							<Button
								variant="ghost"
								size="icon-sm"
								aria-label="Refresh job tasks"
								title="Refresh job and tasks"
								disabled={controlsDisabled}
								onClick={() => void refreshAll()}
							>
								<RefreshCwIcon
									className={
										refreshingSummary || tasks.refreshing
											? "animate-spin"
											: undefined
									}
								/>
							</Button>
						</div>
					</div>

					<div className="min-h-0 flex-1 overflow-y-auto px-2">
						{tasks.tasks.status === "idle" || tasks.tasks.status === "loading" ? (
							<div aria-busy="true" className="flex flex-col gap-2 p-3">
								<Skeleton className="h-12 w-full" />
								<Skeleton className="h-12 w-full" />
								<Skeleton className="h-12 w-full" />
							</div>
						) : tasks.tasks.status === "error" ? (
							<div className="flex items-center justify-between gap-2 p-4 text-sm text-destructive">
								<p>{tasks.tasks.message}</p>
								<Button
									variant="outline"
									size="sm"
									onClick={() => void tasks.loadTasks()}
								>
									Retry
								</Button>
							</div>
						) : tasks.tasks.data.items.length === 0 ? (
							<p className="p-4 text-sm text-muted-foreground">{emptyMessage}</p>
						) : (
							<div className="divide-y">
								{tasks.tasks.data.items.map((task) => (
									<MemoryTaskRow
										key={`${task.chapterId}:${task.stageNum}`}
										task={task}
										stageName={stages[task.stageNum].stageName}
										jobClaimed={claimed}
										controlsDisabled={controlsDisabled}
										pendingAction={pendingTaskAction(task)}
										onStart={() => void startTask(task)}
										onRetry={() => void retryTask(task)}
										onDelete={() => setDeleteTarget(task)}
									/>
								))}
							</div>
						)}
					</div>

					{tasks.tasks.status === "ready" && tasks.tasks.data.items.length > 0 && (
						<div className="shrink-0">
							<PageNavigation
								start={tasks.tasks.data.start}
								end={tasks.tasks.data.end}
								total={tasks.tasks.data.total}
								hasPrevious={tasks.tasks.data.hasPrevious}
								hasNext={tasks.tasks.data.hasNext}
								onPrevious={tasks.loadPreviousPage}
								onNext={tasks.loadNextPage}
							/>
						</div>
					)}
				</DialogContent>
			</Dialog>

			{deleteTarget !== null && (
				<Dialog
					open
					onOpenChange={(open) => {
						if (!open && pendingAction === null) setDeleteTarget(null);
					}}
				>
					<DialogContent showCloseButton={pendingAction === null}>
						<DialogHeader>
							<DialogTitle>Delete chapter task?</DialogTitle>
							<DialogDescription>
								{`This permanently removes the ${MEMORY_STAGE_TASK_NOUNS[stages[deleteTarget.stageNum].stageName]} task for chapter ${deleteTarget.chapterNum}. The chapter and its memories are not deleted.`}
							</DialogDescription>
						</DialogHeader>
						<DialogFooter>
							<Button
								variant="outline"
								disabled={pendingAction !== null}
								onClick={() => setDeleteTarget(null)}
							>
								Cancel
							</Button>
							<Button
								variant="destructive"
								disabled={pendingAction !== null}
								onClick={() => void deleteTask(deleteTarget)}
							>
								{pendingAction?.kind === "delete-task" ? "Deleting…" : "Delete"}
							</Button>
						</DialogFooter>
					</DialogContent>
				</Dialog>
			)}
		</>
	);
}
