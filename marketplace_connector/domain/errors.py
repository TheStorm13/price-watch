"""Errors exposed consistently by every marketplace connector."""

from typing import Optional


class ConnectorError(Exception):
    """Base class for expected connector failures."""


class InvalidProductId(ConnectorError, ValueError):
    pass


class ProductNotFound(ConnectorError):
    pass


class ArticleNotFound(ProductNotFound):
    pass


class AuthenticationRequired(ConnectorError):
    pass


class ChallengeRequired(ConnectorError):
    pass


class AgeConfirmationRequired(ChallengeRequired):
    """The marketplace requires the user to confirm their age."""


class RateLimited(ConnectorError):
    def __init__(self, message: str, retry_after: Optional[float] = None, *, retry_allowed: bool = True):
        super().__init__(message)
        self.retry_after = retry_after
        self.retry_allowed = retry_allowed


class MarketplaceUnavailable(ConnectorError):
    pass


class SessionUnavailable(MarketplaceUnavailable):
    """Further attempts in this collection session cannot succeed."""


class MarketplaceSchemaChanged(ConnectorError):
    pass


class UnsupportedStorefront(MarketplaceSchemaChanged):
    """The loaded storefront lacks the required product services."""


class UnknownMarketplace(ConnectorError):
    pass


class UnsafeBrowserTeardown(ConnectorError):
    """Collection must stop: request termination could not be confirmed."""
    pass
