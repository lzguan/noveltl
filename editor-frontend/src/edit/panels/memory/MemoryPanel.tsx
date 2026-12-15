import { ConventionsBrowser } from "@/memory/components/ConventionsBrowser";
import { GlossaryBrowser } from "@/memory/components/GlossaryBrowser";
import { MemoryBrowser } from "@/memory/components/MemoryBrowser";
import { MemoryGroupPanelShell } from "@/memory/components/MemoryGroupPanelShell";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Activity, useState } from "react";

const MEMORY_VIEWS = [
	{ value: "memories", label: "All" },
	{ value: "glossary", label: "Glossary" },
	{ value: "translations", label: "Terms" },
	{ value: "conventions", label: "Conventions" },
] as const;

type MemoryView = (typeof MEMORY_VIEWS)[number]["value"];

function isMemoryView(value: string): value is MemoryView {
	return MEMORY_VIEWS.some((option) => option.value === value);
}

export function MemoryPanel({
	novelId,
	chapterId,
	chapterNum,
	chapterContentId,
}: {
	novelId: string;
	/** Server id of the currently open chapter, or null when no chapter is open. */
	chapterId: string | null;
	/** Number of the currently open chapter, or null when no chapter is open. */
	chapterNum: number | null;
	/** Server id of the active saved chapter content, or null while unavailable. */
	chapterContentId: string | null;
}) {
	const [view, setView] = useState<MemoryView>("memories");
	// Views are mounted on first visit rather than all at once.
	const [visitedViews, setVisitedViews] = useState<ReadonlySet<MemoryView>>(
		() => new Set(["memories"]),
	);

	return (
		<MemoryGroupPanelShell
			novelId={novelId}
			emptyDescription="This novel has no memory groups yet."
		>
			{(selectedGroupId) => {
				const browserKey = `${selectedGroupId}:${chapterId ?? "no-chapter"}`;
				return (
					<Tabs
						value={view}
						onValueChange={(value) => {
							if (!isMemoryView(value)) return;
							setView(value);
							setVisitedViews((visited) => new Set(visited).add(value));
						}}
						className="min-h-0 flex-1 gap-0"
					>
						<TabsList
							variant="line"
							className="w-full shrink-0 justify-start border-b px-1 group-data-horizontal/tabs:h-auto"
						>
							{MEMORY_VIEWS.map((option) => (
								<TabsTrigger
									key={option.value}
									value={option.value}
									className="flex-none"
								>
									{option.label}
								</TabsTrigger>
							))}
						</TabsList>
						{MEMORY_VIEWS.filter((option) => visitedViews.has(option.value)).map(
							(option) => (
								// Visited views stay mounted so their filters and pages
								// survive switching tabs; the keys still reset them when the
								// group or chapter changes.
								<TabsContent
									key={option.value}
									value={option.value}
									forceMount
									hidden={view !== option.value}
									className="flex min-h-0 flex-1 flex-col"
								>
									<Activity mode={view === option.value ? "visible" : "hidden"}>
										{option.value === "memories" ? (
											<MemoryBrowser
												key={browserKey}
												memoryGroupId={selectedGroupId}
												chapterId={chapterId}
												chapterNum={chapterNum}
											/>
										) : option.value === "conventions" ? (
											<ConventionsBrowser
												key={selectedGroupId}
												memoryGroupId={selectedGroupId}
											/>
										) : (
											<GlossaryBrowser
												key={browserKey}
												memoryGroupId={selectedGroupId}
												chapterId={chapterId}
												chapterNum={chapterNum}
												chapterContentId={chapterContentId}
												view={option.value}
											/>
										)}
									</Activity>
								</TabsContent>
							),
						)}
					</Tabs>
				);
			}}
		</MemoryGroupPanelShell>
	);
}
