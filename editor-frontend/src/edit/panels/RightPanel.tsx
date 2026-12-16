import { Activity, memo, useRef, useState } from "react";
import type { KeyboardEvent, PointerEvent, ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import { RightPanelTabActiveContext } from "./rightPanelTabActive";

const DEFAULT_RIGHT_PANEL_WIDTH = 448;
const MIN_RIGHT_PANEL_WIDTH = 320;
const MAX_RIGHT_PANEL_WIDTH = 840;
const KEYBOARD_RESIZE_STEP = 16;

function clampRightPanelWidth(width: number) {
	return Math.min(Math.max(width, MIN_RIGHT_PANEL_WIDTH), MAX_RIGHT_PANEL_WIDTH);
}

export type RightPanelTab = Readonly<{
	value: string;
	label: string;
	icon: LucideIcon;
	content: ReactNode;
	mountMode: "unmount" | "activity" | "always";
}>;

export const RightPanel = memo(function RightPanel({
	tabs,
}: {
	tabs: readonly [RightPanelTab, ...RightPanelTab[]];
}) {
	const dragStart = useRef<{ pointerX: number; panelWidth: number } | null>(null);
	const [panelWidth, setPanelWidth] = useState(DEFAULT_RIGHT_PANEL_WIDTH);
	const [activeTab, setActiveTab] = useState<string | null>(null);

	const open = activeTab !== null;
	const activeTabMeta = tabs.find((tab) => tab.value === activeTab) ?? null;

	function resizePanel(width: number) {
		setPanelWidth(clampRightPanelWidth(width));
	}

	function startResize(event: PointerEvent<HTMLDivElement>) {
		dragStart.current = { pointerX: event.clientX, panelWidth };
		event.currentTarget.setPointerCapture?.(event.pointerId);
	}

	function continueResize(event: PointerEvent<HTMLDivElement>) {
		if (!dragStart.current) return;
		resizePanel(dragStart.current.panelWidth + dragStart.current.pointerX - event.clientX);
	}

	function stopResize(event: PointerEvent<HTMLDivElement>) {
		dragStart.current = null;
		if (event.currentTarget.hasPointerCapture?.(event.pointerId)) {
			event.currentTarget.releasePointerCapture?.(event.pointerId);
		}
	}

	function resizeWithKeyboard(event: KeyboardEvent<HTMLDivElement>) {
		let nextWidth: number | null = null;
		if (event.key === "ArrowLeft") nextWidth = panelWidth + KEYBOARD_RESIZE_STEP;
		else if (event.key === "ArrowRight") nextWidth = panelWidth - KEYBOARD_RESIZE_STEP;
		else if (event.key === "Home") nextWidth = MIN_RIGHT_PANEL_WIDTH;
		else if (event.key === "End") nextWidth = MAX_RIGHT_PANEL_WIDTH;
		if (nextWidth === null) return;
		event.preventDefault();
		resizePanel(nextWidth);
	}

	function handleSelectTab(value: string) {
		setActiveTab((current) => (current === value ? null : value));
	}

	return (
		<div className="flex h-full min-h-0 shrink-0">
			<div
				hidden={!open}
				className={cn(
					"relative flex h-full min-h-0 shrink-0 flex-col border-l bg-sidebar",
					!open && "hidden",
				)}
				style={{ width: panelWidth }}
			>
				<div
					role="separator"
					aria-label="Resize right sidebar"
					aria-orientation="vertical"
					aria-valuemin={MIN_RIGHT_PANEL_WIDTH}
					aria-valuemax={MAX_RIGHT_PANEL_WIDTH}
					aria-valuenow={panelWidth}
					tabIndex={0}
					className="absolute inset-y-0 left-0 z-10 w-2 -translate-x-1 cursor-col-resize touch-none outline-none hover:bg-accent focus-visible:bg-accent"
					onPointerDown={startResize}
					onPointerMove={continueResize}
					onPointerUp={stopResize}
					onPointerCancel={stopResize}
					onKeyDown={resizeWithKeyboard}
				/>
				<div className="flex h-9 shrink-0 items-center border-b px-3 text-xs font-medium text-foreground">
					{activeTabMeta?.label}
				</div>
				{tabs.map((tab) => {
					const active = activeTab === tab.value;
					if (tab.mountMode === "unmount" && !active) return null;
					const content = (
						<RightPanelTabActiveContext value={active}>
							{tab.content}
						</RightPanelTabActiveContext>
					);
					return (
						<div
							key={tab.value}
							role="tabpanel"
							aria-label={tab.label}
							hidden={!active}
							className={cn(
								"min-h-0 flex-1 overflow-hidden p-0",
								!active && "hidden",
							)}
						>
							{tab.mountMode === "activity" ? (
								<Activity mode={active ? "visible" : "hidden"}>{content}</Activity>
							) : (
								content
							)}
						</div>
					);
				})}
			</div>
			<TooltipProvider delayDuration={300}>
				<div
					role="tablist"
					aria-label="Right sidebar"
					aria-orientation="vertical"
					className="flex w-10 shrink-0 flex-col items-center gap-1 border-l bg-sidebar py-1.5"
				>
					{tabs.map((tab) => {
						const selected = activeTab === tab.value;
						const Icon = tab.icon;
						return (
							<Tooltip key={tab.value}>
								<TooltipTrigger asChild>
									<button
										type="button"
										role="tab"
										aria-selected={selected}
										aria-label={tab.label}
										onClick={() => handleSelectTab(tab.value)}
										className={cn(
											"relative flex size-8 cursor-pointer items-center justify-center rounded-md transition-colors",
											selected
												? "bg-primary/10 text-primary"
												: "text-muted-foreground hover:bg-sidebar-accent hover:text-foreground",
										)}
									>
										{selected && (
											<span
												aria-hidden="true"
												className="absolute inset-y-1.5 -right-1 w-0.5 rounded-l bg-primary"
											/>
										)}
										<Icon className="size-4" aria-hidden="true" />
									</button>
								</TooltipTrigger>
								<TooltipContent side="left" sideOffset={6}>
									{tab.label}
								</TooltipContent>
							</Tooltip>
						);
					})}
				</div>
			</TooltipProvider>
		</div>
	);
});
