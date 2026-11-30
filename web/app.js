const $ = s => document.querySelector(s);
const state = {
  q: "", folder: "", site: "", source: "", offset: 0, limit: 40, total: 0,
  items: [], selectedId: null, loading: false, ctrl: null, detailSeq: 0,
  batch: false, sel: new Set(), lastIdx: -1, moveOp: "move", moveKind: "bookmark", movePaths: [],
  group: 0, refreshSeq: 0
};
let STATS = null, CURRENT = null;
/* 目录树展开过的路径（刷新后原样恢复），以及续期序号用于丢弃过期的刷新结果 */
const TREE_OPEN = new Set();

const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = n => (n == null ? "—" : n.toLocaleString("en-US"));
const ICON = {
  chev: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 5.5l7 6.5-7 6.5"/></svg>`,
  go: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 5h5v5"/><path d="M19 5L9 15"/><path d="M19 14v5H5V5h5" opacity=".55"/></svg>`,
  check: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 12.5l5 5L20 7"/></svg>`,
  find: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="M20 20l-4.5-4.5"/></svg>`,
  open: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 5h5v5"/><path d="M19 5L9 15"/></svg>`,
  link: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7 0l2-2a5 5 0 0 0-7-7l-1 1"/><path d="M14 11a5 5 0 0 0-7 0l-2 2a5 5 0 0 0 7 7l1-1"/></svg>`,
  info: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 8h.01"/></svg>`,
  move: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7.5V19h16"/><path d="M3 7.5h6l2 2h8V4H9"/><path d="M11 14h7"/><path d="M15 11l3 3-3 3"/></svg>`,
  copy: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="8" y="8" width="11" height="11" rx="2"/><path d="M5 15V5h10"/></svg>`,
  merge: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 6h6l4 6 4-6h4"/><path d="M4 18h6l4-6"/><path d="M18 18l3-3-3-3"/></svg>`,
  dissolve: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v6"/><path d="M9 6l3 3 3-3"/><path d="M4 13h6l2 3 2-3h6"/><path d="M4 17h16"/></svg>`,
  plus: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 5v14"/><path d="M5 12h14"/></svg>`,
  edit: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/><path d="m15 5 4 4"/></svg>`,
  trash: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 6.5h16"/><path d="M9 6.5V4h6v2.5"/><path d="M6.5 6.5l.8 13h9.4l.8-13"/></svg>`,
  download: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12"/><path d="M7.5 10.5L12 15l4.5-4.5"/><path d="M4 17v3h16v-3"/></svg>`,
  same: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a15 15 0 0 1 0 18a15 15 0 0 1 0-18"/></svg>`,
  select: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="2.5"/><path d="M8.5 12.2l2.4 2.4 4.6-4.8"/></svg>`
};
function terms() {
  return state.q.split(/\s+/).filter(Boolean).filter(t => !/^(folder:|site:|source:|#)/i.test(t)
    && t.toUpperCase() !== "OR" && t !== "|");
}
function hi(text) {
  const raw = esc(text || "");
  const ts = terms().map(t => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).filter(Boolean);
  if (!ts.length) return raw;
  try { return raw.replace(new RegExp("(" + ts.join("|") + ")", "gi"), "<mark>$1</mark>"); } catch (e) { return raw; }
}
async function api(path, params) {
  const qs = new URLSearchParams(params || {}).toString();
  const r = await fetch(path + (qs ? ("?" + qs) : ""));
  return r.json();
}
async function apiPost(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  return r.json();
}

/* ---------------- 主题 ---------------- */
function themeMode() { try { return localStorage.getItem("bmx-theme") || "system"; } catch (e) { return "system"; } }
function applyTheme(mode, save = true) {
  const dark = mode === "dark" || (mode === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  if (save) { try { localStorage.setItem("bmx-theme", mode); } catch (e) { } }
  document.querySelectorAll("#themeSeg button").forEach(b =>
    b.setAttribute("aria-pressed", b.dataset.mode === mode ? "true" : "false"));
}
document.querySelectorAll("#themeSeg button").forEach(b => {
  b.onclick = () => { applyTheme(b.dataset.mode); };
});
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { if (themeMode() === "system") applyTheme("system"); });

/* ---------------- 设置浮层 ---------------- */
const settings = $("#settings");
$("#gearBtn").onclick = e => { e.stopPropagation(); settings.classList.toggle("show"); };
document.addEventListener("click", e => { if (!settings.contains(e.target) && e.target.id !== "gearBtn") settings.classList.remove("show"); });
settings.addEventListener("click", e => e.stopPropagation());

/* ---------------- 搜索 ---------------- */
let timer = null;
function schedule() { clearTimeout(timer); timer = setTimeout(() => run(true), 120); }

async function run(reset, opt) {
  opt = opt || {};
  if (state.ctrl) state.ctrl.abort();
  const ctrl = state.ctrl = new AbortController();
  const offset = reset ? 0 : state.items.length;
  const keepId = reset && opt.keepSel ? state.selectedId : null;   // 刷新时别把选中项弄丢
  const keepScroll = opt.keepScroll ? $("#list").scrollTop : 0;
  state.loading = true;
  if (reset && !opt.keepSel) state.selectedId = null;
  try {
    const res = await fetch("/api/search?" + new URLSearchParams({
      q: state.q, folder: state.folder, site: state.site, source: state.source,
      group: state.group, limit: state.limit, offset
    }), { signal: ctrl.signal }).then(r => r.json());
    state.total = res.total;
    if (reset) {
      state.items = res.items;
      if (state.batch) state.sel.clear();
      renderList();
      if (state.batch) renderBatchBar();
      if (!state.batch) {
        if (keepId && state.items.some(i => i.id === keepId)) { state.selectedId = keepId; paintSel(); }
        else if (state.items.length) select(state.items[0].id, true);
        else { state.selectedId = null; renderInspectorEmpty(); }
      }
    } else {
      const seen = new Set(state.items.map(i => i.id));
      const add = res.items.filter(i => !seen.has(i.id));
      state.items = state.items.concat(add);
      appendList(add);
    }
    $("#count").textContent = fmt(res.total);
    $("#ms").textContent = res.took_ms + " ms";
    renderMore(); syncHead();
    if (keepScroll) $("#list").scrollTop = keepScroll;
  } catch (e) { if (e.name !== "AbortError") console.error(e); }
  finally { state.loading = false; }
}

function siteTile(host) {
  const h = String(host || "").replace(/^www\./, "");
  const ch = (h.match(/[a-z0-9]/i) || ["?"])[0].toUpperCase();
  let hash = 0;
  for (let i = 0; i < h.length; i++) hash = (hash * 31 + h.charCodeAt(i)) >>> 0;
  const hue = hash % 360;
  return `<span class="site-tile" style="background:hsl(${hue} 34% 42%)" aria-hidden="true">${esc(ch)}</span>`;
}
function rowHTML(it) {
  const tail = it.folder ? it.folder.split(" / ").slice(-2).join(" / ") : "";
  return `<div class="row" data-id="${it.id}" data-url="${esc(it.url)}" draggable="true">
    <span class="chk">${ICON.check}</span>
    ${siteTile(it.host)}
    <div class="r-main">
      <div class="r-title">${hi(it.title)}</div>
      <div class="r-meta">
        <span class="r-host">${esc(it.host)}</span>
        ${tail ? `<span class="dot">·</span><span class="r-folder" title="${esc(it.folder)}">${hi(tail)}</span>` : ""}
        ${it.date ? `<span class="dot">·</span><span class="r-date">${esc(it.date)}</span>` : ""}
      </div>
    </div>
    <button class="r-edit" title="编辑书签" aria-label="编辑书签">${ICON.edit}</button>
  </div>`;
}
function renderList() {
  const box = $("#list");
  if (!state.items.length) {
    const filtered = state.q || state.folder || state.site || state.source || state.group;
    box.innerHTML = `<div class="empty">
      <h3>没有匹配的书签</h3>
      <p>换一组关键词，或清除目录 / 分组筛选。</p>
      <div class="empty-actions">
        ${filtered ? `<button class="btn primary2" id="emptyReset">清除筛选</button>` : ""}
        <button class="btn" id="emptyImport">导入书签</button>
      </div></div>`;
    const resetBtn = $("#emptyReset");
    if (resetBtn) resetBtn.onclick = resetFilters;
    $("#emptyImport").onclick = openImport;
    return;
  }
  box.innerHTML = state.items.map(rowHTML).join("");
  paintSel();
}
function appendList(items) {
  if (!items.length) return;
  $("#list").insertAdjacentHTML("beforeend", items.map(rowHTML).join(""));
  paintSel();
}
function renderMore() {
  const el = $("#stLoad"); if (!el) return;
  if (state.batch || !state.items.length) { el.hidden = true; return; }
  const more = state.items.length < state.total;
  el.hidden = false;
  el.textContent = more
    ? `已显示 ${fmt(state.items.length)} / ${fmt(state.total)} · 继续加载`
    : `已全部显示 ${fmt(state.total)} 条`;
  el.classList.toggle("more", more);
}
function syncHead() {
  $("#expFolder").hidden = !state.folder;
  const parts = [];
  if (state.q) parts.push(`搜索 “${state.q}”`);
  if (state.group) {
    const g = GROUPS.find(x => x.id === state.group);
    parts.push("分组 " + (g ? g.name : ""));
  }
  if (state.folder) parts.push(state.folder);
  if (state.site) parts.push("站点 " + state.site);
  if (state.source) parts.push("来源 " + state.source);
  const stMid = $("#stMid");
  if (stMid) stMid.textContent = parts.length ? parts.join(" · ") : "全部书签";
}
function paintSel() {
  document.querySelectorAll(".row").forEach(r => {
    r.classList.toggle("sel", +r.dataset.id === state.selectedId || state.sel.has(+r.dataset.id));
  });
}

/* ---------------- 选择 & 详情 ---------------- */
function markSelected() {
  document.querySelectorAll(".row").forEach(r => {
    r.classList.toggle("sel", +r.dataset.id === state.selectedId || state.sel.has(+r.dataset.id));
  });
  const el = document.querySelector(".row.sel");
  if (el && !state.batch) el.scrollIntoView({ block: "nearest" });
}
async function select(id, fetchDetail = true) {
  if (state.batch) { return; }
  if (id === state.selectedId && fetchDetail) return;
  state.selectedId = id;
  markSelected();
  if (window.matchMedia("(max-width:1080px)").matches) $("#insp").classList.add("open");
  if (!fetchDetail) return;
  const seq = ++state.detailSeq;
  const d = await api("/api/bookmark/" + id);
  if (seq !== state.detailSeq) return;
  CURRENT = d;
  renderInspector(d);
  loadRelated(d);
}

function renderInspector(d) {
  if (!d || !d.id) { renderInspectorEmpty(); return; }
  const trail = (d.folders && d.folders.length) ? d.folders : (d.folder ? [d.folder] : []);
  const dup = (d.seen || trail.length || 0) > 1;
  const trailHTML = trail.map(p => {
    const parts = p.split(" / ");
    return `<button class="tchip" data-path="${esc(p)}" title="${esc(p)} · 点击跳到该目录">${esc(parts[parts.length - 1])}${dup ? `<b class="tx" data-rm="${esc(p)}" title="从该目录移除">×</b>` : ""}</button>`;
  }).join("");
  const tab = state.detailTab || "info";
  const tabTitle = tab === "rel" ? "同站条目" : tab === "sim" ? "相近网站" : "条目";
  $("#insp").innerHTML = `
    <div class="insp-head"><span id="inspTabTitle">${tabTitle}</span><span class="id">#${d.id}</span>
      <button class="insp-close" id="inspClose" title="关闭">✕</button></div>
    <div class="itabs">
      <button data-tab="info" class="${tab === "info" ? "on" : ""}">详情</button>
      <button data-tab="rel" class="${tab === "rel" ? "on" : ""}">同站</button>
      <button data-tab="sim" class="${tab === "sim" ? "on" : ""}">相近</button>
    </div>
    <div class="insp-scroll" id="inspInfo" ${tab !== "info" ? "hidden" : ""}>
      <div class="kicker"><span>${esc(d.date || "未记录日期")}</span><span>·</span><span>${esc(d.source || "未知来源")}</span></div>
      <h1 class="i-title">${esc(d.title || d.host || d.url)}</h1>
      <div class="urlrow"><span class="u" title="${esc(d.url)}">${esc(d.url)}</span>
        <button class="copy" id="copyBtn">复制</button></div>
      <div class="iact">
        <a class="primary" href="${esc(d.url)}" target="_blank" rel="noreferrer">打开页面 ${ICON.go}</a>
        <button class="ghost" id="editBtn">编辑 ${ICON.edit}</button>
        <button class="ghost del" id="delBtn">删除 ${ICON.trash}</button>
      </div>
      <div class="kv">
        <div class="k"><span class="lab">站点</span><span class="val">${esc(d.host)}</span></div>
        <div class="k"><span class="lab">目录</span><span class="val"><div class="trail">${trailHTML || "<span class='tchip'>未归档</span>"}</div></span></div>
        <div class="k"><span class="lab">来源</span><span class="val">${esc(d.source || "—")}</span></div>
        <div class="k"><span class="lab">收录</span><span class="val">${dup
      ? `在 ${d.seen || trail.length} 个目录出现`
      : "唯一收录"}</span></div>
      </div>
      ${d.description ? `<div class="desc">${esc(d.description)}</div>` : ""}
    </div>
    <div class="insp-scroll" id="inspRel" ${tab !== "rel" ? "hidden" : ""}>
      <div class="rel"><h3>同站其他条目</h3><div id="relList"><span style="font-size:12px;color:var(--faint)">读取中…</span></div></div>
    </div>
    <div class="insp-scroll" id="inspSim" ${tab !== "sim" ? "hidden" : ""}>
      <div class="simwrap">
        <div class="simhead">相近网站<span class="simhint">按相似度排序</span></div>
        <div class="simlist" id="simList"><div class="simnote">切换到此标签时加载</div></div>
        <div class="simfoot">数据来自 <a href="https://www.topsimilarsites.com/" target="_blank" rel="noreferrer">Top Similar Sites</a></div>
      </div>
    </div>`;
  $("#editBtn").onclick = () => openEditor(d);
  $("#delBtn").onclick = () => askDelete([d.id]);
  document.querySelectorAll("#insp .tchip .tx").forEach(b => {
    b.onclick = async ev => { ev.stopPropagation(); await removeFromFolder(d.id, b.dataset.rm); };
  });
  document.querySelectorAll("#insp .tchip[data-path]").forEach(c => {
    c.onclick = () => jumpToFolder(c.dataset.path);
  });
  $("#inspClose").onclick = () => $("#insp").classList.remove("open");
  document.querySelectorAll("#insp .itabs button").forEach(b => {
    b.onclick = () => setInspTab(b.dataset.tab);
  });
  if (tab === "sim") loadSimilar(d.host);
  $("#copyBtn").onclick = async () => {
    try { await navigator.clipboard.writeText(d.url); $("#copyBtn").textContent = "已复制"; }
    catch (e) { $("#copyBtn").textContent = "复制失败"; }
    setTimeout(() => { const b = $("#copyBtn"); if (b) b.textContent = "复制"; }, 1200);
  };
}
function setInspTab(t) {
  state.detailTab = t;
  document.querySelectorAll("#insp .itabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === t));
  const info = $("#inspInfo"), rel = $("#inspRel"), sim = $("#inspSim");
  if (info) info.hidden = t !== "info";
  if (rel) rel.hidden = t !== "rel";
  if (sim) sim.hidden = t !== "sim";
  const title = $("#inspTabTitle");
  if (title) title.textContent = t === "rel" ? "同站条目" : t === "sim" ? "相近网站" : "条目";
  if (t === "sim" && CURRENT) loadSimilar(CURRENT.host);
}

/* ---------------- 相近网站 ---------------- */
const SIM = { host: null, data: null, error: null, note: null };
async function loadSimilar(host) {
  const box = $("#simList"); if (!box) return;
  if (SIM.host === host && SIM.data) { renderSimilar(); return; }
  SIM.host = host; SIM.data = null; SIM.error = null; SIM.note = null;
  box.innerHTML = `<div class="simnote">正在查找相近网站…</div>`;
  try {
    const res = await api("/api/similar", { host, limit: 18 });
    if (SIM.host !== host) return;
    SIM.data = res.items || [];
    SIM.error = res.error || null;
    SIM.note = res.note || null;
  } catch (e) {
    SIM.data = []; SIM.error = "请求失败，请稍后重试";
  }
  renderSimilar();
}
function renderSimilar() {
  const box = $("#simList"); if (!box) return;
  if (!SIM.data || !SIM.data.length) {
    box.innerHTML = `<div class="simnote">${esc(SIM.error || SIM.note || "没有找到相近站点")}</div>`;
    return;
  }
  box.innerHTML = SIM.data.map((s, i) => `
    <a class="simitem" href="${esc(s.url)}" target="_blank" rel="noreferrer"
       title="${esc(s.domain)}${s.title ? " · " + esc(s.title) : ""}">
      <span class="simrank">${String(i + 1).padStart(2, "0")}</span>
      <div class="simmain">
        <div class="simdom">${esc(s.domain)}</div>
        <div class="simtitle">${esc(s.why || s.description || s.title || "")}</div>
      </div>
      ${s.score != null ? `<span class="simscore">${Math.round(s.score)}</span>` : ""}
    </a>`).join("");
}

async function loadRelated(d) {
  const res = await api("/api/search", { site: d.host, limit: 24 });
  const list = (res.items || []).filter(x => x.id !== d.id).slice(0, 15);
  const box = $("#relList"); if (!box) return;
  box.innerHTML = list.length ? list.map(x => `<a class="ritem" href="${esc(x.url)}" target="_blank" rel="noreferrer" title="${esc(x.title)}">
      <div class="rt">${esc(x.title)}</div><div class="rh">${esc(x.url)}</div></a>`).join("")
    : `<span style="font-size:11px;color:var(--faint)">这个站点下没有其他条目</span>`;
}

function renderInspectorEmpty() {
  const s = STATS || {};
  $("#insp").innerHTML = `
    <div class="insp-head"><span>概览</span><span class="id">bmx</span>
      <button class="insp-close" id="inspClose" title="关闭">✕</button></div>
    <div class="insp-scroll">
      <div class="insp-empty">
        <div class="ie-num">${fmt(s.bookmarks)}<small>条书签 · ${fmt(s.folders)} 个目录</small></div>
        <div class="ie-note">本地索引，数据不出本机。</div>
        <ol class="steps">
          <li><b>批量导入</b><span>HTML / JSON / ZIP 全量入库，同名目录自动合并</span></li>
          <li><b>检索</b><span>关键词组合查询，支持目录、站点、分组的范围限定</span></li>
          <li><b>分组</b><span>勾选主文件夹建立分组，右键可编辑与导出</span></li>
          <li><b>编辑</b><span>右栏维护标题、网址、目录与描述，AI 经 MCP 同步修改</span></li>
          <li><b>导出</b><span>按分组或目录导出标准书签 HTML</span></li>
        </ol>
      </div>
    </div>`;
  const close = $("#inspClose");
  if (close) close.onclick = () => $("#insp").classList.remove("open");
}

/* ---------------- 编辑条目 ---------------- */
function openEditor(d) {
  if (!d || !d.id) return;
  state.editId = d.id;
  $("#emId").textContent = "#" + d.id;
  $("#emTitle").value = d.title || "";
  $("#emUrl").value = d.url || "";
  const fs = (d.folders && d.folders.length) ? d.folders : (d.folder ? [d.folder] : []);
  $("#emFolders").value = fs.join("\n");
  $("#emDesc").value = d.description || "";
  $("#emHint").textContent = `来源 ${d.source || "—"} · 收录 ${d.date || "—"}`;
  $("#emSave").disabled = false;
  $("#editModal").hidden = false;
  setTimeout(() => { $("#emTitle").focus(); $("#emTitle").select(); }, 40);
}

$("#emSave").onclick = async () => {
  const hint = $("#emHint"), btn = $("#emSave");
  const id = state.editId;
  const title = $("#emTitle").value.trim();
  const url = $("#emUrl").value.trim();
  const desc = $("#emDesc").value.trim();
  const folders = $("#emFolders").value.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
  if (!url) { hint.innerHTML = `<span class="err">网址不能为空</span>`; return; }
  if (!/^(https?|ftp|file|magnet)/i.test(url)) { hint.innerHTML = `<span class="err">网址需要以 http:// 或 https:// 开头</span>`; return; }
  btn.disabled = true; hint.textContent = "保存中…";
  try {
    const res = await apiPost("/api/bookmark-update", { id, title, url, description: desc, folders });
    if (res.error) { hint.innerHTML = `<span class="err">${esc(res.error)}</span>`; return; }
    $("#editModal").hidden = true;
    toast("已保存");
    await refreshAll();
  } catch (e) {
    hint.innerHTML = `<span class="err">保存失败：${esc(e.message || e)}</span>`;
  } finally { btn.disabled = false; }
};
["#emTitle", "#emUrl"].forEach(sel => {
  $(sel).addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); $("#emSave").click(); } });
});

/* ---------------- 筛选 / 目录 ---------------- */
function resetFilters() {
  state.q = ""; state.folder = ""; state.site = ""; state.source = ""; state.group = 0;
  $("#q").value = ""; renderChips(); renderGroups(); markTree(); markSources(); syncHead(); run(true);
}

function setFolder(p) {
  state.folder = (p === state.folder) ? "" : p;
  state.group = 0;
  renderGroups(); renderChips(); markTree(); syncHead(); run(true);
}
function setSite(s) { state.site = (s === state.site) ? "" : s; renderChips(); run(true); }
function setSource(s) { state.source = (s === state.source) ? "" : s; renderChips(); markSources(); run(true); }

/* 从右栏目录标签跳过去：筛选到该目录，并把左栏树展开、滚到它 */
async function jumpToFolder(path) {
  if (!path) return;
  state.folder = path;
  state.group = 0;
  renderGroups(); renderChips(); markTree(); markSources(); syncHead();
  run(true);
  await revealFolder(path);
  if (matchMedia("(max-width:1080px)").matches) $("#insp").classList.remove("open");
}
async function revealFolder(path) {
  let acc = "";
  for (const part of path.split(" / ")) {
    acc = acc ? acc + " / " + part : part;
    await openPath(acc);
  }
  const row = [...document.querySelectorAll("#tree .trow[data-path]")].find(r => r.dataset.path === path);
  if (row) row.scrollIntoView({ block: "nearest" });
}

function renderChips() {
  const box = $("#chips");
  const active = state.folder || state.site || state.source || state.group;
  const bits = [];
  if (active) {
    bits.push(`<span class="lbl">范围</span>`);
    if (state.folder) {
      let acc = "";
      state.folder.split(" / ").forEach((p, i) => {
        acc = acc ? acc + " / " + p : p;
        bits.push(`<span class="chip on" data-folder="${esc(acc)}">${i ? "<span class='x'>/</span>" : ""}${esc(p)}</span>`);
      });
    }
    if (state.group) {
      const g = GROUPS.find(x => x.id === state.group);
      if (g) bits.push(`<span class="chip on" data-group="${g.id}">分组：${esc(g.name)} <span class="n">${fmt(g.count)}</span></span>`);
    }
    if (state.site) bits.push(`<span class="chip on" data-site="${esc(state.site)}">site: ${esc(state.site)}</span>`);
    if (state.source) bits.push(`<span class="chip on" data-source="${esc(state.source)}">source: ${esc(state.source)}</span>`);
    bits.push(`<span class="chip clear" data-clear="1">清除筛选</span>`);
  }
  box.innerHTML = bits.join("");
}
$("#chips").addEventListener("click", e => {
  const c = e.target.closest(".chip"); if (!c) return;
  if (c.dataset.clear) { state.folder = ""; state.site = ""; state.source = ""; state.group = 0; renderGroups(); renderChips(); markTree(); markSources(); syncHead(); run(true); return; }
  if (c.dataset.group !== undefined) { setGroup(+c.dataset.group); return; }
  if (c.dataset.folder !== undefined) setFolder(c.dataset.folder);
  else if (c.dataset.site !== undefined) setSite(c.dataset.site);
  else if (c.dataset.source !== undefined) setSource(c.dataset.source);
});

function leafHTML(f) {
  return `<li class="tnode">
    <div class="trow ${state.folder === f.path ? "on" : ""}" data-path="${esc(f.path)}" draggable="true">
      ${f.has_kids ? `<span class="tw" data-toggle="1">${ICON.chev}</span>` : `<span class="tw"></span>`}
      <span class="nm" title="${esc(f.path)}">${esc(f.name)}</span>
      <span class="n">${fmt(f.count)}</span>
    </div></li>`;
}
async function loadTop() {
  const roots = (await api("/api/folders", { direct: 1, limit: 200 })).folders || [];
  const total = (STATS && STATS.bookmarks) || 0;
  let list = roots, root = "";
  // 全量库几乎都在一个根下（如“收藏夹栏”）时，直接把这一级目录摊平显示
  if (roots.length && roots[0].has_kids && roots[0].count >= total * 0.8) {
    root = roots[0].path;
    const kids = (await api("/api/folders", { prefix: root, direct: 1, limit: 300 })).folders || [];
    list = kids.concat(roots.slice(1));
  }
  $("#tree").innerHTML = list.map(leafHTML).join("");
  $("#nFolders").textContent = STATS ? fmt(STATS.folders) : "";
  // 恢复此前展开的层级（由浅到深，父级先渲染子级才有落点）
  for (const p of [...TREE_OPEN].sort((a, b) => a.split(" / ").length - b.split(" / ").length)) {
    await openPath(p);
  }
}
async function openPath(path) {
  const row = [...document.querySelectorAll("#tree .trow[data-path]")].find(r => r.dataset.path === path);
  if (!row) { TREE_OPEN.delete(path); return; }          // 目录已不存在
  const tw = row.querySelector(".tw");
  if (!tw || !tw.dataset.toggle) { TREE_OPEN.delete(path); return; }
  const li = row.parentElement;
  let kids = li.querySelector(":scope > .tkids");
  if (!kids) {
    const r = await api("/api/folders", { prefix: path, direct: 1, limit: 300 });
    kids = document.createElement("ul"); kids.className = "tkids";
    kids.innerHTML = (r.folders || []).map(leafHTML).join("");
    li.appendChild(kids);
  }
  kids.classList.add("show");
  tw.classList.add("open");
}
async function toggleNode(tw) {
  const row = tw.closest(".trow"), li = row.parentElement, path = row.dataset.path;
  let kids = li.querySelector(":scope > .tkids");
  if (kids) {
    const open = !kids.classList.contains("show");
    kids.classList.toggle("show", open); tw.classList.toggle("open", open);
    if (open) TREE_OPEN.add(path); else TREE_OPEN.delete(path);
    return;
  }
  tw.classList.add("load");
  const r = await api("/api/folders", { prefix: path, direct: 1, limit: 300 });
  kids = document.createElement("ul"); kids.className = "tkids show";
  kids.innerHTML = (r.folders || []).map(leafHTML).join("");
  li.appendChild(kids);
  TREE_OPEN.add(path);
  tw.classList.remove("load"); tw.classList.add("open");
}
function markTree() {
  document.querySelectorAll(".trow[data-path]").forEach(r => r.classList.toggle("on", r.dataset.path === state.folder));
  $("#allBtn").classList.toggle("on", !state.folder && !state.source && !state.site && !state.group);
}
$("#tree").addEventListener("click", e => {
  const row = e.target.closest(".trow");
  const tw = e.target.closest(".tw");
  if (tw && tw.dataset.toggle) { e.stopPropagation(); toggleNode(tw); return; }
  if (row) setFolder(row.dataset.path);
});
$("#allBtn").onclick = resetFilters;

/* ---------------- 分组（工作 / 生活 / 学习…） ---------------- */
let GROUPS = [];

function renderGroups() {
  const box = $("#groups"); if (!box) return;
  box.innerHTML = GROUPS.length ? GROUPS.map(g => `
    <div class="gitem ${state.group === g.id ? "on" : ""}" data-gid="${g.id}"
         title="右键：编辑 / 导出 / 删除 · ${esc(g.folder_count || g.folders.length)} 个目录">
      <span class="nm">${esc(g.name)}</span>
    </div>`).join("")
    : `<div class="ghint">暂无分组 · 点「+」新建</div>`;
}
async function loadGroups() {
  try { GROUPS = (await api("/api/groups")).groups || []; } catch (e) { GROUPS = []; }
  renderGroups();
}
function setGroup(gid) {
  state.group = (state.group === gid) ? 0 : gid;
  renderGroups(); renderChips(); markTree(); run(true);
}
async function toggleFolderGroup(gid, path, on) {
  const mem = (GROUPS.find(g => g.id === gid) || {}).folders || [];
  const want = on === undefined ? !mem.includes(path) : on;
  const r = await apiPost("/api/group-folders", { id: gid, op: want ? "add" : "remove", paths: [path] });
  if (r.error) { toast(r.error); return; }
  GROUPS = r.groups || GROUPS;
  renderGroups();
  toast(`${want ? "已加入" : "已移出"}「${(GROUPS.find(g => g.id === gid) || {}).name || ""}」`);
  if (state.group === gid) run(true);
}
function createGroup(path) { openGroupDialog(0, path ? [path] : []); }

/* ---------------- 分组编辑弹层 ---------------- */
const GM = { gid: 0, picks: new Set(), items: [] };

async function openGroupDialog(gid, prefill) {
  const g = gid ? GROUPS.find(x => x.id === gid) : null;
  GM.gid = gid || 0;
  GM.picks = new Set(g ? g.folders : (prefill || (state.folder ? [state.folder] : [])));
  GM.items = [];
  $("#gmTitle").textContent = g ? "编辑分组" : "新建分组";
  $("#gmName").value = g ? g.name : "";
  $("#gmDelete").hidden = !g;
  $("#gmSearch").value = "";
  $("#gmList").innerHTML = `<div class="gmempty">加载中…</div>`;
  $("#groupModal").hidden = false;
  gmRender();
  await gmLoad("");
  setTimeout(() => $("#gmName").focus(), 40);
}

function gmRender() {
  const box = $("#gmList");
  box.innerHTML = GM.items.length ? GM.items.map(f => {
    const on = GM.picks.has(f.path);
    const parent = f.path.includes(" / ") ? f.path.slice(0, f.path.lastIndexOf(" / ")) : "";
    return `<div class="gmrow ${on ? "on" : ""}" data-path="${esc(f.path)}">
      <span class="ck">${on ? "✓" : ""}</span>
      <span class="nm" title="${esc(f.path)}">${esc(f.name)}</span>
      <span class="sub" title="${esc(parent)}">${esc(parent)}</span>
      <span class="n">${fmt(f.count)}</span>
    </div>`;
  }).join("") : `<div class="gmempty">没有匹配的目录</div>`;
  $("#gmPicked").innerHTML = [...GM.picks].map(p =>
    `<span class="gmchip" data-path="${esc(p)}"><span class="t" title="${esc(p)}">${esc(p)}</span><b>×</b></span>`
  ).join("") || `<span class="gmempty">还没选目录，在下面勾选即可</span>`;
}

async function gmLoad(q) {
  const r = q ? await api("/api/folders", { q, limit: 120 })
    : await api("/api/folders", { direct: 1, limit: 200 });
  let list = r.folders || [];
  const total = (STATS && STATS.bookmarks) || 0;
  // 全库几乎都堆在一个根下时，直接摊到它的下一级
  if (!q && list.length && list[0].has_kids && list[0].count >= total * 0.8) {
    const kids = (await api("/api/folders", { prefix: list[0].path, direct: 1, limit: 300 })).folders || [];
    list = kids.concat(list.slice(1));
  }
  GM.items = list;
  gmRender();
}

$("#gmList").addEventListener("click", e => {
  const row = e.target.closest(".gmrow"); if (!row) return;
  const p = row.dataset.path;
  if (GM.picks.has(p)) GM.picks.delete(p); else GM.picks.add(p);
  gmRender();
});
$("#gmPicked").addEventListener("click", e => {
  const chip = e.target.closest(".gmchip"); if (!chip) return;
  GM.picks.delete(chip.dataset.path);
  gmRender();
});
let gmTimer = 0;
$("#gmSearch").addEventListener("input", e => {
  const q = e.target.value.trim();
  clearTimeout(gmTimer);
  gmTimer = setTimeout(() => gmLoad(q), 260);
});
$("#gmSave").onclick = async () => {
  const name = $("#gmName").value.trim();
  if (!name) { toast("分组名不能为空"); return; }
  const btn = $("#gmSave"); btn.disabled = true;
  const creating = !GM.gid;
  try {
    const r = await apiPost("/api/group-save", { id: GM.gid || 0, name, note: "" });
    if (r.error) { toast(r.error); return; }
    const gid = r.id || GM.gid;
    const s = await apiPost("/api/group-folders", { id: gid, op: "set", paths: [...GM.picks] });
    if (s.error) { toast(s.error); return; }
    GROUPS = s.groups || GROUPS;
    if (GM.gid && state.group === GM.gid) state.group = gid;
    if (state.group && !GROUPS.some(x => x.id === state.group)) state.group = 0;
    $("#groupModal").hidden = true;
    renderGroups(); renderChips(); markTree();
    if (state.group) run(true); else loadTop();
    toast(creating ? "分组已创建" : "分组已更新");
  } finally { btn.disabled = false; }
};
$("#gmDelete").onclick = () => {
  const g = GROUPS.find(x => x.id === GM.gid); if (!g) return;
  askAction("删除分组", `「${esc(g.name)}」的目录关联会一起清掉，书签本身不受影响。`, "删除", true, async () => {
    const r = await apiPost("/api/group-delete", { id: g.id });
    GROUPS = r.groups || [];
    if (state.group === g.id) state.group = 0;
    $("#groupModal").hidden = true;
    renderGroups(); renderChips(); run(true);
  });
};

async function exportGroup(gid) {
  const g = GROUPS.find(x => x.id === gid);
  if (!g || !g.count) { toast("这个分组里还没有书签"); return; }
  const r = await fetch("/api/group-export", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id: gid })
  });
  if (!r.ok) {
    let msg = "导出失败";
    try { msg = (await r.json()).error || msg; } catch (e) { }
    toast(msg); return;
  }
  const blob = await r.blob();
  const cd = r.headers.get("Content-Disposition") || "";
  const m = cd.match(/filename\*=UTF-8''([^;]+)/);
  const name = m ? decodeURIComponent(m[1]) : `bmx-${g.name}.html`;
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  toast("已导出 HTML，在浏览器书签管理器里导入即可");
}
$("#groups").addEventListener("click", e => {
  const row = e.target.closest(".gitem"); if (!row) return;
  setGroup(+row.dataset.gid);
});
$("#groups").addEventListener("contextmenu", e => {
  const row = e.target.closest(".gitem"); if (!row) return;
  e.preventDefault(); ctx.hidden = true;
  const gid = +row.dataset.gid;
  const g = GROUPS.find(x => x.id === gid) || {};
  showCtx(e.clientX, e.clientY, [
    { icon: ICON.edit, text: "编辑分组…", key: "E", run: () => openGroupDialog(gid) },
    { icon: ICON.download, text: "导出分组书签", run: () => exportGroup(gid) },
    { sep: true },
    {
      icon: ICON.trash, text: "删除分组", danger: true, run: () => askAction("删除分组",
        `「${esc(g.name)}」的目录关联会一起清掉，书签本身不受影响。`, "删除", true, async () => {
          const r = await apiPost("/api/group-delete", { id: gid });
          GROUPS = r.groups || [];
          if (state.group === gid) state.group = 0;
          renderGroups(); renderChips(); run(true);
        })
    },
  ]);
});
$("#groupNew").onclick = () => createGroup();

function markSources() {
  $("#allBtn").classList.toggle("on", !state.folder && !state.source && !state.site && !state.group);
}

/* ---------------- 列表交互 ---------------- */
$("#list").addEventListener("click", async e => {
  const edit = e.target.closest(".r-edit");
  if (edit) {
    e.stopPropagation();
    const row = edit.closest(".row");
    if (!row || state.batch) return;
    const id = +row.dataset.id;
    await select(id);
    if (CURRENT && CURRENT.id === id) openEditor(CURRENT);
    return;
  }
  const row = e.target.closest(".row"); if (!row) return;
  const id = +row.dataset.id;
  if (state.batch) { toggleSel(id, e.shiftKey); return; }
  select(id);
});
$("#list").addEventListener("dblclick", e => {
  if (e.target.closest(".r-edit")) return;
  const row = e.target.closest(".row");
  if (row && !state.batch) window.open(row.dataset.url, "_blank");
});
$("#list").addEventListener("scroll", () => {
  if (state.loading || state.items.length >= state.total) return;
  const el = $("#list");
  if (el.scrollTop + el.clientHeight > el.scrollHeight - 300) run(false);
});
$("#stLoad").onclick = () => { if (!state.loading && state.items.length < state.total) run(false); };
$("#randBtn").onclick = async () => { const b = await api("/api/random"); if (b && b.url) window.open(b.url, "_blank"); };
$("#expFolder").onclick = () => { window.location = "/api/export?folder=" + encodeURIComponent(state.folder); };

/* ---------------- 批量管理 ---------------- */
function setBatch(on) {
  state.batch = on;
  state.sel.clear();
  state.lastIdx = -1;
  document.body.classList.toggle("batch", on);
  $("#batchbar").classList.toggle("active", on);
  $("#batchBtn").classList.toggle("on", on);
  if (on) state.selectedId = null;
  renderList();
  renderBatchBar();
}
$("#batchBtn").onclick = () => setBatch(!state.batch);
$("#batchExit").onclick = () => setBatch(false);

function toggleSel(id, shift) {
  const idx = state.items.findIndex(i => i.id === id);
  if (shift && state.lastIdx >= 0 && idx >= 0) {
    const [a, b] = [Math.min(state.lastIdx, idx), Math.max(state.lastIdx, idx)];
    const adding = !state.sel.has(id);
    state.items.slice(a, b + 1).forEach(i => adding ? state.sel.add(i.id) : state.sel.delete(i.id));
  } else if (state.sel.has(id)) state.sel.delete(id); else state.sel.add(id);
  state.lastIdx = idx;
  paintSel();
  renderBatchBar();
}
function renderBatchBar() {
  const n = state.sel.size;
  $("#selCount").textContent = fmt(n);
  $("#rmFolder").disabled = !state.folder || !n;
}
$("#selAll").onclick = () => {
  const all = state.items.length;
  if (state.sel.size === all) state.sel.clear();
  else state.items.forEach(i => state.sel.add(i.id));
  paintSel(); renderBatchBar();
};
$("#batchbar").addEventListener("click", e => {
  const op = e.target.closest(".bbtn")?.dataset.op;
  if (op) openMove(op, [...state.sel]);
});
$("#expSel").onclick = () => {
  if (!state.sel.size) return toast("先选择书签");
  window.location = "/api/export?ids=" + [...state.sel].join(",");
};
$("#rmFolder").onclick = async () => {
  if (!state.folder || !state.sel.size) return;
  const res = await apiPost("/api/batch", { op: "remove", ids: [...state.sel], folder: state.folder });
  if (res.error) { toast(res.error); return; }
  toast(`已移出 ${res.ok} 条`);
  setBatch(false); await refreshAll();
};

/* 移动 / 复制：手输路径 + 下拉选目录 + 拖动到目录树 ------------------- */
let FOLDER_LIST = null;      // 全部目录路径，进弹层时懒加载一次
let DRAG = null;             // dragstart 的载荷；dragover 里读不到 dataTransfer

async function folderPaths() {
  if (FOLDER_LIST) return FOLDER_LIST;
  const r = await api("/api/folders", { limit: 20000, all: 1 });
  FOLDER_LIST = (r.folders || []).map(f => f.path).sort((a, b) => a.localeCompare(b, "zh"));
  return FOLDER_LIST;
}
function closeMovePop() {
  const pop = $("#movePop");
  if (pop) pop.hidden = true;
  const btn = $("#moveToggle");
  if (btn) btn.setAttribute("aria-expanded", "false");
}
function renderMovePop() {
  const pop = $("#movePop"); if (!pop || pop.hidden) return;
  const cur = $("#moveInput").value.trim();
  const needle = cur.toLowerCase();
  const skip = state.moveKind === "folder" ? state.movePaths : [];
  const hit = (FOLDER_LIST || []).filter(p => {
    if (skip.some(s => p === s || p.startsWith(s + " / "))) return false;   // 不能搬到自己或子目录
    return !needle || p.toLowerCase().includes(needle);
  });
  const rows = hit.slice(0, 60).map(p => {
    const parts = p.split(" / "), leaf = parts.pop(), parent = parts.join(" / ");
    return `<button type="button" class="combo-row${p === cur ? " on" : ""}" data-v="${esc(p)}">
      <span class="cp">${esc(leaf)}</span><span class="cn">${parent ? esc(parent) : "顶层"}</span></button>`;
  }).join("");
  const top = state.moveKind === "folder"
    ? `<button type="button" class="combo-row" data-v=""><span class="cp">顶层</span><span class="cn">不属于任何上级目录</span></button>`
    : "";
  const more = hit.length > 60
    ? `<div class="combo-more">还有 ${fmt(hit.length - 60)} 个目录，输入关键字缩小范围</div>`
    : "";
  pop.innerHTML = top + (rows || `<div class="combo-empty">没有匹配的目录，可直接输入新路径后确定</div>`) + more;
}
async function openMovePop() {
  const pop = $("#movePop"); if (!pop || !pop.hidden) return;
  pop.innerHTML = `<div class="combo-empty"><span class="spinner"></span>读取目录…</div>`;
  pop.hidden = false; $("#moveToggle").setAttribute("aria-expanded", "true");
  try { await folderPaths(); } catch (e) { FOLDER_LIST = []; }
  renderMovePop();
}
function pickTarget(v) {
  $("#moveInput").value = v || "";
  closeMovePop();
  $("#moveInput").focus();
}

function openMove(op, ids, kind) {
  kind = kind === "folder" ? "folder" : "bookmark";
  state.moveOp = op; state.moveKind = kind; state.movePaths = [];
  closeMovePop();
  const quick = $("#moveQuick"); quick.innerHTML = "";
  if (kind === "folder") {
    const paths = (ids || []).map(String).filter(Boolean);
    if (!paths.length) return toast("先选中目录");
    state.movePaths = paths;
    const leaf = paths[0].split(" / ").pop();
    $("#moveTitle").textContent = paths.length > 1 ? `移动 ${paths.length} 个目录` : `移动目录「${leaf}」`;
    $("#moveLabel").textContent = "移动到";
    $("#moveHint").textContent = "整棵子树（含子目录与书签）一起搬走；目标目录不存在会自动创建。";
    const parent = paths[0].split(" / ").slice(0, -1).join(" / ");
    $("#moveInput").value = parent;
    if (parent) quick.insertAdjacentHTML("beforeend", `<button data-v="${esc(parent)}">上一级</button>`);
    quick.insertAdjacentHTML("beforeend", `<button data-v="">顶层</button>`);
  } else {
    const list = (ids || [...state.sel]).filter(Boolean);
    if (!list.length) return toast("先选择书签");
    state.moveIds = list;
    $("#moveTitle").textContent = `${op === "move" ? "移动" : "复制"} ${fmt(list.length)} 条书签`;
    $("#moveLabel").textContent = "目标目录";
    $("#moveHint").textContent = "目录不存在时会自动创建；也可以把书签直接拖到左侧目录树上。";
    $("#moveInput").value = state.folder || "";
    const parents = (state.folder || "").split(" / ").slice(0, -1);
    if (parents.length) quick.insertAdjacentHTML("beforeend", `<button data-v="${esc(parents.join(" / "))}">上一级</button>`);
    if (state.folder) quick.insertAdjacentHTML("beforeend", `<button data-v="${esc(state.folder)}">当前目录</button>`);
  }
  $("#moveModal").hidden = false;
  setTimeout(() => { $("#moveInput").focus(); openMovePop(); }, 50);
}
$("#moveQuick").addEventListener("click", e => {
  const b = e.target.closest("button"); if (b) pickTarget(b.dataset.v);
});
$("#moveToggle").onclick = e => {
  e.stopPropagation();
  const pop = $("#movePop");
  if (pop.hidden) openMovePop(); else closeMovePop();
};
$("#moveInput").addEventListener("click", () => { if ($("#movePop").hidden) openMovePop(); });
$("#moveInput").addEventListener("input", renderMovePop);
$("#moveInput").addEventListener("keydown", e => {
  if (e.key === "Escape") { closeMovePop(); return; }
  if (e.key !== "Enter") return;
  e.preventDefault();
  const cur = $("#moveInput").value.trim();
  const first = $("#movePop").hidden ? null : $("#movePop .combo-row");
  if (first && !(FOLDER_LIST || []).includes(cur)) { pickTarget(first.dataset.v); return; }
  $("#moveOk").click();
});
$("#movePop").addEventListener("click", e => {
  const b = e.target.closest(".combo-row"); if (b) pickTarget(b.dataset.v);
});
document.addEventListener("click", e => {
  if ($("#moveCombo") && !$("#moveCombo").contains(e.target) && !$("#movePop").contains(e.target)) closeMovePop();
});

$("#moveOk").onclick = async () => {
  const folder = $("#moveInput").value.trim();
  if (state.moveKind === "folder") {
    const paths = state.movePaths.slice();
    if (!paths.length) return;
    let done = 0, last = folder;
    for (const p of paths) {
      if (folder === p || folder.startsWith(p + " / ")) {
        $("#moveHint").innerHTML = `<span class="err">不能把目录搬进它自己或它的子目录</span>`; return;
      }
      const res = await apiPost("/api/folder-op", { op: "move", path: p, target: folder });
      if (res.error) {
        const msg = /未知目录操作/.test(res.error) ? "本地服务还是旧版本，重启 bmx serve 后再试" : res.error;
        $("#moveHint").innerHTML = `<span class="err">${esc(msg)}</span>`; return;
      }
      last = res.path || p; done += 1;
    }
    $("#moveModal").hidden = true;
    state.folder = last;
    remapTreeOpen(paths[0], last);
    toast(`已搬到「${folder.split(" / ").pop() || "最外层"}」`);
    await refreshAll();
    return;
  }
  if (!folder) { $("#moveHint").textContent = "请输入目标目录"; return; }
  const res = await apiPost("/api/batch", { op: state.moveOp, ids: state.moveIds || [], folder });
  if (res.error) { $("#moveHint").innerHTML = `<span class="err">${esc(res.error)}</span>`; return; }
  $("#moveModal").hidden = true;
  toast(`${state.moveOp === "move" ? "已移动" : "已复制"} ${res.ok} 条`);
  setBatch(false); await refreshAll();
};

/* 拖动移动 */
function remapTreeOpen(from, to) {
  if (!from || !to) return;
  for (const p of [...TREE_OPEN]) {
    if (p === from) { TREE_OPEN.delete(p); TREE_OPEN.add(to); }
    else if (p.startsWith(from + " / ")) { TREE_OPEN.delete(p); TREE_OPEN.add(to + p.slice(from.length)); }
  }
}
function startDrag(e, payload) {
  DRAG = payload;
  try {
    e.dataTransfer.setData("application/x-bmx", JSON.stringify(payload));
    e.dataTransfer.setData("text/plain", payload.kind === "folder" ? payload.path : `${payload.ids.length} 条书签`);
    e.dataTransfer.effectAllowed = "move";
  } catch (err) { }
  document.body.classList.add("dragging");
  const dt = $("#dropTop");
  if (dt) dt.hidden = payload.kind !== "folder";
}
function endDrag() {
  DRAG = null;
  document.body.classList.remove("dragging");
  document.querySelectorAll(".trow.drop-in").forEach(r => r.classList.remove("drop-in"));
  const dt = $("#dropTop");
  if (dt) { dt.hidden = true; dt.classList.remove("on"); }
}
function canDropOn(dest) {
  if (!DRAG || !dest) return false;
  if (DRAG.kind !== "folder") return true;
  return dest !== DRAG.path && !dest.startsWith(DRAG.path + " / ");
}
async function moveBookmarksTo(ids, dest) {
  const res = await apiPost("/api/batch", { op: "move", ids, folder: dest });
  if (res.error) return toast(res.error);
  toast(`已移动 ${res.ok} 条到「${dest.split(" / ").pop()}」`);
  setBatch(false); await refreshAll();
}
async function moveFolderTo(path, target) {
  const res = await apiPost("/api/folder-op", { op: "move", path, target });
  if (res.error) {
    // 老版本进程没有 move 这个目录操作，提示重启而不是抛一句天书
    return toast(/未知目录操作/.test(res.error) ? "本地服务还是旧版本，重启 bmx serve 后再试" : res.error);
  }
  const np = res.path || path;
  remapTreeOpen(path, np);
  if (state.folder === path) state.folder = np;
  else if (state.folder.startsWith(path + " / ")) state.folder = np + state.folder.slice(path.length);
  toast(`已搬到「${target ? target.split(" / ").pop() : "最外层"}」`);
  await refreshAll();
}

$("#list").addEventListener("dragstart", e => {
  const row = e.target.closest(".row"); if (!row) return;
  const id = +row.dataset.id;
  const ids = (state.batch && state.sel.has(id)) ? [...state.sel] : [id];
  startDrag(e, { kind: "bookmarks", ids });
});
$("#list").addEventListener("dragend", endDrag);

$("#tree").addEventListener("dragstart", e => {
  const row = e.target.closest(".trow[data-path]"); if (!row) return;
  startDrag(e, { kind: "folder", path: row.dataset.path });
});
$("#tree").addEventListener("dragend", endDrag);

$("#tree").addEventListener("dragover", e => {
  const row = e.target.closest(".trow[data-path]");
  if (!row || !canDropOn(row.dataset.path)) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = "move";
  document.querySelectorAll(".trow.drop-in").forEach(r => { if (r !== row) r.classList.remove("drop-in"); });
  row.classList.add("drop-in");
});
$("#tree").addEventListener("dragleave", e => {
  const row = e.target.closest(".trow[data-path]");
  if (row) row.classList.remove("drop-in");
});
$("#tree").addEventListener("drop", async e => {
  const row = e.target.closest(".trow[data-path]");
  const payload = DRAG;
  e.preventDefault();
  endDrag();
  if (!row || !payload) return;
  const dest = row.dataset.path;
  if (payload.kind === "folder") {
    if (dest === payload.path || dest.startsWith(payload.path + " / ")) return toast("不能把目录搬进自己或子目录");
    await moveFolderTo(payload.path, dest);
  } else {
    await moveBookmarksTo(payload.ids, dest);
  }
});

const dropTop = $("#dropTop");
dropTop.addEventListener("dragover", e => {
  if (!DRAG || DRAG.kind !== "folder") return;
  e.preventDefault();
  e.dataTransfer.dropEffect = "move";
  dropTop.classList.add("on");
});
dropTop.addEventListener("dragleave", () => dropTop.classList.remove("on"));
dropTop.addEventListener("drop", async e => {
  e.preventDefault();
  const payload = DRAG;
  endDrag();
  if (payload && payload.kind === "folder") await moveFolderTo(payload.path, "");
});

/* 删除 */
function askDelete(ids) {
  ids = (ids || [...state.sel]).filter(Boolean);
  if (!ids.length) return toast("先选择书签");
  state.delIds = ids;
  $("#delText").innerHTML = `将删除 <b>${fmt(ids.length)}</b> 条书签记录。<br>只影响本地索引，不会改动浏览器或原始文件。`;
  $("#delModal").hidden = false;
}
$("#delSel").onclick = () => askDelete([...state.sel]);
$("#delOk").onclick = async () => {
  const res = await apiPost("/api/batch", { op: "delete", ids: state.delIds || [] });
  if (res.error) { $("#delText").innerHTML = `<span class="err">${esc(res.error)}</span>`; return; }
  $("#delModal").hidden = true;
  toast(`已删除 ${res.ok} 条`);
  setBatch(false); await refreshAll();
};

/* 去重：把这条书签从某个目录的归属里去掉，其余目录保留 */
async function removeFromFolder(id, folder) {
  if (!id || !folder) return;
  const res = await apiPost("/api/batch", { op: "remove", ids: [id], folder });
  if (res.error) { toast(res.error); return; }
  toast(`已从「${folder.split(" / ").pop()}」移除`);
  await refreshAll();
}

/* 通用确认 / 输入 */
function askAction(title, text, okText, danger, cb) {
  $("#askTitle").textContent = title;
  $("#askText").innerHTML = text;
  const ok = $("#askOk");
  ok.textContent = okText || "确定";
  ok.className = "btn " + (danger ? "danger" : "primary2");
  state.askCb = cb;
  $("#askModal").hidden = false;
}
$("#askOk").onclick = async () => {
  const cb = state.askCb;
  $("#askModal").hidden = true;
  if (cb) await cb();
};
function promptAction(title, label, value, hint, cb, okText = "确定") {
  $("#inputTitle").textContent = title;
  $("#inputLabel").textContent = label;
  $("#inputVal").value = value || "";
  $("#inputHint").textContent = hint || "";
  $("#inputOk").textContent = okText;
  state.inputCb = cb;
  $("#inputModal").hidden = false;
  setTimeout(() => { $("#inputVal").focus(); $("#inputVal").select(); }, 50);
}
$("#inputOk").onclick = async () => {
  const v = $("#inputVal").value.trim();
  if (!v) { $("#inputHint").innerHTML = `<span class="err">不能为空</span>`; return; }
  const err = await state.inputCb(v);
  if (err) { $("#inputHint").innerHTML = `<span class="err">${esc(err)}</span>`; return; }
  $("#inputModal").hidden = true;
};
$("#inputVal").addEventListener("keydown", e => { if (e.key === "Enter") $("#inputOk").click(); });

function copyText(t) {
  navigator.clipboard.writeText(t).then(() => toast("已复制链接")).catch(() => toast("复制失败"));
}

/* 目录级操作 */
async function folderAction(op, path, extra) {
  const res = await apiPost("/api/folder-op", Object.assign({ op, path }, extra || {}));
  if (res.error) return res.error;
  await refreshAll();
  return "";
}
function newSubfolder(path) {
  const leaf = path ? "在「" + path.split(" / ").pop() + "」下" : "";
  promptAction("新建子目录", "目录名", "", leaf + "创建子目录", async name => {
    const full = (path ? path + " / " : "") + name;
    const res = await apiPost("/api/folder-create", { path: full });
    if (res.error) return res.error;
    state.folder = res.path;
    await refreshAll();
    return "";
  }, "创建");
}
function renameFolder(path) {
  const leaf = path.split(" / ").pop();
  promptAction("重命名目录", "新名称", leaf, "只改名称，子目录会一起更新", async name => {
    const res = await apiPost("/api/folder-op", { op: "rename", path, name });
    if (res.error) return res.error;
    state.folder = res.path;
    await refreshAll();
    toast("目录已重命名");
    return "";
  });
}
function mergeFolder(path) {
  const parents = path.split(" / ").slice(0, -1).join(" / ");
  promptAction("合并目录", "目标目录完整路径", parents,
    "「" + path.split(" / ").pop() + "」下所有书签会并入目标目录，源目录结构删除", async target => {
      const res = await apiPost("/api/folder-op", { op: "merge", path, target });
      if (res.error) return res.error;
      state.folder = res.path;
      await refreshAll();
      toast(`已合并 ${res.moved} 条`);
      return "";
    }, "合并");
}
function dissolveFolder(path) {
  const parents = path.split(" / ").slice(0, -1).join(" / ");
  const leaf = path.split(" / ").pop();
  askAction("解散目录",
    `将把「${leaf}」及其子目录中的书签并入${parents ? `「${parents}」` : "未归档"}，并删除这些目录结构。<br>书签本身不会丢失。`,
    "解散", false, async () => {
      const res = await apiPost("/api/folder-op", { op: "dissolve", path });
      if (res.error) { toast(res.error); return; }
      state.folder = parents;
      await refreshAll();
      toast(`已解散，${res.moved} 条书签并入上级`);
    });
}

async function deleteFolder(path) {
  const leaf = path.split(" / ").pop();
  const info = await apiPost("/api/folder-op", { op: "delete-info", path });
  if (info.error) { toast(info.error); return; }
  if (!info.bookmarks && !info.folders) { toast("目录不存在"); return; }
  askAction("删除目录",
    `「${leaf}」及子目录共 <b>${fmt(info.folders)}</b> 个，其中 <b>${fmt(info.bookmarks)}</b> 条书签只在这里，会一并删除；` +
    `${fmt(info.kept)} 条仍属其它目录，只解除该目录归属。`,
    "删除", true, async () => {
      const res = await apiPost("/api/folder-op", { op: "delete", path });
      if (res.error) { toast(res.error); return; }
      if (state.folder && (state.folder === path || state.folder.startsWith(path + " / "))) state.folder = "";
      await refreshAll();
      toast(`已删除 ${fmt(res.folders)} 个目录、${fmt(res.bookmarks)} 条书签`);
    });
}

/* 右键菜单 */
const ctx = $("#ctxmenu");
let CTX_ITEMS = [];
function showCtx(x, y, items) {
  CTX_ITEMS = items;
  ctx.innerHTML = items.map((a, i) => {
    if (a.sep) return `<div class="ctxsep"></div>`;
    if (a.head !== undefined) return a.head ? `<div class="ctxlabel">${esc(a.head)}</div>` : "";
    return `<button class="ctxitem ${a.danger ? "danger" : ""}" data-i="${i}">
      ${a.icon || ""}<span>${esc(a.text)}</span>${a.key ? `<span class="k">${esc(a.key)}</span>` : ""}</button>`;
  }).join("");
  ctx.hidden = false;
  const w = ctx.offsetWidth, h = ctx.offsetHeight;
  ctx.style.left = Math.max(8, Math.min(x, innerWidth - w - 8)) + "px";
  ctx.style.top = Math.max(8, Math.min(y, innerHeight - h - 8)) + "px";
}
ctx.addEventListener("click", e => {
  const b = e.target.closest(".ctxitem"); if (!b) return;
  const a = CTX_ITEMS[+b.dataset.i];
  ctx.hidden = true;
  if (a && a.run) a.run();
});
document.addEventListener("click", e => { if (!ctx.contains(e.target)) ctx.hidden = true; });
document.addEventListener("scroll", () => { ctx.hidden = true; }, true);
window.addEventListener("blur", () => { ctx.hidden = true; });

$("#tree").addEventListener("contextmenu", e => {
  const row = e.target.closest(".trow"); if (!row) return;
  e.preventDefault(); ctx.hidden = true;
  const path = row.dataset.path;
  showCtx(e.clientX, e.clientY, [
    { icon: ICON.select, text: "筛选此目录", key: "↵", run: () => setFolder(path) },
    { icon: ICON.plus, text: "新建子目录…", run: () => newSubfolder(path) },
    { icon: ICON.edit, text: "重命名…", run: () => renameFolder(path) },
    { icon: ICON.move, text: "移动到目录…", run: () => openMove("move", [path], "folder") },
    { sep: true },
    { icon: ICON.merge, text: "合并到…", run: () => mergeFolder(path) },
    { icon: ICON.dissolve, text: "解散（并入上级）", run: () => dissolveFolder(path) },
    { sep: true },
    { icon: ICON.trash, text: "删除目录…", danger: true, run: () => deleteFolder(path) },
    { sep: true },
    ...GROUPS.map(g => ({
      icon: ICON.plus, text: `${g.folders.includes(path) ? "✓ " : ""}${g.name}`,
      run: () => toggleFolderGroup(g.id, path)
    })),
    { icon: ICON.plus, text: "加入新分组…", run: () => createGroup(path) },
    { sep: true },
    { icon: ICON.download, text: "导出此目录", run: () => { location = "/api/export?folder=" + encodeURIComponent(path); } },
  ]);
});

$("#list").addEventListener("contextmenu", e => {
  const row = e.target.closest(".row"); if (!row) return;
  e.preventDefault(); ctx.hidden = true;
  const id = +row.dataset.id, url = row.dataset.url;
  let ids = [id];
  if (state.batch && state.sel.has(id)) ids = [...state.sel];
  let host = "";
  try { host = new URL(url).hostname; } catch (err) { }
  showCtx(e.clientX, e.clientY, [
    { icon: ICON.open, text: "打开页面", key: "↵", run: () => window.open(url, "_blank") },
    { icon: ICON.link, text: "复制链接", run: () => copyText(url) },
    { icon: ICON.info, text: "查看详情", run: () => { if (state.batch) setBatch(false); select(id); } },
    { sep: true },
    { icon: ICON.move, text: "移动到…", run: () => openMove("move", ids) },
    { icon: ICON.copy, text: "复制到…", run: () => openMove("copy", ids) },
    { icon: ICON.same, text: "只看同站", run: () => { if (host) setSite(host); } },
    { sep: true },
    { head: ids.length > 1 ? `已选 ${ids.length} 条` : "" },
    { icon: ICON.trash, text: "删除" + (ids.length > 1 ? ` ${ids.length} 条` : ""), danger: true, run: () => askDelete(ids) },
  ]);
});

/* ---------------- 导入 ---------------- */
$("#importBtn").onclick = openImport;
$("#browsers").addEventListener("click", async e => {
  const btn = e.target.closest("[data-browser]"); if (!btn) return;
  const which = btn.dataset.browser;
  btn.disabled = true;
  setImp(`<span class="spinner"></span>正在从本机浏览器导入…`);
  try {
    const r = await apiPost("/api/import-browser", { which });
    if (r.error) { setImp(`<span class="err">${esc(r.error)}</span>`); return; }
    await handleImport(r);
    await loadBrowsers();
  } finally { btn.disabled = false; }
});
async function loadBrowsers() {
  const box = $("#browsers"); if (!box) return;
  box.innerHTML = `<div class="bhint"><span class="spinner"></span>正在检测本机浏览器…</div>`;
  let list = [];
  try { list = (await api("/api/browsers")).browsers || []; } catch (e) { }
  if (!list.length) { box.innerHTML = `<div class="bhint">未检测到本机浏览器书签</div>`; return; }
  const usable = list.filter(b => !b.locked);
  box.innerHTML = list.map(b => `
    <div class="brow">
      <div class="bmeta"><b>${esc(b.name)}</b><span>${b.locked ? "已加密，请在浏览器里导出 HTML 后导入" : fmt(b.count) + " 条"}</span></div>
      ${b.locked ? "" : `<button data-browser="${esc(b.id)}">导入</button>`}
    </div>`).join("") +
    (usable.length ? `<button class="btn primary2 bimport-all" data-browser="all">全部导入 · ${fmt(usable.reduce((a, b) => a + b.count, 0))} 条</button>` : "");
}
$("#setImport").onclick = openImport;
function openImport() {
  settings.classList.remove("show");
  $("#importModal").hidden = false;
  $("#impStatus").textContent = "";
  loadBrowsers();
}

$("#dropzone").onclick = () => $("#fileInput").click();
$("#fileInput").onchange = e => { if (e.target.files[0]) uploadFile(e.target.files[0]); };
const dz = $("#dropzone");
dz.addEventListener("dragover", e => { e.preventDefault(); dz.classList.add("over"); });
dz.addEventListener("dragleave", () => dz.classList.remove("over"));
dz.addEventListener("drop", e => {
  e.preventDefault(); dz.classList.remove("over");
  const f = e.dataTransfer.files[0]; if (f) uploadFile(f);
});
async function uploadFile(file) {
  if (file.size > 120 * 1024 * 1024) { setImp(`<span class="err">文件超过 120MB，建议用下面的路径导入</span>`); return; }
  setImp(`<span class="spinner"></span>正在上传 ${esc(file.name)}（${(file.size / 1048576).toFixed(1)} MB）…`);
  const buf = await file.arrayBuffer();
  try {
    const r = await fetch("/api/import?name=" + encodeURIComponent(file.name), { method: "POST", body: buf });
    const data = await r.json();
    handleImport(data);
  } catch (err) { setImp(`<span class="err">导入失败：${esc(err.message)}</span>`); }
}
$("#pathImport").onclick = async () => {
  const p = $("#pathInput").value.trim();
  if (!p) { setImp(`<span class="err">请输入本机路径</span>`); return; }
  await runImport({ url: "/api/import-path", body: { path: p }, label: `正在导入 ${p}…` });
};
async function runImport({ url, body, label }) {
  setImp(`<span class="spinner"></span>${esc(label)}`);
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    handleImport(await r.json());
  } catch (err) { setImp(`<span class="err">导入失败：${esc(err.message)}</span>`); }
}
function setImp(html) { $("#impStatus").innerHTML = html; }
async function handleImport(data) {
  if (data && data.error) { setImp(`<span class="err">${esc(data.error)}</span>`); return; }
  setImp(`<span class="ok">导入完成</span> · 新增 <b>${fmt(data.added)}</b> 条，重复合并 ${fmt(data.updated)}，跳过 ${fmt(data.skipped)}，` +
    `用时 ${data.seconds}s，库内共 ${fmt(data.total)} 条`);
  toast(`新增 ${fmt(data.added)} 条书签`);
  await refreshAll();
}

$("#setExport").onclick = () => { settings.classList.remove("show"); window.location = "/api/export"; };
$("#setMcp").onclick = async () => {
  settings.classList.remove("show");
  let text = "";
  try { text = (await api("/api/mcp-config")).text || ""; } catch (e) { }
  if (!text) { toast("读取 MCP 配置失败"); return; }
  try { await navigator.clipboard.writeText(text); toast("MCP 配置已复制"); }
  catch (e) { window.prompt("复制 MCP 配置，粘贴到客户端的 mcpServers 里", text); }
};
$("#setExt").onclick = async () => {
  settings.classList.remove("show");
  let info = null;
  try { info = await api("/api/ext/info"); } catch (e) { }
  if (!info || !info.token) { toast("读取扩展配对信息失败"); return; }
  const text = `${info.url}\n${info.token}`;
  try { await navigator.clipboard.writeText(text); toast("配对信息已复制，粘贴到扩展选项页"); }
  catch (e) { window.prompt("复制配对信息，粘贴到扩展的选项页", text); }
};
document.querySelectorAll("[data-close]").forEach(b => {
  b.onclick = () => { const el = document.getElementById(b.dataset.close); if (el) el.hidden = true; };
});
document.querySelectorAll(".overlay").forEach(o => {
  o.addEventListener("mousedown", e => { if (e.target === o) o.hidden = true; });
});

/* ---------------- 键盘 ---------------- */
document.addEventListener("keydown", e => {
  if (!$("#cmdk").hidden) return;
  const inInput = document.activeElement === $("#q");
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault(); openCmd(); return;
  }
  if (e.key === "/" && !inInput) {
    e.preventDefault(); $("#q").focus(); $("#q").select(); return;
  }
  if (e.key === "Escape") {
    if (!ctx.hidden) { ctx.hidden = true; return; }
    if (!$("#importModal").hidden || !$("#moveModal").hidden || !$("#delModal").hidden
      || !$("#askModal").hidden || !$("#inputModal").hidden || !$("#editModal").hidden) return;
    $("#insp").classList.remove("open");
    if (state.q || state.folder || state.site || state.source || state.group) { resetFilters(); }
    $("#q").blur(); return;
  }
  if (state.batch && (e.key === "a" || e.key === "A") && !inInput) { e.preventDefault(); $("#selAll").click(); return; }
  if (inInput && e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const rows = [...document.querySelectorAll(".row")];
  if (!rows.length) return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    const i = rows.findIndex(r => +r.dataset.id === state.selectedId);
    const n = e.key === "ArrowDown" ? Math.min(i + 1, rows.length - 1) : Math.max(i - 1, 0);
    if (rows[n]) select(+rows[n].dataset.id);
  }
  if (e.key === "Enter") {
    const sel = document.querySelector(".row.sel");
    if (sel && !state.batch) { e.preventDefault(); window.open(sel.dataset.url, "_blank"); }
  }
});

/* ---------------- 命令面板 ---------------- */
const CMD_STATIC = [
  { label: "导入书签", hint: "HTML / JSON / ZIP", icon: ICON.plus, run: openImport },
  { label: "批量管理", hint: "多选移动 / 删除", icon: ICON.select, run: () => setBatch(!state.batch) },
  { label: "新建分组", hint: "勾选主文件夹", icon: ICON.move, run: () => createGroup() },
  { label: "复制 MCP 配置", hint: "AI 接入", icon: ICON.copy, run: () => $("#setMcp").click() },
  { label: "导出整个书库", hint: "HTML", icon: ICON.download, run: () => { window.location = "/api/export"; } },
  { label: "统计页", hint: "站点 / 目录 / 时间", icon: ICON.info, run: () => { window.location = "/stats"; } },
  { label: "随机打开一条", hint: "", icon: ICON.open, run: () => $("#randBtn").click() },
  { label: "切换深浅主题", hint: "", icon: ICON.same, run: () => applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark") },
  { label: "清除全部筛选", hint: "", icon: ICON.dissolve, run: resetFilters },
];
let cmdSel = 0, cmdItems = [];
function openCmd() {
  $("#cmdk").hidden = false;
  const input = $("#cmdkInput");
  input.value = ""; cmdSel = 0;
  renderCmd("");
  input.focus();
}
function closeCmd() { $("#cmdk").hidden = true; }
function cmdSource(q) {
  q = q.trim();
  const list = [];
  if (q) list.push({
    label: `搜索 “${q}”`, hint: "Enter", icon: ICON.find,
    run: () => { state.q = q; $("#q").value = q; renderChips(); run(true); }
  });
  return list.concat(CMD_STATIC.filter(c => !q || c.label.includes(q) || (c.hint || "").includes(q)));
}
function renderCmd(q) {
  cmdItems = cmdSource(q).slice(0, 9);
  cmdSel = Math.max(0, Math.min(cmdSel, cmdItems.length - 1));
  $("#cmdkList").innerHTML = cmdItems.length ? cmdItems.map((c, i) => `
    <button class="cmdk-item ${i === cmdSel ? "on" : ""}" data-i="${i}">
      <span class="ci">${c.icon || ""}</span><span>${esc(c.label)}</span>
      ${c.hint ? `<span class="k">${esc(c.hint)}</span>` : ""}
    </button>`).join("") : `<div class="cmdk-item" style="cursor:default;color:var(--faint)">没有匹配的命令</div>`;
}
function execCmd(it) {
  if (!it) return;
  closeCmd();
  setTimeout(() => it.run(), 0);
}
$("#cmdkInput").addEventListener("input", e => { cmdSel = 0; renderCmd(e.target.value); });
$("#cmdkInput").addEventListener("keydown", e => {
  if (e.key === "Escape") { e.preventDefault(); closeCmd(); return; }
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    if (!cmdItems.length) return;
    cmdSel = (cmdSel + (e.key === "ArrowDown" ? 1 : -1) + cmdItems.length) % cmdItems.length;
    renderCmd($("#cmdkInput").value);
    return;
  }
  if (e.key === "Enter") { e.preventDefault(); execCmd(cmdItems[cmdSel]); }
});
$("#cmdkList").addEventListener("click", e => {
  const b = e.target.closest(".cmdk-item"); if (!b || !b.dataset.i) return;
  execCmd(cmdItems[+b.dataset.i]);
});
$("#cmdk").addEventListener("mousedown", e => { if (e.target.id === "cmdk") closeCmd(); });
$("#searchKbd").onclick = openCmd;
$("#inspBtn").onclick = () => $("#insp").classList.toggle("open");
/* 键位提示跟随系统 */
const IS_MAC = /Mac|iPhone|iPad/.test(navigator.platform);
const MODKEY = IS_MAC ? "⌘K" : "Ctrl K";
$("#searchKbd").textContent = MODKEY;
const keysHint = $(".status .keys");
if (keysHint) keysHint.textContent = `${MODKEY} 命令 · / 搜索 · ↑↓ 选择 · Enter 打开`;

$("#q").addEventListener("input", e => { state.q = e.target.value.trim(); renderChips(); schedule(); });
$("#q").addEventListener("keydown", e => {
  if (e.key === "Enter") {
    const first = document.querySelector(".row");
    if (first) select(+first.dataset.id);
  }
});

/* ---------------- 刷新 & 启动 ---------------- */
function paintStats() {
  if (!STATS) return;
  $("#nAll").textContent = fmt(STATS.bookmarks);
  $("#nFolders").textContent = fmt(STATS.folders);
  $("#stLeft").innerHTML = `<b style="color:var(--ink)">${fmt(STATS.bookmarks)}</b> 条书签 · ${fmt(STATS.hosts)} 站点 · ${fmt(STATS.folders)} 目录 · ${STATS.db_mb} MB`;
  $("#setNote").innerHTML = `<a href="https://github.com/yanxinwu946/bmx" target="_blank" rel="noreferrer">github.com/yanxinwu946/bmx</a>`;
}
async function refreshAll() {
  const seq = ++state.refreshSeq;
  FOLDER_LIST = null;                              // 目录可能已改名/移动，下次开下拉重新取
  const scroll = $("#list").scrollTop;
  const keepId = state.batch ? null : state.selectedId;
  STATS = await api("/api/stats");
  paintStats();
  await loadGroups();
  // 分组/目录被删掉后，别再拿失效的筛选条件去请求
  if (state.group && !GROUPS.some(g => g.id === state.group)) state.group = 0;
  await loadTop();
  renderChips(); markTree(); markSources(); syncHead();
  await run(true, { keepSel: true, keepScroll: true });
  if (seq !== state.refreshSeq) return;            // 期间又有新的刷新，丢弃这次结果
  // 右侧详情跟着最新数据走：书签没了就清空，目录变了就重画
  if (!state.batch && keepId && keepId === state.selectedId) {
    const d = await api("/api/bookmark/" + keepId);
    if (seq !== state.refreshSeq) return;
    if (d && d.id) { CURRENT = d; renderInspector(d); loadRelated(d); }
    else { state.selectedId = null; markSelected(); renderInspectorEmpty(); }
  }
  $("#list").scrollTop = scroll;
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg; t.classList.add("show");
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 1600);
}

(async function boot() {
  const qp = new URLSearchParams(location.search);
  applyTheme(qp.get("theme") || themeMode(), !qp.get("theme"));
  $("#verLabel").textContent = "";
  // 从统计页点进来的深链：站点 / 目录 / 来源 / 关键词
  if (qp.get("site")) state.site = qp.get("site");
  if (qp.get("folder")) state.folder = qp.get("folder");
  if (qp.get("source")) state.source = qp.get("source");
  if (qp.get("q")) { state.q = qp.get("q"); $("#q").value = state.q; }
  STATS = await api("/api/stats");
  paintStats();
  await loadGroups();
  await loadTop();
  renderChips();
  syncHead();
  run(true);
  if (qp.get("ui") === "settings") settings.classList.add("show");
  if (qp.get("ui") === "import") openImport();
  if (qp.get("ui") === "batch") {
    setTimeout(() => {
      setBatch(true);
      state.items.slice(0, 3).forEach(i => state.sel.add(i.id));
      paintSel(); renderBatchBar();
    }, 900);
  }
  if (qp.get("ui") === "ctx") {
    setTimeout(() => {
      const row = document.querySelector("#tree .trow");
      if (row) row.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 300, clientY: 300 }));
    }, 900);
  }
})();
