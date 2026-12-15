from enum import StrEnum

MAX_USER_NAME_LEN = 31

USER_TYPE_LEN = 10

MAX_INVITE_CODE_NOTE_LEN = 128
INVITE_CODE_PREFIX_LEN = 8
INVITE_CODE_HASH_LEN = 64


class UserType(StrEnum):
    """
    Enum of possible user types.
    """

    USER = "user"
    """User has permissions (type) of regular user"""
    ADMIN = "admin"
    """User has permissions (type) of admin"""
