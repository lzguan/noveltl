import { Result, Schema } from "effect";

import type { createChaptersByUploadChaptersUploadPostResponseError } from "@/api/endpoints/default/default";

const MAX_CHAPTERS = 10_000;
const MAX_CHAPTER_TITLE_LENGTH = 255;

const ChapterUploadV1Schema = Schema.Struct({
	chapterContentText: Schema.String,
	chapterIsPublic: Schema.optional(Schema.Boolean),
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
	draftCount: number;
	maxChapterNum: number;
	minChapterNum: number;
	publicCount: number;
};

type ChapterUploadParseResult =
	| { error: string; ok: false }
	| { ok: true; summary: ChapterUploadSummary };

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
	let publicCount = 0;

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
		if (chapter.chapterIsPublic === true) publicCount += 1;
	}

	return {
		ok: true,
		summary: {
			chapterCount: decoded.success.chapters.length,
			draftCount: decoded.success.chapters.length - publicCount,
			maxChapterNum,
			minChapterNum,
			publicCount,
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

export { getChapterUploadErrorMessage, parseChapterUploadV1 };
export type { ChapterUploadParseResult, ChapterUploadSummary };
