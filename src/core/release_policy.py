"""Refuse fabrication release until final-artifact qualification is established.

This policy has no approval inputs, configuration switches, or successful path.
Draft design and raw conversion operations do not grant release approval.
"""
from typing import NoReturn

FABRICATION_RELEASE_REFUSAL = (
    "Fabrication release is unavailable: qualification of the final design and "
    "manufacturing artifacts has not been established. Use draft design or raw "
    "conversion commands for inspection; their outputs are not fabrication-qualified."
)


class FabricationReleaseUnavailable(RuntimeError):
    """The application has no reviewed authority to approve fabrication release."""


def refuse_fabrication_release() -> NoReturn:
    """Raise FabricationReleaseUnavailable without inspecting inputs or doing I/O."""
    raise FabricationReleaseUnavailable(FABRICATION_RELEASE_REFUSAL)
