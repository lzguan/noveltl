import { useEffect, useId, useState } from "react";
import type { CreateAutoLabelsParams, NerModelCatalogEntry } from "@/api/models";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { autoLabelCustomParamFields } from "./autoLabelParamFields";

export type AutoLabelParams = CreateAutoLabelsParams;

type PrimitiveSchemaField = {
	name: string;
	title: string;
	description?: string;
	type: "integer" | "number" | "boolean" | "string";
	required: boolean;
	minimum?: number;
	exclusiveMinimum?: number;
	maximum?: number;
	exclusiveMaximum?: number;
};

function isRecord(value: unknown): value is Record<string, unknown> {
	return typeof value === "object" && value !== null && !Array.isArray(value);
}

function readNum(obj: Record<string, unknown>, key: string): number | undefined {
	const value = obj[key];
	return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

function titleFromPropertyName(name: string) {
	const words = name.replace(/([a-z0-9])([A-Z])/g, "$1 $2");
	return words.charAt(0).toUpperCase() + words.slice(1);
}

function extractPrimitiveFields(schema: Record<string, unknown>): PrimitiveSchemaField[] {
	const properties = schema.properties;
	if (!isRecord(properties)) return [];
	const required = new Set(
		Array.isArray(schema.required)
			? schema.required.filter((item): item is string => typeof item === "string")
			: [],
	);
	const fields: PrimitiveSchemaField[] = [];
	for (const [name, raw] of Object.entries(properties)) {
		if (autoLabelCustomParamFields[name] || !isRecord(raw)) continue;
		const type = raw.type;
		if (type !== "integer" && type !== "number" && type !== "boolean" && type !== "string") {
			continue;
		}
		fields.push({
			name,
			title: titleFromPropertyName(name),
			description: typeof raw.description === "string" ? raw.description : undefined,
			type,
			required: required.has(name),
			minimum: readNum(raw, "minimum"),
			exclusiveMinimum: readNum(raw, "exclusiveMinimum"),
			maximum: readNum(raw, "maximum"),
			exclusiveMaximum: readNum(raw, "exclusiveMaximum"),
		});
	}
	return fields;
}

function validatePrimitiveField(field: PrimitiveSchemaField, value: unknown): string | null {
	if (value === undefined || value === null) {
		return field.required ? "This field is required." : null;
	}
	if (field.type === "boolean") {
		return typeof value === "boolean" ? null : "Must be true or false.";
	}
	if (field.type === "string") {
		return typeof value === "string" ? null : "Must be text.";
	}
	if (typeof value !== "number" || !Number.isFinite(value)) {
		return "Must be a valid number.";
	}
	if (field.type === "integer" && !Number.isInteger(value)) {
		return "Must be a whole number.";
	}
	if (field.minimum !== undefined && value < field.minimum) {
		return `Must be >= ${field.minimum}.`;
	}
	if (field.exclusiveMinimum !== undefined && value <= field.exclusiveMinimum) {
		return `Must be > ${field.exclusiveMinimum}.`;
	}
	if (field.maximum !== undefined && value > field.maximum) {
		return `Must be <= ${field.maximum}.`;
	}
	if (field.exclusiveMaximum !== undefined && value >= field.exclusiveMaximum) {
		return `Must be < ${field.exclusiveMaximum}.`;
	}
	return null;
}

export function createDefaultAutoLabelParams(model: NerModelCatalogEntry): AutoLabelParams {
	const properties = model.paramsSchema.properties;
	if (!isRecord(properties)) return {};
	const defaults: AutoLabelParams = {};
	for (const [name, property] of Object.entries(properties)) {
		if (isRecord(property) && "default" in property && property.default !== undefined) {
			const defaultValue = property.default;
			defaults[name] =
				typeof defaultValue === "object" && defaultValue !== null
					? structuredClone(defaultValue)
					: defaultValue;
		}
	}
	return defaults;
}

export function modelHasAdvancedSettings(model: NerModelCatalogEntry): boolean {
	const properties = model.paramsSchema.properties;
	return isRecord(properties) && Object.keys(properties).length > 0;
}

export function AutoLabelParamsForm({
	model,
	value,
	onChange,
	onValidityChange,
	disabled,
}: {
	model: NerModelCatalogEntry;
	value: AutoLabelParams;
	onChange: (value: AutoLabelParams) => void;
	onValidityChange: (valid: boolean) => void;
	disabled?: boolean;
}) {
	const idPrefix = useId();
	const properties = isRecord(model.paramsSchema.properties) ? model.paramsSchema.properties : {};
	const standardFields = extractPrimitiveFields(model.paramsSchema);
	const [customValidity, setCustomValidity] = useState<Record<string, boolean>>({});
	const customFields = Object.keys(properties).flatMap((name) => {
		const FieldComponent = autoLabelCustomParamFields[name];
		return FieldComponent ? [{ name, FieldComponent }] : [];
	});
	const fieldErrors = Object.fromEntries(
		standardFields.flatMap((field) => {
			const err = validatePrimitiveField(field, value[field.name]);
			return err ? [[field.name, err]] : [];
		}),
	);
	const paramsValid =
		Object.keys(fieldErrors).length === 0 && Object.values(customValidity).every(Boolean);

	useEffect(() => {
		onValidityChange(paramsValid);
	}, [onValidityChange, paramsValid]);

	function updateParam(name: string, nextValue: unknown) {
		const next: AutoLabelParams = { ...value };
		if (nextValue === undefined) {
			delete next[name];
		} else {
			next[name] = nextValue;
		}
		onChange(next);
	}

	return (
		<div className="flex flex-col gap-3 rounded-md border border-border p-2">
			{standardFields.map((field) => {
				const inputId = `${idPrefix}-${field.name}`;
				const error = fieldErrors[field.name];
				const fieldValue = value[field.name];

				if (field.type === "boolean") {
					return (
						<Field key={field.name} data-invalid={Boolean(error)}>
							<div className="flex items-start gap-2">
								<Checkbox
									id={inputId}
									checked={fieldValue === true}
									disabled={disabled}
									className="mt-0.5"
									onCheckedChange={(checked) =>
										updateParam(field.name, checked === true)
									}
								/>
								<div className="space-y-0.5">
									<FieldLabel htmlFor={inputId} className="cursor-pointer">
										{field.title}
									</FieldLabel>
									{field.description && (
										<p className="text-xs text-muted-foreground">
											{field.description}
										</p>
									)}
								</div>
							</div>
							{error && <FieldError errors={[{ message: error }]} />}
						</Field>
					);
				}

				if (field.type === "integer" || field.type === "number") {
					const textValue =
						typeof fieldValue === "number" && Number.isFinite(fieldValue)
							? String(fieldValue)
							: "";
					return (
						<Field key={field.name} data-invalid={Boolean(error)}>
							<FieldLabel htmlFor={inputId}>{field.title}</FieldLabel>
							<Input
								id={inputId}
								type="number"
								step={field.type === "integer" ? 1 : "any"}
								min={field.minimum}
								max={field.maximum}
								disabled={disabled}
								value={textValue}
								onChange={(event) => {
									const raw = event.target.value;
									if (raw === "") {
										updateParam(field.name, undefined);
										return;
									}
									const parsed = Number(raw);
									updateParam(field.name, Number.isFinite(parsed) ? parsed : raw);
								}}
							/>
							{field.description && (
								<p className="text-xs text-muted-foreground">{field.description}</p>
							)}
							{error && <FieldError errors={[{ message: error }]} />}
						</Field>
					);
				}

				return (
					<Field key={field.name} data-invalid={Boolean(error)}>
						<FieldLabel htmlFor={inputId}>{field.title}</FieldLabel>
						<Input
							id={inputId}
							type="text"
							disabled={disabled}
							value={typeof fieldValue === "string" ? fieldValue : ""}
							onChange={(event) => updateParam(field.name, event.target.value)}
						/>
						{field.description && (
							<p className="text-xs text-muted-foreground">{field.description}</p>
						)}
						{error && <FieldError errors={[{ message: error }]} />}
					</Field>
				);
			})}
			{customFields.map(({ name, FieldComponent }) => (
				<FieldComponent
					key={name}
					value={value[name]}
					disabled={disabled}
					onValidityChange={(valid) =>
						setCustomValidity((current) => ({ ...current, [name]: valid }))
					}
					onChange={(nextValue) => updateParam(name, nextValue)}
				/>
			))}
		</div>
	);
}
