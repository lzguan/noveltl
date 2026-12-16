import { memo } from "react";
import { LoaderCircle, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { ProvChapter } from "../../controller/types/idTypes";
import type { ChapterTab } from "../../hooks/useChapters";

export const ChapterTabs = memo(function ChapterTabs({
	tabs,
	chapters,
	activeChapterId,
	onActivate,
	onClose,
}: {
	tabs: ChapterTab[];
	chapters: ProvChapter[];
	activeChapterId: ChapterTab["chapterId"] | null;
	onActivate: (chapterId: ChapterTab["chapterId"]) => void;
	onClose: (chapterId: ChapterTab["chapterId"]) => void;
}) {
	if (tabs.length === 0) return null;

	const chaptersById = new Map(chapters.map((chapter) => [chapter.chapterId, chapter]));

	return (
		<div
			role="tablist"
			aria-label="Open chapters"
			className="flex h-9 shrink-0 overflow-x-auto border-b bg-sidebar"
		>
			{tabs.map((tab) => {
				const chapter = chaptersById.get(tab.chapterId);
				const title =
					chapter === undefined
						? "Chapter"
						: `Ch.${chapter.chapterNum}: ${chapter.chapterTitle}`;
				const active = tab.chapterId === activeChapterId;
				return (
					<div
						key={tab.chapterId}
						className={`group flex w-48 shrink-0 items-center border-r ${
							active
								? "border-t-2 border-t-primary bg-background"
								: "hover:bg-background/50"
						}`}
					>
						<button
							type="button"
							role="tab"
							aria-selected={active}
							className={`flex h-full min-w-0 flex-1 cursor-pointer items-center gap-1.5 px-3 text-left text-xs ${
								active
									? "font-medium text-foreground"
									: "text-muted-foreground hover:text-foreground"
							}`}
							onClick={() => onActivate(tab.chapterId)}
							title={title}
						>
							{tab.status === "loading" && (
								<LoaderCircle
									className="size-3 shrink-0 animate-spin"
									aria-hidden="true"
								/>
							)}
							<span className="truncate">{title}</span>
						</button>
						<Button
							type="button"
							variant="ghost"
							size="icon-sm"
							className={`mr-1 size-6 shrink-0 transition-opacity hover:opacity-100 ${
								active ? "opacity-60" : "opacity-0 group-hover:opacity-70"
							}`}
							aria-label={`Close ${title}`}
							onClick={() => onClose(tab.chapterId)}
						>
							<X className="size-3" />
						</Button>
					</div>
				);
			})}
		</div>
	);
});
