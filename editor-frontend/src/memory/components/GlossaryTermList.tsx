import type { GlossaryTermSummary, TermTranslationRead } from "@/api/models";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty";
import { Skeleton } from "@/components/ui/skeleton";
import type { Loadable, Page } from "@/lib/loadable";
import { termKindLabel } from "@/memory/termKinds";
import { ChevronRightIcon, PlusIcon } from "lucide-react";
import { useState } from "react";
import { GlossaryTermActionsMenu } from "./GlossaryTermActionsMenu";

function GlossaryTermRow({
	memoryGroupId,
	term,
	onSelectTerm,
	onAddMemory,
	memoryCreationDisabled,
	reloadTerms,
	reloadTermsAfterDelete,
	translations,
}: {
	memoryGroupId: string;
	term: GlossaryTermSummary;
	onSelectTerm: (term: GlossaryTermSummary) => void;
	onAddMemory: (term: GlossaryTermSummary) => void;
	memoryCreationDisabled: boolean;
	reloadTerms: () => void;
	reloadTermsAfterDelete: () => void;
	translations: Loadable<ReadonlyMap<string, TermTranslationRead>>;
}) {
	const [reviewError, setReviewError] = useState<string | null>(null);

	return (
		<div className="border-b">
			<div className="flex items-start hover:bg-muted/50">
				<button
					type="button"
					className="flex min-w-0 flex-1 items-start gap-2 px-2 py-2 text-left text-sm"
					onClick={() => onSelectTerm(term)}
				>
					<span className="min-w-0 flex-1 space-y-1">
						<span className="block wrap-break-word font-medium">{term.term}</span>
						<span className="block wrap-break-word text-xs text-muted-foreground">
							{translations.status === "ready"
								? (translations.data.get(term.termId)?.translation ??
									"Not translated")
								: translations.status === "error"
									? "Translation unavailable"
									: "Loading translation…"}
						</span>
						<span className="flex flex-wrap items-center gap-1">
							<span className="text-xs text-muted-foreground">
								{term.associatedMemoryCount}{" "}
								{term.associatedMemoryCount === 1 ? "memory" : "memories"}
							</span>
							<Badge variant="secondary">{termKindLabel(term.termKind)}</Badge>
							<Badge variant="outline">{term.reviewStatus}</Badge>
						</span>
					</span>
				</button>
				<div className="flex shrink-0 items-center pt-1.5 pr-1">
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
					<Button
						variant="ghost"
						size="icon-sm"
						className="shrink-0"
						aria-label={`Open ${term.term}`}
						title="View term details"
						onClick={() => onSelectTerm(term)}
					>
						<ChevronRightIcon />
					</Button>
				</div>
			</div>
			{reviewError !== null && (
				<p role="alert" className="border-t px-2 py-1.5 text-xs text-destructive">
					{reviewError}
				</p>
			)}
		</div>
	);
}

export function GlossaryTermList({
	terms,
	memoryGroupId,
	onSelectTerm,
	onAddMemory,
	memoryCreationDisabled,
	reloadTerms,
	reloadTermsAfterDelete,
	translations,
}: {
	terms: Loadable<Page<GlossaryTermSummary>>;
	memoryGroupId: string;
	onSelectTerm: (term: GlossaryTermSummary) => void;
	onAddMemory: (term: GlossaryTermSummary) => void;
	memoryCreationDisabled: boolean;
	reloadTerms: () => void;
	reloadTermsAfterDelete: () => void;
	translations: Loadable<ReadonlyMap<string, TermTranslationRead>>;
}) {
	if (terms.status === "idle" || terms.status === "loading") {
		return (
			<div aria-busy="true" className="flex flex-col gap-2 p-2">
				<Skeleton className="h-10 w-full" />
				<Skeleton className="h-10 w-full" />
				<Skeleton className="h-10 w-full" />
			</div>
		);
	}
	if (terms.status === "error") return null;
	if (terms.data.items.length === 0) {
		return (
			<Empty>
				<EmptyHeader>
					<EmptyTitle>No glossary terms</EmptyTitle>
					<EmptyDescription>
						No terms match the current scope and search.
					</EmptyDescription>
				</EmptyHeader>
			</Empty>
		);
	}

	return (
		<div className="min-h-0 flex-1 overflow-y-auto">
			{terms.data.items.map((term) => (
				<GlossaryTermRow
					key={term.termId}
					memoryGroupId={memoryGroupId}
					term={term}
					onSelectTerm={onSelectTerm}
					onAddMemory={onAddMemory}
					memoryCreationDisabled={memoryCreationDisabled}
					reloadTerms={reloadTerms}
					reloadTermsAfterDelete={reloadTermsAfterDelete}
					translations={translations}
				/>
			))}
		</div>
	);
}
