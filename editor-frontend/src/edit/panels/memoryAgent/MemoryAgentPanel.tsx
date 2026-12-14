import { MemoryJobBrowser } from "@/memory/agent/components/MemoryJobBrowser";
import { MemoryGroupPanelShell } from "@/memory/components/MemoryGroupPanelShell";

export function MemoryAgentPanel({ novelId }: { novelId: string }) {
	return (
		<MemoryGroupPanelShell
			novelId={novelId}
			emptyDescription="Create a memory group before creating agent jobs."
		>
			{(selectedGroupId) => (
				<MemoryJobBrowser key={selectedGroupId} memoryGroupId={selectedGroupId} />
			)}
		</MemoryGroupPanelShell>
	);
}
