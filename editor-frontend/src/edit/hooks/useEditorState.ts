import { useCallback } from "react";
import type { SegmentManager } from "@/edit/lib/text-model/core/segmentManager";
import type { StyledLabel } from "@/edit/lib/text-model/core/types";
import type { LabelStyle, EditorMode } from "../managers/editorManager";
import type { CCProvId, CProvId, LProvId } from "../controller/types/idTypes";
import { useSyncState } from "../utils/useSyncState";

type SM = SegmentManager<LabelStyle, StyledLabel<LabelStyle>, LProvId>;

export type InitialSelection = {
	start: number;
	end: number;
};

export type EditorData =
	| { empty: true }
	| { loading: true; empty: false }
	| {
			loading: false;
			segmentManager: SM;
			chapterId: CProvId;
			chapterContentId: CCProvId;
			initialSelection?: InitialSelection;
			empty: false;
	  };

export type LoadingPayload = EditorData;

export function useEditorState() {
	const [data, dataRef, commitData] = useSyncState<EditorData>({ empty: true });
	const [modeState, modeRef, commitModeState] = useSyncState<EditorMode>("view");

	const setLoading = useCallback(
		(val: LoadingPayload) => {
			dataRef.current = val;
			commitData();
		},
		[dataRef, commitData],
	);

	const setMode = useCallback(
		(m: EditorMode) => {
			modeRef.current = m;
			commitModeState();
		},
		[modeRef, commitModeState],
	);

	return { data, mode: modeState, dataRef, modeRef, setLoading, setMode };
}
