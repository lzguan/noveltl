import type { Memory, ReviewStatus } from "@/api/models";

export const REVIEW_STATUS_BADGE_CLASS: Record<ReviewStatus, string> = {
	approved: "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
	pending: "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-400",
	rejected: "border-destructive/30 bg-destructive/10 text-destructive",
};

export const MEMORY_TYPE_BADGE_CLASS: Record<Memory["memoryType"], string> = {
	fact: "border-sky-500/25 bg-sky-500/10 text-sky-700 dark:text-sky-300",
	event: "border-violet-500/25 bg-violet-500/10 text-violet-700 dark:text-violet-300",
	def: "border-teal-500/25 bg-teal-500/10 text-teal-700 dark:text-teal-300",
	rel: "border-indigo-500/25 bg-indigo-500/10 text-indigo-700 dark:text-indigo-300",
	summary: "border-amber-500/25 bg-amber-500/10 text-amber-800 dark:text-amber-300",
};
