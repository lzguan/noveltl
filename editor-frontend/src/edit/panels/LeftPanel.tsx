import type { CProvId, LGProvId, ProvChapter } from "../controller/types/idTypes";
import type { LabelGroupView } from "../hooks/useTrackedLabelGroups";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ChapterPanel } from "./chapters/ChapterPanel";
import { LabelGroupPanel } from "./labelGroups/LabelGroupPanel";
import { TermSearchPanel, type GotoText } from "./termSearch/TermSearchPanel";
import { memo, useState } from "react";

export const LeftPanel = memo(function LeftPanel({
	novelId,
	gotoText,
	chapters,
	currentChapterId,
	onSwitchChapter,
	onAddChapter,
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
	onSwitchChapter: (id: CProvId) => void;
	onAddChapter: (num: number, title: string) => void;
	labelGroups: [LGProvId, LabelGroupView][];
	chapterOpen: boolean;
	onToggleVisibility: (id: LGProvId) => void;
	activeId: LGProvId | null;
	onSetActive: (id: LGProvId | null) => void;
	onAddLabelGroup: (name: string) => void;
	onReloadLabelData: (id: LGProvId) => void;
}) {
	const [tab, setTab] = useState("chapters");
	return (
		<Tabs value={tab} onValueChange={setTab} className="h-full flex flex-col gap-0">
			<TabsList
				variant="line"
				className="h-9 w-full shrink-0 items-center justify-start gap-0.5 rounded-none border-b bg-sidebar px-2 py-0"
			>
				<TabsTrigger
					value="chapters"
					className="h-full flex-none rounded-none px-2 text-xs"
				>
					Chapters
				</TabsTrigger>
				<TabsTrigger
					value="label-groups"
					className="h-full flex-none rounded-none px-2 text-xs"
				>
					Labels
				</TabsTrigger>
				<TabsTrigger value="search" className="h-full flex-none rounded-none px-2 text-xs">
					Search
				</TabsTrigger>
			</TabsList>
			<TabsContent value="chapters" className="overflow-y-auto">
				<ChapterPanel
					chapters={chapters}
					currentChapterId={currentChapterId}
					onSwitchChapter={onSwitchChapter}
					onAddChapter={onAddChapter}
				/>
			</TabsContent>
			<TabsContent value="label-groups" className="overflow-y-auto">
				<LabelGroupPanel
					labelGroups={labelGroups}
					chapterOpen={chapterOpen}
					activeId={activeId}
					onToggleVisibility={onToggleVisibility}
					onSetActive={onSetActive}
					onAddLabelGroup={onAddLabelGroup}
					onReloadLabelData={onReloadLabelData}
				/>
			</TabsContent>
			{/* Kept mounted so results survive switching tabs. */}
			<TabsContent
				value="search"
				forceMount
				hidden={tab !== "search"}
				className="min-h-0 flex-1"
			>
				<TermSearchPanel novelId={novelId} chapters={chapters} gotoText={gotoText} />
			</TabsContent>
		</Tabs>
	);
});
