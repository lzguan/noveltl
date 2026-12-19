import { addGlossaryMemoryMemoryGroupsMemoryGroupIdGlossaryMemoriesPost } from "@/api/endpoints/default/default";
import { MemoryType, Scope, type GlossaryTerm } from "@/api/models";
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
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { useGlossaryMemoryForm } from "@/memory/hooks/useGlossaryMemoryForm";
import { AlertCircleIcon } from "lucide-react";
import { useState } from "react";
import { GlossaryTermPicker } from "./GlossaryTermPicker";

function isMemoryType(value: string): value is MemoryType {
	return Object.values(MemoryType).some((candidate) => candidate === value);
}

function isScope(value: string): value is Scope {
	return Object.values(Scope).some((candidate) => candidate === value);
}

export function CreateGlossaryMemoryDialog({
	memoryGroupId,
	chapterId,
	chapterNum,
	chapterContentId,
	chapterServerIdByNum,
	initialTerm,
	closeDialog,
	reloadTerms,
}: {
	memoryGroupId: string;
	chapterId: string | null;
	chapterNum: number | null;
	chapterContentId: string | null;
	chapterServerIdByNum: ReadonlyMap<number, string>;
	initialTerm: GlossaryTerm;
	closeDialog: () => void;
	reloadTerms: () => void;
}) {
	const form = useGlossaryMemoryForm([initialTerm]);
	const [chapterInput, setChapterInput] = useState(() =>
		chapterNum === null ? "" : String(chapterNum),
	);
	const submitting = form.formStatus.status === "submitting";

	let targetChapterId: string | null = null;
	let targetChapterContentId: string | null = null;
	let chapterError: string | null = null;

	const trimmedChapter = chapterInput.trim();
	if (trimmedChapter === "") {
		chapterError = "Enter a chapter number.";
	} else {
		const parsed = Number(trimmedChapter);
		if (!Number.isInteger(parsed)) {
			chapterError = "Enter a valid chapter number.";
		} else if (chapterNum !== null && parsed === chapterNum && chapterId !== null) {
			targetChapterId = chapterId;
			targetChapterContentId = chapterContentId;
		} else {
			const matchedServerId = chapterServerIdByNum.get(parsed);
			if (matchedServerId === undefined) {
				chapterError = `Chapter ${parsed} is not saved yet.`;
			} else {
				targetChapterId = matchedServerId;
			}
		}
	}

	function handleOpenChange(nextOpen: boolean) {
		if (!nextOpen && !submitting) closeDialog();
	}

	async function submit(event: React.SubmitEvent<HTMLFormElement>) {
		event.preventDefault();
		const memoryContent = form.memoryContent.trim();
		const mark = form.mark.trim();
		if (
			memoryContent.length === 0 ||
			form.selectedTermIds.length === 0 ||
			targetChapterId === null
		) {
			return;
		}

		form.preSend();
		try {
			const response = await addGlossaryMemoryMemoryGroupsMemoryGroupIdGlossaryMemoriesPost(
				memoryGroupId,
				{
					chapterId: targetChapterId,
					...(targetChapterContentId === null
						? {}
						: { chapterContentId: targetChapterContentId }),
					memoryContent,
					memoryType: form.memoryType,
					mark: mark === "" ? null : mark,
					scope: form.scope,
					termIds: form.selectedTermIds,
				},
			);
			if (response.status !== 200) {
				form.onSendError(apiErrorMessage(response.data, "Could not create the memory."));
				return;
			}
			form.onSendSuccess();
			reloadTerms();
			closeDialog();
		} catch (error) {
			form.onSendError(requestErrorMessage(error));
		}
	}

	return (
		<Dialog open onOpenChange={handleOpenChange}>
			<DialogContent
				className="max-h-[calc(100vh-2rem)] overflow-y-auto sm:max-w-xl"
				showCloseButton={!submitting}
			>
				<DialogHeader>
					<DialogTitle>New glossary memory</DialogTitle>
					<DialogDescription>Record information observed in a chapter.</DialogDescription>
				</DialogHeader>
				<form className="flex flex-col gap-6" onSubmit={submit}>
					{form.formStatus.status === "error" && (
						<Alert variant="destructive">
							<AlertCircleIcon />
							<AlertTitle>Could not create the memory</AlertTitle>
							<AlertDescription>{form.formStatus.message}</AlertDescription>
						</Alert>
					)}
					<FieldGroup>
						<Field>
							<FieldLabel htmlFor="create-glossary-memory-content">
								Content
							</FieldLabel>
							<Textarea
								id="create-glossary-memory-content"
								className="field-sizing-fixed h-36 resize-none overflow-y-auto"
								value={form.memoryContent}
								disabled={submitting}
								rows={4}
								required
								onChange={(event) => form.setMemoryContent(event.target.value)}
							/>
						</Field>
						<div className="grid gap-4 sm:grid-cols-2">
							<Field data-invalid={chapterError !== null}>
								<FieldLabel htmlFor="create-glossary-memory-chapter">
									Chapter #
								</FieldLabel>
								<Input
									id="create-glossary-memory-chapter"
									type="number"
									step={1}
									value={chapterInput}
									disabled={submitting}
									placeholder="e.g. 12"
									onChange={(event) => setChapterInput(event.target.value)}
								/>
								{chapterError !== null && <FieldError>{chapterError}</FieldError>}
							</Field>
							<Field>
								<FieldLabel htmlFor="create-glossary-memory-mark">
									Mark (optional)
								</FieldLabel>
								<Input
									id="create-glossary-memory-mark"
									value={form.mark}
									disabled={submitting}
									placeholder="e.g. ability or friendship"
									onChange={(event) => form.setMark(event.target.value)}
								/>
							</Field>
						</div>
						<div className="grid gap-4 sm:grid-cols-2">
							<Field>
								<FieldLabel htmlFor="create-glossary-memory-type">Type</FieldLabel>
								<Select
									value={form.memoryType}
									disabled={submitting}
									onValueChange={(value) => {
										if (isMemoryType(value)) form.setMemoryType(value);
									}}
								>
									<SelectTrigger
										id="create-glossary-memory-type"
										className="w-full"
									>
										<SelectValue />
									</SelectTrigger>
									<SelectContent>
										<SelectItem value={MemoryType.fact}>Fact</SelectItem>
										<SelectItem value={MemoryType.event}>Event</SelectItem>
										<SelectItem value={MemoryType.def}>Definition</SelectItem>
										<SelectItem value={MemoryType.rel}>Relation</SelectItem>
									</SelectContent>
								</Select>
							</Field>
							<Field>
								<FieldLabel htmlFor="create-glossary-memory-scope">
									Scope
								</FieldLabel>
								<Select
									value={form.scope ?? "auto"}
									disabled={submitting}
									onValueChange={(value) => {
										if (value === "auto") form.setScope(null);
										else if (isScope(value)) form.setScope(value);
									}}
								>
									<SelectTrigger
										id="create-glossary-memory-scope"
										className="w-full"
									>
										<SelectValue />
									</SelectTrigger>
									<SelectContent>
										<SelectItem value="auto">Automatic</SelectItem>
										<SelectItem value={Scope.local}>Current chapter</SelectItem>
										<SelectItem value={Scope.recent}>
											Recent chapters
										</SelectItem>
										<SelectItem value={Scope.persist}>Persistent</SelectItem>
									</SelectContent>
								</Select>
							</Field>
						</div>
						<Field data-invalid={form.selectedTermIds.length === 0}>
							<FieldLabel>Terms</FieldLabel>
							<GlossaryTermPicker
								memoryGroupId={memoryGroupId}
								selectedTerms={form.selectedTerms}
								disabled={submitting}
								setTermSelected={form.setTermSelected}
							/>
							{form.selectedTermIds.length === 0 && (
								<FieldError>Select at least one term.</FieldError>
							)}
						</Field>
					</FieldGroup>
					<DialogFooter>
						<Button
							type="button"
							variant="outline"
							disabled={submitting}
							onClick={() => handleOpenChange(false)}
						>
							Cancel
						</Button>
						<Button
							type="submit"
							disabled={
								submitting ||
								form.memoryContent.trim().length === 0 ||
								form.selectedTermIds.length === 0 ||
								targetChapterId === null
							}
						>
							{submitting ? "Creating…" : "Create memory"}
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}
