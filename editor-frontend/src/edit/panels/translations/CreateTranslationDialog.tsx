import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import {
	Dialog,
	DialogContent,
	DialogHeader,
	DialogTitle,
	DialogDescription,
} from "@/components/ui/dialog";
import {
	deriveActivePresetId,
	type ConfigFormValues,
} from "@/components/config-form/useConfigForm";
import { StageConfigForm } from "./StageConfigForm";
import { PipelineDiagram } from "./pipeline-diagram/PipelineDiagram";
import { MemoryType, PluginName } from "@/api/models";
import type {
	FormSpec,
	TranslationActionMetadata,
	TranslationJobCreateRequestInputs,
	TranslationPipelineCheck,
} from "@/api/models";
import {
	checkTranslationJobsCheckPost,
	createTranslationJobsPost,
	listActionsTranslationJobsActionsGet,
} from "@/api/endpoints/translations/translations";
import { useMemoryGroupsContext } from "@/memory/context/MemoryGroupsContext";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { useLoadEffect } from "@/lib/hooks/useLoadEffect";
import type { Loadable } from "@/lib/loadable";

type Props = {
	novelId: string;
	chapterNumbers: number[];
	onClose: () => void;
	onCreate: (jobId: string) => void;
};
type Action = { id: string; label: string; formSpec: FormSpec };
type Stage = { id: string; action: Action; config: ConfigFormValues };

function summarizeStageConfig(stage: Stage): string | null {
	const parts: string[] = [];
	const presetsNode = stage.action.formSpec.nodes.find((node) => node.kind === "presets");
	if (presetsNode && presetsNode.kind === "presets") {
		const activeId = deriveActivePresetId(
			stage.action.formSpec,
			presetsNode.presets,
			stage.config,
		);
		const matched = presetsNode.presets.find((preset) => preset.id === activeId);
		parts.push(matched ? `${matched.label} preset` : "Custom");
	}
	if (typeof stage.config.model === "string") parts.push(stage.config.model);
	if (typeof stage.config.targetLanguage === "string") parts.push(stage.config.targetLanguage);
	if (typeof stage.config.instructions === "string" && stage.config.instructions !== "") {
		parts.push("Custom instructions");
	}
	return parts.length > 0 ? parts.join(" · ") : null;
}

export function CreateTranslationDialog(props: Props) {
	const [catalog, setCatalog] = useState<Loadable<TranslationActionMetadata[]>>({
		status: "loading",
	});
	const actionsRequest = useLatestRequest();

	function loadActions() {
		return actionsRequest.run(async (signal) => {
			setCatalog({ status: "loading" });
			try {
				const response = await listActionsTranslationJobsActionsGet({ signal });
				if (!signal.aborted) {
					setCatalog(
						response.status === 200
							? { status: "ready", data: response.data.actions }
							: {
									status: "error",
									message: apiErrorMessage(
										response.data,
										"Could not load translation actions.",
									),
								},
					);
				}
			} catch (error: unknown) {
				if (!signal.aborted) {
					setCatalog({ status: "error", message: requestErrorMessage(error) });
				}
			}
		});
	}

	useLoadEffect(loadActions);
	if (catalog.status === "ready")
		return (
			<CreateTranslationForm
				{...props}
				actions={catalog.data.map((action) => ({
					id: action.name,
					label: action.label,
					formSpec: action.formSpec,
				}))}
			/>
		);
	return (
		<Dialog
			open
			onOpenChange={(open) => {
				if (!open) props.onClose();
			}}
		>
			<DialogContent>
				<DialogHeader>
					<DialogTitle>Create translation job</DialogTitle>
					<DialogDescription>Loading available translation actions.</DialogDescription>
				</DialogHeader>
				{catalog.status === "error" ? (
					<>
						<p role="alert">{catalog.message}</p>
						<Button onClick={() => void loadActions()}>Retry loading</Button>
					</>
				) : (
					<p role="status">Loading actions…</p>
				)}
			</DialogContent>
		</Dialog>
	);
}

/** null means unrestricted; an explicit empty list intentionally matches nothing. */
function MemoryFilter<T extends string>({
	title,
	allLabel,
	choices,
	value,
	onChange,
}: {
	title: string;
	allLabel: string;
	choices: T[];
	value: T[] | null;
	onChange: (value: T[] | null) => void;
}) {
	return (
		<fieldset className="space-y-2 rounded-md border p-3">
			<legend className="px-1 text-sm font-medium">{title}</legend>
			<label className="flex items-center gap-2 text-sm">
				<input
					type="checkbox"
					checked={value === null}
					onChange={(event) => onChange(event.target.checked ? null : [])}
				/>
				{allLabel}
			</label>
			{value !== null && (
				<>
					<p className="text-xs text-muted-foreground">
						Selecting none excludes all memories.
					</p>
					{choices.map((choice) => (
						<label key={choice} className="flex items-center gap-2 text-sm">
							<input
								type="checkbox"
								checked={value.includes(choice)}
								onChange={(event) =>
									onChange(
										event.target.checked
											? [...value, choice]
											: value.filter((item) => item !== choice),
									)
								}
							/>
							{choice}
						</label>
					))}
				</>
			)}
		</fieldset>
	);
}

const selectClass = "h-9 w-full rounded-md border bg-background px-2 text-sm";
const SAME_AS_MEMORY = "__same__";
function CreateTranslationForm({
	novelId,
	chapterNumbers,
	onClose,
	onCreate,
	actions,
}: Props & { actions: Action[] }) {
	const { groups, reloadGroups } = useMemoryGroupsContext();
	const [step, setStep] = useState<"inputs" | "pipeline">("inputs");
	const [submitting, setSubmitting] = useState(false);
	const submittingRef = useRef(false);
	const [error, setError] = useState<string | null>(null);
	const [stageErrors, setStageErrors] = useState<Record<number, string>>({});
	const [memoryGroup, setMemoryGroup] = useState("");
	const [termsSource, setTermsSource] = useState(SAME_AS_MEMORY);
	const [conventionsSource, setConventionsSource] = useState(SAME_AS_MEMORY);
	const [stages, setStages] = useState<Stage[]>([]);
	const [selected, setSelected] = useState("");
	const [configuring, setConfiguring] = useState<string | null>(null);
	const [excludeCurrentChapter, setExcludeCurrentChapter] = useState(true);
	const [pluginNames, setPluginNames] = useState<PluginName[] | null>(null);
	const [memoryTypes, setMemoryTypes] = useState<MemoryType[] | null>(null);
	const [advanced, setAdvanced] = useState(false);
	const [diagramOpen, setDiagramOpen] = useState(false);
	const [pending, setPending] = useState<{ index: number } | null>(null);
	const [start, setStart] = useState(
		chapterNumbers.length ? String(Math.min(...chapterNumbers)) : "",
	);
	const [end, setEnd] = useState(
		chapterNumbers.length ? String(Math.max(...chapterNumbers)) : "",
	);
	const [batchSize, setBatchSize] = useState("100");
	const termsGroup = termsSource === SAME_AS_MEMORY ? memoryGroup : termsSource;
	const conventionsGroup = conventionsSource === SAME_AS_MEMORY ? memoryGroup : conventionsSource;
	const inputs: TranslationJobCreateRequestInputs = {
		...(memoryGroup
			? {
					memories: {
						type: "memories",
						memoryGroupId: memoryGroup,
						excludeCurrentChapter,
						pluginNames,
						memoryTypes,
					},
				}
			: {}),
		...(termsGroup ? { terms: { type: "terms", memoryGroupId: termsGroup } } : {}),
		...(conventionsGroup
			? { conventions: { type: "conventions", memoryGroupId: conventionsGroup } }
			: {}),
	};
	// The backend type-checks the draft; this component only renders its answer.
	const [check, setCheck] = useState<TranslationPipelineCheck | null>(null);
	const checkRequest = useLatestRequest();
	const stageActions = stages.map((stage) => stage.action.id).join(",");
	useEffect(() => {
		void checkRequest.run(async (signal) => {
			try {
				const response = await checkTranslationJobsCheckPost(
					{
						novelId,
						// Types do not depend on the chapter range, which may be mid-edit.
						config: { batchSize: 1 },
						inputs: {
							...(memoryGroup
								? { memories: { type: "memories", memoryGroupId: memoryGroup } }
								: {}),
							...(termsGroup
								? { terms: { type: "terms", memoryGroupId: termsGroup } }
								: {}),
							...(conventionsGroup
								? {
										conventions: {
											type: "conventions",
											memoryGroupId: conventionsGroup,
										},
									}
								: {}),
						},
						stages: stageActions
							? stageActions.split(",").map((action) => ({ action }))
							: [],
					},
					{ signal },
				);
				if (!signal.aborted) setCheck(response.status === 200 ? response.data : null);
			} catch {
				if (!signal.aborted) setCheck(null);
			}
		});
		return checkRequest.abort;
	}, [checkRequest, novelId, memoryGroup, termsGroup, conventionsGroup, stageActions]);
	const addable = new Map(check?.addable.map((item) => [item.action, item.warning]));
	const validRange =
		[start, end, batchSize].every(
			(value) => value.trim() !== "" && Number.isSafeInteger(Number(value)),
		) &&
		Number(start) >= 0 &&
		Number(end) >= Number(start) &&
		Number(batchSize) > 0 &&
		Number.isSafeInteger(Number(end) + 1) &&
		chapterNumbers.some((number) => number >= Number(start) && number <= Number(end));
	function addStage() {
		const action = actions.find((item) => item.id === selected);
		if (!action || stages.length === 5) return;
		const config: ConfigFormValues = structuredClone(action.formSpec.defaults);
		const stage = { id: crypto.randomUUID(), action, config };
		setStages([...stages, stage]);
		setSelected("");
		setConfiguring(stage.id);
	}
	async function submit() {
		if (submittingRef.current) return;
		submittingRef.current = true;
		setSubmitting(true);
		setError(null);
		setStageErrors({});
		try {
			const response = await createTranslationJobsPost({
				novelId,
				config: {
					startChapterNum: Number(start),
					endChapterNum: Number(end) + 1,
					batchSize: Number(batchSize),
				},
				inputs,
				stages: stages.map((stage) => ({ action: stage.action.id, config: stage.config })),
			});
			if (response.status !== 201) {
				setError(apiErrorMessage(response.data, "Could not create translation job."));
				const data: unknown = response.data;
				if (
					typeof data === "object" &&
					data !== null &&
					"detail" in data &&
					Array.isArray(data.detail)
				) {
					const messages: Record<number, string> = {};
					for (const item of data.detail) {
						if (
							typeof item === "object" &&
							item !== null &&
							"loc" in item &&
							Array.isArray(item.loc) &&
							"msg" in item &&
							typeof item.msg === "string"
						) {
							const index = item.loc[item.loc.indexOf("stages") + 1];
							if (typeof index === "number")
								messages[index] = [messages[index], item.msg]
									.filter(Boolean)
									.join("; ");
						}
					}
					setStageErrors(messages);
				}
				return;
			}
			onCreate(response.data.jobId);
		} catch (error: unknown) {
			setError(requestErrorMessage(error));
		} finally {
			submittingRef.current = false;
			setSubmitting(false);
		}
	}
	const groupName = (id: string) =>
		groups.status === "ready"
			? (groups.data.find((group) => group.memoryGroupId === id)?.memoryGroupName ?? id)
			: id;
	const allFromSameGroup =
		memoryGroup !== "" && termsGroup === memoryGroup && conventionsGroup === memoryGroup;
	const inputSummary = [
		`Ch. ${start}–${end}`,
		`Batch ${batchSize}`,
		allFromSameGroup ? `Memory group: ${groupName(memoryGroup)}` : null,
		!allFromSameGroup && memoryGroup ? `Memories: ${groupName(memoryGroup)}` : null,
		!allFromSameGroup && termsGroup ? `Terms: ${groupName(termsGroup)}` : null,
		!allFromSameGroup && conventionsGroup
			? `Conventions: ${groupName(conventionsGroup)}`
			: null,
	]
		.filter((part): part is string => part !== null)
		.join(" · ");

	return (
		<Dialog
			open
			onOpenChange={(open) => {
				if (!open && !submitting) onClose();
			}}
		>
			<DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-3xl">
				<DialogHeader>
					<DialogTitle>Create translation job</DialogTitle>
					<DialogDescription>
						{step === "inputs"
							? "Choose source chapters and reference groups for this job."
							: "Build a translation pipeline of up to five stages."}
					</DialogDescription>
				</DialogHeader>
				<div className="flex items-center gap-2 border-b border-border pb-3 text-xs font-medium">
					<button
						type="button"
						disabled={submitting}
						onClick={() => {
							setConfiguring(null);
							setPending(null);
							setStep("inputs");
						}}
						className={cn(
							"rounded-md px-2.5 py-1 transition-colors",
							step === "inputs"
								? "bg-primary text-primary-foreground"
								: "text-muted-foreground hover:bg-muted hover:text-foreground",
						)}
					>
						1. Inputs
					</button>
					<span className="text-muted-foreground">/</span>
					<button
						type="button"
						disabled={submitting || !validRange}
						onClick={() => setStep("pipeline")}
						className={cn(
							"rounded-md px-2.5 py-1 transition-colors disabled:pointer-events-none disabled:opacity-50",
							step === "pipeline"
								? "bg-primary text-primary-foreground"
								: "text-muted-foreground hover:bg-muted hover:text-foreground",
						)}
					>
						2. Pipeline
					</button>
				</div>
				{error && (
					<p role="alert" className="text-sm text-destructive">
						{error}
					</p>
				)}
				<fieldset disabled={submitting} className="min-w-0 space-y-5">
					{step === "inputs" && (
						<>
							<section className="space-y-4 rounded-lg bg-muted/50 p-4">
								<div className="grid grid-cols-3 gap-3">
									<label className="space-y-1 text-sm">
										From chapter
										<Input
											type="number"
											min={0}
											value={start}
											onChange={(event) => setStart(event.target.value)}
										/>
									</label>
									<label className="space-y-1 text-sm">
										To chapter (inclusive)
										<Input
											type="number"
											min={0}
											value={end}
											onChange={(event) => setEnd(event.target.value)}
										/>
									</label>
									<label className="space-y-1 text-sm">
										Chapters per batch
										<Input
											type="number"
											min={1}
											value={batchSize}
											onChange={(event) => setBatchSize(event.target.value)}
										/>
									</label>
								</div>
								{!validRange && (
									<p role="alert" className="text-sm text-destructive">
										Enter a valid chapter range containing source chapters and a
										positive batch size.
									</p>
								)}
								<div className="space-y-1.5">
									<div className="flex items-end gap-2">
										<label className="flex-1 space-y-2 text-sm">
											Memory group
											<select
												className={selectClass}
												disabled={groups.status !== "ready"}
												value={memoryGroup}
												onChange={(event) => {
													setMemoryGroup(event.target.value);
													setSelected("");
												}}
											>
												<option value="">None</option>
												{groups.status === "ready" &&
													groups.data.map((group) => (
														<option
															key={group.memoryGroupId}
															value={group.memoryGroupId}
														>
															{group.memoryGroupName}
														</option>
													))}
											</select>
										</label>
										<Button
											variant="outline"
											aria-expanded={advanced}
											onClick={() => setAdvanced(!advanced)}
										>
											Advanced
										</Button>
									</div>
									<p className="text-xs text-muted-foreground">
										Supplies memories, term translations, and naming conventions
										from the same group unless overridden in Advanced.
									</p>
								</div>
								{advanced && (
									<div className="space-y-3 rounded-lg border p-3">
										<div className="grid gap-3 sm:grid-cols-2">
											<label className="space-y-2 text-sm">
												Term translations group
												<select
													className={selectClass}
													disabled={groups.status !== "ready"}
													value={termsSource}
													onChange={(event) =>
														setTermsSource(event.target.value)
													}
												>
													<option value={SAME_AS_MEMORY}>
														Same as memory group
													</option>
													<option value="">None</option>
													{groups.status === "ready" &&
														groups.data.map((group) => (
															<option
																key={group.memoryGroupId}
																value={group.memoryGroupId}
															>
																{group.memoryGroupName}
															</option>
														))}
												</select>
											</label>
											<label className="space-y-2 text-sm">
												Conventions group
												<select
													className={selectClass}
													disabled={groups.status !== "ready"}
													value={conventionsSource}
													onChange={(event) =>
														setConventionsSource(event.target.value)
													}
												>
													<option value={SAME_AS_MEMORY}>
														Same as memory group
													</option>
													<option value="">None</option>
													{groups.status === "ready" &&
														groups.data.map((group) => (
															<option
																key={group.memoryGroupId}
																value={group.memoryGroupId}
															>
																{group.memoryGroupName}
															</option>
														))}
												</select>
											</label>
										</div>
										{memoryGroup && (
											<>
												<label className="flex items-center gap-2 text-sm">
													<input
														type="checkbox"
														checked={excludeCurrentChapter}
														onChange={(event) =>
															setExcludeCurrentChapter(
																event.target.checked,
															)
														}
													/>
													Exclude memories recorded from the chapter being
													translated
												</label>
												<div className="grid grid-cols-2 gap-3">
													<MemoryFilter
														title="Plugin names"
														allLabel="All plugin names"
														choices={Object.values(PluginName)}
														value={pluginNames}
														onChange={setPluginNames}
													/>
													<MemoryFilter
														title="Memory types"
														allLabel="All memory types"
														choices={Object.values(MemoryType)}
														value={memoryTypes}
														onChange={setMemoryTypes}
													/>
												</div>
											</>
										)}
									</div>
								)}
								{groups.status === "error" && (
									<div role="alert">
										{groups.message}{" "}
										<Button variant="outline" onClick={reloadGroups}>
											Retry memory groups
										</Button>
									</div>
								)}
								{(groups.status === "idle" || groups.status === "loading") && (
									<p role="status">Loading memory groups…</p>
								)}
							</section>
							<div className="flex justify-end gap-2">
								<Button variant="outline" onClick={onClose}>
									Cancel
								</Button>
								<Button disabled={!validRange} onClick={() => setStep("pipeline")}>
									Next
								</Button>
							</div>
						</>
					)}
					{step === "pipeline" && (
						<>
							<div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-muted/50 px-3 py-2 text-xs text-muted-foreground">
								<span>{inputSummary}</span>
								<Button
									size="sm"
									variant="ghost"
									className="h-6 px-2 text-xs"
									onClick={() => {
										setConfiguring(null);
										setPending(null);
										setStep("inputs");
									}}
								>
									Edit inputs
								</Button>
							</div>
							<div className="min-w-0 space-y-3">
								<div className="flex items-center justify-between gap-2">
									<h3 className="font-medium">
										Stages{" "}
										<span className="text-muted-foreground">
											{stages.length} / 5
										</span>
									</h3>
									{check && (
										<Button
											type="button"
											size="sm"
											variant="outline"
											onClick={() => setDiagramOpen(true)}
										>
											Visualize pipeline
											{check.stages.some((stage) => stage.warning) && (
												<span
													className="ml-1.5 inline-block size-1.5 rounded-full bg-amber-500"
													aria-hidden="true"
												/>
											)}
										</Button>
									)}
								</div>
								{stages.length === 0 && (
									<p className="rounded-lg border border-dashed p-5 text-sm text-muted-foreground">
										Add your first stage below.
									</p>
								)}
								{stages.map((stage, index) => (
									<section
										key={stage.id}
										className="rounded-lg border p-4 space-y-3"
									>
										<div className="flex flex-wrap items-center gap-2">
											<h4 className="mr-auto font-medium">
												{index + 1}. {stage.action.label}
											</h4>
											<Button
												size="sm"
												variant="outline"
												onClick={() =>
													setConfiguring(
														configuring === stage.id ? null : stage.id,
													)
												}
											>
												{configuring === stage.id
													? "Cancel changes"
													: "Configure"}
											</Button>
											<Button
												size="sm"
												variant="ghost"
												aria-label={`Remove stage ${index + 1} and following stages`}
												onClick={() => setPending({ index })}
											>
												Remove
											</Button>
										</div>
										{check?.stages[index + 1]?.warning && (
											<p role="status" className="text-sm text-amber-600">
												This stage cannot run:{" "}
												{check.stages[index + 1].warning}.
											</p>
										)}
										{(() => {
											const summary = summarizeStageConfig(stage);
											return summary ? (
												<p className="text-sm">{summary}</p>
											) : null;
										})()}
										{stageErrors[index] && (
											<p role="alert" className="text-sm text-destructive">
												{stageErrors[index]}
											</p>
										)}
										{configuring === stage.id && (
											<StageConfigForm
												key={stage.id}
												spec={stage.action.formSpec}
												config={stage.config}
												onSave={(config) => {
													setStages(
														stages.map((item) =>
															item.id === stage.id
																? { ...item, config }
																: item,
														),
													);
													setConfiguring(null);
												}}
											/>
										)}
									</section>
								))}
								{pending && (
									<div
										role="alert"
										className="rounded-lg border border-destructive/40 p-3 space-y-2 text-sm"
									>
										<p>
											Remove stages {pending.index + 1}–{stages.length}?
										</p>
										<Button
											size="sm"
											variant="destructive"
											onClick={() => {
												setStages(stages.slice(0, pending.index));
												setConfiguring(null);
												setSelected("");
												setPending(null);
											}}
										>
											Remove stages
										</Button>{" "}
										<Button
											size="sm"
											variant="outline"
											onClick={() => setPending(null)}
										>
											Keep stages
										</Button>
									</div>
								)}
								{stages.length < 5 && (
									<div className="flex items-end gap-2">
										<label className="flex-1 space-y-1 text-sm">
											Add stage
											<select
												className={selectClass}
												value={selected}
												onChange={(event) =>
													setSelected(event.target.value)
												}
											>
												<option value="">Select action</option>
												{actions.map((action) => {
													const warning = addable.get(action.id);
													return (
														<option
															key={action.id}
															value={action.id}
															disabled={warning !== null}
														>
															{action.label}
															{warning ? ` (${warning})` : ""}
														</option>
													);
												})}
											</select>
										</label>
										<Button
											disabled={
												!selected ||
												pending !== null ||
												configuring !== null
											}
											onClick={addStage}
										>
											Add stage
										</Button>
									</div>
								)}
							</div>
							<div className="flex justify-between gap-2">
								<Button
									variant="outline"
									onClick={() => {
										setConfiguring(null);
										setPending(null);
										setStep("inputs");
									}}
								>
									Back
								</Button>
								<div className="flex gap-2">
									<Button variant="outline" onClick={onClose}>
										Cancel
									</Button>
									<Button
										disabled={
											!validRange ||
											submitting ||
											stages.length === 0 ||
											configuring !== null ||
											pending !== null
										}
										onClick={submit}
									>
										{submitting ? "Creating…" : "Create job"}
									</Button>
								</div>
							</div>
						</>
					)}
				</fieldset>
			</DialogContent>
			{step === "pipeline" && check && (
				<Dialog open={diagramOpen} onOpenChange={setDiagramOpen}>
					<DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-3xl">
						<DialogHeader>
							<DialogTitle>Pipeline diagram</DialogTitle>
							<DialogDescription>
								Streams flowing between stages for the current draft configuration.
							</DialogDescription>
						</DialogHeader>
						<PipelineDiagram check={check} className="" />
					</DialogContent>
				</Dialog>
			)}
		</Dialog>
	);
}
