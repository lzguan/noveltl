import { useEffect, useMemo, useState } from "react";
import type { IChangeEvent } from "@rjsf/core";
import type { RJSFSchema, UiSchema } from "@rjsf/utils";
import { Form } from "@rjsf/shadcn";
import validator from "@rjsf/validator-ajv8";
import type { CreateAutoLabelsParams, NerModelCatalogEntry } from "@/api/models";
import { autoLabelCustomParamFields } from "./autoLabelParamFields";

export type AutoLabelParams = CreateAutoLabelsParams;

function readModelSchema(model: NerModelCatalogEntry): RJSFSchema {
	return model.paramsSchema;
}

function titleFromPropertyName(name: string) {
	const words = name.replace(/([a-z0-9])([A-Z])/g, "$1 $2");
	return words.charAt(0).toUpperCase() + words.slice(1);
}

function makeStandardSchema(schema: RJSFSchema): RJSFSchema {
	const { description: _description, ...rest } = schema;
	const properties = Object.fromEntries(
		Object.entries(schema.properties ?? {}).filter(
			([name]) => !autoLabelCustomParamFields[name],
		),
	);
	return {
		...rest,
		properties,
		required: schema.required?.filter((name) => name in properties),
	};
}

function makeUiSchema(schema: RJSFSchema): UiSchema {
	const fields = Object.fromEntries(
		Object.keys(schema.properties ?? {}).map((name) => [
			name,
			{ "ui:title": titleFromPropertyName(name) },
		]),
	);
	return {
		...fields,
		"ui:submitButtonOptions": {
			norender: true,
		},
	};
}

function makeStandardFormData(value: AutoLabelParams): Record<string, unknown> {
	return Object.fromEntries(
		Object.entries(value).filter(([name]) => !autoLabelCustomParamFields[name]),
	);
}

export function createDefaultAutoLabelParams(model: NerModelCatalogEntry): AutoLabelParams {
	const schema = readModelSchema(model);
	const defaults: AutoLabelParams = {};
	for (const [name, property] of Object.entries(schema.properties ?? {})) {
		if (typeof property === "object" && property !== null && "default" in property) {
			const defaultValue = property.default;
			if (defaultValue !== undefined) {
				defaults[name] =
					typeof defaultValue === "object" && defaultValue !== null
						? structuredClone(defaultValue)
						: defaultValue;
			}
		}
	}
	return defaults;
}

export function modelHasAdvancedSettings(model: NerModelCatalogEntry): boolean {
	const schema = readModelSchema(model);
	return Object.keys(schema.properties ?? {}).length > 0;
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
	const schema = readModelSchema(model);
	const standardSchema = useMemo(() => makeStandardSchema(schema), [schema]);
	const uiSchema = useMemo(() => makeUiSchema(standardSchema), [standardSchema]);
	const [schemaValid, setSchemaValid] = useState(true);
	const [customValidity, setCustomValidity] = useState<Record<string, boolean>>({});
	const customFields = Object.keys(schema.properties ?? {}).flatMap((name) => {
		const FieldComponent = autoLabelCustomParamFields[name];
		return FieldComponent ? [{ name, FieldComponent }] : [];
	});
	const paramsValid = schemaValid && Object.values(customValidity).every(Boolean);

	useEffect(() => {
		onValidityChange(paramsValid);
	}, [onValidityChange, paramsValid]);

	const updateParams = (updates: Record<string, unknown>) => {
		const next: AutoLabelParams = { ...value };
		for (const [key, nextValue] of Object.entries(updates)) {
			if (nextValue === undefined) {
				delete next[key];
			} else {
				next[key] = nextValue;
			}
		}
		onChange(next);
	};

	return (
		<div className="flex flex-col gap-3 rounded-md border border-border p-2">
			{Object.keys(standardSchema.properties ?? {}).length > 0 && (
				<Form
					schema={standardSchema}
					uiSchema={uiSchema}
					validator={validator}
					formData={makeStandardFormData(value)}
					disabled={disabled}
					liveValidate
					noHtml5Validate
					showErrorList={false}
					tagName="div"
					onChange={({ formData, errors }: IChangeEvent<Record<string, unknown>>) => {
						setSchemaValid(errors.length === 0);
						if (formData) updateParams(formData);
					}}
				/>
			)}
			{customFields.map(({ name, FieldComponent }) => (
				<FieldComponent
					key={name}
					value={value[name]}
					disabled={disabled}
					onValidityChange={(valid) =>
						setCustomValidity((current) => ({ ...current, [name]: valid }))
					}
					onChange={(nextValue) => updateParams({ [name]: nextValue })}
				/>
			))}
		</div>
	);
}
