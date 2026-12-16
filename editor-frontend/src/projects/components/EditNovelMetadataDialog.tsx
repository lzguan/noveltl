import { useState } from "react";
import { updateNovelNovelsNovelIdPatch } from "@/api/endpoints/default/default";
import type { Novel } from "@/api/models";
import { Button } from "@/components/ui/button";
import {
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";

export function EditNovelMetadataDialog({
	novel,
	onClose,
	onUpdated,
}: {
	novel: Novel;
	onClose: () => void;
	onUpdated: (novel: Novel) => void;
}) {
	const [title, setTitle] = useState(novel.novelTitle);
	const [author, setAuthor] = useState(novel.novelAuthor ?? "");
	const [description, setDescription] = useState(novel.novelDescription ?? "");
	const [submitting, setSubmitting] = useState(false);
	const [submitError, setSubmitError] = useState<string | null>(null);

	async function handleSubmit(event: React.SubmitEvent<HTMLFormElement>) {
		event.preventDefault();
		const trimmedTitle = title.trim();
		if (!trimmedTitle) {
			setSubmitError("Title is required.");
			return;
		}
		setSubmitting(true);
		setSubmitError(null);
		try {
			const response = await updateNovelNovelsNovelIdPatch(novel.novelId, {
				novelTitle: trimmedTitle,
				novelAuthor: author.trim() || null,
				novelDescription: description.trim() || null,
			});
			if (response.status !== 200) {
				setSubmitError(apiErrorMessage(response.data, "Could not update novel details."));
				return;
			}
			onUpdated(response.data);
			onClose();
		} catch (error: unknown) {
			setSubmitError(requestErrorMessage(error));
		} finally {
			setSubmitting(false);
		}
	}

	return (
		<Dialog
			open
			onOpenChange={(open) => {
				if (!open && !submitting) onClose();
			}}
		>
			<DialogContent className="sm:max-w-lg">
				<DialogHeader>
					<DialogTitle>Edit novel details</DialogTitle>
					<DialogDescription>
						Update this novel&apos;s title, author, and description.
					</DialogDescription>
				</DialogHeader>

				<form
					onSubmit={(event) => {
						void handleSubmit(event);
					}}
					className="space-y-4"
				>
					<div className="space-y-1">
						<label htmlFor="edit-novel-title" className="text-xs font-medium">
							Title
						</label>
						<Input
							id="edit-novel-title"
							value={title}
							onChange={(event) => setTitle(event.target.value)}
							maxLength={255}
							disabled={submitting}
							required
						/>
					</div>

					<div className="space-y-1">
						<label htmlFor="edit-novel-author" className="text-xs font-medium">
							Author (optional)
						</label>
						<Input
							id="edit-novel-author"
							value={author}
							onChange={(event) => setAuthor(event.target.value)}
							placeholder="Author or translator"
							maxLength={31}
							disabled={submitting}
						/>
					</div>

					<div className="space-y-1">
						<label htmlFor="edit-novel-description" className="text-xs font-medium">
							Description (optional)
						</label>
						<Textarea
							id="edit-novel-description"
							value={description}
							onChange={(event) => setDescription(event.target.value)}
							rows={4}
							disabled={submitting}
						/>
					</div>

					{submitError && (
						<p role="alert" className="text-xs text-destructive">
							{submitError}
						</p>
					)}

					<DialogFooter>
						<Button
							type="button"
							size="sm"
							variant="outline"
							disabled={submitting}
							onClick={onClose}
						>
							Cancel
						</Button>
						<Button
							type="submit"
							size="sm"
							disabled={submitting || title.trim().length === 0}
						>
							{submitting ? "Saving…" : "Save changes"}
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}
