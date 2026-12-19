import type { GlossaryTermSummary, TermTranslationRead } from "@/api/models";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useLoadEffect } from "@/lib/hooks/useLoadEffect";
import { REVIEW_STATUS_BADGE_CLASS } from "@/memory/badges";
import { useTermMemories } from "@/memory/hooks/useTermMemories";
import { termKindLabel } from "@/memory/termKinds";
import { ArrowLeftIcon, PlusIcon, RefreshCwIcon } from "lucide-react";
import { useState } from "react";
import { GlossaryMemoryRow } from "./GlossaryMemoryRow";
import { GlossaryTermActionsMenu } from "./GlossaryTermActionsMenu";
import { PageNavigation } from "./PageNavigation";
import { TermTranslationEditor } from "./TermTranslationEditor";

export function GlossaryTermDetail({
	memoryGroupId,
	term,
	chapterId,
	chapterNum,
	memoryCreationDisabled,
	onBack,
	onAddMemory,
	reloadTerms,
	reloadTermsAfterDelete,
	onTranslationSaved,
	onTranslationDeleted,
}: {
	memoryGroupId: string;
	term: GlossaryTermSummary;
	chapterId: string | null;
	chapterNum: number | null;
	memoryCreationDisabled: boolean;
	onBack: () => void;
	onAddMemory: (term: GlossaryTermSummary) => void;
	reloadTerms: () => void;
	reloadTermsAfterDelete: () => void;
	onTranslationSaved: (translation: TermTranslationRead) => void;
	onTranslationDeleted: (termId: string) => void;
}) {
	const termMemories = useTermMemories(memoryGroupId, term.termId, chapterId);
	const [reviewError, setReviewError] = useState<string | null>(null);

	useLoadEffect(termMemories.loadMemories);

	function handleTranslationSaved(translation: TermTranslationRead) {
		onTranslationSaved(translation);
		termMemories.updateTermTranslation(translation.termId, translation);
	}

	function handleTranslationDeleted(termId: string) {
		onTranslationDeleted(termId);
		termMemories.updateTermTranslation(termId, null);
	}

	return (
		<div className="flex min-h-0 flex-1 flex-col">
			<div className="shrink-0 space-y-2 border-b border-primary/15 bg-primary/6 p-2">
				<div className="flex items-start gap-1">
					<Button
						variant="ghost"
						size="icon-sm"
						className="shrink-0 text-primary hover:bg-primary/10 hover:text-primary"
						aria-label="Back to glossary"
						title="Back to glossary"
						onClick={onBack}
					>
						<ArrowLeftIcon />
					</Button>
					<div className="min-w-0 flex-1 pt-0.5">
						<p className="wrap-break-word text-sm font-semibold">{term.term}</p>
						<div className="mt-1 flex flex-wrap items-center gap-1">
							<span className="text-xs text-muted-foreground">
								{term.associatedMemoryCount}{" "}
								{term.associatedMemoryCount === 1 ? "memory" : "memories"}
							</span>
							<Badge variant="secondary">{termKindLabel(term.termKind)}</Badge>
							<Badge
								variant="outline"
								className={REVIEW_STATUS_BADGE_CLASS[term.reviewStatus]}
							>
								{term.reviewStatus}
							</Badge>
						</div>
					</div>
					<Button
						variant="ghost"
						size="icon-sm"
						className="shrink-0"
						aria-label={`Refresh memories for ${term.term}`}
						title="Refresh associated memories"
						disabled={termMemories.memories.status === "loading"}
						onClick={termMemories.reloadMemories}
					>
						<RefreshCwIcon />
					</Button>
					<Button
						variant="ghost"
						size="icon-sm"
						className="shrink-0"
						aria-label={`Add memory for ${term.term}`}
						title={
							memoryCreationDisabled
								? "Create and save a chapter before creating a memory"
								: "Add memory"
						}
						disabled={memoryCreationDisabled}
						onClick={() => onAddMemory(term)}
					>
						<PlusIcon />
					</Button>
					<GlossaryTermActionsMenu
						memoryGroupId={memoryGroupId}
						term={term}
						reloadTerms={reloadTerms}
						reloadTermsAfterDelete={reloadTermsAfterDelete}
						onReviewError={setReviewError}
					/>
				</div>

				{reviewError !== null && (
					<p role="alert" className="text-xs text-destructive">
						{reviewError}
					</p>
				)}
			</div>

			<div className="shrink-0 border-b border-l-2 border-l-primary/40 bg-card px-3 py-2.5">
				<TermTranslationEditor
					memoryGroupId={memoryGroupId}
					term={term}
					translation={term.translation ?? null}
					onSaved={handleTranslationSaved}
					onDeleted={handleTranslationDeleted}
				/>
			</div>

			{termMemories.memories.status === "idle" ||
			termMemories.memories.status === "loading" ? (
				<div aria-busy="true" className="flex flex-col gap-2 p-2">
					<Skeleton className="h-24 w-full" />
					<Skeleton className="h-24 w-full" />
				</div>
			) : termMemories.memories.status === "error" ? (
				<div className="flex flex-col items-start gap-2 p-3 text-sm text-destructive">
					<p>{termMemories.memories.message}</p>
					<Button variant="outline" size="sm" onClick={termMemories.reloadMemories}>
						Retry
					</Button>
				</div>
			) : termMemories.memories.data.items.length === 0 ? (
				<p className="p-3 text-sm text-muted-foreground">No associated memories.</p>
			) : (
				<>
					<div className="min-h-0 flex-1 overflow-y-auto">
						{termMemories.memories.data.items.map((glossaryMemory) => (
							<GlossaryMemoryRow
								key={glossaryMemory.memory.memoryId}
								memoryGroupId={memoryGroupId}
								glossaryMemory={glossaryMemory}
								chapterId={chapterId}
								chapterNum={chapterNum}
								reloadMemories={termMemories.reloadMemories}
								reloadMemoriesAfterDelete={termMemories.reloadMemoriesAfterDelete}
								reloadTerms={reloadTerms}
							/>
						))}
					</div>
					<PageNavigation
						start={termMemories.memories.data.start}
						end={termMemories.memories.data.end}
						total={termMemories.memories.data.total}
						hasPrevious={termMemories.memories.data.hasPrevious}
						hasNext={termMemories.memories.data.hasNext}
						onPrevious={termMemories.loadPreviousPage}
						onNext={termMemories.loadNextPage}
					/>
				</>
			)}
		</div>
	);
}
