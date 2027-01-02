import { data, Form, Link, redirect } from "react-router";
import {
	AdminApiError,
	type AdminFeedbackKind,
	clearAdminCookie,
	listAdminFeedback,
	listAdminNovels,
	readAdminToken,
} from "../lib/admin.server";
import { chapterHref, isUuid } from "../lib/chapters";
import { getFeedbackIssueCategoryLabel } from "../lib/feedbackAnchor";
import type { Route } from "./+types/admin.feedback";

const NO_STORE_HEADERS = { "Cache-Control": "no-store" };
const FEEDBACK_PAGE_SIZE = 50;

function redirectToLogin(clearCookie: boolean) {
	const headers: Record<string, string> = { ...NO_STORE_HEADERS };
	if (clearCookie) {
		headers["Set-Cookie"] = clearAdminCookie();
	}
	return redirect("/admin/login", { headers });
}

function parseFeedbackKind(value: string | null): AdminFeedbackKind | null {
	if (value === "reaction" || value === "issue" || value === "comment") {
		return value;
	}
	return null;
}

function formatTimestamp(iso: string): string {
	const parsed = new Date(iso);
	if (Number.isNaN(parsed.getTime())) return iso;
	return parsed.toISOString().replace("T", " ").slice(0, 16) + " UTC";
}

function buildFeedbackHref(params: {
	novelId?: string | null;
	kind?: AdminFeedbackKind | null;
	before?: string | null;
}): string {
	const search = new URLSearchParams();
	if (params.novelId) search.set("novelId", params.novelId);
	if (params.kind) search.set("kind", params.kind);
	if (params.before) search.set("before", params.before);
	const query = search.toString();
	return query ? `/admin/feedback?${query}` : "/admin/feedback";
}

export async function loader({ request }: Route.LoaderArgs) {
	const token = readAdminToken(request.headers.get("Cookie"));
	if (!token) {
		throw redirectToLogin(false);
	}

	const url = new URL(request.url);
	const rawNovelId = url.searchParams.get("novelId")?.trim() || null;
	const novelId = rawNovelId && isUuid(rawNovelId) ? rawNovelId : null;
	const kind = parseFeedbackKind(url.searchParams.get("kind")?.trim() || null);
	const before = url.searchParams.get("before")?.trim() || null;

	try {
		const [novels, feedback] = await Promise.all([
			listAdminNovels(token),
			listAdminFeedback(token, {
				novelId,
				kind,
				before,
				limit: FEEDBACK_PAGE_SIZE,
			}),
		]);
		return data(
			{
				novels,
				items: feedback.items,
				nextCursor: feedback.nextCursor,
				filters: { novelId, kind, before },
			},
			{ headers: NO_STORE_HEADERS },
		);
	} catch (error) {
		if (error instanceof AdminApiError && (error.status === 401 || error.status === 503)) {
			throw redirectToLogin(true);
		}
		throw error;
	}
}

export function headers() {
	return NO_STORE_HEADERS;
}

export function meta() {
	return [{ title: "Feedback · Admin · Reader" }];
}

export default function AdminFeedbackPage({ loaderData }: Route.ComponentProps) {
	const { novels, items, nextCursor, filters } = loaderData;
	const hasFilters = Boolean(filters.novelId || filters.kind || filters.before);

	return (
		<>
			<header className="border-b border-line">
				<div className="mx-auto flex max-w-4xl flex-wrap items-center justify-between gap-3 px-4 py-3">
					<div className="flex items-center gap-4">
						<span className="font-semibold text-ink">Reader Admin</span>
						<Link to="/admin/dashboard" className="text-sm">
							Dashboard
						</Link>
						<Link to="/" className="text-sm">
							Public library
						</Link>
					</div>
					<Form method="post" action="/admin/dashboard">
						<input type="hidden" name="intent" value="logout" />
						<button
							type="submit"
							className="cursor-pointer rounded border border-line px-3 py-1 text-sm hover:bg-hover"
						>
							Sign out
						</button>
					</Form>
				</div>
			</header>

			<main className="mx-auto max-w-4xl space-y-6 px-4 py-6">
				<div className="flex flex-wrap items-baseline justify-between gap-3">
					<h1 className="text-lg font-semibold">Reader Feedback</h1>
					<span className="text-xs text-muted">
						Showing {items.length} {items.length === 1 ? "item" : "items"}
					</span>
				</div>

				<Form
					method="get"
					className="flex flex-wrap items-end gap-3 rounded border border-line p-3"
				>
					<div className="min-w-48 flex-1">
						<label htmlFor="filter-novel" className="mb-1 block text-xs text-muted">
							Novel
						</label>
						<select
							id="filter-novel"
							name="novelId"
							defaultValue={filters.novelId ?? ""}
							className="w-full rounded border border-line bg-page px-2.5 py-1.5 text-sm text-ink"
						>
							<option value="">All novels</option>
							{novels.map((novel) => (
								<option key={novel.novelId} value={novel.novelId}>
									{novel.title}
								</option>
							))}
						</select>
					</div>

					<div className="w-40">
						<label htmlFor="filter-kind" className="mb-1 block text-xs text-muted">
							Kind
						</label>
						<select
							id="filter-kind"
							name="kind"
							defaultValue={filters.kind ?? ""}
							className="w-full rounded border border-line bg-page px-2.5 py-1.5 text-sm text-ink"
						>
							<option value="">All kinds</option>
							<option value="issue">Issue</option>
							<option value="comment">Comment</option>
							<option value="reaction">Reaction</option>
						</select>
					</div>

					<div className="flex items-center gap-2">
						<button
							type="submit"
							className="cursor-pointer rounded border border-line px-3 py-1.5 text-sm font-medium hover:bg-hover"
						>
							Filter
						</button>
						{hasFilters ? (
							<Link
								to="/admin/feedback"
								className="rounded border border-line px-3 py-1.5 text-sm text-muted no-underline hover:bg-hover hover:text-ink"
							>
								Reset
							</Link>
						) : null}
					</div>
				</Form>

				{items.length === 0 ? (
					<p className="text-sm text-muted">No feedback matches the current filters.</p>
				) : (
					<ul className="space-y-3">
						{items.map((item) => (
							<li
								key={item.feedbackId}
								className="space-y-2 rounded border border-line p-4"
							>
								<div className="flex flex-wrap items-baseline justify-between gap-2 text-xs">
									<div className="flex flex-wrap items-center gap-2">
										<span className="rounded border border-line px-1.5 py-0.5 font-medium uppercase">
											{item.kind}
										</span>
										{item.category ? (
											<span className="rounded bg-hover px-1.5 py-0.5 text-muted">
												{getFeedbackIssueCategoryLabel(item.category)}
											</span>
										) : null}
										{item.emoji ? (
											<span className="rounded bg-hover px-1.5 py-0.5 text-muted">
												{item.emoji}
											</span>
										) : null}
										<Link
											to={chapterHref(item.novelId, item.chapterNum)}
											className="font-medium text-ink"
										>
											{item.novelTitle} · Ch. {item.chapterNum}
										</Link>
									</div>
									<time dateTime={item.createdAt} className="text-muted">
										{formatTimestamp(item.createdAt)}
									</time>
								</div>

								{item.anchor ? (
									<blockquote className="border-l-2 border-line pl-3 text-xs text-muted">
										<p className="text-ink">
											&ldquo;{item.anchor.quote}&rdquo;
										</p>
										<p className="mt-0.5">
											Paragraph {item.anchor.paragraphIndex + 1}, offsets{" "}
											{item.anchor.startOffset}–{item.anchor.endOffset}
										</p>
									</blockquote>
								) : null}

								{item.message ? (
									<p className="whitespace-pre-wrap text-sm">{item.message}</p>
								) : null}

								<p className="font-mono text-[11px] text-muted">
									client {item.clientHash.slice(0, 10)} · content{" "}
									{item.contentHash.slice(0, 10)}
									{item.externalVersion
										? ` · version ${item.externalVersion}`
										: ""}
								</p>
							</li>
						))}
					</ul>
				)}

				{filters.before || nextCursor ? (
					<nav
						aria-label="Feedback pagination"
						className="flex items-center justify-between gap-3 border-t border-line pt-4 text-sm"
					>
						{filters.before ? (
							<Link
								to={buildFeedbackHref({
									novelId: filters.novelId,
									kind: filters.kind,
								})}
								className="rounded border border-line px-3 py-1.5 no-underline hover:bg-hover"
							>
								← Newest
							</Link>
						) : (
							<span />
						)}
						{nextCursor ? (
							<Link
								to={buildFeedbackHref({
									novelId: filters.novelId,
									kind: filters.kind,
									before: nextCursor,
								})}
								className="rounded border border-line px-3 py-1.5 no-underline hover:bg-hover"
							>
								Older feedback →
							</Link>
						) : null}
					</nav>
				) : null}
			</main>
		</>
	);
}
