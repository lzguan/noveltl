import { expect, test } from "@playwright/test";

import { latestChapterContent, loginByApi } from "../helpers/api.js";
import { readSeed } from "../helpers/seed.js";

test("persists editor text changes to the backend", async ({ page, request }) => {
	const seed = readSeed();
	const token = await loginByApi(page, request);
	const initialContent = await latestChapterContent(request, token, seed.chapterId);

	await page.goto(`/edit/novels/${seed.novelId}`);
	await page
		.getByRole("button", { name: `Chapter 1: ${seed.chapterTitle}`, exact: true })
		.click();
	await expect(page.locator(".cm-content")).toContainText(seed.chapterText);

	await page.getByRole("button", { name: "Edit", exact: true }).click();
	await page.locator(".cm-content").click();
	await page.keyboard.press(process.platform === "darwin" ? "Meta+Home" : "Control+Home");
	await page.keyboard.type("Dear ");
	const expectedText = `Dear ${initialContent.chapterContentText}`;

	await expect
		.poll(async () => {
			const content = await latestChapterContent(request, token, seed.chapterId);
			return content.chapterContentText;
		})
		.toBe(expectedText);

	const updatedContent = await latestChapterContent(request, token, seed.chapterId);
	expect(updatedContent.chapterContentVersion).toBeGreaterThan(
		initialContent.chapterContentVersion,
	);
	expect(updatedContent.chapterContentText).toBe(expectedText);

	await page.reload();
	await page
		.getByRole("button", { name: `Chapter 1: ${seed.chapterTitle}`, exact: true })
		.click();
	await expect(page.locator(".cm-content")).toContainText(expectedText);
});
