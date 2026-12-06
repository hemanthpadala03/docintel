(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const FIELD_LABELS = {
    vendor_name: "Vendor", vendor_address: "Vendor address", document_number: "Document number", date: "Date",
    currency: "Currency", subtotal: "Subtotal", tax: "Tax", total: "Total",
  };
  const NUMERIC = new Set(["subtotal", "tax", "total"]);
  const STATUS_TEXT = { verified: "verified", unverified: "check", missing: "not found" };

  // one workspace per browser (documents are private to it); "default" when running locally
  const workspace = (() => {
    if (["localhost", "127.0.0.1"].includes(location.hostname)) return "default";
    try {
      let ws = localStorage.getItem("docintel-ws");
      if (!ws) { ws = crypto.randomUUID().replace(/-/g, ""); localStorage.setItem("docintel-ws", ws); }
      return ws;
    } catch { return "default"; }
  })();
  const withWs = (url) => `${url}${url.includes("?") ? "&" : "?"}ws=${encodeURIComponent(workspace)}`;

  async function api(path, opts = {}) {
    const res = await fetch(path, { ...opts, headers: { "X-Workspace": workspace, ...(opts.headers || {}) } });
    if (!res.ok) {
      let msg = `${res.status}`;
      try { msg = (await res.json()).detail || msg; } catch {}
      throw new Error(msg);
    }
    return res.status === 204 ? null : res.json();
  }

  function toast(msg) {
    const t = $("toast");
    t.textContent = msg; t.hidden = false;
    clearTimeout(toast._t); toast._t = setTimeout(() => { t.hidden = true; }, 4200);
  }

  const money = (v, cur) => (v == null ? "–" : `${Number(v).toFixed(2)}${cur ? " " + cur : ""}`);

  // ---------- sections ----------
  function show(section) {
    const el = $(section);
    if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  // highlight the nav link of the section in view
  const navLinks = [...document.querySelectorAll("[data-nav]")];
  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver((entries) => {
      entries.forEach((e) => {
        if (e.isIntersecting) navLinks.forEach((a) => a.toggleAttribute("aria-current", a.dataset.nav === e.target.id));
      });
    }, { rootMargin: "-45% 0px -50% 0px" });
    navLinks.forEach((a) => { const sec = $(a.dataset.nav); if (sec) io.observe(sec); });
  }

  // ---------- documents ----------
  let docs = [];
  let current = null;

  async function refresh(selectId) {
    docs = await api("/api/documents");
    const ul = $("docList");
    ul.innerHTML = docs.map((d) => `
      <li data-id="${d.id}" tabindex="0" ${current && current.id === d.id ? 'aria-current="true"' : ""}>
        <span class="doc-name">${esc(d.vendor_name || d.file_name)}</span>
        <span class="doc-total">${money(d.total)}</span>
        <span class="doc-sub">${esc(d.date || "no date")}
          ${d.edited ? '<span class="st edited">corrected</span>' : d.needs_review ? '<span class="st unverified">check</span>' : '<span class="st verified">verified</span>'}
        </span>
      </li>`).join("");
    $("emptyList").hidden = docs.length > 0;
    ul.querySelectorAll("li").forEach((li) => {
      li.addEventListener("click", () => open(li.dataset.id));
      li.addEventListener("keydown", (e) => { if (e.key === "Enter") open(li.dataset.id); });
    });
    if (selectId) open(selectId);
  }

  function busy(on, text) { $("busy").hidden = !on; if (text) $("busyText").textContent = text; }

  async function upload(files) {
    show("documents");
    for (const file of files) {
      busy(true, `Reading ${file.name}…`);
      try {
        const fd = new FormData(); fd.append("file", file);
        const rec = await api("/api/documents", { method: "POST", body: fd });
        await refresh(rec.id);
      } catch (e) { toast(`${file.name}: ${e.message}`); }
    }
    busy(false);
  }
  $("fileInput").addEventListener("change", (e) => { upload([...e.target.files]); e.target.value = ""; });
  async function loadSamples() {
    show("documents");
    busy(true, "Reading 3 sample documents…");
    try { const out = await api("/api/samples", { method: "POST" }); await refresh(out[0] && out[0].id); }
    catch (e) { toast(e.message); }
    busy(false);
  }
  $("loadSamples").addEventListener("click", loadSamples);
  $("heroSamples").addEventListener("click", loadSamples);
  // drag and drop anywhere on the page
  let dragDepth = 0;
  const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
  document.addEventListener("dragenter", (e) => { if (hasFiles(e)) { dragDepth++; $("dropzone").hidden = false; } });
  document.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) $("dropzone").hidden = true; });
  document.addEventListener("dragover", (e) => e.preventDefault());
  document.addEventListener("drop", (e) => {
    e.preventDefault(); dragDepth = 0; $("dropzone").hidden = true;
    if (e.dataTransfer.files.length) upload([...e.dataTransfer.files]);
  });

  async function open(id) {
    try { current = await api(`/api/documents/${id}`); } catch (e) { toast(e.message); return; }
    document.querySelectorAll("#docList li").forEach((li) => li.toggleAttribute("aria-current", li.dataset.id === id));
    renderViewer(); renderFields();
  }

  function renderViewer() {
    const r = current;
    $("viewerEmpty").hidden = true; $("viewerDoc").hidden = false;
    $("docTitle").textContent = r.file_name || r.id;
    const t = r.timing || {};
    $("docMeta").textContent = `${r.ocr.engine === "pdf-text" ? "PDF text layer" : "Tesseract OCR"} · ${r.ocr.lines.length} lines · read in ${t.total_seconds ?? "?"} s`;
    $("pages").innerHTML = r.ocr.pages.map((size, i) => `
      <div class="page" data-page="${i}" style="aspect-ratio:${size[0]}/${size[1]};width:min(100%, ${Math.min(size[0], 820)}px)">
        <img src="${withWs(`/api/documents/${r.id}/pages/${i}`)}" alt="Page ${i + 1} of ${esc(r.file_name)}">
        ${r.ocr.lines.filter((l) => l.page === i).map((l) => {
          const [x0, y0, x1, y1] = l.bbox; const [w, h] = size;
          return `<div class="box" data-line="${l.id}" style="left:${(x0 / w) * 100}%;top:${(y0 / h) * 100}%;width:${((x1 - x0) / w) * 100}%;height:${((y1 - y0) / h) * 100}%"></div>`;
        }).join("")}
      </div>`).join("");
    highlight(null);
  }

  function highlight(field) {
    const ev = current.result.fields.evidence || {};
    const all = new Set(Object.values(ev).flat());
    const focus = new Set(field ? ev[field] || [] : []);
    document.querySelectorAll(".box").forEach((b) => {
      const id = Number(b.dataset.line);
      b.classList.toggle("ev", all.has(id) && !focus.has(id));
      b.classList.toggle("focus", focus.has(id));
    });
    if (field && focus.size) {
      const first = document.querySelector(`.box[data-line="${[...focus][0]}"]`);
      if (first) first.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }

  function renderFields() {
    const res = current.result;
    const f = res.fields;
    const status = res.validation.status || {};
    $("fieldsEmpty").hidden = true; $("fieldsDoc").hidden = false;
    const review = Object.values(status).some((s) => s === "unverified");
    const badge = $("reviewBadge");
    badge.className = `badge ${current.edited ? "edited" : review ? "review" : "ok"}`;
    badge.textContent = current.edited ? "Corrected by you" : review ? "Needs review" : "All found fields verified";
    $("fieldForm").innerHTML = Object.entries(FIELD_LABELS).map(([k, label]) => {
      const st = status[k] || (f[k] == null ? "missing" : "verified");
      return `<div class="field ${st}" data-field="${k}">
        <div class="field-top"><label for="f_${k}">${label}</label><span class="st ${st}">${STATUS_TEXT[st] || st}</span></div>
        <input id="f_${k}" name="${k}" class="${NUMERIC.has(k) ? "num" : ""}" value="${esc(f[k] ?? "")}" ${NUMERIC.has(k) ? 'inputmode="decimal"' : ""} ${k === "date" ? 'placeholder="YYYY-MM-DD"' : ""}>
      </div>`;
    }).join("");
    $("fieldForm").querySelectorAll(".field").forEach((el) => {
      const k = el.dataset.field;
      el.addEventListener("mouseenter", () => highlight(k));
      el.addEventListener("mouseleave", () => highlight(null));
      el.querySelector("input").addEventListener("focus", () => highlight(k));
      el.querySelector("input").addEventListener("input", () => { $("saveFields").disabled = false; });
    });
    const items = f.line_items || [];
    $("items").innerHTML = items.length ? `<h3>Line items</h3><table class="items-table"><thead><tr><th>Description</th><th>Qty</th><th>Amount</th></tr></thead><tbody>
      ${items.map((it) => `<tr><td>${esc(it.description)}</td><td class="n">${it.quantity ?? ""}</td><td class="n">${it.amount != null ? Number(it.amount).toFixed(2) : ""}</td></tr>`).join("")}</tbody></table>` : "";
    const issues = res.validation.issues || [];
    $("issues").innerHTML = issues.length ? `<h3>Checks</h3>${issues.map((i) => `<div class="issue ${i.severity}"><b>${esc(FIELD_LABELS[i.field] || i.field)}:</b> ${esc(i.message)}</div>`).join("")}` : "";
    const u = res.usage || {};
    $("costs").textContent = res.mode === "rules"
      ? "Extracted with rules (no LLM configured)."
      : `${u.llm_calls || 0} LLM call${u.llm_calls === 1 ? "" : "s"} · ${(u.input_tokens || 0) + (u.output_tokens || 0)} tokens · ${(u.models || []).join(", ")}${res.repaired ? " · fixed in the repair round" : ""}`;
    $("saveFields").disabled = true;
  }

  $("saveFields").addEventListener("click", async () => {
    const fields = {};
    new FormData($("fieldForm")).forEach((v, k) => {
      const s = String(v).trim();
      fields[k] = s === "" ? null : NUMERIC.has(k) ? Number(s.replace(",", ".")) : s;
    });
    try { current = await api(`/api/documents/${current.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ fields }) }); renderFields(); renderViewer(); refresh(); toast("Corrections saved and re-checked."); }
    catch (e) { toast(e.message); }
  });
  $("deleteDoc").addEventListener("click", async () => {
    if (!current || !confirm(`Delete ${current.file_name}?`)) return;
    await api(`/api/documents/${current.id}`, { method: "DELETE" });
    current = null; $("viewerDoc").hidden = true; $("viewerEmpty").hidden = false; $("fieldsDoc").hidden = true; $("fieldsEmpty").hidden = false;
    refresh();
  });
  $("exportCsv").addEventListener("click", (e) => { e.preventDefault(); location.href = withWs("/api/export.csv"); });
  $("exportJson").addEventListener("click", (e) => { e.preventDefault(); location.href = withWs("/api/export.json"); });

  // ---------- ask ----------
  function renderAnswer(q, r, mode) {
    const finalMatch = (r.answer || "").match(/ANSWER:\s*(.+)\s*$/m);
    const body = (r.answer || "").replace(/ANSWER:.*$/m, "").trim();
    const nameOf = (id) => { const d = docs.find((x) => x.id === id); return d ? (d.vendor_name || d.file_name) : id; };
    const linked = esc(body).replace(/\[doc:([a-z0-9]+)\]/g, (_, id) => `<span class="cite" data-doc="${id}">${esc(nameOf(id))}</span>`);
    const u = r.usage || {};
    const trace = (r.trace || []).map((t) => `${t.tool}: ${t.args.query || ""}\n→ ${t.result_preview}`).join("\n\n");
    const el = document.createElement("div");
    el.className = "answer";
    el.innerHTML = `<div class="q">${esc(q)}</div><div class="a">${linked || "<span class='muted'>No answer.</span>"}</div>
      ${finalMatch ? `<div class="final">${esc(finalMatch[1])}</div>` : ""}
      <div class="meta"><span>${mode === "rag" ? "One-shot RAG" : "SQL agent"}</span><span>${u.llm_calls} LLM call${u.llm_calls === 1 ? "" : "s"}</span>
        <span>${(u.input_tokens || 0) + (u.output_tokens || 0)} tokens</span><span>${r.seconds} s</span></div>
      ${trace ? `<details class="trace"><summary>Show the agent's tool calls</summary><pre>${esc(trace)}</pre></details>` : ""}`;
    el.querySelectorAll(".cite").forEach((c) => c.addEventListener("click", async () => { await open(c.dataset.doc); show("documents"); }));
    $("answers").prepend(el);
  }
  $("askForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = $("question").value.trim();
    if (!q) return;
    const mode = new FormData($("askForm")).get("mode");
    const btn = e.target.querySelector("button[type=submit]");
    btn.disabled = true; btn.textContent = "Thinking…";
    try { renderAnswer(q, await api("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: q, mode }) }), mode); }
    catch (err) { toast(err.message); }
    btn.disabled = false; btn.textContent = "Ask";
  });
  $("examples").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { $("question").value = b.textContent; $("question").focus(); }));

  // ---------- evaluation ----------
  let evalLoaded = false;
  async function loadEvaluation() {
    if (evalLoaded) return;
    const data = await api("/api/evaluation").catch(() => ({}));
    const ex = data.extraction || {}, qa = data.qa || {};
    const pct = (v) => `${Math.round(v * 100)}%`;
    let html = "";
    if (Object.keys(ex).length) {
      html += `<h2>Field extraction</h2><img src="/static/eval/extraction_accuracy.png" alt="Bar chart of exact-match accuracy per field and method">
        <table class="eval-table"><thead><tr><th>Method</th><th>Company</th><th>Address</th><th>Date</th><th>Total</th><th>All four</th><th>Tokens/doc</th></tr></thead><tbody>
        ${Object.values(ex).map((r) => `<tr><td>${esc(r.label)}</td><td>${pct(r.exact.company)}</td><td>${pct(r.exact.address)}</td><td>${pct(r.exact.date)}</td><td>${pct(r.exact.total)}</td><td>${pct(r.all_fields)}</td><td>${Math.round(r.tokens_per_doc)}</td></tr>`).join("")}
        </tbody></table>
        <p class="muted">${esc(String(Object.values(ex)[0].docs))} receipts, the same ones for every method. The LLM beats the rule baseline clearly; the validation step did not change accuracy measurably and flagged few errors, because most errors come from OCR misreads that are still "printed" in the misread text. The biggest lever is OCR quality: the same rules score far higher on the dataset's clean transcription.</p>`;
    }
    if (qa.rag && qa.agent) {
      html += `<h2>Questions across the receipts</h2><img src="/static/eval/qa_rag_vs_agent.png" alt="Bar chart comparing RAG and the SQL agent">
        <table class="eval-table"><thead><tr><th>Mode</th><th>Lookups</th><th>Across many documents</th><th>Tokens/question</th><th>s/question</th></tr></thead><tbody>
        ${["rag", "agent"].map((m) => { const r = qa[m]; return `<tr><td>${m === "rag" ? "One-shot RAG" : "SQL agent"}</td><td>${r.lookup.correct}/${r.lookup.n}</td><td>${r.aggregate.correct}/${r.aggregate.n}</td><td>${Math.round(r.tokens_per_q)}</td><td>${r.seconds_per_q.toFixed(1)}</td></tr>`; }).join("")}
        </tbody></table>`;
    }
    $("evalBody").innerHTML = html || '<p class="muted">No evaluation results bundled yet. Run <code>python eval/run_extraction.py</code> and <code>python eval/report.py</code>.</p>';
    evalLoaded = true;
  }

  // ---------- start ----------
  refresh().catch((e) => toast(e.message));
  loadEvaluation();
})();
