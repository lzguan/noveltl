"""
Exceptions used in the autolabeling service
"""

from src.exceptions import DuplicateException, NotFoundException


class AutoLabelNotFoundException(NotFoundException):
    pass


class AutoLabelRunConflictException(Exception):
    pass


class PromotionAlreadyActiveException(DuplicateException):
    pass


class AutoLabelDuplicateException(DuplicateException):
    pass


class EnqueueFailedException(Exception):
    pass
