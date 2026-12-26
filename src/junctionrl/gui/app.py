"""Local JunctionRL server. Runs stay read-only. Drafts have a separate store."""
import argparse
from threading import RLock
from .execution import validated, prepare, starter
import json
import re
from secrets import token_urlsafe
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from hashlib import sha256
from .adapter import load_run, capabilities, validate_config, load_catalog_entry, load_series, load_episode, expand_runs
from contextlib import nullcontext
from .draft_store import MAX_BYTES, Conflict, pinned, read_entries, save_entry, study_index

BASE = Path(__file__).resolve().parent
ASSETS = {"mark.svg": "image/svg+xml", "index.html": "text/html", "app.js": "text/javascript", "style.css": "text/css",
          "inspector.js": "text/javascript", "inspector.css": "text/css"}


ASSETS.update({name + ".js": "text/javascript" for name in ("designer", "study", "visual", "planner")})
ASSETS.update({"visual.css": "text/css", "designer.css": "text/css"})


ASSETS["workbench.html"] = "text/html"
for module in ("workbench", "compare", "curves", "portable", "jobs", "deploy", "batch", "research", "review", "settings"):
    ASSETS[module + ".js"] = "text/javascript"
    ASSETS[module + ".css"] = "text/css"


class WorkbenchServer(ThreadingHTTPServer):
    # A single view loads over 30 assets. Two tabs refreshing together can
    # exhaust the five pending connections in older Python defaults.
    request_queue_size = 128


def source_id(run):
    identity = [run["config"], run["started_at"], run["learner"]["checkpoint"]]
    if run.get("learnerCount", 1) > 1:
        identity.append(run["learner"]["seed"])
    return sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def configure_runs(server, roots):
    pairs = expand_runs([Path(p).resolve() for p in roots])
    server.runs = [p for p, _ in pairs] or [None]
    server.seeds = [seed for _, seed in pairs] or [None]


def initialize(server, roots, workspace, *, batch_preview=False, batch_live=False):
    if batch_preview and batch_live:
        raise ValueError("Choose either Batch preview or live mode.")
    server.library = workspace / "drafts"
    server.notebook = workspace / "notebook"
    server.jobs_root = workspace / "jobs"
    server.batch_root = workspace / "batch"
    server.settings_session = token_urlsafe(32)
    server.batch_enabled = batch_preview or batch_live
    server.batch_live = batch_live
    server.batch_session = token_urlsafe(32) if batch_live else None
    server.batch_run = None
    server.guard = RLock()
    server.pending = {}
    configure_runs(server, roots)
    from .runner import resume_queue

    try:
        resume_queue(server.jobs_root)
    except (OSError, ValueError) as error:
        import sys

        print(f"Local queue could not restart. {error}", file=sys.stderr)


def results(server, job_id):
    from . import runner
    job = runner.status(server.jobs_root, job_id)
    folders = []
    if job["id"] != job_id:
        raise ValueError("Job identity mismatch.")
    expected = [f"variant-{i+1}" for i in range(job["total"])]
    if job["results"] != expected[:len(job["results"])] or (
            job["state"] == "completed" and job["results"] != expected):
        raise ValueError("Incomplete or inconsistent variant list. Verify the job folder.")
    for name in job["results"]:
        if not re.fullmatch(r"variant-[1-6]", name):
            raise ValueError("Unknown result location")
        target = server.jobs_root / job["id"] / name
        if target.resolve().parent != (server.jobs_root / job["id"]).resolve():
            raise ValueError("Invalid result location")
        if not (target / "manifest.json").is_file():
            raise ValueError(f"Missing {name}/manifest.json. Restore the complete result before opening this job.")
        from .adapter import _run_manifest
        try:
            _run_manifest(target)
        except (KeyError, OSError, ValueError, TypeError) as error:
            raise ValueError(f"Unreadable {name}/manifest.json. Check the saved result.") from error
        folders.append(target)
    if not folders:
        raise ValueError("No committed results yet.")
    return _add_results(server, folders, job["total"])


def _add_results(server, folders, total):
    with server.guard:
        pairs = list(zip(server.runs, server.seeds))
        requested = expand_runs(folders)
        for pair in requested:
            if pair not in pairs:
                pairs.append(pair)
        if len(pairs)>256:
            raise ValueError("Open a smaller collection or restart the GUI with the result folder.")
        server.seeds = [seed for _, seed in pairs]
        server.runs = [p for p, _ in pairs]
        return {"indices": [pairs.index(pair) for pair in requested], "available": len(folders), "total": total}


def _batch_action(server, action, data):
    from .batch import dispatch, verified_archive

    if not isinstance(data, dict):
        raise ValueError("Expected a Batch request object.")
    if action == "quote":
        from ..deployment import budget

        if set(data) != {"jobId", "attemptId", "review_sha256", "currency", "amount", "assumptions"}:
            raise ValueError("Check the estimate and its reviewed attempt.")
        key = {"jobId": data["jobId"]}
        current = dispatch(server, "current", key)
        if (current["state"] != "PREPARED" or current["review"]["attempt"] != data["attemptId"]
                or current["review_sha256"] != data["review_sha256"]):
            raise Conflict("The attempt changed. Reopen its review.")
        budget.quote(server.batch_root.parent, review_sha256=current["review_sha256"],
                     currency=data["currency"], amount=data["amount"], assumptions=data["assumptions"])
        return dispatch(server, "current", key)
    if action != "open":
        return dispatch(server, action, data)
    if set(data) != {"jobId", "attemptId"}:
        raise ValueError("Select the verified job and attempt.")
    archive, receipt = verified_archive(server, data["jobId"], data["attemptId"])
    review = receipt["review"]
    from .evidence import import_evidence

    root = server.batch_root.resolve()
    archive = archive.absolute()
    destination = root / "evidence" / review["job_id"] / review["attempt"]
    if (archive.resolve() != archive or destination.resolve() != destination
            or not archive.is_relative_to(root) or not destination.is_relative_to(root)):
        raise ValueError("Unexpected Batch result location.")
    folder = import_evidence(archive, receipt, destination)
    return _add_results(server, [folder], 1)


def _settings(server, path, data, session):
    from ..deployment import budget

    workspace = server.batch_root.parent
    if path == "/budget/read" and data == {}:
        return dict(budget.read(workspace), session=server.settings_session)
    if path != "/budget/save" or not isinstance(data, dict) or set(data) != {
            "enabled", "limit", "currency", "revision"}:
        raise ValueError("Check the workspace spending settings.")
    if session != [server.settings_session]:
        raise Conflict("Workspace session changed. Reopen Settings.")
    with server.guard:
        previous = budget.read(workspace)
        if data["revision"] != previous["revision"]:
            raise Conflict("Settings changed elsewhere. Reload before editing.")
        saved = budget.configure(workspace, enabled=data["enabled"], currency=data["currency"],
                                 limit=data["limit"], expected_revision=data["revision"])
    return dict(saved, session=server.settings_session)


def _research(server, action, data):
    from . import investigation, notebook

    if not isinstance(data, dict):
        raise ValueError("Expected an object.")
    roots = list(dict.fromkeys(p for p in server.runs if p is not None))
    if action == "list" and not data:
        return dict(notes=notebook.heads(server.notebook),
                    drafts=read_entries(server.library, None)["items"],
                    investigations=investigation.summaries(server))
    if action == "cite" and set(data) == {"index", "episode", "step", "interval"}:
        index = data["index"]
        if type(index) is not int or not 0 <= index < len(server.runs) or server.runs[index] is None:
            raise ValueError("Select an opened recording.")
        seed = server.seeds[index]
        if seed is None:
            seed = load_run(server.runs[index])["learner"]["seed"]
        return {"citation": notebook.cite_decision(
            server.runs[index], seed=seed, episode=data["episode"],
            step=data["step"], interval=data["interval"])}
    if action == "save" and set(data) <= {"entry", "noteId", "predecessor"}:
        return {"entry": notebook.append(server.notebook, data["entry"], roots=roots,
                                       note_id=data.get("noteId"), predecessor=data.get("predecessor"))}
    if action == "read" and set(data) == {"noteId"}:
        note = notebook.read_note(server.notebook, data["noteId"], roots=roots)
        locations = {}
        for entry in note["entries"]:
            for citation in entry["citations"]:
                key = citation["citationId"]
                if key in locations or note["checks"][key] != "verified":
                    continue
                root = notebook.resolve(citation, roots)
                for i, path in enumerate(server.runs):
                    if path == root and server.seeds[i] in (None, citation["learnerSeed"]):
                        locations[key] = i
                        break
        return dict(note, locations=locations)
    if action in {"preview", "propose", "run", "detail", "decide", "commentary"}:
        return investigation.dispatch(server, action, data)
    raise ValueError("Unknown research action or invalid fields.")


class Handler(BaseHTTPRequestHandler):
    def reply(self, data, status=200):
        payload = json.dumps(data, allow_nan=False).encode()
        # Edits supersede in-flight previews. An abandoned response cannot
        # receive a second error reply, even if a write failed on Windows.
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            self.close_connection = True

    def do_POST(self):
        host = f"127.0.0.1:{self.server.server_port}"
        if (self.headers.get("Host") != host or self.headers.get("Origin") != "http://" + host
                or self.headers.get_content_type() != "application/json"):
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= MAX_BYTES:
                return self.reply({"error": "Request exceeds the local editor limit."}, 413)
            data = json.loads(self.rfile.read(size))
            if self.path in ("/budget/read", "/budget/save"):
                session = self.headers.get_all("X-JunctionRL-Settings-Session", [])
                return self.reply(_settings(self.server, self.path, data, session))
            if self.path == "/study/preview":
                from .. import study

                return self.reply(study.preview(self.server.jobs_root.parent, data))
            if self.path == "/study/artifacts":
                from .. import study

                if not isinstance(data, dict) or set(data) != {"jobId", "variant"}:
                    raise ValueError("Select a local study variant.")
                return self.reply(study.comparison_artifacts(self.server.jobs_root.parent,
                                                             data["jobId"], data["variant"]))
            if self.path == "/study/inspect":
                from .. import study

                if not isinstance(data, dict) or set(data) != {"jobId"}:
                    raise ValueError("Select a local study job.")
                return self.reply(study.inspect_comparison(self.server.jobs_root.parent, data["jobId"]))
            if self.path.startswith("/research/"):
                return self.reply(_research(self.server, self.path[len("/research/"):], data))
            if self.path.startswith("/batch/"):
                if not self.server.batch_enabled:
                    return self.reply({"error": "Batch is disabled."}, 404)
                # A tab may outlive a restart on the same port. Check the
                # original startup session before dispatching any live action.
                expected = [self.server.batch_session] if self.server.batch_live else []
                if (self.headers.get_all("X-JunctionRL-Batch-Session", []) != expected
                        or (self.server.batch_live and self.server.batch_run is not None)):
                    return self.reply({"error": "Batch session changed. Reload the Workbench."}, 409)
                result = _batch_action(self.server, self.path[7:], data)
                return self.reply({**result, "live": self.server.batch_live})
            if self.path in ("/prepare", "/submit", "/deploy"):
                configs, texts, digest = validated(data["definition"])
                if self.path == "/prepare":
                    draft = data.get("draft")
                    if draft is not None:
                        if not isinstance(draft, dict) or set(draft) != {"id", "token"}:
                            raise ValueError("Check the saved draft before reviewing it again.")
                        with pinned(self.server.library, draft["id"], draft["token"]):
                            pass
                    return self.reply(prepare(self.server, configs, texts, digest,
                                              workers=data.get("workers", 1), draft=draft))
                if self.path == "/deploy":
                    from .deploy import export_plan
                    return self.reply(export_plan(data, configs, texts))
                from . import runner
                from junctionrl.experiments.worker_limits import check_worker_limit

                key = data["jobId"]
                workers = data.get("workers", 1)
                check_worker_limit(workers)
                with self.server.guard:
                    approval = self.server.pending.get(key)
                    if not approval or approval["digest"] != digest or approval["workers"] != workers:
                        raise ValueError("Confirmation expired or settings changed. Review the study again.")
                    if approval["submitted"]:
                        return self.reply(dict(error="An identical review was already confirmed. "
                                               "Open its job before deciding whether to repeat the study.",
                                               jobId=approval["submitted"]), 409)
                    draft = approval["draft"]
                    # Exclude concurrent saves through dispatch. Keep draft identity
                    # out of the scientific definition and the resolved YAML.
                    lock = pinned(self.server.library, draft["id"], draft["token"]) if draft else nullcontext()
                    with lock:
                        receipt = runner.submit(self.server.jobs_root, key, configs, texts, digest, workers=workers)
                    # Invalidate simultaneous reviews, retaining the first receipt.
                    # A deliberate repeat requires a fresh preparation.
                    for other in self.server.pending.values():
                        if (other["submitted"] is None and other["digest"] == digest
                                and other["draft"] == draft):
                            other["submitted"] = key
                return self.reply(receipt)
            if self.path in ("/cancel", "/recover", "/results"):
                from . import runner
                if self.path == "/results":
                    return self.reply(results(self.server, data["jobId"]))
                if self.path == "/recover" and "studyId" in runner.status(self.server.jobs_root, data["jobId"]):
                    raise ValueError("Recover this external study using study recover and the approved study ID.")
                op = runner.cancel if self.path == "/cancel" else runner.recover
                return self.reply(op(self.server.jobs_root, data["jobId"], data["attemptId"]))
            if self.path == "/validate":
                configs = data["configs"]
                if not isinstance(configs, list) or not 1 <= len(configs) <= 6:
                    raise ValueError("Choose one to six variants.")
                for config in configs:
                    for split in ("training", "validation", "evaluation"):
                        if not isinstance(config[split]["traffic_seeds"], list):
                            raise ValueError("Explicit traffic seed lists are required.")
                return self.reply([validate_config(c) for c in configs])
            if self.path == "/drafts":
                return self.reply(save_entry(self.server.library, data))
            self.send_error(404)
        except Conflict as exc:
            self.reply({"error": str(exc)}, 409)
        except ValueError as exc:
            self.reply({"error": str(exc)[:400]}, 400)
        except (KeyError, TypeError, RecursionError, ArithmeticError, AttributeError, IndexError):
            self.reply({"error": "Check the draft format and settings."}, 400)
        except OSError:
            self.reply({"error": "Local operation failed. Check permissions and available space."}, 500)

    def do_GET(self):
        host = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != host:
            return self.send_error(403)
        path = urlsplit(self.path).path
        runs = self.server.runs
        seeds = getattr(self.server, "seeds", [None] * len(runs))
        mime = "application/json"
        policy = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        try:
            if path == "/" or path[1:] in ASSETS:
                name = "workbench.html" if path in ("/", "/index.html") else path[1:]
                mime = ASSETS[name]
                payload = (BASE / name).read_bytes()
            elif path == "/jobs":
                from .runner import jobs
                return self.reply(jobs(self.server.jobs_root))
            elif path == "/batch-capabilities":
                mode = dict(enabled=self.server.batch_enabled, live=self.server.batch_live,
                            simulated=not self.server.batch_live and callable(self.server.batch_run))
                if self.server.batch_live:
                    mode["session"] = self.server.batch_session
                return self.reply(mode)
            elif match := re.fullmatch(r"/(jobs|logs)/([a-zA-Z0-9_-]{1,64})",path):
                from . import runner
                op = runner.status if match[1] == "jobs" else runner.logs
                try:
                    return self.reply(op(self.server.jobs_root, match[2]))
                except (ValueError, OSError):
                    return self.reply({"error":"Job unavailable"},404)
            elif path == "/starter":
                item = starter()
                item.update(name="Starter study", source=source_id(item))
                return self.reply(item)
            elif path == "/studies":
                return self.reply(study_index(self.server.library))
            elif path == "/presets":
                from ..experiments.presets import resolved_presets

                return self.reply(resolved_presets())
            elif path == "/guide":
                guide = BASE / "guide.html"
                if not guide.is_file():
                    return self.send_error(404, "Guide unavailable")
                payload = guide.read_bytes()
                policy = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
                          "frame-ancestors 'none'; base-uri 'none'")
                mime = "text/html"
            elif path == "/capabilities":
                return self.reply(capabilities())
            elif match := re.fullmatch(r"/drafts/([a-f0-9]{64})", path):
                return self.reply(read_entries(self.server.library, match[1]))
            elif match := re.fullmatch(r"/(catalog|series|episode)/(\d{1,5})(?:/(\d{1,12}))?", path):
                op, index, episode = match.groups()
                root, seed = runs[int(index)], seeds[int(index)]
                if root is None:
                    item = starter()
                    item.update(index=int(index), name="Starter study", source=source_id(item))
                    return self.reply(item)
                if op == "episode":
                    item = load_episode(root, int(episode or 0), seed)
                elif op == "catalog":
                    item = load_catalog_entry(root, seed)
                else:
                    item = load_series(root, seed)
                item.update(index=int(index), name=root.name, source=source_id(item))
                return self.reply(item)
            elif path == "/runs":
                payload = json.dumps(["Starter study" if p is None else p.name if seed is None else f"{p.name} · Seed {seed}"
                                      for p, seed in zip(runs, seeds)]).encode()
            elif match := re.fullmatch(r"/(data|report)/(\d{1,5})", path):
                op, index = match.groups()
                root, seed = runs[int(index)], seeds[int(index)]
                if op == "data":
                    run = starter() if root is None else load_run(root, seed)
                    run["source"] = source_id(run)
                    return self.reply(run)
                else:
                    if root is None:
                        return self.send_error(404)
                    report = root / "report.html"
                    if not load_catalog_entry(root, seed)["report"] or not report.is_file() or report.resolve().parent != root:
                        return self.send_error(404)
                    payload = report.read_bytes()
                    mime = "text/html"
                    policy = ("sandbox allow-scripts allow-downloads; default-src 'none'; "
                              "style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                              "img-src data: blob:; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
            else:
                return self.send_error(404)
        except IndexError:
            return self.send_error(404)
        except Exception as exc:
            print(type(exc).__name__, str(exc)[:200], flush=True)
            return self.send_error(422, "Cannot inspect this run. Check its manifest and recorded files.")
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Security-Policy", policy)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("runs", nargs="*", type=Path, default=[])
    parser.add_argument("--choose", action="store_true")
    parser.add_argument("--collection", action="store_true", help="Choose a directory of saved runs")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-browser", action="store_true")
    batch = parser.add_mutually_exclusive_group()
    batch.add_argument("--batch-preview", action="store_true",
                       help="Review Google Batch plans offline. Provider commands remain disabled.")
    batch.add_argument("--batch-live", action="store_true",
                       help="Enable Google Batch commands for this session. Actions can incur charges.")
    parser.add_argument("--workspace", type=Path, default=Path.home() / "JunctionRL", help="Local jobs and drafts")
    args = parser.parse_args(argv)
    if args.choose or args.collection:
        import tkinter as tk
        from tkinter.filedialog import askdirectory
        window = tk.Tk()
        window.withdraw()
        directory = askdirectory(title="Open a folder of JunctionRL runs" if args.collection else "Open a JunctionRL run containing manifest.json", mustexist=True)
        window.destroy()
        if not directory:
            raise SystemExit
        if args.collection:
            args.runs = sorted(p.parent for p in Path(directory).glob("*/manifest.json")
                               if not p.parent.is_symlink())
            if not args.runs:
                parser.error("No immediate child folders with manifest.json. Use Open run for one run.")
        else:
            args.runs = [Path(directory)]
    with WorkbenchServer(("127.0.0.1", args.port), Handler) as server:
        try:
            initialize(server, args.runs, args.workspace.expanduser().resolve(),
                       batch_preview=args.batch_preview, batch_live=args.batch_live)
        except ValueError as exc:
            parser.error(str(exc))
        url = f"http://127.0.0.1:{server.server_port}/"
        print(url, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
