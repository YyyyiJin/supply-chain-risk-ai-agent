// Chat UI for the Supply-Chain Risk Intelligence assistant.
// No external libraries, so the page also works inside Tableau Desktop without internet access.
(function () {
  "use strict";

  const params = new URLSearchParams(window.location.search);
  const token = params.get("token");
  const state = { meta: null, history: [], myTools: {}, busy: false };
  const $ = (id) => document.getElementById(id);

  if (params.get("embed") === "1") document.body.classList.add("embed");

  // ------------------------------------------------------------------ API
  async function api(path, body) {
    const headers = { "Content-Type": "application/json" };
    if (token) headers["X-Access-Token"] = token;
    const res = await fetch(path, body ? { method: "POST", headers, body: JSON.stringify(body) } : { headers });
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail || detail; } catch (e) { /* not JSON */ }
      throw new Error(`${res.status}: ${detail}`);
    }
    return res.json();
  }

  // ------------------------------------------------------------------ Markdown
  // A small renderer for the Markdown the server produces: headings, bold, italics,
  // inline code, links, blockquotes, nested lists, tables, rules and <details>.
  function esc(s) {
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  function inline(s) {
    const codes = [];
    s = s.replace(/`([^`]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
    s = esc(s);
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
    return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${esc(codes[+i])}</code>`);
  }
  function markdown(md) {
    const lines = md.replace(/\r/g, "").split("\n");
    const out = [];
    let i = 0;
    const listStack = [];
    const closeLists = (depth) => { while (listStack.length > depth) { out.push("</li></ul>"); listStack.pop(); } };
    while (i < lines.length) {
      const line = lines[i];
      const t = line.trim();
      const li = line.match(/^(\s*)[-*] (.*)$/);
      if (li) {
        const depth = Math.floor(li[1].length / 2) + 1;
        if (listStack.length < depth) { out.push("<ul><li>"); listStack.push(depth); }
        else { closeLists(depth); out.push("</li><li>"); }
        out.push(inline(li[2]));
        i++; continue;
      }
      closeLists(0);
      if (!t) { i++; continue; }
      if (t.startsWith("```")) {
        const buf = []; i++;
        while (i < lines.length && !lines[i].trim().startsWith("```")) buf.push(lines[i++]);
        out.push(`<pre><code>${esc(buf.join("\n"))}</code></pre>`); i++; continue;
      }
      let m;
      if ((m = t.match(/^<details>\s*<summary>(.*)<\/summary>$/))) { out.push(`<details><summary>${esc(m[1])}</summary>`); i++; continue; }
      if (t === "</details>") { out.push("</details>"); i++; continue; }
      if ((m = t.match(/^(#{1,6})\s+(.*)$/))) { out.push(`<h3>${inline(m[2])}</h3>`); i++; continue; }
      if (/^---+$/.test(t)) { out.push("<hr>"); i++; continue; }
      if (t.startsWith(">")) {
        const buf = [];
        while (i < lines.length && lines[i].trim().startsWith(">")) buf.push(lines[i++].trim().replace(/^>\s?/, ""));
        out.push(`<blockquote>${inline(buf.join(" "))}</blockquote>`); continue;
      }
      if (t.startsWith("|") && i + 1 < lines.length && /^\|?\s*:?-{2,}/.test(lines[i + 1].trim())) {
        const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim()));
        let html = "<table><thead><tr>" + cells(t).map((c) => `<th>${c}</th>`).join("") + "</tr></thead><tbody>";
        i += 2;
        while (i < lines.length && lines[i].trim().startsWith("|")) {
          html += "<tr>" + cells(lines[i]).map((c) => `<td>${c}</td>`).join("") + "</tr>"; i++;
        }
        out.push(html + "</tbody></table>"); continue;
      }
      const buf = [];
      do {
        const raw = lines[i++];
        buf.push(inline(raw.trim()) + (/\s{2,}$/.test(raw) ? "<br>" : ""));
      } while (i < lines.length && lines[i].trim() && !/^(\s*[-*] |#|>|\||```|<details|<\/details|<summary|---)/.test(lines[i]));
      out.push(`<p>${buf.join(" ")}</p>`);
    }
    closeLists(0);
    return out.join("\n");
  }

  // ------------------------------------------------------------------ rendering
  function addMessage(role, html, isHtml) {
    $("welcome").hidden = true;
    const turn = document.createElement("div");
    turn.className = `turn ${role}`;
    const label = document.createElement("div");
    label.className = "section-label";
    label.textContent = role === "user" ? "You" : "Assistant";
    const div = document.createElement("div");
    div.className = `msg ${role}`;
    if (isHtml) div.innerHTML = html; else div.textContent = html;
    turn.append(label, div);
    $("chat").appendChild(turn);
    $("chat").scrollTop = $("chat").scrollHeight;
    return div;
  }

  function renderAnswer(div, res) {
    div.innerHTML = markdown(res.answer);
    const meta = document.createElement("div");
    meta.className = "meta";
    const mode = res.mode === "structured" ? "structured answer"
      : res.mode.replace(/^llm:/, "model: ").replace(/^agent:/, "agent: ");
    meta.innerHTML = `<span>${esc(mode)}</span><span>${esc(res.intent)}</span><span>${res.elapsedMs} ms</span>`;
    if (res.llmError) meta.innerHTML += `<span class="error" title="${esc(res.llmError)}">model unavailable, showing structured answer</span>`;
    if (res.agentFallback) meta.innerHTML += `<span class="error" title="${esc(res.agentFallback)}">${esc(fallbackReason(res.agentFallback, res.elapsedMs))}, showing the rule answer</span>`;
    if (res.toolCalls && res.toolCalls.length) {
      const trace = res.toolCalls.map((c) => `${c.ok ? "" : "✗ "}${c.tool}(${JSON.stringify(c.arguments)})`).join(" → ");
      meta.innerHTML += `<span class="tools" title="${esc(trace)}">tools: ${esc(res.toolCalls.map((c) => c.tool).join(" → "))}</span>`;
    }
    const btn = document.createElement("button");
    btn.textContent = "evidence";
    btn.onclick = () => {
      let pre = div.querySelector("pre.evidence");
      if (pre) { pre.remove(); return; }
      pre = document.createElement("pre");
      pre.className = "evidence";
      pre.textContent = JSON.stringify(res.evidence, null, 2);
      div.appendChild(pre);
    };
    meta.appendChild(btn);
    div.appendChild(meta);
  }

  async function ask(text) {
    text = (text || "").trim();
    if (!text || state.busy) return;
    state.busy = true;
    $("send").disabled = true;
    addMessage("user", text, false);
    const pending = addMessage("bot", '<span class="typing">Looking up advisories, paths and fixes…</span>', true);
    const body = {
      message: text,
      history: state.history.slice(-6),
      my_tools: state.myTools,
      snapshot: $("snapshotSelect").value || null,
    };
    const mode = $("modeSelect").value;
    let turn = null;
    if (mode === "agent" && state.meta && state.meta.agentDeadline > 0) {
      // AGENT_DEADLINE is set: show "Looking up…" for up to that many seconds. If the agent has not
      // answered by then, show the rule answer, keep the agent running and swap its answer in later.
      let done = false, ruleShown = false, note = null;
      const unlock = () => { state.busy = false; $("send").disabled = false; };
      const timer = setTimeout(async () => {
        try {
          const rule = await api("/api/chat", { ...body, mode: "structured" });
          if (done) return;
          renderAnswer(pending, rule);
          ruleShown = true;
          turn = { role: "assistant", content: rule.answer.slice(0, 4000) };
          state.history.push({ role: "user", content: text }, turn);
          note = document.createElement("div");
          note.className = "meta typing";
          note.textContent = "Rule answer shown; the model's answer is still coming…";
          pending.appendChild(note);
          unlock();
        } catch (err) { /* keep waiting for the agent */ }
        $("chat").scrollTop = $("chat").scrollHeight;
      }, state.meta.agentDeadline * 1000);
      try {
        const res = await api("/api/chat", { ...body, mode });
        done = true;
        clearTimeout(timer);
        if (ruleShown && res.agentFallback) {
          fallbackTag(note, res.agentFallback, res.elapsedMs);   // keep the rule answer already shown
        } else {
          renderAnswer(pending, res);
          if (ruleShown) {
            const tag = document.createElement("div");
            tag.className = "meta";
            tag.innerHTML = `<span class="tag">updated with the model's answer after ${Math.round(res.elapsedMs / 1000)}s</span>`;
            pending.appendChild(tag);
            turn.content = res.answer.slice(0, 4000);
          } else {
            state.history.push({ role: "user", content: text }, { role: "assistant", content: res.answer.slice(0, 4000) });
          }
        }
      } catch (err) {
        done = true;
        clearTimeout(timer);
        if (ruleShown) fallbackTag(note, err.message);
        else pending.innerHTML = `<span class="error">Request failed: ${esc(err.message)}</span>`;
      } finally {
        unlock();
        $("chat").scrollTop = $("chat").scrollHeight;
      }
      return;
    }
    try {
      // The data lookup takes well under a second; a local model can take minutes. Show the
      // structured answer at once, then swap in the model's plain-language version when it arrives.
      const res = await api("/api/chat", { ...body, mode: "structured" });
      renderAnswer(pending, res);
      turn = { role: "assistant", content: res.answer.slice(0, 4000) };
      state.history.push({ role: "user", content: text }, turn);
    } catch (err) {
      pending.innerHTML = `<span class="error">Request failed: ${esc(err.message)}</span>`;
    } finally {
      state.busy = false;
      $("send").disabled = false;
      $("chat").scrollTop = $("chat").scrollHeight;
    }
    if (!turn || mode === "structured") return;
    const note = document.createElement("div");
    note.className = "meta typing";
    note.textContent = mode === "agent"
      ? "Agent is choosing and running lookups…"
      : "Language model is rewriting this in plain language…";
    pending.appendChild(note);
    try {
      const res = await api("/api/chat", { ...body, mode });
      // Reliability first: the database answer above is complete and verified, so a slow or unsure
      // agent is shown as a small neutral tag, not a red error. The reason stays visible.
      if (res.agentFallback) { fallbackTag(note, res.agentFallback, res.elapsedMs); return; }
      if (res.llmError) { fallbackTag(note, res.llmError, res.elapsedMs); return; }
      renderAnswer(pending, res);
      turn.content = res.answer.slice(0, 4000);
    } catch (err) {
      fallbackTag(note, err.message);
    } finally {
      $("chat").scrollTop = $("chat").scrollHeight;
    }
  }

  // ------------------------------------------------------------------ settings
  function renderTools() {
    const box = $("myTools");
    box.innerHTML = "";
    Object.entries(state.myTools).forEach(([app, ver]) => {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = ver ? `${app}@${ver}` : app;
      const x = document.createElement("button");
      x.type = "button";
      x.textContent = "×";
      x.setAttribute("aria-label", `Remove ${app}`);
      x.onclick = () => { delete state.myTools[app]; renderTools(); };
      chip.appendChild(x);
      box.appendChild(chip);
    });
    const n = Object.keys(state.myTools).length;
    $("toggleSettings").textContent = n ? `My tools (${n}) ▾` : "My tools ▾";
  }

  function fillVersions() {
    const app = state.meta.applications.find((a) => a.name === $("appSelect").value);
    const sel = $("versionSelect");
    sel.innerHTML = '<option value="">any version</option>';
    const seen = new Set();
    Object.entries(app ? app.versions : {}).forEach(([snap, ver]) => {
      if (seen.has(ver)) return;
      seen.add(ver);
      sel.add(new Option(`${ver} (${snap})`, ver));
    });
  }

  function setupSettings(meta) {
    const appSel = $("appSelect");
    meta.applications.forEach((a) => appSel.add(new Option(a.name, a.name)));
    appSel.onchange = fillVersions;
    fillVersions();
    $("addTool").onclick = (e) => {
      e.preventDefault();
      state.myTools[appSel.value] = $("versionSelect").value || null;
      renderTools();
    };
    const snapSel = $("snapshotSelect");
    snapSel.add(new Option(`default (${meta.defaultSnapshot})`, ""));
    meta.snapshots.forEach((s) => snapSel.add(new Option(`${s.label} · ${s.as_of_date}`, s.label)));
    $("toggleSettings").onclick = () => {
      const panel = $("settings");
      panel.hidden = !panel.hidden;
      $("toggleSettings").setAttribute("aria-expanded", String(!panel.hidden));
    };
    if (meta.llm === "none") { $("modeSelect").value = "structured"; $("modeSelect").disabled = true; }
    if (["agent", "rewrite", "structured"].includes(params.get("mode"))) $("modeSelect").value = params.get("mode");
    // One suggested question stays above the input box for the whole conversation. It comes from
    // the latest data update (its top new alert); without alerts, fall back to the first fixed example.
    const quick = $("quick");
    const upd = meta.latestUpdate || {};
    const head = document.createElement("div");
    head.className = "quick-head";
    const label = document.createElement("span");
    label.className = "section-label";
    label.textContent = "You might ask";
    head.appendChild(label);
    quick.appendChild(head);
    let suggested = (upd.questions || []).slice(0, 1);
    if (suggested.length) {
      const note = document.createElement("span");
      note.className = "quick-note";
      note.textContent = `week ${upd.snapshot} · ${upd.alertCount} new alerts · latest ${upd.latestAlertDate || upd.asOfDate}`;
      head.appendChild(note);
    } else {
      suggested = [meta.examples[0]].filter(Boolean);
    }
    suggested.forEach((q) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = q;
      b.onclick = () => ask(q);
      quick.appendChild(b);
    });
    const ex = $("examples");
    meta.examples.forEach((q) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = q;
      b.onclick = () => ask(q);
      ex.appendChild(b);
    });
  }

  // Questions passed in the URL, e.g. from a Tableau URL action:
  //   ?app=vite&version=5.4.9&osv=GHSA-67mh-4wv8-2f99   or   ?q=free+text
  function questionFromUrl() {
    const app = params.get("app");
    const version = params.get("version");
    const osv = params.get("osv");
    const snapshot = params.get("snapshot");
    if (snapshot) $("snapshotSelect").value = snapshot;
    if (app) { state.myTools[app] = version || null; renderTools(); }
    if (params.get("q")) return params.get("q");
    const tool = app ? `${app}${version ? " " + version : ""}` : "";
    if (osv && tool) return `My project uses ${tool}. Does ${osv} affect me?`;
    if (osv) return `What does ${osv} mean for the tracked tools?`;
    if (tool) return `Which advisories affect ${tool}?`;
    return null;
  }

  // ------------------------------------------------------------------ boot
  const input = $("input");
  input.addEventListener("input", () => { input.style.height = "auto"; input.style.height = `${input.scrollHeight}px`; });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("composer").requestSubmit(); }
  });
  $("composer").addEventListener("submit", (e) => { e.preventDefault(); const t = input.value; input.value = ""; input.style.height = "auto"; ask(t); });

  api("/api/meta").then((meta) => {
    state.meta = meta;
    $("status").textContent = `${meta.applications.length} tools · ${meta.snapshots.length} snapshots · ` +
      (meta.llm === "none" ? "structured answers" : meta.llm.replace(/^[^:]+:/, ""));
    setupSettings(meta);
    const q = questionFromUrl();
    if (q) ask(q);
  }).catch((err) => { $("status").textContent = `Could not load data: ${err.message}`; });
})();

// The structured answer stays as the final answer when the model is slow or unavailable;
// this says why, briefly, with the full reason in the tooltip.
function fallbackReason(detail, elapsedMs) {
  const secs = elapsedMs ? ` after ${Math.round(elapsedMs / 1000)}s` : "";
  if (/timed out|took longer|timeout|deadline/i.test(detail || "")) return `agent timed out${secs}`;
  if (/not grounded|no tool returned|ids or versions/i.test(detail || "")) {
    // name what the check rejected, so the reason is visible without opening the server log
    const items = ((detail || "").split("no tool returned:")[1] || "").trim();
    const shown = items.length > 80 ? items.slice(0, 80) + "…" : items;
    return shown ? `model answer rejected: it mentions ${shown}, which is not in our data`
                 : "model answer rejected: it mentions facts that are not in our data";
  }
  if (/without looking|empty answer/i.test(detail || "")) return "agent gave no usable answer";
  if (/no language model|unreachable|connect/i.test(detail || "")) return "model unavailable";
  return "agent skipped";
}

function fallbackTag(note, detail, elapsedMs) {
  const why = fallbackReason(detail, elapsedMs);
  note.className = "meta";
  note.innerHTML = `<span class="tag">${esc(why)}</span> showing the structured answer above (from the database)`;
  note.title = detail || "";
}
