import { Player } from "./player.js";

const paths = {
  receipt: "M5 3h14v18l-3-2-4 2-4-2-3 2z M9 8h6m-6 4h6",
  board: "M3 4h18v16H3z M9 4v10m6-10v13M5 8h2m4 0h2m4 0h2",
  steps: "M10 6h10M10 12h10M10 18h10M3 5l1.5 1.5L7 3.5M3 11l1.5 1.5L7 9.5M3 17l1.5 1.5L7 15.5",
  devices: "M3 4h14v13H3z M10 17v3m-4 0h8 M15 9h6v12h-6z M18 18h.1",
  monitor: "M3 12h4l3-9 4 18 3-9h4",
  counter: "M4 4h16v16H4z M8 9h8M8 15h8m-4-3v6",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0zm-2 5 6 6",
  moon: "M20.5 14A8.8 8.8 0 0 1 10 3.5 8.8 8.8 0 1 0 20.5 14Z",
  sun: "M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5M17.5 17.5 19 19M5 19l1.5-1.5m11-11L19 5",
  github: "M9 20c-5 1.5-4-2-6-2.5M15 22v-3.9c0-1.1-.4-1.8-1-2.2 3.3-.4 6.5-1.5 6.5-7a5.5 5.5 0 0 0-1.4-3.7c.1-.5.6-2.2-.2-3.4 0 0-1.2-.4-3.9 1.4a14 14 0 0 0-6 0C6.3 1.4 5.1 1.8 5.1 1.8c-.8 1.2-.3 2.9-.2 3.4A5.5 5.5 0 0 0 3.5 9c0 5.4 3.2 6.5 6.5 6.9-.6.4-1 1.1-1 2.2V22",
  reset: "M4 10a8 8 0 1 1 2 8M4 4v6h6",
  link: "M10 13a5 5 0 0 0 7.2.2l3-3a5 5 0 1 0-7-7.2l-1.8 1.8M14 11a5 5 0 0 0-7.2-.2l-3 3a5 5 0 1 0 7 7.2l1.8-1.8",
  expand: "M9 3H3v6m12-6h6v6M3 15v6h6m6 0h6v-6",
  shrink: "M3 9h6V3m12 6h-6V3M3 15h6v6m12-6h-6v6",
  chip: "M5 5h14v14H5z M9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
  blocks: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  code: "m7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16",
  book: "M12 6C8 3 5 4 2 4v15c3 0 6-1 10 2 4-3 7-2 10-2V4c-3 0-6-1-10 2Zm0 0v15",
  close: "M5 5l14 14M19 5 5 19",
  arrow: "M5 12h14m-6-6 6 6-6 6",
  right: "m9 5 7 7-7 7",
  back: "M19 12H5m6-6-6 6 6 6",
  copy: "M8 8h12v13H8z M4 16V3h11",
  external: "M14 3h7v7M21 3 10 14m0-10H4v16h16v-6",
  table: "M3 4h18v16H3zM3 10h18M3 15h18M10 10v10",
  form: "M5 3h14v18H5zM9 8h6m-6 4h6m-6 4h3",
  statistic: "M4 20V10m8 10V4m8 16v-7M1 20h22",
  input: "M7 6H3v12h4M17 6h4v12h-4M10 3h4m-2 0v18m-2 0h4",
  tag: "M3 3h9l9 9-9 9-9-9zM9 8a1 1 0 1 1-2 0 1 1 0 0 1 2 0Z",
  segmented: "M2 6h20v12H2zM9 6v12m6-12v12",
  modal: "M3 4h18v16H3zM3 9h18m-5 7h2",
  button: "M6 6h12a5 5 0 0 1 0 12H6A5 5 0 0 1 6 6zm3 6h6",
  grid: "M3 4h18v16H3z M9 4v16m6-16v16",
  pagination: "m6 8-4 4 4 4m12-8 4 4-4 4M10 8h4v8h-4z",
};

const get = id => document.getElementById(id);
const en = new URL(location.href).searchParams.get("lang") === "en";
const t = (zh, english) => en ? english : zh;
const root = document.documentElement;
const dark = () => root.dataset.theme === "dark";
const state = {route: 0, wide: false, expanded: false};
const requests = new Map();

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", paths[name] || paths.blocks);
  svg.append(path);
  return svg;
}

function label(control, title) {
  control.title = title;
  control.setAttribute("aria-label", title);
  return control;
}

function button(name, title, action) {
  const node = label(el("button", "tool"), title);
  node.append(icon(name));
  node.onclick = action;
  return node;
}

function link(href, title, name, cls = "") {
  const node = el("a", cls, title);
  node.href = href;
  if (name) node.prepend(icon(name));
  if (href.startsWith("https://")) {
    node.target = "_blank";
    node.rel = "noopener noreferrer";
  }
  return node;
}

function select(node, active) {
  if (active) node.setAttribute("aria-current", "page");
  else node.removeAttribute("aria-current");
}

function notify(text) {
  const toast = get("toast");
  toast.hidden = false;
  toast.textContent = text;
  clearTimeout(state.toast);
  state.toast = setTimeout(() => { toast.hidden = true; }, 2200);
}

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    notify(t("已复制到剪贴板", "Copied to clipboard"));
  } catch {
    window.prompt(t("复制以下内容", "Copy this text"), text);
  }
}

function request(file) {
  if (!requests.has(file)) {
    const pending = fetch(new URL(file, import.meta.url)).then(response => {
      if (!response.ok) throw new Error("HTTP " + response.status);
      return response.text();
    }).catch(error => {
      requests.delete(file);
      throw error;
    });
    requests.set(file, pending);
  }
  return requests.get(file);
}

async function readResource(container, resource) {
  const status = el("p", "empty", t("正在加载…", "Loading…"));
  status.setAttribute("role", "status");
  container.append(status);
  try {
    return await resource;
  } finally {
    status.remove();
  }
}

const filename = path => path.split("/").pop();
const source = path => request("source/" + filename(path) + ".txt");
const entry = id => state.catalog.documents.find(doc => doc.id === id);
const repo = path => state.catalog.repository + "/blob/" + state.catalog.revision + "/" + path;
const appTitle = app => t(app.title, app.english);
const docTitle = doc => doc.group === "Guides" ? t(doc.title, doc.name) : t(doc.name + " " + doc.title, doc.name);

function setTheme() {
  const control = get("theme");
  control.replaceChildren(icon(dark() ? "sun" : "moon"));
  label(control, dark() ? t("浅色模式", "Light theme") : t("深色模式", "Dark theme"));
  state.player?.sync();
}

function highlight(code) {
  const line = document.createDocumentFragment();
  const pattern = /(\/\/.*)|((?:u8)?"(?:[^"\\]|\\.)*"|'[^']*')|(\b(?:auto|void|const|constexpr|class|struct|namespace|using|if|else|for|return|static|bool|int|float|true|false|include)\b)|([A-Z]\w*)|(\b\d+(?:\.\d+)?F?\b)/g;
  let start = 0;
  for (const match of code.matchAll(pattern)) {
    line.append(code.slice(start, match.index));
    const kind = match.slice(1).findIndex(Boolean);
    line.append(el("span", ["comment", "string", "keyword", "type", "number"][kind], match[0]));
    start = match.index + match[0].length;
  }
  line.append(code.slice(start));
  return line;
}

function codeView(text, marker = 0, excerpt = false) {
  const pre = el("pre", excerpt ? "sample" : "source-code");
  pre.tabIndex = 0;
  const lines = text.trimEnd().split("\n");
  const start = excerpt ? marker - 1 : 0;
  const end = excerpt ? Math.min(lines.length, start + 6) : lines.length;
  const indent = excerpt ? Math.min(...lines.slice(start,end).filter(s => s.trim()).map(s => s.search(/\S/))) : 0;
  for (let index = start; index < end; ++index) {
    const node = el("div", "line");
    if (!excerpt) node.append(el("span", "ln", index + 1));
    if (index + 1 === marker) node.classList.add("marker");
    node.append(highlight(lines[index].slice(indent)), "\n");
    pre.append(node);
  }
  if (marker && !excerpt) {
    requestAnimationFrame(() => { pre.scrollTop = Math.max(0, pre.querySelector(".marker").offsetTop - 76); });
  }
  return pre;
}

function directory(container, prefix, current) {
  const field = el("div", "filter");
  const input = el("input");
  input.type = "search";
  input.placeholder = t("搜索名称或组件", "Search by name");
  input.setAttribute("aria-label", input.placeholder);
  field.append(icon("search"), input);
  const list = el("nav", "index");
  list.setAttribute("aria-label", t("文档目录", "Documentation index"));
  const populate = () => {
    const query = input.value.trim().toLowerCase();
    const fragment = document.createDocumentFragment();
    let group = "";
    for (const doc of state.catalog.documents) {
      const haystack = [doc.id, doc.title, doc.name, doc.category, doc.group].join(" ").toLowerCase();
      if (!haystack.includes(query)) continue;
      if (doc.group !== group) {
        group = doc.group;
        fragment.append(el("h3", "", t(doc.category, doc.group)));
      }
      const row = link(prefix + doc.id, docTitle(doc));
      select(row, doc.id === current);
      row.onclick = () => {
        if (get("finder").open) get("finder").close();
        if (row.hash === location.hash) route();
      };
      fragment.append(row);
    }
    if (!fragment.childNodes.length) fragment.append(el("p", "empty", t("没有找到匹配的文档", "No results")));
    list.replaceChildren(fragment);
  };
  input.oninput = populate;
  input.onkeydown = event => {
    const first = list.querySelector("a");
    if (event.key === "Enter") first?.click();
    if (event.key === "ArrowDown") { event.preventDefault(); first?.focus(); }
  };
  list.onkeydown = event => {
    if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
    event.preventDefault();
    const rows = [...list.querySelectorAll("a")];
    const index = rows.indexOf(document.activeElement);
    if (event.key === "ArrowUp" && index <= 0) input.focus();
    else rows[index + (event.key === "ArrowDown" ? 1 : -1)]?.focus();
  };
  populate();
  container.replaceChildren(field, list);
  const active = list.querySelector("[aria-current]");
  if (active) list.scrollTop = active.offsetTop - 100;
  return input;
}

async function article(container, doc, inPanel) {
  const header = el("div", "utility");
  if (inPanel) {
    header.append(link(`#${state.app.id}/docs`, t("目录", "Index"), "back"),
                  link("#docs/" + doc.id, t("展开阅读", "Expand"), "expand"));
  } else {
    const example = state.catalog.apps.find(app => app.components.some(row => row[0] === doc.id));
    header.append(link(example ? `#${example.id}/component/${doc.id}` : "#" + state.app.id,
                       t("在示例中查看", "View example"), "back"),
                  link(repo(doc.path), "GitHub", "external"));
  }
  const body = el("div", "prose");
  container.append(header, body);
  const html = await readResource(body, request("docs/" + doc.doc + ".html"));
  // Only pre-rendered, HTML-disabled Markdown from the build allowlist reaches this sink.
  body.innerHTML = html;
  if (inPanel) {
    body.querySelectorAll('a[href^="#docs/"]').forEach(node => {
      node.href = node.hash.replace("#docs/", "#" + state.app.id + "/docs/");
    });
  }
  for (const pre of body.querySelectorAll("pre")) {
    const text = pre.textContent;
    const wrapper = el("div", "snippet");
    pre.replaceWith(wrapper);
    wrapper.append(pre, button("copy", t("复制代码", "Copy code"), () => copy(text)));
  }
}

async function components(panel, app, selected) {
  const summary = el("div", "intro");
  summary.append(el("h2", "", appTitle(app)), el("p", "", t(app.hint, app.hintEn)));
  const list = el("div", "parts");
  const sourcePath = app.files[0];
  const active = app.components.find(component => component[0] === selected) || app.components[0];
  let preview;
  for (const component of app.components) {
    const [id, usage, line] = component;
    const doc = entry(id);
    const block = el("section", "part");
    const row = link(`#${app.id}/component/${id}`, "", id, "part-link");
    row.append(el("strong", "", doc.name), el("span", "usage", t(usage, "L" + line)), icon("right"));
    block.append(row);
    if (component === active) {
      block.classList.add("open");
      select(row, true);
      preview = el("div", "preview");
      const bar = el("div", "utility");
      bar.append(link(`#${app.id}/code/0/${line}`, t("查看源码", "View source"), "code"),
                 link(`#${app.id}/docs/${id}`, t("组件文档", "Read docs"), "book"));
      block.append(preview, bar);
    }
    list.append(block);
  }
  panel.append(summary, list);
  preview.append(codeView(await readResource(preview, source(sourcePath)), active[2], true));
  if (selected && list.isConnected) {
    const target = list.querySelector(".open");
    panel.scrollTop = Math.max(0, target.offsetTop - 12);
  }
}

async function fullSource(panel, app, file, marker) {
  const path = app.files[Number(file)] || app.files[0];
  const toolbar = el("div", "utility");
  const dropdown = el("select");
  dropdown.setAttribute("aria-label", t("源码文件", "Source file"));
  app.files.forEach((name, index) => dropdown.add(new Option(filename(name), index, false, name === path)));
  dropdown.onchange = () => { location.hash = `#${app.id}/code/${dropdown.value}`; };
  const resize = button(state.wide ? "shrink" : "expand", t("切换源码宽度", "Resize source"), () => {
    state.wide = !state.wide;
    get("workspace").classList.toggle("wide", state.wide);
    resize.replaceChildren(icon(state.wide ? "shrink" : "expand"));
  });
  const open = label(link(repo(path) + (marker ? "#L" + marker : ""), "", "external", "tool"), "GitHub");
  const copyFile = button("copy", t("复制文件", "Copy file"), () => copy(text));
  copyFile.disabled = true;
  toolbar.append(dropdown, copyFile, open, resize);
  panel.append(toolbar);
  const text = await readResource(panel, source(path));
  if (!toolbar.isConnected) return;
  copyFile.disabled = false;
  const line = Number(marker);
  const valid = Number.isInteger(line) && line > 0 && line <= text.trimEnd().split("\n").length;
  panel.append(codeView(text, valid ? line : 0));
}

function panelView(panel, app, mode, arg, marker) {
  panel.className = mode;
  panel.replaceChildren();
  panel.scrollTop = 0;
  const hash = "#" + app.id;
  get("components").href = hash;
  get("source").href = hash + "/code";
  get("guide").href = hash + "/docs";
  select(get("components"), mode === "component");
  select(get("source"), mode === "code");
  select(get("guide"), mode === "docs");
  get("workspace").classList.toggle("wide", mode === "code" && state.wide);
  if (mode === "component") return components(panel, app, arg);
  if (mode === "code") return fullSource(panel, app, arg, marker);
  const doc = entry(arg);
  if (!doc) return directory(panel, hash + "/docs/");
  const section = el("article", "article");
  panel.append(section);
  return article(section, doc, true);
}

function expand(value) {
  state.expanded = value;
  get("examples").classList.toggle("expanded", value);
  const toggle = get("expand");
  toggle.replaceChildren(icon(value ? "shrink" : "expand"));
  toggle.setAttribute("aria-pressed", String(value));
  label(toggle, value ? t("显示侧栏", "Show inspector") : t("放大示例", "Expand example"));
}

async function route() {
  const seq = ++state.route;
  const [name, section, arg, marker] = location.hash.slice(1).split("/");
  const {catalog, player} = state;
  const docs = name === "docs";
  const app = catalog.apps.find(item => item.id === name) || (docs && state.app) || catalog.apps[0];
  const changed = app !== state.app || docs !== state.reading;
  state.app = app;
  state.reading = docs;
  if (changed) expand(false);
  select(get("manual"), docs);
  select(get("home"), !docs);
  get("examples").hidden = docs;
  get("reader").hidden = !docs;
  get("home").href = "#" + app.id;
  if (changed || docs) window.scrollTo(0, 0);
  const container = get(docs ? "article" : "panel");
  try {
    if (docs) {
      player.hide();
      const doc = entry(section) || entry("web");
      get("manual").href = "#docs/" + doc.id;
      document.title = docTitle(doc) + " · RynUI";
      directory(get("directory"), "#docs/", doc.id);
      container.replaceChildren();
      await article(container, doc, false);
    } else {
      document.title = appTitle(app) + " · RynUI";
      [...get("apps").children].forEach(item => select(item, item.hash === "#" + app.id));
      const active = get("apps").querySelector("[aria-current]");
      if (active) get("apps").scrollLeft = active.offsetLeft - 12;
      get("choose-app").value = app.id;
      // Let the small, immediately readable source or guide start ahead of the module.
      const mode = ["component", "code", "docs"].includes(section) ? section : "component";
      const panel = panelView(container, app, mode, arg, marker);
      player.show(app);
      await panel;
    }
  } catch (error) {
    if (seq !== state.route) return;
    console.error(error);
    const retry = el("button", "primary-button", t("重试", "Retry"));
    retry.onclick = route;
    container.replaceChildren(el("p", "empty", t("资料加载失败", "Could not load this resource")), retry);
  }
}

function initialize(catalog) {
  state.catalog = catalog;
  state.player = new Player(catalog, t, dark);
  root.lang = t("zh-CN", "en");
  if (en) {
    document.querySelectorAll("[data-en]").forEach(node => { node.textContent = node.dataset.en; });
    get("language").textContent = "中";
    get("language").setAttribute("aria-label", "切换到简体中文");
    get("editor").setAttribute("aria-label", "RynUI input");
    get("apps").setAttribute("aria-label", "Examples");
    document.querySelector(".modes").setAttribute("aria-label", "Example inspector");
  }
  get("language").onclick = () => {
    const url = new URL(location.href);
    if (en) url.searchParams.delete("lang");
    else url.searchParams.set("lang", "en");
    location.href = url;
  };
  for (const item of document.querySelectorAll("[data-icon]")) item.prepend(icon(item.dataset.icon));
  const choose = get("choose-app");
  choose.setAttribute("aria-label", t("切换应用示例", "Switch example"));
  for (const app of catalog.apps) {
    get("apps").append(link("#" + app.id, appTitle(app), app.icon));
    choose.add(new Option(appTitle(app), app.id));
  }
  choose.onchange = () => { location.hash = choose.value; };
  get("revision").textContent = catalog.revision.slice(0, 8);
  get("revision").href = catalog.repository + "/commit/" + catalog.revision;
  get("theme").onclick = () => {
    root.dataset.theme = dark() ? "light" : "dark";
    try { localStorage.setItem("ryn-theme", root.dataset.theme); } catch { /* Storage is optional. */ }
    setTheme();
  };
  setTheme();
  label(get("reset"), t("重置示例", "Reset example")).onclick = () => {
    state.player.show(state.app, true);
    notify(t("已恢复初始数据", "Example reset"));
  };
  label(get("share"), t("复制当前链接", "Copy link")).onclick = () => copy(location.href);
  get("expand").onclick = () => expand(!state.expanded);
  const dialog = get("finder");
  label(get("search"), t("搜索组件和文档", "Search components and guides")).onclick = () => {
    const input = directory(get("results"), "#docs/");
    dialog.showModal();
    input.focus();
  };
  label(get("close-search"), t("关闭", "Close")).onclick = () => dialog.close();
  dialog.onclick = event => {
    if (event.target === dialog && event.clientX < dialog.getBoundingClientRect().left) dialog.close();
  };
  document.addEventListener("keydown", event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      if (!dialog.open) get("search").click();
    }
  });
  get("startup").hidden = true;
  window.addEventListener("hashchange", route);
  route();
}

request("catalog.json").then(text => initialize(JSON.parse(text))).catch(error => {
  console.error(error);
  const retry = el("button", "primary-button", t("重新加载", "Reload"));
  retry.onclick = () => location.reload();
  get("startup").replaceChildren(t("无法读取站点目录。", "Could not load site content. "), retry);
});
