import {
	abortMemoryJobMemoryAgentJobsMemoryJobIdAbortPost,
	removeMemoryJobMemoryAgentJobsMemoryJobIdDelete,
	retryFailedMemoryTasksMemoryAgentJobsMemoryJobIdRetryFailedPost,
	startMemoryJobMemoryAgentJobsMemoryJobIdStartPost,
} from "@/api/endpoints/default/default";
import type { MemoryJobSummary } from "@/api/models";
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
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import {
	CheckCircle2Icon,
	ChevronRightIcon,
	CircleAlertIcon,
	LoaderCircleIcon,
	PlayIcon,
	RefreshCwIcon,
	RotateCcwIcon,
	SquareIcon,
	Trash2Icon,
} from "lucide-react";
import { useState } from "react";

type PendingJobAction = "start-job" | "retry-failed" | "abort-job" | "delete-job";

export function MemoryJobCard({
	summary,
	claimed,
	refreshingSummary,
	onOpenTasks,
	onReloadSummary,
	onRemoveJob,
	onWatchDispatch,
}: {
	summary: MemoryJobSummary;
	claimed: boolean;
	refreshingSummary: boolean;
	onOpenTasks: () => void;
	onReloadSummary: () => Promise<boolean>;
	onRemoveJob: () => void;
	onWatchDispatch: () => void;
}) {
	const [pendingAction, setPendingAction] = useState<PendingJobAction | null>(null);
	const [deleteOpen, setDeleteOpen] = useState(false);
	const [actionError, setActionError] = useState<string | null>(null);

	const counts = summary.taskCounts;
	const total = counts.pending + counts.processing + counts.completed + counts.failed;
	const progress = total === 0 ? 0 : Math.round((counts.completed / total) * 100);
	const controlsDisabled = pendingAction !== null || refreshingSummary;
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

	async function startJob() {
		setPendingAction("start-job");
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
			await onReloadSummary();
		} catch (error) {
			setActionError(requestErrorMessage(error));
		} finally {
			setPendingAction(null);
		}
	}

	async function retryFailed() {
		setPendingAction("retry-failed");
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
			await onReloadSummary();
		} catch (error) {
			setActionError(requestErrorMessage(error));
		} finally {
			setPendingAction(null);
		}
	}

	async function abortJob() {
		setPendingAction("abort-job");
		setActionError(null);
		try {
			const response = await abortMemoryJobMemoryAgentJobsMemoryJobIdAbortPost(
				summary.job.memoryJobId,
			);
			if (response.status !== 200) {
				setActionError(apiErrorMessage(response.data, "Could not abort the job."));
				return;
			}
			await onReloadSummary();
		} catch (error) {
			setActionError(requestErrorMessage(error));
		} finally {
			setPendingAction(null);
		}
	}

	async function deleteJob() {
		setPendingAction("delete-job");
		setActionError(null);
		try {
			const response = await removeMemoryJobMemoryAgentJobsMemoryJobIdDelete(
				summary.job.memoryJobId,
			);
			if (response.status !== 204) {
				setActionError(apiErrorMessage(response.data, "Could not delete the job."));
				return;
			}
			onRemoveJob();
			setDeleteOpen(false);
		} catch (error) {
			setActionError(requestErrorMessage(error));
		} finally {
			setPendingAction(null);
		}
	}

	const createdAt = new Date(summary.job.createdAt).toLocaleString(undefined, {
		dateStyle: "medium",
		timeStyle: "short",
	});

	return (
		<>
			<div className="rounded-lg border bg-card">
				<div className="flex items-start gap-2 p-3">
					<div className="mt-0.5 flex size-7 shrink-0 items-center justify-center">
						{claimed ? (
							<LoaderCircleIcon className="size-5 animate-spin text-primary" />
						) : canStartJob ? (
							<Button
								variant="ghost"
								size="icon-sm"
								aria-label="Start memory-agent job"
								title="Start job"
								disabled={controlsDisabled}
								onClick={() => void startJob()}
							>
								{pendingAction === "start-job" ? (
									<LoaderCircleIcon className="animate-spin" />
								) : (
									<PlayIcon />
								)}
							</Button>
						) : counts.failed > 0 ? (
							<CircleAlertIcon className="size-5 text-destructive" />
						) : (
							<CheckCircle2Icon className="size-5 text-emerald-600" />
						)}
					</div>

					<button
						type="button"
						className="min-w-0 flex-1 text-left"
						onClick={onOpenTasks}
					>
						<div className="flex items-center gap-2">
							<p className="truncate text-sm font-medium">
								Memory agent · {createdAt}
							</p>
							<Badge variant={claimed ? "default" : "outline"}>{statusLabel}</Badge>
						</div>
						<p className="mt-1 text-xs text-muted-foreground">
							Stage tasks: {counts.completed} complete · {counts.pending} pending ·{" "}
							{counts.processing} processing · {counts.failed} failed
						</p>
						<div
							role="progressbar"
							aria-label="Job progress"
							aria-valuemin={0}
							aria-valuemax={total}
							aria-valuenow={counts.completed}
							className="mt-2 h-1.5 overflow-hidden rounded-full bg-muted"
						>
							<div
								className="h-full bg-primary transition-[width]"
								style={{ width: `${progress}%` }}
							/>
						</div>
					</button>

					<div className="flex shrink-0 items-center gap-1">
						<Button
							variant="ghost"
							size="icon-sm"
							aria-label="Refresh job"
							title="Refresh job"
							disabled={controlsDisabled}
							onClick={() => void onReloadSummary()}
						>
							<RefreshCwIcon
								className={refreshingSummary ? "animate-spin" : undefined}
							/>
						</Button>
						{claimed ? (
							<Button
								variant="destructive"
								size="sm"
								disabled={controlsDisabled}
								onClick={() => void abortJob()}
							>
								{pendingAction === "abort-job" ? (
									<LoaderCircleIcon className="animate-spin" />
								) : (
									<SquareIcon />
								)}
								Abort
							</Button>
						) : (
							<Button
								variant="ghost"
								size="icon-sm"
								aria-label="Delete job"
								title="Delete job"
								disabled={controlsDisabled}
								onClick={() => setDeleteOpen(true)}
							>
								{pendingAction === "delete-job" ? (
									<LoaderCircleIcon className="animate-spin" />
								) : (
									<Trash2Icon />
								)}
							</Button>
						)}
						<Button
							variant="ghost"
							size="icon-sm"
							aria-label="Inspect job tasks"
							title="Inspect job tasks"
							onClick={onOpenTasks}
						>
							<ChevronRightIcon />
						</Button>
					</div>
				</div>

				{canRetryFailed && (
					<div className="flex items-center justify-end border-t px-3 py-2">
						<Button
							variant="secondary"
							size="sm"
							disabled={controlsDisabled}
							onClick={() => void retryFailed()}
						>
							{pendingAction === "retry-failed" ? (
								<LoaderCircleIcon className="animate-spin" />
							) : (
								<RotateCcwIcon />
							)}
							Retry failed ({counts.failed})
						</Button>
					</div>
				)}

				{actionError !== null && (
					<Alert variant="destructive" className="mx-3 mb-3 w-auto">
						<AlertDescription>{actionError}</AlertDescription>
					</Alert>
				)}
			</div>

			{deleteOpen && (
				<Dialog
					open
					onOpenChange={(open) => {
						if (!open && pendingAction === null) setDeleteOpen(false);
					}}
				>
					<DialogContent showCloseButton={pendingAction === null}>
						<DialogHeader>
							<DialogTitle>Delete memory-agent job?</DialogTitle>
							<DialogDescription>
								This permanently deletes the job and all of its task records.
								Memories and chapters are not deleted.
							</DialogDescription>
						</DialogHeader>
						<DialogFooter>
							<Button
								variant="outline"
								disabled={pendingAction !== null}
								onClick={() => setDeleteOpen(false)}
							>
								Cancel
							</Button>
							<Button
								variant="destructive"
								disabled={pendingAction !== null}
								onClick={() => void deleteJob()}
							>
								{pendingAction === "delete-job" ? "Deleting…" : "Delete"}
							</Button>
						</DialogFooter>
					</DialogContent>
				</Dialog>
			)}
		</>
	);
}
