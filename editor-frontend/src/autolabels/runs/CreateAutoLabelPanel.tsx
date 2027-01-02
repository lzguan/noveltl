import { useState } from "react";
import { ChevronRight, RefreshCw } from "lucide-react";
import type { NerModelCatalogEntry } from "@/api/models";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
	Select,
	SelectContent,
	SelectGroup,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import type { ChapterFilter } from "./autoLabelRunsState";
import {
	AutoLabelParamsForm,
	type AutoLabelParams,
	createDefaultAutoLabelParams,
	modelHasAdvancedSettings,
} from "./AutoLabelParamsForm";
import type { AutoLabelModelsState } from "./useAutoLabelModels";

function parseChapterNum(value: string): number | undefined {
	const trimmed = value.trim();
	if (!trimmed) return undefined;
	const parsed = Number.parseInt(trimmed, 10);
	return Number.isNaN(parsed) ? undefined : parsed;
}

function makeChapterFilter(start: string, end: string): ChapterFilter {
	return {
		start: parseChapterNum(start),
		end: parseChapterNum(end),
	};
}

export function CreateAutoLabelPanel({
	modelsState,
	onReloadModels,
	onCreateRun,
	onCancel,
	submitting = false,
	disabled,
}: {
	modelsState: AutoLabelModelsState;
	onReloadModels: () => void;
	onCreateRun: (
		modelName: string,
		params: AutoLabelParams,
		filter: ChapterFilter,
	) => Promise<string | null> | string | null;
	onCancel?: () => void;
	submitting?: boolean;
	disabled?: boolean;
}) {
	const [selectedModelName, setSelectedModelName] = useState<string | null>(null);
	const [params, setParams] = useState<AutoLabelParams | null>(null);
	const [paramsValid, setParamsValid] = useState(true);
	const [advancedOpen, setAdvancedOpen] = useState(false);
	const [start, setStart] = useState("");
	const [end, setEnd] = useState("");
	const [error, setError] = useState<string | null>(null);

	if (modelsState.status === "idle" || modelsState.status === "loading") {
		return (
			<section aria-busy="true" className="flex flex-col gap-3">
				<Skeleton className="h-8 w-full" />
				<Skeleton className="h-8 w-full" />
				<Skeleton className="h-8 w-full" />
			</section>
		);
	}

	if (modelsState.status === "unavailable") {
		const notConfigured = modelsState.reason === "not_configured";
		return (
			<section className="flex flex-col gap-3">
				<Alert>
					<AlertTitle>
						{notConfigured
							? "Autolabeling is not configured"
							: "NER service is unavailable"}
					</AlertTitle>
					<AlertDescription>
						{notConfigured
							? "This server does not have an NER service configured. Existing runs can still be previewed and promoted."
							: "Could not reach the NER service to load available models. Existing runs can still be previewed and promoted."}
					</AlertDescription>
				</Alert>
				{!notConfigured && (
					<Button
						type="button"
						size="sm"
						variant="outline"
						className="self-start"
						onClick={onReloadModels}
					>
						<RefreshCw data-icon="inline-start" />
						Retry
					</Button>
				)}
			</section>
		);
	}

	if (modelsState.status === "error") {
		return (
			<section className="flex flex-col gap-3">
				<Alert variant="destructive">
					<AlertTitle>Could not load models</AlertTitle>
					<AlertDescription>{modelsState.message}</AlertDescription>
				</Alert>
				<Button
					type="button"
					size="sm"
					variant="outline"
					className="self-start"
					onClick={onReloadModels}
				>
					<RefreshCw data-icon="inline-start" />
					Retry
				</Button>
			</section>
		);
	}

	const models = modelsState.models;
	const selectedModel: NerModelCatalogEntry | null =
		selectedModelName === null
			? null
			: (models.find((candidate) => candidate.name === selectedModelName) ?? null);
	const effectiveParams = selectedModel === null ? null : params;
	const controlsDisabled = Boolean(disabled) || submitting;

	const reset = () => {
		setSelectedModelName(null);
		setParams(null);
		setParamsValid(true);
		setAdvancedOpen(false);
		setStart("");
		setEnd("");
		setError(null);
	};

	if (models.length === 0) {
		return (
			<section className="flex flex-col gap-3">
				<Alert>
					<AlertTitle>No models available</AlertTitle>
					<AlertDescription>
						The NER service reported no models available for autolabeling.
					</AlertDescription>
				</Alert>
				<Button
					type="button"
					size="sm"
					variant="outline"
					className="self-start"
					onClick={onReloadModels}
				>
					<RefreshCw data-icon="inline-start" />
					Refresh
				</Button>
			</section>
		);
	}

	return (
		<section className="flex flex-col gap-3">
			<div className="flex flex-col gap-1.5">
				<Label className="text-xs font-medium" htmlFor="autolabel-model">
					Model
				</Label>
				<Select
					value={selectedModel?.name ?? ""}
					disabled={controlsDisabled}
					onValueChange={(modelName) => {
						setAdvancedOpen(false);
						setParamsValid(true);
						setError(null);
						const model = models.find((candidate) => candidate.name === modelName);
						if (!model) {
							setSelectedModelName(null);
							setParams(null);
							return;
						}
						setSelectedModelName(model.name);
						setParams(createDefaultAutoLabelParams(model));
					}}
				>
					<SelectTrigger id="autolabel-model" size="sm" className="w-full">
						<SelectValue placeholder="Select a model..." />
					</SelectTrigger>
					<SelectContent>
						<SelectGroup>
							{models.map((model) => (
								<SelectItem key={model.name} value={model.name}>
									{model.label || model.name}
								</SelectItem>
							))}
						</SelectGroup>
					</SelectContent>
				</Select>
				{selectedModel?.description && (
					<p className="text-xs text-muted-foreground">{selectedModel.description}</p>
				)}
			</div>

			<div className="flex flex-col gap-1.5">
				<Label className="text-xs font-medium">Chapters</Label>
				<div className="flex items-center gap-1.5">
					<Input
						className="h-8 min-w-0 text-xs"
						inputMode="numeric"
						placeholder="Start"
						aria-label="Start chapter"
						value={start}
						disabled={controlsDisabled}
						onChange={(event) => setStart(event.target.value)}
					/>
					<span className="text-xs text-muted-foreground">to</span>
					<Input
						className="h-8 min-w-0 text-xs"
						inputMode="numeric"
						placeholder="End"
						aria-label="End chapter"
						value={end}
						disabled={controlsDisabled}
						onChange={(event) => setEnd(event.target.value)}
					/>
				</div>
			</div>

			<Collapsible
				open={advancedOpen}
				onOpenChange={setAdvancedOpen}
				className="rounded-lg border border-border bg-card"
			>
				<CollapsibleTrigger asChild>
					<Button
						type="button"
						size="sm"
						variant="ghost"
						className="h-8 w-full justify-start px-2.5 text-xs"
						disabled={
							controlsDisabled ||
							!selectedModel ||
							!modelHasAdvancedSettings(selectedModel)
						}
					>
						<ChevronRight
							data-icon="inline-start"
							className={cn("transition-transform", advancedOpen && "rotate-90")}
						/>
						Advanced Settings
					</Button>
				</CollapsibleTrigger>
				<CollapsibleContent className="border-t p-3">
					{effectiveParams &&
						selectedModel &&
						modelHasAdvancedSettings(selectedModel) && (
							<AutoLabelParamsForm
								key={selectedModel.name}
								model={selectedModel}
								value={effectiveParams}
								onChange={setParams}
								onValidityChange={setParamsValid}
								disabled={controlsDisabled}
							/>
						)}
				</CollapsibleContent>
			</Collapsible>

			{error !== null && (
				<p role="alert" className="text-xs text-destructive">
					{error}
				</p>
			)}

			<div className="flex justify-end gap-2">
				<Button
					type="button"
					size="sm"
					variant="outline"
					onClick={() => {
						reset();
						onCancel?.();
					}}
					disabled={controlsDisabled}
				>
					Cancel
				</Button>
				<Button
					type="button"
					size="sm"
					disabled={
						controlsDisabled ||
						selectedModel === null ||
						effectiveParams === null ||
						!paramsValid
					}
					onClick={() => {
						if (!selectedModel || !effectiveParams || !paramsValid || controlsDisabled)
							return;
						setError(null);
						void Promise.resolve(
							onCreateRun(
								selectedModel.name,
								effectiveParams,
								makeChapterFilter(start, end),
							),
						).then((createError) => {
							if (createError !== null) {
								setError(createError);
								return;
							}
							reset();
						});
					}}
				>
					{submitting ? "Creating..." : "Create"}
				</Button>
			</div>
		</section>
	);
}
