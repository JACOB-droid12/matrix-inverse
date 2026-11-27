"""One bounded spawn worker, real phase updates and process-safe cancellation."""
from dataclasses import dataclass, field
import multiprocessing as mp
import threading
import time
import uuid
from core.inverse_solver import solve_inverse_system, invert_matrix
from core.exact_solver import solve_exact
from core.job_control import JobCancelledError
from web_api.serialization import validate_wire_budget, validate_classification_budget

class ProcessCancellation:
    def __init__(self, event):
        self.event = event
    def check(self):
        if self.event.is_set():
            raise JobCancelledError("Calculation cancelled.")

def worker(problem, kind, event, pipe):
    import os
    if os.environ.get('MATRIX_WORKER_MEMORY_MB') and os.name=='posix':
        import resource
        limit=int(os.environ['MATRIX_WORKER_MEMORY_MB'])*1024*1024
        resource.setrlimit(resource.RLIMIT_AS,(limit,limit))
        resource.setrlimit(resource.RLIMIT_CPU,(120,125))
    token = ProcessCancellation(event)
    try:
        if kind == "study":
            from web_api.study_math import calculate
            pipe.send(('phase','exact learning evidence'))
            result=calculate(problem,token)
        elif kind == "workspace":
            from web_api.workspace_math import calculate
            pipe.send(('phase','candidate verification' if problem['task']=='candidate' else 'exact row reduction'))
            result=calculate(problem,token)
        elif kind == "inverse":
            result = (invert_matrix(problem["a"], cancellation=token,
                phase_callback=lambda phase: pipe.send(("phase", phase))) if problem.get("task") == "inverse" else solve_inverse_system(problem["a"], problem["b"], cancellation=token,
                phase_callback=lambda phase: pipe.send(("phase", phase))))
            validate_wire_budget(result, token)
        else:
            rows = [row + [b] for row, b in zip(problem["a"], problem["b"])]
            raw = solve_exact(rows, cancellation=token, stage_callback=lambda phase: pipe.send(("phase", phase.value)))
            validate_classification_budget(raw, token)
            result = raw
        token.check()
        pipe.send(("result", result))
    except JobCancelledError:
        pipe.send(("cancelled", None))
    except (ValueError, TypeError, ArithmeticError) as exc:
        pipe.send(("error", {"code": "resource_limit" if getattr(exc, "budget", None) else "calculation_failed", "message": str(exc)}))
    except Exception:
        pipe.send(("error", {"code": "worker_failed", "message": "The calculation could not finish. Try again with a smaller system."}))
    finally:
        pipe.close()

@dataclass
class Job:
    id: str
    problem: dict
    kind: str
    parent_job_id: str | None = None
    state: str = "running"
    phase: str = "starting"
    error: dict | None = None
    result: object = None
    created: float = field(default_factory=time.monotonic)
    process: object = None
    event: object = None
    thread: object = None
    def status(self):
        return {"id": self.id, "generation": self.problem["generation"], "state": self.state, "phase": self.phase, "error": self.error}

class Jobs:
    def __init__(self):
        self.lock = threading.RLock()
        self.jobs = {}
        self.context = mp.get_context("spawn")
        self.closed = False

    def start(self, problem, kind="inverse", parent_job_id=None):
        with self.lock:
            if self.closed:
                raise RuntimeError("Service is shutting down.")
            self._prune()
            if any(j.state in ("running", "cancelling") for j in self.jobs.values()):
                raise RuntimeError("A calculation is already running. Cancel it or wait for it to finish.")
            self._make_room()
            job = Job(uuid.uuid4().hex, problem, kind, parent_job_id=parent_job_id)
            receiver, sender = self.context.Pipe(duplex=False)
            job.event = self.context.Event()
            job.process = self.context.Process(target=worker, args=(problem, kind, job.event, sender), daemon=True)
            self.jobs[job.id] = job
            try:
                job.process.start()
            except Exception:
                del self.jobs[job.id]
                receiver.close()
                sender.close()
                raise
            sender.close()
            job.thread = threading.Thread(target=self._collect, args=(job, receiver), daemon=True)
            job.thread.start()
            return job

    def _collect(self, job, pipe):
        cancel_started = None
        try:
            while True:
                if pipe.poll(0.1):
                    message, payload = pipe.recv()
                    with self.lock:
                        if message == "phase":
                            job.phase = payload
                        elif message == "result":
                            if job.event.is_set():
                                job.state = "cancelled"
                            else:
                                job.result = payload
                                job.state = "succeeded"
                            break
                        elif message == "cancelled":
                            job.state = "cancelled"
                            break
                        elif message == "error":
                            job.error = payload
                            job.state = "failed"
                            break
                if job.event.is_set():
                    cancel_started = cancel_started or time.monotonic()
                    if time.monotonic()-cancel_started>2:
                        job.process.terminate()
                        with self.lock:job.state='cancelled'
                        break
                if not job.process.is_alive() and not pipe.poll():
                    raise EOFError
                if time.monotonic() - job.created > 120:
                    job.event.set()
                    job.process.terminate()
                    with self.lock:
                        job.error = {"code": "resource_limit", "message": "The calculation exceeded the two-minute limit. Try a smaller system."}
                        job.state = "failed"
                    break
        except (EOFError, OSError):
            with self.lock:
                if job.state in ("running", "cancelling"):
                    job.state = "cancelled" if job.event.is_set() else "failed"
                    if job.state == "failed":
                        job.error = {"code": "worker_failed", "message": "The calculation worker stopped. Please try again."}
        finally:
            pipe.close()
            job.process.join(timeout=2)
            if job.process.is_alive():
                job.process.terminate()
                job.process.join(timeout=2)

    def _make_room(self):
        # Optional investigations must not evict the main workspace's latest proof.
        protected=set()
        for kind in ('inverse','workspace'):
            ready=[j for j in self.jobs.values() if j.kind==kind and j.state=='succeeded' and j.problem.get('task')!='candidate']
            if ready:protected.add(max(ready,key=lambda j:j.created).id)
        while len(self.jobs)>=4:
            candidates=[key for key in self.jobs if key not in protected]
            del self.jobs[min(candidates,key=lambda key:self.jobs[key].created)]

    def _prune(self):
        now = time.monotonic()
        for key in list(self.jobs):
            job = self.jobs[key]
            if job.state not in ("running", "cancelling") and now - job.created > 1200:
                del self.jobs[key]

    def get(self, key):
        with self.lock:
            self._prune()
            return self.jobs.get(key)

    def cancel(self, job):
        with self.lock:
            if job.state in ("running", "cancelling"):
                job.event.set()
                job.state = "cancelling"
            return job.status()

    def close(self):
        with self.lock:
            self.closed = True
            jobs = list(self.jobs.values())
            for job in jobs:
                if job.event:
                    job.event.set()
        for job in jobs:
            if job.thread:
                job.thread.join(timeout=2)
            if job.process and job.process.is_alive():
                job.process.terminate()
                job.process.join(timeout=2)
