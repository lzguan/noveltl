import {
	addMemoryJobMemoryAgentJobsPost,
	readMemoryJobFormSpecMemoryAgentJobsFormSpecGet,
} from "@/api/endpoints/default/default";
import {
	ModelName,
	type CreateMemoryJob,
	type FormSpec,
	type FormValue,
	type MemoryJobUIConfig,
} from "@/api/models";
import { ConfigFormRenderer } from "@/components/config-form/ConfigFormRenderer";
import {
	parseFastApiFieldErrors,
	useConfigForm,
	type ConfigFormValues,
} from "@/components/config-form/useConfigForm";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { useLoadEffect } from "@/lib/hooks/useLoadEffect";
import { LoaderCircleIcon, PlaySquareIcon } from "lucide-react";
import { useState, type FormEvent } from "react";

type CreateMemoryJobFormProps = {
	memoryGroupId: string;
	onCreated: (memoryJobId: string) => Promise<void>;
	closeDialog: () => void;
};

const MODEL_NAME_VALUES: readonly ModelName[] = Object.values(ModelName);

function readBool(values: ConfigFormValues, key: string): boolean | undefined {
	const value: FormValue | undefined = values[key];
	return typeof value === "boolean" ? value : undefined;
}

function readNumber(values: ConfigFormValues, key: string): number | undefined {
	const value: FormValue | undefined = values[key];
	return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

function readModelName(values: ConfigFormValues, key: string): ModelName | undefined {
	const value: FormValue | undefined = values[key];
	return MODEL_NAME_VALUES.find((item) => item === value);
}

function toMemoryJobUIConfig(values: ConfigFormValues): MemoryJobUIConfig {
	return {
		recordMemories: readBool(values, "recordMemories"),
		recordModel: readModelName(values, "recordModel"),
		trackSummaries: readBool(values, "trackSummaries"),
		trackTerms: readBool(values, "trackTerms"),
		trackDefinitions: readBool(values, "trackDefinitions"),
		trackArtifacts: readBool(values, "trackArtifacts"),
		trackRelations: readBool(values, "trackRelations"),
		trackAliases: readBool(values, "trackAliases"),
		trackEvents: readBool(values, "trackEvents"),
		trackGender: readBool(values, "trackGender"),
		trackGenderPerceptions: readBool(values, "trackGenderPerceptions"),
		trackGenderEvents: readBool(values, "trackGenderEvents"),
		genderEventsKeepFirst: readNumber(values, "genderEventsKeepFirst"),
		genderEventsKeepRolling: readNumber(values, "genderEventsKeepRolling"),
		trackCharacterAttributes: readBool(values, "trackCharacterAttributes"),
		trackAppearance: readBool(values, "trackAppearance"),
		trackCultivation: readBool(values, "trackCultivation"),
		trackImpersonation: readBool(values, "trackImpersonation"),
		summarizeConventions: readBool(values, "summarizeConventions"),
		conventionsModel: readModelName(values, "conventionsModel"),
		translateTerms: readBool(values, "translateTerms"),
		translationModel: readModelName(values, "translationModel"),
		includeConventions: readBool(values, "includeConventions"),
	};
}

function LoadedCreateMemoryJobForm({
	spec,
	memoryGroupId,
	onCreated,
	closeDialog,
}: CreateMemoryJobFormProps & { spec: FormSpec }) {
	const [startChapterNum, setStartChapterNum] = useState("");
	const [endChapterNum, setEndChapterNum] = useState("");
	const [rangeErrors, setRangeErrors] = useState<{ start?: string; end?: string }>({});
	const form = useConfigForm(spec);
	const isSubmitting = form.isDisabled;

	function validateChapterRange(): boolean {
		const nextErrors: { start?: string; end?: string } = {};
		if (startChapterNum !== "" && Number(startChapterNum) < 0) {
			nextErrors.start = "Must be zero or greater.";
		}
		if (endChapterNum !== "") {
			if (Number(endChapterNum) < 0) {
				nextErrors.end = "Must be zero or greater.";
			} else if (startChapterNum !== "" && Number(endChapterNum) < Number(startChapterNum)) {
				nextErrors.end = "Must not precede the start chapter.";
			}
		}
		setRangeErrors(nextErrors);
		return nextErrors.start === undefined && nextErrors.end === undefined;
	}

	async function handleSubmit(event: FormEvent<HTMLFormElement>) {
		event.preventDefault();
		if (isSubmitting || !validateChapterRange()) return;

		const uiConfig = toMemoryJobUIConfig(form.values);
		if (
			!uiConfig.recordMemories &&
			!uiConfig.summarizeConventions &&
			!uiConfig.translateTerms
		) {
			form.failAction("Select at least one stage.");
			return;
		}

		const payload: CreateMemoryJob = {
			memoryGroupId,
			startChapterNum: startChapterNum === "" ? null : Number(startChapterNum),
			endChapterNum: endChapterNum === "" ? null : Number(endChapterNum),
			config: uiConfig,
		};

		form.startAction("Creating job…");
		try {
			const response = await addMemoryJobMemoryAgentJobsPost(payload);
			if (response.status !== 201) {
				const fieldErrors = parseFastApiFieldErrors(response.data, ["body", "config"]);
				form.failAction(
					apiErrorMessage(response.data, "Could not create the job."),
					fieldErrors,
				);
				return;
			}
			await onCreated(response.data.memoryJobId);
			form.finishAction();
			closeDialog();
		} catch (error: unknown) {
			form.failAction(requestErrorMessage(error));
		}
	}

	function handleOpenChange(open: boolean) {
		if (!open && !isSubmitting) closeDialog();
	}

	return (
		<Dialog open onOpenChange={handleOpenChange}>
			<DialogContent
				className="max-h-[calc(100vh-2rem)] overflow-y-auto sm:max-w-2xl"
				showCloseButton={!isSubmitting}
			>
				<DialogHeader>
					<DialogTitle>Create memory-agent job</DialogTitle>
					<DialogDescription>
						Choose the chapter range, stages, and tracking options. The job will not
						start until you click Start.
					</DialogDescription>
				</DialogHeader>
				<form
					className="flex flex-col gap-4"
					onSubmit={(event) => {
						void handleSubmit(event);
					}}
				>
					<FieldGroup className="gap-3">
						<div className="grid grid-cols-2 gap-2">
							<Field data-invalid={Boolean(rangeErrors.start)}>
								<FieldLabel htmlFor="memory-job-start-chapter">
									Start chapter
								</FieldLabel>
								<Input
									id="memory-job-start-chapter"
									type="number"
									min={0}
									placeholder="First"
									disabled={isSubmitting}
									value={startChapterNum}
									onChange={(event) => {
										setStartChapterNum(event.target.value);
										setRangeErrors((prev) => ({ ...prev, start: undefined }));
									}}
								/>
								{rangeErrors.start && (
									<FieldError errors={[{ message: rangeErrors.start }]} />
								)}
							</Field>
							<Field data-invalid={Boolean(rangeErrors.end)}>
								<FieldLabel htmlFor="memory-job-end-chapter">
									End chapter
								</FieldLabel>
								<Input
									id="memory-job-end-chapter"
									type="number"
									min={0}
									placeholder="Last"
									disabled={isSubmitting}
									value={endChapterNum}
									onChange={(event) => {
										setEndChapterNum(event.target.value);
										setRangeErrors((prev) => ({ ...prev, end: undefined }));
									}}
								/>
								{rangeErrors.end && (
									<FieldError errors={[{ message: rangeErrors.end }]} />
								)}
							</Field>
						</div>

						<ConfigFormRenderer spec={spec} form={form} />
					</FieldGroup>

					<DialogFooter>
						<Button
							type="button"
							variant="outline"
							disabled={isSubmitting}
							onClick={closeDialog}
						>
							Cancel
						</Button>
						<Button type="submit" disabled={isSubmitting}>
							{isSubmitting ? (
								<LoaderCircleIcon className="animate-spin" />
							) : (
								<PlaySquareIcon />
							)}
							{isSubmitting ? "Creating…" : "Create job"}
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}

export function CreateMemoryJobForm(props: CreateMemoryJobFormProps) {
	const [spec, setSpec] = useState<FormSpec | null>(null);
	const [specError, setSpecError] = useState<string | null>(null);

	const specRequest = useLatestRequest();

	useLoadEffect(() =>
		specRequest.run(async (signal) => {
			try {
				const response = await readMemoryJobFormSpecMemoryAgentJobsFormSpecGet({ signal });
				if (signal.aborted) return;
				if (response.status !== 200) {
					setSpecError(
						apiErrorMessage(
							response.data,
							"Could not load memory-agent configuration.",
						),
					);
					return;
				}
				setSpec(response.data);
			} catch (error: unknown) {
				if (!signal.aborted) setSpecError(requestErrorMessage(error));
			}
		}),
	);

	if (spec !== null) return <LoadedCreateMemoryJobForm {...props} spec={spec} />;

	return (
		<Dialog open onOpenChange={(open) => !open && props.closeDialog()}>
			<DialogContent>
				<DialogHeader>
					<DialogTitle>Create memory-agent job</DialogTitle>
					<DialogDescription>Loading available job configuration.</DialogDescription>
				</DialogHeader>
				{specError === null ? (
					<div className="flex items-center gap-2 text-muted-foreground">
						<LoaderCircleIcon className="animate-spin" />
						Loading configuration…
					</div>
				) : (
					<Alert variant="destructive">
						<AlertDescription>{specError}</AlertDescription>
					</Alert>
				)}
				<DialogFooter>
					<Button type="button" variant="outline" onClick={props.closeDialog}>
						Close
					</Button>
				</DialogFooter>
			</DialogContent>
		</Dialog>
	);
}
