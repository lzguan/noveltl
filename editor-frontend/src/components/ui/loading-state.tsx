import { LoaderCircle } from "lucide-react";
import { cn } from "@/lib/utils";

export function LoadingState({
	label = "Loading…",
	className,
}: {
	label?: string;
	className?: string;
}) {
	return (
		<div
			role="status"
			aria-live="polite"
			className={cn(
				"flex items-center justify-center gap-2 text-sm text-muted-foreground",
				className,
			)}
		>
			<LoaderCircle className="size-4 shrink-0 animate-spin" aria-hidden="true" />
			<span>{label}</span>
		</div>
	);
}
