import uuid
from dataclasses import dataclass, field


@dataclass
class RecordingPromotionDispatcher:
    promotions: list[uuid.UUID] = field(default_factory=list)
    enqueue_error: Exception | None = None

    async def aenqueue(self, promotion_id: uuid.UUID) -> None:
        if self.enqueue_error is not None:
            raise self.enqueue_error
        self.promotions.append(promotion_id)
