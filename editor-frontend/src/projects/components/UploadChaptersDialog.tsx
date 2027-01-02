import { useState } from "react";

import { createChaptersByUploadChaptersUploadPost } from "@/api/endpoints/default/default";
import { BodyCreateChaptersByUploadChaptersUploadPostOnConflict, type Novel } from "@/api/models";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field";
import {
	Select,
	SelectContent,
	SelectGroup,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@/components/ui/select";
import { AlertCircleIcon, AlertTriangleIcon, CheckCircleIcon } from "lucide-react";
import { ChapterUploadFileField, useChapterUploadFile } from "./ChapterUploadFileField";
import { getChapterUploadErrorMessage } from "./chapterUploadFile";

type UploadChaptersDialogProps = {
	novels: Novel[];
	onOpenChange: (open: boolean) => void;
	open: boolean;
};

type UploadSuccessResult = {
	count: number;
	mode: BodyCreateChaptersByUploadChaptersUploadPostOnConflict;
};

function isConflictMode(
	value: string,
): value is BodyCreateChaptersByUploadChaptersUploadPostOnConflict {
	return (
		value === BodyCreateChaptersByUploadChaptersUploadPostOnConflict.error ||
		value === BodyCreateChaptersByUploadChaptersUploadPostOnConflict.skip ||
		value === BodyCreateChaptersByUploadChaptersUploadPostOnConflict.replace
	);
}

function formatSuccessBanner(result: UploadSuccessResult): {
	description: string;
	title: string;
} {
	if (result.mode === "skip") {
		if (result.count === 0) {
			return {
				description: "No new chapters to add (all chapters already existed).",
				title: "No new chapters added",
			};
		}
		return {
			description: `${result.count} new ${result.count === 1 ? "chapter was" : "chapters were"} created (existing chapters were skipped).`,
			title: "Chapters uploaded",
		};
	}

	if (result.mode === "replace") {
		return {
			description: `${result.count} ${result.count === 1 ? "chapter was" : "chapters were"} uploaded/updated successfully.`,
			title: "Chapters uploaded",
		};
	}

	return {
		description: `${result.count} ${result.count === 1 ? "chapter was" : "chapters were"} created successfully.`,
		title: "Chapters uploaded",
	};
}

function UploadChaptersDialog({ novels, open, onOpenChange }: UploadChaptersDialogProps) {
	const {
		clearFile,
		customHeadingPattern,
		file,
		fileError,
		fileInputKey,
		getUploadPayloadFile,
		handleFileChange,
		isParsing,
		setCustomHeadingPattern,
		summary,
		txtPreview,
	} = useChapterUploadFile();
	const [isSubmitting, setIsSubmitting] = useState(false);
	const [onConflict, setOnConflict] =
		useState<BodyCreateChaptersByUploadChaptersUploadPostOnConflict>(
			BodyCreateChaptersByUploadChaptersUploadPostOnConflict.error,
		);
	const [replaceConfirmed, setReplaceConfirmed] = useState(false);
	const [selectedNovelId, setSelectedNovelId] = useState("");
	const [submitError, setSubmitError] = useState<string | null>(null);
	const [uploadResult, setUploadResult] = useState<UploadSuccessResult | null>(null);

	function resetDialog() {
		clearFile();
		setOnConflict(BodyCreateChaptersByUploadChaptersUploadPostOnConflict.error);
		setReplaceConfirmed(false);
		setSelectedNovelId("");
		setSubmitError(null);
		setUploadResult(null);
	}

	function handleOpenChange(nextOpen: boolean) {
		if (isSubmitting) return;
		if (!nextOpen) resetDialog();
		onOpenChange(nextOpen);
	}

	function onFileChange(event: React.ChangeEvent<HTMLInputElement>) {
		setSubmitError(null);
		void handleFileChange(event);
	}

	function handleConflictModeChange(value: string) {
		if (!isConflictMode(value)) return;
		setOnConflict(value);
		setReplaceConfirmed(false);
		setSubmitError(null);
	}

	async function submit(event: React.SubmitEvent<HTMLFormElement>) {
		event.preventDefault();
		const payloadFile = getUploadPayloadFile();
		if (payloadFile === null || summary === null || selectedNovelId === "") return;
		if (onConflict === "replace" && !replaceConfirmed) return;

		setIsSubmitting(true);
		setSubmitError(null);
		try {
			const response = await createChaptersByUploadChaptersUploadPost({
				file: payloadFile,
				novelId: selectedNovelId,
				onConflict,
				version: "v1",
			});
			if (response.status === 200) {
				setUploadResult({ count: response.data.length, mode: onConflict });
				return;
			}

			setSubmitError(
				getChapterUploadErrorMessage(
					response,
					"The chapters could not be uploaded. Please try again.",
				),
			);
		} catch {
			setSubmitError("The chapters could not be uploaded. Please try again.");
		} finally {
			setIsSubmitting(false);
		}
	}

	const successBanner = uploadResult !== null ? formatSuccessBanner(uploadResult) : null;
	const requiresReplaceConfirm = onConflict === "replace" && !replaceConfirmed;

	return (
		<Dialog open={open} onOpenChange={handleOpenChange}>
			<DialogContent
				showCloseButton={!isSubmitting}
				className="max-h-[calc(100vh-2rem)] overflow-y-auto sm:max-w-2xl"
			>
				<DialogHeader>
					<DialogTitle>Upload chapters</DialogTitle>
					<DialogDescription>
						Select a novel and a V1 JSON or raw .txt chapter file.
					</DialogDescription>
				</DialogHeader>

				{successBanner !== null ? (
					<>
						<Alert>
							<CheckCircleIcon />
							<AlertTitle>{successBanner.title}</AlertTitle>
							<AlertDescription>{successBanner.description}</AlertDescription>
						</Alert>
						<DialogFooter>
							<Button type="button" onClick={() => handleOpenChange(false)}>
								Done
							</Button>
						</DialogFooter>
					</>
				) : (
					<form className="flex flex-col gap-6" onSubmit={submit}>
						{submitError !== null && (
							<Alert variant="destructive">
								<AlertCircleIcon />
								<AlertTitle>Could not upload chapters</AlertTitle>
								<AlertDescription>{submitError}</AlertDescription>
							</Alert>
						)}

						<FieldGroup>
							<Field data-disabled={isSubmitting}>
								<FieldLabel htmlFor="chapter-upload-novel">Novel</FieldLabel>
								<Select
									disabled={isSubmitting}
									value={selectedNovelId}
									onValueChange={setSelectedNovelId}
								>
									<SelectTrigger id="chapter-upload-novel" className="w-full">
										<SelectValue placeholder="Select a novel" />
									</SelectTrigger>
									<SelectContent position="popper">
										<SelectGroup>
											{novels.map((novel) => (
												<SelectItem
													key={novel.novelId}
													value={novel.novelId}
												>
													{novel.novelTitle}
												</SelectItem>
											))}
										</SelectGroup>
									</SelectContent>
								</Select>
							</Field>

							<Field data-disabled={isSubmitting}>
								<FieldLabel htmlFor="chapter-upload-conflict-mode">
									Existing chapters
								</FieldLabel>
								<Select
									disabled={isSubmitting}
									value={onConflict}
									onValueChange={handleConflictModeChange}
								>
									<SelectTrigger
										id="chapter-upload-conflict-mode"
										className="w-full"
									>
										<SelectValue />
									</SelectTrigger>
									<SelectContent position="popper">
										<SelectGroup>
											<SelectItem value="error">
												Fail if any chapter exists
											</SelectItem>
											<SelectItem value="skip">
												Skip existing chapters
											</SelectItem>
											<SelectItem value="replace">
												Replace existing chapters (new revision)
											</SelectItem>
										</SelectGroup>
									</SelectContent>
								</Select>
								<FieldDescription>
									Choose how to handle chapter numbers that already exist in this
									novel.
								</FieldDescription>
							</Field>

							{onConflict === "replace" && (
								<Alert>
									<AlertTriangleIcon />
									<AlertTitle>Replacing existing chapters</AlertTitle>
									<AlertDescription className="flex flex-col gap-3">
										<p>
											Matching chapter numbers will receive a new content
											revision while keeping earlier revisions intact.
											Existing character-offset labels will not carry over to
											the replaced revision, and memory chapter ranges assume
											matching chapter numbering.
										</p>
										<Field
											orientation="horizontal"
											data-disabled={isSubmitting}
										>
											<Checkbox
												id="chapter-upload-replace-confirm"
												checked={replaceConfirmed}
												disabled={isSubmitting}
												onCheckedChange={(checked) =>
													setReplaceConfirmed(checked === true)
												}
											/>
											<FieldLabel
												htmlFor="chapter-upload-replace-confirm"
												className="font-normal text-foreground"
											>
												I understand matching chapters will receive a new
												revision without carrying over existing labels.
											</FieldLabel>
										</Field>
									</AlertDescription>
								</Alert>
							)}

							<ChapterUploadFileField
								customHeadingPattern={customHeadingPattern}
								disabled={isSubmitting}
								file={file}
								fileError={fileError}
								fileInputKey={fileInputKey}
								id="chapter-upload-file"
								onCustomHeadingPatternChange={setCustomHeadingPattern}
								onFileChange={onFileChange}
								summary={summary}
								txtPreview={txtPreview}
							/>
						</FieldGroup>

						<DialogFooter>
							<Button
								type="button"
								variant="outline"
								disabled={isSubmitting}
								onClick={() => handleOpenChange(false)}
							>
								Cancel
							</Button>
							<Button
								type="submit"
								disabled={
									isParsing ||
									isSubmitting ||
									file === null ||
									summary === null ||
									selectedNovelId === "" ||
									requiresReplaceConfirm
								}
							>
								{isParsing
									? "Reading file..."
									: isSubmitting
										? "Uploading..."
										: "Upload chapters"}
							</Button>
						</DialogFooter>
					</form>
				)}
			</DialogContent>
		</Dialog>
	);
}

export { ChapterUploadFileField, UploadChaptersDialog, useChapterUploadFile };
