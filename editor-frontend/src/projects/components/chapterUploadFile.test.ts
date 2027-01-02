// @vitest-environment node
/// <reference types="node" />

import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import {
	buildV1UploadFileFromChapters,
	decodeNovelBytes,
	parseChapterUploadTxt,
	parseChapterUploadV1,
} from "./chapterUploadFile";

const STARFALL_UPLOAD_ARTIFACT = resolve(
	dirname(fileURLToPath(import.meta.url)),
	"../../../../editor-backend/tests/test_data/artifacts/chapter-upload/v1/starfall.json",
);

describe("parseChapterUploadV1", () => {
	it("parses the shared Starfall V1 upload artifact", () => {
		const result = parseChapterUploadV1(readFileSync(STARFALL_UPLOAD_ARTIFACT, "utf8"));

		expect(result).toEqual({
			ok: true,
			summary: {
				chapterCount: 4,
				maxChapterNum: 4,
				minChapterNum: 1,
			},
		});
	});

	it("summarizes a valid upload document", () => {
		const result = parseChapterUploadV1(
			JSON.stringify({
				chapters: [
					{
						chapterContentText: "One",
						chapterIsPublic: true,
						chapterNum: 1,
						chapterTitle: "First",
					},
					{ chapterContentText: "", chapterNum: 4 },
				],
			}),
		);

		expect(result).toEqual({
			ok: true,
			summary: {
				chapterCount: 2,
				maxChapterNum: 4,
				minChapterNum: 1,
			},
		});
	});

	it("rejects malformed JSON", () => {
		expect(parseChapterUploadV1('{"chapters":')).toEqual({
			error: "The selected file is not valid JSON.",
			ok: false,
		});
	});

	it.each([
		{ chapters: [] },
		{ chapters: [{ chapterContentText: "Text", chapterNum: 1.5 }] },
		{ chapters: [{ chapterNum: 1 }] },
	])("rejects documents outside the V1 schema", (document) => {
		expect(parseChapterUploadV1(JSON.stringify(document))).toEqual({
			error: "The selected file does not match the V1 chapter upload format.",
			ok: false,
		});
	});

	it("rejects duplicate chapter numbers in the same file", () => {
		expect(
			parseChapterUploadV1(
				JSON.stringify({
					chapters: [
						{ chapterContentText: "One", chapterNum: 2 },
						{ chapterContentText: "Duplicate", chapterNum: 2 },
					],
				}),
			),
		).toEqual({
			error: "Duplicate chapter number 2 in file.",
			ok: false,
		});
	});
});

describe("decodeNovelBytes", () => {
	it("decodes UTF-8 with BOM and normalizes CRLF line endings", () => {
		const utf8Body = new TextEncoder().encode("第1章 开始\r\n第一段\r\n");
		const withBom = new Uint8Array(3 + utf8Body.length);
		withBom.set([0xef, 0xbb, 0xbf], 0);
		withBom.set(utf8Body, 3);

		expect(decodeNovelBytes(withBom.buffer)).toEqual({
			encoding: "UTF-8",
			text: "第1章 开始\n第一段\n",
		});
	});

	it("falls back to GB18030 for non-UTF-8 Chinese novel bytes", () => {
		// "第1章 归来\r\n正文内容" encoded in GB18030
		const gb18030 = new Uint8Array([
			0xb5, 0xda, 0x31, 0xd5, 0xc2, 0x20, 0xb9, 0xe9, 0xc0, 0xb4, 0x0d, 0x0a, 0xd5, 0xfd,
			0xce, 0xc4, 0xc4, 0xda, 0xc8, 0xdd,
		]);

		expect(decodeNovelBytes(gb18030.buffer)).toEqual({
			encoding: "GB18030",
			text: "第1章 归来\n正文内容",
		});
	});

	it("decodes UTF-16 LE and BE BOM buffers", () => {
		// UTF-16 LE BOM + "A\n"
		const utf16le = new Uint8Array([0xff, 0xfe, 0x41, 0x00, 0x0a, 0x00]);
		expect(decodeNovelBytes(utf16le.buffer)).toEqual({
			encoding: "UTF-16",
			text: "A\n",
		});

		// UTF-16 BE BOM + "A\n"
		const utf16be = new Uint8Array([0xfe, 0xff, 0x00, 0x41, 0x00, 0x0a]);
		expect(decodeNovelBytes(utf16be.buffer)).toEqual({
			encoding: "UTF-16",
			text: "A\n",
		});
	});
});

describe("parseChapterUploadTxt", () => {
	it("splits CJK chapters sequentially across skipped numbers, volume banners, and 番外", () => {
		const raw = [
			"书名：星辰变",
			"内容简介：一段关于修行的故事。",
			"",
			"=== 第一卷 ===",
			"序章 寒夜",
			"　　风雪交加。   ",
			"",
			"------章节内容开始-------",
			"第3章 陨落",
			"　　少年站在悬崖边。",
			"",
			"第5章 觉醒",
			"　　尾声渐近，夜色越来越深。",
			"",
			"=== 第二卷 ===",
			"第1章 重返故土",
			"　　十年之后。",
			"",
			"番外1 归途",
			"　　夕阳西下。",
		].join("\n");

		const result = parseChapterUploadTxt(raw);
		expect(result.ok).toBe(true);
		if (!result.ok) return;

		expect(result.summary).toEqual({
			chapterCount: 5,
			maxChapterNum: 5,
			minChapterNum: 1,
		});
		expect(result.preambleChars).toBeGreaterThan(0);
		expect(result.chapters.map((c) => [c.chapterNum, c.chapterTitle])).toEqual([
			[1, "序章 寒夜"],
			[2, "第3章 陨落"],
			[3, "第5章 觉醒"],
			[4, "第1章 重返故土"],
			[5, "番外1 归途"],
		]);
		expect(result.chapters[0].chapterContentText).toBe(
			"风雪交加。\n\n------章节内容开始-------",
		);
		expect(result.chapters[1].chapterContentText).toBe("少年站在悬崖边。");
		expect(result.chapters[2].chapterContentText).toBe(
			"尾声渐近，夜色越来越深。\n\n=== 第二卷 ===",
		);
		expect(result.chapters[4].chapterContentText).toBe("夕阳西下。");
	});

	it("strips redundant duplicate heading lines at the start of a chapter body", () => {
		const raw = [
			"第1章 初遇",
			"第1章 初遇",
			"",
			"　　正文第一段。  ",
			"",
			"",
			"",
			"　　正文第二段。",
		].join("\n");

		const result = parseChapterUploadTxt(raw);
		expect(result.ok).toBe(true);
		if (!result.ok) return;

		expect(result.preambleChars).toBe(0);
		expect(result.chapters).toEqual([
			{
				chapterContentText: "正文第一段。\n\n正文第二段。",
				chapterNum: 1,
				chapterTitle: "第1章 初遇",
			},
		]);
	});

	it("splits English and numeric chapter headings", () => {
		const raw = [
			"Chapter 1: Dawn",
			"First body.",
			"",
			"2. Second Awakening",
			"Second body.",
		].join("\n");

		const result = parseChapterUploadTxt(raw);
		expect(result.ok).toBe(true);
		if (!result.ok) return;

		expect(result.chapters).toEqual([
			{ chapterContentText: "First body.", chapterNum: 1, chapterTitle: "Chapter 1: Dawn" },
			{
				chapterContentText: "Second body.",
				chapterNum: 2,
				chapterTitle: "2. Second Awakening",
			},
		]);
	});

	it("supports custom heading regex with capture group title extraction", () => {
		const raw = [
			"Intro text",
			"### Episode Alpha",
			"Alpha body.",
			"### Episode Beta",
			"Beta body.",
		].join("\n");

		const result = parseChapterUploadTxt(raw, {
			customHeadingPattern: "^###\\s+(.+)$",
		});
		expect(result.ok).toBe(true);
		if (!result.ok) return;

		expect(result.preambleChars).toBe("Intro text".length);
		expect(result.chapters).toEqual([
			{ chapterContentText: "Alpha body.", chapterNum: 1, chapterTitle: "Episode Alpha" },
			{ chapterContentText: "Beta body.", chapterNum: 2, chapterTitle: "Episode Beta" },
		]);
	});

	it("rejects invalid, empty-matching, and zero-match regexes", () => {
		expect(parseChapterUploadTxt("Hello", { customHeadingPattern: "[" })).toEqual({
			error: "Invalid custom heading regular expression.",
			ok: false,
		});

		expect(parseChapterUploadTxt("Hello", { customHeadingPattern: ".*" })).toEqual({
			error: "Custom heading regex must not match empty lines.",
			ok: false,
		});

		expect(parseChapterUploadTxt("Just plain prose without headings.")).toEqual({
			error: "No chapter headings were detected. Try providing a custom heading regex.",
			ok: false,
		});

		expect(
			parseChapterUploadTxt("Just plain prose.", { customHeadingPattern: "^###\\s+" }),
		).toEqual({
			error: "No chapters matched the custom heading regex. Adjust the pattern and try again.",
			ok: false,
		});
	});

	it("converts parsed chapters into a valid V1 JSON File", async () => {
		const parsed = parseChapterUploadTxt("第1章 开始\n第一段\n第2章 继续\n第二段");
		expect(parsed.ok).toBe(true);
		if (!parsed.ok) return;

		const jsonFile = buildV1UploadFileFromChapters(parsed.chapters, "my-novel.txt");
		expect(jsonFile.name).toBe("my-novel.json");
		expect(jsonFile.type).toBe("application/json");
		const v1Result = parseChapterUploadV1(await jsonFile.text());
		expect(v1Result).toEqual({
			ok: true,
			summary: {
				chapterCount: 2,
				maxChapterNum: 2,
				minChapterNum: 1,
			},
		});
	});
});
