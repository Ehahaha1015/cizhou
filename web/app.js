"use strict";

const get = (id) => document.getElementById(id);
const all = (selector) => [...document.querySelectorAll(selector)];
const encoder = new TextEncoder();
const textLimit = 5700;
const documentLimit = 120000;
const uploadLimit = 20 * 1024 * 1024;
const names = {
  auto: "自动识别", "zh-CN": "简体中文", "zh-TW": "繁體中文", en: "英语",
  ja: "日语", ko: "韩语", fr: "法语", es: "西班牙语", de: "德语",
  "pt-BR": "巴西葡萄牙语", it: "意大利语", ru: "俄语", ar: "阿拉伯语",
  th: "泰语", vi: "越南语", id: "印度尼西亚语", hi: "印地语",
  tr: "土耳其语", nl: "荷兰语", pl: "波兰语", uk: "乌克兰语", custom: "自定义语种"
};
const dictionaryNames = { "en-zh": "英汉", "zh-en": "汉英", "zh-zh": "汉汉", "en-en": "英英" };
const terms = {
  "en-zh": ["hello", "good morning", "apple", "socket"],
  "zh-en": ["你好", "谢谢", "图书馆", "套接字"],
  "zh-zh": ["进程", "缓冲区", "并发", "事务"],
  "en-en": ["thread", "process", "buffer", "protocol"]
};
const original = get("original");
const source = get("source-lang");
const target = get("target-lang");
const customSource = get("custom-source");
const customTarget = get("custom-target");
const output = get("translation");
const translateButton = get("translate-button");
const connection = get("connection");
const dialog = get("setup-dialog");
const lookupForm = get("lookup-form");
const termInput = get("term");
const dictionaryResults = get("dictionary-results");
const historyList = get("history-list");
let translating = false;
let importing = false;
let documentInfo = null;
let translationTask = null;
let statusTask;
let historyRevision = 0;
let lookupRevision = 0;
let historyRows = [];

function element(tag, value, className) {
  const node = document.createElement(tag);
  if (value) node.textContent = value;
  if (className) node.className = className;
  return node;
}

async function fetchApi(path, options) {
  let response;
  try {
    response = await fetch("/api/" + path, options);
  } catch (error) {
    if (options?.signal?.aborted) throw error;
    throw new Error("网页服务暂不可用，请确认本地服务已启动。");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const error = new Error(data.error?.message || "请求失败，请重试。");
    error.code = data.error?.code;
    throw error;
  }
  return response;
}

function postOptions(body, signal) {
  return { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body), signal };
}

async function api(path, body, signal) {
  const response = await fetchApi(path, body ? postOptions(body, signal) : {});
  return response.json();
}

async function refreshStatus() {
  if (statusTask) return statusTask;
  statusTask = (async () => {
    try {
      const data = await api("status");
      connection.dataset.status = "online";
      connection.lastElementChild.textContent = "服务已连接";
      get("model").dataset.ready = data.aiConfigured;
      get("model-state").textContent = data.aiConfigured ? "已配置" : "待配置";
      const total = Object.values(data.counts).reduce((sum, value) => sum + value, 0);
      get("dictionary-count").textContent = total.toLocaleString("zh-CN") + " 条词条";
      return data;
    } catch {
      connection.dataset.status = "offline";
      connection.lastElementChild.textContent = "服务未连接";
      get("model").dataset.ready = false;
      get("model-state").textContent = "不可用";
      get("dictionary-count").textContent = "本地词库";
      return null;
    }
  })();
  try {
    return await statusTask;
  } finally {
    statusTask = null;
  }
}

function showPage() {
  const hash = location.hash.slice(1);
  if (hash === "main") return;
  const page = ["translate", "dictionary", "history"].includes(hash) ? hash : "translate";
  all(".page").forEach((section) => { section.hidden = section.dataset.page !== page; });
  all("nav [data-tab]").forEach((item) => {
    if (item.dataset.tab === page) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  });
  if (page === "history") loadHistory();
}

function setupLanguageOptions() {
  for (const [code, label] of Object.entries(names)) {
    source.add(new Option(label, code));
    if (code !== "auto") target.add(new Option(label, code));
  }
  source.value = "auto";
  target.value = "en";
}

function language(select, custom) {
  return select.value === "custom" ? custom.value.trim() : select.value;
}

function languageLabel(code) {
  if (Object.hasOwn(names, code)) return names[code];
  try {
    return new Intl.DisplayNames(["zh-CN"], { type: "language", fallback: "none" }).of(code) || code;
  } catch {
    return code;
  }
}

function setLanguage(select, custom, value) {
  if (value !== "custom" && Object.hasOwn(names, value)) {
    select.value = value;
    custom.value = "";
  } else {
    select.value = "custom";
    custom.value = value;
  }
}

function message(value = "", error = false) {
  const node = get("translate-message");
  node.textContent = value;
  node.classList.toggle("error", error);
}

function updateTranslationControls() {
  const busy = translating || importing;
  const limit = documentInfo ? documentLimit : textLimit;
  const bytes = encoder.encode(original.value).length;
  const overLimit = bytes > limit;
  const counter = get("counter");
  counter.textContent = bytes.toLocaleString("en-US") + " / " + limit.toLocaleString("en-US") + " B";
  counter.classList.toggle("over", overLimit);
  for (const node of [original, source, target, customSource, customTarget, get("upload"), ...all(".example")]) {
    node.disabled = busy;
  }
  get("clear").disabled = !original.value || busy;
  const sourceCustom = source.value === "custom";
  const targetCustom = target.value === "custom";
  get("custom-languages").hidden = !sourceCustom && !targetCustom;
  get("custom-source-wrap").hidden = !sourceCustom;
  get("custom-target-wrap").hidden = !targetCustom;
  const src = language(source, customSource);
  const tgt = language(target, customTarget);
  get("swap").disabled = busy || documentInfo !== null || !src || src === "auto" || !tgt;
  translateButton.disabled = busy || overLimit || !original.value.trim() || !src || !tgt;
  translateButton.firstElementChild.textContent = translating ? "正在翻译…" : documentInfo ? "翻译文档" : "翻译文本";
  get("cancel").hidden = !translating;
  if (overLimit) message("原文超出字节上限，请缩短后重试。", true);
}

function setOutput(value = "", targetLanguage = "") {
  output.textContent = value;
  output.hidden = !value;
  get("result-empty").hidden = Boolean(value);
  get("result-language").textContent = value ? languageLabel(targetLanguage) : "";
  get("copy").disabled = get("save").disabled = !value;
  get("save-label").textContent = documentInfo ? "下载 TXT" : "下载译文";
  get("save-word").hidden = !documentInfo || !value;
}

function inputChanged() {
  message();
  setOutput();
  updateTranslationControls();
}

function documentSegments(text) {
  // Reserve room for expansion in the translated text and prefer natural breaks.
  const maxBytes = 4400;
  const segments = [];
  let remainder = text;
  while (remainder) {
    let bytes = 0;
    let end = 0;
    let lineBreak = 0;
    let sentence = 0;
    let space = 0;
    for (const ch of remainder) {
      const code = ch.codePointAt(0);
      bytes += code < 128 ? 1 : code < 2048 ? 2 : code < 65536 ? 3 : 4;
      if (bytes > maxBytes) break;
      end += ch.length;
      if (bytes < maxBytes / 2) continue;
      if (ch === "\n") lineBreak = end;
      else if (/[。！？.!?]/u.test(ch)) sentence = end;
      else if (/\s/u.test(ch)) space = end;
    }
    const cut = end === remainder.length ? end : lineBreak || sentence || space || end;
    const part = remainder.slice(0, cut);
    const clean = part.trim();
    const gap = part.match(/\s*$/u)[0];
    if (clean) segments.push({ text: clean, gap: gap || " " });
    else if (segments.length) segments[segments.length - 1].gap += part;
    remainder = remainder.slice(cut);
  }
  return segments;
}

function repaintDocument() {
  get("document-strip").hidden = !documentInfo;
  if (!documentInfo) return;
  const { name, language: code, pages, ocrPages, blankPages } = documentInfo;
  get("document-name").textContent = name;
  const details = [code === "auto" ? "由 DeepSeek 判断源语言" : "检测到 " + languageLabel(code)];
  if (pages) details.push(pages + " 页");
  if (ocrPages?.length) details.push(ocrPages.length + " 页已 OCR，可校对原文");
  if (blankPages?.length) details.push("第 " + blankPages.join("、") + " 页未提取到文字");
  get("document-details").textContent = details.join(" · ");
}

async function submitTranslation(event) {
  event.preventDefault();
  if (translateButton.disabled) return;
  const selected = language(source, customSource);
  const src = selected === "auto" ? documentInfo?.language || "auto" : selected;
  const tgt = language(target, customTarget);
  const parts = documentInfo ? documentSegments(original.value) : [{ text: original.value, gap: "" }];
  const task = new AbortController();
  translationTask = task;
  translating = true;
  updateTranslationControls();
  setOutput();
  get("result-body").setAttribute("aria-busy", "true");
  const results = [];
  try {
    for (const [index, part] of parts.entries()) {
      message(documentInfo ? "正在翻译第 " + (index + 1) + " / " + parts.length + " 段" :
        "正在等待 DeepSeek 返回译文");
      const result = await api("translate", { source: src, target: tgt, text: part.text }, task.signal);
      if (!result.translation) throw new Error("服务返回空白译文，请重试。");
      results.push(documentInfo ? result.translation.trim() + part.gap : result.translation);
    }
    if (task.signal.aborted) return;
    setOutput(documentInfo ? results.join("").trimEnd() : results[0], tgt);
    message("翻译完成");
    refreshStatus();
  } catch (error) {
    if (!task.signal.aborted) {
      const position = documentInfo && error.code !== "AI_CONFIG" ? "第 " + (results.length + 1) + " 段翻译失败。 " : "";
      message(error.code === "AI_CONFIG" ? "请点上方 DeepSeek 配置 API Key，然后重试。" : position + error.message, true);
    }
    if (["AI_CONFIG", "AI_AUTH", "OFFLINE"].includes(error.code)) refreshStatus();
  } finally {
    translating = false;
    translationTask = null;
    if (task.signal.aborted) message("翻译已停止");
    get("result-body").removeAttribute("aria-busy");
    updateTranslationControls();
  }
}

async function importFile(event) {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file || translating || importing) return;
  const kind = file.name.split(".").pop().toLowerCase();
  if (!["txt", "pdf", "doc", "docx"].includes(kind)) {
    message("请选择 PDF、DOC、DOCX 或 UTF-8 TXT 文件。", true);
    return;
  }
  if (!file.size || file.size > (kind === "txt" ? textLimit : uploadLimit)) {
    message(kind === "txt" ? "TXT 文件须为 1 至 5,700 字节。" : "文档须为非空文件且不超过 20 MB。", true);
    return;
  }
  importing = true;
  updateTranslationControls();
  message(kind === "pdf" ? "正在提取 PDF，扫描页识别可能需要一些时间…" : "正在读取文档…");
  try {
    if (kind === "txt") {
      original.value = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      documentInfo = null;
    } else {
      const response = await fetchApi("extract", {
        method: "POST", headers: { "Content-Type": "application/octet-stream", "X-Lingo-Document": kind },
        body: file
      });
      const { text, ...metadata } = await response.json();
      original.value = text;
      documentInfo = { name: file.name, ...metadata };
      setLanguage(source, customSource, "auto");
    }
    repaintDocument();
    inputChanged();
    message(kind === "txt" ? "已导入 TXT" : "正文已提取。可校对原文，再选择目标语言翻译。");
  } catch (error) {
    message(kind === "txt" ? "无法读取原文，请选择 UTF-8 编码的 TXT 文件。" : error.message, true);
  } finally {
    importing = false;
    updateTranslationControls();
  }
}

function download(text, filename, type) {
  const url = URL.createObjectURL(text instanceof Blob ? text : new Blob([text], { type }));
  const anchor = element("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

function translationName(extension) {
  return (documentInfo ? documentInfo.name.replace(/\.[^.]+$/, "") + "-译文" : "lingo-translation") + extension;
}

async function saveWord() {
  const button = get("save-word");
  const name = translationName(".docx");
  button.disabled = true;
  try {
    const response = await fetchApi("word", postOptions({ text: output.textContent }));
    download(await response.blob(), name);
  } catch (error) {
    message(error.message, true);
  } finally {
    button.disabled = false;
  }
}
function panelMessage(parent, value, kind = "") {
  const empty = element("div", "", "empty-state" + (kind ? " " + kind : ""));
  const icon = element("span", "", "icon icon-search");
  icon.setAttribute("aria-hidden", "true");
  empty.append(icon, element("p", value));
  parent.replaceChildren(empty);
}

function currentDirection() {
  return lookupForm.elements.direction.value;
}

function showQuickTerms() {
  const buttons = terms[currentDirection()].map((term) => {
    const button = element("button", term);
    button.type = "button";
    button.addEventListener("click", () => {
      termInput.value = term;
      get("lookup-mode").value = "exact";
      lookupForm.requestSubmit();
    });
    return button;
  });
  get("quick-terms").replaceChildren(...buttons);
}

async function lookup(event) {
  event.preventDefault();
  const revision = ++lookupRevision;
  const term = termInput.value.trim();
  if (!term) {
    panelMessage(dictionaryResults, "请输入要查找的词语或短语。");
    termInput.focus();
    return;
  }
  const mode = get("lookup-mode").value;
  const direction = currentDirection();
  panelMessage(dictionaryResults, "正在查询…");
  try {
    const data = await api("lookup", { term, direction, mode });
    if (revision !== lookupRevision) return;
    if (!get("history-view").hidden && mode === "exact") loadHistory();
    if (!data.entries.length) {
      panelMessage(dictionaryResults, mode === "exact" ?
        "词典未收录「" + term + "」，可试试前缀联想。" : "没有匹配此开头的词条。");
      return;
    }
    const entries = data.entries.map((entry) => {
      const item = element("article", "", "entry");
      item.append(element("h2", entry.term), element("p", entry.definition));
      if (entry.example) item.append(element("p", entry.example, "entry-example"));
      return item;
    });
    dictionaryResults.replaceChildren(...entries);
  } catch (error) {
    if (revision === lookupRevision) panelMessage(dictionaryResults, error.message, "error");
  }
}

async function loadHistory() {
  const revision = ++historyRevision;
  get("export").disabled = true;
  panelMessage(historyList, "正在读取查询历史…");
  try {
    const data = await api("history");
    if (revision !== historyRevision) return;
    historyRows = data.history;
    if (!historyRows.length) {
      panelMessage(historyList, "暂无记录，精确查询后可在这里查看。");
      return;
    }
    const formatter = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });
    const rows = historyRows.map((item) => {
      const row = element("article", "", "history-row");
      const button = element("button", item.term, "history-term");
      button.type = "button";
      button.append(element("small", dictionaryNames[item.direction]));
      button.addEventListener("click", () => {
        lookupForm.elements.direction.value = item.direction;
        showQuickTerms();
        termInput.value = item.term;
        get("lookup-mode").value = "exact";
        location.hash = "dictionary";
        lookupForm.requestSubmit();
      });
      const time = element("time", formatter.format(new Date(item.time)));
      time.dateTime = item.time;
      row.append(button, time, element("span", item.hit ? "命中" : "未命中",
        item.hit ? "history-hit" : "history-hit miss"));
      return row;
    });
    historyList.replaceChildren(...rows);
    get("export").disabled = false;
  } catch (error) {
    if (revision === historyRevision) panelMessage(historyList, error.message, "error");
  }
}

function exportHistory() {
  const lines = historyRows.map((row) => {
    const term = /^[=+\-@]/.test(row.term) ? "'" + row.term : row.term;
    return [row.time, row.direction, term, Number(row.hit)].join("\t");
  });
  download(["\uFEFFutc_time\tdirection\tterm\thit", ...lines].join("\r\n") + "\r\n",
    "lingo-history.tsv", "text/tab-separated-values;charset=utf-8");
}

async function copyText(value, done, failed) {
  try {
    await navigator.clipboard.writeText(value);
    done();
  } catch {
    failed();
  }
}

function showSetup() {
  get("setup-description").textContent =
    "在项目目录运行当前部署方式对应的命令，在隐藏提示符中粘贴 DeepSeek API Key。";
  dialog.showModal();
}

async function checkConfig() {
  const button = get("check-config");
  button.disabled = true;
  const data = await refreshStatus();
  button.disabled = false;
  get("setup-description").textContent = data?.aiConfigured ? "已检测到 API Key，可以提交翻译。" :
    data ? "尚未检测到 API Key。请运行对应的命令后再检查。" : "未能连接本地服务，请确认服务已启动。";
}

setupLanguageOptions();
updateTranslationControls();
showQuickTerms();
showPage();
refreshStatus();
window.addEventListener("hashchange", showPage);
window.addEventListener("focus", refreshStatus);
connection.addEventListener("click", refreshStatus);
get("model").addEventListener("click", showSetup);
get("check-config").addEventListener("click", checkConfig);
get("copy-setup").addEventListener("click", () => copyText(get("setup-command").textContent,
  () => { get("setup-description").textContent = "已复制命令，请在终端执行与当前部署方式对应的一行。"; },
  () => { get("setup-description").textContent = "请手动选择并复制下方命令。"; }));
get("translate-form").addEventListener("submit", submitTranslation);
[customSource, customTarget].forEach((input) => input.addEventListener("input", inputChanged));
original.addEventListener("input", () => {
  if (documentInfo && documentInfo.language !== "auto") {
    documentInfo.language = "auto";
    repaintDocument();
  }
  inputChanged();
});
[source, target].forEach((input) => input.addEventListener("change", inputChanged));
original.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.isComposing) {
    event.preventDefault();
    get("translate-form").requestSubmit();
  }
});
get("swap").addEventListener("click", () => {
  const src = language(source, customSource);
  const tgt = language(target, customTarget);
  if (output.textContent) {
    original.value = output.textContent;
  }
  setLanguage(source, customSource, tgt);
  setLanguage(target, customTarget, src);
  inputChanged();
});
get("clear").addEventListener("click", () => {
  original.value = "";
  documentInfo = null;
  repaintDocument();
  inputChanged();
  original.focus();
});
get("upload").addEventListener("click", () => get("file").click());
get("file").addEventListener("change", importFile);
get("copy").addEventListener("click", () => copyText(output.textContent,
  () => message("已复制译文"), () => message("无法复制，请选择译文后手动复制。", true)));
get("save").addEventListener("click", () => download(output.textContent, translationName(".txt"), "text/plain;charset=utf-8"));
get("save-word").addEventListener("click", saveWord);
get("cancel").addEventListener("click", () => translationTask?.abort());
all(".example").forEach((button) => button.addEventListener("click", () => {
  documentInfo = null;
  repaintDocument();
  source.value = "auto";
  target.value = button.dataset.language;
  original.value = button.dataset.text;
  inputChanged();
  original.focus();
}));
lookupForm.addEventListener("submit", lookup);
lookupForm.querySelector(".direction-options").addEventListener("change", () => {
  ++lookupRevision;
  showQuickTerms();
  panelMessage(dictionaryResults, "输入词条开始查询");
});
get("export").addEventListener("click", exportHistory);
