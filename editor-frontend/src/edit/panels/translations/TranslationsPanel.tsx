import { useCallback, useRef, useState } from "react";
import {
	listJobsTranslationJobsGet,
	startTranslationJobsJobIdStartPost,
	resumeAllTranslationJobsJobIdResumeAllPost,
	cancelAllTranslationJobsJobIdCancelAllPost,
	retryAllTranslationJobsJobIdRetryAllPost,
	startBatchTranslationJobsJobIdBatchesBatchIdStartPost,
	resumeBatchTranslationJobsJobIdBatchesBatchIdResumePost,
	cancelTranslationJobsJobIdBatchesBatchIdCancelPost,
	retryTranslationJobsJobIdBatchesBatchIdRetryPost,
} from "@/api/endpoints/translations/translations";
import type { TranslationJobSummary } from "@/api/models";
import { Plus, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty";
import { LoadingState } from "@/components/ui/loading-state";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { CreateTranslationDialog } from "./CreateTranslationDialog";
import { BatchDialog, JobCard, Pagination } from "./TranslationJobViewer";
import type { Control, ViewerControls } from "./TranslationJobViewer";
import { TranslationReviewPanel } from "./TranslationReviewPanel";
import { useTranslationRead } from "./useTranslationRead";

const jobControls = {
	Start: startTranslationJobsJobIdStartPost,
	Resume: resumeAllTranslationJobsJobIdResumeAllPost,
	Cancel: cancelAllTranslationJobsJobIdCancelAllPost,
	Retry: retryAllTranslationJobsJobIdRetryAllPost,
};
const batchControls = {
	Start: startBatchTranslationJobsJobIdBatchesBatchIdStartPost,
	Resume: resumeBatchTranslationJobsJobIdBatchesBatchIdResumePost,
	Cancel: cancelTranslationJobsJobIdBatchesBatchIdCancelPost,
	Retry: retryTranslationJobsJobIdBatchesBatchIdRetryPost,
};
function JobList({
	novelId,
	page,
	revision,
	notice,
	onPage,
	onCreateJob,
	onDetails,
	onOpenReview,
	...controls
}: ViewerControls & {
	novelId: string;
	page: number;
	revision: number;
	notice: string;
	onPage: (page: number) => void;
	onCreateJob: () => void;
	onDetails: (id: string) => void;
	onOpenReview: (job: TranslationJobSummary) => void;
}) {
	const load = useCallback(
		async (signal: AbortSignal) => {
			const response = await listJobsTranslationJobsGet(
				{ novelId, offset: page * 5, limit: 5 },
				{ signal },
			);
			if (response.status !== 200)
				throw new Error(apiErrorMessage(response.data, "Could not load translation jobs."));
			return response.data;
		},
		[novelId, page],
	);
	const { data, error, refreshing, refresh } = useTranslationRead(load, revision);
	const isEmptyState = data !== undefined && data.items.length === 0 && data.total === 0;

	if (isEmptyState) {
		return (
			<div className="flex flex-1 flex-col gap-3">
				{notice && (
					<p role="status" aria-live="polite" className="text-xs text-muted-foreground">
						{notice}
					</p>
				)}
				{error && (
					<p role="alert" className="text-xs text-destructive">
						{error}
					</p>
				)}
				<Empty>
					<EmptyHeader>
						<EmptyTitle>No translation jobs yet</EmptyTitle>
						<EmptyDescription>
							Create a translation job to translate chapters using your glossaries and
							conventions.
						</EmptyDescription>
					</EmptyHeader>
					<div className="flex items-center justify-center gap-2">
						<Button type="button" size="sm" onClick={onCreateJob}>
							<Plus data-icon="inline-start" />
							Create job
						</Button>
						<Button
							type="button"
							size="sm"
							variant="outline"
							aria-label="Refresh jobs"
							disabled={refreshing}
							onClick={refresh}
						>
							<RefreshCw data-icon="inline-start" />
							{refreshing ? "Refreshing" : "Refresh"}
						</Button>
					</div>
				</Empty>
			</div>
		);
	}

	return (
		<div className="flex flex-col gap-3">
			<div className="flex items-center justify-between gap-2">
				<span className="text-xs font-medium text-muted-foreground">Jobs</span>
				<div className="flex items-center gap-1">
					<Button type="button" size="sm" onClick={onCreateJob}>
						<Plus data-icon="inline-start" />
						Create job
					</Button>
					<Button
						type="button"
						size="sm"
						variant="ghost"
						aria-label="Refresh jobs"
						disabled={refreshing}
						onClick={refresh}
					>
						<RefreshCw data-icon="inline-start" />
						{refreshing ? "Refreshing" : "Refresh"}
					</Button>
				</div>
			</div>
			{notice && (
				<p role="status" aria-live="polite" className="text-xs text-muted-foreground">
					{notice}
				</p>
			)}
			{!data && !error && (
				<LoadingState label="Loading translation jobs…" className="py-6 text-xs" />
			)}
			{error && (
				<p role="alert" className="text-xs text-destructive">
					{error}
					{data && " Showing the last loaded progress."}
				</p>
			)}
			{data && (
				<>
					{data.items.length === 0 && (
						<p className="rounded-lg border border-dashed p-8 text-center text-sm text-muted-foreground">
							No jobs on this page.
						</p>
					)}
					{data.items.map((job) => (
						<JobCard
							key={job.jobId}
							job={job}
							onDetails={() => onDetails(job.jobId)}
							onOpenReview={() => onOpenReview(job)}
							{...controls}
						/>
					))}
					<Pagination page={page} total={data.total} onPage={onPage} />
				</>
			)}
		</div>
	);
}
export function TranslationsPanel({
	novelId,
	chapterNumbers,
	sourceWorkId = null,
	currentChapterId = null,
	currentChapterContentId = null,
	editorScrollElement = null,
	onSelectChapter,
}: {
	novelId: string;
	chapterNumbers: number[];
	sourceWorkId?: string | null;
	currentChapterId?: string | null;
	currentChapterContentId?: string | null;
	editorScrollElement?: HTMLElement | null;
	onSelectChapter: (chapterId: string) => void;
}) {
	const [creating, setCreating] = useState(false);
	const [details, setDetails] = useState<string>();
	const [reviewing, setReviewing] = useState<TranslationJobSummary | null>(null);
	const [notice, setNotice] = useState("");
	const [pending, setPending] = useState(false);
	const pendingRef = useRef(false);
	const [page, setPage] = useState(0);
	const [revision, setRevision] = useState(0); // escape hatch to trigger useEffect for querying errors
	async function control(jobId: string, operation: Control, batchId?: string) {
		if (pendingRef.current) return;
		pendingRef.current = true;
		setPending(true);
		setNotice(`${operation} requested…`);
		try {
			const response =
				batchId === undefined
					? await jobControls[operation](jobId)
					: await batchControls[operation](jobId, batchId);
			if (response.status !== 200)
				throw new Error(
					apiErrorMessage(
						response.data,
						`Could not ${operation.toLowerCase()} translation work.`,
					),
				);
			const result = response.data;
			setNotice(
				result.dispatchFailedTaskIds?.length
					? `${result.dispatchFailedTaskIds.length} tasks could not be queued. Use Resume to try dispatching them again.`
					: `${operation}: ${result.affectedBatchIds?.length ?? 0} batches affected, ${result.dispatchedTaskIds?.length ?? 0} tasks queued.`,
			);
		} catch (error: unknown) {
			setNotice(requestErrorMessage(error));
		} finally {
			setRevision((value) => value + 1);
			pendingRef.current = false;
			setPending(false);
		}
	}
	if (reviewing) {
		return (
			<TranslationReviewPanel
				key={reviewing.jobId}
				jobId={reviewing.jobId}
				stages={reviewing.stages}
				sourceWorkId={sourceWorkId}
				currentChapterId={currentChapterId}
				currentChapterContentId={currentChapterContentId}
				editorScrollElement={editorScrollElement}
				onSelectChapter={onSelectChapter}
				onClose={() => setReviewing(null)}
				onAccepted={() => setRevision((value) => value + 1)}
				onRetried={() => setRevision((value) => value + 1)}
			/>
		);
	}
	return (
		<div className="flex h-full min-h-0 flex-col overflow-y-auto p-3">
			<JobList
				key={`${novelId}:${page}`}
				novelId={novelId}
				page={page}
				revision={revision}
				notice={notice}
				onPage={setPage}
				onCreateJob={() => setCreating(true)}
				onDetails={setDetails}
				onOpenReview={setReviewing}
				pending={pending}
				onControl={control}
			/>
			{details && (
				<BatchDialog
					key={details}
					jobId={details}
					revision={revision}
					notice={notice}
					onClose={() => setDetails(undefined)}
					onOpenReview={(job) => {
						setDetails(undefined);
						setReviewing(job);
					}}
					onSelectChapter={(chapterId) => {
						setDetails(undefined);
						onSelectChapter(chapterId);
					}}
					pending={pending}
					onControl={control}
				/>
			)}
			{creating && (
				<CreateTranslationDialog
					novelId={novelId}
					chapterNumbers={chapterNumbers}
					onClose={() => setCreating(false)}
					onCreate={(jobId) => {
						setCreating(false);
						setDetails(jobId);
						setRevision((value) => value + 1);
						setNotice("Job saved. Use Start when you are ready to translate.");
					}}
				/>
			)}
		</div>
	);
}
