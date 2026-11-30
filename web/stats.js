/* 统计页：只读 /api/overview，一次取数渲染全部面板 */
const $ = s => document.querySelector(s);
const fmt = n => Number(n || 0).toLocaleString("en-US");
const esc = s => String(s ?? "").replace(/[&<>"']/g,
  c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function bars(el, rows, nameKey, valKey, href){
  if(!rows || !rows.length){ el.innerHTML = `<div class="tempty">暂无数据</div>`; return; }
  const max = Math.max(1, ...rows.map(r => r[valKey]));
  el.innerHTML = rows.map(r => {
    const label = esc(r[nameKey]);
    const w = Math.max(2, Math.round(r[valKey] / max * 100));
    const body = `<span class="bn" title="${label}">${label}</span>
      <span class="track"><span class="fill" style="width:${w}%"></span></span>
      <span class="bv">${fmt(r[valKey])}</span>`;
    const tag = href
      ? `<a class="brow2" href="${href(r)}" title="${label}">${body}</a>`
      : `<div class="brow2">${body}</div>`;
    return tag;
  }).join("");
}

function trend(el, rows){
  if(!rows || !rows.length){ el.innerHTML = `<div class="tempty">暂无收录时间数据</div>`; return; }
  const max = Math.max(...rows.map(r => r.count)) || 1;
  el.innerHTML = rows.map((r, i) => {
    const h = r.count ? Math.max(Math.round(r.count / max * 104), 2) : 0;
    const show = i === 0 || i === rows.length - 1 || i % 6 === 0;
    const lab = show ? r.ym.slice(2, 4) + "." + r.ym.slice(5) : "";
    return `<div class="tcol" title="${esc(r.ym)} · ${fmt(r.count)} 条">
      <div class="tbar" style="height:${h}px"></div>
      <div class="tlab">${esc(lab)}</div></div>`;
  }).join("");
}

function kpis(d){
  const cards = [
    ["书签总数", fmt(d.bookmarks), true],
    ["站点", fmt(d.hosts)],
    ["目录", fmt(d.folders)],
    ["库大小", `${d.db_mb} MB`],
    ["重复合并", fmt(d.merged_duplicates)],
    ["近 7 天", fmt(d.recent && d.recent.week)],
    ["近 30 天", fmt(d.recent && d.recent.month)],
  ];
  $("#kpis").innerHTML = cards.map(([k, v, hi]) =>
    `<div class="kpi${hi ? " accent" : ""}"><div class="kv">${esc(v)}</div><div class="kl">${esc(k)}</div></div>`
  ).join("");
}

function paint(d){
  kpis(d);
  trend($("#trend"), d.monthly);
  $("#trendSub").textContent = d.recent && d.recent.first ? `最早收录 ${d.recent.first}` : "";
  bars($("#hosts"), (d.top_hosts || []).slice(0, 15), "host", "count",
    r => `/?site=${encodeURIComponent(r.host)}`);
  bars($("#folders"), d.top_folders, "name", "count",
    r => `/?folder=${encodeURIComponent(r.path)}`);
  bars($("#years"), d.yearly, "year", "count");
  bars($("#sources"), d.sources, "source", "count",
    r => `/?source=${encodeURIComponent(r.source)}`);
  bars($("#suffixes"), d.suffixes, "suffix", "count");

  const dups = d.dups || [];
  $("#dups").innerHTML = dups.length ? dups.map(x => `
    <li>
      <div>
        <div class="dt" title="${esc(x.title)}">${esc(x.title || x.url)}</div>
        <div class="du" title="${esc(x.url)}">${esc(x.url)}</div>
      </div>
      <span class="dn">${fmt(x.seen)}</span>
    </li>`).join("") : `<div class="tempty">没有跨目录重复的链接</div>`;

  $("#dbpath").textContent = d.db_path || "data/bmx.db";
  $("#upd").textContent = "更新于 " + new Date().toLocaleTimeString("zh-CN", { hour12: false });
}

async function load(){
  const btn = $("#refresh");
  btn.disabled = true;
  try{
    const res = await fetch("/api/overview");
    if(!res.ok) throw new Error("HTTP " + res.status);
    paint(await res.json());
  }catch(e){
    $("#upd").textContent = "取数失败：" + e.message;
  }finally{
    btn.disabled = false;
  }
}

$("#refresh").addEventListener("click", load);
load();
