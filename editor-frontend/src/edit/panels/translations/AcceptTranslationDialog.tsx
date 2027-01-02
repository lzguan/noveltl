import { useMemo, useRef, useState } from "react";
import { Plus } from "lucide-react";
import { createNovelNovelsPost } from "@/api/endpoints/default/default";
import { acceptOutputsTranslationJobsJobIdAcceptPost } from "@/api/endpoints/translations/translations";
import {
	NovelType,
	TranslationAcceptBatchScopeMode,
	TranslationAcceptJobScopeMode,
	TranslationAcceptRangeScopeMode,
	TranslationAcceptRequestOnExisting,
} from "@/api/models";
import type {
	Language,
	TranslationAcceptRequest,
	TranslationAcceptScope,
	TranslationOutputChapterSummary,
	TranslationStagedStage,
	TranslationTargetNovel,
	TranslationUnstagedBatchSummary,
} from "@/api/models";
import { Button } from "@/components/ui/button";
import {
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useLanguages } from "@/languages/LanguagesContext";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";

type ScopeMode = "chapter" | "job" | "batch" | "range";

type ScopeDraft =
	| { mode: "chapter" }
	| { mode: "job" }
	| { mode: "batch"; batchId: string | null }
	| { mode: "range"; start: string | null; end: string | null };

type ResolvedScope =
	| {
			mode: "chapter";
			chapterNum: number;
			payload: TranslationAcceptScope;
			omittedCount: number;
	  }
	| {
			mode: "job";
			payload: TranslationAcceptScope;
			omittedCount: number;
	  }
	| {
			mode: "batch";
			batchId: string;
			payload: TranslationAcceptScope | null;
			omittedCount: number;
	  }
	| {
			mode: "range";
			start: string;
			end: string;
			payload: TranslationAcceptScope | null;
			omittedCount: number;
	  };

function parseScopeMode(value: string): ScopeMode {
	if (value === "job" || value === "batch" || value === "range") return value;
	return "chapter";
}

function useAcceptScope({
	activeChapter,
	items,
	unstagedBatches,
}: {
	activeChapter: TranslationOutputChapterSummary | null;
	items: readonly TranslationOutputChapterSummary[];
	unstagedBatches: readonly TranslationUnstagedBatchSummary[];
}) {
	const [draft, setDraft] = useState<ScopeDraft>({ mode: "chapter" });

	const batches = useMemo(() => {
		const unstagedByBatch = new Map(
			unstagedBatches.map((batch) => [batch.batchId, batch.chapters.length]),
		);
		const map = new Map<
			string,
			{ batchId: string; batchNum: number; count: number; unstagedCount: number }
		>();
		for (const item of items) {
			const existing = map.get(item.batchId);
			if (existing) {
				existing.count += 1;
			} else {
				map.set(item.batchId, {
					batchId: item.batchId,
					batchNum: item.batchNum,
					count: 1,
					unstagedCount: unstagedByBatch.get(item.batchId) ?? 0,
				});
			}
		}
		return Array.from(map.values()).sort((a, b) => a.batchNum - b.batchNum);
	}, [items, unstagedBatches]);

	const defaultBatch =
		(activeChapter ? batches.find((batch) => batch.batchId === activeChapter.batchId) : null) ??
		batches[0] ??
		null;

	const chapterBounds = useMemo(() => {
		if (items.length === 0) return { min: 0, max: 0 };
		let min = items[0].chapterNum;
		let max = items[0].chapterNum;
		for (const item of items) {
			if (item.chapterNum < min) min = item.chapterNum;
			if (item.chapterNum > max) max = item.chapterNum;
		}
		return { min, max };
	}, [items]);

	const scope: ResolvedScope = (() => {
		if (draft.mode === "chapter" && activeChapter !== null) {
			return {
				mode: "chapter",
				chapterNum: activeChapter.chapterNum,
				payload: {
					mode: TranslationAcceptRangeScopeMode.range,
					startChapterNum: activeChapter.chapterNum,
					endChapterNum: activeChapter.chapterNum,
				},
				omittedCount: 0,
			};
		}
		if (draft.mode === "batch") {
			const selectedBatch =
				(draft.batchId ? batches.find((batch) => batch.batchId === draft.batchId) : null) ??
				defaultBatch;
			const batchId = selectedBatch?.batchId ?? "";
			return {
				mode: "batch",
				batchId,
				payload: batchId ? { mode: TranslationAcceptBatchScopeMode.batch, batchId } : null,
				omittedCount:
					unstagedBatches.find((batch) => batch.batchId === batchId)?.chapters.length ??
					0,
			};
		}
		if (draft.mode === "range") {
			const start = draft.start ?? String(chapterBounds.min);
			const end = draft.end ?? String(chapterBounds.max);
			const parsed = parseChapterRange(start, end);
			let omittedCount = 0;
			if (parsed) {
				for (const batch of unstagedBatches) {
					for (const chapter of batch.chapters) {
						if (
							chapter.chapterNum >= parsed.start &&
							chapter.chapterNum <= parsed.end
						) {
							omittedCount += 1;
						}
					}
				}
			}
			return {
				mode: "range",
				start,
				end,
				payload: parsed
					? {
							mode: TranslationAcceptRangeScopeMode.range,
							startChapterNum: parsed.start,
							endChapterNum: parsed.end,
						}
					: null,
				omittedCount,
			};
		}
		return {
			mode: "job",
			payload: { mode: TranslationAcceptJobScopeMode.job },
			omittedCount: unstagedBatches.reduce((sum, batch) => sum + batch.chapters.length, 0),
		};
	})();

	const activeBatchNum =
		(scope.mode === "batch"
			? batches.find((batch) => batch.batchId === scope.batchId)?.batchNum
			: defaultBatch?.batchNum) ?? 0;

	function setMode(mode: ScopeMode) {
		if (mode === "chapter") setDraft({ mode: "chapter" });
		else if (mode === "job") setDraft({ mode: "job" });
		else if (mode === "batch") setDraft({ mode: "batch", batchId: null });
		else setDraft({ mode: "range", start: null, end: null });
	}

	function setBatchId(batchId: string) {
		setDraft({ mode: "batch", batchId });
	}

	function setRangeStart(start: string) {
		setDraft((prev) => ({
			mode: "range",
			start,
			end: prev.mode === "range" ? prev.end : null,
		}));
	}

	function setRangeEnd(end: string) {
		setDraft((prev) => ({
			mode: "range",
			start: prev.mode === "range" ? prev.start : null,
			end,
		}));
	}

	function reset() {
		setDraft({ mode: "chapter" });
	}

	return {
		scope,
		batches,
		activeBatchNum,
		setMode,
		setBatchId,
		setRangeStart,
		setRangeEnd,
		reset,
	};
}

function parseOnExisting(value: string): TranslationAcceptRequestOnExisting {
	return value === TranslationAcceptRequestOnExisting.overwrite
		? TranslationAcceptRequestOnExisting.overwrite
		: TranslationAcceptRequestOnExisting.skip;
}

function findMatchingLanguageCode(
	languages: readonly Language[],
	preferred: string | null,
): string | null {
	if (!preferred) return null;
	const needle = preferred.trim().toLowerCase();
	if (!needle) return null;
	const byCode = languages.find((language) => language.languageCode.toLowerCase() === needle);
	if (byCode) return byCode.languageCode;
	const byName = languages.find((language) => language.languageName.toLowerCase() === needle);
	if (byName) return byName.languageCode;
	return null;
}

function parseChapterRange(
	startRaw: string,
	endRaw: string,
): { start: number; end: number } | null {
	const startText = startRaw.trim();
	const endText = endRaw.trim();
	if (!/^\d+$/.test(startText) || !/^\d+$/.test(endText)) return null;
	const start = Number(startText);
	const end = Number(endText);
	if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start > end) return null;
	return { start, end };
}

function NewTranslatedNovelForm({
	sourceWorkId,
	preferredLanguage,
	onCreated,
	onCancel,
}: {
	sourceWorkId: string;
	preferredLanguage: string | null;
	onCreated: (novel: TranslationTargetNovel) => void;
	onCancel: () => void;
}) {
	const { languages: languagesState, reloadLanguages } = useLanguages();
	const [title, setTitle] = useState("");
	const [author, setAuthor] = useState("");
	const [description, setDescription] = useState("");
	const [selectedLanguage, setSelectedLanguage] = useState<string | null>(null);
	const [submitting, setSubmitting] = useState(false);
	const [submitError, setSubmitError] = useState<string | null>(null);

	const languages = languagesState.status === "ready" ? languagesState.data : [];
	const matchedLanguage = findMatchingLanguageCode(languages, preferredLanguage);
	const effectiveLanguageCode =
		selectedLanguage ?? matchedLanguage ?? languages[0]?.languageCode ?? "";

	async function handleSubmit(event: React.SubmitEvent<HTMLFormElement>) {
		event.preventDefault();
		const trimmedTitle = title.trim();
		if (!trimmedTitle) {
			setSubmitError("Title is required.");
			return;
		}
		if (!effectiveLanguageCode) {
			setSubmitError("Language is required.");
			return;
		}
		setSubmitting(true);
		setSubmitError(null);
		try {
			const response = await createNovelNovelsPost({
				novelTitle: trimmedTitle,
				languageCode: effectiveLanguageCode,
				novelAuthor: author.trim() || null,
				novelDescription: description.trim() || null,
				novelType: NovelType.translation,
				sourceWorkId,
			});
			if (response.status !== 200) {
				setSubmitError(
					apiErrorMessage(response.data, "Could not create translated novel."),
				);
				return;
			}
			onCreated({
				novelId: response.data.novelId,
				novelTitle: response.data.novelTitle,
				languageCode: response.data.languageCode,
				novelType: response.data.novelType,
			});
		} catch (error: unknown) {
			setSubmitError(requestErrorMessage(error));
		} finally {
			setSubmitting(false);
		}
	}

	return (
		<form
			onSubmit={(event) => {
				void handleSubmit(event);
			}}
			className="space-y-2.5 rounded-md border bg-muted/20 p-3"
		>
			<div className="space-y-2">
				<div className="space-y-1">
					<label htmlFor="new-translated-novel-title" className="text-xs font-medium">
						Title
					</label>
					<Input
						id="new-translated-novel-title"
						value={title}
						onChange={(event) => setTitle(event.target.value)}
						placeholder="Translated novel title"
						maxLength={255}
						disabled={submitting}
						required
					/>
				</div>
				<div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
					<div className="space-y-1">
						<label
							htmlFor="new-translated-novel-language"
							className="text-xs font-medium"
						>
							Language
						</label>
						<select
							id="new-translated-novel-language"
							className="h-9 w-full rounded-md border bg-background px-2 text-sm"
							value={effectiveLanguageCode}
							onChange={(event) => setSelectedLanguage(event.target.value)}
							disabled={submitting || languagesState.status !== "ready"}
						>
							{languagesState.status === "loading" && (
								<option value="">Loading languages…</option>
							)}
							{languagesState.status === "error" && (
								<option value="">Languages unavailable</option>
							)}
							{languages.map((language) => (
								<option key={language.languageCode} value={language.languageCode}>
									{language.languageName} ({language.languageCode})
								</option>
							))}
						</select>
					</div>
					<div className="space-y-1">
						<label
							htmlFor="new-translated-novel-author"
							className="text-xs font-medium"
						>
							Author (optional)
						</label>
						<Input
							id="new-translated-novel-author"
							value={author}
							onChange={(event) => setAuthor(event.target.value)}
							placeholder="Author or translator"
							maxLength={31}
							disabled={submitting}
						/>
					</div>
				</div>
				<div className="space-y-1">
					<label
						htmlFor="new-translated-novel-description"
						className="text-xs font-medium"
					>
						Description (optional)
					</label>
					<Textarea
						id="new-translated-novel-description"
						className="field-sizing-fixed h-24 resize-none overflow-y-auto"
						value={description}
						onChange={(event) => setDescription(event.target.value)}
						placeholder="Translated synopsis"
						rows={3}
						disabled={submitting}
					/>
				</div>
			</div>
			{languagesState.status === "error" && (
				<p role="alert" className="text-xs text-destructive">
					{languagesState.message}{" "}
					<Button
						type="button"
						variant="link"
						size="sm"
						className="h-auto p-0 text-xs"
						onClick={() => void reloadLanguages()}
					>
						Retry
					</Button>
				</p>
			)}
			{submitError && (
				<p role="alert" className="text-xs text-destructive">
					{submitError}
				</p>
			)}
			<div className="flex items-center justify-end gap-2">
				<Button
					type="button"
					size="sm"
					variant="ghost"
					disabled={submitting}
					onClick={onCancel}
				>
					Cancel
				</Button>
				<Button
					type="submit"
					size="sm"
					disabled={
						submitting ||
						languagesState.status !== "ready" ||
						title.trim().length === 0 ||
						!effectiveLanguageCode
					}
				>
					{submitting ? "Creating…" : "Create novel"}
				</Button>
			</div>
		</form>
	);
}

export function AcceptTranslationDialog({
	open,
	onOpenChange,
	jobId,
	stages,
	activeStageId,
	stageLoading,
	onSelectStage,
	activeChapter,
	items,
	unstagedBatches,
	targetNovels,
	activeTargetNovelId,
	onSelectTargetNovelId,
	onNovelCreated,
	sourceWorkId,
	preferredLanguage,
	onAccepted,
}: {
	open: boolean;
	onOpenChange: (open: boolean) => void;
	jobId: string;
	stages: readonly TranslationStagedStage[];
	activeStageId: string;
	stageLoading: boolean;
	onSelectStage: (stageId: string) => void;
	activeChapter: TranslationOutputChapterSummary | null;
	items: readonly TranslationOutputChapterSummary[];
	unstagedBatches: readonly TranslationUnstagedBatchSummary[];
	targetNovels: readonly TranslationTargetNovel[];
	activeTargetNovelId: string;
	onSelectTargetNovelId: (novelId: string) => void;
	onNovelCreated: (novel: TranslationTargetNovel) => void;
	sourceWorkId: string | null;
	preferredLanguage: string | null;
	onAccepted: (targetNovelId: string) => void;
}) {
	const [showCreateNovel, setShowCreateNovel] = useState(false);
	const [onExisting, setOnExisting] = useState<TranslationAcceptRequestOnExisting>(
		TranslationAcceptRequestOnExisting.skip,
	);
	const {
		scope,
		batches,
		activeBatchNum,
		setMode,
		setBatchId,
		setRangeStart,
		setRangeEnd,
		reset: resetScope,
	} = useAcceptScope({ activeChapter, items, unstagedBatches });

	const [accepting, setAccepting] = useState(false);
	const acceptingRef = useRef(false);
	const [acceptStatus, setAcceptStatus] = useState<string | null>(null);
	const [acceptError, setAcceptError] = useState<string | null>(null);

	function handleOpenChange(nextOpen: boolean) {
		if (!nextOpen) {
			setShowCreateNovel(false);
			resetScope();
			setAcceptStatus(null);
			setAcceptError(null);
		}
		onOpenChange(nextOpen);
	}

	async function runAccept(acceptScope: TranslationAcceptScope) {
		if (acceptingRef.current || !activeTargetNovelId) return;
		acceptingRef.current = true;
		setAccepting(true);
		setAcceptError(null);
		setAcceptStatus(null);
		const payload: TranslationAcceptRequest = {
			targetNovelId: activeTargetNovelId,
			scope: acceptScope,
			stageId: activeStageId,
			onExisting,
		};
		try {
			const response = await acceptOutputsTranslationJobsJobIdAcceptPost(jobId, payload);
			if (response.status !== 200) {
				setAcceptError(
					apiErrorMessage(response.data, "Could not accept translation outputs."),
				);
				return;
			}
			const result = response.data;
			setAcceptStatus(
				`Created ${result.createdChapters}, updated ${result.updatedChapters}, skipped ${result.skippedChapters}.`,
			);
			onAccepted(result.targetNovelId);
		} catch (error: unknown) {
			setAcceptError(requestErrorMessage(error));
		} finally {
			acceptingRef.current = false;
			setAccepting(false);
		}
	}

	function handleAccept() {
		if (scope.payload === null) return;
		void runAccept(scope.payload);
	}

	const acceptDisabled =
		accepting ||
		stageLoading ||
		!activeTargetNovelId ||
		items.length === 0 ||
		scope.payload === null;

	const submitLabel = accepting
		? "Accepting…"
		: stageLoading
			? "Loading stage…"
			: scope.mode === "chapter"
				? `Accept Ch. ${scope.chapterNum}`
				: "Accept chapters";

	return (
		<Dialog open={open} onOpenChange={handleOpenChange}>
			<DialogContent className="max-h-[calc(100vh-2rem)] overflow-y-auto sm:max-w-lg">
				<DialogHeader>
					<DialogTitle>Accept translation outputs</DialogTitle>
					<DialogDescription>
						Copy staged chapters into a translated novel.
					</DialogDescription>
				</DialogHeader>

				<div className="space-y-4">
					<div className="flex items-end gap-2">
						<div className="min-w-0 flex-1 space-y-1">
							<label
								htmlFor="review-target-novel-select"
								className="text-xs font-medium"
							>
								Target novel
							</label>
							<select
								id="review-target-novel-select"
								className="h-9 w-full rounded-md border bg-background px-2 text-sm"
								value={activeTargetNovelId}
								onChange={(event) => onSelectTargetNovelId(event.target.value)}
								disabled={accepting || targetNovels.length === 0}
							>
								{targetNovels.length === 0 && (
									<option value="">No target novels yet</option>
								)}
								{targetNovels.map((novel) => (
									<option key={novel.novelId} value={novel.novelId}>
										{novel.novelTitle} ({novel.languageCode})
									</option>
								))}
							</select>
						</div>
						<Button
							type="button"
							size="sm"
							variant="outline"
							aria-label="New translated novel"
							disabled={accepting || !sourceWorkId}
							onClick={() => setShowCreateNovel((isOpen) => !isOpen)}
						>
							<Plus className="size-3.5" />
							New
						</Button>
					</div>

					{showCreateNovel && sourceWorkId && (
						<NewTranslatedNovelForm
							sourceWorkId={sourceWorkId}
							preferredLanguage={preferredLanguage}
							onCreated={(novel) => {
								onNovelCreated(novel);
								setShowCreateNovel(false);
								setAcceptError(null);
								setAcceptStatus(`Created "${novel.novelTitle}".`);
							}}
							onCancel={() => setShowCreateNovel(false)}
						/>
					)}

					{stages.length > 1 && (
						<div className="space-y-1">
							<label
								htmlFor="review-accept-stage-select"
								className="text-xs font-medium"
							>
								Stage
							</label>
							<select
								id="review-accept-stage-select"
								className="h-9 w-full rounded-md border bg-background px-2 text-sm"
								value={activeStageId}
								onChange={(event) => {
									setAcceptStatus(null);
									setAcceptError(null);
									onSelectStage(event.target.value);
								}}
								disabled={accepting}
							>
								{stages.map((stage) => (
									<option key={stage.stageId} value={stage.stageId}>
										Stage {stage.stageNum}: {stage.action.replaceAll("_", " ")}{" "}
										({stage.stagedChapterCount})
									</option>
								))}
							</select>
						</div>
					)}

					<div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
						<div className="space-y-1">
							<label
								htmlFor="review-accept-scope-select"
								className="text-xs font-medium"
							>
								Scope
							</label>
							<select
								id="review-accept-scope-select"
								className="h-9 w-full rounded-md border bg-background px-2 text-sm"
								value={scope.mode}
								onChange={(event) => setMode(parseScopeMode(event.target.value))}
								disabled={accepting}
							>
								{activeChapter !== null && (
									<option value="chapter">
										Current chapter (Ch. {activeChapter.chapterNum})
									</option>
								)}
								<option value="job">Whole job ({items.length} staged)</option>
								<option value="batch">Batch {activeBatchNum + 1}</option>
								<option value="range">Range (start–end)</option>
							</select>
						</div>

						<div className="space-y-1">
							<label
								htmlFor="review-on-existing-select"
								className="text-xs font-medium"
							>
								Existing chapters
							</label>
							<select
								id="review-on-existing-select"
								className="h-9 w-full rounded-md border bg-background px-2 text-sm"
								value={onExisting}
								onChange={(event) =>
									setOnExisting(parseOnExisting(event.target.value))
								}
								disabled={accepting}
							>
								<option value={TranslationAcceptRequestOnExisting.skip}>
									Skip existing
								</option>
								<option value={TranslationAcceptRequestOnExisting.overwrite}>
									Overwrite as new version
								</option>
							</select>
						</div>
					</div>

					{scope.mode === "batch" && (
						<div className="space-y-1">
							<label
								htmlFor="review-accept-batch-select"
								className="text-xs font-medium"
							>
								Batch
							</label>
							<select
								id="review-accept-batch-select"
								className="h-9 w-full rounded-md border bg-background px-2 text-sm"
								value={scope.batchId}
								onChange={(event) => setBatchId(event.target.value)}
								disabled={accepting}
							>
								{batches.map((batch) => (
									<option key={batch.batchId} value={batch.batchId}>
										Batch {batch.batchNum + 1} (
										{batch.unstagedCount > 0
											? `${batch.count} / ${batch.count + batch.unstagedCount} staged`
											: `${batch.count} ch.`}
										)
									</option>
								))}
							</select>
						</div>
					)}

					{scope.mode === "range" && (
						<div className="grid grid-cols-2 gap-3">
							<div className="space-y-1">
								<label htmlFor="review-range-start" className="text-xs font-medium">
									Start chapter
								</label>
								<Input
									id="review-range-start"
									type="number"
									min={0}
									value={scope.start}
									onChange={(event) => setRangeStart(event.target.value)}
									disabled={accepting}
								/>
							</div>
							<div className="space-y-1">
								<label htmlFor="review-range-end" className="text-xs font-medium">
									End chapter
								</label>
								<Input
									id="review-range-end"
									type="number"
									min={0}
									value={scope.end}
									onChange={(event) => setRangeEnd(event.target.value)}
									disabled={accepting}
								/>
							</div>
						</div>
					)}

					{scope.mode === "range" && scope.payload === null && (
						<p role="alert" className="text-xs text-destructive">
							Enter a valid non-negative chapter range where start is less than or
							equal to end.
						</p>
					)}

					{scope.omittedCount > 0 && (
						<p className="rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 py-2 text-xs text-amber-800 dark:text-amber-200">
							{scope.omittedCount} {scope.omittedCount === 1 ? "chapter" : "chapters"}{" "}
							in this scope {scope.omittedCount === 1 ? "is" : "are"} not staged yet
							and will be omitted. You can accept{" "}
							{scope.omittedCount === 1 ? "it" : "them"} later after retrying.
						</p>
					)}

					{acceptStatus && (
						<p
							role="status"
							aria-live="polite"
							className="text-xs text-muted-foreground"
						>
							{acceptStatus}
						</p>
					)}
					{acceptError && (
						<p role="alert" className="text-xs text-destructive">
							{acceptError}
						</p>
					)}
				</div>

				<DialogFooter>
					<Button
						type="button"
						size="sm"
						variant="outline"
						disabled={accepting}
						onClick={() => handleOpenChange(false)}
					>
						{acceptStatus ? "Done" : "Cancel"}
					</Button>
					<Button
						type="button"
						size="sm"
						disabled={acceptDisabled}
						onClick={handleAccept}
					>
						{submitLabel}
					</Button>
				</DialogFooter>
			</DialogContent>
		</Dialog>
	);
}
