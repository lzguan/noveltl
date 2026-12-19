import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ConventionsBrowser } from "@/memory/components/ConventionsBrowser";
import { GlossaryBrowser } from "@/memory/components/GlossaryBrowser";
import { MemoryBrowser } from "@/memory/components/MemoryBrowser";
import { MemoryGroupPanelShell } from "@/memory/components/MemoryGroupPanelShell";
import { Activity, useId, useState } from "react";

const MEMORY_VIEWS = [
	{ value: "memories", label: "All" },
	{ value: "glossary", label: "Glossary" },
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
	chapterServerIdByNum,
}: {
	novelId: string;
	/** Server id of the currently open chapter, or null when no chapter is open. */
	chapterId: string | null;
	/** Number of the currently open chapter, or null when no chapter is open. */
	chapterNum: number | null;
	/** Server id of the active saved chapter content, or null while unavailable. */
	chapterContentId: string | null;
	/** Map of saved chapter numbers to server chapter ids for chapter selection. */
	chapterServerIdByNum: ReadonlyMap<number, string>;
}) {
	const [view, setView] = useState<MemoryView>("memories");
	const [allChapters, setAllChapters] = useState(false);
	const allChaptersId = useId();
	// Views are mounted on first visit rather than all at once.
	const [visitedViews, setVisitedViews] = useState<ReadonlySet<MemoryView>>(
		() => new Set(["memories"]),
	);

	return (
		<MemoryGroupPanelShell
			novelId={novelId}
			headerTrailing={
				view !== "conventions" ? (
					<div className="flex shrink-0 items-center gap-1.5">
						<Switch
							id={allChaptersId}
							checked={allChapters}
							onCheckedChange={setAllChapters}
						/>
						<Label htmlFor={allChaptersId} className="text-xs">
							All chapters
						</Label>
					</div>
				) : undefined
			}
		>
			{(selectedGroupId) => {
				const browserKey = `${selectedGroupId}:${allChapters ? "all" : (chapterId ?? "no-chapter")}`;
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
								// group, scope, or scoped chapter changes.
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
												allChapters={allChapters}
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
												chapterServerIdByNum={chapterServerIdByNum}
												allChapters={allChapters}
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
