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
import { Role } from "@/api/models/role";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import type { ChapterSaveStatus } from "../hooks/useSaveStatus";
import type { EditorMode } from "../managers/editorManager";
import { PublishNovelDialog } from "./PublishNovelDialog";

const ROLE_LABELS: Record<Role, string> = {
	[Role.owner]: "Owner",
	[Role.editor]: "Editor",
	[Role.viewer]: "Viewer",
};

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
	novelRole,
	onEditNovel,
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
	novelRole: Role;
	onEditNovel: (() => void) | null;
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
	const canEdit = novelRole !== Role.viewer;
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
				{onEditNovel !== null ? (
					<button
						type="button"
						aria-label={`Edit novel details: ${novelTitle}`}
						title="Edit novel details"
						onClick={onEditNovel}
						className="group inline-flex min-w-0 max-w-full cursor-pointer items-center gap-1.5 rounded-md px-1.5 py-0.5 text-left transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
					>
						<h1 className="min-w-0 truncate text-sm font-medium tracking-tight">
							{novelTitle}
						</h1>
						<Pencil
							className="size-3 shrink-0 text-muted-foreground/60 transition-colors group-hover:text-foreground"
							aria-hidden="true"
						/>
					</button>
				) : (
					<h1
						className="min-w-0 truncate text-sm font-medium tracking-tight"
						title={novelTitle}
					>
						{novelTitle}
					</h1>
				)}
				<span className="shrink-0 rounded bg-muted/80 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground select-none">
					{ROLE_LABELS[novelRole]}
				</span>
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
				{canEdit && (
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
						const disabled = !canEdit && m !== "view";
						return (
							<button
								key={m}
								type="button"
								aria-pressed={active}
								disabled={disabled}
								title={disabled ? "View-only access" : undefined}
								className={cn(
									"inline-flex items-center gap-1.5 rounded-sm px-2.5 py-1 text-xs font-medium transition-colors",
									disabled
										? "cursor-not-allowed text-muted-foreground/45"
										: "cursor-pointer",
									active
										? "bg-background text-primary"
										: !disabled &&
												"text-muted-foreground hover:text-foreground",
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
			{canEdit && showPublish && (
				<PublishNovelDialog
					novelId={novelId}
					novelTitle={novelTitle}
					onClose={() => setShowPublish(false)}
				/>
			)}
		</header>
	);
});
