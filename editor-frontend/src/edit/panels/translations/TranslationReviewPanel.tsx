import { useEffect, useMemo, useRef, useState } from "react";
import {
	ArrowLeft,
	ChevronLeft,
	ChevronRight,
	Info,
	Link2,
	TriangleAlert,
	Unlink2,
} from "lucide-react";
import {
	listOutputsTranslationJobsJobIdOutputsGet,
	readOutputTranslationJobsJobIdOutputsChapterIdGet,
} from "@/api/endpoints/translations/translations";
import type {
	TranslationOutputChapterDetail,
	TranslationOutputsRead,
	TranslationStageRead,
	TranslationTargetNovel,
} from "@/api/models";
import { Button } from "@/components/ui/button";
import { LoadingState } from "@/components/ui/loading-state";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { useLoadEffect } from "@/lib/hooks/useLoadEffect";
import type { Loadable } from "@/lib/loadable";
import { AcceptTranslationDialog } from "./AcceptTranslationDialog";
import { UnstagedChaptersDialog } from "./UnstagedChaptersDialog";

function findTargetLanguage(stages: readonly TranslationStageRead[]): string | null {
	for (let index = stages.length - 1; index >= 0; index -= 1) {
		const stage = stages[index];
		if (stage.action !== "translate") continue;
		const raw = stage.config.target_language ?? stage.config.targetLanguage;
		if (typeof raw === "string" && raw.trim().length > 0) return raw.trim();
	}
	return null;
}

function findDefaultOutputStageId(stages: readonly TranslationStageRead[]): string | null {
	for (let index = stages.length - 1; index >= 0; index -= 1) {
		if (stages[index].action === "translate") return stages[index].stageId;
	}
	return stages.at(-1)?.stageId ?? null;
}

export function TranslationReviewPanel({
	jobId,
	stages,
	sourceWorkId,
	currentChapterId,
	currentChapterContentId = null,
	editorScrollElement = null,
	onSelectChapter,
	onClose,
	onAccepted,
	onRetried,
}: {
	jobId: string;
	stages: TranslationStageRead[];
	sourceWorkId: string | null;
	currentChapterId: string | null;
	currentChapterContentId?: string | null;
	editorScrollElement?: HTMLElement | null;
	onSelectChapter: (chapterId: string) => void;
	onClose: () => void;
	onAccepted: () => void;
	onRetried: () => void;
}) {
	const [outputs, setOutputs] = useState<TranslationOutputsRead | null>(null);
	const [outputsError, setOutputsError] = useState<string | null>(null);

	const [selectedStageId, setSelectedStageId] = useState<string | null>(null);
	const [manualChapter, setManualChapter] = useState<{
		forEditorChapterId: string | null;
		chapterId: string;
	} | null>(null);
	const [detailEntry, setDetailEntry] = useState<{
		key: string;
		state: Loadable<TranslationOutputChapterDetail>;
	} | null>(null);

	const [scrollSynced, setScrollSynced] = useState(true);
	const [showSnapshotSource, setShowSnapshotSource] = useState(false);
	const [acceptDialogOpen, setAcceptDialogOpen] = useState(false);
	const [unstagedDialogOpen, setUnstagedDialogOpen] = useState(false);

	const [createdNovels, setCreatedNovels] = useState<TranslationTargetNovel[]>([]);
	const [selectedTargetNovelId, setSelectedTargetNovelId] = useState<string | null>(null);

	const translatedScrollRef = useRef<HTMLDivElement | null>(null);
	const snapshotScrollRef = useRef<HTMLDivElement | null>(null);
	const outputsRequest = useLatestRequest();
	const detailRequest = useLatestRequest();

	const defaultStageId = useMemo(() => findDefaultOutputStageId(stages), [stages]);
	const activeStageId = selectedStageId ?? defaultStageId;

	function loadOutputs(stageId: string | null) {
		if (stageId === null) return Promise.resolve();
		return outputsRequest.run(async (signal) => {
			try {
				const response = await listOutputsTranslationJobsJobIdOutputsGet(
					jobId,
					{ stageId },
					{ signal },
				);
				if (signal.aborted) return;
				if (response.status === 200) {
					setOutputs(response.data);
					setOutputsError(null);
				} else {
					setOutputsError(
						apiErrorMessage(
							response.data,
							"Could not load staged translation outputs.",
						),
					);
				}
			} catch (error: unknown) {
				if (!signal.aborted) setOutputsError(requestErrorMessage(error));
			}
		});
	}

	useLoadEffect(() => loadOutputs(activeStageId));

	const stagedStages = useMemo(() => outputs?.stages ?? [], [outputs]);
	const selectedStageNum = useMemo(
		() =>
			stagedStages.find((stage) => stage.stageId === outputs?.selectedStageId)?.stageNum ??
			null,
		[stagedStages, outputs],
	);
	const previousStagedStage = useMemo(() => {
		if (selectedStageNum === null) return null;
		for (let index = stagedStages.length - 1; index >= 0; index -= 1) {
			const stage = stagedStages[index];
			if (stage.stageNum < selectedStageNum && stage.stagedChapterCount > 0) {
				return stage;
			}
		}
		return null;
	}, [stagedStages, selectedStageNum]);
	const items = useMemo(() => outputs?.items ?? [], [outputs]);
	const unstagedBatches = useMemo(() => outputs?.unstagedBatches ?? [], [outputs]);
	const unstagedChapterCount = useMemo(
		() => unstagedBatches.reduce((sum, batch) => sum + batch.chapters.length, 0),
		[unstagedBatches],
	);
	const expectedChapterCount = items.length + unstagedChapterCount;

	const manualChapterId =
		manualChapter !== null && manualChapter.forEditorChapterId === currentChapterId
			? manualChapter.chapterId
			: null;

	const activeChapter = useMemo(() => {
		if (items.length === 0) return null;
		if (manualChapterId !== null) {
			return items.find((item) => item.chapterId === manualChapterId) ?? null;
		}
		if (currentChapterId !== null) {
			return items.find((item) => item.chapterId === currentChapterId) ?? null;
		}
		return null;
	}, [items, manualChapterId, currentChapterId]);

	const activeIndex = activeChapter
		? items.findIndex((item) => item.chapterId === activeChapter.chapterId)
		: -1;
	const activeChapterId = activeChapter?.chapterId ?? null;
	const currentChapterUnstaged = (() => {
		if (currentChapterId === null) return null;
		for (const batch of unstagedBatches) {
			const chapter = batch.chapters.find((ch) => ch.chapterId === currentChapterId);
			if (chapter) return { batch, chapter };
		}
		return null;
	})();
	const failedBatches = useMemo(
		() => unstagedBatches.filter((batch) => batch.status === "failed"),
		[unstagedBatches],
	);
	const activeBatchFailed =
		activeChapter !== null &&
		failedBatches.some((batch) => batch.batchId === activeChapter.batchId);
	const unstagedButtonLabel = activeBatchFailed
		? "Some chapters in this batch failed"
		: failedBatches.length > 0
			? "Some chapters in this job failed"
			: "Some chapters in this job are not staged yet";

	const detailKey =
		activeChapterId !== null && activeStageId !== null
			? `${activeStageId}:${activeChapterId}`
			: null;

	useEffect(() => {
		if (activeChapterId === null || activeStageId === null || detailKey === null) return;
		void detailRequest.run(async (signal) => {
			try {
				const response = await readOutputTranslationJobsJobIdOutputsChapterIdGet(
					jobId,
					activeChapterId,
					{ stageId: activeStageId },
					{ signal },
				);
				if (signal.aborted) return;
				if (response.status === 200) {
					setDetailEntry({
						key: detailKey,
						state: { status: "ready", data: response.data },
					});
				} else {
					setDetailEntry({
						key: detailKey,
						state: {
							status: "error",
							message: apiErrorMessage(
								response.data,
								"Could not load chapter preview.",
							),
						},
					});
				}
			} catch (error: unknown) {
				if (!signal.aborted) {
					setDetailEntry({
						key: detailKey,
						state: { status: "error", message: requestErrorMessage(error) },
					});
				}
			}
		});
		return detailRequest.abort;
	}, [detailRequest, jobId, activeChapterId, activeStageId, detailKey]);

	const detailState: Loadable<TranslationOutputChapterDetail> | null =
		detailKey === null
			? null
			: detailEntry && detailEntry.key === detailKey
				? detailEntry.state
				: { status: "loading" };

	const detailReady = detailState?.status === "ready";
	const matchesEditorChapter = activeChapterId !== null && activeChapterId === currentChapterId;
	const sourceEditedSinceSnapshot =
		detailReady &&
		matchesEditorChapter &&
		currentChapterContentId !== null &&
		detailState.data.sourceChapterContentId !== currentChapterContentId;
	const showingSnapshot = showSnapshotSource && sourceEditedSinceSnapshot;

	useEffect(() => {
		if (!scrollSynced || !detailReady) return;
		const sourceEl = showingSnapshot ? snapshotScrollRef.current : editorScrollElement;
		const targetEl = translatedScrollRef.current;
		if (!sourceEl || !targetEl) return;
		if (!showingSnapshot && !matchesEditorChapter) return;

		let lockedOrigin: "source" | "target" | null = null;
		let unlockTimer: number | null = null;
		const lastTop = { source: sourceEl.scrollTop, target: targetEl.scrollTop };
		const exactTop = { source: sourceEl.scrollTop, target: targetEl.scrollTop };

		const sync = (from: HTMLElement, to: HTMLElement, origin: "source" | "target") => {
			if (lockedOrigin !== null && lockedOrigin !== origin) {
				lastTop[origin] = from.scrollTop;
				return;
			}
			const delta = from.scrollTop - lastTop[origin];
			lastTop[origin] = from.scrollTop;
			exactTop[origin] = from.scrollTop;
			if (delta === 0) return;

			const maxFrom = from.scrollHeight - from.clientHeight;
			const maxTo = to.scrollHeight - to.clientHeight;
			if (maxFrom <= 0 || maxTo <= 0) return;

			const other = origin === "source" ? "target" : "source";
			if (lockedOrigin === null && Math.abs(exactTop[other] - to.scrollTop) >= 1) {
				exactTop[other] = to.scrollTop;
			}
			lockedOrigin = origin;
			const nextExact = Math.max(
				0,
				Math.min(maxTo, exactTop[other] + delta * (maxTo / maxFrom)),
			);
			exactTop[other] = nextExact;
			const nextTop = Math.round(nextExact);
			if (Math.abs(to.scrollTop - nextTop) >= 1) {
				to.scrollTop = nextTop;
				lastTop[other] = to.scrollTop;
			}
			if (unlockTimer !== null) window.clearTimeout(unlockTimer);
			unlockTimer = window.setTimeout(() => {
				lockedOrigin = null;
			}, 80);
		};

		const onSourceScroll = () => sync(sourceEl, targetEl, "source");
		const onTargetScroll = () => sync(targetEl, sourceEl, "target");

		sourceEl.addEventListener("scroll", onSourceScroll, { passive: true });
		targetEl.addEventListener("scroll", onTargetScroll, { passive: true });
		return () => {
			if (unlockTimer !== null) window.clearTimeout(unlockTimer);
			sourceEl.removeEventListener("scroll", onSourceScroll);
			targetEl.removeEventListener("scroll", onTargetScroll);
		};
	}, [scrollSynced, showingSnapshot, editorScrollElement, matchesEditorChapter, detailReady]);

	function selectChapter(chapterId: string) {
		setManualChapter({ forEditorChapterId: currentChapterId, chapterId });
		onSelectChapter(chapterId);
	}

	function selectStage(stageId: string) {
		setSelectedStageId(stageId);
		void loadOutputs(stageId);
	}

	const targetNovels = useMemo(() => {
		const fromServer = outputs?.targetNovels ?? [];
		const seen = new Set(fromServer.map((novel) => novel.novelId));
		return [...fromServer, ...createdNovels.filter((novel) => !seen.has(novel.novelId))];
	}, [outputs, createdNovels]);

	const activeTargetNovelId = useMemo(() => {
		if (
			selectedTargetNovelId !== null &&
			targetNovels.some((novel) => novel.novelId === selectedTargetNovelId)
		) {
			return selectedTargetNovelId;
		}
		if (
			outputs?.defaultTargetNovelId &&
			targetNovels.some((novel) => novel.novelId === outputs.defaultTargetNovelId)
		) {
			return outputs.defaultTargetNovelId;
		}
		return targetNovels[0]?.novelId ?? "";
	}, [selectedTargetNovelId, outputs, targetNovels]);

	const preferredLanguage = useMemo(() => findTargetLanguage(stages), [stages]);

	const activeAcceptedNovels = activeChapter?.acceptedNovelIds ?? [];
	const activeAcceptedInTarget =
		activeTargetNovelId !== "" && activeAcceptedNovels.includes(activeTargetNovelId);
	const activeTranslatedTitle =
		(detailReady ? detailState.data.translatedTitle : null) ??
		activeChapter?.translatedTitle ??
		null;
	const activeSourceTitle = activeChapter?.chapterTitle ?? "";
	const activeTitleUntranslated = activeTranslatedTitle === null && activeSourceTitle !== "";
	const activeHeadingTitle = activeTranslatedTitle ?? activeSourceTitle;

	return (
		<section aria-label="Review translation outputs" className="flex h-full min-h-0 flex-col">
			<header className="shrink-0 border-b px-2 py-1.5">
				<div className="flex items-center gap-1.5">
					<Button
						type="button"
						size="sm"
						variant="ghost"
						className="mr-auto h-7 shrink-0 px-1.5"
						onClick={onClose}
					>
						<ArrowLeft className="size-3.5" />
						Jobs
					</Button>
					{outputs && stagedStages.length > 0 && (
						<>
							<label htmlFor="review-staged-stage-select" className="sr-only">
								Staged stage
							</label>
							<select
								id="review-staged-stage-select"
								aria-label="Staged stage"
								className="h-7 min-w-0 max-w-48 rounded-md border bg-background px-2 text-xs"
								value={activeStageId ?? ""}
								onChange={(event) => {
									selectStage(event.target.value);
								}}
							>
								{stagedStages.map((stage) => (
									<option key={stage.stageId} value={stage.stageId}>
										Stage {stage.stageNum}: {stage.action.replaceAll("_", " ")}{" "}
										({stage.stagedChapterCount})
									</option>
								))}
							</select>
						</>
					)}
					{unstagedBatches.length > 0 && (
						<Button
							type="button"
							size="icon-sm"
							variant="ghost"
							className="shrink-0"
							aria-label={unstagedButtonLabel}
							title={unstagedButtonLabel}
							onClick={() => setUnstagedDialogOpen(true)}
						>
							{failedBatches.length > 0 ? (
								<TriangleAlert className="size-3.5 text-amber-600 dark:text-amber-400" />
							) : (
								<Info className="size-3.5 text-muted-foreground" />
							)}
						</Button>
					)}
					<Button
						type="button"
						size="icon-sm"
						variant={scrollSynced ? "secondary" : "ghost"}
						className="shrink-0"
						aria-label={scrollSynced ? "Detach scroll sync" : "Sync scroll with source"}
						aria-pressed={scrollSynced}
						title={
							scrollSynced
								? "Scroll locked with source (click to detach)"
								: "Scroll detached (click to sync with source)"
						}
						onClick={() => setScrollSynced((value) => !value)}
					>
						{scrollSynced ? (
							<Link2 className="size-3.5" />
						) : (
							<Unlink2 className="size-3.5" />
						)}
					</Button>
				</div>

				{outputs && activeChapter && sourceEditedSinceSnapshot && (
					<div className="mt-1 flex items-center justify-between gap-2 px-1 text-xs text-amber-700 dark:text-amber-300">
						<span>Source chapter changed since this job ran.</span>
						<Button
							type="button"
							size="sm"
							variant="link"
							className="h-auto shrink-0 p-0 text-xs text-amber-700 dark:text-amber-300"
							aria-pressed={showingSnapshot}
							onClick={() => setShowSnapshotSource((value) => !value)}
						>
							{showingSnapshot ? "Hide snapshot" : "View snapshot"}
						</Button>
					</div>
				)}
			</header>

			<div className="flex min-h-0 flex-1 flex-col overflow-hidden">
				{activeStageId === null && (
					<div className="p-4">
						<p className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
							No staged translated chapters are available for this job yet.
						</p>
					</div>
				)}

				{activeStageId !== null && !outputs && !outputsError && (
					<LoadingState label="Loading staged outputs…" className="flex-1 p-4" />
				)}

				{outputsError && (
					<div className="space-y-2 p-4">
						<p role="alert" className="text-sm text-destructive">
							{outputsError}
						</p>
						{!outputs && (
							<Button
								size="sm"
								variant="outline"
								onClick={() => {
									setOutputsError(null);
									void loadOutputs(activeStageId);
								}}
							>
								Retry loading
							</Button>
						)}
					</div>
				)}

				{outputs && items.length === 0 && (
					<div className="p-4">
						<div className="space-y-2 rounded-lg border border-dashed p-6 text-center">
							<p className="text-sm text-muted-foreground">
								{unstagedBatches.length > 0
									? "No staged translated chapters are available for this stage yet."
									: "No staged translated chapters are available for this job yet."}
							</p>
							{(previousStagedStage !== null || failedBatches.length > 0) && (
								<div className="flex flex-wrap items-center justify-center gap-2">
									{previousStagedStage !== null && (
										<Button
											type="button"
											size="sm"
											variant="secondary"
											onClick={() => selectStage(previousStagedStage.stageId)}
										>
											Go to Stage {previousStagedStage.stageNum}
										</Button>
									)}
									{failedBatches.length > 0 && (
										<Button
											type="button"
											size="sm"
											variant="outline"
											onClick={() => setUnstagedDialogOpen(true)}
										>
											Show errors
										</Button>
									)}
								</div>
							)}
						</div>
					</div>
				)}

				{outputs && items.length > 0 && activeChapter === null && (
					<div className="p-4">
						<div className="space-y-2 rounded-lg border border-dashed p-6 text-center">
							<p className="text-sm text-muted-foreground">
								{currentChapterUnstaged?.batch.status === "failed"
									? `Ch. ${currentChapterUnstaged.chapter.chapterNum} failed in Batch ${currentChapterUnstaged.batch.batchNum + 1}.`
									: currentChapterUnstaged
										? `Ch. ${currentChapterUnstaged.chapter.chapterNum} is ${currentChapterUnstaged.batch.status} in Batch ${currentChapterUnstaged.batch.batchNum + 1}.`
										: currentChapterId === null
											? "Select a chapter to preview its translation."
											: "Current editor chapter does not have a staged translation in this job yet."}
							</p>
							{currentChapterUnstaged?.batch.error && (
								<p className="text-xs wrap-break-word text-destructive">
									{currentChapterUnstaged.batch.error}
								</p>
							)}
							{(!currentChapterUnstaged ||
								previousStagedStage !== null ||
								currentChapterUnstaged.batch.status === "failed") && (
								<div className="flex flex-wrap items-center justify-center gap-2">
									{currentChapterUnstaged && previousStagedStage !== null && (
										<Button
											type="button"
											size="sm"
											variant="secondary"
											onClick={() => selectStage(previousStagedStage.stageId)}
										>
											Go to Stage {previousStagedStage.stageNum}
										</Button>
									)}
									{currentChapterUnstaged?.batch.status === "failed" && (
										<Button
											type="button"
											size="sm"
											variant="outline"
											onClick={() => setUnstagedDialogOpen(true)}
										>
											Show errors
										</Button>
									)}
									{!currentChapterUnstaged && (
										<Button
											type="button"
											size="sm"
											variant="outline"
											onClick={() => selectChapter(items[0].chapterId)}
										>
											Go to Ch. {items[0].chapterNum}
										</Button>
									)}
								</div>
							)}
						</div>
					</div>
				)}

				{outputs && activeChapter && detailState?.status === "loading" && (
					<LoadingState label="Loading chapter preview…" className="flex-1 p-4" />
				)}

				{outputs && activeChapter && detailState?.status === "error" && (
					<p role="alert" className="p-4 text-sm text-destructive">
						{detailState.message}
					</p>
				)}

				{outputs && activeChapter && detailState?.status === "ready" && (
					<div className="flex min-h-0 flex-1 flex-col divide-y overflow-hidden">
						{showingSnapshot && (
							<div className="flex min-h-0 flex-1 flex-col overflow-hidden">
								<div className="shrink-0 bg-muted/30 px-3 py-1 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
									Source snapshot
								</div>
								<div
									ref={snapshotScrollRef}
									data-testid="review-source-scroll"
									className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 py-2.5 font-reading text-base leading-relaxed whitespace-pre-wrap contain-content"
								>
									{detailState.data.sourceText}
								</div>
							</div>
						)}
						<div className="flex min-h-0 flex-1 flex-col overflow-hidden">
							{showingSnapshot && (
								<div className="shrink-0 bg-muted/30 px-3 py-1 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
									Translated
								</div>
							)}
							<div
								ref={translatedScrollRef}
								data-testid="review-translated-scroll"
								className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 py-3 text-base leading-relaxed contain-content"
							>
								<div className="mb-3 flex items-baseline justify-between gap-2 border-b pb-2 text-xs text-muted-foreground">
									<div className="min-w-0">
										<div className="flex flex-wrap items-center gap-1.5 font-medium text-foreground">
											<span>
												Ch. {activeChapter.chapterNum}
												{activeHeadingTitle
													? `: ${activeHeadingTitle}`
													: ""}
											</span>
											{activeAcceptedInTarget && (
												<span className="rounded-full bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700 dark:text-emerald-300">
													Accepted
												</span>
											)}
											{activeTitleUntranslated && (
												<span className="rounded-full bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-700 dark:text-amber-300">
													Title not translated
												</span>
											)}
										</div>
										{activeTranslatedTitle &&
											activeSourceTitle &&
											activeTranslatedTitle !== activeSourceTitle && (
												<div className="mt-0.5 truncate text-[11px] text-muted-foreground">
													Source: {activeSourceTitle}
												</div>
											)}
									</div>
									<span className="shrink-0 tabular-nums">
										Batch {activeChapter.batchNum + 1} · {activeIndex + 1} /{" "}
										{items.length}
										{expectedChapterCount > items.length
											? ` (${expectedChapterCount} total)`
											: ""}
									</span>
								</div>
								<div className="font-reading whitespace-pre-wrap">
									{detailState.data.translatedText}
								</div>
							</div>
						</div>
					</div>
				)}
			</div>

			{outputs && (items.length > 0 || acceptDialogOpen) && (
				<footer
					aria-label="Review navigation and accept"
					className="shrink-0 border-t bg-muted/20 px-2 py-1.5"
				>
					<div className="flex items-center gap-1">
						<Button
							type="button"
							size="icon-sm"
							variant="ghost"
							aria-label="Previous staged chapter"
							disabled={activeIndex <= 0}
							onClick={() => {
								if (activeIndex > 0) {
									selectChapter(items[activeIndex - 1].chapterId);
								}
							}}
						>
							<ChevronLeft className="size-4" />
						</Button>
						<label htmlFor="review-staged-chapter-select" className="sr-only">
							Staged chapter
						</label>
						<select
							id="review-staged-chapter-select"
							className="h-8 min-w-0 flex-1 rounded-md border bg-background px-2 text-xs"
							value={activeChapter?.chapterId ?? ""}
							onChange={(event) => {
								if (event.target.value) selectChapter(event.target.value);
							}}
						>
							{activeChapter === null && (
								<option value="" disabled>
									Select staged chapter…
								</option>
							)}
							{items.map((item) => {
								const acceptedIds = item.acceptedNovelIds ?? [];
								const isAccepted =
									activeTargetNovelId !== ""
										? acceptedIds.includes(activeTargetNovelId)
										: acceptedIds.length > 0;
								const titleUntranslated =
									!item.translatedTitle && item.chapterTitle !== "";
								const displayTitle = item.translatedTitle ?? item.chapterTitle;
								const titlePart = displayTitle ? `: ${displayTitle}` : "";
								const untranslatedLabel = titleUntranslated
									? " (untranslated title)"
									: "";
								const acceptedLabel = isAccepted
									? " (accepted)"
									: acceptedIds.length > 0
										? " (accepted in another novel)"
										: "";
								return (
									<option key={item.chapterId} value={item.chapterId}>
										Ch. {item.chapterNum}
										{titlePart}
										{untranslatedLabel}
										{acceptedLabel}
									</option>
								);
							})}
						</select>
						<Button
							type="button"
							size="icon-sm"
							variant="ghost"
							aria-label="Next staged chapter"
							disabled={activeIndex < 0 || activeIndex >= items.length - 1}
							onClick={() => {
								if (activeIndex >= 0 && activeIndex < items.length - 1) {
									selectChapter(items[activeIndex + 1].chapterId);
								}
							}}
						>
							<ChevronRight className="size-4" />
						</Button>
						<Button
							type="button"
							size="sm"
							disabled={items.length === 0}
							onClick={() => setAcceptDialogOpen(true)}
						>
							Accept
						</Button>
					</div>

					<AcceptTranslationDialog
						open={acceptDialogOpen}
						onOpenChange={setAcceptDialogOpen}
						jobId={jobId}
						stages={stagedStages}
						activeStageId={activeStageId ?? outputs.selectedStageId}
						stageLoading={
							activeStageId !== null && outputs.selectedStageId !== activeStageId
						}
						onSelectStage={selectStage}
						activeChapter={activeChapter}
						items={items}
						unstagedBatches={unstagedBatches}
						targetNovels={targetNovels}
						activeTargetNovelId={activeTargetNovelId}
						onSelectTargetNovelId={setSelectedTargetNovelId}
						onNovelCreated={(novel) => {
							setCreatedNovels((prev) => [...prev, novel]);
							setSelectedTargetNovelId(novel.novelId);
						}}
						sourceWorkId={sourceWorkId}
						preferredLanguage={preferredLanguage}
						onAccepted={(targetNovelId) => {
							setSelectedTargetNovelId(targetNovelId);
							void loadOutputs(activeStageId);
							onAccepted();
						}}
					/>
				</footer>
			)}

			{outputs && (
				<UnstagedChaptersDialog
					open={unstagedDialogOpen}
					onOpenChange={setUnstagedDialogOpen}
					jobId={jobId}
					selectedStageNum={selectedStageNum}
					activeBatchId={activeChapter?.batchId ?? null}
					unstagedBatches={unstagedBatches}
					onSelectChapter={selectChapter}
					onRetried={() => {
						void loadOutputs(activeStageId);
						onRetried();
					}}
				/>
			)}
		</section>
	);
}
