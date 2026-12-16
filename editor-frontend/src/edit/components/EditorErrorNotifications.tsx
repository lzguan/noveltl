import { AlertCircle, RotateCw, X } from "lucide-react";
import { Alert, AlertAction, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import type { EditorErrorEntry } from "../hooks/useEditorErrors";

export function EditorErrorNotifications({
	errors,
	onDismiss,
}: {
	errors: readonly EditorErrorEntry[];
	onDismiss: (id: string) => void;
}) {
	if (errors.length === 0) return null;

	const unrecoverable = errors.filter((entry) => entry.severity === "unrecoverable");
	const recoverable = errors.filter((entry) => entry.severity === "recoverable");

	return (
		<>
			{unrecoverable.length > 0 && (
				<div className="shrink-0 space-y-1 border-b bg-destructive/5 px-3 py-2">
					{unrecoverable.map((entry) => (
						<Alert
							key={entry.id}
							variant="destructive"
							className="border-destructive/40 py-2.5 pr-32"
						>
							<AlertCircle aria-hidden="true" />
							<AlertTitle>{entry.title}</AlertTitle>
							<AlertDescription>{entry.description}</AlertDescription>
							<AlertAction className="top-2 flex items-center gap-1.5">
								<Button
									type="button"
									variant="outline"
									size="sm"
									className="h-7 gap-1 border-destructive/40 px-2 text-xs text-destructive hover:bg-destructive/10 hover:text-destructive"
									onClick={() => window.location.reload()}
								>
									<RotateCw className="size-3" aria-hidden="true" />
									Reload
								</Button>
								<Button
									type="button"
									variant="ghost"
									size="icon-xs"
									aria-label="Dismiss error"
									className="text-destructive hover:bg-destructive/10 hover:text-destructive"
									onClick={() => onDismiss(entry.id)}
								>
									<X className="size-3.5" aria-hidden="true" />
								</Button>
							</AlertAction>
						</Alert>
					))}
				</div>
			)}
			{recoverable.length > 0 && (
				<div
					aria-live="polite"
					className="pointer-events-none fixed right-4 bottom-4 z-50 flex w-full max-w-sm flex-col gap-2"
				>
					{recoverable.map((entry) => (
						<Alert
							key={entry.id}
							variant="destructive"
							className="pointer-events-auto border-destructive/40 pr-10 shadow-md"
						>
							<AlertCircle aria-hidden="true" />
							<AlertTitle>{entry.title}</AlertTitle>
							<AlertDescription>{entry.description}</AlertDescription>
							<AlertAction className="top-2 right-2">
								<Button
									type="button"
									variant="ghost"
									size="icon-xs"
									aria-label="Dismiss error"
									className="text-destructive hover:bg-destructive/10 hover:text-destructive"
									onClick={() => onDismiss(entry.id)}
								>
									<X className="size-3.5" aria-hidden="true" />
								</Button>
							</AlertAction>
						</Alert>
					))}
				</div>
			)}
		</>
	);
}
