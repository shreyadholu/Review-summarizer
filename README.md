# Review Summariser

A small, local review-triage tool. It groups synthetic public-style hotel and restaurant feedback, drafts evidence-backed responses, and exports only responses a human explicitly approves. It does not publish anything.

## Run

Requires Python 3.10+ and no third-party packages. From this folder:

```powershell
py eval\run_eval.py
py app.py
```

In the interactive CLI, inspect each theme and its supporting review IDs/quotes, then choose `a` to approve, `e` to edit and approve, or `r` to reject. Approved responses are written to `outputs\approved_responses.json`. To use deterministic mock drafts even when an API key is configured, run `py app.py --mock`.

## Local web demo

Launch the dependency-free local approval dashboard with:

```powershell
py demo_ui.py
```

Open **http://127.0.0.1:8765/**. The page reads the review dataset, evaluation results, and approval file directly. Expand **Test Custom Reviews** to analyze 1–10 public reviews in memory, then reset to the built-in set at any time. Its **Run Eval** button refreshes the evaluation; approval changes are saved locally and never published. To use another port, run `py demo_ui.py --port 8766`.

## Cloud deployment

Render and Railway can start the app with the included `Procfile` (`python demo_ui.py`). The server reads the platform-provided `PORT`, binds to `0.0.0.0`, and creates missing approval/evaluation output files on startup. The project uses only the Python standard library; `requirements.txt` is intentionally empty of packages.

Vercel can use the WSGI entrypoint at `api/index.py` and the included `vercel.json` rewrite. Vercel approval/evaluation writes use `/tmp/review-summariser`; this storage is temporary and may not persist between serverless instances or deployments.

Optional LLM drafts use an API key from the environment: `OPENAI_API_KEY`, `GEMINI_API_KEY`, or `ANTHROPIC_API_KEY`. Optionally set `REVIEW_LLM_PROVIDER` to `openai`, `gemini`, or `anthropic`, and the corresponding provider model variable (`OPENAI_MODEL`, `GEMINI_MODEL`, or `ANTHROPIC_MODEL`). Without a key, or if an LLM draft fails grounding checks, the tool uses the deterministic mock draft. Never put keys in project files.

For example, set a key only in the current PowerShell session with `$env:OPENAI_API_KEY = "<your-key>"`, then run `py app.py`.

## Evaluation

`eval\run_eval.py` runs a 25-case evaluation set covering theme assignment, grounding, injection-like review text, tone, and approval-only export. It prints a pass/fail table and writes detailed results to `outputs\eval_results.json`.

## Short report draft template

- **Problem:** What review-triage need is being addressed?
- **Approach:** How are reviews grouped, summarized, and reviewed by a person?
- **What Failed/Edge Cases:** Which ambiguous, mixed-sentiment, or instruction-like reviews need attention?
- **How It Was Measured:** Report the evaluation result and its limitations.
- **Responsible Use:** Describe synthetic data, human approval, privacy, and the fact that drafts are not published.
