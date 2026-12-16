import { Component, type ErrorInfo, type ReactNode } from "react";
import { RotateCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
	Empty,
	EmptyContent,
	EmptyDescription,
	EmptyHeader,
	EmptyTitle,
} from "@/components/ui/empty";
import { AppRoutes } from "@/routes";

type ErrorBoundaryProps = {
	children: ReactNode;
};

type ErrorBoundaryState = {
	hasError: boolean;
};

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
	state: ErrorBoundaryState = { hasError: false };

	static getDerivedStateFromError(): ErrorBoundaryState {
		return { hasError: true };
	}

	componentDidCatch(error: Error, info: ErrorInfo) {
		console.error("[ErrorBoundary]", error, info.componentStack);
	}

	render() {
		if (!this.state.hasError) {
			return this.props.children;
		}
		return (
			<main className="flex min-h-screen items-center justify-center bg-background p-6">
				<Empty className="max-w-md border">
					<EmptyHeader>
						<EmptyTitle>Something went wrong</EmptyTitle>
						<EmptyDescription>
							An unexpected error occurred while rendering this page.
						</EmptyDescription>
					</EmptyHeader>
					<EmptyContent className="flex-row justify-center gap-2">
						<Button size="sm" onClick={() => window.location.reload()}>
							<RotateCw data-icon="inline-start" />
							Reload page
						</Button>
						<Button asChild size="sm" variant="outline">
							<a href={AppRoutes.EDIT.DASHBOARD}>Back to novels</a>
						</Button>
					</EmptyContent>
				</Empty>
			</main>
		);
	}
}
