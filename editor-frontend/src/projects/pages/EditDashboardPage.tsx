import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { readNovelsMineNovelsMineGet } from "@/api/endpoints/default/default";
import type { Novel } from "@/api/models";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
	Empty,
	EmptyContent,
	EmptyDescription,
	EmptyHeader,
	EmptyTitle,
} from "@/components/ui/empty";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { useLoadEffect } from "@/lib/hooks/useLoadEffect";
import { routeTo } from "@/routes";
import { ArrowRightIcon, PencilIcon, PlusIcon, SearchIcon, UploadIcon } from "lucide-react";
import { CreateNovelDialog } from "../components/CreateNovelDialog";
import { EditNovelMetadataDialog } from "../components/EditNovelMetadataDialog";
import { UploadChaptersDialog } from "../components/UploadChaptersDialog";

function formatLabel(value: string) {
	return value
		.split("_")
		.map((part) => part.charAt(0).toUpperCase() + part.slice(1))
		.join(" ");
}

function NovelEditCard({
	novel,
	isNew = false,
	onEdit,
}: {
	novel: Novel;
	isNew?: boolean;
	onEdit: (novel: Novel) => void;
}) {
	const author = novel.novelAuthor?.trim() || null;
	const description = novel.novelDescription?.trim() || null;

	return (
		<div className="group relative flex flex-col justify-between gap-4 rounded-xl border bg-card p-4 transition-colors hover:border-primary/40 hover:bg-accent/35">
			<Link
				to={routeTo.edit.novel(novel.novelId)}
				aria-label={`Open ${novel.novelTitle}`}
				className="absolute inset-0 rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
			/>
			<div className="space-y-1.5">
				<div className="flex items-start justify-between gap-2">
					<h2 className="line-clamp-2 text-sm font-medium leading-snug text-foreground transition-colors group-hover:text-primary">
						{novel.novelTitle}
					</h2>
					<div className="relative z-10 flex shrink-0 items-center gap-1">
						{isNew && (
							<Badge variant="secondary" className="text-[10px]">
								New
							</Badge>
						)}
						<Button
							type="button"
							variant="ghost"
							size="icon-xs"
							className="size-6 text-muted-foreground opacity-0 transition-opacity hover:bg-background/80 hover:text-foreground group-hover:opacity-100 focus-visible:opacity-100"
							aria-label={`Edit ${novel.novelTitle}`}
							title="Edit novel details"
							onClick={() => onEdit(novel)}
						>
							<PencilIcon className="size-3.5" aria-hidden="true" />
						</Button>
					</div>
				</div>
				{author && <p className="truncate text-xs text-muted-foreground">{author}</p>}
				{description && (
					<p className="line-clamp-2 pt-0.5 text-xs leading-relaxed text-muted-foreground/90">
						{description}
					</p>
				)}
			</div>

			<div className="flex items-center justify-between gap-2 pt-1 text-[11px] text-muted-foreground">
				<div className="flex items-center gap-1.5">
					<span className="rounded bg-muted px-1.5 py-0.5 font-medium uppercase tracking-wide text-foreground/80">
						{novel.languageCode}
					</span>
					<span aria-hidden="true">·</span>
					<span>{formatLabel(novel.novelType)}</span>
				</div>
				<ArrowRightIcon
					aria-hidden="true"
					className="size-3.5 shrink-0 text-primary opacity-0 transition-all group-hover:translate-x-0.5 group-hover:opacity-100"
				/>
			</div>
		</div>
	);
}

function EditDashboardSkeleton() {
	return (
		<div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
			{Array.from({ length: 6 }).map((_, i) => (
				<div
					key={i}
					className="flex flex-col justify-between gap-5 rounded-xl border bg-card p-4"
				>
					<div className="space-y-2">
						<Skeleton className="h-4 w-3/4" />
						<Skeleton className="h-3 w-1/3" />
						<Skeleton className="h-3 w-full" />
					</div>
					<div className="flex items-center gap-2">
						<Skeleton className="h-4 w-8" />
						<Skeleton className="h-3 w-16" />
					</div>
				</div>
			))}
		</div>
	);
}

function EditDashboardPage() {
	const [novels, setNovels] = useState<Novel[]>([]);
	const [loading, setLoading] = useState(true);
	const [error, setError] = useState<unknown>(null);
	const [query, setQuery] = useState("");
	const [createDialogOpen, setCreateDialogOpen] = useState(false);
	const [editingNovel, setEditingNovel] = useState<Novel | null>(null);
	const [newNovelId, setNewNovelId] = useState<string | null>(null);
	const [uploadDialogOpen, setUploadDialogOpen] = useState(false);
	const novelsRequest = useLatestRequest();

	useLoadEffect(() =>
		novelsRequest.run(async (signal, isLatest) => {
			try {
				const res = await readNovelsMineNovelsMineGet({ editable: true }, { signal });
				if (signal.aborted) return;
				if (res.status === 200) {
					setNovels(res.data);
				} else {
					setError(res.data ?? new Error("Failed to load novels."));
				}
			} catch (err) {
				if (!signal.aborted) setError(err);
			} finally {
				if (isLatest()) setLoading(false);
			}
		}),
	);

	const filteredNovels = useMemo(() => {
		const trimmed = query.trim().toLowerCase();
		if (!trimmed) return novels;
		return novels.filter(
			(novel) =>
				novel.novelTitle.toLowerCase().includes(trimmed) ||
				(novel.novelAuthor?.toLowerCase().includes(trimmed) ?? false) ||
				novel.languageCode.toLowerCase().includes(trimmed),
		);
	}, [novels, query]);

	return (
		<main className="h-full overflow-y-auto">
			<section className="mx-auto flex w-full max-w-6xl flex-col gap-6 px-6 py-8">
				<header className="flex flex-col gap-4 border-b pb-5 sm:flex-row sm:items-end sm:justify-between">
					<div className="flex flex-col gap-1">
						<h1 className="text-2xl font-semibold tracking-tight">Your Novels</h1>
						<p className="text-sm text-muted-foreground">
							Open a novel to edit chapters, review glossaries, and run translations.
						</p>
					</div>
					<div className="flex flex-wrap items-center gap-2">
						<Button
							size="sm"
							variant="outline"
							disabled={loading || novels.length === 0}
							onClick={() => setUploadDialogOpen(true)}
						>
							<UploadIcon data-icon="inline-start" />
							Upload chapters
						</Button>
						<Button
							size="sm"
							disabled={loading}
							onClick={() => setCreateDialogOpen(true)}
						>
							<PlusIcon data-icon="inline-start" />
							Create novel
						</Button>
					</div>
				</header>

				{loading && <EditDashboardSkeleton />}

				{!loading && error !== null && (
					<Empty>
						<EmptyHeader>
							<EmptyTitle>Could not load novels</EmptyTitle>
							<EmptyDescription>
								Something went wrong while fetching your novels.
							</EmptyDescription>
						</EmptyHeader>
					</Empty>
				)}

				{!loading && !error && novels.length === 0 && (
					<Empty>
						<EmptyHeader>
							<EmptyTitle>No novels yet</EmptyTitle>
							<EmptyDescription>
								Create your first novel to start uploading chapters and translating.
							</EmptyDescription>
						</EmptyHeader>
						<EmptyContent>
							<Button size="sm" onClick={() => setCreateDialogOpen(true)}>
								<PlusIcon data-icon="inline-start" />
								Create novel
							</Button>
						</EmptyContent>
					</Empty>
				)}

				{!loading && !error && novels.length > 0 && (
					<div className="flex flex-col gap-4">
						<div className="flex flex-wrap items-center justify-between gap-3">
							<div className="relative w-full max-w-xs">
								<SearchIcon
									aria-hidden="true"
									className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground"
								/>
								<Input
									type="search"
									value={query}
									onChange={(event) => setQuery(event.target.value)}
									placeholder="Filter novels..."
									aria-label="Filter novels"
									className="h-8 pl-8 text-xs"
								/>
							</div>
							<span className="text-xs text-muted-foreground tabular-nums">
								{filteredNovels.length === novels.length
									? `${novels.length} ${novels.length === 1 ? "novel" : "novels"}`
									: `${filteredNovels.length} of ${novels.length} novels`}
							</span>
						</div>

						{filteredNovels.length === 0 ? (
							<Empty>
								<EmptyHeader>
									<EmptyTitle>No matching novels</EmptyTitle>
									<EmptyDescription>
										No novels matched &ldquo;{query.trim()}&rdquo;.
									</EmptyDescription>
								</EmptyHeader>
								<EmptyContent>
									<Button
										size="sm"
										variant="outline"
										onClick={() => setQuery("")}
									>
										Clear filter
									</Button>
								</EmptyContent>
							</Empty>
						) : (
							<div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
								{filteredNovels.map((novel) => (
									<NovelEditCard
										key={novel.novelId}
										isNew={novel.novelId === newNovelId}
										novel={novel}
										onEdit={setEditingNovel}
									/>
								))}
							</div>
						)}
					</div>
				)}

				<CreateNovelDialog
					onCreated={(novel) => {
						setNovels((current) => [
							novel,
							...current.filter((item) => item.novelId !== novel.novelId),
						]);
						setNewNovelId(novel.novelId);
						setError(null);
					}}
					onOpenChange={setCreateDialogOpen}
					open={createDialogOpen}
				/>
				<UploadChaptersDialog
					novels={novels}
					onOpenChange={setUploadDialogOpen}
					open={uploadDialogOpen}
				/>
				{editingNovel !== null && (
					<EditNovelMetadataDialog
						novel={editingNovel}
						onClose={() => setEditingNovel(null)}
						onUpdated={(updated) => {
							setNovels((current) =>
								current.map((item) =>
									item.novelId === updated.novelId ? updated : item,
								),
							);
						}}
					/>
				)}
			</section>
		</main>
	);
}

export { EditDashboardPage };
