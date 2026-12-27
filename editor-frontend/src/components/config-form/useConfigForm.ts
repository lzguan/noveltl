import { useState } from "react";

import type { FormNode, FormPreset, FormSpec, FormValue } from "@/api/models";

export type ConfigFormValues = Record<string, FormValue>;

function sameFormValue(actual: FormValue | undefined, expected: FormValue | undefined): boolean {
	if (Array.isArray(actual) && Array.isArray(expected)) {
		if (actual.length !== expected.length) return false;
		const actualSet = new Set(actual);
		return expected.every((item) => actualSet.has(item));
	}
	return actual === expected;
}

function collectVisibleFieldIds(
	nodes: readonly FormNode[],
	values: ConfigFormValues,
	visible: Set<string>,
) {
	for (const node of nodes) {
		switch (node.kind) {
			case "presets":
				break;
			case "section":
				collectVisibleFieldIds(node.children ?? [], values, visible);
				break;
			case "toggle":
				visible.add(node.id);
				if (values[node.id] === true) {
					collectVisibleFieldIds(node.children ?? [], values, visible);
				}
				break;
			case "checklist": {
				visible.add(node.id);
				const selected = values[node.id];
				const selectedSet = new Set(Array.isArray(selected) ? selected : []);
				for (const option of node.options) {
					if (selectedSet.has(option.value)) {
						collectVisibleFieldIds(option.children ?? [], values, visible);
					}
				}
				break;
			}
			case "select":
			case "number":
			case "text":
				visible.add(node.id);
				break;
		}
	}
}

export function deriveActivePresetId(
	spec: FormSpec,
	presets: readonly FormPreset[],
	values: ConfigFormValues,
): string {
	const visible = new Set<string>();
	collectVisibleFieldIds(spec.nodes, values, visible);

	for (const preset of presets) {
		const entries = Object.entries(preset.values);
		const matches = entries.every(
			([id, expected]) => !visible.has(id) || sameFormValue(values[id], expected),
		);
		if (matches) return preset.id;
	}
	return "custom";
}

export function parseFastApiFieldErrors(
	data: unknown,
	prefix: readonly string[] = [],
): Record<string, string> {
	if (typeof data !== "object" || data === null || !("detail" in data)) return {};
	const detail = data.detail;
	if (!Array.isArray(detail)) return {};

	const errors: Record<string, string> = {};
	for (const item of detail) {
		if (typeof item !== "object" || item === null) continue;
		if (!("loc" in item) || !Array.isArray(item.loc)) continue;
		if (!("msg" in item) || typeof item.msg !== "string") continue;

		const matchesPrefix = prefix.every((segment, index) => item.loc[index] === segment);
		if (!matchesPrefix) continue;

		const fieldSegment = item.loc[prefix.length];
		if (typeof fieldSegment === "string") {
			errors[fieldSegment] = errors[fieldSegment]
				? `${errors[fieldSegment]}; ${item.msg}`
				: item.msg;
		}
	}
	return errors;
}

export function useConfigForm(spec: FormSpec, initialValues?: ConfigFormValues) {
	const baseValues: ConfigFormValues = { ...spec.defaults, ...initialValues };
	const [values, setValues] = useState<ConfigFormValues>(baseValues);
	const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
	const [busy, setBusy] = useState<{ label: string } | null>(null);
	const [actionError, setActionError] = useState<string | null>(null);

	function setField(id: string, value: FormValue) {
		setValues((prev) => ({ ...prev, [id]: value }));
		setActionError(null);
		setFieldErrors((prev) => {
			if (!Object.hasOwn(prev, id)) return prev;
			const { [id]: _cleared, ...rest } = prev;
			return rest;
		});
	}

	function patchValues(partial: ConfigFormValues) {
		setValues((prev) => ({ ...prev, ...partial }));
		setActionError(null);
		setFieldErrors((prev) => {
			const next = { ...prev };
			for (const id of Object.keys(partial)) delete next[id];
			return next;
		});
	}

	function replaceValues(next: ConfigFormValues) {
		setValues({ ...spec.defaults, ...next });
		setFieldErrors({});
		setActionError(null);
	}

	function applyPreset(preset: FormPreset) {
		patchValues(preset.values);
	}

	function reset() {
		setValues(baseValues);
		setFieldErrors({});
		setActionError(null);
	}

	function startAction(label: string) {
		setBusy({ label });
		setActionError(null);
		setFieldErrors({});
	}

	function finishAction(update?: { patch?: ConfigFormValues; replace?: ConfigFormValues }) {
		setBusy(null);
		if (update?.replace) {
			replaceValues(update.replace);
		} else if (update?.patch) {
			patchValues(update.patch);
		}
	}

	function failAction(message: string, nextFieldErrors?: Record<string, string>) {
		setBusy(null);
		setActionError(message);
		if (nextFieldErrors) {
			setFieldErrors(nextFieldErrors);
		}
	}

	return {
		values,
		fieldErrors,
		busy,
		actionError,
		isDisabled: busy !== null,
		activePresetId: (presets: readonly FormPreset[]) =>
			deriveActivePresetId(spec, presets, values),
		setField,
		patchValues,
		replaceValues,
		applyPreset,
		reset,
		setFieldErrors,
		startAction,
		finishAction,
		failAction,
	};
}

export type ConfigFormController = ReturnType<typeof useConfigForm>;
