class NerApiException(Exception):
    pass


class ChunkTooLargeException(NerApiException):
    pass


class TokenDoesNotExistException(NerApiException):
    pass
