"""Loopback-only FastAPI service and production frontend host."""
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response, FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.middleware.gzip import GZipMiddleware
from web_api.jobs import Jobs
from web_api.schemas import InputError, SolveRequest, InvertRequest, ClipboardRequest
from web_api.serialization import result_dto, operation_dto, operation_text, classification_dto, matrix, json_size, MAX_RESPONSE_BYTES
from web_api.reports import report_model, report_text, report_answer, pdf_report
from web_api.exploration import Explorations, ExplorationError, MAX_BRANCH_OPERATIONS
from web_api.lessons import lesson_list
from core.clipboard_matrix import parse_matrix_clipboard, ClipboardMatrixError
from web_api.equation_input import parse_equations, preview_grid, EquationInputError
from web_api.random_systems import generate_system, RandomSystemError
from web_api.learning_tools import graph_system, what_if, mistake_catalog, check_mistake, LearningToolError
from web_api.inverse_goals import suggest_goal, InverseGoalError


@asynccontextmanager
async def lifespan(app):
    from web_api.service_store import ServiceStore, SharedExplorations
    from web_api.public_jobs import PublicJobs
    serverless = os.environ.get('MATRIX_SERVERLESS') == '1'
    if serverless:
        from web_api.postgres_store import PostgresStore
        from web_api.function_jobs import FunctionJobs
        app.state.store = PostgresStore()
    else:
        app.state.store = ServiceStore()
    app.state.public_config = public_config
    app.state.jobs = FunctionJobs(app.state.store) if serverless else PublicJobs(app.state.store) if public_config[0] else Jobs()
    app.state.explorations = SharedExplorations(app.state.store) if public_config[0] else Explorations()
    yield
    app.state.jobs.close()

from web_api.public_service import configuration, identity, trusted_origins
public_config = configuration()
app = FastAPI(title="Matrix Inverse local API", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=6)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=[urlparse(origin).hostname for origin in trusted_origins(public_config[1])] if public_config[0] else ["127.0.0.1", "localhost", "testserver"])

app.mount("/docs-assets", StaticFiles(directory=Path(__file__).parent / "docs_assets"), name="docs-assets")

@app.get("/docs", include_in_schema=False)
def api_docs():
    return HTMLResponse("""<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Matrix Inverse API documentation</title>
<link rel="stylesheet" href="/docs-assets/swagger-ui.css">
<script defer src="/docs-assets/swagger-ui-bundle.js"></script>
<script defer src="/docs-assets/initialize.js"></script>
</head><body><div id="swagger-ui"></div></body></html>""")

@app.get("/redoc", include_in_schema=False)
def api_reference():
    return HTMLResponse("""<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Matrix Inverse API reference</title>
<script defer src="/docs-assets/redoc.standalone.js"></script>
<script defer src="/docs-assets/initialize.js"></script>
</head><body><div id="redoc"></div></body></html>""")

@app.middleware("http")
async def bounds(request, call_next):
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        origin = request.headers.get("origin")
        if origin and not public_config[0]:
            parsed = urlparse(origin)
            if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost") or parsed.netloc not in (request.headers.get("host"), "127.0.0.1:5173", "localhost:5173"):
                return JSONResponse({"error": {"code": "origin_rejected", "message": "Open the workspace from its local launcher."}}, status_code=403)
        size = 0
        chunks = []
        async for chunk in request.stream():
            size += len(chunk)
            if size > 512 * 1024:
                return JSONResponse({"error": {"code": "request_too_large", "message": "The request exceeds the local workspace limit."}}, status_code=413)
            chunks.append(chunk)
        request._body = b"".join(chunks)
    return await call_next(request)

@app.exception_handler(HTTPException)
async def http_error(request, exc):
    error = exc.detail if isinstance(exc.detail, dict) else {"code": "request_failed", "message": str(exc.detail)}
    return JSONResponse({"error": error}, status_code=exc.status_code)

@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    first = exc.errors()[0]
    location = first.get("loc", ())
    detail = {"code": "invalid_input", "message": first["msg"]}
    if len(location) > 1 and location[1] in ("a", "b", "labels"):
        detail["field"] = location[1]
        indices = [v for v in location[2:] if isinstance(v, int)]
        if indices:
            if location[1] == "labels":
                detail["column"] = indices[0]
            else:
                detail["row"] = indices[0]
                detail["column"] = indices[1] if len(indices) > 1 else 0
    return JSONResponse({"error": detail}, status_code=422)

app.middleware("http")(identity)
from web_api.sharing import router as share_router
app.include_router(share_router)

def get_job(request, key, kind=None, ready=False):
    job = request.app.state.jobs.get(key)
    if job is None or (kind is not None and job.kind != kind):
        raise HTTPException(404, {"code": "job_missing", "message": "This result has expired. Recalculate from your saved input."})
    if ready and job.state != "succeeded":
        raise HTTPException(409, job.error or {"code": "not_ready", "message": "The calculation has not completed."})
    return job

@app.get('/api/inverse/jobs/{key}/inspect')
def inspect_product(key: str, request: Request, kind: Literal['solution','equation'], index: int = Query(ge=0,le=19)):
    from fractions import Fraction
    from core.exact_numbers import check_rational_complexity
    from web_api.serialization import exact
    job=get_job(request,key,'inverse',True)
    result=job.result
    if result.inverse is None or result.solution is None or index>=result.variable_count:
        raise HTTPException(422,{'code':'inspection_unavailable','message':'Select a variable or equation from a verified invertible system.'})
    left=result.inverse[index] if kind=='solution' else result.original_matrix[index]
    right=result.right_hand_side if kind=='solution' else result.solution
    expected=result.solution[index] if kind=='solution' else result.right_hand_side[index]
    products=[check_rational_complexity(a*b) for a,b in zip(left,right)]
    total=check_rational_complexity(sum(products,Fraction(0)))
    return {'kind':kind,'index':index,'label':job.problem['labels'][index] if kind=='solution' else f'Equation {index+1}',
        'terms':[{'left':exact(a),'right':exact(b),'product':exact(p)} for a,b,p in zip(left,right,products)],
        'sum':exact(total),'expected':exact(expected),'verified':total==expected}

def exploration_call(call, *args):
    try:
        return call(*args)
    except ExplorationError as exc:
        raise HTTPException(exc.status, {"code": exc.code, "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(413, {"code":"storage_limit","message":str(exc)}) from exc

@app.get("/api/health")
def health():
    return {"status": "ok", "format": "matrix-inverse-web", "version": 1}

@app.get("/api/lessons")
def lessons():
    try:
        return lesson_list()
    except RuntimeError as exc:
        raise HTTPException(500, {"code": "lesson_catalog_unavailable", "message": str(exc)}) from exc

@app.post('/api/input/parse-equations')
def input_equations(data: dict):
    if set(data) - {'source','variables','labels','revision'}:
        raise HTTPException(422, {'code':'invalid_input','message':'Provide equation source, ordered variables and revision.'})
    try:
        return parse_equations(data.get('source'), data.get('variables'), data.get('labels'), data.get('revision',0))
    except EquationInputError as exc:
        raise HTTPException(422, exc.detail) from exc

@app.post('/api/input/preview-grid')
def input_grid(data: dict):
    if set(data) != {'problem','revision'}:
        raise HTTPException(422, {'code':'invalid_input','message':'Provide problem and revision.'})
    try:
        return preview_grid(data['problem'], data['revision'])
    except EquationInputError as exc:
        raise HTTPException(422, exc.detail) from exc

@app.post('/api/input/generate')
def input_generate(data: dict):
    try:
        return generate_system(data)
    except RandomSystemError as exc:
        raise HTTPException(422, exc.detail) from exc

@app.post('/api/learning/transformation')
def learning_transformation(data: dict):
    from web_api.transformation import transformation
    try:
        return transformation(data)
    except (ValueError, TypeError, ArithmeticError) as exc:
        raise HTTPException(422, {'code':'invalid_transformation','message':str(exc)}) from exc


@app.post('/api/learning/graph')
def learning_graph(data: dict):
    if set(data) != {'problem'}:
        raise HTTPException(422, {'code':'invalid_input','message':'Provide the original problem.'})
    try:
        return graph_system(data['problem'])
    except LearningToolError as exc:
        raise HTTPException(422, exc.detail) from exc

@app.post('/api/learning/what-if')
def learning_what_if(data: dict):
    if set(data) != {'a','b'}:
        raise HTTPException(422, {'code':'invalid_input','message':'Provide exact controls a and b.'})
    try:
        return what_if(data['a'],data['b'])
    except LearningToolError as exc:
        raise HTTPException(422, exc.detail) from exc

@app.get('/api/learning/mistakes')
def learning_mistakes():
    return {'exercises':mistake_catalog()}

@app.post('/api/learning/mistakes/check')
def learning_mistake_check(data: dict):
    if set(data)-{'id','row','column','value','hint'} or not {'id','row','column','value'}.issubset(data):
        raise HTTPException(422, {'code':'invalid_input','message':'Provide exercise, cell and repair.'})
    try:
        return check_mistake(data['id'],data['row'],data['column'],data['value'],data.get('hint',False))
    except LearningToolError as exc:
        raise HTTPException(422, exc.detail) from exc

@app.post('/api/explorations/{branch_id}/practice-preview')
def practice_preview(branch_id: str, data: dict, request: Request):
    if set(data) != {'revision','operation'}:
        raise HTTPException(422, {'code':'invalid_input','message':'Provide revision and operation.'})
    return exploration_call(request.app.state.explorations.practice_preview, branch_id, data['revision'], data['operation'])

@app.get('/api/explorations/{branch_id}/goal')
def inverse_goal(branch_id: str, request: Request, revision: int = Query(ge=0)):
    state=exploration_call(request.app.state.explorations.state,branch_id)
    if state['revision']!=revision:
        raise HTTPException(409,{'code':'stale_revision','message':'The learner matrix changed. Request its current objective again.'})
    try:
        return suggest_goal(state['matrix'])
    except InverseGoalError as exc:
        raise HTTPException(422,exc.detail) from exc

@app.post('/api/explorations/{branch_id}/practice-submit')
def practice_submit(branch_id: str, data: dict, request: Request):
    if set(data) != {'revision','token','answers'}:
        raise HTTPException(422, {'code':'invalid_input','message':'Provide revision, token and affected-row answers.'})
    return exploration_call(request.app.state.explorations.practice_submit, branch_id, data['revision'], data['token'], data['answers'])

@app.post('/api/explorations/{branch_id}/practice-hint')
def practice_hint(branch_id: str, data: dict, request: Request):
    if set(data) != {'revision','token','level'}:
        raise HTTPException(422, {'code':'invalid_input','message':'Provide revision, token and hint level.'})
    return exploration_call(request.app.state.explorations.practice_hint, branch_id, data['revision'], data['token'], data['level'])

@app.post("/api/explorations", status_code=201)
def create_exploration(data: dict, request: Request):
    if set(data) - {"jobId", "operations"} or type(data.get("jobId")) is not str:
        raise HTTPException(422, {"code": "invalid_input", "message": "Provide jobId and an optional operations array."})
    saved_operations = data.get("operations", [])
    if type(saved_operations) is not list or len(saved_operations) > MAX_BRANCH_OPERATIONS:
        raise HTTPException(422, {"code": "invalid_input", "message": f"operations must be an array of at most {MAX_BRANCH_OPERATIONS} legal row operations."})
    job = get_job(request, data["jobId"], "inverse", True)
    return exploration_call(request.app.state.explorations.create, job, saved_operations)

@app.get("/api/explorations/{branch_id}")
def exploration_state(branch_id: str, request: Request):
    return exploration_call(request.app.state.explorations.state, branch_id)

@app.post("/api/explorations/{branch_id}/preview")
def exploration_preview(branch_id: str, data: dict, request: Request):
    if set(data) != {"revision", "operation"}:
        raise HTTPException(422, {"code": "invalid_input", "message": "Provide revision and operation."})
    return exploration_call(request.app.state.explorations.preview, branch_id, data["revision"], data["operation"])

@app.post("/api/explorations/{branch_id}/apply")
def exploration_apply(branch_id: str, data: dict, request: Request):
    if set(data) != {"revision", "token"}:
        raise HTTPException(422, {"code": "invalid_input", "message": "Provide revision and preview token."})
    return exploration_call(request.app.state.explorations.apply, branch_id, data["revision"], data["token"])

@app.post("/api/explorations/{branch_id}/undo")
def exploration_undo(branch_id: str, data: dict, request: Request):
    if set(data) != {"revision"}:
        raise HTTPException(422, {"code": "invalid_input", "message": "Provide revision."})
    return exploration_call(request.app.state.explorations.undo, branch_id, data["revision"])

@app.post("/api/matrices/inverse/jobs", status_code=202)
def invert(data: InvertRequest, request: Request):
    try:
        data.validate_values()
        values={**data.model_dump(), "task": "inverse"}
        kwargs={'idempotency_key':request.headers.get('Idempotency-Key','')[:128] or None} if public_config[0] else {}
        return request.app.state.jobs.start(values,**kwargs).status()
    except InputError as exc:
        raise HTTPException(422, exc.detail) from exc
    except RuntimeError as exc:
        raise HTTPException(409, {"code": "busy", "message": str(exc)}) from exc


@app.post("/api/inverse/jobs", status_code=202)
def solve(data: SolveRequest, request: Request):
    try:
        data.validate_values()
        kwargs={'idempotency_key':request.headers.get('Idempotency-Key','')[:128] or None} if public_config[0] else {}
        return request.app.state.jobs.start(data.model_dump(),**kwargs).status()
    except InputError as exc:
        raise HTTPException(422, exc.detail) from exc
    except RuntimeError as exc:
        raise HTTPException(409, {"code": "busy", "message": str(exc)}) from exc

@app.post("/api/clipboard/parse")
def parse_clipboard(data: ClipboardRequest):
    try:
        rows = parse_matrix_clipboard(data.text, require_augmented=True, arithmetic_mode="exact")
    except ClipboardMatrixError as exc:
        detail = {"code": "invalid_clipboard", "message": str(exc)}
        if exc.row is not None: detail["row"] = exc.row
        if exc.column is not None: detail["column"] = exc.column
        raise HTTPException(422, detail) from exc
    n, columns = len(rows), len(rows[0])
    if not 2 <= columns <= 21:
        raise HTTPException(422, {"code": "invalid_clipboard_shape", "message": "Paste 1–20 coefficient columns and one right-hand-side column."})
    variables = columns - 1
    if data.labels is not None and len(data.labels) != variables:
        labels = [f"x{i+1}" for i in range(variables)]
    else:
        labels = data.labels or [f"x{i+1}" for i in range(variables)]
    seen = set()
    for i, label in enumerate(labels):
        if not label.strip() or label in seen:
            raise HTTPException(422, {"code": "invalid_labels", "field": "labels", "column": i, "message": "Variable labels must be nonblank and unique."})
        seen.add(label)
    return {"problem": {"a": [row[:variables] for row in rows], "b": [row[variables] for row in rows], "labels": labels}, "rows": n, "columns": columns}

@app.get("/api/jobs/{key}")
def status(key: str, request: Request):
    job = get_job(request, key)
    if os.environ.get('MATRIX_SERVERLESS') == '1':
        job = request.app.state.jobs.run(job)
    return job.status()

@app.post("/api/jobs/{key}/cancel")
def cancel(key: str, request: Request):
    return request.app.state.jobs.cancel(get_job(request, key))

@app.get("/api/inverse/jobs/{key}/result")
def result(key: str, request: Request, display: Literal["fraction", "decimal"] = "fraction", precision: int = Query(6, ge=1, le=15)):
    data = result_dto(get_job(request, key, "inverse", True), display, precision)
    if json_size(data) > MAX_RESPONSE_BYTES:
        raise HTTPException(413, {"code": "resource_limit", "message": "This result is too large to display. Try simpler coefficients."})
    return data

@app.get("/api/inverse/jobs/{key}/summaries")
def summaries(key: str, request: Request, start: int = Query(0, ge=0), count: int = Query(100, ge=1, le=100)):
    job = get_job(request, key, "inverse", True)
    total = len(job.result.operations)
    if start > total:
        raise HTTPException(422, {"code": "invalid_cursor", "message": "That operation position does not exist."})
    operations = []
    for index, record in enumerate(job.result.operations[start:start+count], start+1):
        caption, _ = operation_text(record)
        operations.append({"id": record.operation_id, "index": index, "kind": record.operation.kind,
            "description": caption, "pivotRow": record.pivot_row, "pivotCol": record.pivot_col})
    return {"operations": operations, "start": start, "next": start + len(operations), "total": total}

@app.get("/api/inverse/jobs/{key}/trace")
def trace(key: str, request: Request, start: int = Query(0, ge=0), count: int = Query(8, ge=1, le=32), display: Literal["fraction", "decimal"] = "fraction", precision: int = Query(6, ge=1, le=15)):
    job = get_job(request, key, "inverse", True)
    total = len(job.result.operations)
    if start > total:
        raise HTTPException(422, {"code": "invalid_cursor", "message": "That trace position does not exist."})
    records, used = [], 0
    for offset, record in enumerate(job.result.operations[start:start+count], start+1):
        data = operation_dto(record, offset, display, precision)
        size = json_size(data)
        if used + size > MAX_RESPONSE_BYTES:
            if not records:
                raise HTTPException(413, {"code": "resource_limit", "message": "This operation is too large to display. Try simpler coefficients."})
            break
        records.append(data)
        used += size
    return {"start": start, "next": start + len(records), "total": total, "operations": records}

@app.post("/api/inverse/jobs/{key}/classify", status_code=202)
def classify(key: str, request: Request):
    job = get_job(request, key, "inverse", True)
    if job.problem.get("task") == "inverse":
        raise HTTPException(409, {"code": "rhs_required", "message": "Enter B in Solve a system before classifying its solutions."})
    if job.result.status != "singular":
        raise HTTPException(409, {"code": "not_singular", "message": "This invertible system already has a verified unique solution."})
    try:
        return request.app.state.jobs.start(job.problem, "classification", parent_job_id=job.id).status()
    except RuntimeError as exc:
        raise HTTPException(409, {"code": "busy", "message": str(exc)}) from exc

@app.get("/api/classification/jobs/{key}/result")
def classified(key: str, request: Request):
    job = get_job(request, key, "classification", True)
    raw = job.result
    data = classification_dto(raw)
    data.update({"jobId": job.id, "parentJobId": job.parent_job_id, "traceCount": len(raw.steps),
        "initial": matrix(raw.original_matrix), "final": matrix(raw.echelon_matrix),
        "pivotColumns": [column for _row, column in raw.coefficient_pivots]})
    if json_size(data) > MAX_RESPONSE_BYTES:
        raise HTTPException(413, {"code": "resource_limit", "message": "This classification summary is too large. Try simpler coefficients."})
    return data

@app.get("/api/classification/jobs/{key}/trace")
def classification_trace(key: str, request: Request, start: int = Query(0, ge=0), count: int = Query(8, ge=1, le=32), display: Literal["fraction", "decimal"] = "fraction", precision: int = Query(6, ge=1, le=15)):
    job = get_job(request, key, "classification", True)
    records = job.result.steps
    total = len(records)
    if start > total:
        raise HTTPException(422, {"code": "invalid_cursor", "message": "That classification position does not exist."})
    operations, used = [], 0
    for index, record in enumerate(records[start:start+count], start+1):
        item = operation_dto(record, index, display, precision)
        item["kind"] = "scale" if item["kind"] == "divide" else item["kind"]
        size = json_size(item)
        if used + size > MAX_RESPONSE_BYTES:
            if not operations:
                raise HTTPException(413, {"code": "resource_limit", "message": "This classification step is too large to display. Try simpler coefficients."})
            break
        operations.append(item); used += size
    return {"start": start, "next": start + len(operations), "total": total, "operations": operations}

@app.get("/api/inverse/jobs/{key}/report")
def report(key: str, request: Request, format: Literal["text", "pdf", "answer"] = "text", display: Literal["fraction", "decimal"] = "fraction", precision: int = Query(6, ge=1, le=15), classificationJobId: str | None = None):
    job = get_job(request, key, "inverse", True)
    classification = None
    classification_note = None
    if classificationJobId:
        classification_job = get_job(request, classificationJobId, "classification")
        if classification_job.parent_job_id != job.id or classification_job.problem != job.problem:
            raise HTTPException(409, {"code": "classification_mismatch", "message": "This classification belongs to a different inverse result or input generation."})
        if classification_job.state == "succeeded":
            classification = classification_job.result
        elif classification_job.state in ("running", "cancelling"):
            classification_note = "Gaussian classification is still running; its derivation is omitted from this report."
        else:
            classification_note = "Gaussian classification did not complete; its derivation is omitted from this report."
    if job.problem.get("task") == "inverse":
        from web_api.inverse_export import inverse_text
        text = inverse_text(job.result, display, precision, answer_only=format == "answer")
        if len(text.encode('utf-8'))>32*1024*1024:
            raise HTTPException(413,{'code':'resource_limit','message':'This report exceeds the download limit.'})
        try:
            data = pdf_report(text) if format == "pdf" else text.encode("utf-8")
        except ValueError as exc:
            raise HTTPException(413,{'code':'pdf_row_too_wide','message':str(exc)+' Use the selectable text report instead.'}) from exc
        return Response(data, media_type="application/pdf" if format == "pdf" else "text/plain; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="matrix-inverse.' + ('pdf' if format == 'pdf' else 'txt') + '"'})
    model = report_model(job, display, precision)
    text = report_text(model, classification=classification, classification_pending=bool(classificationJobId and classification is None), classification_note=classification_note)
    if format == "answer":
        text = report_answer(model, classification=classification,
            classification_pending=bool(classificationJobId and classification is None),
            classification_note=classification_note)
    if len(text.encode("utf-8")) > 32 * 1024 * 1024:
        raise HTTPException(413, {"code": "resource_limit", "message": "This report exceeds the download limit."})
    if format == "pdf":
        try:
            data = pdf_report(text)
        except ValueError as exc:
            raise HTTPException(413, {"code": "pdf_row_too_wide", "message": f"{exc} The selectable text report remains available with format=text."}) from exc
        if len(data) > 32 * 1024 * 1024:
            raise HTTPException(413, {"code": "resource_limit", "message": "This PDF exceeds the download limit. Use the selectable text report instead."})
    else:
        data = text.encode("utf-8")
    return Response(data, media_type="application/pdf" if format == "pdf" else "text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="matrix-inverse.{"pdf" if format == "pdf" else "txt"}"'})

@app.get('/health/live')
def live():return {'status':'ok'}

@app.get('/health/ready')
def ready(request:Request):
    import time
    with request.app.state.store.connection() as db:
        db.execute('SELECT 1')
        if public_config[0] and os.environ.get('MATRIX_SERVERLESS') != '1' and not db.execute('SELECT 1 FROM workers WHERE heartbeat>? LIMIT 1',(time.time()-30,)).fetchone():
            raise HTTPException(503,{'code':'worker_unavailable','message':'No calculation worker is ready.'})
    return {'status':'ok','mode':'public' if public_config[0] else 'local'}

from web_api.workspace_routes import router as workspace_router
app.include_router(workspace_router)
from web_api.study_routes import router as study_router
app.include_router(study_router)

dist = Path(__file__).resolve().parent.parent / "web" / "dist"
if dist.exists():
    @app.get('/inverse',include_in_schema=False)
    @app.get('/solve',include_in_schema=False)
    @app.get('/reduction',include_in_schema=False)
    @app.get('/investigations',include_in_schema=False)
    @app.get('/learning',include_in_schema=False)
    @app.get('/study',include_in_schema=False)
    @app.get('/understand',include_in_schema=False)
    @app.get('/s/{share_id}',include_in_schema=False)
    def workspace_route(request:Request):
        headers={'Cache-Control':'no-cache'}
        if request.url.path.startswith('/s/'):headers['X-Robots-Tag']='noindex, nofollow'
        return FileResponse(dist/'index.html',headers=headers)
    app.mount("/", StaticFiles(directory=dist, html=True), name="workspace")
