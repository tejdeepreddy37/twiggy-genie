"""Typed domain exceptions shared across REST and MCP transport layers."""


class DomainError(Exception):
    """Base exception for all Twiggy Genie domain errors."""

    def __init__(self, message: str, *, code: str = "DOMAIN_ERROR") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class NotFoundError(DomainError):
    """Raised when a requested resource does not exist or is not owned by the caller."""

    def __init__(self, message: str, *, code: str = "NOT_FOUND") -> None:
        super().__init__(message, code=code)


class ValidationDomainError(DomainError):
    """Raised when domain input, coordinates, allergens, or filter parameters are invalid."""

    def __init__(self, message: str, *, code: str = "VALIDATION_ERROR") -> None:
        super().__init__(message, code=code)


class MalformedDishDataError(ValidationDomainError):
    """Raised when a persisted dish record has malformed/unknown diet or allergen data."""

    def __init__(self, message: str, *, code: str = "MALFORMED_DISH_DATA") -> None:
        super().__init__(message, code=code)


class RestrictionViolationError(DomainError):
    """Raised when an operation violates diet, allergen, budget, or restaurant-open rules."""

    def __init__(self, message: str, *, code: str = "RESTRICTION_VIOLATION") -> None:
        super().__init__(message, code=code)


class ConflictError(DomainError):
    """Raised on state conflicts such as expired sessions or cart/order mismatches."""

    def __init__(self, message: str, *, code: str = "CONFLICT") -> None:
        super().__init__(message, code=code)


class AuthenticationError(DomainError):
    """Raised when credentials or bearer tokens are missing, invalid, or expired."""

    def __init__(self, message: str, *, code: str = "UNAUTHORIZED") -> None:
        super().__init__(message, code=code)
