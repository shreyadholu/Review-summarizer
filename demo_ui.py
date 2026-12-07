"""Local, dependency-free approval dashboard for the Review Summariser."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from src.summarizer import THEMES, classify_review, load_reviews, summarize

ROOT = Path(__file__).resolve().parent
APPROVED_PATH = ROOT / "outputs" / "approved_responses.json"
EVAL_PATH = ROOT / "outputs" / "eval_results.json"
_BASELINE_DATASET: dict[str, Any] | None = None
_ACTIVE_DATASET: dict[str, Any] | None = None
_DATA_LOCK = threading.Lock()
_APPROVAL_LOCK = threading.Lock()

PAGE = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#f3f4ec">
  <title>Review Summariser — Grounded Themes &amp; Human Approval</title>
  <style>
    :root {
      color-scheme: light;
      --bg: #f3f4ec;
      --panel: #fffef9;
      --panel-2: #f0f2e8;
      --line: #d7ddd2;
      --text: #1c2922;
      --muted: #5e6b61;
      --quiet: #69766c;
      --emerald: #147657;
      --emerald-soft: #e4f3e9;
      --red: #a44c3f;
      --red-soft: #fae9e3;
      --amber: #8c611c;
      font: 14px/1.5 "Segoe UI", Inter, system-ui, -apple-system, sans-serif;
    }
    * { box-sizing: border-box; }
    body { margin: 0; background: var(--bg); color: var(--text); }
    button, input, select, textarea { font: inherit; }
    button { cursor: pointer; }
    .shell { max-width: 1440px; margin: 0 auto; padding: 0 28px 40px; }
    .topbar { min-height: 76px; display: flex; align-items: center; justify-content: space-between; gap: 20px; border-bottom: 1px solid var(--line); }
    .project-title { margin: 0; font-size: 17px; line-height: 1.3; letter-spacing: -.02em; font-weight: 720; }
    .mode { display: inline-flex; align-items: center; gap: 8px; padding: 6px 10px; border: 1px solid var(--line); border-radius: 999px; color: var(--muted); font-size: 12px; white-space: nowrap; }
    .mode-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--amber); }
    .mode.live .mode-dot { background: var(--emerald); }
    .intro { padding: 15px 0 3px; color: var(--muted); font-size: 13px; }
    .workflow { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin: 12px 0 20px; }
    .step { display: flex; align-items: start; gap: 10px; min-height: 72px; padding: 12px; border: 1px solid var(--line); background: var(--panel); border-radius: 9px; }
    .step-number { display: grid; place-items: center; flex: 0 0 25px; height: 25px; border-radius: 50%; background: var(--emerald-soft); color: var(--emerald); font-size: 11px; font-weight: 750; }
    .step strong { display: block; font-size: 12px; line-height: 1.35; }
    .step p { margin: 4px 0 0; color: var(--muted); font-size: 10px; line-height: 1.4; }
    .counters { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin: 18px 0 22px; }
    .counter { min-height: 78px; padding: 14px 16px; border: 1px solid var(--line); background: var(--panel); border-radius: 10px; }
    .counter-label { color: var(--muted); font-size: 11px; }
    .counter-value { display: block; margin-top: 5px; font-size: 22px; line-height: 1.1; font-weight: 720; font-variant-numeric: tabular-nums; }
    .counter-value.good { color: var(--emerald); }
    .custom-drawer { margin: 0 0 16px; border: 1px solid #b6d6c3; border-radius: 10px; background: var(--panel); overflow: hidden; }
    .custom-drawer > summary { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 12px 15px; color: var(--text); font-size: 13px; font-weight: 700; cursor: pointer; list-style-position: inside; }
    .drawer-hint { color: var(--muted); font-size: 11px; font-weight: 400; }
    .custom-content { border-top: 1px solid var(--line); padding: 14px; }
    .custom-content p { margin: 0 0 8px; color: var(--muted); font-size: 11px; }
    .custom-content textarea { min-height: 100px; }
    .custom-actions { display: flex; align-items: center; gap: 8px; margin-top: 9px; }
    .analyze { background: var(--emerald); color: #fffef9; border-color: var(--emerald); }
    .reset { background: var(--panel-2); color: var(--text); }
    .custom-feedback { margin-left: auto; color: var(--muted); font-size: 11px; text-align: right; }
    .workspace { display: grid; grid-template-columns: minmax(0, 1.65fr) minmax(320px, .9fr); gap: 18px; align-items: start; }
    .section-heading { display: flex; align-items: end; justify-content: space-between; gap: 12px; margin: 0 0 12px; }
    .section-heading h2 { margin: 0; font-size: 17px; letter-spacing: -.02em; }
    .section-heading p { margin: 3px 0 0; color: var(--muted); font-size: 12px; }
    .theme-list { display: grid; gap: 12px; }
    .theme-card, .panel { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; }
    .theme-card { padding: 16px; }
    .card-head { display: flex; justify-content: space-between; align-items: start; gap: 14px; }
    .theme-title { margin: 0; font-size: 15px; font-weight: 700; }
    .theme-meta { color: var(--muted); font-size: 12px; margin-top: 3px; }
    .sentiment-counts { display: flex; flex-wrap: wrap; justify-content: end; gap: 7px; color: var(--muted); font-size: 11px; }
    .sentiment-counts span { padding: 3px 7px; border-radius: 5px; background: var(--panel-2); white-space: nowrap; }
    .sentiment-counts .positive { color: #175c43; background: #e2f1e7; }
    .sentiment-counts .neutral { color: #795717; background: #f8efd9; }
    .sentiment-counts .negative { color: #8d3f35; background: #f8e6e1; }
    .draft-label { display: block; color: var(--muted); font-size: 11px; margin: 14px 0 5px; }
    textarea { display: block; width: 100%; min-height: 76px; resize: vertical; padding: 10px 11px; border: 1px solid var(--line); border-radius: 7px; outline: none; background: #fbfcf6; color: var(--text); line-height: 1.45; }
    textarea:focus, input:focus, select:focus { border-color: #38866d; outline: 2px solid #14765722; }
    .actions { display: grid; grid-template-columns: max-content max-content 1fr; grid-template-rows: 34px 18px; column-gap: 8px; row-gap: 2px; margin-top: 9px; }
    .button { border: 1px solid var(--line); border-radius: 7px; padding: 7px 11px; font-weight: 650; font-size: 12px; transition: background-color .12s ease, border-color .12s ease; }
    .button:disabled { opacity: .65; cursor: wait; }
    .approve { background: var(--emerald); color: #fffef9; border-color: var(--emerald); }
    .approve:hover:not(:disabled) { background: #0f6549; border-color: #0f6549; }
    .reject { background: transparent; color: #9b493c; }
    .reject:hover:not(:disabled) { background: var(--red-soft); border-color: #d8aaa0; }
    .inline-status { grid-column: 1 / -1; min-height: 18px; color: var(--muted); font-size: 11px; text-align: left; }
    .inline-status.approved { color: #146447; }
    .inline-status.rejected { color: #9c4137; }
    .card-badge { min-width: 118px; text-align: center; border: 1px solid var(--line); border-radius: 999px; padding: 4px 8px; color: var(--muted); font-size: 10px; white-space: nowrap; }
    .card-badge.approved { color: #146447; border-color: #a9d2b7; background: var(--emerald-soft); }
    .card-badge.rejected { color: #9c4137; border-color: #e3bdb3; background: var(--red-soft); }
    details { margin-top: 12px; border-top: 1px solid var(--line); padding-top: 10px; }
    summary { color: #526056; font-size: 11px; cursor: pointer; }
    .source-list { display: grid; gap: 7px; max-height: 245px; overflow: auto; margin: 9px 0 0; padding: 0 2px 0 0; list-style: none; }
    .source-list li { padding: 8px 9px; border-left: 2px solid #6c9a7f; background: #f6f8f1; border-radius: 0 5px 5px 0; color: #3d4b42; font-size: 11px; }
    .source-id { display: block; margin-bottom: 2px; color: #267657; font-size: 10px; font-variant-numeric: tabular-nums; }
    .source-sentiment { float: right; margin-left: 8px; font-size: 9px; text-transform: capitalize; }
    .source-sentiment.positive { color: #176044; }
    .source-sentiment.neutral { color: #7b5b1d; }
    .source-sentiment.negative { color: #963f36; }
    .why-grouped { margin: 9px 0 0; color: var(--muted); font-size: 10px; }
    .side-column { display: grid; gap: 14px; position: sticky; top: 14px; }
    .panel { padding: 15px; }
    .panel h2 { margin: 0; font-size: 15px; }
    .panel-subtitle { margin: 3px 0 12px; color: var(--muted); font-size: 11px; }
    .filter-row { display: grid; gap: 8px; }
    input, select { width: 100%; min-width: 0; color: var(--text); background: #fbfcf6; border: 1px solid var(--line); border-radius: 7px; padding: 8px 9px; }
    .review-results { max-height: 310px; overflow: auto; margin-top: 11px; border-top: 1px solid var(--line); }
    .review-row { padding: 9px 2px; border-bottom: 1px solid #e6e9df; }
    .review-row:last-child { border-bottom: 0; }
    .review-meta { display: flex; gap: 7px; color: var(--quiet); font-size: 10px; margin-bottom: 3px; }
    .review-meta strong { color: #267657; font-weight: 650; }
    .review-row p { margin: 0; color: #3d4b42; font-size: 11px; }
    .result-count { margin: 8px 0 0; color: var(--muted); font-size: 10px; }
    .eval-proof { display: grid; grid-template-columns: 1fr auto; align-items: center; gap: 9px; padding: 10px 0; }
    .eval-proof strong { display: block; font-size: 14px; }
    .eval-proof small { display: block; color: var(--muted); font-size: 10px; }
    .eval-value { color: var(--emerald); font-size: 19px; font-weight: 730; font-variant-numeric: tabular-nums; }
    .run-eval { width: 100%; background: #f0f2e8; color: var(--text); }
    .run-eval:hover:not(:disabled) { border-color: #adb9aa; background: #e8ecdf; }
    .eval-notes { margin-top: 9px; color: var(--muted); font-size: 10px; }
    .eval-examples { display: grid; gap: 7px; margin: 10px 0 0; padding: 0; list-style: none; }
    .eval-examples li { padding: 8px 9px; border: 1px solid var(--line); border-radius: 6px; background: #f7f8f2; color: #435248; font-size: 10px; }
    .eval-examples strong { color: #176044; }
    .approved-list { display: grid; gap: 8px; margin-top: 10px; }
    .approved-row { padding: 9px; border: 1px solid #b7d9c2; border-radius: 7px; background: #edf7ef; }
    .approved-row strong { display: block; color: #146447; font-size: 11px; }
    .approved-row span { display: block; margin-top: 3px; color: #3d5849; font-size: 10px; overflow-wrap: anywhere; }
    .empty { color: var(--muted); font-size: 11px; padding: 12px 0; }
    .error { display: none; margin: 12px 0; padding: 10px 12px; color: #8c3832; background: var(--red-soft); border: 1px solid #e3bdb3; border-radius: 7px; font-size: 12px; }
    .footer { margin-top: 23px; padding-top: 12px; border-top: 1px solid var(--line); color: var(--quiet); font-size: 10px; }
    @media (max-width: 980px) {
      .workspace { grid-template-columns: minmax(0, 1fr) minmax(290px, .85fr); gap: 12px; }
      .counters { gap: 7px; }
      .counter { padding: 12px; }
    }
    @media (max-width: 760px) {
      .shell { padding: 0 14px 28px; }
      .topbar { align-items: start; flex-direction: column; justify-content: center; gap: 8px; padding: 13px 0; }
      .project-title { font-size: 15px; }
      .counters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .workflow { grid-template-columns: minmax(0, 1fr); gap: 7px; }
      .step { min-height: 0; }
      .workspace { grid-template-columns: minmax(0, 1fr); }
      .side-column { position: static; grid-row: 2; }
      .card-head { flex-direction: column; }
      .sentiment-counts { justify-content: start; }
      .custom-drawer > summary { align-items: start; flex-direction: column; gap: 3px; }
      .custom-actions { align-items: stretch; flex-wrap: wrap; }
      .custom-feedback { flex-basis: 100%; margin-left: 0; text-align: left; }
    }
  </style>
</head>
<body>
  <div class="shell">
    <header class="topbar">
      <h1 class="project-title">Review Summariser — Grounded Themes &amp; Human Approval</h1>
      <span class="mode" id="mode"><span class="mode-dot"></span><span id="mode-label">Loading mode…</span></span>
    </header>

    <p class="intro">See how public guest feedback becomes theme-based reply drafts—and how a person decides what is saved. The built-in reviews are synthetic; do not paste personal information.</p>
    <nav class="workflow" aria-label="Three-step review workflow">
      <div class="step"><span class="step-number">1</span><div><strong>Load or Paste Public Reviews (No PII)</strong><p>Start with the included synthetic dataset or try your own review text.</p></div></div>
      <div class="step"><span class="step-number">2</span><div><strong>Group into Themes &amp; Draft Grounded Replies</strong><p>Review themes, sentiment, source quotes, and a response draft.</p></div></div>
      <div class="step"><span class="step-number">3</span><div><strong>Human Reviews, Edits &amp; Approves Before Saving</strong><p>Only an explicit approval writes a response to the saved output.</p></div></div>
    </nav>

    <section class="counters" aria-label="Project counters">
      <div class="counter"><span class="counter-label">Public Reviews</span><strong class="counter-value" id="review-count">—</strong></div>
      <div class="counter"><span class="counter-label">Themes</span><strong class="counter-value" id="theme-count">—</strong></div>
      <div class="counter"><span class="counter-label">Eval Pass Rate</span><strong class="counter-value good" id="eval-count">—</strong></div>
      <div class="counter"><span class="counter-label">Approved Count</span><strong class="counter-value good" id="approved-count">—</strong></div>
    </section>

    <details class="custom-drawer" id="custom-drawer">
      <summary><span>Test Custom Reviews</span><span class="drawer-hint">Paste 1–10 public hotel or restaurant reviews, one per line</span></summary>
      <div class="custom-content">
        <p>These reviews are analyzed in memory and are not added to data/reviews.json. In Live mode, text is sent to the configured LLM provider. Do not include names, contact details, or other personal information.</p>
        <label class="draft-label" for="custom-review-input">One review per line · maximum 10</label>
        <textarea id="custom-review-input" maxlength="16000" placeholder="The front desk staff were friendly and check-in was quick.&#10;Dinner was tasty, but the dining room was too loud."></textarea>
        <div class="custom-actions">
          <button class="button analyze" id="analyze-custom" type="button">Analyze &amp; Re-Group</button>
          <button class="button reset" id="reset-dataset" type="button">Reset to 100-Review Dataset</button>
          <span id="custom-feedback" class="custom-feedback" role="status" aria-live="polite"></span>
        </div>
      </div>
    </details>

    <div id="error" class="error" role="alert"></div>
    <div class="workspace">
      <main>
        <div class="section-heading">
          <div><h2>Theme &amp; draft approvals</h2><p id="dataset-label">Grounded drafts with supporting source reviews. Each card is independent.</p></div>
        </div>
        <div id="theme-list" class="theme-list"></div>
      </main>

      <aside class="side-column">
        <section class="panel">
          <h2>Review inspector</h2>
          <p class="panel-subtitle">Filter the synthetic source set by theme or keyword.</p>
          <div class="filter-row">
            <select id="theme-filter" aria-label="Filter reviews by theme"><option value="all">All themes</option></select>
            <input id="keyword-filter" type="search" placeholder="Search review text or ID" aria-label="Search reviews">
          </div>
          <p id="result-count" class="result-count" aria-live="polite"></p>
          <div id="review-results" class="review-results"></div>
        </section>

        <section class="panel">
          <h2>Evaluation proof</h2>
          <p class="panel-subtitle">Read-only result from outputs/eval_results.json.</p>
          <div class="eval-proof">
            <div><strong id="eval-status">Loading evaluation…</strong><small id="eval-detail"></small></div>
            <span class="eval-value" id="eval-rate">—</span>
          </div>
          <button class="button run-eval" id="run-eval" type="button">Run Eval</button>
          <p class="eval-notes" id="eval-notes">Theme, grounding, tone, and approval checks.</p>
        </section>

        <section class="panel">
          <h2>Approved &amp; Ready to Publish</h2>
          <p class="panel-subtitle">Saved output only—nothing is published automatically.</p>
          <div id="approved-list" class="approved-list"></div>
        </section>
        <section class="panel">
          <h2>Evaluation &amp; responsible use</h2>
          <p class="panel-subtitle" id="eval-case-label">25-case test suite · loading checks…</p>
          <ul class="eval-examples">
            <li><strong>Grounding:</strong> rejects unverified refund or discount promises.</li>
            <li><strong>Prompt safety:</strong> treats instruction-like review text as data, not commands.</li>
            <li><strong>Edge cases:</strong> tests neutral, ambiguous, and mixed-signal wording.</li>
            <li><strong>PII check:</strong> bundled synthetic reviews contain no personal names/emails by design; custom text is not stored in the dataset.</li>
          </ul>
        </section>
      </aside>
    </div>
    <footer class="footer">Local-only demo · Nothing is published automatically · Review text is synthetic</footer>
  </div>

  <script>
    const state = { groups: [], approvals: [], evaluation: null, filterTimer: null, sourceLabel: "" };
    const $ = (selector) => document.querySelector(selector);
    const escapeHTML = (value) => String(value).replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]);

    async function requestJSON(url, options = {}) {
      const response = await fetch(url, options);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
      return data;
    }

    function showError(message) {
      const node = $("#error");
      node.textContent = message || "";
      node.style.display = message ? "block" : "none";
    }

    function updateSummary() {
      $("#approved-count").textContent = state.approvals.length;
      renderApprovedList();
    }

    function renderApprovedList() {
      const list = $("#approved-list");
      if (!state.approvals.length) {
        list.innerHTML = '<div class="empty">No responses approved yet.</div>';
        return;
      }
      list.innerHTML = state.approvals.map((item) =>
        `<div class="approved-row"><strong>${escapeHTML(item.theme)}</strong><span>${escapeHTML(item.response)}</span></div>`
      ).join("");
    }

    function renderEvaluation(evaluation) {
      state.evaluation = evaluation;
      const summary = evaluation.summary || {};
      const passed = Number(summary.passed || 0);
      const total = Number(summary.total || 0);
      const failed = Number(summary.failed || 0);
      const rate = total ? Math.round((passed / total) * 100) : 0;
      $("#eval-count").textContent = `${rate}% · ${passed}/${total}`;
      $("#eval-status").textContent = failed ? "Checks need review" : "All checks passed";
      $("#eval-detail").textContent = `${passed} passed · ${failed} failed`;
      $("#eval-rate").textContent = `${rate}%`;
      $("#eval-notes").textContent = failed ? `${failed} check(s) failed. Refresh after changes.` : "Theme, grounding, tone, and approval checks.";
      $("#eval-case-label").textContent = `${evaluation.case_count || 25}-case test suite · ${passed}/${total} automated checks passed`;
    }

    function cardHTML(group) {
      const existing = state.approvals.find((item) => item.theme === group.theme);
      const sentiment = group.sentiment_counts;
      const samples = group.reviews.map((review) =>
        `<li><span class="source-sentiment ${escapeHTML(review.sentiment)}">${escapeHTML(review.sentiment)}</span><span class="source-id">${escapeHTML(review.id)}</span>${escapeHTML(review.text)}</li>`
      ).join("");
      const badge = existing
        ? '<span class="card-badge approved" data-badge>Saved response exists</span>'
        : '<span class="card-badge" data-badge>Awaiting review</span>';
      return `<article class="theme-card" data-theme-card="${escapeHTML(group.theme)}" data-index="${group.index}">
        <div class="card-head">
          <div><h3 class="theme-title">${escapeHTML(group.theme)}</h3><div class="theme-meta">${group.count} reviews · source IDs shown below</div></div>
          <div style="display:flex;align-items:center;gap:9px;flex-wrap:wrap;justify-content:flex-end">
            <div class="sentiment-counts">
              <span class="positive">${sentiment.positive || 0} positive</span>
              <span class="neutral">${sentiment.neutral || 0} neutral</span>
              <span class="negative">${sentiment.negative || 0} negative</span>
            </div>${badge}
          </div>
        </div>
        <p class="why-grouped"><strong>Why this theme was grouped:</strong> ${group.count} matched review(s). Expand the source list to inspect the exact wording and sentiment labels.</p>
        <label class="draft-label" for="response-${group.index}">AI Draft Reply (Pending Approval) · edit before saving</label>
        <textarea id="response-${group.index}" maxlength="1200" data-response>${escapeHTML(group.response)}</textarea>
        <div class="actions">
          <button class="button approve" type="button" data-action="approved">Approve &amp; Save</button>
          <button class="button reject" type="button" data-action="rejected">Reject</button>
          <span class="inline-status" data-status role="status" aria-live="polite"></span>
        </div>
        <details><summary>Supporting reviews (${group.count})</summary><ul class="source-list">${samples}</ul></details>
      </article>`;
    }

    function renderCards() {
      $("#theme-list").innerHTML = state.groups.map(cardHTML).join("");
      document.querySelectorAll("[data-action]").forEach((button) => {
        button.addEventListener("click", () => submitDecision(button));
      });
    }

    async function applyDashboard(data) {
      state.groups = data.groups;
      state.approvals = data.approved_responses;
      state.sourceLabel = data.source_label;
      $("#review-count").textContent = data.review_count;
      $("#theme-count").textContent = data.groups.length;
      $("#mode-label").textContent = data.mode;
      $("#mode").classList.toggle("live", data.mode.startsWith("Live"));
      $("#dataset-label").textContent = `${data.source_label} · each card shows its grouped reviews`;
      $("#theme-filter").innerHTML = '<option value="all">All themes</option>' + data.groups.map((group) =>
        `<option value="${escapeHTML(group.theme)}">${escapeHTML(group.theme)}</option>`
      ).join("");
      $("#keyword-filter").value = "";
      renderCards();
      updateSummary();
      renderEvaluation(data.evaluation);
      await refreshReviews();
    }

    function submitDecision(button) {
      const card = button.closest("[data-theme-card]");
      const theme = card.dataset.themeCard;
      const status = button.dataset.action;
      const responseText = document.getElementById(`response-${card.dataset.index}`).value;
      const statusNode = card.querySelector("[data-status]");
      const badge = card.querySelector("[data-badge]");
      const cardButtons = card.querySelectorAll("[data-action]");
      if (status === "approved" && !responseText.trim()) {
        statusNode.textContent = "Enter a response before approving.";
        statusNode.className = "inline-status rejected";
        return;
      }

      cardButtons.forEach((item) => { item.disabled = true; });
      statusNode.textContent = status === "approved" ? "Saving approval…" : "Saving rejection…";
      statusNode.className = "inline-status";
      requestJSON("/api/decision", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ theme, status, response_text: responseText })
      }).then((result) => {
        state.approvals = result.approved_responses;
        const approved = status === "approved";
        badge.textContent = approved ? "Approved" : "Rejected";
        badge.className = `card-badge ${approved ? "approved" : "rejected"}`;
        statusNode.textContent = approved
          ? "Approved & saved to outputs/approved_responses.json"
          : "Rejected";
        statusNode.className = `inline-status ${approved ? "approved" : "rejected"}`;
        updateSummary();
        showError("");
      }).catch((error) => {
        statusNode.textContent = "Could not save. Please retry.";
        statusNode.className = "inline-status rejected";
        showError(error.message);
      }).finally(() => {
        cardButtons.forEach((item) => { item.disabled = false; });
      });
    }

    function renderReviews(reviews) {
      const list = $("#review-results");
      $("#result-count").textContent = `${reviews.length} matching review${reviews.length === 1 ? "" : "s"}`;
      if (!reviews.length) {
        list.innerHTML = '<div class="empty">No reviews match these filters.</div>';
        return;
      }
      list.innerHTML = reviews.map((review) =>
        `<article class="review-row"><div class="review-meta"><strong>${escapeHTML(review.id)}</strong><span>${escapeHTML(review.theme)}</span></div><p>${escapeHTML(review.text)}</p></article>`
      ).join("");
    }

    async function refreshReviews() {
      const params = new URLSearchParams({
        theme: $("#theme-filter").value,
        keyword: $("#keyword-filter").value.trim()
      });
      const result = await requestJSON(`/api/filter?${params.toString()}`);
      renderReviews(result.reviews);
    }

    async function loadDashboard() {
      const data = await requestJSON("/api/data");
      await applyDashboard(data);
    }

    async function analyzeCustom() {
      const input = $("#custom-review-input").value;
      const reviews = input.split(/\r?\n/).map((text) => text.trim()).filter(Boolean);
      const feedback = $("#custom-feedback");
      if (reviews.length < 1 || reviews.length > 10) {
        feedback.textContent = "Enter between 1 and 10 non-empty reviews, one per line.";
        return;
      }
      if (reviews.some((text) => text.length > 1500)) {
        feedback.textContent = "Each review must be 1,500 characters or fewer.";
        return;
      }
      const button = $("#analyze-custom");
      button.disabled = true;
      feedback.textContent = "Grouping reviews and drafting grounded replies…";
      showError("");
      try {
        const data = await requestJSON("/api/analyze", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reviews })
        });
        await applyDashboard(data);
        feedback.textContent = `Analyzed ${data.review_count} custom review(s). Source dataset unchanged.`;
      } catch (error) {
        feedback.textContent = "Analysis failed.";
        showError(error.message);
      } finally {
        button.disabled = false;
      }
    }

    async function resetDataset() {
      const button = $("#reset-dataset");
      const feedback = $("#custom-feedback");
      button.disabled = true;
      feedback.textContent = "Restoring the built-in dataset…";
      showError("");
      try {
        const data = await requestJSON("/api/reset", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: "{}"
        });
        await applyDashboard(data);
        $("#custom-review-input").value = "";
        feedback.textContent = "Reset to the built-in 100-review dataset.";
      } catch (error) {
        feedback.textContent = "Reset failed.";
        showError(error.message);
      } finally {
        button.disabled = false;
      }
    }

    $("#theme-filter").addEventListener("change", () => {
      refreshReviews().catch((error) => showError(error.message));
    });
    $("#keyword-filter").addEventListener("input", () => {
      clearTimeout(state.filterTimer);
      state.filterTimer = setTimeout(() => refreshReviews().catch((error) => showError(error.message)), 180);
    });
    $("#analyze-custom").addEventListener("click", analyzeCustom);
    $("#reset-dataset").addEventListener("click", resetDataset);
    $("#run-eval").addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      button.textContent = "Running Eval…";
      showError("");
      try {
        const result = await requestJSON("/api/run-eval", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: "{}"
        });
        renderEvaluation(result);
        button.textContent = "Eval refreshed";
      } catch (error) {
        showError(error.message);
        button.textContent = "Run Eval";
      } finally {
        button.disabled = false;
        setTimeout(() => { button.textContent = "Run Eval"; }, 1600);
      }
    });

    loadDashboard().catch((error) => showError(`Could not load dashboard: ${error.message}`));
  </script>
</body>
</html>
"""


def _read_approvals() -> list[dict[str, str]]:
    if not APPROVED_PATH.exists():
        return []
    with APPROVED_PATH.open(encoding="utf-8") as file:
        payload = json.load(file)
    if not isinstance(payload, dict) or not isinstance(payload.get("approved_responses"), list):
        raise ValueError("approved_responses.json must contain an approved_responses array.")
    approvals: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in payload["approved_responses"]:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("theme"), str)
            or item["theme"] not in THEMES
            or not isinstance(item.get("response"), str)
            or not item["response"].strip()
            or item["theme"] in seen
        ):
            raise ValueError("An approved response entry is invalid or duplicates a theme.")
        seen.add(item["theme"])
        approvals.append({"theme": item["theme"], "response": item["response"]})
    return approvals


def _write_approvals(approvals: list[dict[str, str]]) -> None:
    APPROVED_PATH.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps({"approved_responses": approvals}, indent=2, ensure_ascii=False) + "\n"
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=APPROVED_PATH.parent,
            prefix=".approved_responses.", suffix=".tmp", delete=False,
        ) as file:
            temporary = Path(file.name)
            file.write(encoded)
        os.replace(temporary, APPROVED_PATH)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def _build_dataset(reviews: list[dict[str, str]], source_label: str) -> dict[str, Any]:
    summaries = summarize(reviews, use_llm=True)
    groups = []
    for index, (theme, group) in enumerate(summaries.items()):
        group_reviews = [
            {
                "id": review["id"],
                "text": review["text"],
                "sentiment": classify_review(review["text"])[1],
            }
            for review in group["reviews"]
        ]
        groups.append({
            "index": index,
            "theme": theme,
            "count": group["count"],
            "sentiment_counts": group["sentiment_counts"],
            "response": group["response"],
            "quotes": group["quotes"],
            "reviews": group_reviews,
        })
    return {
        "review_count": len(reviews),
        "groups": groups,
        "source_label": source_label,
    }


def _baseline_dataset() -> dict[str, Any]:
    global _BASELINE_DATASET
    with _DATA_LOCK:
        if _BASELINE_DATASET is None:
            reviews = load_reviews()
            _BASELINE_DATASET = _build_dataset(reviews, "Built-in synthetic public-review dataset")
        return _BASELINE_DATASET


def _active_dataset() -> dict[str, Any]:
    with _DATA_LOCK:
        active = _ACTIVE_DATASET
    return active if active is not None else _baseline_dataset()


def _evaluation() -> dict[str, Any]:
    with EVAL_PATH.open(encoding="utf-8") as file:
        payload = json.load(file)
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("summary"), dict)
        or not isinstance(payload.get("results"), list)
    ):
        raise ValueError("eval_results.json has an invalid structure.")
    with (ROOT / "eval" / "cases.json").open(encoding="utf-8") as file:
        cases = json.load(file)
    if not isinstance(cases, list):
        raise ValueError("eval/cases.json must contain an array.")
    return {**payload, "case_count": len(cases)}


def _mode_label() -> str:
    keys = {
        "openai": "OPENAI_API_KEY",
        "gemini": "GEMINI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
    }
    provider = os.getenv("REVIEW_LLM_PROVIDER", "").strip().lower()
    if provider in keys and os.getenv(keys[provider]):
        return f"Live · {provider.title()}"
    if not provider:
        provider = next((name for name, env in keys.items() if os.getenv(env)), "")
        if provider:
            return f"Live · {provider.title()}"
    return "Mock mode"


def _dashboard() -> dict[str, Any]:
    with _APPROVAL_LOCK:
        approvals = _read_approvals()
    dataset = _active_dataset()
    return {
        **dataset,
        "evaluation": _evaluation(),
        "approved_responses": approvals,
        "mode": _mode_label(),
    }


class DemoHandler(BaseHTTPRequestHandler):
    server_version = "ReviewSummariserDemo/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send(self, status: int, content: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, content, "application/json; charset=utf-8")

    def _body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("Invalid Content-Length.") from exc
        if length <= 0 or length > 32_768:
            raise ValueError("Request body must be between 1 and 32768 bytes.")
        payload = json.loads(self.rfile.read(length))
        if not isinstance(payload, dict):
            raise ValueError("Expected a JSON object.")
        return payload

    def do_GET(self) -> None:
        route = urlparse(self.path)
        try:
            if route.path in {"/", "/index.html"}:
                self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif route.path == "/favicon.ico":
                self._send(204, b"", "image/x-icon")
            elif route.path == "/api/data":
                self._json(200, _dashboard())
            elif route.path == "/api/filter":
                params = parse_qs(route.query)
                theme = params.get("theme", ["all"])[0]
                keyword = params.get("keyword", [""])[0].casefold()
                if theme != "all" and theme not in THEMES:
                    self._json(400, {"error": "Choose a known theme or all themes."})
                    return
                matches = []
                for group in _active_dataset()["groups"]:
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
                self._json(200, {"count": len(matches), "reviews": matches})
            else:
                self._json(404, {"error": "Not found."})
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            self._json(500, {"error": str(exc)})

    def do_POST(self) -> None:
        global _ACTIVE_DATASET
        route = urlparse(self.path).path
        try:
            if route == "/api/analyze":
                payload = self._body()
                texts = payload.get("reviews")
                if not isinstance(texts, list) or not 1 <= len(texts) <= 10:
                    self._json(400, {"error": "Provide between 1 and 10 reviews."})
                    return
                if any(
                    not isinstance(text, str)
                    or not text.strip()
                    or len(text.strip()) > 1500
                    or "\n" in text
                    or "\r" in text
                    for text in texts
                ):
                    self._json(400, {"error": "Each review must be one non-empty line of at most 1,500 characters."})
                    return
                reviews = [
                    {"id": f"CUSTOM-{index:02d}", "text": text.strip()}
                    for index, text in enumerate(texts, 1)
                ]
                dataset = _build_dataset(reviews, f"Custom review analysis · {len(reviews)} review(s)")
                with _DATA_LOCK:
                    _ACTIVE_DATASET = dataset
                self._json(200, _dashboard())
                return

            if route == "/api/reset":
                with _DATA_LOCK:
                    _ACTIVE_DATASET = None
                self._json(200, _dashboard())
                return

            if route == "/api/decision":
                payload = self._body()
                theme = payload.get("theme")
                status = payload.get("status")
                response_text = payload.get("response_text")
                if (
                    not isinstance(theme, str)
                    or theme not in THEMES
                    or not isinstance(status, str)
                    or status not in {"approved", "rejected"}
                ):
                    self._json(400, {"error": "Provide a known theme and status approved or rejected."})
                    return
                if not isinstance(response_text, str) or len(response_text) > 1200:
                    self._json(400, {"error": "response_text must contain at most 1200 characters."})
                    return
                if status == "approved" and not response_text.strip():
                    self._json(400, {"error": "An empty response cannot be approved."})
                    return

                with _APPROVAL_LOCK:
                    approvals = [item for item in _read_approvals() if item["theme"] != theme]
                    if status == "approved":
                        approvals.append({"theme": theme, "response": response_text.strip()})
                    _write_approvals(approvals)
                self._json(200, {
                    "status": status,
                    "theme": theme,
                    "approved_responses": approvals,
                })
                return

            if route == "/api/run-eval":
                result = subprocess.run(
                    [sys.executable, str(ROOT / "eval" / "run_eval.py")],
                    cwd=ROOT, capture_output=True, text=True, timeout=90, check=False,
                )
                if result.returncode:
                    message = result.stderr.strip() or result.stdout.strip() or "Evaluation failed."
                    self._json(500, {"error": message})
                    return
                self._json(200, _evaluation())
                return

            self._json(404, {"error": "Not found."})
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except json.JSONDecodeError as exc:
            self._json(400, {"error": f"Invalid JSON: {exc}"})
        except subprocess.TimeoutExpired:
            self._json(504, {"error": "Evaluation timed out after 90 seconds."})
        except OSError as exc:
            self._json(500, {"error": str(exc)})


class LocalHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local Review Summariser demo.")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", 8765)),
        help="Port to listen on (defaults to the PORT environment variable or 8765).",
    )
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535.")

    output_dir = ROOT / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    if not APPROVED_PATH.exists():
        APPROVED_PATH.write_text(
            json.dumps({"approved_responses": []}, indent=2) + "\n",
            encoding="utf-8",
        )
    if not EVAL_PATH.exists():
        EVAL_PATH.write_text(
            json.dumps({
                "summary": {"passed": 0, "failed": 0, "total": 0},
                "results": [],
            }, indent=2) + "\n",
            encoding="utf-8",
        )

    server = LocalHTTPServer(("0.0.0.0", args.port), DemoHandler)
    print(f"Review Summariser demo: http://localhost:{server.server_address[1]}/", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping demo.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
