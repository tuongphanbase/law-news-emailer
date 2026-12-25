"use strict";
// Reads data/index.json and data/<id>.json (built by cap_nhat.py) and draws
// the list of amending documents or one document's comparison.

const app = document.getElementById("app");
let index = null;

function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

function fold(s) {
  return (s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/g, "d").replace(/Đ/g, "D").toLowerCase();
}

function vnDate(iso) {
  if (!iso) return "";
  const [y, m, d] = iso.split("-");
  return `${Number(d)}/${Number(m)}/${y}`;
}

function safeUrl(url) {
  try {
    const u = new URL(url);
    return ["vanban.chinhphu.vn", "datafiles.chinhphu.vn"].includes(u.hostname) && u.protocol === "https:" ? u.href : null;
  } catch (e) { return null; }
}

function link(url, text) {
  const href = safeUrl(url);
  return href ? el("a", { href, target: "_blank", rel: "noopener" }, text) : null;
}

async function getJSON(path) {
  const resp = await fetch(path, { cache: "no-cache" });
  if (!resp.ok) throw new Error(`${path}: ${resp.status}`);
  return resp.json();
}

function badge(status) {
  const cls = { "sửa": "sua", "mới": "moi", "bãi bỏ": "bai" }[status] || "";
  const text = { "sửa": "Sửa", "mới": "Điều mới", "bãi bỏ": "Bãi bỏ", "chỉ có chữ mới": "Chỉ có chữ mới" }[status] || status;
  return el("span", { class: `badge ${cls}` }, text);
}

function docSummary(d) {
  if (d.status !== "xong") {
    return d.status === "lỗi" ? `Chưa đọc được: ${d.error || ""}` : "Đang chờ đọc ở lần cập nhật sau";
  }
  const parts = [];
  if (d.amends.length) parts.push(`sửa ${d.amends.join(", ")}`);
  parts.push(`${d.articles} điều thay đổi`);
  if (d.instructions) parts.push(`ghép được ${d.applied}/${d.instructions} chỗ sửa`);
  return parts.join(" · ");
}

function showList() {
  document.title = "Luật trước và sau khi sửa";
  const box = el("div");
  const input = el("input", { class: "search", type: "search", placeholder: "Tìm theo số hiệu hoặc tên (không cần dấu)", "aria-label": "Tìm văn bản" });
  const draw = () => {
    const q = fold(input.value.trim());
    box.replaceChildren(...index.documents
      .filter(d => !q || fold(`${d.number} ${d.title} ${d.amends.join(" ")}`).includes(q))
      .map(d => el("a", { class: "doc", href: `#${d.id}` },
        el("div", null, el("span", { class: "num" }, d.number), " ", d.title),
        el("div", { class: "meta" }, `Ban hành ${vnDate(d.issued)} · ${docSummary(d)}`))));
    if (!box.children.length) box.append(el("p", { class: "muted" }, "Không thấy văn bản nào."));
  };
  input.addEventListener("input", draw);
  app.replaceChildren(input, box);
  draw();
}

function parts(list, kind) {
  return (list || []).map(([k, text]) => k === "=" ? text : el(k === "-" ? "del" : "ins", null, text));
}

function articleBlock(a) {
  const grid = el("div", { class: "cols" }, el("div", { class: "label" }, "Trước"), el("div", { class: "label" }, "Sau"));
  const rows = a.rows;
  let hidden = [];
  const flush = () => {
    if (!hidden.length) return;
    const group = hidden;
    hidden = [];
    const cells = group.flatMap(r => [cell(r.old, "old", true), cell(r.new, "new", true)]);
    cells.forEach(c => { c.hidden = true; });
    const btn = el("button", { type: "button" }, `Hiện ${group.length} đoạn không đổi`);
    const fold = el("div", { class: "fold" }, btn);
    btn.addEventListener("click", () => { cells.forEach(c => { c.hidden = false; }); fold.remove(); });
    grid.append(fold, ...cells);
  };
  rows.forEach((r, n) => {
    if (r.same && rows.length > 2 && !(n === 0 && /^Điều/.test(textOf(r.new)))) { hidden.push(r); return; }
    flush();
    grid.append(cell(r.old, "old", r.same), cell(r.new, "new", r.same));
  });
  flush();
  return el("section", { class: "article" },
    el("div", { class: "head" }, el("h3", null, a.heading, badge(a.status))), grid);
}

function textOf(list) { return (list || []).map(p => p[1]).join(""); }

function cell(list, side, same) {
  if (!list) return el("div", { class: `cell ${side} empty` });
  return el("div", { class: `cell ${side}${same ? " same" : ""}` }, parts(list));
}

async function showDoc(id) {
  const meta = index.documents.find(d => d.id === id);
  if (!meta) { app.replaceChildren(el("p", null, "Không thấy văn bản này. ", el("a", { href: "#" }, "Về danh sách"))); return; }
  document.title = `${meta.number} – Luật trước và sau khi sửa`;
  app.replaceChildren(el("p", { class: "muted" }, "Đang tải…"));
  let data;
  try { data = await getJSON(`data/${id}.json`); }
  catch (e) {
    app.replaceChildren(el("p", null, el("a", { href: "#" }, "← Danh sách")), el("h2", null, meta.number, " ", meta.title),
      el("p", null, docSummary(meta)));
    return;
  }
  const out = [el("p", null, el("a", { href: "#" }, "← Danh sách")),
    el("h2", null, data.number, " ", data.title),
    el("p", { class: "muted" }, `Ban hành ${vnDate(data.issued)} · `, link(data.url, "trang trên cổng"), data.pdf ? " · " : "", link(data.pdf, "bản PDF"))];
  if (!data.sections.length) out.push(el("p", null, "Chưa tìm được phần sửa đổi trong văn bản này."));
  for (const s of data.sections) {
    const t = s.target;
    out.push(el("div", { class: "target" },
      el("div", null, el("strong", null, "Văn bản được sửa: "), t ? `${t.number}${t.title ? " " + t.title : ""}` : "chưa rõ"),
      t && (t.url || t.pdf) ? el("div", { class: "muted" }, link(t.url, "trang trên cổng"), t.url && t.pdf ? " · " : "", link(t.pdf, "bản PDF")) : null,
      t && !t.url ? el("div", { class: "muted" }, "Chưa tìm thấy văn bản cũ trên cổng, nên chỉ hiện chữ mới.") : null));
    if (!s.articles.length) out.push(el("p", { class: "muted" }, "Không có điều nào thay đổi được ghép."));
    s.articles.forEach(a => out.push(articleBlock(a)));
    const bad = s.instructions.filter(i => !i.result.startsWith("ok"));
    out.push(el("details", null,
      el("summary", null, `Các chỗ sửa trong văn bản (${s.instructions.length - bad.length}/${s.instructions.length} ghép được)`),
      el("ol", null, s.instructions.map(i => el("li", null, i.text,
        i.result.startsWith("ok") ? null : el("span", { class: "bad" }, ` (chưa ghép được: ${i.result})`))))));
  }
  app.replaceChildren(...out);
  window.scrollTo(0, 0);
}

function route() {
  const id = decodeURIComponent(location.hash.slice(1));
  if (id) showDoc(id); else showList();
}

getJSON("data/index.json").then(data => {
  index = data;
  document.getElementById("updated").textContent = `Cập nhật lần cuối: ${vnDate(data.updated)}.`;
  window.addEventListener("hashchange", route);
  route();
}).catch(() => {
  app.replaceChildren(el("p", null, "Chưa có dữ liệu. Trang sẽ có văn bản sau lần cập nhật đầu tiên."));
});
