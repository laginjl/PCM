class RuleError(Exception):
    """A request that breaks a stated rule. The message is shown to the person."""


class Forbidden(RuleError):
    """The person's role or scope does not allow this."""
