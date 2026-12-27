import type { FormSpec } from "@/api/models";
import { ConfigFormRenderer } from "@/components/config-form/ConfigFormRenderer";
import { useConfigForm, type ConfigFormValues } from "@/components/config-form/useConfigForm";
import { Button } from "@/components/ui/button";

export function StageConfigForm({
	spec,
	config,
	onSave,
}: {
	spec: FormSpec;
	config: ConfigFormValues;
	onSave: (config: ConfigFormValues) => void;
}) {
	const form = useConfigForm(spec, config);

	return (
		<form
			className="flex flex-col gap-3"
			onSubmit={(event) => {
				event.preventDefault();
				onSave(form.values);
			}}
		>
			<ConfigFormRenderer spec={spec} form={form} />
			<div className="flex justify-end pt-1">
				<Button type="submit">Save configuration</Button>
			</div>
		</form>
	);
}
