import { Controller, type Control, type FieldErrors, type UseFormRegister } from "react-hook-form";

import { NovelType } from "@/api/models";
import { Button } from "@/components/ui/button";
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
	Select,
	SelectContent,
	SelectGroup,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useLanguages } from "@/languages/LanguagesContext";
import { novelTypeFromValue, type CreateNovelFormValues } from "./createNovelForm";

type NovelMetadataFieldsProps = {
	control: Control<CreateNovelFormValues>;
	errors: FieldErrors<CreateNovelFormValues>;
	isDisabled: boolean;
	register: UseFormRegister<CreateNovelFormValues>;
};

function NovelMetadataFields({ control, errors, isDisabled, register }: NovelMetadataFieldsProps) {
	const { languages: languagesState, reloadLanguages } = useLanguages();
	const languages = languagesState.status === "ready" ? languagesState.data : [];
	const loadingLanguages =
		languagesState.status === "loading" || languagesState.status === "idle";
	const languagesError = languagesState.status === "error";
	return (
		<FieldGroup className="grid gap-5 sm:grid-cols-2">
			<Field className="sm:col-span-2" data-invalid={Boolean(errors.novelTitle)}>
				<FieldLabel htmlFor="create-novel-title">Title</FieldLabel>
				<Input
					id="create-novel-title"
					aria-invalid={Boolean(errors.novelTitle)}
					disabled={isDisabled}
					maxLength={255}
					{...register("novelTitle", {
						maxLength: {
							message: "Title must be 255 characters or fewer.",
							value: 255,
						},
						required: "Title is required.",
						validate: (value) => value.trim().length > 0 || "Title is required.",
					})}
				/>
				<FieldError errors={[errors.novelTitle]} />
			</Field>

			<Field data-invalid={Boolean(errors.novelAuthor)}>
				<FieldLabel htmlFor="create-novel-author">Author</FieldLabel>
				<Input
					id="create-novel-author"
					aria-invalid={Boolean(errors.novelAuthor)}
					disabled={isDisabled}
					maxLength={31}
					{...register("novelAuthor", {
						maxLength: { message: "Author must be 31 characters or fewer.", value: 31 },
					})}
				/>
				<FieldError errors={[errors.novelAuthor]} />
			</Field>

			<Field data-invalid={Boolean(errors.languageCode)}>
				<FieldLabel htmlFor="create-novel-language">Language</FieldLabel>
				<Controller
					control={control}
					name="languageCode"
					rules={{ required: "Language is required." }}
					render={({ field }) => (
						<Select
							disabled={isDisabled || loadingLanguages || languagesError}
							onValueChange={field.onChange}
							value={field.value}
						>
							<SelectTrigger
								id="create-novel-language"
								aria-invalid={Boolean(errors.languageCode)}
								className="w-full"
							>
								<SelectValue
									placeholder={
										loadingLanguages
											? "Loading languages..."
											: "Select language"
									}
								/>
							</SelectTrigger>
							<SelectContent>
								<SelectGroup>
									{languages.map((language) => (
										<SelectItem
											key={language.languageCode}
											value={language.languageCode}
										>
											{language.languageName}
										</SelectItem>
									))}
								</SelectGroup>
							</SelectContent>
						</Select>
					)}
				/>
				{languagesError && (
					<FieldError>
						Languages could not be loaded.{" "}
						<Button
							type="button"
							variant="link"
							size="sm"
							className="h-auto p-0 text-xs"
							onClick={() => void reloadLanguages()}
						>
							Retry
						</Button>
					</FieldError>
				)}
				<FieldError errors={[errors.languageCode]} />
			</Field>

			<Field>
				<FieldLabel htmlFor="create-novel-type">Type</FieldLabel>
				<Controller
					control={control}
					name="novelType"
					render={({ field }) => (
						<Select
							disabled={isDisabled}
							onValueChange={(value) => field.onChange(novelTypeFromValue(value))}
							value={field.value}
						>
							<SelectTrigger id="create-novel-type" className="w-full">
								<SelectValue />
							</SelectTrigger>
							<SelectContent>
								<SelectGroup>
									<SelectItem value={NovelType.original}>Original</SelectItem>
									<SelectItem value={NovelType.translation}>
										Translation
									</SelectItem>
									<SelectItem value={NovelType.other}>Other</SelectItem>
								</SelectGroup>
							</SelectContent>
						</Select>
					)}
				/>
			</Field>

			<Field className="sm:col-span-2">
				<FieldLabel htmlFor="create-novel-description">Description</FieldLabel>
				<Textarea
					id="create-novel-description"
					disabled={isDisabled}
					rows={4}
					{...register("novelDescription")}
				/>
			</Field>
		</FieldGroup>
	);
}

export { NovelMetadataFields };
