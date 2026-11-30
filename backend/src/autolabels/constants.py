from enum import IntEnum, StrEnum

MAX_MODEL_NAME_LEN = 128
MAX_POLLED_PROMOTIONS = 10


class AutoLabelProgress(StrEnum):
    """
    Status for an autolabel in database. One of 'failed', 'pending', 'processing', 'done'
    """

    FAILED = "failed"
    """Task for this autolabel failed"""
    PENDING = "pending"
    """Task for this autolabel queueing"""
    PROCESSING = "processing"
    """Task for this autolabel currently processing"""
    DONE = "done"
    """Task for this autolabel succeeded"""


class PromotionItemOutcome(StrEnum):
    """
    Result of promoting one chapter's autolabels. One of 'done', 'failed'; unprocessed items have no outcome.
    """

    DONE = "done"
    """Labels for this chapter were promoted"""
    FAILED = "failed"
    """This chapter could not be promoted"""


class AutoLabelRunStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    CANCELLED = "cancelled"
    COMPLETE = "complete"
    FAILED = "failed"


class NerSyncStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class SepPriority(IntEnum):
    HIGH = 1
    MED = 2
    LOW = 3
