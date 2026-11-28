class ServiceError(Exception):
    """Application error with a message safe to return to the API caller."""

    def __init__(self, status: int, message: str) -> None:
        """Store the HTTP status and user-facing error message."""
        super().__init__(message)
        self.status = status
