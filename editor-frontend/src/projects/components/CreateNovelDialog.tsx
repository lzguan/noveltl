import { useState } from "react";
import { useForm } from "react-hook-form";

import {
	createChaptersByUploadChaptersUploadPost,
	createNovelNovelsPost,
} from "@/api/endpoints/default/default";
import type { CreateNovel, Language, Novel } from "@/api/models";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from "@/components/ui/dialog";
import { FieldGroup } from "@/components/ui/field";
import { AlertCircleIcon } from "lucide-react";
import { NovelMetadataFields } from "./NovelMetadataFields";
import { SourceWorkSearchField } from "./SourceWorkSearchField";
import { ChapterUploadFileField, useChapterUploadFile } from "./UploadChaptersDialog";
import { getChapterUploadErrorMessage } from "./chapterUploadFile";
import { createNovelDefaultValues, type CreateNovelFormValues } from "./createNovelForm";

type CreateNovelDialogProps = {
	languages: Language[];
	languagesError: boolean;
	loadingLanguages: boolean;
	onCreated: (novel: Novel) => void;
	onOpenChange: (open: boolean) => void;
	open: boolean;
};

function CreateNovelDialog({
	languages,
	languagesError,
	loadingLanguages,
	open,
	onOpenChange,
	onCreated,
}: CreateNovelDialogProps) {
	const [createdNovel, setCreatedNovel] = useState<Novel | null>(null);
	const [isUploading, setIsUploading] = useState(false);
	const [submitError, setSubmitError] = useState(false);
	const [uploadError, setUploadError] = useState<string | null>(null);
	const { clearFile, file, fileError, fileInputKey, handleFileChange, isParsing, summary } =
		useChapterUploadFile();

	const {
		control,
		formState: { errors, isSubmitting },
		handleSubmit,
		register,
		reset,
		setValue,
	} = useForm<CreateNovelFormValues>({ defaultValues: createNovelDefaultValues });

	const isBusy = isSubmitting || isUploading;
	const hasInvalidFile = file !== null && summary === null;

	function clearDialog() {
		reset(createNovelDefaultValues);
		clearFile();
		setCreatedNovel(null);
		setSubmitError(false);
		setUploadError(null);
	}

	function handleOpenChange(nextOpen: boolean) {
		if (isBusy) return;
		if (!nextOpen) clearDialog();
		onOpenChange(nextOpen);
	}

	function onFileChange(event: React.ChangeEvent<HTMLInputElement>) {
		setUploadError(null);
		void handleFileChange(event);
	}

	function onClearFile() {
		setUploadError(null);
		clearFile();
	}

	async function uploadChapters(novel: Novel, chapterFile: File): Promise<boolean> {
		setIsUploading(true);
		setUploadError(null);
		try {
			const response = await createChaptersByUploadChaptersUploadPost({
				file: chapterFile,
				novelId: novel.novelId,
				version: "v1",
			});
			if (response.status === 200) {
				clearDialog();
				onOpenChange(false);
				return true;
			}

			setUploadError(
				getChapterUploadErrorMessage(
					response,
					"The novel was created, but its chapters could not be uploaded. Please try again.",
				),
			);
			return false;
		} catch {
			setUploadError(
				"The novel was created, but its chapters could not be uploaded. Please try again.",
			);
			return false;
		} finally {
			setIsUploading(false);
		}
	}

	async function submit(values: CreateNovelFormValues) {
		if (isParsing || hasInvalidFile) return;

		setSubmitError(false);
		setUploadError(null);
		const payload: CreateNovel = {
			languageCode: values.languageCode,
			novelAuthor: values.novelAuthor.trim() || null,
			novelDescription: values.novelDescription.trim() || null,
			novelTitle: values.novelTitle.trim(),
			novelType: values.novelType,
			novelVisibility: values.novelVisibility,
			sourceWorkId: values.sourceWorkId,
		};

		let novel: Novel;
		try {
			const response = await createNovelNovelsPost(payload);
			if (response.status !== 200) {
				setSubmitError(true);
				return;
			}
			novel = response.data;
		} catch {
			setSubmitError(true);
			return;
		}

		onCreated(novel);
		if (file === null) {
			clearDialog();
			onOpenChange(false);
			return;
		}

		const uploaded = await uploadChapters(novel, file);
		if (!uploaded) {
			setCreatedNovel(novel);
		}
	}

	async function retryUpload(event: React.SubmitEvent<HTMLFormElement>) {
		event.preventDefault();
		if (
			createdNovel === null ||
			file === null ||
			summary === null ||
			isParsing ||
			isUploading
		) {
			return;
		}
		await uploadChapters(createdNovel, file);
	}

	return (
		<Dialog open={open} onOpenChange={handleOpenChange}>
			<DialogContent
				className="max-h-[calc(100vh-2rem)] overflow-y-auto sm:max-w-2xl"
				showCloseButton={!isBusy}
			>
				<DialogHeader>
					<DialogTitle>Create novel</DialogTitle>
					<DialogDescription>
						{createdNovel !== null
							? `"${createdNovel.novelTitle}" has been created. You can retry uploading its chapters or skip for now.`
							: "Add a novel to your edit workspace. You can optionally upload initial chapters now or add them later."}
					</DialogDescription>
				</DialogHeader>

				{createdNovel !== null ? (
					<form className="flex flex-col gap-6" onSubmit={retryUpload}>
						{uploadError !== null && (
							<Alert variant="destructive">
								<AlertCircleIcon />
								<AlertTitle>Novel created, but chapter upload failed</AlertTitle>
								<AlertDescription>{uploadError}</AlertDescription>
							</Alert>
						)}

						<FieldGroup>
							<ChapterUploadFileField
								disabled={isUploading}
								file={file}
								fileError={fileError}
								fileInputKey={fileInputKey}
								id="create-novel-chapter-file"
								onFileChange={onFileChange}
								summary={summary}
							/>
						</FieldGroup>

						<DialogFooter>
							<Button
								type="button"
								variant="outline"
								disabled={isUploading}
								onClick={() => handleOpenChange(false)}
							>
								Skip
							</Button>
							<Button
								type="submit"
								disabled={
									isParsing || isUploading || file === null || summary === null
								}
							>
								{isParsing
									? "Reading file..."
									: isUploading
										? "Uploading chapters..."
										: "Retry upload"}
							</Button>
						</DialogFooter>
					</form>
				) : (
					<form className="flex flex-col gap-6" onSubmit={handleSubmit(submit)}>
						{submitError && (
							<Alert variant="destructive">
								<AlertCircleIcon />
								<AlertTitle>Could not create the novel.</AlertTitle>
								<AlertDescription>
									Check the form and try again. Your entries have been preserved.
								</AlertDescription>
							</Alert>
						)}

						<NovelMetadataFields
							control={control}
							errors={errors}
							isDisabled={isBusy}
							languages={languages}
							languagesError={languagesError}
							loadingLanguages={loadingLanguages}
							register={register}
						/>

						<FieldGroup>
							<SourceWorkSearchField
								control={control}
								isDisabled={isBusy}
								setValue={setValue}
							/>
						</FieldGroup>

						<FieldGroup>
							<ChapterUploadFileField
								allowClear
								description="Optionally choose a V1 JSON document containing between 1 and 10,000 chapters."
								disabled={isBusy}
								file={file}
								fileError={fileError}
								fileInputKey={fileInputKey}
								id="create-novel-chapter-file"
								label="Chapter file (optional)"
								onClear={onClearFile}
								onFileChange={onFileChange}
								summary={summary}
							/>
						</FieldGroup>

						<DialogFooter>
							<Button
								type="button"
								variant="outline"
								disabled={isBusy}
								onClick={() => handleOpenChange(false)}
							>
								Cancel
							</Button>
							<Button
								type="submit"
								disabled={
									isBusy ||
									isParsing ||
									hasInvalidFile ||
									loadingLanguages ||
									languagesError
								}
							>
								{isParsing
									? "Reading file..."
									: isUploading
										? "Uploading chapters..."
										: isSubmitting
											? "Creating..."
											: "Create novel"}
							</Button>
						</DialogFooter>
					</form>
				)}
			</DialogContent>
		</Dialog>
	);
}

export { CreateNovelDialog };
