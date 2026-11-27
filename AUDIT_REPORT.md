**Matrix Inverse audit and release report — 10 November 2026**

The 15 approved website findings are implemented and verified. The tested build is live at [Matrix Inverse](https://matrix-inverse-five.vercel.app/inverse). Production deployment `dpl_iF2FXWodjYNtcTr1ysURe7LzES58` was staged with production configuration, tested through its protected URL, then promoted. Its source and all 86 compiled frontend assets matched the verified local files.

The application uses React, TypeScript and Vite for the browser workspace, FastAPI for its API, exact fraction arithmetic in the shared Python engine, and PostgreSQL for the Vercel job and sharing store. The audit covered the website, its API, deployment configuration, and shared math paths. The separate native PySide6 application also received a broader test run, whose failures are recorded below.

[Approved plan](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/i-need-to-build-a-beginner/outputs/gaussian_visual_solver/AUDIT_PLAN.md>) · [Project map](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/PROJECT_MAP.md>) · [Initial audit evidence](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/EVIDENCE.md>)

| ID | Result and behavior verified | Fix commits |
| --- | --- | --- |
| MI-01 | An untouched tab publishes no draft. New revisions preserve independent edits from two tabs. Damaged legacy and revision records keep their raw download/discard recovery flow, including when readable work is resumed. | `7a908f4`, `a772797`, `cdf68f2` |
| MI-02 | Each share retains its own revocation record. Concurrent creation and revocation update both tabs. More than 20 unexpired keys remain accessible. Failed persistence leaves the new key visible for manual saving. | `5068b64` |
| MI-03 | Continue keeps an explicitly requested calculator and retained input. Resume returns to the saved calculator and trace. All six cross-calculator combinations passed. | `f9dffe9` |
| MI-04 | Saved share metadata is validated before rendering. Null, objects, invalid records and unsafe URLs cannot crash the drawer. Readable legacy keys remain available. | `d2f619a` |
| MI-05 | Restoring a previously valid transformation coordinate clears an intervening input error and recalculates exact evidence. | `3158e7c` |
| MI-06 | Non-object shared problems return a structured HTTP 422 response. All 15 malformed task/problem cases passed. | `77edf87` |
| MI-07 | Public database admission runs outside the ASGI event loop. A slow rate check permits other requests to run. Admission-store failure returns a retryable HTTP 503 without private database details. | `3845196` |
| MI-08 | Container forwarding trusts the fixed Caddy peer on a dedicated private network. Actual Uvicorn middleware tests verified distinct visitors, rejection of untrusted peers, and forged preceding forwarded addresses. Live container startup remains unverified here. | `3883786` |
| MI-09 | Interactive row and math controls include their visible labels in accessible names. The final sampled entry, investigation and learning states had no axe violations. | `6bde60b` |
| MI-10 | Swagger and ReDoc render using pinned, self-hosted assets under the public CSP. ReDoc's blob worker permission is limited to its documentation route. All three browser engines and the public URL passed documentation checks. | `21fff0c`, `9bc39ba` |
| MI-11 | Vitest and its mocker dependency use patched 4.1.12. | `baa08ed` |
| MI-12 | The PDF test parser uses patched pypdf 6.21.4. PDF extraction tests passed. | `35d7a95` |
| MI-13 | The package has a working TypeScript/TSX lint command. A minimatch override addresses an advisory discovered in the lint tooling. Clean installation, lint, tests and dependency audit passed. | `c9317fe` |
| MI-14 | The development manifest includes the supported httpx2 TestClient dependency. Clean API tests passed without the previous Starlette deprecation. The hosted verifier retains its independent httpx client. | `975eba3` |
| MI-15 | Three unused private declarations and the redundant KaTeX type package were removed. Strict unused-declaration checking and frontend tests passed. | `e2a2037` |

The fresh review found the new-format damaged-draft recovery gap, then identified its interaction with resuming readable work. Both corrections received regression tests. The reviewer subsequently confirmed closure with no remaining actionable finding in the reviewed changes.

| Final verification | Observed result | Evidence |
| --- | --- | --- |
| `npm ci --no-fund` | Clean installation passed. | [Install log](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-npm-ci.log>) |
| `npm run lint` | Passed with zero errors or warnings. | [Lint log](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-lint.log>) |
| `npm exec -- tsc --project tsconfig.json --noEmit --noUnusedLocals --noUnusedParameters` | Passed. | [Type-check log](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-types.log>) |
| `npm run build` | Passed. The main app chunk was approximately 265 kB raw and 73 kB gzip. | [Build log](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-build.log>) |
| `npm test` | 151 passed across 24 files. | [Frontend tests](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-vitest.log>) |
| `npm run test:e2e -- --browser=all --reporter=line` | 99 passed in Chromium, Firefox and WebKit. | [Browser suite](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/release-e2e.log>) |
| `python -m pytest -q tests/web_api tests/test_web_equation_input.py tests/test_web_random_systems.py tests/test_web_learning_tools.py tests/test_web_inverse_goals.py tests/test_inverse_solver.py tests/test_inverse_records.py tests/test_inverse_reports.py tests/test_inverse_session.py` | 297 passed and seven subtests passed in the clean audit environment, including optional PDF verification dependencies. | [API and shared-math tests](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-pytest-web.log>) |
| API endpoint instrumentation and live local probes | 879 recorded requests. All 52 source-declared routes had successful responses. Validation, missing, conflict and authorization branches were also exercised. OpenAPI JSON and static documentation assets were checked separately. | [Endpoint summary](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-endpoint-summary.json>), [endpoint matrix](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-endpoint-coverage.csv>) |
| Responsive and activity walkthrough | 74 page/activity states and 12 recorded activity transitions across the three engines. Chromium sampled widths 320, 390, 768 and 1280, with Firefox and WebKit at 390 and 1280. No measured document overflow, sampled axe violations, unhandled page errors or unexpected HTTP failures. The activity pass included all five investigations, 21 sensitivity samples, notebook recording, and all five learning tabs. | [Walkthrough result](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-walkthrough.log>), [state evidence](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-walkthrough/verification.json>) |
| `npm audit --json` and `npm audit --omit=dev --json` | Zero reported vulnerabilities in either dependency set. | [Full npm audit](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-npm-audit.json>), [runtime npm audit](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-npm-runtime-audit.json>) |
| `python -m pip check` and pip-audit against the resolved clean environment | No broken requirements and no known vulnerabilities reported. | [Dependency consistency](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-pip-check.log>), [Python audit](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-pip-audit.json>) |
| Staged production API contract | Readiness, inverse, visitor isolation, PDF, rectangular reduction, study calculation, sharing/revocation, input validation, origin rejection and SPA entries passed before promotion. | [Staged contract](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/staged-contract.log>) |
| Public production API contract and browser flow | The same API contract passed after promotion. The inverse browser flow, both identity products, copy, playback, phone task navigation and wide-matrix containment passed with no page errors or failed API responses. | [Public contract](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/production-contract.log>), [public browser](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/production-browser/verification.json>) |
| Public production regressions | Documentation rendered under its actual CSP. Malformed sharing returned 422. Correcting a transformation input recovered. A stale tab preserved the newer value 17. Concurrent shares retained both keys in both tabs. Both disposable public shares were revoked and subsequently returned 404. | [Public regression checks](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/production-regressions.json>) |
| Public asset integrity | All 86 deployed frontend files returned the exact bytes of the tested staging bundle. | [Public asset hashes](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/production-asset-integrity.json>) |
| Vercel runtime error logs | Zero error records returned for this deployment in the queried 15-minute window. | [Runtime log summary](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/production-error-logs.jsonl>) |

The first complete browser run passed 95 of 96 checks. Its remaining failure came from test interception attempting to fetch ReDoc's blob worker through HTTP in WebKit. The harness correction retained the document CSP assertion and allowed native worker handling. The subsequent complete run passed all 99 checks, including the added recovery interaction.

The final walkthrough screenshots for the phone inverse editor and desktop notebook were also inspected visually. [Phone inverse editor](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-walkthrough/_inverse-390.png>) · [Desktop notebook](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/final-walkthrough/_study-1280.png>)

**Remaining failures and verification limits**

The combined native/browser repository suite did not produce a green monolithic result. An initial run stopped making progress at 23%, so the separate native test files were exercised in isolated processes with Qt offscreen. Of 127 files, 117 completed successfully, eight returned test failures, one process aborted, and one timed out. The completed-file summaries recorded 1,536 passes, 18 failures and two skips. This native run is separate from the green website suite above.

| Native test file | Recorded disposition |
| --- | --- |
| `tests/test_input_history.py` | Process aborted with Windows status 3221226356. |
| `tests/test_main_session_integration.py` | Timed out after 100 seconds. |
| `tests/test_inverse_hardening.py` | Native trace layout assertion failed. |
| `tests/test_practice_page.py` | Native practice presentation assertion failed. |
| `tests/test_substitution_motion.py` | Failed. |
| `tests/test_task08_primitives_matrix.py` | Native fraction-geometry assertion failed. |
| `tests/test_task08_surfaces.py` | Native display/playback assertion failed. |
| `tests/test_task08_viewport_sync.py` | Failed. |
| `tests/test_workspace_layout_qt.py` | Native layout, focus and teardown assertions failed. |
| `tests/test_workspace_pending_persistence.py` | Native layout persistence assertions failed. |

These desktop issues remain outside the approved website fixes. The native widgets, controllers and UI were not edited, and the shared core matches the audit baseline. Their detailed logs and terminal states remain available in the [native file results](<C:/Users/Emmy Lou/Documents/Codex/2026-09-20/output/matrix-inverse-full-audit/native-files/results.json>). The two report tests initially skipped for a missing optional PyMuPDF dependency were rerun after installing it in the audit environment and passed, as part of the final 297-test web/shared-math result.

Docker and its daemon were unavailable. The trusted proxy configuration was validated with Uvicorn's real middleware. The Compose YAML was parsed and its private addresses, trust flag, and unexposed API port were checked, but the Docker/Caddy topology has not been started here. Direct production database inspection and migration rehearsal were outside this audit setup. Hosted PostgreSQL behavior was verified through the deployed application contract. The browser runs used automated engines and emulated viewport sizes, covering keyboard, focus, error, recovery, sharing and export flows. Physical touch devices, assistive technology, native clipboard permission dialogs, and every possible input combination remain outside that verification.

The source arrived without Git metadata or an attached checkout. A local repository was initialized on `audit/verified-fixes` with a scoped baseline `28643db`, followed by separate approved fix commits and review corrections. The deployed application source corresponds to `9bc39ba7b1ef1fabf3098f5237e79e82435719d8`. The report is a later documentation commit. No remote repository was configured.

The release packaging allowed only the application core, content, API, compiled web assets, requirements and hosting metadata. It excluded environment files and local databases. Disposable public shares created during verification were revoked. Existing user drafts, notes and shares were excluded from the test data.
