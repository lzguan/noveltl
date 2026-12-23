import { useMemo, useRef, useState } from "react";
import { ChevronDown, ChevronRight, RotateCw } from "lucide-react";
import { retryTranslationJobsJobIdBatchesBatchIdRetryPost } from "@/api/endpoints/translations/translations";
import type { TranslationUnstagedBatchSummary, UnstagedBatchStatus } from "@/api/models";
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
import { TaskFailureHistory } from "./TaskFailureInspector";

const STATUS_LABELS: Record<UnstagedBatchStatus, string> = {
	failed: "Failed",
	cancelled: "Cancelled",
	processing: "Processing",
	pending: "Pending",
};

const STATUS_STYLES: Record<UnstagedBatchStatus, string> = {
	failed: "bg-destructive/15 text-destructive",
	cancelled: "bg-muted text-muted-foreground",
	processing: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
	pending: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
};

function BatchFailureDetailsToggle({
	jobId,
	taskId,
	onSelectChapter,
}: {
	jobId: string;
	taskId: string;
	onSelectChapter: (chapterId: string) => void;
}) {
	const [open, setOpen] = useState(false);
	return (
		<div className="space-y-1.5 text-xs">
			<button
				type="button"
				aria-expanded={open}
				className="inline-flex items-center gap-1 text-destructive hover:underline"
				onClick={() => setOpen((value) => !value)}
			>
				{open ? (
					<ChevronDown className="size-3.5" />
				) : (
					<ChevronRight className="size-3.5" />
				)}
				{open ? "Hide failure details" : "Show failure details"}
			</button>
			{open && (
				<TaskFailureHistory
					jobId={jobId}
					taskId={taskId}
					onSelectChapter={onSelectChapter}
				/>
			)}
		</div>
	);
}

export function UnstagedChaptersDialog({
	open,
	onOpenChange,
	jobId,
	selectedStageNum,
	activeBatchId,
	unstagedBatches,
	onSelectChapter,
	onRetried,
}: {
	open: boolean;
	onOpenChange: (open: boolean) => void;
	jobId: string;
	selectedStageNum: number | null;
	activeBatchId: string | null;
	unstagedBatches: readonly TranslationUnstagedBatchSummary[];
	onSelectChapter: (chapterId: string) => void;
	onRetried: () => void;
}) {
	const [retryingBatchId, setRetryingBatchId] = useState<string | null>(null);
	const retryingRef = useRef(false);
	const [retryStatus, setRetryStatus] = useState<string | null>(null);
	const [retryError, setRetryError] = useState<string | null>(null);

	const batches = useMemo(() => {
		return [...unstagedBatches].sort((a, b) => {
			if (a.batchId === activeBatchId && b.batchId !== activeBatchId) return -1;
			if (b.batchId === activeBatchId && a.batchId !== activeBatchId) return 1;
			return a.batchNum - b.batchNum;
		});
	}, [unstagedBatches, activeBatchId]);

	function handleOpenChange(nextOpen: boolean) {
		if (!nextOpen) {
			setRetryStatus(null);
			setRetryError(null);
		}
		onOpenChange(nextOpen);
	}

	async function handleRetryBatch(batchId: string, batchNum: number) {
		if (retryingRef.current) return;
		retryingRef.current = true;
		setRetryingBatchId(batchId);
		setRetryStatus(null);
		setRetryError(null);
		try {
			const response = await retryTranslationJobsJobIdBatchesBatchIdRetryPost(jobId, batchId);
			if (response.status !== 200) {
				setRetryError(
					apiErrorMessage(response.data, `Could not retry Batch ${batchNum + 1}.`),
				);
				return;
			}
			const result = response.data;
			if (result.dispatchFailedTaskIds?.length) {
				setRetryStatus(
					`Batch ${batchNum + 1}: ${result.dispatchFailedTaskIds.length} task(s) could not be queued. Use Resume to retry dispatching.`,
				);
			} else if ((result.dispatchedTaskIds?.length ?? 0) === 0) {
				setRetryStatus(
					`Batch ${batchNum + 1} is no longer retryable (it may already be running or complete).`,
				);
			} else {
				setRetryStatus(`Retry queued for Batch ${batchNum + 1}.`);
			}
			onRetried();
		} catch (error: unknown) {
			setRetryError(requestErrorMessage(error));
		} finally {
			retryingRef.current = false;
			setRetryingBatchId(null);
		}
	}

	return (
		<Dialog open={open} onOpenChange={handleOpenChange}>
			<DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-lg">
				<DialogHeader>
					<DialogTitle>Unstaged chapters</DialogTitle>
					<DialogDescription>
						Chapters in this stage that have not been staged yet. Retrying a batch only
						re-runs its failed or missing chapters.
					</DialogDescription>
				</DialogHeader>

				<div className="space-y-3">
					{retryStatus && (
						<p
							role="status"
							aria-live="polite"
							className="text-xs text-muted-foreground"
						>
							{retryStatus}
						</p>
					)}
					{retryError && (
						<p role="alert" className="text-xs text-destructive">
							{retryError}
						</p>
					)}

					{batches.length === 0 && (
						<p className="rounded-md border border-dashed p-4 text-center text-xs text-muted-foreground">
							All chapters in this stage are now staged.
						</p>
					)}

					{batches.map((batch) => {
						const isCurrentBatch = batch.batchId === activeBatchId;
						const isRetrying = retryingBatchId === batch.batchId;
						const isFailed = batch.status === "failed";
						const isRetryable = isFailed || batch.status === "cancelled";
						return (
							<section
								key={batch.batchId}
								className="space-y-2 rounded-md border bg-muted/20 p-3"
							>
								<div className="flex items-center justify-between gap-2">
									<div className="flex flex-wrap items-center gap-1.5 text-sm font-medium">
										<span>Batch {batch.batchNum + 1}</span>
										<span
											className={`rounded-full px-1.5 py-0.5 text-[10px] font-medium ${STATUS_STYLES[batch.status]}`}
										>
											{STATUS_LABELS[batch.status]}
										</span>
										{selectedStageNum !== null &&
											batch.stageNum !== selectedStageNum && (
												<span className="rounded-full bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
													Stage {batch.stageNum}
												</span>
											)}
										{isCurrentBatch && (
											<span className="rounded-full bg-secondary px-1.5 py-0.5 text-[10px] font-medium text-secondary-foreground">
												Current batch
											</span>
										)}
									</div>
									{isRetryable && (
										<Button
											type="button"
											size="sm"
											variant="outline"
											disabled={retryingBatchId !== null}
											onClick={() => {
												void handleRetryBatch(
													batch.batchId,
													batch.batchNum,
												);
											}}
										>
											<RotateCw className="size-3.5" />
											{isRetrying
												? "Retrying…"
												: `Retry batch ${batch.batchNum + 1}`}
										</Button>
									)}
								</div>

								{batch.error && (
									<p className="text-xs wrap-break-word text-destructive">
										{batch.error}
									</p>
								)}

								{isFailed && (
									<BatchFailureDetailsToggle
										jobId={jobId}
										taskId={batch.taskId}
										onSelectChapter={(chapterId) => {
											handleOpenChange(false);
											onSelectChapter(chapterId);
										}}
									/>
								)}

								<ul className="space-y-1">
									{batch.chapters.map((chapter) => (
										<li
											key={chapter.chapterId}
											className="flex items-center justify-between gap-2 text-xs"
										>
											<button
												type="button"
												className="min-w-0 truncate text-left underline-offset-2 hover:text-primary hover:underline"
												onClick={() => {
													handleOpenChange(false);
													onSelectChapter(chapter.chapterId);
												}}
											>
												Ch. {chapter.chapterNum}
												{chapter.chapterTitle
													? `: ${chapter.chapterTitle}`
													: ""}
											</button>
										</li>
									))}
								</ul>
							</section>
						);
					})}
				</div>

				<DialogFooter>
					<Button
						type="button"
						size="sm"
						variant="outline"
						onClick={() => handleOpenChange(false)}
					>
						Close
					</Button>
				</DialogFooter>
			</DialogContent>
		</Dialog>
	);
}
