# Gaussian Elimination Visual Solver

A React and FastAPI workbench for learning how linear systems are solved. The
Gaussian elimination workflow records row operations, classifies unique,
inconsistent, and underdetermined systems, and shows back substitution and
solution verification in exact or approximate mode.

Enter 1–20 equations and 1–20 variables using integers, decimals, or scientific
notation. The **Matrix Inverse — Challenge #7** workflow accepts square systems
and uses bounded exact rational arithmetic. It writes the system as `AX = B`,
reduces `[A | I]`, checks both `AA⁻¹ = I` and `A⁻¹A = I`, then computes
`X = A⁻¹B` and checks the result against the original equations. A singular
matrix keeps its elimination trace for inspection.

## Local development

From the repository root, start the backend with Python 3.12.

~~~powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r web_api/requirements-dev.txt
uvicorn web_api.app:app --host 127.0.0.1 --port 8000
~~~

On macOS or Linux, activate the environment with `source .venv/bin/activate`.
In another terminal, start the Vite frontend and open http://127.0.0.1:5173.

~~~sh
cd web
npm ci
npm run dev
~~~

Run `npm run build` from `web/` to generate `web/dist`.

## Deployment

After building the frontend and linking the Vercel project so
`.vercel/project.json` exists, run `python deploy/prepare_vercel.py` from the
repository root. The script stages an allowlisted FastAPI bundle and the static
`web/dist` build in `output/vercel-deploy`. Pass `--output` to use a new or
empty directory. The packaging rules exclude local database and environment
files from the Python source trees. Container deployment configuration lives
in `deploy/Dockerfile`, `deploy/compose.yaml`, and `deploy/Caddyfile`.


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
`core/solution_verifier.py` checks results against the input.

- `core/` contains the numerical engine and recorded solution steps.
- `web_api/` contains the FastAPI app, validation, and service logic.
- `web/` contains the React and TypeScript frontend.
- `content/` contains bundled teaching content.
- `deploy/` contains container configuration and Vercel packaging.
- `tests/web_api/` contains the backend test suite.

## Tests

Run `pytest tests/web_api` from the repository root with the backend
development dependencies installed and the frontend built into `web/dist`. From `web/`, run `npm test` after `npm ci`.
