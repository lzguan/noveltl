import { Button } from "@/components/ui/button";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { GlossaryTermSummary } from "@/api/models";
import { CreateGlossaryMemoryDialog } from "./CreateGlossaryMemoryDialog";
import { CreateGlossaryTermDialog } from "./CreateGlossaryTermDialog";
import { useLoadEffect } from "@/lib/hooks/useLoadEffect";
import { useGlossaryTerms } from "@/memory/hooks/useGlossaryTerms";
import { PlusIcon, RefreshCwIcon } from "lucide-react";
import { useId, useState } from "react";
import { GlossaryTermList } from "./GlossaryTermList";
import { PageNavigation } from "./PageNavigation";
import { TermTranslationEditor } from "./TermTranslationEditor";
import { Skeleton } from "@/components/ui/skeleton";

export function GlossaryBrowser({
	memoryGroupId,
	chapterId,
	chapterNum,
	chapterContentId,
	allChapters,
	view,
}: {
	memoryGroupId: string;
	chapterId: string | null;
	chapterNum: number | null;
	chapterContentId: string | null;
	allChapters: boolean;
	view: "glossary" | "translations";
}) {
	const translationsView = view === "translations";
	const searchInputId = useId();
	const glossary = useGlossaryTerms(memoryGroupId, chapterId, { allChapters });
	const [openTermId, setOpenTermId] = useState<string | null>(null);
	const [createTermOpen, setCreateTermOpen] = useState(false);
	const [memorySeedTerm, setMemorySeedTerm] = useState<GlossaryTermSummary | null>(null);

	useLoadEffect(glossary.loadTerms);

	const nestedChapterId = allChapters ? null : chapterId;

	function runOuterQuery(runQuery: () => void) {
		setOpenTermId(null);
		runQuery();
	}

	function reloadTerms() {
		setMemorySeedTerm(null);
		runOuterQuery(glossary.reloadTerms);
	}

	return (
		<div className="flex min-h-0 flex-1 flex-col">
			<div className="flex items-center gap-1.5 border-b p-2">
				<Label htmlFor={searchInputId} className="sr-only">
					Search terms
				</Label>
				<Input
					id={searchInputId}
					className="h-8 min-w-0 flex-1 text-xs"
					value={glossary.search}
					placeholder="Search glossary terms"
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
					{translationsView ? (
						<div className="min-h-0 flex-1 overflow-y-auto">
							{glossary.terms.status !== "ready" ? (
								<Skeleton className="m-2 h-24" />
							) : glossary.terms.data.items.length === 0 ? (
								<p className="p-3 text-sm text-muted-foreground">
									No terms match this search.
								</p>
							) : (
								glossary.terms.data.items.map((term) => (
									<div key={term.termId} className="space-y-2 border-b p-3">
										<p className="wrap-break-word text-sm font-medium">
											{term.term}
										</p>
										{glossary.translations.status === "ready" ? (
											<TermTranslationEditor
												memoryGroupId={memoryGroupId}
												term={term}
												translation={
													glossary.translations.data.get(term.termId) ??
													null
												}
												onSaved={glossary.translationSaved}
												onDeleted={glossary.translationDeleted}
												showReviewActions
											/>
										) : (
											<p className="text-xs text-muted-foreground">
												{glossary.translations.status === "error"
													? "Translation unavailable"
													: "Loading translation…"}
											</p>
										)}
									</div>
								))
							)}
						</div>
					) : (
						<GlossaryTermList
							terms={glossary.terms}
							memoryGroupId={memoryGroupId}
							chapterId={nestedChapterId}
							chapterNum={chapterNum}
							openTermId={openTermId}
							onOpenTermIdChange={setOpenTermId}
							onAddMemory={setMemorySeedTerm}
							memoryCreationDisabled={chapterId === null || chapterContentId === null}
							reloadTerms={reloadTerms}
							reloadTermsAfterDelete={glossary.reloadTermsAfterDelete}
							translations={glossary.translations}
							onTranslationSaved={glossary.translationSaved}
						/>
					)}
					{glossary.terms.status === "ready" && glossary.terms.data.items.length > 0 && (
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
			{createTermOpen && (
				<CreateGlossaryTermDialog
					memoryGroupId={memoryGroupId}
					closeDialog={() => setCreateTermOpen(false)}
					reloadTerms={reloadTerms}
				/>
			)}
			{memorySeedTerm !== null && chapterId !== null && chapterContentId !== null && (
				<CreateGlossaryMemoryDialog
					memoryGroupId={memoryGroupId}
					chapterId={chapterId}
					chapterContentId={chapterContentId}
					initialTerm={memorySeedTerm}
					closeDialog={() => setMemorySeedTerm(null)}
					reloadTerms={reloadTerms}
				/>
			)}
		</div>
	);
}
