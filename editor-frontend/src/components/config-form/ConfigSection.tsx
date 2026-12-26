import { ChevronRightIcon } from "lucide-react";
import { useState, type ReactNode } from "react";

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { cn } from "@/lib/utils";

export function ConfigSection({
	title,
	summary,
	collapsible = false,
	defaultOpen = true,
	actions,
	children,
	className,
}: {
	title: string;
	summary?: string;
	collapsible?: boolean;
	defaultOpen?: boolean;
	actions?: ReactNode;
	children: ReactNode;
	className?: string;
}) {
	const [open, setOpen] = useState(defaultOpen);

	if (!collapsible) {
		return (
			<section className={cn("rounded-lg border border-border bg-card/50 p-3", className)}>
				<div className="mb-2.5 flex items-center justify-between gap-2">
					<h4 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
						{title}
					</h4>
					{actions}
				</div>
				<div className="space-y-2.5">{children}</div>
			</section>
		);
	}

	return (
		<Collapsible
			open={open}
			onOpenChange={setOpen}
			className={cn("rounded-lg border border-border bg-card/50", className)}
		>
			<div className="flex items-center justify-between gap-2 px-3 py-2">
				<CollapsibleTrigger
					type="button"
					className="flex flex-1 items-center gap-1.5 text-left text-xs font-semibold tracking-wide text-muted-foreground uppercase hover:text-foreground"
				>
					<ChevronRightIcon
						className={cn("size-3.5 transition-transform", open && "rotate-90")}
					/>
					<span>{title}</span>
					{summary && (
						<span className="ml-1 font-normal normal-case tracking-normal text-muted-foreground">
							· {summary}
						</span>
					)}
				</CollapsibleTrigger>
				{actions}
			</div>
			<CollapsibleContent className="border-t border-border px-3 py-2.5">
				<div className="space-y-2.5">{children}</div>
			</CollapsibleContent>
		</Collapsible>
	);
}
