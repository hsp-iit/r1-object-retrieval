class WrongFrameTypeError(Exception):
    """Raised when the frame type is not as expected."""
    pass

class FrameNotAvailableError(Exception):
    """Raised when no new frame is available."""
    pass

class InputNotInitializedError(Exception):
    """Raised when the input module is not initialized."""
    pass

class OutputNotInitializedError(Exception):
    """Raised when the output module is not initialized."""
    pass