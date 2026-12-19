import type { GlossaryMemory } from "@/api/models";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";
import { ChevronRightIcon, LinkIcon } from "lucide-react";
import { useState } from "react";
import { EditMemoryTermsDialog } from "./EditMemoryTermsDialog";
import { MemoryRow } from "./MemoryRow";

function AssociatedTermsDisclosure({ terms }: { terms: GlossaryMemory["terms"] }) {
	const [open, setOpen] = useState(false);
	if (terms.length === 0) return null;

	return (
		<Collapsible open={open} onOpenChange={setOpen} aria-label="Associated terms">
			<CollapsibleTrigger asChild>
				<button
					type="button"
					className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-medium text-primary/80 transition-colors hover:bg-primary/10 hover:text-primary"
				>
					<ChevronRightIcon
						className={cn("size-3.5 transition-transform", open && "rotate-90")}
					/>
					{terms.length} {terms.length === 1 ? "linked term" : "linked terms"}
				</button>
			</CollapsibleTrigger>
			<CollapsibleContent>
				<ul className="mt-1.5 divide-y divide-border/60 rounded-md border border-primary/15 bg-primary/3 px-2.5 py-0.5 text-xs">
					{terms.map((term) => {
						const translation = term.translation?.translation;
						return (
							<li
								key={term.termId}
								className="flex items-baseline justify-between gap-3 py-1"
							>
								<span className="min-w-0 wrap-break-word font-medium text-foreground">
									{term.term}
								</span>
								<span
									className={cn(
										"min-w-0 shrink-0 text-right wrap-break-word",
										translation !== undefined
											? "text-primary/90"
											: "italic text-muted-foreground/75",
									)}
								>
									{translation ?? "Not translated"}
								</span>
							</li>
						);
					})}
				</ul>
			</CollapsibleContent>
		</Collapsible>
	);
}

export function GlossaryMemoryRow({
	memoryGroupId,
	glossaryMemory,
	chapterId,
	chapterNum,
	reloadMemories,
	reloadMemoriesAfterDelete,
	reloadTerms,
}: {
	memoryGroupId: string;
	glossaryMemory: GlossaryMemory;
	chapterId: string | null;
	chapterNum: number | null;
	reloadMemories: () => void;
	reloadMemoriesAfterDelete: () => void;
	reloadTerms: () => void;
}) {
	return (
		<MemoryRow
			memoryGroupId={memoryGroupId}
			memory={glossaryMemory.memory}
			additionalData={glossaryMemory.terms}
			renderAdditionalContent={(terms) => <AssociatedTermsDisclosure terms={terms} />}
			additionalDropdownOptions={[
				{
					key: "edit-associated-terms",
					renderDropdownItem: (openDialog) => (
						<DropdownMenuItem onSelect={openDialog}>
							<LinkIcon /> Edit associated terms
						</DropdownMenuItem>
					),
					renderDialog: ({
						memoryGroupId,
						memory,
						additionalData,
						closeDialog,
						reloadMemories,
					}) => (
						<EditMemoryTermsDialog
							memoryGroupId={memoryGroupId}
							memory={memory}
							terms={additionalData}
							closeDialog={closeDialog}
							reloadMemories={reloadMemories}
							reloadTerms={reloadTerms}
						/>
					),
				},
			]}
			reloadAdditionalData={reloadTerms}
			chapterId={chapterId}
			chapterNum={chapterNum}
			reloadMemories={reloadMemories}
			reloadMemoriesAfterDelete={reloadMemoriesAfterDelete}
		/>
	);
}
