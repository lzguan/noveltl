import type { GlossaryTermSummary } from "@/api/models";
import { Button } from "@/components/ui/button";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useLoadEffect } from "@/lib/hooks/useLoadEffect";
import { useGlossaryTerms } from "@/memory/hooks/useGlossaryTerms";
import { PlusIcon, RefreshCwIcon } from "lucide-react";
import { useId, useState } from "react";
import { CreateGlossaryMemoryDialog } from "./CreateGlossaryMemoryDialog";
import { CreateGlossaryTermDialog } from "./CreateGlossaryTermDialog";
import { GlossaryTermDetail } from "./GlossaryTermDetail";
import { GlossaryTermList } from "./GlossaryTermList";
import { PageNavigation } from "./PageNavigation";

export function GlossaryBrowser({
	memoryGroupId,
	chapterId,
	chapterNum,
	chapterContentId,
	chapterServerIdByNum,
	allChapters,
}: {
	memoryGroupId: string;
	chapterId: string | null;
	chapterNum: number | null;
	chapterContentId: string | null;
	chapterServerIdByNum: ReadonlyMap<number, string>;
	allChapters: boolean;
}) {
	const searchInputId = useId();
	const glossary = useGlossaryTerms(memoryGroupId, chapterId, { allChapters });
	const [selectedTerm, setSelectedTerm] = useState<GlossaryTermSummary | null>(null);
	const [createTermOpen, setCreateTermOpen] = useState(false);
	const [memorySeedTerm, setMemorySeedTerm] = useState<GlossaryTermSummary | null>(null);
	const [detailVersion, setDetailVersion] = useState(0);

	useLoadEffect(glossary.loadTerms);

	const nestedChapterId = allChapters ? null : chapterId;
	const hasAnyChapter = chapterServerIdByNum.size > 0;
	const activeTerm =
		selectedTerm === null
			? null
			: glossary.terms.status === "ready"
				? (glossary.terms.data.items.find((term) => term.termId === selectedTerm.termId) ??
					selectedTerm)
				: selectedTerm;

	function runOuterQuery(runQuery: () => void) {
		setSelectedTerm(null);
		runQuery();
	}

	function reloadTerms() {
		setMemorySeedTerm(null);
		glossary.reloadTerms();
	}

	function reloadTermsAfterMemoryCreated() {
		setMemorySeedTerm(null);
		glossary.reloadTerms();
		setDetailVersion((version) => version + 1);
	}

	function reloadTermsAfterDelete() {
		setSelectedTerm(null);
		glossary.reloadTermsAfterDelete();
	}

	return (
		<div className="flex min-h-0 flex-1 flex-col">
			{activeTerm !== null ? (
				<GlossaryTermDetail
					key={`${activeTerm.termId}:${nestedChapterId ?? "all"}:${detailVersion}`}
					memoryGroupId={memoryGroupId}
					term={activeTerm}
					chapterId={nestedChapterId}
					chapterNum={chapterNum}
					memoryCreationDisabled={!hasAnyChapter}
					translations={glossary.translations}
					onBack={() => setSelectedTerm(null)}
					onAddMemory={setMemorySeedTerm}
					reloadTerms={reloadTerms}
					reloadTermsAfterDelete={reloadTermsAfterDelete}
					onTranslationSaved={glossary.translationSaved}
					onTranslationDeleted={glossary.translationDeleted}
				/>
			) : (
				<>
					<div className="flex items-center gap-1.5 border-b p-2">
						<Label htmlFor={searchInputId} className="sr-only">
							Search terms
						</Label>
						<Input
							id={searchInputId}
							className="h-8 min-w-0 flex-1 text-xs"
							value={glossary.search}
							placeholder="Search terms or translations"
							onChange={(event) =>
								runOuterQuery(() => glossary.setSearch(event.target.value))
							}
						/>
						<Button
							variant="ghost"
							size="icon-sm"
							aria-label="New term"
							title="New term"
							onClick={() => setCreateTermOpen(true)}
						>
							<PlusIcon />
						</Button>
						<Button
							variant="ghost"
							size="icon-sm"
							aria-label="Refresh glossary terms"
							title="Refresh glossary terms"
							disabled={glossary.terms.status === "loading"}
							onClick={() => runOuterQuery(glossary.reloadTerms)}
						>
							<RefreshCwIcon />
						</Button>
					</div>

					{glossary.translations.status === "error" && (
						<div role="alert" className="border-b p-2 text-sm text-destructive">
							<p>{glossary.translations.message}</p>
							<Button
								variant="outline"
								size="sm"
								onClick={() => runOuterQuery(glossary.reloadTerms)}
							>
								Retry translations
							</Button>
						</div>
					)}
					{glossary.terms.status === "idle" && chapterId === null && !allChapters ? (
						<Empty>
							<EmptyHeader>
								<EmptyTitle>No chapter open</EmptyTitle>
								<EmptyDescription>
									Open a chapter or enable All chapters to browse the glossary.
								</EmptyDescription>
							</EmptyHeader>
						</Empty>
					) : glossary.terms.status === "error" ? (
						<div className="flex flex-col items-start gap-2 p-3 text-sm text-destructive">
							<p>{glossary.terms.message}</p>
							<Button
								variant="outline"
								size="sm"
								onClick={() => runOuterQuery(glossary.reloadTerms)}
							>
								Retry
							</Button>
						</div>
					) : (
						<>
							<GlossaryTermList
								terms={glossary.terms}
								memoryGroupId={memoryGroupId}
								onSelectTerm={setSelectedTerm}
								onAddMemory={setMemorySeedTerm}
								memoryCreationDisabled={!hasAnyChapter}
								reloadTerms={reloadTerms}
								reloadTermsAfterDelete={reloadTermsAfterDelete}
								translations={glossary.translations}
							/>
							{glossary.terms.status === "ready" &&
								glossary.terms.data.items.length > 0 && (
									<PageNavigation
										start={glossary.terms.data.start}
										end={glossary.terms.data.end}
										total={glossary.terms.data.total}
										hasPrevious={glossary.terms.data.hasPrevious}
										hasNext={glossary.terms.data.hasNext}
										onPrevious={() => runOuterQuery(glossary.loadPreviousPage)}
										onNext={() => runOuterQuery(glossary.loadNextPage)}
									/>
								)}
						</>
					)}
				</>
			)}

			{createTermOpen && (
				<CreateGlossaryTermDialog
					memoryGroupId={memoryGroupId}
					closeDialog={() => setCreateTermOpen(false)}
					reloadTerms={reloadTerms}
				/>
			)}
			{memorySeedTerm !== null && hasAnyChapter && (
				<CreateGlossaryMemoryDialog
					memoryGroupId={memoryGroupId}
					chapterId={chapterId}
					chapterNum={chapterNum}
					chapterContentId={chapterContentId}
					chapterServerIdByNum={chapterServerIdByNum}
					initialTerm={memorySeedTerm}
					closeDialog={() => setMemorySeedTerm(null)}
					reloadTerms={reloadTermsAfterMemoryCreated}
				/>
			)}
		</div>
	);
}
