// @vitest-environment node
import { describe, expect, it } from "vitest";

import { Role } from "@/api/models/role";
import { UserType } from "@/api/models/userType";
import { deriveNovelRole } from "./EditNovelPage";

const contributors = [
	{ userId: "owner-1", novelId: "novel-1", contributorRole: Role.owner },
	{ userId: "editor-1", novelId: "novel-1", contributorRole: Role.editor },
	{ userId: "viewer-1", novelId: "novel-1", contributorRole: Role.viewer },
];

describe("deriveNovelRole", () => {
	it("returns owner for platform admins even when not listed as a contributor", () => {
		expect(
			deriveNovelRole(
				{ userId: "admin-1", userName: "admin", userType: UserType.admin },
				contributors,
			),
		).toBe(Role.owner);
	});

	it("returns the matching contributor role for regular users", () => {
		expect(
			deriveNovelRole(
				{ userId: "editor-1", userName: "ed", userType: UserType.user },
				contributors,
			),
		).toBe(Role.editor);
		expect(
			deriveNovelRole(
				{ userId: "viewer-1", userName: "vw", userType: UserType.user },
				contributors,
			),
		).toBe(Role.viewer);
	});

	it("falls back to viewer for non-contributors and null users", () => {
		expect(
			deriveNovelRole(
				{ userId: "outsider-1", userName: "out", userType: UserType.user },
				contributors,
			),
		).toBe(Role.viewer);
		expect(deriveNovelRole(null, contributors)).toBe(Role.viewer);
	});
});
