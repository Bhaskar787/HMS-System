class NumberingError(RuntimeError):
    """A number series was used in a way that could break gap-free numbering."""


class AppendOnlyError(RuntimeError):
    """An append-only record (for example a Consent) was changed or deleted."""


class ModuleDisabledError(PermissionError):
    """A module is turned off for this facility."""

    def __init__(self, module_code: str):
        self.module_code = module_code
        super().__init__(f"Module '{module_code}' is disabled for this facility.")


class ModuleLockedError(ValueError):
    """A module that must stay on was asked to turn off."""