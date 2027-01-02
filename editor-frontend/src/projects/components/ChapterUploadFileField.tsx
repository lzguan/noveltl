import { useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
	buildV1UploadFileFromChapters,
	decodeNovelBytes,
	isTxtUploadFile,
	parseChapterUploadTxt,
	parseChapterUploadV1,
	type ChapterUploadSummary,
	type DetectedTxtEncoding,
	type ParsedTxtChapter,
	type TxtChapterUploadParseResult,
} from "./chapterUploadFile";

const PREVIEW_HEAD_LIMIT = 100;
const PREVIEW_TAIL_LIMIT = 20;
const PREVIEW_SNIPPET_LENGTH = 80;

type UploadSourceState =
	| { kind: "empty" }
	| { error: string; kind: "error" }
	| { kind: "json"; summary: ChapterUploadSummary }
	| { encoding: DetectedTxtEncoding; kind: "txt"; text: string };

type TxtPreviewState = {
	encoding: DetectedTxtEncoding;
	result: TxtChapterUploadParseResult;
};

type ChapterUploadFileFieldProps = {
	allowClear?: boolean;
	customHeadingPattern: string;
	description?: string;
	disabled: boolean;
	file: File | null;
	fileError: string | null;
	fileInputKey: number;
	id: string;
	label?: string;
	onClear?: () => void;
	onCustomHeadingPatternChange: (pattern: string) => void;
	onFileChange: (event: React.ChangeEvent<HTMLInputElement>) => void;
	summary: ChapterUploadSummary | null;
	txtPreview: TxtPreviewState | null;
};

async function readFileArrayBuffer(file: File): Promise<ArrayBuffer> {
	if (typeof file.arrayBuffer === "function") {
		return file.arrayBuffer();
	}
	return new Promise<ArrayBuffer>((resolve, reject) => {
		const reader = new FileReader();
		reader.onload = () => {
			if (reader.result instanceof ArrayBuffer) {
				resolve(reader.result);
			} else {
				reject(new Error("Could not read file as binary buffer."));
			}
		};
		reader.onerror = () => reject(reader.error ?? new Error("Could not read file."));
		reader.readAsArrayBuffer(file);
	});
}

function useChapterUploadFile() {
	const [customHeadingPattern, setCustomHeadingPattern] = useState("");
	const [file, setFile] = useState<File | null>(null);
	const [fileInputKey, setFileInputKey] = useState(0);
	const [isParsing, setIsParsing] = useState(false);
	const [sourceState, setSourceState] = useState<UploadSourceState>({ kind: "empty" });
	const parsingFileRef = useRef<File | null>(null);

	const txtPreview = useMemo<TxtPreviewState | null>(() => {
		if (sourceState.kind !== "txt") return null;
		return {
			encoding: sourceState.encoding,
			result: parseChapterUploadTxt(sourceState.text, {
				customHeadingPattern: customHeadingPattern.trim() || undefined,
			}),
		};
	}, [sourceState, customHeadingPattern]);

	const fileError = useMemo<string | null>(() => {
		if (sourceState.kind === "error") return sourceState.error;
		if (txtPreview !== null && !txtPreview.result.ok) return txtPreview.result.error;
		return null;
	}, [sourceState, txtPreview]);

	const summary = useMemo<ChapterUploadSummary | null>(() => {
		if (sourceState.kind === "json") return sourceState.summary;
		if (txtPreview !== null && txtPreview.result.ok) return txtPreview.result.summary;
		return null;
	}, [sourceState, txtPreview]);

	function clearFile() {
		parsingFileRef.current = null;
		setCustomHeadingPattern("");
		setFile(null);
		setFileInputKey((current) => current + 1);
		setIsParsing(false);
		setSourceState({ kind: "empty" });
	}

	async function handleFileChange(event: React.ChangeEvent<HTMLInputElement>) {
		const selectedFile = event.currentTarget.files?.[0] ?? null;
		parsingFileRef.current = selectedFile;
		setCustomHeadingPattern("");
		setFile(selectedFile);
		setSourceState({ kind: "empty" });

		if (selectedFile === null) {
			setIsParsing(false);
			return;
		}

		setIsParsing(true);
		try {
			if (isTxtUploadFile(selectedFile)) {
				const decoded = decodeNovelBytes(await readFileArrayBuffer(selectedFile));
				if (parsingFileRef.current !== selectedFile) return;
				setSourceState({
					encoding: decoded.encoding,
					kind: "txt",
					text: decoded.text,
				});
			} else {
				const result = parseChapterUploadV1(await selectedFile.text());
				if (parsingFileRef.current !== selectedFile) return;
				if (!result.ok) {
					setSourceState({ error: result.error, kind: "error" });
					return;
				}
				setSourceState({ kind: "json", summary: result.summary });
			}
		} catch {
			if (parsingFileRef.current === selectedFile) {
				setSourceState({ error: "The selected file could not be read.", kind: "error" });
			}
		} finally {
			if (parsingFileRef.current === selectedFile) setIsParsing(false);
		}
	}

	function getUploadPayloadFile(): File | null {
		if (file === null) return null;
		if (sourceState.kind === "json") return file;
		if (txtPreview !== null && txtPreview.result.ok) {
			return buildV1UploadFileFromChapters(txtPreview.result.chapters, file.name);
		}
		return null;
	}

	return {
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
	};
}

function formatChapterSnippet(text: string): string {
	const singleLine = text.replace(/\s+/g, " ").trim();
	if (singleLine.length === 0) return "";
	if (singleLine.length <= PREVIEW_SNIPPET_LENGTH) return singleLine;
	return `${singleLine.slice(0, PREVIEW_SNIPPET_LENGTH)}…`;
}

function ChapterPreviewRow({ chapter }: { chapter: ParsedTxtChapter }) {
	const snippet = formatChapterSnippet(chapter.chapterContentText);
	return (
		<li className="flex flex-col gap-0.5 px-3 py-2 text-xs">
			<div className="flex items-baseline justify-between gap-2">
				<span className="truncate font-medium text-foreground">
					<span className="mr-1.5 font-mono text-muted-foreground">
						#{chapter.chapterNum}
					</span>
					{chapter.chapterTitle}
				</span>
				<span className="shrink-0 font-mono text-muted-foreground tabular-nums">
					{chapter.chapterContentText.length.toLocaleString()} chars
				</span>
			</div>
			<p className="truncate text-muted-foreground">
				{snippet || <span className="italic">Empty chapter body</span>}
			</p>
		</li>
	);
}

function TxtChapterPreviewList({ chapters }: { chapters: ParsedTxtChapter[] }) {
	const [showAll, setShowAll] = useState(false);
	const isTruncated = !showAll && chapters.length > PREVIEW_HEAD_LIMIT + PREVIEW_TAIL_LIMIT;
	const headChapters = isTruncated ? chapters.slice(0, PREVIEW_HEAD_LIMIT) : chapters;
	const tailChapters = isTruncated ? chapters.slice(-PREVIEW_TAIL_LIMIT) : [];
	const omittedCount = chapters.length - headChapters.length - tailChapters.length;

	return (
		<div className="flex flex-col gap-1.5">
			<div className="flex items-center justify-between text-xs text-muted-foreground">
				<span>Chapter boundary preview</span>
				<span className="tabular-nums">
					{chapters.length.toLocaleString()}{" "}
					{chapters.length === 1 ? "chapter" : "chapters"}
				</span>
			</div>
			<div
				aria-label="Detected chapters preview"
				className="max-h-56 overflow-y-auto rounded-md border bg-muted/20"
			>
				<ul className="divide-y">
					{headChapters.map((chapter) => (
						<ChapterPreviewRow key={chapter.chapterNum} chapter={chapter} />
					))}
					{isTruncated && (
						<li className="flex items-center justify-between gap-2 bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
							<span>{omittedCount.toLocaleString()} more chapters hidden</span>
							<Button
								type="button"
								variant="ghost"
								size="xs"
								onClick={() => setShowAll(true)}
							>
								Show all
							</Button>
						</li>
					)}
					{tailChapters.map((chapter) => (
						<ChapterPreviewRow key={chapter.chapterNum} chapter={chapter} />
					))}
				</ul>
			</div>
		</div>
	);
}

function JsonUploadSummary({ file, summary }: { file: File; summary: ChapterUploadSummary }) {
	return (
		<Card>
			<CardHeader>
				<CardTitle className="truncate">{file.name}</CardTitle>
				<CardDescription>V1 JSON chapter upload</CardDescription>
			</CardHeader>
			<CardContent>
				<dl className="grid grid-cols-2 gap-4 text-sm">
					<div className="flex flex-col gap-1">
						<dt className="text-muted-foreground">Chapters</dt>
						<dd className="font-medium">{summary.chapterCount}</dd>
					</div>
					<div className="flex flex-col gap-1">
						<dt className="text-muted-foreground">Range</dt>
						<dd className="font-medium">
							{summary.minChapterNum}–{summary.maxChapterNum}
						</dd>
					</div>
				</dl>
			</CardContent>
		</Card>
	);
}

function TxtUploadSummary({
	customHeadingPattern,
	disabled,
	file,
	id,
	onCustomHeadingPatternChange,
	txtPreview,
}: {
	customHeadingPattern: string;
	disabled: boolean;
	file: File;
	id: string;
	onCustomHeadingPatternChange: (pattern: string) => void;
	txtPreview: TxtPreviewState;
}) {
	const regexInputId = `${id}-custom-heading-regex`;
	const { encoding, result } = txtPreview;

	return (
		<Card>
			<CardHeader>
				<CardTitle className="truncate">{file.name}</CardTitle>
				<CardDescription>Raw .txt chapter upload ({encoding})</CardDescription>
			</CardHeader>
			<CardContent className="flex flex-col gap-4">
				{result.ok && (
					<>
						<dl className="grid grid-cols-2 gap-4 text-sm sm:grid-cols-4">
							<div className="flex flex-col gap-1">
								<dt className="text-muted-foreground">Encoding</dt>
								<dd className="font-medium">{encoding}</dd>
							</div>
							<div className="flex flex-col gap-1">
								<dt className="text-muted-foreground">Chapters</dt>
								<dd className="font-medium">{result.summary.chapterCount}</dd>
							</div>
							<div className="flex flex-col gap-1">
								<dt className="text-muted-foreground">Range</dt>
								<dd className="font-medium">
									{result.summary.minChapterNum}–{result.summary.maxChapterNum}
								</dd>
							</div>
							<div className="flex flex-col gap-1">
								<dt className="text-muted-foreground">Characters</dt>
								<dd className="font-medium tabular-nums">
									{result.totalChars.toLocaleString()}
								</dd>
							</div>
						</dl>

						{result.preambleChars > 0 && (
							<p className="text-xs text-muted-foreground">
								Skipped {result.preambleChars.toLocaleString()}{" "}
								{result.preambleChars === 1 ? "character" : "characters"} of
								preamble before the first detected chapter.
							</p>
						)}
					</>
				)}

				<Field data-disabled={disabled} data-invalid={!result.ok}>
					<FieldLabel htmlFor={regexInputId}>Custom heading regex (optional)</FieldLabel>
					<Input
						id={regexInputId}
						disabled={disabled}
						aria-invalid={!result.ok}
						placeholder="e.g. ^第\d+章\s*(.*)$"
						value={customHeadingPattern}
						onChange={(event) => onCustomHeadingPatternChange(event.target.value)}
					/>
					<FieldDescription>
						Leave blank to use automatic CJK/English chapter heading detection. Capture
						group 1 (or the full matched line) is used as the chapter title.
					</FieldDescription>
				</Field>

				{result.ok && (
					<TxtChapterPreviewList
						key={`${file.name}:${file.size}:${customHeadingPattern}`}
						chapters={result.chapters}
					/>
				)}
			</CardContent>
		</Card>
	);
}

function ChapterUploadFileField({
	allowClear = false,
	customHeadingPattern,
	description = "Choose a V1 JSON or raw .txt file containing between 1 and 10,000 chapters.",
	disabled,
	file,
	fileError,
	fileInputKey,
	id,
	label = "Chapter file",
	onClear,
	onCustomHeadingPatternChange,
	onFileChange,
	summary,
	txtPreview,
}: ChapterUploadFileFieldProps) {
	return (
		<>
			<Field data-disabled={disabled} data-invalid={fileError !== null}>
				<FieldLabel htmlFor={id}>{label}</FieldLabel>
				<div className="flex items-center gap-2">
					<Input
						key={fileInputKey}
						accept=".json,.txt,application/json,text/plain"
						aria-invalid={fileError !== null}
						disabled={disabled}
						id={id}
						type="file"
						onChange={onFileChange}
					/>
					{allowClear && file !== null && onClear !== undefined && (
						<Button
							type="button"
							variant="outline"
							disabled={disabled}
							onClick={onClear}
						>
							Clear
						</Button>
					)}
				</div>
				<FieldDescription>{description}</FieldDescription>
				{fileError !== null && <FieldError>{fileError}</FieldError>}
			</Field>

			{file !== null && txtPreview !== null && (
				<TxtUploadSummary
					customHeadingPattern={customHeadingPattern}
					disabled={disabled}
					file={file}
					id={id}
					onCustomHeadingPatternChange={onCustomHeadingPatternChange}
					txtPreview={txtPreview}
				/>
			)}

			{file !== null && txtPreview === null && summary !== null && (
				<JsonUploadSummary file={file} summary={summary} />
			)}
		</>
	);
}

export { ChapterUploadFileField, useChapterUploadFile };
export type { TxtPreviewState };
