import type { ReactNode } from "react";

import { Checkbox } from "@/components/ui/checkbox";
import { FieldError, FieldLabel } from "@/components/ui/field";
import { cn } from "@/lib/utils";

export function NestedOption({
	id,
	label,
	description,
	error,
	checked,
	disabled,
	onCheckedChange,
	children,
}: {
	id: string;
	label: string;
	description?: string | null;
	error?: string;
	checked: boolean;
	disabled?: boolean;
	onCheckedChange: (checked: boolean) => void;
	children?: ReactNode;
}) {
	return (
		<div className="space-y-1.5">
			<div className="flex items-start gap-2">
				<Checkbox
					id={id}
					checked={checked}
					disabled={disabled}
					className="mt-0.5"
					onCheckedChange={(next) => onCheckedChange(next === true)}
				/>
				<div className="min-w-0 flex-1 space-y-0.5">
					<FieldLabel
						htmlFor={id}
						className={cn(
							"cursor-pointer text-sm leading-snug font-normal",
							disabled && "cursor-not-allowed text-muted-foreground",
						)}
					>
						{label}
					</FieldLabel>
					{description && (
						<p className="text-xs leading-snug text-muted-foreground">{description}</p>
					)}
					{error && <FieldError errors={[{ message: error }]} />}
				</div>
			</div>
			{checked && children && (
				<div className="ml-2 space-y-2 border-l border-border pl-4 pt-0.5">{children}</div>
			)}
		</div>
	);
}
