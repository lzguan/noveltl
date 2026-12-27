import { LoaderCircleIcon } from "lucide-react";
import { useId, useState } from "react";

import type {
	ChecklistNode,
	FieldCondition,
	FormNode,
	FormSpec,
	FormValue,
	NumberNode,
	SectionNode,
	SelectNode,
	TextNode,
	ToggleNode,
} from "@/api/models";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

import { ConfigSection } from "./ConfigSection";
import { NestedOption } from "./NestedOption";
import { PresetPicker } from "./PresetPicker";
import type { ConfigFormController, ConfigFormValues } from "./useConfigForm";

function matchesCondition(
	condition: FieldCondition | null | undefined,
	values: ConfigFormValues,
): boolean {
	if (!condition) return false;
	return values[condition.fieldId] === condition.equals;
}

function sectionSummary(node: SectionNode, values: ConfigFormValues): string | undefined {
	if (!node.collapsible) return undefined;
	const children = node.children ?? [];
	if (children.length === 0) return undefined;
	if (children.every((child) => child.kind === "toggle")) {
		const activeCount = children.filter((child) => values[child.id] === true).length;
		return `${activeCount} active`;
	}
	if (children.length === 1 && children[0].kind === "checklist") {
		const checklist = children[0];
		const raw = values[checklist.id];
		const selected = Array.isArray(raw) ? raw : [];
		if (selected.length === 0) return "None";
		const labels = checklist.options
			.filter((opt) => selected.includes(opt.value))
			.map((opt) => opt.label);
		return labels.join(", ");
	}
	return undefined;
}

function formatNumberValue(value: FormValue | undefined): string {
	return typeof value === "number" && Number.isFinite(value) ? String(value) : "";
}

function NumberFieldControl({
	node,
	inputId,
	value,
	error,
	disabled,
	onChange,
}: {
	node: NumberNode;
	inputId: string;
	value: FormValue | undefined;
	error?: string;
	disabled: boolean;
	onChange: (next: FormValue) => void;
}) {
	const [draft, setDraft] = useState<{ base: FormValue | undefined; text: string } | null>(null);
	const displayValue =
		draft !== null && draft.base === value ? draft.text : formatNumberValue(value);

	return (
		<Field data-invalid={Boolean(error)}>
			<FieldLabel htmlFor={inputId}>{node.label}</FieldLabel>
			<Input
				id={inputId}
				type="number"
				step={node.integer ? 1 : "any"}
				min={node.min ?? undefined}
				max={node.max ?? undefined}
				placeholder={node.placeholder ?? undefined}
				disabled={disabled}
				value={displayValue}
				onChange={(event) => {
					const raw = event.target.value;
					if (raw === "") {
						if (node.nullable) {
							setDraft(null);
							onChange(null);
						} else {
							setDraft({ base: value, text: "" });
						}
						return;
					}
					const parsed = Number(raw);
					const valid =
						Number.isFinite(parsed) && (!node.integer || Number.isInteger(parsed));
					if (valid) {
						setDraft({ base: parsed, text: raw });
						onChange(parsed);
					} else {
						setDraft({ base: value, text: raw });
					}
				}}
				onBlur={() => setDraft(null)}
			/>
			{node.description && (
				<p className="text-xs text-muted-foreground">{node.description}</p>
			)}
			{error && <FieldError errors={[{ message: error }]} />}
		</Field>
	);
}

function SelectFieldControl({
	node,
	inputId,
	value,
	error,
	disabled,
	onChange,
}: {
	node: SelectNode;
	inputId: string;
	value: FormValue | undefined;
	error?: string;
	disabled: boolean;
	onChange: (next: FormValue) => void;
}) {
	const selected = typeof value === "string" ? value : "";
	return (
		<Field data-invalid={Boolean(error)}>
			<FieldLabel htmlFor={inputId}>{node.label}</FieldLabel>
			<select
				id={inputId}
				className="min-h-9 w-full rounded-md border border-input bg-background px-2 text-sm disabled:opacity-50"
				disabled={disabled}
				value={selected}
				onChange={(event) => onChange(event.target.value)}
			>
				{node.options.map((option) => (
					<option key={option.value} value={option.value}>
						{option.label}
					</option>
				))}
			</select>
			{error && <FieldError errors={[{ message: error }]} />}
		</Field>
	);
}

function TextFieldControl({
	node,
	inputId,
	value,
	error,
	disabled,
	onChange,
}: {
	node: TextNode;
	inputId: string;
	value: FormValue | undefined;
	error?: string;
	disabled: boolean;
	onChange: (next: FormValue) => void;
}) {
	const textValue = typeof value === "string" ? value : "";
	return (
		<Field data-invalid={Boolean(error)}>
			<FieldLabel htmlFor={inputId}>{node.label}</FieldLabel>
			{node.multiline ? (
				<Textarea
					id={inputId}
					rows={4}
					disabled={disabled}
					value={textValue}
					onChange={(event) => onChange(event.target.value)}
				/>
			) : (
				<Input
					id={inputId}
					type="text"
					disabled={disabled}
					value={textValue}
					onChange={(event) => onChange(event.target.value)}
				/>
			)}
			{error && <FieldError errors={[{ message: error }]} />}
		</Field>
	);
}

function NodeList({
	nodes,
	form,
	disabled,
	idPrefix,
}: {
	nodes: readonly FormNode[];
	form: ConfigFormController;
	disabled: boolean;
	idPrefix: string;
}) {
	return (
		<>
			{nodes.map((node, index) => (
				<FormNodeView
					key={
						"id" in node
							? node.id
							: node.kind === "section"
								? `section-${node.title}-${index}`
								: `presets-${node.label ?? index}`
					}
					node={node}
					form={form}
					disabled={disabled}
					idPrefix={idPrefix}
				/>
			))}
		</>
	);
}

function ChecklistFieldControl({
	node,
	form,
	disabled,
	idPrefix,
}: {
	node: ChecklistNode;
	form: ConfigFormController;
	disabled: boolean;
	idPrefix: string;
}) {
	const raw = form.values[node.id];
	const selected = Array.isArray(raw) ? raw : [];
	const error = form.fieldErrors[node.id];

	function toggleOption(optionValue: string, checked: boolean) {
		const next = checked
			? selected.includes(optionValue)
				? selected
				: [...selected, optionValue]
			: selected.filter((item) => item !== optionValue);
		form.setField(node.id, next);
	}

	return (
		<div className="space-y-2">
			{node.label && (
				<p className="text-xs font-medium text-muted-foreground">{node.label}</p>
			)}
			{error && <FieldError errors={[{ message: error }]} />}
			<div className="space-y-2">
				{node.options.map((option) => {
					const checked = selected.includes(option.value);
					const children = option.children ?? [];
					return (
						<NestedOption
							key={option.value}
							id={`${idPrefix}-${node.id}-${option.value}`}
							label={option.label}
							description={option.description}
							checked={checked}
							disabled={disabled}
							onCheckedChange={(next) => toggleOption(option.value, next)}
						>
							{children.length > 0 && (
								<NodeList
									nodes={children}
									form={form}
									disabled={disabled}
									idPrefix={idPrefix}
								/>
							)}
						</NestedOption>
					);
				})}
			</div>
		</div>
	);
}

function ToggleFieldControl({
	node,
	form,
	disabled,
	idPrefix,
}: {
	node: ToggleNode;
	form: ConfigFormController;
	disabled: boolean;
	idPrefix: string;
}) {
	const checked = form.values[node.id] === true;
	const isConditionallyDisabled = matchesCondition(node.disabledWhen, form.values);
	const children = node.children ?? [];

	return (
		<NestedOption
			id={`${idPrefix}-${node.id}`}
			label={node.label}
			description={node.description}
			error={form.fieldErrors[node.id]}
			checked={checked}
			disabled={disabled || isConditionallyDisabled}
			onCheckedChange={(next) => form.setField(node.id, next)}
		>
			{children.length > 0 && (
				<NodeList nodes={children} form={form} disabled={disabled} idPrefix={idPrefix} />
			)}
		</NestedOption>
	);
}

function FormNodeView({
	node,
	form,
	disabled,
	idPrefix,
}: {
	node: FormNode;
	form: ConfigFormController;
	disabled: boolean;
	idPrefix: string;
}) {
	switch (node.kind) {
		case "presets":
			return (
				<PresetPicker
					label={node.label}
					presets={node.presets}
					activeId={form.activePresetId(node.presets)}
					disabled={disabled}
					onSelect={form.applyPreset}
				/>
			);
		case "section": {
			const children = node.children ?? [];
			return (
				<ConfigSection
					title={node.title}
					collapsible={node.collapsible}
					defaultOpen={node.defaultOpen}
					summary={sectionSummary(node, form.values)}
				>
					<NodeList
						nodes={children}
						form={form}
						disabled={disabled}
						idPrefix={idPrefix}
					/>
				</ConfigSection>
			);
		}
		case "toggle":
			return (
				<ToggleFieldControl
					node={node}
					form={form}
					disabled={disabled}
					idPrefix={idPrefix}
				/>
			);
		case "checklist":
			return (
				<ChecklistFieldControl
					node={node}
					form={form}
					disabled={disabled}
					idPrefix={idPrefix}
				/>
			);
		case "select":
			return (
				<SelectFieldControl
					node={node}
					inputId={`${idPrefix}-${node.id}`}
					value={form.values[node.id]}
					error={form.fieldErrors[node.id]}
					disabled={disabled}
					onChange={(next) => form.setField(node.id, next)}
				/>
			);
		case "number":
			return (
				<NumberFieldControl
					node={node}
					inputId={`${idPrefix}-${node.id}`}
					value={form.values[node.id]}
					error={form.fieldErrors[node.id]}
					disabled={disabled}
					onChange={(next) => form.setField(node.id, next)}
				/>
			);
		case "text":
			return (
				<TextFieldControl
					node={node}
					inputId={`${idPrefix}-${node.id}`}
					value={form.values[node.id]}
					error={form.fieldErrors[node.id]}
					disabled={disabled}
					onChange={(next) => form.setField(node.id, next)}
				/>
			);
	}
}

export function ConfigFormRenderer({
	spec,
	form,
	disabled = false,
	showActionError = true,
	idPrefix,
}: {
	spec: FormSpec;
	form: ConfigFormController;
	disabled?: boolean;
	showActionError?: boolean;
	idPrefix?: string;
}) {
	const generatedId = useId();
	const prefix = idPrefix ?? generatedId;
	const effectivelyDisabled = disabled || form.isDisabled;

	return (
		<div className="flex flex-col gap-3">
			{form.busy && (
				<div
					role="status"
					className="flex items-center gap-2 rounded-md border border-border bg-muted/60 px-3 py-2 text-xs text-muted-foreground"
				>
					<LoaderCircleIcon className="size-3.5 animate-spin" />
					<span>{form.busy.label}</span>
				</div>
			)}
			{showActionError && form.actionError && (
				<Alert variant="destructive">
					<AlertDescription>{form.actionError}</AlertDescription>
				</Alert>
			)}
			<NodeList
				nodes={spec.nodes}
				form={form}
				disabled={effectivelyDisabled}
				idPrefix={prefix}
			/>
		</div>
	);
}
