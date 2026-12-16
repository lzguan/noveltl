import { memo, useState } from "react";
import { BookText, Search, Tags, type LucideIcon } from "lucide-react";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import type { CProvId, LGProvId, ProvChapter } from "../controller/types/idTypes";
import type { LabelGroupView } from "../hooks/useTrackedLabelGroups";
import { ChapterPanel } from "./chapters/ChapterPanel";
import { LabelGroupPanel } from "./labelGroups/LabelGroupPanel";
import { TermSearchPanel, type GotoText } from "./termSearch/TermSearchPanel";

type LeftTab = "chapters" | "label-groups" | "search";

const LEFT_TABS: readonly { value: LeftTab; label: string; icon: LucideIcon }[] = [
	{ value: "chapters", label: "Chapters", icon: BookText },
	{ value: "label-groups", label: "Labels", icon: Tags },
	{ value: "search", label: "Search", icon: Search },
];

export const LeftPanel = memo(function LeftPanel({
	novelId,
	gotoText,
	chapters,
	currentChapterId,
	canEdit,
	onSwitchChapter,
	onAddChapter,
	onRenameChapter,
	labelGroups,
	chapterOpen,
	onToggleVisibility,
	activeId,
	onSetActive,
	onAddLabelGroup,
	onReloadLabelData,
}: {
	novelId: string;
	gotoText: GotoText;
	chapters: ProvChapter[];
	currentChapterId: CProvId | null;
	canEdit: boolean;
	onSwitchChapter: (id: CProvId) => void;
	onAddChapter: (num: number, title: string) => void;
	onRenameChapter: (id: CProvId, nextTitle: string) => Promise<string | null>;
	labelGroups: [LGProvId, LabelGroupView][];
	chapterOpen: boolean;
	onToggleVisibility: (id: LGProvId) => void;
	activeId: LGProvId | null;
	onSetActive: (id: LGProvId | null) => void;
	onAddLabelGroup: (name: string) => void;
	onReloadLabelData: (id: LGProvId) => void;
}) {
	const [activeTab, setActiveTab] = useState<LeftTab | null>("chapters");
	const open = activeTab !== null;
	const activeTabMeta = LEFT_TABS.find((item) => item.value === activeTab) ?? null;

	function handleSelectTab(value: LeftTab) {
		setActiveTab((current) => (current === value ? null : value));
	}

	return (
		<div className="flex h-full min-h-0 shrink-0">
			<TooltipProvider delayDuration={300}>
				<div
					role="tablist"
					aria-label="Left sidebar"
					aria-orientation="vertical"
					className="flex w-10 shrink-0 flex-col items-center gap-1 border-r bg-sidebar py-1.5"
				>
					{LEFT_TABS.map(({ value, label, icon: Icon }) => {
						const selected = activeTab === value;
						return (
							<Tooltip key={value}>
								<TooltipTrigger asChild>
									<button
										type="button"
										role="tab"
										aria-selected={selected}
										aria-label={label}
										onClick={() => handleSelectTab(value)}
										className={cn(
											"relative flex size-8 cursor-pointer items-center justify-center rounded-md transition-colors",
											selected
												? "bg-primary/10 text-primary"
												: "text-muted-foreground hover:bg-sidebar-accent hover:text-foreground",
										)}
									>
										{selected && (
											<span
												aria-hidden="true"
												className="absolute inset-y-1.5 -left-1 w-0.5 rounded-r bg-primary"
											/>
										)}
										<Icon className="size-4" aria-hidden="true" />
									</button>
								</TooltipTrigger>
								<TooltipContent side="right" sideOffset={6}>
									{label}
								</TooltipContent>
							</Tooltip>
						);
					})}
				</div>
			</TooltipProvider>
			<div
				hidden={!open}
				className={cn(
					"flex w-56 shrink-0 flex-col min-h-0 border-r bg-sidebar",
					!open && "hidden",
				)}
			>
				<div className="flex h-9 shrink-0 items-center border-b px-3 text-xs font-medium text-foreground">
					{activeTabMeta?.label}
				</div>
				{activeTab === "chapters" && (
					<div
						role="tabpanel"
						aria-label="Chapters"
						className="min-h-0 flex-1 overflow-y-auto"
					>
						<ChapterPanel
							chapters={chapters}
							currentChapterId={currentChapterId}
							canEdit={canEdit}
							onSwitchChapter={onSwitchChapter}
							onAddChapter={onAddChapter}
							onRenameChapter={onRenameChapter}
						/>
					</div>
				)}
				{activeTab === "label-groups" && (
					<div
						role="tabpanel"
						aria-label="Labels"
						className="min-h-0 flex-1 overflow-y-auto"
					>
						<LabelGroupPanel
							labelGroups={labelGroups}
							chapterOpen={chapterOpen}
							activeId={activeId}
							onToggleVisibility={onToggleVisibility}
							onSetActive={onSetActive}
							onAddLabelGroup={onAddLabelGroup}
							onReloadLabelData={onReloadLabelData}
						/>
					</div>
				)}
				{/* Kept mounted so search results survive switching tabs or collapsing. */}
				<div
					role="tabpanel"
					aria-label="Search"
					hidden={activeTab !== "search"}
					className={cn("min-h-0 flex-1", activeTab !== "search" && "hidden")}
				>
					<TermSearchPanel novelId={novelId} chapters={chapters} gotoText={gotoText} />
				</div>
			</div>
		</div>
	);
});
