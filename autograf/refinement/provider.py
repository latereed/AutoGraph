"""Provider boundary for structured-output model integrations."""

from typing import Protocol

from autograf.refinement.models import ProviderCallAudit, RefinementPlan
from autograf.refinement.prompt import RefinementPrompt


class RefinementProvider(Protocol):
    last_call: ProviderCallAudit | None

    def create_plan(self, prompt: RefinementPrompt) -> RefinementPlan:
        """Return a schema-validated plan; providers must not mutate project state."""
        ...


class StaticRefinementProvider:
    """Deterministic provider for tests and externally produced plan files."""

    def __init__(self, plan: RefinementPlan) -> None:
        self.plan = plan
        self.last_call: ProviderCallAudit | None = None

    def create_plan(self, prompt: RefinementPrompt) -> RefinementPlan:
        return self.plan
