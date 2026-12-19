import { editGlossaryTermReviewStatusMemoryGroupsMemoryGroupIdGlossaryTermsTermIdReviewStatusPatch } from "@/api/endpoints/default/default";
import { ReviewStatus, type GlossaryTermSummary } from "@/api/models";
import { Button } from "@/components/ui/button";
import {
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuRadioGroup,
	DropdownMenuRadioItem,
	DropdownMenuSeparator,
	DropdownMenuSub,
	DropdownMenuSubContent,
	DropdownMenuSubTrigger,
	DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import { EllipsisIcon, PencilIcon, Trash2Icon } from "lucide-react";
import { useState } from "react";
import { DeleteGlossaryTermDialog } from "./DeleteGlossaryTermDialog";
import { EditGlossaryTermDialog } from "./EditGlossaryTermDialog";

export function GlossaryTermActionsMenu({
	memoryGroupId,
	term,
	reloadTerms,
	reloadTermsAfterDelete,
	onReviewError,
}: {
	memoryGroupId: string;
	term: GlossaryTermSummary;
	reloadTerms: () => void;
	reloadTermsAfterDelete: () => void;
	onReviewError: (message: string | null) => void;
}) {
	const [editOpen, setEditOpen] = useState(false);
	const [deleteOpen, setDeleteOpen] = useState(false);
	const [reviewSubmitting, setReviewSubmitting] = useState(false);

	async function setReviewStatus(reviewStatus: ReviewStatus) {
		if (reviewStatus === term.reviewStatus) return;
		setReviewSubmitting(true);
		onReviewError(null);
		try {
			const response =
				await editGlossaryTermReviewStatusMemoryGroupsMemoryGroupIdGlossaryTermsTermIdReviewStatusPatch(
					memoryGroupId,
					term.termId,
					{ reviewStatus },
				);
			if (response.status !== 200) {
				onReviewError(
					apiErrorMessage(response.data, "Could not change the term review status."),
				);
				return;
			}
			reloadTerms();
		} catch (error) {
			onReviewError(requestErrorMessage(error));
		} finally {
			setReviewSubmitting(false);
		}
	}

	return (
		<>
			<DropdownMenu>
				<DropdownMenuTrigger asChild>
					<Button
						variant="ghost"
						size="icon-sm"
						className="shrink-0"
						aria-label={`Actions for ${term.term}`}
						disabled={reviewSubmitting}
					>
						<EllipsisIcon />
					</Button>
				</DropdownMenuTrigger>
				<DropdownMenuContent align="end">
					<DropdownMenuItem onSelect={() => setEditOpen(true)}>
						<PencilIcon /> Rename
					</DropdownMenuItem>
					<DropdownMenuSub>
						<DropdownMenuSubTrigger>Review status</DropdownMenuSubTrigger>
						<DropdownMenuSubContent>
							<DropdownMenuRadioGroup value={term.reviewStatus}>
								<DropdownMenuRadioItem
									value={ReviewStatus.pending}
									onSelect={() => void setReviewStatus(ReviewStatus.pending)}
								>
									Pending
								</DropdownMenuRadioItem>
								<DropdownMenuRadioItem
									value={ReviewStatus.approved}
									onSelect={() => void setReviewStatus(ReviewStatus.approved)}
								>
									Approved
								</DropdownMenuRadioItem>
								<DropdownMenuRadioItem
									value={ReviewStatus.rejected}
									onSelect={() => void setReviewStatus(ReviewStatus.rejected)}
								>
									Rejected
								</DropdownMenuRadioItem>
							</DropdownMenuRadioGroup>
						</DropdownMenuSubContent>
					</DropdownMenuSub>
					<DropdownMenuSeparator />
					<DropdownMenuItem variant="destructive" onSelect={() => setDeleteOpen(true)}>
						<Trash2Icon /> Delete
					</DropdownMenuItem>
				</DropdownMenuContent>
			</DropdownMenu>

			{editOpen && (
				<EditGlossaryTermDialog
					memoryGroupId={memoryGroupId}
					term={term}
					closeDialog={() => setEditOpen(false)}
					reloadTerms={reloadTerms}
				/>
			)}
			{deleteOpen && (
				<DeleteGlossaryTermDialog
					memoryGroupId={memoryGroupId}
					term={term}
					closeDialog={() => setDeleteOpen(false)}
					reloadTermsAfterDelete={reloadTermsAfterDelete}
				/>
			)}
		</>
	);
}
