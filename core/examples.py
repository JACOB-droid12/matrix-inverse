"""Built-in teaching systems and the idea each one is meant to show."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


SolutionKind = Literal["unique", "infinite", "no_solution"]


@dataclass(frozen=True, slots=True)
class TeachingExample:
    """One augmented matrix with its expected outcome and teaching note."""

    key: str
    title: str
    matrix: tuple[tuple[float, ...], ...]
    expected_classification: SolutionKind
    expected_answer: tuple[float, ...] | None
    expected_family: tuple[str, ...] | None
    teaching_note: str

    def __post_init__(self) -> None:
        rows = tuple(tuple(float(value) for value in row) for row in self.matrix)
        if not rows or len(rows[0]) < 2 or any(len(row) != len(rows[0]) for row in rows):
            raise ValueError("Teaching examples must use a rectangular augmented matrix.")
        object.__setattr__(self, "matrix", rows)
        if self.expected_answer is not None:
            object.__setattr__(
                self, "expected_answer", tuple(float(value) for value in self.expected_answer)
            )
        if self.expected_family is not None:
            object.__setattr__(self, "expected_family", tuple(self.expected_family))
        if not self.key.strip() or not self.title.strip() or not self.teaching_note.strip():
            raise ValueError("Each teaching example needs an ID, title, and learning note.")

    @property
    def equation_count(self) -> int:
        return len(self.matrix)

    @property
    def variable_count(self) -> int:
        return len(self.matrix[0]) - 1


EXAMPLES: tuple[TeachingExample, ...] = (
    TeachingExample(
        key="original",
        title="Original teaching problem",
        matrix=((2, 2, -1, -8), (1, -3, 1, 14), (3, 1, -2, -8)),
        expected_classification="unique",
        expected_answer=(1, -3, 4),
        expected_family=None,
        teaching_note="Follow how the row operations isolate all three variables.",
    ),
    TeachingExample(
        key="row-swap",
        title="A pivot needs a row swap",
        matrix=((0, 1, 2), (1, 1, 3)),
        expected_classification="unique",
        expected_answer=(1, 2),
        expected_family=None,
        teaching_note="Notice how swapping the equations puts a nonzero pivot in the first column.",
    ),
    TeachingExample(
        key="no-solution",
        title="A contradictory row",
        matrix=((1, 1, 2), (2, 2, 5)),
        expected_classification="no_solution",
        expected_answer=None,
        expected_family=None,
        teaching_note="Look for the row that says the same left side equals two different constants.",
    ),
    TeachingExample(
        key="infinite-solutions",
        title="One free parameter",
        matrix=((1, 2, 3), (2, 4, 6)),
        expected_classification="infinite",
        expected_answer=None,
        expected_family=("x1 = 3 - 2t1", "x2 = t1"),
        teaching_note="The equations agree, leaving one variable free to choose.",
    ),
    TeachingExample(
        key="extra-consistent-equation",
        title="More equations, one solution",
        matrix=((1, 0, 2), (0, 1, 3), (1, 1, 5)),
        expected_classification="unique",
        expected_answer=(2, 3),
        expected_family=None,
        teaching_note="An extra equation can confirm the same unique solution instead of making the system inconsistent.",
    ),
    TeachingExample(
        key="small-coefficients",
        title="A very small scaled equation",
        matrix=((1e-12, 1e-12),),
        expected_classification="unique",
        expected_answer=(1,),
        expected_family=None,
        teaching_note="Scaling both sides of an equation by the same nonzero value preserves its solution.",
    ),
)


def get_examples() -> tuple[TeachingExample, ...]:
    """Return the immutable catalogue in its display order."""

    return EXAMPLES


def get_example(key: str) -> TeachingExample:
    """Look up one example by its stable, user-interface-safe key."""

    for example in EXAMPLES:
        if example.key == key:
            return example
    raise KeyError(f"Unknown teaching example: {key}")


__all__ = ["EXAMPLES", "SolutionKind", "TeachingExample", "get_example", "get_examples"]
