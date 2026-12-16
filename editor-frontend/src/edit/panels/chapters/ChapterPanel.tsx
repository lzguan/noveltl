import { useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Plus, Search } from "lucide-react";
import type { CProvId, ProvChapter } from "../../controller/types/idTypes";

export function ChapterPanel({
	chapters,
	currentChapterId,
	onSwitchChapter,
	onAddChapter,
}: {
	chapters: ProvChapter[];
	currentChapterId: CProvId | null;
	onSwitchChapter: (id: CProvId) => void;
	onAddChapter: (num: number, title: string) => void;
}) {
	const [showAdd, setShowAdd] = useState(false);
	const [newNum, setNewNum] = useState("");
	const [newTitle, setNewTitle] = useState("");
	const [query, setQuery] = useState("");

	const filteredChapters = useMemo(() => {
		const trimmed = query.trim();
		if (!trimmed) return chapters;
		const lower = trimmed.toLowerCase();
		const exactNum = /^\d+$/.test(trimmed) ? Number.parseInt(trimmed, 10) : null;
		const matches = chapters.filter(
			(chapter) =>
				String(chapter.chapterNum).includes(trimmed) ||
				chapter.chapterTitle.toLowerCase().includes(lower) ||
				`ch.${chapter.chapterNum}`.includes(lower) ||
				`ch ${chapter.chapterNum}`.includes(lower),
		);
		if (exactNum === null) return matches;
		return [...matches].sort((a, b) => {
			if (a.chapterNum === exactNum && b.chapterNum !== exactNum) return -1;
			if (b.chapterNum === exactNum && a.chapterNum !== exactNum) return 1;
			return a.chapterNum - b.chapterNum;
		});
	}, [chapters, query]);

	const handleAdd = () => {
		const num = parseInt(newNum, 10);
		if (isNaN(num) || !newTitle.trim()) return;
		onAddChapter(num, newTitle.trim());
		setNewNum("");
		setNewTitle("");
		setShowAdd(false);
	};

	const handleFilterKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
		if (e.key === "Escape") {
			setQuery("");
			return;
		}
		if (e.key === "Enter" && filteredChapters.length > 0) {
			onSwitchChapter(filteredChapters[0].chapterId);
		}
	};

	return (
		<div className="flex flex-col gap-1 p-2">
			<div className="flex items-center gap-1 pb-1">
				<div className="relative flex-1">
					<Search
						aria-hidden="true"
						className="pointer-events-none absolute top-1/2 left-2 size-3 -translate-y-1/2 text-muted-foreground"
					/>
					<Input
						type="search"
						value={query}
						onChange={(e) => setQuery(e.target.value)}
						onKeyDown={handleFilterKeyDown}
						placeholder="Jump to # or filter…"
						aria-label="Filter chapters"
						className="h-7 pl-6.5 text-xs"
					/>
				</div>
				<Button
					variant="ghost"
					size="icon-sm"
					className="h-7 w-7 shrink-0"
					aria-label="Add chapter"
					title="Add chapter"
					onClick={() => setShowAdd(!showAdd)}
				>
					<Plus className="h-3.5 w-3.5" />
				</Button>
			</div>
			{showAdd && (
				<div className="flex flex-col gap-1 pb-1">
					<div className="flex gap-1">
						<Input
							className="h-7 text-xs w-16"
							placeholder="#"
							value={newNum}
							onChange={(e) => setNewNum(e.target.value)}
							onKeyDown={(e) => {
								if (e.key === "Enter") handleAdd();
								if (e.key === "Escape") setShowAdd(false);
							}}
						/>
						<Input
							className="h-7 text-xs flex-1"
							placeholder="Title"
							value={newTitle}
							onChange={(e) => setNewTitle(e.target.value)}
							onKeyDown={(e) => {
								if (e.key === "Enter") handleAdd();
								if (e.key === "Escape") setShowAdd(false);
							}}
						/>
					</div>
					<Button size="sm" className="h-6 text-xs" onClick={handleAdd}>
						Add
					</Button>
				</div>
			)}
			{filteredChapters.map((c) => (
				<div
					key={c.chapterId}
					className={`flex items-center gap-1 px-1.5 py-1 rounded text-xs [content-visibility:auto] [contain-intrinsic-size:auto_28px] ${
						c.chapterId === currentChapterId
							? "bg-primary/10 font-medium text-primary"
							: "hover:bg-sidebar-accent text-muted-foreground hover:text-foreground"
					}`}
				>
					<button
						type="button"
						className="min-w-0 flex-1 truncate text-left cursor-pointer"
						onClick={() => onSwitchChapter(c.chapterId)}
					>
						Ch.{c.chapterNum}: {c.chapterTitle}
					</button>
				</div>
			))}
			{chapters.length === 0 && (
				<div className="px-1.5 py-1 text-xs text-muted-foreground">No chapters yet.</div>
			)}
			{chapters.length > 0 && filteredChapters.length === 0 && (
				<div className="px-1.5 py-1 text-xs text-muted-foreground">
					No matching chapters.
				</div>
			)}
		</div>
	);
}
