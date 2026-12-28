/* ReFold-Grid Scientific Workbench Client
 * Purely data-driven: renders server-provided Pareto SVG geometry, +/-/= diffs,
 * lazy SHA256 artifact drawers, SSE reconnect state, and captioned multimodal I/O.
 */
(function () {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  let currentRunState = null;
  let totalRedactions = 0;
  let lastEventId = 0;

  function byId(id) {
    return document.getElementById(id);
  }

  function addRedactions(resp) {
    const hdr = Number(resp.headers.get("X-Redacted-Count") || "0");
    if (!Number.isNaN(hdr)) {
      totalRedactions += hdr;
      byId("redaction-badge").textContent = "Redacted: " + String(totalRedactions);
    }
  }

  function setBadge(el, statusKey, text) {
    el.setAttribute("data-status", statusKey);
    el.textContent = text;
  }

  function renderParetoSvg(svgSpec, onSelectCandidate) {
    const wrap = byId("pareto-svg-container");
    wrap.replaceChildren();
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 " + svgSpec.width + " " + svgSpec.height);
    svg.setAttribute("width", "100%");
    svg.setAttribute("height", String(svgSpec.height));
    svg.setAttribute("role", "img");
    svg.setAttribute(
      "aria-label",
      "Pareto frontier of " + svgSpec.x_metric + " versus " + svgSpec.y_metric
    );

    if (svgSpec.frontier_polyline) {
      const poly = document.createElementNS(SVG_NS, "polyline");
      poly.setAttribute("fill", "none");
      poly.setAttribute("stroke", svgSpec.frontier_stroke);
      poly.setAttribute("stroke-width", "1.75");
      poly.setAttribute("points", svgSpec.frontier_polyline);
      svg.appendChild(poly);
    }

    for (const pt of svgSpec.points || []) {
      const g = document.createElementNS(SVG_NS, "g");
      g.setAttribute("tabindex", "0");
      g.setAttribute("role", "button");
      g.setAttribute("aria-label", pt.aria_label);

      const title = document.createElementNS(SVG_NS, "title");
      title.textContent = pt.aria_label;
      g.appendChild(title);

      if (pt.shape === "circle") {
        const c = document.createElementNS(SVG_NS, "circle");
        c.setAttribute("cx", String(pt.cx));
        c.setAttribute("cy", String(pt.cy));
        c.setAttribute("r", "5.5");
        c.setAttribute("fill", pt.fill);
        c.setAttribute("stroke", pt.stroke);
        c.setAttribute("stroke-width", "2");
        g.appendChild(c);
      } else {
        const p = document.createElementNS(SVG_NS, "path");
        const d =
          "M " + (pt.cx - 5) + " " + (pt.cy - 5) +
          " L " + (pt.cx + 5) + " " + (pt.cy + 5) +
          " M " + (pt.cx - 5) + " " + (pt.cy + 5) +
          " L " + (pt.cx + 5) + " " + (pt.cy - 5);
        p.setAttribute("d", d);
        p.setAttribute("stroke", pt.stroke);
        p.setAttribute("stroke-width", "2");
        g.appendChild(p);
      }

      const activate = function () {
        onSelectCandidate(pt.candidate_id);
      };
      g.addEventListener("click", activate);
      g.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          activate();
        }
      });
      svg.appendChild(g);
    }
    wrap.appendChild(svg);
  }

  function renderEvidenceDiff(candidateId) {
    const view = byId("evidence-diff-view");
    view.replaceChildren();
    byId("selected-candidate-label").textContent = candidateId;
    const lines = (currentRunState && currentRunState.evidence_diffs[candidateId]) || [];
    for (const item of lines) {
      const span = document.createElement("div");
      if (item.kind === "added") {
        span.className = "wb-diff-added";
      } else if (item.kind === "removed") {
        span.className = "wb-diff-removed";
      }
      span.textContent = item.text;
      view.appendChild(span);
    }
  }

  function renderTable(state) {
    const tbody = byId("candidates-tbody");
    tbody.replaceChildren();
    const verdicts = {};
    for (const v of state.verdicts || []) {
      verdicts[v.candidate_id] = v;
    }

    for (const row of state.pareto_rows || []) {
      const v = verdicts[row.candidate_id] || { disposition: "UNVERIFIED", kill_codes: [] };
      const bspec = state.status_badges[v.disposition] || state.status_badges.UNVERIFIED;
      const tr = document.createElement("tr");
      tr.setAttribute("tabindex", "0");
      tr.dataset.candidateId = row.candidate_id;

      const cells = [
        bspec.glyph + " " + v.disposition,
        row.candidate_id,
        String(row.pareto_rank),
        Number(row.composite_score).toFixed(4),
        Number(row.plddt_mean).toFixed(1),
        Number(row.pae_interface).toFixed(2),
        Number(row.ddg_kcal_mol).toFixed(2),
        Number(row.solubility_score).toFixed(2),
        String(row.steric_clash_count),
        (v.kill_codes || []).join(", ") || "-"
      ];

      cells.forEach(function (val, idx) {
        const td = document.createElement("td");
        if (idx === 0) {
          const badge = document.createElement("span");
          badge.className = "wb-badge";
          badge.setAttribute("role", "status");
          setBadge(badge, v.disposition, val);
          td.appendChild(badge);
        } else {
          td.textContent = val;
        }
        tr.appendChild(td);
      });

      tr.addEventListener("click", function () {
        selectCandidate(row.candidate_id);
      });
      tbody.appendChild(tr);
    }
  }

  function selectCandidate(candidateId) {
    const rows = document.querySelectorAll("#candidates-tbody tr");
    rows.forEach(function (r) {
      r.setAttribute("aria-selected", String(r.dataset.candidateId === candidateId));
    });
    renderEvidenceDiff(candidateId);
  }

  async function loadArtifactLazy(runId, filename) {
    const resp = await fetch(
      "/api/runs/" + encodeURIComponent(runId) + "/artifact/" + encodeURIComponent(filename)
    );
    addRedactions(resp);
    const text = await resp.text();
    const drawer = byId("artifact-drawer-body");
    drawer.hidden = false;
    byId("drawer-toggle").setAttribute("aria-expanded", "true");
    byId("artifact-raw-content").textContent = text;
  }

  function renderArtifactTabs(state) {
    const tabs = byId("artifact-list");
    tabs.replaceChildren();
    for (const art of state.artifacts || []) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "wb-btn";
      btn.setAttribute("role", "tab");
      btn.textContent = art.filename + " (" + String(art.sha256).slice(0, 8) + ")";
      btn.addEventListener("click", function () {
        loadArtifactLazy(state.run_id, art.filename);
      });
      tabs.appendChild(btn);
    }
  }

  async function loadRun(runId) {
    const resp = await fetch("/api/runs/" + encodeURIComponent(runId) + "/state");
    addRedactions(resp);
    if (!resp.ok) {
      return;
    }
    const state = await resp.json();
    currentRunState = state;
    setBadge(
      byId("io-mode-badge"),
      state.io_mode === "fixture_replay" ? "VERIFIED" : "STREAMING",
      "[IO] " + state.io_mode
    );
    const sum = state.manifest_summary || {};
    byId("summary-metrics").textContent =
      "total=" + (sum.total_candidates || 0) +
      " | rank1=" + (sum.pareto_optimal_count || 0) +
      " | survived=" + ((sum.survived_candidate_ids || []).length) +
      " | killed=" + ((sum.killed_candidate_ids || []).length);

    renderParetoSvg(state.pareto_svg, selectCandidate);
    renderTable(state);
    renderArtifactTabs(state);
    if (state.pareto_rows && state.pareto_rows.length > 0) {
      selectCandidate(state.pareto_rows[0].candidate_id);
    }
  }

  function connectSseStream() {
    const badge = byId("stream-status-badge");
    const url = "/api/stream?last_event_id=" + String(lastEventId);
    const es = new EventSource(url);
    es.onopen = function () {
      setBadge(badge, "STREAMING", "[LIVE] CONNECTED");
    };
    es.addEventListener("workbench_update", function (ev) {
      if (ev.lastEventId) {
        lastEventId = Number(ev.lastEventId) || lastEventId;
      }
      const data = JSON.parse(ev.data);
      if (data.run_id) {
        loadRun(data.run_id);
      }
    });
    es.onerror = function () {
      setBadge(badge, "RECONNECTING", "[RETRY] RECONNECTING");
      es.close();
    };
  }

  async function postMultimodal(endpoint, bodyObj) {
    const resp = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(bodyObj)
    });
    addRedactions(resp);
    return resp.json();
  }

  async function init() {
    byId("drawer-toggle").addEventListener("click", function () {
      const drawer = byId("artifact-drawer-body");
      const nextHidden = !drawer.hidden;
      drawer.hidden = nextHidden;
      byId("drawer-toggle").setAttribute("aria-expanded", String(!nextHidden));
    });

    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") {
        byId("artifact-drawer-body").hidden = true;
        byId("drawer-toggle").setAttribute("aria-expanded", "false");
      }
    });

    byId("btn-replay-bidi").addEventListener("click", async function () {
      const data = await postMultimodal("/api/multimodal/bidi", {
        prompt: "Summarize Pareto rank-1 status"
      });
      const lines = (data.frames || []).map(function (f) {
        return "[BIDI #" + f.seq + " " + f.latency_ms + "ms] " + f.caption_text;
      });
      byId("mm-captions").textContent = lines.join("\n");
    });

    byId("btn-translate").addEventListener("click", async function () {
      const targetLocale = byId("s2s-locale").value;
      const summaryText = byId("summary-metrics").textContent || "No active run";
      const data = await postMultimodal("/api/multimodal/translate", {
        source_locale: "en-US",
        target_locale: targetLocale,
        transcript: summaryText
      });
      byId("mm-captions").textContent =
        "[S2S " + data.source_locale + "->" + data.target_locale + " " + data.latency_ms + "ms]\n" +
        data.translated_caption;
    });

    byId("btn-tts").addEventListener("click", async function () {
      const summaryText = byId("summary-metrics").textContent || "Workbench ready";
      const data = await postMultimodal("/api/multimodal/tts", { text: summaryText });
      byId("mm-captions").textContent =
        "[TTS " + data.job_id + " " + data.audio_encoding + " " + data.duration_ms + "ms]\n" +
        data.caption_text;
    });

    const runsResp = await fetch("/api/runs");
    addRedactions(runsResp);
    const runsData = await runsResp.json();
    const sel = byId("run-selector");
    sel.replaceChildren();
    for (const r of runsData.runs || []) {
      const opt = document.createElement("option");
      opt.value = r;
      opt.textContent = r;
      sel.appendChild(opt);
    }
    sel.addEventListener("change", function () {
      if (sel.value) {
        loadRun(sel.value);
      }
    });
    if (runsData.runs && runsData.runs.length > 0) {
      await loadRun(runsData.runs[0]);
    }
    connectSseStream();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
