"""Navigation metadata shared by the shell and its pages."""

from dataclasses import dataclass
from enum import Enum


class PageKey(str, Enum):
    """Stable identifiers for each step in the learning workflow."""

    HOME = "home"
    INPUT_SYSTEM = "input_system"
    AUGMENTED_MATRIX = "augmented_matrix"
    ELIMINATION_STEPS = "elimination_steps"
    SYSTEM_ANALYSIS = "system_analysis"
    BACK_SUBSTITUTION = "back_substitution"
    FINAL_SOLUTION = "final_solution"
    MATRIX_INVERSE = "matrix_inverse"


@dataclass(frozen=True)
class PageSpec:
    """Display metadata for one page in the shell."""

    key: PageKey
    label: str
    title: str
    subtitle: str


PAGE_SPECS = (
    PageSpec(
        PageKey.HOME,
        "Home",
        "Gaussian Elimination Visual Solver",
        "Solve linear systems step by step using Gaussian Elimination",
    ),
    PageSpec(
        PageKey.INPUT_SYSTEM,
        "Input System",
        "Define your linear system",
        "Set up the equations that will guide the walkthrough.",
    ),
    PageSpec(
        PageKey.AUGMENTED_MATRIX,
        "Augmented Matrix",
        "Build the augmented matrix",
        "See your equations arranged as a single matrix.",
    ),
    PageSpec(
        PageKey.ELIMINATION_STEPS,
        "Elimination Steps",
        "Follow each row operation",
        "Inspect one Gaussian Elimination move at a time.",
    ),
    PageSpec(
        PageKey.SYSTEM_ANALYSIS,
        "System Analysis",
        "Understand the transformed system",
        "See its classification, pivots, free variables, and elimination result together.",
    ),
    PageSpec(
        PageKey.BACK_SUBSTITUTION,
        "Back Substitution",
        "Work upward through the equations",
        "Use the echelon form to determine each variable.",
    ),
    PageSpec(
        PageKey.FINAL_SOLUTION,
        "Final Solution",
        "Review the final solution",
        "Keep the result and the reasoning together in one place.",
    ),
    PageSpec(
        PageKey.MATRIX_INVERSE,
        "Matrix Inverse",
        "Find the inverse matrix",
        "Track [A | I] through exact row operations and verify both identity products.",
    ),
)


def page_spec(key: PageKey) -> PageSpec:
    """Return the metadata associated with ``key``."""

    for spec in PAGE_SPECS:
        if spec.key == key:
            return spec
    raise KeyError(f"Unknown page key: {key!r}")
