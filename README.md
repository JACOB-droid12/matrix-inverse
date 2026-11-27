# Gaussian Elimination Visual Solver

**Browser companion:** Matrix Inverse now also has a React interface with animated row operations, exact Python calculation, saved web sessions and headless text/PDF exports. Double-click `Launch-Web.cmd` to open it locally. See [the web setup and usage guide](docs/web/README.md) and [verification results](docs/web/VERIFICATION.md). The desktop workflow below still uses `Launch.cmd`.

This PySide6 desktop app makes linear-system solutions inspectable. The seven
numbered Gaussian pages show elimination, classification, back substitution,
and verification. The separate **Matrix Inverse — Challenge #7** workflow
shows `AX = B`, reduces `[A | I]` with exact row operations, verifies both
identity products, then computes `X = A⁻¹B`. The Gaussian workflow offers its
existing exact and approximate modes; Matrix Inverse uses bounded exact rational
arithmetic. Neither depends on NumPy, SymPy, SciPy, or a packaged linear-system
solver.

The input supports 1–20 equations and 1–20 variables. Cells accept finite
integers, decimals, and scientific notation. One teaching example is

~~~text
2x1 + 2x2 - x3 = -8
x1 - 3x2 + x3 = 14
3x1 + x2 - 2x3 = -8
~~~

with expected solution `(x1, x2, x3) = (1, -3, 4)`.

## Launch

On Windows, double-click `Launch.cmd`. It prefers a usable project-local
`.venv`, then the development checkout's relative `..\..\work\venv` runtime,
and otherwise creates `.venv` with Python 3.10–3.14 and installs the pinned
requirements. Installation requires a working package-index connection. The
distribution is source code and requires Python; it is not a standalone
executable.

For a manual launch on Windows, macOS, or Linux, use Python 3.10–3.14. From
this directory, create and activate a virtual environment, install the pinned
dependency, and start `main.py`:

~~~text
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS/Linux
# . .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
~~~

Check an existing runtime without opening a window:

~~~text
python launch_support.py --check
~~~

The Windows launcher and support module resolve paths relative to the project,
so the folder may contain spaces and need not be the current directory.

## The seven-page Gaussian lesson

The numbered sidebar follows Home → Input System → Augmented Matrix →
Elimination Steps → System Analysis → Back Substitution → Final Solution.
The layout keeps the mathematical work prominent on all seven screens. On
Input System, **Solve Step by Step** opens the guided route, while
**Solve & View Results** calculates from the same independent input snapshot
and opens the final result directly. Lesson destinations unlock as their
prerequisite result becomes available.

1. **Home** opens a new problem or one of the six built-in examples; the
   direct-results route is available on Input System.
2. **Input System** groups dimensions, examples, matrix entry, equation
   preview, and the guided/direct solve actions. Validation remains attached to
   the affected inputs. Matrix editing, paste, and undo/redo remain available.
3. **Augmented Matrix** labels coefficient and constant columns and provides
   the editable starting matrix before calculation.
4. **Elimination Steps** places the current operation above the matrix, the
   record-based explanation beside it, compact history below, and playback
   controls at the bottom. It displays the solver's actual scaling, division,
   swap, and replacement steps.
5. **System Analysis** leads with unique, no-solution, or infinite
   classification, then shows the reason, matrix evidence, pivot variables,
   and free variables.
6. **Back Substitution** keeps the active equation and known values visible as
   it works upward. Infinite families stay symbolic where the solver supplies
   parameter expressions.
7. **Final Solution** leads with the answer or family and a check against the
   original equations. Per-equation evidence and matrices can be expanded;
   actions support review, replay, and starting another system.

Elimination and Back Substitution each have **Slow**, **Normal**, and **Fast**
motion speeds (2400/1400/700 ms) and a separate **Reading pause** setting
(brief 1.2 s, standard 3 s, generous 6 s). Speed changes affect later motion,
not the reading pause. Both pages have Play, Pause, Previous, Next, and replay;
elimination also has an end control and seekable operation history. Elimination
pauses after every recorded operation. Back Substitution reveals one equation
per Play by default; **Continuous play** explicitly enables timed advance
through later equations. These are control timings, not evidence about learning
outcomes. During an operation, staged cell updates are marked as partial;
only the completed recorded snapshots represent equivalent systems. Reduced
motion settles an active transition promptly while retaining explanations and
manual controls.

The new or unset theme preference starts in warm ivory with ink text and muted
brick accents. A saved light or dark choice is preserved on later launches.
The optional dark theme uses warm charcoal and the same brick accent. The
**Table view** preference exposes exact matrix values in a keyboard-readable
table, and **Reduced motion** is available in the sidebar; these preferences
persist between launches. The shell and teaching pages adapt to a 900 × 640
window, while dense matrix and explanation content use independent scrolling
where needed. Tab/Shift+Tab moves through controls; Enter or Space activates a
focused button; arrow keys move inside the editable matrix grid. On the two
teaching pages, Space toggles playback and Left/Right changes one step. Input
editing keeps workflow shortcuts out of text cells. The input grid supports
rectangular selection, copy/paste, whole-matrix paste, and up to 100 undo/redo
transactions. Ctrl+Z/Ctrl+Y restore committed grid edits while an active cell
editor retains its ordinary text-editing shortcuts.

The File menu can save or reopen raw editable input as `.gvs.json`, including
blank cells. New, Open, Save, and Save As use standard shortcuts and protect
unsaved changes. When a result is current, the File menu can copy the answer,
copy the full worked solution, or export a UTF-8 text or PDF report. Editing
input invalidates the previous result and disables export until solving again.
The six examples cover the original problem, row swap, no solution, infinite
solutions, an extra consistent equation, and small coefficients.

## Matrix Inverse — Challenge #7

Choose **Matrix Inverse** in the Input System method selector. The same system
entry grid accepts the input; the inverse workflow switches calculation to
exact rational arithmetic and keeps the prior Gaussian mode when you switch
back. Its three numbered outputs follow the lesson sequence:

1. **AX = B** shows the entered equations and the coefficient, variable, and
   right-hand-side matrices.
2. **Find A⁻¹** shows the `[A | I]` setup and recorded whole-row operations
   through REF and RREF, then extracts the inverse and checks both
   `AA⁻¹ = I` and `A⁻¹A = I`.
3. **Find X** shows `X = A⁻¹B`, the per-variable dot products, and a check in
   the original equations.

The inverse accepts square systems with 1–20 variables, subject to exact-number
resource bounds. Singular matrices retain their valid row-operation trace and
offer Gaussian elimination to classify the same submitted system. Playback has
shared speed and reading-pause controls and stops at REF and RREF checkpoints.
Wide traces show both labeled blocks, with the complete augmented matrix
available on demand. Dot-product working, original-equation checks, and exact
inverse proofs expand separately. Session Save/Open and recovery preserve the
method, raw input, and lesson position. Copy Answer and UTF-8 text/PDF reports
include the worked inverse solution. Wide and long-value PDF tables use labeled
column and row bands; exceptionally tall exact rows produce a clear export
error before writing, with the text report available instead. Manual seeking
pauses playback, rapid seeks retain the latest lesson position, and a waiting
Save records that latest position. Clearing/replacing a lesson resets hidden
evidence and restores keyboard seeking for the next valid system. All 61
inverse-specific cases have passing combined-run and corrected-rerun evidence.
The historical broader suite has nine confirmed
pre-existing failures; see
[`docs/verification/matrix-inverse/CURRENT.md`](docs/verification/matrix-inverse/CURRENT.md)
for verification evidence and limitations.

## Numerical limits

Text entered as an integer, decimal, or scientific-notation value retains its
submitted spelling. The app rejects text whose distinct stated decimal value
collapses during float conversion, such as `9007199254740993` or
`1.00000000000000001`. Programmatic Python float inputs are approximate.

The teaching path follows the Lesson 2 row-echelon convention. It scans columns
from left to right, keeps the first usable row, swaps when needed, divides by
the signed pivot so each selected pivot entry becomes `1`, then clears entries
below it. When all earlier stored entries in that row are zero, the selected
pivot is its leading entry. Each operation updates the full augmented row,
including its constant, and the report shows equations from the resulting
matrix before back substitution. A strict check includes the constant column,
requires leading entries of `1`, and keeps zero rows last before the app calls a
matrix row echelon form. A tiny earlier coefficient skipped by the tolerance
can remain stored, so that result is labeled as an elimination result rather
than a row echelon form.

The numerical engine uses floating-point arithmetic with a relative rank
tolerance of `1e-12`. Before a solution kind is presented, an exact rational
rank check of the submitted decimal values compares classification and pivot
information with the floating-point path. If they disagree, the app stops the
walkthrough and reports a numerical limitation instead of presenting a false
solution family or contradiction.
The exact rank check is bounded to 20 equations, 20 variables, and 256
characters per input cell. It does not make the animated arithmetic exact. A separate
`1e-10` normalized-residual threshold checks computed answers; a small
residual cannot establish rank or prove an exact solution.

Inputs and arithmetic results are checked for finiteness. Non-finite
arithmetic remains an error and does not unlock a fabricated solution.
Original problem values are preserved in reports. Computed matrix entries and
solution values are displayed to at most 10 significant digits; operation
captions may use fewer digits. Stored snapshots retain full floating-point
precision, and the display does not make the arithmetic exact. Infinite
systems are represented as a parameterized affine family whose
particular and basis vectors are checked numerically. Displayed solution
values remain floating-point approximations. An uncertain no-solution result
is described under the current tolerance, with its actual row shown; a
displayed matrix is called row echelon form only when the full augmented
matrix satisfies the structural conditions.

## Source map

Read the numerical path in this order: `core/matrix_model.py` parses the
augmented matrix; `core/step_recorder.py` copies matrices and records row
operations; `core/numerical_policy.py` defines tolerance and warning behavior;
`core/gaussian_solver.py` performs input-order pivot search, pivot
normalization, and elimination;
`core/solution_classifier.py` classifies the system;
`core/back_substitution.py` solves recorded pivots upward; and
`core/parametric_solution.py` represents free-variable families.
`core/solution_verifier.py` checks results against the input, and
`controllers/session_controller.py` owns copied results and invalidates stale
work. The UI pages and widgets render those records without re-solving them.

`DESIGN.md` records the implemented native Qt visual system, and `PRODUCT.md`
records product scope and constraints. The design handoff and execution log
are in `docs/superpowers/plans/`.

## Tests and source archive

Run the contract suite from this directory:

~~~text
python -m unittest discover -s tests -p "test_*.py"
~~~

The tests cover parsing, numerical edge cases, snapshots, worker/session
invalidation, both teaching timelines, classification, solution families,
verification, document round trips, report exports, input history, and GUI
navigation.

`python package_release.py` can write `../gaussian_visual_solver.zip`. The source
archive includes root `DESIGN.md` and `PRODUCT.md`, the required runtime modules
and styles, and the safe design-token record `.impeccable/design.json`. The
approved reference image, review captures, other Impeccable files, problem
files, generated reports, virtual environments, caches, bytecode, work
directories, and Git metadata are excluded. No archive was built for this
audit remediation.


### Interactive web input and learning tools (14 October 2026)

The local browser workspace now supports Matrix grid / Equations input with reciprocal previews, seeded random candidates, locally bundled mathematical typesetting, Explore / Practice with exact checking and hints, two-variable graphs and what-if examples, presentation/focus views, notebooks, named checkpoints and replay-verified saved branches. Session versions 1–5 are accepted; raw unfinished input and answer drafts are preserved. Open the tools through the visible disclosures below the main workspace.

See [the delivery record](docs/web/IMPLEMENTATION_DELIVERY.md) for validation and current limits, including the distinction between learner text exports and the existing generated-solution PDF.
