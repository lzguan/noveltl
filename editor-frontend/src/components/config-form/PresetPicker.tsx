import type { FormPreset } from "@/api/models";
import { cn } from "@/lib/utils";

export function PresetPicker({
	label = "Preset",
	presets,
	activeId,
	onSelect,
	disabled,
}: {
	label?: string;
	presets: readonly FormPreset[];
	activeId: string;
	onSelect: (preset: FormPreset) => void;
	disabled?: boolean;
}) {
	const activePreset = presets.find((preset) => preset.id === activeId);
	const isCustom = activePreset === undefined;

	return (
		<div className="space-y-1.5">
			<div
				className="flex flex-wrap items-center gap-1.5"
				role="radiogroup"
				aria-label={label}
			>
				<span className="mr-1 text-xs font-medium text-muted-foreground">{label}</span>
				{presets.map((preset) => {
					const active = preset.id === activeId;
					return (
						<button
							key={preset.id}
							type="button"
							role="radio"
							aria-checked={active}
							disabled={disabled}
							className={cn(
								"rounded-md border px-2.5 py-1 text-xs font-medium transition-colors",
								active
									? "border-primary bg-primary text-primary-foreground"
									: "border-border bg-background text-foreground hover:bg-muted",
								disabled && "pointer-events-none opacity-50",
							)}
							onClick={() => onSelect(preset)}
						>
							{preset.label}
						</button>
					);
				})}
				<span
					role="radio"
					aria-checked={isCustom}
					aria-disabled="true"
					className={cn(
						"rounded-md border px-2.5 py-1 text-xs font-medium",
						isCustom
							? "border-primary/60 bg-primary/10 text-primary"
							: "border-dashed border-border text-muted-foreground",
					)}
				>
					Custom
				</span>
			</div>
			{activePreset?.description && (
				<p className="text-xs text-muted-foreground">{activePreset.description}</p>
			)}
		</div>
	);
}
