import { MemoryJobBrowser } from "@/memory/agent/components/MemoryJobBrowser";
import { MemoryGroupPanelShell } from "@/memory/components/MemoryGroupPanelShell";

export function MemoryAgentPanel({ novelId }: { novelId: string }) {
	return (
		<MemoryGroupPanelShell novelId={novelId}>
			{(selectedGroupId) => (
				<MemoryJobBrowser key={selectedGroupId} memoryGroupId={selectedGroupId} />
			)}
		</MemoryGroupPanelShell>
	);
}
