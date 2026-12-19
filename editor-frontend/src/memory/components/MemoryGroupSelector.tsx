import type { MemoryGroup } from "@/api/models";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import {
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@/components/ui/select";
import { PlusIcon } from "lucide-react";
import { type ReactNode, useId } from "react";

export function MemoryGroupSelector({
	groups,
	selectedGroupId,
	onSelect,
	onCreate,
	trailing,
}: {
	groups: readonly MemoryGroup[];
	selectedGroupId: string;
	onSelect: (memoryGroupId: string) => void;
	onCreate: () => void;
	trailing?: ReactNode;
}) {
	const selectorId = useId();

	return (
		<div className="flex flex-wrap items-center gap-1.5 border-b p-2">
			<Label htmlFor={selectorId} className="sr-only">
				Memory group
			</Label>
			<Select value={selectedGroupId} onValueChange={onSelect}>
				<SelectTrigger id={selectorId} size="sm" className="min-w-32 flex-1">
					<SelectValue />
				</SelectTrigger>
				<SelectContent>
					{groups.map((group) => (
						<SelectItem key={group.memoryGroupId} value={group.memoryGroupId}>
							{group.memoryGroupName}
							<span className="text-muted-foreground">· {group.memoryLanguage}</span>
						</SelectItem>
					))}
				</SelectContent>
			</Select>
			<Button
				variant="outline"
				size="icon-sm"
				aria-label="Create memory group"
				title="Create memory group"
				onClick={onCreate}
			>
				<PlusIcon />
			</Button>
			{trailing}
		</div>
	);
}
