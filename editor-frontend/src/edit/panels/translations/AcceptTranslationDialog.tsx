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
	TranslationTargetNovel,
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

function parseScopeMode(value: string): ScopeMode {
	if (value === "job" || value === "batch" || value === "range") return value;
	return "chapter";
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
	activeStageId,
	activeChapter,
	items,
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
	activeStageId: string | null;
	activeChapter: TranslationOutputChapterSummary;
	items: readonly TranslationOutputChapterSummary[];
	targetNovels: readonly TranslationTargetNovel[];
	activeTargetNovelId: string;
	onSelectTargetNovelId: (novelId: string) => void;
	onNovelCreated: (novel: TranslationTargetNovel) => void;
	sourceWorkId: string | null;
	preferredLanguage: string | null;
	onAccepted: (targetNovelId: string) => void;
}) {
	const [showCreateNovel, setShowCreateNovel] = useState(false);
	const [scopeMode, setScopeMode] = useState<ScopeMode>("chapter");
	const [selectedBatchId, setSelectedBatchId] = useState<string | null>(null);
	const [rangeStartInput, setRangeStartInput] = useState<string | null>(null);
	const [rangeEndInput, setRangeEndInput] = useState<string | null>(null);
	const [onExisting, setOnExisting] = useState<TranslationAcceptRequestOnExisting>(
		TranslationAcceptRequestOnExisting.skip,
	);

	const [accepting, setAccepting] = useState(false);
	const acceptingRef = useRef(false);
	const [acceptStatus, setAcceptStatus] = useState<string | null>(null);
	const [acceptError, setAcceptError] = useState<string | null>(null);

	const batches = useMemo(() => {
		const map = new Map<string, { batchId: string; batchNum: number; count: number }>();
		for (const item of items) {
			const existing = map.get(item.batchId);
			if (existing) {
				existing.count += 1;
			} else {
				map.set(item.batchId, {
					batchId: item.batchId,
					batchNum: item.batchNum,
					count: 1,
				});
			}
		}
		return Array.from(map.values()).sort((a, b) => a.batchNum - b.batchNum);
	}, [items]);

	const activeBatchId = useMemo(() => {
		if (selectedBatchId && batches.some((batch) => batch.batchId === selectedBatchId)) {
			return selectedBatchId;
		}
		if (batches.some((batch) => batch.batchId === activeChapter.batchId)) {
			return activeChapter.batchId;
		}
		return batches[0]?.batchId ?? "";
	}, [selectedBatchId, activeChapter, batches]);

	const activeBatch = batches.find((batch) => batch.batchId === activeBatchId) ?? null;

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

	const rangeStartValue = rangeStartInput ?? String(chapterBounds.min);
	const rangeEndValue = rangeEndInput ?? String(chapterBounds.max);
	const parsedRange = parseChapterRange(rangeStartValue, rangeEndValue);

	function handleOpenChange(nextOpen: boolean) {
		if (!nextOpen) {
			setShowCreateNovel(false);
			setScopeMode("chapter");
			setAcceptStatus(null);
			setAcceptError(null);
		}
		onOpenChange(nextOpen);
	}

	async function runAccept(scope: TranslationAcceptScope) {
		if (acceptingRef.current || !activeTargetNovelId) return;
		acceptingRef.current = true;
		setAccepting(true);
		setAcceptError(null);
		setAcceptStatus(null);
		const payload: TranslationAcceptRequest = {
			targetNovelId: activeTargetNovelId,
			scope,
			...(activeStageId ? { stageId: activeStageId } : {}),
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
		if (scopeMode === "chapter") {
			void runAccept({
				mode: TranslationAcceptRangeScopeMode.range,
				startChapterNum: activeChapter.chapterNum,
				endChapterNum: activeChapter.chapterNum,
			});
			return;
		}
		if (scopeMode === "job") {
			void runAccept({ mode: TranslationAcceptJobScopeMode.job });
			return;
		}
		if (scopeMode === "batch") {
			if (!activeBatchId) return;
			void runAccept({
				mode: TranslationAcceptBatchScopeMode.batch,
				batchId: activeBatchId,
			});
			return;
		}
		if (!parsedRange) return;
		void runAccept({
			mode: TranslationAcceptRangeScopeMode.range,
			startChapterNum: parsedRange.start,
			endChapterNum: parsedRange.end,
		});
	}

	const acceptDisabled =
		accepting ||
		!activeTargetNovelId ||
		items.length === 0 ||
		(scopeMode === "batch" && !activeBatchId) ||
		(scopeMode === "range" && parsedRange === null);

	const submitLabel = accepting
		? "Accepting…"
		: scopeMode === "chapter"
			? `Accept Ch. ${activeChapter.chapterNum}`
			: "Accept chapters";

	return (
		<Dialog open={open} onOpenChange={handleOpenChange}>
			<DialogContent className="sm:max-w-lg">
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
								value={scopeMode}
								onChange={(event) =>
									setScopeMode(parseScopeMode(event.target.value))
								}
								disabled={accepting}
							>
								<option value="chapter">
									Current chapter (Ch. {activeChapter.chapterNum})
								</option>
								<option value="job">Whole job ({items.length} staged)</option>
								<option value="batch">
									Batch {activeBatch ? activeBatch.batchNum + 1 : 1}
								</option>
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

					{scopeMode === "batch" && (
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
								value={activeBatchId}
								onChange={(event) => setSelectedBatchId(event.target.value)}
								disabled={accepting}
							>
								{batches.map((batch) => (
									<option key={batch.batchId} value={batch.batchId}>
										Batch {batch.batchNum + 1} ({batch.count} ch.)
									</option>
								))}
							</select>
						</div>
					)}

					{scopeMode === "range" && (
						<div className="grid grid-cols-2 gap-3">
							<div className="space-y-1">
								<label htmlFor="review-range-start" className="text-xs font-medium">
									Start chapter
								</label>
								<Input
									id="review-range-start"
									type="number"
									min={0}
									value={rangeStartValue}
									onChange={(event) => setRangeStartInput(event.target.value)}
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
									value={rangeEndValue}
									onChange={(event) => setRangeEndInput(event.target.value)}
									disabled={accepting}
								/>
							</div>
						</div>
					)}

					{scopeMode === "range" && parsedRange === null && (
						<p role="alert" className="text-xs text-destructive">
							Enter a valid non-negative chapter range where start is less than or
							equal to end.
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
