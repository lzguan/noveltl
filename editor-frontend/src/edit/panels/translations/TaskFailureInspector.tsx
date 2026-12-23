import { useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type {
	TranslationBatchDetail,
	TranslationTaskFailureErrorEntry,
	TranslationTaskFailureRead,
} from "@/api/models";
import { listTaskFailuresTranslationJobsJobIdTasksTaskIdFailuresGet } from "@/api/endpoints/translations/translations";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";

function formatFailureTimestamp(value: string) {
	const parsed = new Date(value);
	if (Number.isNaN(parsed.getTime())) return value;
	return parsed.toLocaleString(undefined, {
		month: "short",
		day: "numeric",
		hour: "2-digit",
		minute: "2-digit",
	});
}

function failureEntryChapterLabel(entry: TranslationTaskFailureErrorEntry) {
	if (entry.chapterNum != null) return `Ch. ${entry.chapterNum}`;
	if (entry.chapterId) return `Chapter ${entry.chapterId.slice(0, 8)}`;
	return "Batch";
}

function failureEntryTag(entry: TranslationTaskFailureErrorEntry) {
	if (entry.code) return entry.code;
	if (entry.source !== "provider_error") return entry.source;
	return null;
}

function failureEntryMessage(entry: TranslationTaskFailureErrorEntry) {
	return entry.error ?? entry.raw ?? entry.source.replaceAll("_", " ");
}

export function TaskFailureHistory({
	jobId,
	taskId,
	onSelectChapter,
}: {
	jobId: string;
	taskId: string;
	onSelectChapter: (chapterId: string) => void;
}) {
	const [state, setState] = useState<
		| { status: "loading" }
		| { status: "ready"; data: TranslationTaskFailureRead[] }
		| { status: "error"; message: string }
	>({
		status: "loading",
	});
	const request = useLatestRequest();

	const load = useCallback(
		() =>
			request.run(async (signal) => {
				try {
					const response =
						await listTaskFailuresTranslationJobsJobIdTasksTaskIdFailuresGet(
							jobId,
							taskId,
							{ signal },
						);
					if (signal.aborted) return;
					if (response.status === 200) {
						setState({ status: "ready", data: response.data.failures });
					} else {
						setState({
							status: "error",
							message: apiErrorMessage(
								response.data,
								"Could not load failure details.",
							),
						});
					}
				} catch (error: unknown) {
					if (!signal.aborted) {
						setState({ status: "error", message: requestErrorMessage(error) });
					}
				}
			}),
		[jobId, taskId, request],
	);

	useEffect(() => {
		void load();
		return request.abort;
	}, [load, request]);

	if (state.status === "loading") {
		return <p className="text-muted-foreground">Loading failure details…</p>;
	}
	if (state.status === "error") {
		return (
			<div className="flex flex-wrap items-center gap-2">
				<p role="alert" className="text-destructive">
					{state.message}
				</p>
				<button
					type="button"
					className="text-muted-foreground underline underline-offset-2 hover:text-foreground"
					onClick={() => {
						setState({ status: "loading" });
						void load();
					}}
				>
					Retry
				</button>
			</div>
		);
	}
	if (state.data.length === 0) return null;

	return (
		<div className="space-y-2">
			{state.data.map((failure) => {
				const entries = failure.errors ?? [];
				const salvaged = failure.salvagedChapterNums ?? [];
				return (
					<div
						key={failure.failureId}
						className="space-y-1.5 rounded border bg-background/80 p-2 text-foreground"
					>
						<div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-muted-foreground">
							<span className="font-medium text-foreground">
								Attempt {failure.attemptNum}
							</span>
							<span>{formatFailureTimestamp(failure.createdAt)}</span>
							{failure.providerBatchId && (
								<span className="font-mono">{failure.providerBatchId}</span>
							)}
						</div>
						{entries.length > 0 ? (
							<ul className="space-y-1">
								{entries.map((entry, index) => {
									const chapterId = entry.chapterId ?? null;
									const label = failureEntryChapterLabel(entry);
									const tag = failureEntryTag(entry);
									return (
										<li
											key={`${failure.failureId}:${entry.chapterId ?? "batch"}:${index}`}
											className="flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5"
										>
											{chapterId ? (
												<button
													type="button"
													className="font-medium text-foreground underline underline-offset-2 hover:text-primary"
													onClick={() => onSelectChapter(chapterId)}
												>
													{label}
												</button>
											) : (
												<span className="font-medium text-foreground">
													{label}
												</span>
											)}
											{tag && (
												<span className="rounded bg-destructive/10 px-1 py-0.5 font-mono text-[10px] text-destructive">
													{tag}
												</span>
											)}
											<span className="wrap-break-word text-muted-foreground">
												{failureEntryMessage(entry)}
											</span>
										</li>
									);
								})}
							</ul>
						) : (
							failure.error && (
								<p className="whitespace-pre-wrap wrap-break-word text-destructive">
									{failure.error}
								</p>
							)
						)}
						{salvaged.length > 0 && (
							<details className="text-[11px] text-muted-foreground">
								<summary className="cursor-pointer select-none">
									{salvaged.length}{" "}
									{salvaged.length === 1
										? "salvaged chapter"
										: "salvaged chapters"}
								</summary>
								<p className="mt-0.5 wrap-break-word">
									{salvaged.map((num) => `Ch. ${num}`).join(", ")}
								</p>
							</details>
						)}
					</div>
				);
			})}
		</div>
	);
}

export function TaskFailureInspector({
	jobId,
	task,
	onSelectChapter,
}: {
	jobId: string;
	task: TranslationBatchDetail["tasks"][number];
	onSelectChapter: (chapterId: string) => void;
}) {
	const [open, setOpen] = useState(false);
	if (!task.error) return null;
	return (
		<div className="mt-1 space-y-1.5">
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
				{open ? "Hide error" : "Show error"}
			</button>
			{open && (
				<div className="space-y-2 pl-4">
					<p className="whitespace-pre-wrap wrap-break-word text-destructive">
						{task.error}
					</p>
					<TaskFailureHistory
						key={task.failedAt ?? ""}
						jobId={jobId}
						taskId={task.taskId}
						onSelectChapter={onSelectChapter}
					/>
				</div>
			)}
		</div>
	);
}
