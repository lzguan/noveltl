import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, ChevronLeft, ChevronRight, Link2, Unlink2 } from "lucide-react";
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

function findTargetLanguage(stages: readonly TranslationStageRead[]): string | null {
	for (let index = stages.length - 1; index >= 0; index -= 1) {
		const stage = stages[index];
		if (stage.action !== "translate") continue;
		const raw = stage.config.target_language ?? stage.config.targetLanguage;
		if (typeof raw === "string" && raw.trim().length > 0) return raw.trim();
	}
	return null;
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
}: {
	jobId: string;
	stages: TranslationStageRead[];
	sourceWorkId: string | null;
	currentChapterId: string | null;
	currentChapterContentId?: string | null;
	editorScrollElement?: HTMLElement | null;
	onSelectChapter: (chapterId: string) => void;
	onClose: () => void;
	onAccepted?: () => void;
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

	const [createdNovels, setCreatedNovels] = useState<TranslationTargetNovel[]>([]);
	const [selectedTargetNovelId, setSelectedTargetNovelId] = useState<string | null>(null);

	const translatedScrollRef = useRef<HTMLDivElement | null>(null);
	const snapshotScrollRef = useRef<HTMLDivElement | null>(null);
	const outputsRequest = useLatestRequest();
	const detailRequest = useLatestRequest();

	function loadOutputs(stageId: string | null) {
		return outputsRequest.run(async (signal) => {
			try {
				const response = await listOutputsTranslationJobsJobIdOutputsGet(
					jobId,
					stageId ? { stageId } : undefined,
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

	useLoadEffect(() => loadOutputs(selectedStageId));

	const stagedStages = useMemo(() => outputs?.stages ?? [], [outputs]);
	const activeStageId = selectedStageId ?? outputs?.selectedStageId ?? null;
	const items = useMemo(() => outputs?.items ?? [], [outputs]);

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
		return items[0];
	}, [items, manualChapterId, currentChapterId]);

	const activeIndex = activeChapter
		? items.findIndex((item) => item.chapterId === activeChapter.chapterId)
		: -1;
	const activeChapterId = activeChapter?.chapterId ?? null;

	const detailKey = activeChapterId !== null ? `${activeStageId ?? ""}:${activeChapterId}` : null;

	useEffect(() => {
		if (activeChapterId === null || detailKey === null) return;
		void detailRequest.run(async (signal) => {
			try {
				const response = await readOutputTranslationJobsJobIdOutputsChapterIdGet(
					jobId,
					activeChapterId,
					activeStageId ? { stageId: activeStageId } : undefined,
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
			outputs?.lastTargetNovelId &&
			targetNovels.some((novel) => novel.novelId === outputs.lastTargetNovelId)
		) {
			return outputs.lastTargetNovelId;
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
									const nextStageId = event.target.value;
									setSelectedStageId(nextStageId);
									void loadOutputs(nextStageId);
								}}
							>
								{stagedStages.map((stage) => (
									<option key={stage.stageId} value={stage.stageId}>
										Stage {stage.stageNum}: {stage.action.replaceAll("_", " ")}{" "}
										({stage.chapterCount})
									</option>
								))}
							</select>
						</>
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
				{!outputs && !outputsError && (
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
									void loadOutputs(selectedStageId);
								}}
							>
								Retry loading
							</Button>
						)}
					</div>
				)}

				{outputs && items.length === 0 && (
					<div className="p-4">
						<p className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
							No staged translated chapters are available for this job yet.
						</p>
					</div>
				)}

				{outputs && items.length > 0 && activeChapter === null && (
					<div className="p-4">
						<div className="space-y-2 rounded-lg border border-dashed p-6 text-center">
							<p className="text-sm text-muted-foreground">
								Current editor chapter does not have a staged translation in this
								job yet.
							</p>
							<Button
								type="button"
								size="sm"
								variant="outline"
								onClick={() => selectChapter(items[0].chapterId)}
							>
								Go to Ch. {items[0].chapterNum}
							</Button>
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

			{outputs && items.length > 0 && (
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
							disabled={activeChapter === null}
							onClick={() => setAcceptDialogOpen(true)}
						>
							Accept
						</Button>
					</div>

					{activeChapter !== null && (
						<AcceptTranslationDialog
							open={acceptDialogOpen}
							onOpenChange={setAcceptDialogOpen}
							jobId={jobId}
							activeStageId={activeStageId}
							activeChapter={activeChapter}
							items={items}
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
								void loadOutputs(selectedStageId);
								onAccepted?.();
							}}
						/>
					)}
				</footer>
			)}
		</section>
	);
}
