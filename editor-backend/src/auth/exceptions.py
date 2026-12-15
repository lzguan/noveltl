"""
Exceptions related to authorization
"""

from src.exceptions import DuplicateException, NotFoundException


class UserNotFoundException(NotFoundException):
    pass


class UserAuthenticationFailedException(Exception):
    pass


class UserNameDuplicateException(DuplicateException):
    pass


class InvalidInviteCodeException(Exception):
    pass


class InviteCodeNotFoundException(NotFoundException):
    pass
