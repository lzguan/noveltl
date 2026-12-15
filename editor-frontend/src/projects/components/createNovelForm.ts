import { NovelType } from "@/api/models";

type CreateNovelFormValues = {
	languageCode: string;
	novelAuthor: string;
	novelDescription: string;
	novelTitle: string;
	novelType: NovelType;
	sourceWorkId: string | null;
};

const createNovelDefaultValues: CreateNovelFormValues = {
	languageCode: "",
	novelAuthor: "",
	novelDescription: "",
	novelTitle: "",
	novelType: NovelType.original,
	sourceWorkId: null,
};

function novelTypeFromValue(value: string): NovelType {
	switch (value) {
		case NovelType.translation:
			return NovelType.translation;
		case NovelType.other:
			return NovelType.other;
		default:
			return NovelType.original;
	}
}

export { createNovelDefaultValues, novelTypeFromValue, type CreateNovelFormValues };
