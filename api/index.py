"""Vercel-compatible WSGI adapter for the local Review Summariser UI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import demo_ui as demo

_VERCEL_RUNTIME = os.environ.get("VERCEL") == "1"
if _VERCEL_RUNTIME:
    _OUTPUT_DIR = Path("/tmp/review-summariser")
else:
    _OUTPUT_DIR = BASE_DIR / "outputs"
_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

demo.APPROVED_PATH = _OUTPUT_DIR / "approved_responses.json"
demo.EVAL_PATH = _OUTPUT_DIR / "eval_results.json"

_DEFAULT_OUTPUTS = {
    demo.APPROVED_PATH: {
        "approved_responses": [],
    },
    demo.EVAL_PATH: {
        "summary": {"passed": 0, "failed": 0, "total": 0},
        "results": [],
    },
}
for _path, _default in _DEFAULT_OUTPUTS.items():
    if not _path.exists():
        _bundled_path = BASE_DIR / "outputs" / _path.name
        if _VERCEL_RUNTIME and _bundled_path.is_file():
            shutil.copyfile(_bundled_path, _path)
        else:
            _path.write_text(json.dumps(_default, indent=2) + "\n", encoding="utf-8")


def _response(
    start_response: Any,
    status: int,
    body: bytes,
    content_type: str,
) -> list[bytes]:
    headers = [
        ("Content-Type", content_type),
        ("Content-Length", str(len(body))),
        ("X-Content-Type-Options", "nosniff"),
    ]
    start_response(f"{status} {HTTPStatus(status).phrase}", headers)
    return [body]


def _json_response(start_response: Any, status: int, payload: dict[str, Any]) -> list[bytes]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return _response(start_response, status, body, "application/json; charset=utf-8")


def _request_body(environ: dict[str, Any]) -> dict[str, Any]:
    try:
        length = int(environ.get("CONTENT_LENGTH") or "0")
    except ValueError as exc:
        raise ValueError("Invalid Content-Length.") from exc
    if length <= 0 or length > 32_768:
        raise ValueError("Request body must be between 1 and 32768 bytes.")
    payload = json.loads(environ["wsgi.input"].read(length))
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object.")
    return payload


def _filtered_reviews(query: str) -> dict[str, Any]:
    params = parse_qs(query)
    theme = params.get("theme", ["all"])[0]
    keyword = params.get("keyword", [""])[0].casefold()
    if theme != "all" and theme not in demo.THEMES:
        raise ValueError("Choose a known theme or all themes.")

    matches = []
    for group in demo._active_dataset()["groups"]:
        if theme != "all" and group["theme"] != theme:
            continue
        for review in group["reviews"]:
            if keyword and keyword not in f"{review['id']} {review['text']}".casefold():
                continue
            matches.append({
                "id": review["id"],
                "theme": group["theme"],
                "text": review["text"],
            })
    return {"count": len(matches), "reviews": matches}


def _run_evaluation() -> dict[str, Any]:
    if not _VERCEL_RUNTIME:
        result = subprocess.run(
            [sys.executable, str(BASE_DIR / "eval" / "run_eval.py")],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "Evaluation failed.")
        return demo._evaluation()

    with tempfile.TemporaryDirectory(prefix="review-summariser-eval-", dir="/tmp") as temporary:
        work = Path(temporary)
        for name in ("app.py",):
            shutil.copy2(BASE_DIR / name, work / name)
        for name in ("src", "data", "eval"):
            shutil.copytree(BASE_DIR / name, work / name)
        result = subprocess.run(
            [sys.executable, str(work / "eval" / "run_eval.py")],
            cwd=work,
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "Evaluation failed.")
        with (work / "outputs" / "eval_results.json").open(encoding="utf-8") as file:
            payload = json.load(file)
        demo.EVAL_PATH.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return demo._evaluation()


def _normalize_path(environ: dict[str, Any]) -> str:
    path_info = environ.get("PATH_INFO") or ""
    script_name = (environ.get("SCRIPT_NAME") or "").rstrip("/")
    if script_name.startswith(("/api/index", "/api")):
        if path_info == script_name or path_info.startswith(f"{script_name}/"):
            path = path_info
        else:
            path = f"{script_name}/{path_info.lstrip('/')}" if path_info else script_name
    else:
        path = path_info or script_name or "/"

    if not path.startswith("/"):
        path = f"/{path}"
    for prefix in ("/api/index.py", "/api/index"):
        if path == prefix or path.startswith(f"{prefix}/"):
            path = path[len(prefix):] or "/"
            break
    if path in {"", "/", "/index", "/api"}:
        return "/"
    if path in {"/data", "/decision", "/analyze", "/run-eval", "/filter", "/reset"}:
        path = f"/api{path}"
    return path.rstrip("/") or "/"


def _dispatch(environ: dict[str, Any], start_response: Any) -> list[bytes]:
    method = environ.get("REQUEST_METHOD", "GET").upper()
    query = environ.get("QUERY_STRING", "")
    query_params = parse_qs(query, keep_blank_values=True)
    routed_path = query_params.pop("route", [None])[0]
    path = (
        _normalize_path({"PATH_INFO": routed_path})
        if routed_path is not None
        else _normalize_path(environ)
    )
    query = urlencode(query_params, doseq=True)

    if method == "GET":
        if path in {"/", "/index.html"}:
            return _response(start_response, 200, demo.PAGE.encode("utf-8"), "text/html; charset=utf-8")
        if path == "/favicon.ico":
            return _response(start_response, 204, b"", "image/x-icon")
        if path == "/api/data":
            return _json_response(start_response, 200, demo._dashboard())
        if path == "/api/filter":
            return _json_response(start_response, 200, _filtered_reviews(query))
        return _json_response(start_response, 404, {"error": "Not found."})

    if method != "POST":
        return _json_response(start_response, 405, {"error": "Method not allowed."})

    payload = _request_body(environ)
    if path == "/api/analyze":
        texts = payload.get("reviews")
        if not isinstance(texts, list) or not 1 <= len(texts) <= 10:
            return _json_response(start_response, 400, {"error": "Provide between 1 and 10 reviews."})
        if any(
            not isinstance(text, str)
            or not text.strip()
            or len(text.strip()) > 1500
            or "\n" in text
            or "\r" in text
            for text in texts
        ):
            return _json_response(
                start_response,
                400,
                {"error": "Each review must be one non-empty line of at most 1,500 characters."},
            )
        reviews = [
            {"id": f"CUSTOM-{index:02d}", "text": text.strip()}
            for index, text in enumerate(texts, 1)
        ]
        dataset = demo._build_dataset(
            reviews,
            f"Custom review analysis · {len(reviews)} review(s)",
        )
        with demo._DATA_LOCK:
            demo._ACTIVE_DATASET = dataset
        return _json_response(start_response, 200, demo._dashboard())

    if path == "/api/reset":
        with demo._DATA_LOCK:
            demo._ACTIVE_DATASET = None
        return _json_response(start_response, 200, demo._dashboard())

    if path == "/api/decision":
        theme = payload.get("theme")
        status = payload.get("status")
        response_text = payload.get("response_text")
        if (
            not isinstance(theme, str)
            or theme not in demo.THEMES
            or not isinstance(status, str)
            or status not in {"approved", "rejected"}
        ):
            return _json_response(
                start_response,
                400,
                {"error": "Provide a known theme and status approved or rejected."},
            )
        if not isinstance(response_text, str) or len(response_text) > 1200:
            return _json_response(start_response, 400, {"error": "response_text must contain at most 1200 characters."})
        if status == "approved" and not response_text.strip():
            return _json_response(start_response, 400, {"error": "An empty response cannot be approved."})

        with demo._APPROVAL_LOCK:
            approvals = [item for item in demo._read_approvals() if item["theme"] != theme]
            if status == "approved":
                approvals.append({"theme": theme, "response": response_text.strip()})
            demo._write_approvals(approvals)
        return _json_response(start_response, 200, {
            "status": status,
            "theme": theme,
            "approved_responses": approvals,
        })

    if path == "/api/run-eval":
        return _json_response(start_response, 200, _run_evaluation())

    return _json_response(start_response, 404, {"error": "Not found."})


def application(environ: dict[str, Any], start_response: Any) -> list[bytes]:
    try:
        return _dispatch(environ, start_response)
    except ValueError as exc:
        return _json_response(start_response, 400, {"error": str(exc)})
    except subprocess.TimeoutExpired:
        return _json_response(start_response, 504, {"error": "Evaluation timed out after 90 seconds."})
    except RuntimeError as exc:
        return _json_response(start_response, 500, {"error": str(exc)})
    except OSError as exc:
        return _json_response(start_response, 500, {"error": str(exc)})
