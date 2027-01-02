import { memo, useEffect, useMemo, useRef, useState } from "react";
import { Check, Pencil, Plus, Search, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import type { CProvId, ProvChapter } from "../../controller/types/idTypes";

const ChapterListItem = memo(function ChapterListItem({
	chapter,
	isCurrent,
	canEdit,
	onSwitchChapter,
	onRenameChapter,
}: {
	chapter: ProvChapter;
	isCurrent: boolean;
	canEdit: boolean;
	onSwitchChapter: (id: CProvId) => void;
	onRenameChapter: (id: CProvId, nextTitle: string) => Promise<string | null>;
}) {
	const itemRef = useRef<HTMLDivElement>(null);
	const [editing, setEditing] = useState(false);
	const [draftTitle, setDraftTitle] = useState(chapter.chapterTitle);
	const [saving, setSaving] = useState(false);
	const [renameError, setRenameError] = useState<string | null>(null);

	useEffect(() => {
		if (isCurrent) {
			itemRef.current?.scrollIntoView?.({ block: "nearest" });
		}
	}, [isCurrent]);

	function startEditing() {
		setDraftTitle(chapter.chapterTitle);
		setRenameError(null);
		setEditing(true);
	}

	function cancelEditing() {
		setEditing(false);
		setRenameError(null);
	}

	async function saveTitle() {
		const trimmed = draftTitle.trim();
		if (trimmed === chapter.chapterTitle) {
			setEditing(false);
			return;
		}
		setSaving(true);
		setRenameError(null);
		try {
			const error = await onRenameChapter(chapter.chapterId, trimmed);
			if (error !== null) {
				setRenameError(error);
				return;
			}
			setEditing(false);
		} finally {
			setSaving(false);
		}
	}

	if (editing) {
		return (
			<div ref={itemRef} className="space-y-1 rounded bg-sidebar-accent/60 p-1">
				<div className="flex items-center gap-1">
					<span className="inline-flex w-9 shrink-0 items-center justify-end rounded bg-muted/60 px-1.5 py-0.5 font-mono text-[11px] leading-none tabular-nums text-muted-foreground">
						{chapter.chapterNum}
					</span>
					<Input
						aria-label={`Chapter ${chapter.chapterNum} title`}
						className="h-6 min-w-0 flex-1 bg-background px-1.5 text-xs"
						value={draftTitle}
						maxLength={255}
						autoFocus
						disabled={saving}
						onChange={(event) => setDraftTitle(event.target.value)}
						onKeyDown={(event) => {
							if (event.key === "Enter") {
								event.preventDefault();
								void saveTitle();
							} else if (event.key === "Escape") {
								event.preventDefault();
								cancelEditing();
							}
						}}
					/>
					<Button
						type="button"
						variant="ghost"
						size="icon-xs"
						className="size-6 shrink-0"
						aria-label={`Save chapter ${chapter.chapterNum} title`}
						disabled={saving}
						onClick={() => void saveTitle()}
					>
						<Check className="size-3" aria-hidden="true" />
					</Button>
					<Button
						type="button"
						variant="ghost"
						size="icon-xs"
						className="size-6 shrink-0"
						aria-label={`Cancel renaming chapter ${chapter.chapterNum}`}
						disabled={saving}
						onClick={cancelEditing}
					>
						<X className="size-3" aria-hidden="true" />
					</Button>
				</div>
				{renameError && (
					<p role="alert" className="px-1 text-[11px] text-destructive">
						{renameError}
					</p>
				)}
			</div>
		);
	}

	const titleLabel = chapter.chapterTitle || "Untitled";

	return (
		<div
			ref={itemRef}
			className={cn(
				"group flex items-center gap-1 rounded px-1.5 py-1 text-xs [content-visibility:auto] [contain-intrinsic-size:auto_28px]",
				isCurrent
					? "bg-primary/10 font-medium text-primary"
					: "text-muted-foreground hover:bg-sidebar-accent hover:text-foreground",
			)}
		>
			<button
				type="button"
				aria-label={`Chapter ${chapter.chapterNum}: ${titleLabel}`}
				title={`Ch. ${chapter.chapterNum}: ${titleLabel}`}
				className="flex min-w-0 flex-1 cursor-pointer items-center gap-2 text-left"
				onClick={() => onSwitchChapter(chapter.chapterId)}
			>
				<span
					aria-hidden="true"
					className={cn(
						"inline-flex w-9 shrink-0 items-center justify-end rounded px-1.5 py-0.5 font-mono text-[11px] leading-none tabular-nums",
						isCurrent
							? "bg-primary/15 text-primary"
							: "bg-muted/60 text-muted-foreground",
					)}
				>
					{chapter.chapterNum}
				</span>
				<span
					aria-hidden="true"
					className={cn(
						"min-w-0 flex-1 truncate",
						!chapter.chapterTitle && "italic opacity-70",
					)}
				>
					{titleLabel}
				</span>
			</button>
			{canEdit && (
				<Button
					type="button"
					variant="ghost"
					size="icon-xs"
					className="size-5 shrink-0 opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100"
					aria-label={`Rename chapter ${chapter.chapterNum}`}
					title={`Rename chapter ${chapter.chapterNum}`}
					onClick={startEditing}
				>
					<Pencil className="size-3" aria-hidden="true" />
				</Button>
			)}
		</div>
	);
});

export function ChapterPanel({
	chapters,
	currentChapterId,
	canEdit,
	onSwitchChapter,
	onAddChapter,
	onRenameChapter,
}: {
	chapters: ProvChapter[];
	currentChapterId: CProvId | null;
	canEdit: boolean;
	onSwitchChapter: (id: CProvId) => void;
	onAddChapter: (num: number, title: string) => void;
	onRenameChapter: (id: CProvId, nextTitle: string) => Promise<string | null>;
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
				{canEdit && (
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
				)}
			</div>
			{canEdit && showAdd && (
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
			{filteredChapters.map((chapter) => (
				<ChapterListItem
					key={chapter.chapterId}
					chapter={chapter}
					isCurrent={chapter.chapterId === currentChapterId}
					canEdit={canEdit}
					onSwitchChapter={onSwitchChapter}
					onRenameChapter={onRenameChapter}
				/>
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
