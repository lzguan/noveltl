import { memo, useState, type ReactNode } from "react";
import {
	Check,
	ChevronLeft,
	ChevronRight,
	Eye,
	Info,
	LoaderCircle,
	Pencil,
	Tag,
	Upload,
	type LucideIcon,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import type { ChapterSaveStatus } from "../hooks/useSaveStatus";
import type { EditorMode } from "../managers/editorManager";
import { PublishNovelDialog } from "./PublishNovelDialog";

const MODES: { mode: EditorMode; label: string; icon: LucideIcon }[] = [
	{ mode: "view", label: "View", icon: Eye },
	{ mode: "edit", label: "Edit", icon: Pencil },
	{ mode: "label", label: "Label", icon: Tag },
];

export const ToolbarPanel = memo(function ToolbarPanel({
	brand,
	trailing,
	novelId,
	novelTitle,
	canPublish = false,
	currentChapterNum,
	hasPreviousChapter,
	hasNextChapter,
	mode,
	loading,
	saveStatus,
	erroredChapterNums,
	onPreviousChapter,
	onNextChapter,
	onSetMode,
}: {
	brand?: ReactNode;
	trailing?: ReactNode;
	novelId: string;
	novelTitle: string;
	canPublish?: boolean;
	currentChapterNum: number | null;
	hasPreviousChapter: boolean;
	hasNextChapter: boolean;
	mode: EditorMode;
	loading: boolean;
	saveStatus: ChapterSaveStatus | null;
	erroredChapterNums: readonly number[];
	onPreviousChapter: () => void;
	onNextChapter: () => void;
	onSetMode: (m: EditorMode) => void;
}) {
	const [showPublish, setShowPublish] = useState(false);
	const canGoPrevious = currentChapterNum !== null && hasPreviousChapter;
	const canGoNext = currentChapterNum !== null && hasNextChapter;
	const errorSummary =
		erroredChapterNums.length > 0
			? `Save failed on ${erroredChapterNums.map((num) => `Ch. ${num}`).join(", ")}`
			: null;

	return (
		<header className="grid h-11 min-w-0 shrink-0 grid-cols-[1fr_auto_1fr] items-center gap-2 border-b bg-sidebar px-3">
			<div className="flex min-w-0 items-center gap-2">
				{brand && (
					<>
						{brand}
						<span
							className="shrink-0 text-sm text-muted-foreground/50"
							aria-hidden="true"
						>
							/
						</span>
					</>
				)}
				<h1
					className="min-w-0 truncate text-sm font-medium tracking-tight"
					title={novelTitle}
				>
					{novelTitle}
				</h1>
				{loading && <Skeleton className="h-4 w-16 shrink-0" />}
				{!loading && saveStatus !== null && (
					<span
						role="status"
						className={cn(
							"inline-flex shrink-0 items-center gap-1 text-xs select-none",
							saveStatus === "error" ? "text-destructive" : "text-muted-foreground",
						)}
					>
						{saveStatus === "saving" && (
							<>
								<LoaderCircle className="size-3 animate-spin" aria-hidden="true" />
								Saving…
							</>
						)}
						{saveStatus === "saved" && (
							<>
								<Check className="size-3" aria-hidden="true" />
								Saved
							</>
						)}
						{saveStatus === "error" && "Not saved"}
					</span>
				)}
				{errorSummary !== null && (
					<TooltipProvider delayDuration={200}>
						<Tooltip>
							<TooltipTrigger asChild>
								<button
									type="button"
									aria-label={errorSummary}
									className="inline-flex size-5 shrink-0 cursor-pointer items-center justify-center rounded text-destructive hover:bg-destructive/10"
								>
									<Info className="size-3.5" aria-hidden="true" />
								</button>
							</TooltipTrigger>
							<TooltipContent side="bottom" sideOffset={4}>
								{errorSummary}
							</TooltipContent>
						</Tooltip>
					</TooltipProvider>
				)}
			</div>
			<div
				role="group"
				aria-label="Chapter navigation"
				className="inline-flex h-7 shrink-0 items-center justify-self-center gap-0.5"
			>
				<Button
					type="button"
					variant="ghost"
					size="icon-xs"
					className="size-7 text-muted-foreground hover:text-foreground"
					aria-label="Previous chapter"
					title="Previous chapter"
					disabled={!canGoPrevious}
					onClick={onPreviousChapter}
				>
					<ChevronLeft className="size-3.5" aria-hidden="true" />
				</Button>
				<span
					className={cn(
						"min-w-14 px-1.5 text-center text-xs font-medium tabular-nums select-none",
						currentChapterNum === null && "text-muted-foreground",
					)}
					title={
						currentChapterNum === null
							? "No chapter open"
							: `Chapter ${currentChapterNum}`
					}
				>
					{currentChapterNum === null ? "—" : `Ch. ${currentChapterNum}`}
				</span>
				<Button
					type="button"
					variant="ghost"
					size="icon-xs"
					className="size-7 text-muted-foreground hover:text-foreground"
					aria-label="Next chapter"
					title="Next chapter"
					disabled={!canGoNext}
					onClick={onNextChapter}
				>
					<ChevronRight className="size-3.5" aria-hidden="true" />
				</Button>
			</div>
			<div className="flex min-w-0 items-center justify-end gap-2">
				{canPublish && (
					<Button
						type="button"
						variant="ghost"
						size="sm"
						className="h-7 shrink-0 gap-1.5 px-2.5 text-xs font-medium text-primary hover:bg-primary/10 hover:text-primary"
						onClick={() => setShowPublish(true)}
					>
						<Upload className="size-3" aria-hidden="true" />
						Publish
					</Button>
				)}
				<div
					role="group"
					aria-label="Editor mode"
					className="inline-flex shrink-0 items-center rounded-md bg-muted/80 p-0.5"
				>
					{MODES.map(({ mode: m, label, icon: Icon }) => {
						const active = mode === m;
						return (
							<button
								key={m}
								type="button"
								aria-pressed={active}
								className={cn(
									"inline-flex cursor-pointer items-center gap-1.5 rounded-sm px-2.5 py-1 text-xs font-medium transition-colors",
									active
										? "bg-background text-primary"
										: "text-muted-foreground hover:text-foreground",
								)}
								onClick={() => onSetMode(m)}
							>
								<Icon className="size-3" aria-hidden="true" />
								{label}
							</button>
						);
					})}
				</div>
				{trailing && (
					<>
						<div className="h-4 w-px shrink-0 bg-border" aria-hidden="true" />
						{trailing}
					</>
				)}
			</div>
			{canPublish && showPublish && (
				<PublishNovelDialog
					novelId={novelId}
					novelTitle={novelTitle}
					onClose={() => setShowPublish(false)}
				/>
			)}
		</header>
	);
});
