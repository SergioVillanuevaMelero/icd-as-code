"""Exception types."""


class IcdError(Exception):
    """Raised when an ICD file cannot be loaded (bad YAML or bad structure)."""
