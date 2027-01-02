import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Effect } from "effect";
import { useLatestRequest } from "@/lib/hooks/useLatestRequest";
import { useLoadEffect } from "@/lib/hooks/useLoadEffect";
import { BookOpen, Bot, Languages, Sparkles } from "lucide-react";
import { useAuth } from "@/auth/AuthContext";
import { UserMenu } from "@/components/navigation/AppShell";
import { LoadingState } from "@/components/ui/loading-state";
import { routeTo } from "@/routes";
import {
	readChaptersByNovelChaptersGet,
	readLabelGroupsLabelGroupsGet,
	readNovelWithContributorsNovelsNovelIdWithContributorsGet,
	updateChapterChaptersChapterIdPatch,
} from "@/api/endpoints/default/default";
import type { Chapter, LabelGroup, Novel, NovelContributor, User } from "@/api/models";
import { apiErrorMessage, requestErrorMessage } from "@/lib/apiErrors";
import type { SelectedAutoLabelRun } from "@/autolabels/runs/autoLabelRunsState";
import { buildController } from "../controller/controller";
import type { NovelData } from "../controller/novelDataManager";
import { Prov } from "../controller/types/helperTypes";
import { CServId, type CProvId, type ProvChapter } from "../controller/types/idTypes";
import { generateRandomColor } from "@/edit/lib/text-model/builtin/colors";
import { useEditorState } from "../hooks/useEditorState";
import { useChapters } from "../hooks/useChapters";
import { useTrackedLabelGroups } from "../hooks/useTrackedLabelGroups";
import { useEditorErrors } from "../hooks/useEditorErrors";
import { createSaveStatusSubscriber, useSaveStatus } from "../hooks/useSaveStatus";
import { useAutoLabelPreview } from "@/autolabels/preview/useAutoLabelPreview";
import {
	createOpenChapterContentsSubscriber,
	deriveAutoLabelPreviewTarget,
	useOpenChapterContents,
} from "../hooks/useOpenChapterContents";
import { createChapterManager } from "../managers/chapterManager";
import { createLabelGroupManager } from "../managers/labelGroupManager";
import { createEditorManager } from "../managers/editorManager";
import { createErrorManager } from "../managers/errorManager";
import { EditorErrorNotifications } from "../components/EditorErrorNotifications";
import { makeActiveGroupLabelSource } from "../labeling/activeGroupLabelSource";
import type { LabelEditing, LabelSink } from "../labeling/types";
import { AutoLabelPanel } from "../panels/autoLabels/AutoLabelPanel";
import { EditNovelMetadataDialog } from "@/projects/components/EditNovelMetadataDialog";
import { EditorPanel } from "../panels/EditorPanel";
import { LeftPanel } from "../panels/LeftPanel";
import { TranslationsPanel } from "../panels/translations/TranslationsPanel";
import { RightPanel, type RightPanelTab } from "../panels/RightPanel";
import { ToolbarPanel } from "../panels/ToolbarPanel";
import { Role } from "@/api/models/role";
import { ChapterTabs } from "../panels/chapters/ChapterTabs";
import type { GotoText } from "../panels/termSearch/TermSearchPanel";
import { MemoryPanel } from "../panels/memory/MemoryPanel";
import { MemoryGroupsProvider } from "@/memory/context/MemoryGroupsContext";
import { MemoryAgentPanel } from "../panels/memoryAgent/MemoryAgentPanel";
import type { NovelGetters } from "../controller/types/controllerTypes";

function makeProvChapter(chapter: Chapter, chapterId: ProvChapter["chapterId"]): ProvChapter {
	return Prov({
		chapterNum: chapter.chapterNum,
		chapterTitle: chapter.chapterTitle,
		novelId: chapter.novelId,
		chapterId,
	});
}

export function deriveNovelRole(user: User | null, contributors: NovelContributor[]): Role {
	if (!user) return Role.viewer;
	return (
		contributors.find((contributor) => contributor.userId === user.userId)?.contributorRole ??
		Role.viewer
	);
}

export function EditNovelPage() {
	const { novelId } = useParams<{ novelId: string }>();
	if (!novelId) return null;
	return <EditNovelPageContent key={novelId} novelId={novelId} />;
}

function EditNovelPageContent({ novelId }: { novelId: string }) {
	const { user } = useAuth();
	const [novel, setNovel] = useState<{ novel: Novel; role: Role } | null>(null);
	const [editedNovel, setEditedNovel] = useState<Novel | null>(null);
	const [showEditNovel, setShowEditNovel] = useState(false);
	const [chapters, setChapters] = useState<Chapter[] | null>(null);
	const [labelGroups, setLabelGroups] = useState<LabelGroup[] | null>(null);
	const [error, setError] = useState<unknown>(null);
	const initialLoadRequest = useLatestRequest();

	const editorState = useEditorState();
	const chapterState = useChapters();
	const openChapterContents = useOpenChapterContents();
	const trackedLabelGroups = useTrackedLabelGroups();
	const editorErrors = useEditorErrors();
	const saveStatus = useSaveStatus();
	const [selectedAutoLabelRun, setSelectedAutoLabelRun] = useState<SelectedAutoLabelRun>({
		runId: null,
	});
	const [editorScrollElement, setEditorScrollElement] = useState<HTMLElement | null>(null);

	const [managers, setManagers] = useState<{
		chapterMgr: ReturnType<typeof createChapterManager>;
		labelGroupMgr: ReturnType<typeof createLabelGroupManager>;
		editorMgr: ReturnType<typeof createEditorManager>;
		controllerGetters: NovelGetters;
	} | null>(null);

	const editorChapterId =
		editorState.data.empty || editorState.data.loading ? null : editorState.data.chapterId;
	const editorChapterContentId =
		editorState.data.empty || editorState.data.loading
			? null
			: editorState.data.chapterContentId;
	const editorSegmentManager =
		editorState.data.empty || editorState.data.loading ? null : editorState.data.segmentManager;

	const previewTarget = useMemo(() => {
		if (
			editorChapterId === null ||
			editorChapterContentId === null ||
			editorSegmentManager === null
		) {
			return null;
		}
		return deriveAutoLabelPreviewTarget(
			{
				empty: false,
				loading: false,
				chapterId: editorChapterId,
				chapterContentId: editorChapterContentId,
				segmentManager: editorSegmentManager,
			},
			managers?.controllerGetters ?? null,
			openChapterContents.openChapterContentIds,
		);
	}, [
		managers,
		editorChapterId,
		editorChapterContentId,
		editorSegmentManager,
		openChapterContents.openChapterContentIds,
	]);

	const chapterNumByServerId = useMemo(() => {
		if (!managers) return new Map<string, number>();
		return new Map(
			chapterState.chapterList.flatMap((chapter) => {
				const servId = Effect.runSync(
					managers.controllerGetters.chapterServerId(chapter.chapterId),
				);
				return servId === null ? [] : [[servId, chapter.chapterNum] as const];
			}),
		);
	}, [managers, chapterState.chapterList]);

	const chapterServerIdByNum = useMemo(
		() => new Map(Array.from(chapterNumByServerId, ([servId, num]) => [num, servId] as const)),
		[chapterNumByServerId],
	);

	const autoLabelPreview = useAutoLabelPreview(selectedAutoLabelRun, previewTarget);

	const labeling = useMemo<LabelEditing>(() => {
		const source = makeActiveGroupLabelSource({
			getSegmentManager: () => {
				const data = editorState.dataRef.current;
				return data.empty || data.loading ? null : data.segmentManager;
			},
			getActiveGroupId: () => trackedLabelGroups.activeLabelGroupIdRef.current,
			getGroups: () => trackedLabelGroups.labelGroupsRef.current,
		});
		const sink: LabelSink = {
			add: (target, range, meta) => {
				managers?.editorMgr.labelOp(
					{
						op: "add",
						startPos: range.start,
						endPos: range.end,
						entityGroup: meta.entityGroup,
						score: meta.score,
						dirty: meta.dirty,
					},
					target,
				);
			},
			remove: (target, labelId) => {
				managers?.editorMgr.labelOp({ op: "delete", labelId }, target);
			},
		};
		return { source, sink };
	}, [
		managers,
		editorState.dataRef,
		trackedLabelGroups.labelGroupsRef,
		trackedLabelGroups.activeLabelGroupIdRef,
	]);

	// Fetch data
	useLoadEffect(() =>
		initialLoadRequest.run(async (signal) => {
			try {
				const [novelResp, chaptersResp, labelGroupsResp] = await Promise.all([
					readNovelWithContributorsNovelsNovelIdWithContributorsGet(novelId, { signal }),
					readChaptersByNovelChaptersGet({ novelId }, { signal }),
					readLabelGroupsLabelGroupsGet({ novelId }, { signal }),
				]);
				if (signal.aborted) return;
				if (novelResp.status !== 200)
					throw new Error(`Failed to load novel: ${novelResp.status}`);
				if (chaptersResp.status !== 200)
					throw new Error(`Failed to load chapters: ${chaptersResp.status}`);
				if (labelGroupsResp.status !== 200)
					throw new Error(`Failed to load label groups: ${labelGroupsResp.status}`);
				setNovel({
					novel: novelResp.data.novel,
					role: deriveNovelRole(user, novelResp.data.users),
				});
				setChapters(chaptersResp.data);
				setLabelGroups(labelGroupsResp.data);
				setError(null);
			} catch (err) {
				if (!signal.aborted) setError(err);
			}
		}),
	);

	// Build controller + managers + seed hooks
	useEffect(() => {
		if (novel === null || chapters === null || labelGroups === null) return;

		const novelData: NovelData = {
			novel: novel.novel,
			novelRole: novel.role,
			labelGroups: labelGroups,
			chapters: chapters,
		};
		const ctrl = Effect.runSync(buildController(novelData));
		const errorMgr = createErrorManager({ onError: editorErrors.push });

		const controllerUserEvent = (event: Parameters<typeof ctrl.handleUserEvent>[0]) => {
			setTimeout(() => {
				Effect.runPromise(ctrl.handleUserEvent(event)).catch((err: unknown) => {
					errorMgr.logError(err);
				});
			}, 0);
		};

		const chapterMgr = createChapterManager({
			controllerUserEvent,
			chapters: chapterState,
			setLoading: editorState.setLoading,
			labelGroupsRef: trackedLabelGroups.labelGroupsRef,
		});
		const labelGroupMgr = createLabelGroupManager({
			controllerUserEvent,
			controllerGetters: ctrl.getters,
			trackedLabelGroups,
			dataRef: editorState.dataRef,
		});
		const editorMgr = createEditorManager({
			controllerUserEvent,
			dataRef: editorState.dataRef,
			modeRef: editorState.modeRef,
			setLoading: editorState.setLoading,
			labelGroupsRef: trackedLabelGroups.labelGroupsRef,
			activeChapterIdRef: chapterState.activeChapterIdRef,
			activeGroupIdRef: trackedLabelGroups.activeLabelGroupIdRef,
		});
		const unsubs = [
			ctrl.subscribe(chapterMgr.handleControllerEvent),
			ctrl.subscribe(labelGroupMgr.handleControllerEvent),
			ctrl.subscribe(editorMgr.handleControllerEvent, 0),
			ctrl.subscribe(createOpenChapterContentsSubscriber(openChapterContents)),
			ctrl.subscribe(createSaveStatusSubscriber(saveStatus)),
			ctrl.subscribe(errorMgr.handleTriggerEvent),
		];

		// Seed chapters from controller
		Effect.runSync(
			Effect.gen(function* () {
				const ids = yield* ctrl.getters.chapterIds();
				const provChapters: ProvChapter[] = [];
				for (let i = 0; i < ids.length; i++) {
					provChapters.push(makeProvChapter(chapters[i], ids[i]));
				}
				chapterState.resetChapters(provChapters);
			}),
		);

		// Seed label groups from controller
		Effect.runSync(
			Effect.gen(function* () {
				const ids = yield* ctrl.getters.labelGroupIds();
				for (const id of ids) {
					const slot = yield* ctrl.getters
						.labelGroupSlot(id)
						.pipe(Effect.catch(() => Effect.succeed(null)));
					if (!slot) continue;
					trackedLabelGroups.setLabelGroup(id, {
						labelGroup: Prov({
							labelGroupName: slot.meta?.labelGroup?.labelGroupName ?? "???",
						}),
						color: generateRandomColor(),
						visible: true,
						status: "idle",
					});
				}
			}),
		);
		Effect.runFork(ctrl.start());

		// oxlint-disable-next-line react/set-state-in-effect
		setManagers({
			chapterMgr,
			labelGroupMgr,
			editorMgr,
			controllerGetters: ctrl.getters,
		});

		return () => {
			unsubs.forEach((unsub) => unsub());
			void Effect.runPromise(ctrl.stop());
		};

		// oxlint-disable-next-line react-hooks/exhaustive-deps
	}, [novel, chapters, labelGroups]);

	const currentChapterId = chapterState.activeChapterId;
	const { activeChapterNum, prevChapterId, nextChapterId } = useMemo(() => {
		if (currentChapterId === null) {
			return { activeChapterNum: null, prevChapterId: null, nextChapterId: null };
		}
		const index = chapterState.chapterList.findIndex(
			(chapter) => chapter.chapterId === currentChapterId,
		);
		if (index === -1) {
			return { activeChapterNum: null, prevChapterId: null, nextChapterId: null };
		}
		return {
			activeChapterNum: chapterState.chapterList[index].chapterNum,
			prevChapterId: chapterState.chapterList[index - 1]?.chapterId ?? null,
			nextChapterId: chapterState.chapterList[index + 1]?.chapterId ?? null,
		};
	}, [chapterState.chapterList, currentChapterId]);
	const handlePreviousChapter = useCallback(() => {
		if (!managers || prevChapterId === null) return;
		managers.chapterMgr.switchChapter(prevChapterId);
	}, [managers, prevChapterId]);
	const handleNextChapter = useCallback(() => {
		if (!managers || nextChapterId === null) return;
		managers.chapterMgr.switchChapter(nextChapterId);
	}, [managers, nextChapterId]);
	const activeChapterServerId =
		currentChapterId === null || !managers
			? null
			: Effect.runSync(managers.controllerGetters.chapterServerId(currentChapterId));
	const activeChapterContentServerId =
		currentChapterId === null || !managers
			? null
			: Effect.runSync(managers.controllerGetters.chapterContentServerId(currentChapterId));

	const handleSelectServerChapter = useCallback(
		(chapterServerId: string) => {
			if (!managers) return;
			const pid = Effect.runSync(
				managers.controllerGetters.chapterIdFromServerId(CServId(chapterServerId)),
			);
			if (pid === null) return;
			managers.chapterMgr.switchChapter(pid);
		},
		[managers],
	);

	// Opens a server chapter and highlights a range, only if it still has the given content version.
	const gotoText = useCallback<GotoText>(
		(cServId, reference) => {
			if (!managers) return;
			const pid = Effect.runSync(managers.controllerGetters.chapterIdFromServerId(cServId));
			if (pid === null) {
				console.warn(`Could not find chapter for server ID ${cServId}`);
				return;
			}
			managers.chapterMgr.switchChapter(pid, {
				start: reference.start,
				end: reference.end,
				desiredCCId: reference.ccServId,
			});
		},
		[managers],
	);

	const chapterNumbers = useMemo(
		() => chapterState.chapterList.map((chapter) => chapter.chapterNum),
		[chapterState.chapterList],
	);
	const activeChapterSaveStatus =
		currentChapterId === null
			? null
			: (saveStatus.statusByChapterId.get(currentChapterId) ?? null);
	const erroredChapterNums = useMemo(
		() =>
			chapterState.chapterList
				.filter(
					(chapter) => saveStatus.statusByChapterId.get(chapter.chapterId) === "error",
				)
				.map((chapter) => chapter.chapterNum),
		[chapterState.chapterList, saveStatus.statusByChapterId],
	);

	const novelServerId = novel?.novel.novelId ?? null;
	const sourceWorkId = novel?.novel.sourceWorkId ?? null;
	const rightPanelTabs = useMemo<readonly [RightPanelTab, ...RightPanelTab[]] | null>(() => {
		if (!managers || novelServerId === null) return null;
		return [
			{
				value: "auto-labels",
				label: "Auto Labels",
				icon: Sparkles,
				mountMode: "always",
				content: (
					<AutoLabelPanel
						key={novelServerId}
						novelId={novelServerId}
						labelGroupServerId={managers.labelGroupMgr.labelGroupServerId}
						onLabelGroupPromoted={managers.labelGroupMgr.reloadPromotedLabelGroup}
						chapterNumByServerId={chapterNumByServerId}
						currentChapterId={activeChapterServerId}
						openChapterContentIds={openChapterContents.openChapterContentIds}
						labelGroups={trackedLabelGroups.labelGroups}
						setActive={managers.labelGroupMgr.setActive}
						previewLoading={autoLabelPreview.loading}
						onSelectedRunChange={setSelectedAutoLabelRun}
						activeId={trackedLabelGroups.activeLabelGroupId}
					/>
				),
			},
			{
				value: "memories",
				label: "Memories",
				icon: BookOpen,
				mountMode: "activity",
				content: (
					<MemoryPanel
						key={novelServerId}
						novelId={novelServerId}
						chapterId={activeChapterServerId}
						chapterNum={activeChapterNum}
						chapterContentId={activeChapterContentServerId}
						chapterServerIdByNum={chapterServerIdByNum}
					/>
				),
			},
			{
				value: "memory-agent",
				label: "Agent Jobs",
				icon: Bot,
				mountMode: "activity",
				content: <MemoryAgentPanel novelId={novelServerId} />,
			},
			{
				value: "translations",
				label: "Translations",
				icon: Languages,
				mountMode: "activity",
				content: (
					<TranslationsPanel
						key={novelServerId}
						novelId={novelServerId}
						sourceWorkId={sourceWorkId}
						currentChapterId={activeChapterServerId}
						currentChapterContentId={activeChapterContentServerId}
						editorScrollElement={editorScrollElement}
						onSelectChapter={handleSelectServerChapter}
						chapterNumbers={chapterNumbers}
					/>
				),
			},
		];
	}, [
		managers,
		novelServerId,
		sourceWorkId,
		chapterNumByServerId,
		chapterServerIdByNum,
		activeChapterServerId,
		activeChapterNum,
		activeChapterContentServerId,
		editorScrollElement,
		handleSelectServerChapter,
		openChapterContents.openChapterContentIds,
		trackedLabelGroups.labelGroups,
		trackedLabelGroups.activeLabelGroupId,
		autoLabelPreview.loading,
		chapterNumbers,
	]);

	const brandLink = useMemo(
		() => (
			<Link
				to={routeTo.edit.dashboard()}
				className="shrink-0 text-sm font-semibold tracking-tight hover:opacity-80"
			>
				NovelTL
			</Link>
		),
		[],
	);
	const trailingMenu = useMemo(() => <UserMenu />, []);
	const displayNovel = editedNovel ?? novel?.novel ?? null;
	const canEdit = novel !== null && novel.role !== Role.viewer;
	const openEditNovel = useCallback(() => setShowEditNovel(true), []);
	const setChapter = chapterState.setChapter;
	const handleRenameChapter = useCallback(
		async (chapterId: CProvId, nextTitle: string): Promise<string | null> => {
			if (!managers) return "Editor is not ready.";
			const serverId = Effect.runSync(managers.controllerGetters.chapterServerId(chapterId));
			if (serverId === null) {
				return "Wait for this chapter to finish saving before renaming it.";
			}
			try {
				const response = await updateChapterChaptersChapterIdPatch(serverId, {
					chapterTitle: nextTitle,
				});
				if (response.status !== 200) {
					return apiErrorMessage(response.data, "Could not rename chapter.");
				}
				setChapter(chapterId, makeProvChapter(response.data, chapterId));
				return null;
			} catch (err: unknown) {
				return requestErrorMessage(err);
			}
		},
		[managers, setChapter],
	);

	if (error) {
		return (
			<div className="flex h-screen flex-col bg-background">
				<header className="flex h-11 shrink-0 items-center justify-between border-b px-3">
					{brandLink}
					{trailingMenu}
				</header>
				<div className="flex flex-1 items-center justify-center text-sm text-destructive">
					{String(error)}
				</div>
			</div>
		);
	}

	if (!managers || !novel || !displayNovel || !rightPanelTabs) {
		return (
			<div className="flex h-screen flex-col bg-background">
				<header className="flex h-11 shrink-0 items-center justify-between border-b px-3">
					{brandLink}
					{trailingMenu}
				</header>
				<LoadingState label="Loading novel…" className="flex-1" />
			</div>
		);
	}

	return (
		<div className="relative flex h-screen min-h-0 flex-col bg-background">
			<ToolbarPanel
				brand={brandLink}
				trailing={trailingMenu}
				novelId={displayNovel.novelId}
				novelTitle={displayNovel.novelTitle}
				novelRole={novel.role}
				onEditNovel={canEdit ? openEditNovel : null}
				currentChapterNum={activeChapterNum}
				hasPreviousChapter={prevChapterId !== null}
				hasNextChapter={nextChapterId !== null}
				mode={editorState.mode}
				loading={!editorState.data.empty && editorState.data.loading}
				saveStatus={activeChapterSaveStatus}
				erroredChapterNums={erroredChapterNums}
				onPreviousChapter={handlePreviousChapter}
				onNextChapter={handleNextChapter}
				onSetMode={editorState.setMode}
			/>
			<EditorErrorNotifications
				errors={editorErrors.errors}
				onDismiss={editorErrors.dismiss}
			/>
			<div className="flex flex-1 min-h-0 overflow-hidden">
				<LeftPanel
					novelId={displayNovel.novelId}
					gotoText={gotoText}
					chapters={chapterState.chapterList}
					currentChapterId={currentChapterId}
					canEdit={canEdit}
					onSwitchChapter={managers.chapterMgr.switchChapter}
					onAddChapter={managers.chapterMgr.addChapter}
					onRenameChapter={handleRenameChapter}
					labelGroups={trackedLabelGroups.labelGroups}
					chapterOpen={!editorState.data.empty && !editorState.data.loading}
					onToggleVisibility={managers.labelGroupMgr.toggleVisibility}
					onSetActive={managers.labelGroupMgr.setActive}
					onAddLabelGroup={managers.labelGroupMgr.addLabelGroup}
					onReloadLabelData={managers.labelGroupMgr.reloadLabelData}
					activeId={trackedLabelGroups.activeLabelGroupId}
				/>
				<div className="flex min-w-0 flex-1 flex-col overflow-hidden">
					<ChapterTabs
						tabs={chapterState.tabs}
						chapters={chapterState.chapterList}
						activeChapterId={chapterState.activeChapterId}
						onActivate={managers.chapterMgr.switchChapter}
						onClose={managers.chapterMgr.closeChapter}
					/>
					<EditorPanel
						data={editorState.data}
						mode={editorState.mode}
						onTextOp={managers.editorMgr.textOp}
						labeling={labeling}
						preview={autoLabelPreview.preview}
						onScrollElementChange={setEditorScrollElement}
					/>
				</div>
				<MemoryGroupsProvider key={displayNovel.novelId} novelId={displayNovel.novelId}>
					<RightPanel tabs={rightPanelTabs} />
				</MemoryGroupsProvider>
			</div>
			{canEdit && showEditNovel && (
				<EditNovelMetadataDialog
					novel={displayNovel}
					onClose={() => setShowEditNovel(false)}
					onUpdated={setEditedNovel}
				/>
			)}
		</div>
	);
}
