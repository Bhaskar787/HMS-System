class NumberingError(RuntimeError):
    """A number series was used in a way that could break gap-free numbering."""


class AppendOnlyError(RuntimeError):
    """An append-only record (for example a Consent) was changed or deleted."""