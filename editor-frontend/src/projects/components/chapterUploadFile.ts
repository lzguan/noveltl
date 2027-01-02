import { Result, Schema } from "effect";

import type { createChaptersByUploadChaptersUploadPostResponseError } from "@/api/endpoints/default/default";

const MAX_CHAPTERS = 10_000;
const MAX_CHAPTER_TITLE_LENGTH = 255;
const MAX_DEFAULT_HEADING_LENGTH = 80;

const DIVIDER_BANNER_RE =
	/^(?:[=\-*~#_+—─━·•＝－\s]+$|[=\-*~#_+—─━·•＝－]{2,}|.*(?:={3,}|-{3,}|─{3,}|━{3,}|\*{3,}))/u;
const CJK_NUMBERED_HEADING_RE =
	/^第\s*[0-9０-９零一二三四五六七八九十百千万两〇]+\s*[章节回集话篇](?:[\s：:、.\-—]*(.*))?$/u;
const CJK_SPECIAL_HEADING_RE =
	/^(?:番外篇?|外传|序章|序幕|楔子|尾声|终章|后记)(?:$|[\s：:、.\-—0-9０-９零一二三四五六七八九十（(【[].*)$/u;
const ENGLISH_HEADING_RE = /^Chapter\s+\d+(?:[\s:.\-—]+(.*))?$/i;
const NUMERIC_HEADING_RE = /^\d{1,5}[\s.、：:\-—]+\S.*$/u;
const HORIZONTAL_TRIM_RE = /^[ \t\u3000]+|[ \t\u3000]+$/g;

const ChapterUploadV1Schema = Schema.Struct({
	chapterContentText: Schema.String,
	chapterNum: Schema.Number.check(Schema.isInt()),
	chapterTitle: Schema.optional(
		Schema.NullOr(Schema.String.check(Schema.isMaxLength(MAX_CHAPTER_TITLE_LENGTH))),
	),
});

const BulkChapterUploadV1Schema = Schema.Struct({
	chapters: Schema.Array(ChapterUploadV1Schema).check(
		Schema.isMinLength(1),
		Schema.isMaxLength(MAX_CHAPTERS),
	),
});

type ChapterUploadSummary = {
	chapterCount: number;
	maxChapterNum: number;
	minChapterNum: number;
};

type ChapterUploadParseResult =
	| { error: string; ok: false }
	| { ok: true; summary: ChapterUploadSummary };

type DetectedTxtEncoding = "UTF-8" | "GB18030" | "UTF-16";

type DecodedNovelText = {
	encoding: DetectedTxtEncoding;
	text: string;
};

type ParsedTxtChapter = {
	chapterContentText: string;
	chapterNum: number;
	chapterTitle: string;
};

type TxtChapterUploadParseResult =
	| { error: string; ok: false }
	| {
			chapters: ParsedTxtChapter[];
			ok: true;
			preambleChars: number;
			summary: ChapterUploadSummary;
			totalChars: number;
	  };

function normalizeLineEndings(text: string): string {
	return text.replace(/^\uFEFF/, "").replace(/\r\n?/g, "\n");
}

function decodeNovelBytes(buffer: ArrayBuffer): DecodedNovelText {
	const bytes = new Uint8Array(buffer);

	if (bytes.length >= 3 && bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf) {
		return {
			encoding: "UTF-8",
			text: normalizeLineEndings(new TextDecoder("utf-8").decode(bytes)),
		};
	}

	if (bytes.length >= 2 && bytes[0] === 0xff && bytes[1] === 0xfe) {
		return {
			encoding: "UTF-16",
			text: normalizeLineEndings(new TextDecoder("utf-16le").decode(bytes)),
		};
	}

	if (bytes.length >= 2 && bytes[0] === 0xfe && bytes[1] === 0xff) {
		return {
			encoding: "UTF-16",
			text: normalizeLineEndings(new TextDecoder("utf-16be").decode(bytes)),
		};
	}

	try {
		return {
			encoding: "UTF-8",
			text: normalizeLineEndings(new TextDecoder("utf-8", { fatal: true }).decode(bytes)),
		};
	} catch {
		return {
			encoding: "GB18030",
			text: normalizeLineEndings(new TextDecoder("gb18030").decode(bytes)),
		};
	}
}

function matchDefaultHeading(trimmedLine: string): string | null {
	if (trimmedLine.length === 0 || trimmedLine.length > MAX_DEFAULT_HEADING_LENGTH) {
		return null;
	}
	if (DIVIDER_BANNER_RE.test(trimmedLine)) {
		return null;
	}
	if (
		CJK_NUMBERED_HEADING_RE.test(trimmedLine) ||
		CJK_SPECIAL_HEADING_RE.test(trimmedLine) ||
		ENGLISH_HEADING_RE.test(trimmedLine) ||
		NUMERIC_HEADING_RE.test(trimmedLine)
	) {
		return trimmedLine.slice(0, MAX_CHAPTER_TITLE_LENGTH);
	}
	return null;
}

function cleanChapterBody(lines: string[]): string {
	const cleanedLines = lines.map((line) => line.replace(HORIZONTAL_TRIM_RE, ""));
	let start = 0;
	while (start < cleanedLines.length && cleanedLines[start] === "") {
		start += 1;
	}
	let end = cleanedLines.length;
	while (end > start && cleanedLines[end - 1] === "") {
		end -= 1;
	}
	if (start >= end) {
		return "";
	}
	return cleanedLines
		.slice(start, end)
		.join("\n")
		.replace(/\n{3,}/g, "\n\n");
}

function parseChapterUploadTxt(
	text: string,
	options?: { customHeadingPattern?: string },
): TxtChapterUploadParseResult {
	const trimmedPattern = options?.customHeadingPattern?.trim() ?? "";
	let customRegex: RegExp | null = null;
	if (trimmedPattern !== "") {
		try {
			customRegex = new RegExp(trimmedPattern, "u");
		} catch {
			return {
				error: "Invalid custom heading regular expression.",
				ok: false,
			};
		}
		if (customRegex.test("")) {
			return {
				error: "Custom heading regex must not match empty lines.",
				ok: false,
			};
		}
	}

	const normalized = normalizeLineEndings(text);
	const rawLines = normalized.split("\n");
	const preambleLines: string[] = [];

	type RawChapterBucket = {
		bodyLines: string[];
		hasBodyContent: boolean;
		rawHeading: string;
		title: string;
	};
	const buckets: RawChapterBucket[] = [];

	for (const line of rawLines) {
		const trimmed = line.replace(HORIZONTAL_TRIM_RE, "");
		let matchedTitle: string | null = null;

		if (trimmed.length > 0) {
			if (customRegex !== null) {
				const match = customRegex.exec(trimmed);
				if (match !== null && match[0].length > 0) {
					const captured = match[1]?.trim();
					matchedTitle = (captured && captured.length > 0 ? captured : trimmed).slice(
						0,
						MAX_CHAPTER_TITLE_LENGTH,
					);
				}
			} else {
				matchedTitle = matchDefaultHeading(trimmed);
			}
		}

		const current = buckets.at(-1);
		if (matchedTitle !== null) {
			if (
				current !== undefined &&
				!current.hasBodyContent &&
				trimmed === current.rawHeading
			) {
				continue;
			}
			buckets.push({
				bodyLines: [],
				hasBodyContent: false,
				rawHeading: trimmed,
				title: matchedTitle,
			});
			continue;
		}

		if (current === undefined) {
			preambleLines.push(line);
		} else {
			if (!current.hasBodyContent && trimmed === current.rawHeading) {
				continue;
			}
			if (trimmed.length > 0) {
				current.hasBodyContent = true;
			}
			current.bodyLines.push(line);
		}
	}

	if (buckets.length === 0) {
		return {
			error:
				customRegex !== null
					? "No chapters matched the custom heading regex. Adjust the pattern and try again."
					: "No chapter headings were detected. Try providing a custom heading regex.",
			ok: false,
		};
	}

	if (buckets.length > MAX_CHAPTERS) {
		return {
			error: `Detected ${buckets.length.toLocaleString()} chapters, which exceeds the ${MAX_CHAPTERS.toLocaleString()}-chapter limit. Adjust the custom heading regex to narrow matches.`,
			ok: false,
		};
	}

	let totalChars = 0;
	const chapters: ParsedTxtChapter[] = buckets.map((bucket, index) => {
		const chapterContentText = cleanChapterBody(bucket.bodyLines);
		totalChars += chapterContentText.length;
		return {
			chapterContentText,
			chapterNum: index + 1,
			chapterTitle: bucket.title,
		};
	});

	const preambleChars = cleanChapterBody(preambleLines).length;

	return {
		chapters,
		ok: true,
		preambleChars,
		summary: {
			chapterCount: chapters.length,
			maxChapterNum: chapters.length,
			minChapterNum: 1,
		},
		totalChars,
	};
}

function buildV1UploadFileFromChapters(
	chapters: ParsedTxtChapter[],
	originalFileName: string,
): File {
	const baseName = originalFileName.replace(/\.txt$/i, "");
	const jsonFileName = `${baseName || "chapters"}.json`;
	return new File([JSON.stringify({ chapters })], jsonFileName, {
		type: "application/json",
	});
}

function isTxtUploadFile(file: File): boolean {
	const lowerName = file.name.toLowerCase();
	if (lowerName.endsWith(".txt")) return true;
	if (lowerName.endsWith(".json")) return false;
	return file.type === "text/plain";
}

function parseChapterUploadV1(text: string): ChapterUploadParseResult {
	let value: unknown;
	try {
		value = JSON.parse(text);
	} catch {
		return { error: "The selected file is not valid JSON.", ok: false };
	}

	const decoded = Schema.decodeUnknownResult(BulkChapterUploadV1Schema)(value);
	if (Result.isFailure(decoded)) {
		return {
			error: "The selected file does not match the V1 chapter upload format.",
			ok: false,
		};
	}

	const seenChapterNums = new Set<number>();
	let minChapterNum = Number.POSITIVE_INFINITY;
	let maxChapterNum = Number.NEGATIVE_INFINITY;

	for (const chapter of decoded.success.chapters) {
		if (seenChapterNums.has(chapter.chapterNum)) {
			return {
				error: `Duplicate chapter number ${chapter.chapterNum} in file.`,
				ok: false,
			};
		}
		seenChapterNums.add(chapter.chapterNum);
		if (chapter.chapterNum < minChapterNum) minChapterNum = chapter.chapterNum;
		if (chapter.chapterNum > maxChapterNum) maxChapterNum = chapter.chapterNum;
	}

	return {
		ok: true,
		summary: {
			chapterCount: decoded.success.chapters.length,
			maxChapterNum,
			minChapterNum,
		},
	};
}

function getChapterUploadErrorMessage(
	response: createChaptersByUploadChaptersUploadPostResponseError,
	fallback: string,
): string {
	switch (response.status) {
		case 400:
		case 401:
		case 404:
		case 409:
			return response.data.detail;
		default:
			return fallback;
	}
}

export {
	buildV1UploadFileFromChapters,
	decodeNovelBytes,
	getChapterUploadErrorMessage,
	isTxtUploadFile,
	parseChapterUploadTxt,
	parseChapterUploadV1,
};
export type {
	ChapterUploadSummary,
	DecodedNovelText,
	DetectedTxtEncoding,
	ParsedTxtChapter,
	TxtChapterUploadParseResult,
};
