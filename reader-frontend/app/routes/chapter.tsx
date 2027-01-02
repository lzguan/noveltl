import { type MouseEvent, type TouchEvent, useEffect, useRef, useState } from "react";
import {
	data,
	Link,
	redirect,
	type ShouldRevalidateFunctionArgs,
	useLocation,
	useNavigate,
} from "react-router";
import {
	AnchoredFeedbackSheet,
	ChapterFeedbackWidget,
	type FeedbackActionData,
	FeedbackModeDock,
} from "../components/ChapterFeedback";
import { revalidateUnlessSettings } from "../components/SettingsBar";
import { SiteHeader } from "../components/SiteHeader";
import { getChapter, notFound, toRouteError } from "../lib/api.server";
import {
	chapterHref,
	chapterLabel,
	isUuid,
	parseChapterNum,
	splitParagraphs,
} from "../lib/chapters";
import {
	FeedbackApiError,
	parseFeedbackFormData,
	submitChapterFeedback,
} from "../lib/feedback.server";
import {
	extractWordAnchor,
	type FeedbackAnchor,
	isDoubleTap,
	resolveCaretOffsetInElement,
	resolvePointToCaret,
	TAP_MAX_MOVE_DISTANCE_PX,
	type TapPoint,
} from "../lib/feedbackAnchor";
import { loadExternalMascot, type MascotConfig } from "../lib/mascot";
import { DEFAULT_SITE_NAME } from "../lib/site";
import { getSiteConfig } from "../lib/site.server";
import { useSiteConfig } from "../root";
import type { Route } from "./+types/chapter";

export async function loader({ params, request }: Route.LoaderArgs) {
	const { novelId } = params;
	const chapterNum = parseChapterNum(params.chapterNum);
	if (!isUuid(novelId) || chapterNum === null) notFound();

	const url = new URL(request.url);
	const rawFeedback = url.searchParams.get("feedback");
	const feedbackStatus: "thanks" | "error" | null =
		rawFeedback === "thanks" ? "thanks" : rawFeedback === "error" ? "error" : null;

	try {
		const chapter = await getChapter(novelId, chapterNum);
		const link = (nav: typeof chapter.prev) =>
			nav ? { href: chapterHref(novelId, nav.chapterNum), label: chapterLabel(nav) } : null;
		const headers: Record<string, string> =
			feedbackStatus !== null
				? { "Cache-Control": "no-store" }
				: {
						"Cache-Control":
							"public, max-age=0, s-maxage=300, stale-while-revalidate=3600",
						Vary: "Cookie",
					};
		return data(
			{
				siteName: getSiteConfig().name,
				novelId,
				novelTitle: chapter.novelTitle,
				contentsHref: `/novel/${novelId}`,
				chapterNum: chapter.chapterNum,
				contentHash: chapter.contentHash,
				title: chapterLabel(chapter),
				paragraphs: splitParagraphs(chapter.body),
				prev: link(chapter.prev),
				next: link(chapter.next),
				feedbackStatus,
			},
			{ headers },
		);
	} catch (error) {
		toRouteError(error);
	}
}

export async function action({ params, request }: Route.ActionArgs) {
	const { novelId } = params;
	const chapterNum = parseChapterNum(params.chapterNum);
	if (!isUuid(novelId) || chapterNum === null) notFound();

	const formData = await request.formData();
	const isJs = formData.get("js") === "1";
	const parsed = parseFeedbackFormData(formData);
	const noStore = { "Cache-Control": "no-store" };

	if (!parsed.ok) {
		if (isJs) {
			const payload: FeedbackActionData = { ok: false, error: parsed.error };
			return data(payload, { status: 400, headers: noStore });
		}
		return redirect(`${chapterHref(novelId, chapterNum)}?feedback=error#chapter-feedback`, {
			headers: noStore,
		});
	}

	try {
		const created = await submitChapterFeedback(novelId, chapterNum, parsed.submission, {
			forwardedFor: request.headers.get("x-forwarded-for"),
			userAgent: request.headers.get("user-agent"),
		});
		if (isJs) {
			const payload: FeedbackActionData = {
				ok: true,
				kind: parsed.submission.kind,
				emoji: parsed.submission.kind === "reaction" ? parsed.submission.emoji : undefined,
				feedbackId: created.feedbackId,
			};
			return data(payload, { headers: noStore });
		}
		return redirect(`${chapterHref(novelId, chapterNum)}?feedback=thanks#chapter-feedback`, {
			headers: noStore,
		});
	} catch (error) {
		const message =
			error instanceof FeedbackApiError
				? error.detail
				: "Could not submit feedback right now.";
		const status = error instanceof FeedbackApiError ? error.status : 502;
		if (isJs) {
			const payload: FeedbackActionData = { ok: false, error: message };
			return data(payload, { status, headers: noStore });
		}
		return redirect(`${chapterHref(novelId, chapterNum)}?feedback=error#chapter-feedback`, {
			headers: noStore,
		});
	}
}

export function headers({ loaderHeaders }: Route.HeadersArgs) {
	return loaderHeaders;
}

export function shouldRevalidate(args: ShouldRevalidateFunctionArgs): boolean {
	if (args.formMethod?.toUpperCase() === "POST" && args.formData?.get("js") === "1") {
		return false;
	}
	return revalidateUnlessSettings(args);
}

export function meta({ loaderData }: Route.MetaArgs) {
	if (!loaderData) return [{ title: DEFAULT_SITE_NAME }];
	return [{ title: `${loaderData.title} · ${loaderData.novelTitle} · ${loaderData.siteName}` }];
}

type NavLink = { href: string; label: string } | null;

function ChapterNav({
	prev,
	next,
	contentsHref,
}: {
	prev: NavLink;
	next: NavLink;
	contentsHref: string;
}) {
	const cell =
		"flex-1 rounded border border-line px-3 py-2.5 text-center no-underline hover:bg-hover";
	const disabled =
		"flex-1 rounded border border-line px-3 py-2.5 text-center text-muted opacity-50";
	return (
		<nav className="flex gap-2 text-sm" aria-label="Chapter navigation">
			{prev ? (
				<Link to={prev.href} rel="prev" className={cell} title={prev.label}>
					← Previous
				</Link>
			) : (
				<span className={disabled}>← Previous</span>
			)}
			<Link to={contentsHref} className={cell}>
				Contents
			</Link>
			{next ? (
				<Link
					to={next.href}
					rel="next"
					className={cell}
					title={next.label}
					prefetch="intent"
				>
					Next →
				</Link>
			) : (
				<span className={disabled}>Next →</span>
			)}
		</nav>
	);
}

function useArrowKeyNavigation(
	prevHref: string | null,
	nextHref: string | null,
	disabled: boolean,
) {
	const navigate = useNavigate();
	useEffect(() => {
		if (disabled) return;
		function onKeyDown(event: KeyboardEvent) {
			if (
				event.defaultPrevented ||
				event.altKey ||
				event.ctrlKey ||
				event.metaKey ||
				event.shiftKey
			) {
				return;
			}
			const target = event.target;
			if (
				target instanceof HTMLElement &&
				(target.isContentEditable ||
					["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))
			) {
				return;
			}
			const href =
				event.key === "ArrowLeft" ? prevHref : event.key === "ArrowRight" ? nextHref : null;
			if (href) {
				event.preventDefault();
				navigate(href);
			}
		}
		window.addEventListener("keydown", onKeyDown);
		return () => window.removeEventListener("keydown", onKeyDown);
	}, [navigate, prevHref, nextHref, disabled]);
}

function useChapterMascot(
	chapterKey: string,
	search: string,
	mascotModuleUrl: string,
): MascotConfig | null {
	const requestKey = `${mascotModuleUrl}:${chapterKey}:${search}`;
	const [resolved, setResolved] = useState<{
		requestKey: string;
		mascot: MascotConfig | null;
	} | null>(null);

	useEffect(() => {
		let cancelled = false;
		void loadExternalMascot(mascotModuleUrl, { chapterKey, search }).then((mascot) => {
			if (cancelled) return;
			setResolved({ requestKey, mascot });
		});
		return () => {
			cancelled = true;
		};
	}, [chapterKey, mascotModuleUrl, requestKey, search]);

	if (!resolved || resolved.requestKey !== requestKey) {
		return null;
	}
	return resolved.mascot;
}

export default function ChapterPage({ loaderData }: Route.ComponentProps) {
	const {
		novelId,
		novelTitle,
		contentsHref,
		chapterNum,
		contentHash,
		title,
		paragraphs,
		prev,
		next,
		feedbackStatus,
	} = loaderData;
	const site = useSiteConfig();
	const location = useLocation();
	const chapterKey = `${novelId}:${chapterNum}`;
	const chapterMascot = useChapterMascot(chapterKey, location.search, site.mascotModuleUrl);
	const [feedbackMode, setFeedbackMode] = useState(false);
	const [selectedAnchor, setSelectedAnchor] = useState<{
		chapterKey: string;
		anchor: FeedbackAnchor;
	} | null>(null);
	const touchStartRef = useRef<{ x: number; y: number } | null>(null);
	const lastTapRef = useRef<TapPoint | null>(null);
	const lastTouchDoubleTapAtRef = useRef<number>(0);

	const activeAnchor =
		selectedAnchor && selectedAnchor.chapterKey === chapterKey ? selectedAnchor.anchor : null;

	useArrowKeyNavigation(prev?.href ?? null, next?.href ?? null, activeAnchor !== null);

	function toggleFeedbackMode() {
		setFeedbackMode((current) => {
			if (current) {
				setSelectedAnchor(null);
			}
			return !current;
		});
	}

	function resolveArticleAnchor(
		target: EventTarget | null,
		clientX: number,
		clientY: number,
	): FeedbackAnchor | null {
		if (!(target instanceof Element)) return null;
		const paragraphEl = target.closest("p[data-paragraph-index]");
		if (!paragraphEl) return null;

		const rawIndex = paragraphEl.getAttribute("data-paragraph-index");
		if (rawIndex === null) return null;
		const paragraphIndex = Number(rawIndex);
		if (!Number.isInteger(paragraphIndex) || paragraphIndex < 0) return null;

		const paragraphText = paragraphs[paragraphIndex];
		if (!paragraphText) return null;

		const caret = resolvePointToCaret(clientX, clientY);
		const offset = caret
			? resolveCaretOffsetInElement(paragraphEl, caret.node, caret.offset)
			: null;
		return extractWordAnchor(paragraphText, paragraphIndex, offset ?? 0);
	}

	function openAnchoredSheet(anchor: FeedbackAnchor, clearSelection: boolean) {
		if (clearSelection && typeof window !== "undefined") {
			window.getSelection()?.removeAllRanges();
		}
		setSelectedAnchor({ chapterKey, anchor });
	}

	function handleArticleClick(event: MouseEvent<HTMLElement>) {
		if (!feedbackMode) return;
		const anchor = resolveArticleAnchor(event.target, event.clientX, event.clientY);
		if (anchor) {
			openAnchoredSheet(anchor, false);
		}
	}

	function handleArticleDoubleClick(event: MouseEvent<HTMLElement>) {
		if (Date.now() - lastTouchDoubleTapAtRef.current < 400) {
			return;
		}
		const anchor = resolveArticleAnchor(event.target, event.clientX, event.clientY);
		if (anchor) {
			openAnchoredSheet(anchor, true);
		}
	}

	function handleArticleTouchStart(event: TouchEvent<HTMLElement>) {
		if (feedbackMode || event.touches.length !== 1) {
			touchStartRef.current = null;
			return;
		}
		const touch = event.touches[0];
		if (!touch) {
			touchStartRef.current = null;
			return;
		}
		touchStartRef.current = { x: touch.clientX, y: touch.clientY };
	}

	function handleArticleTouchEnd(event: TouchEvent<HTMLElement>) {
		const start = touchStartRef.current;
		touchStartRef.current = null;
		if (
			feedbackMode ||
			!start ||
			event.touches.length > 0 ||
			event.changedTouches.length !== 1
		) {
			return;
		}
		const touch = event.changedTouches[0];
		if (!touch) return;
		if (
			Math.hypot(touch.clientX - start.x, touch.clientY - start.y) > TAP_MAX_MOVE_DISTANCE_PX
		) {
			lastTapRef.current = null;
			return;
		}

		const now = Date.now();
		const currentTap: TapPoint = { time: now, x: touch.clientX, y: touch.clientY };
		if (isDoubleTap(lastTapRef.current, currentTap)) {
			lastTapRef.current = null;
			const anchor = resolveArticleAnchor(event.target, touch.clientX, touch.clientY);
			if (anchor) {
				lastTouchDoubleTapAtRef.current = now;
				event.preventDefault();
				openAnchoredSheet(anchor, true);
			}
			return;
		}
		lastTapRef.current = currentTap;
	}

	function handleArticleTouchCancel() {
		touchStartRef.current = null;
	}

	const feedbackModeToggle = (
		<button
			type="button"
			aria-pressed={feedbackMode}
			onClick={toggleFeedbackMode}
			className={`rounded border px-2.5 py-1 text-xs font-medium transition ${
				feedbackMode
					? "border-ink bg-ink text-page"
					: "border-line text-muted hover:bg-hover hover:text-ink"
			}`}
		>
			{feedbackMode ? "Feedback: On" : "Feedback"}
		</button>
	);

	return (
		<>
			<SiteHeader extra={feedbackModeToggle} />
			<main className="mx-auto max-w-2xl px-4 py-5">
				<ChapterNav prev={prev} next={next} contentsHref={contentsHref} />
				<header className="mt-6 mb-6 text-center">
					<Link
						to={contentsHref}
						className="text-sm text-muted no-underline hover:underline"
					>
						{novelTitle}
					</Link>
					<h1 className="mt-1 text-xl font-semibold sm:text-2xl">
						{title === `Chapter ${chapterNum}` ? title : `${chapterNum}. ${title}`}
					</h1>
				</header>

				<article
					className={
						feedbackMode ? "chapter-text chapter-text--feedback-mode" : "chapter-text"
					}
					onClick={feedbackMode ? handleArticleClick : undefined}
					onDoubleClick={handleArticleDoubleClick}
					onTouchStart={handleArticleTouchStart}
					onTouchEnd={handleArticleTouchEnd}
					onTouchCancel={handleArticleTouchCancel}
				>
					{paragraphs.length === 0 ? (
						<p className="text-muted">No text available.</p>
					) : (
						paragraphs.map((paragraph, index) => (
							<p key={index} data-paragraph-index={index}>
								{paragraph}
							</p>
						))
					)}
				</article>

				<ChapterFeedbackWidget
					key={`${chapterKey}:${chapterMascot?.id ?? "none"}`}
					contentHash={contentHash}
					feedbackStatus={feedbackStatus}
					mascot={chapterMascot}
				/>

				<div className="mt-8 mb-6">
					<ChapterNav prev={prev} next={next} contentsHref={contentsHref} />
				</div>
			</main>

			{feedbackMode && !activeAnchor ? (
				<FeedbackModeDock onExit={toggleFeedbackMode} mascot={chapterMascot} />
			) : null}

			{activeAnchor ? (
				<AnchoredFeedbackSheet
					key={`${chapterKey}:${chapterMascot?.id ?? "none"}:${activeAnchor.paragraphIndex}:${activeAnchor.startOffset}:${activeAnchor.endOffset}`}
					anchor={activeAnchor}
					contentHash={contentHash}
					onClose={() => setSelectedAnchor(null)}
					mascot={chapterMascot}
				/>
			) : null}
		</>
	);
}
