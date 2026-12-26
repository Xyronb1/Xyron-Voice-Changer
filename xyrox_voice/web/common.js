"use strict";
// Ana pencere (app.js) ile sağ alttaki hızlı panelin (tray.js) ortak parçaları.
// Her sayfa kendi `render(state)` işlevini tanımlar.

const $ = (selector) => document.querySelector(selector);
const el = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
};
const calm = matchMedia("(prefers-reduced-motion: reduce)");
let S = null;               // son durum
let live = {};              // son tick
let shownName = null;

const t = (text) => S?.words[text] ?? text;
const fill = (text, values) => t(text).replace(/\{(\w+)\}/g, (_, key) => values[key]);
const api = () => window.pywebview.api;

async function act(...args) {
  try {
    const state = await api().act(...args);
    if (state?.presets) render(state);
    return state;
  } catch (error) {
    toast(String(error?.message ?? error));
  }
}

const frame = () => new Promise(requestAnimationFrame);

function translateTexts() {
  document.documentElement.lang = S.language;
  document.querySelectorAll("[data-t]").forEach((n) => { n.textContent = t(n.dataset.t); });
}

/* ---------------------------------------------------------------- ses listesi */
function renderList() {
  const query = ($("#search")?.value ?? "").trim().toLocaleLowerCase(S.language);
  const list = $("#list");
  list.querySelectorAll(":scope > :not(#cursor)").forEach((n) => n.remove());
  let found = 0;
  for (const category of S.categories) {
    const voices = S.presets.filter((p) => p.category === category.key
      && `${p.name} ${p.desc} ${category.name}`.toLocaleLowerCase(S.language).includes(query));
    if (!voices.length) continue;
    found += voices.length;
    list.append(el("h3", { textContent: category.name }), ...voices.map(voiceRow));
  }
  if (!found) list.append(el("p", { className: "none", textContent: t("Bu adda bir ses yok.") }));
  markActive(false);
}

function voiceRow(preset) {
  const row = el("div", { className: "voice", role: "button", tabIndex: 0, title: preset.desc },
    el("span", { textContent: preset.name }));
  row.dataset.key = preset.key;
  row.onclick = () => act("select", preset.key);
  if (preset.own) {
    const drop = el("button", { className: "drop", textContent: t("Sil") });
    drop.onclick = (event) => {
      event.stopPropagation();
      if (drop.classList.contains("sure")) { act("delete_preset", preset.key); return; }
      drop.classList.add("sure");
      drop.textContent = t("Silinsin mi?");
      setTimeout(() => { drop.classList.remove("sure"); drop.textContent = t("Sil"); }, 3000);
    };
    row.append(drop);
  }
  return row;
}

function markActive(scroll) {
  const cursor = $("#cursor");
  let active = null;
  document.querySelectorAll("#list .voice").forEach((row) => {
    const on = row.dataset.key === S.active;
    row.classList.toggle("on", on);
    row.setAttribute("aria-pressed", on);
    if (on) active = row;
  });
  cursor.style.opacity = active ? 1 : 0;
  if (!active) return;
  cursor.style.transform = `translateY(${active.offsetTop + active.offsetHeight / 2}px)`;
  if (scroll) active.scrollIntoView({ block: "nearest", behavior: calm.matches ? "auto" : "smooth" });
}

/* ---------------------------------------------------------------- düğmeler */
function renderControls(preset) {
  const power = $("#power");
  power.classList.toggle("on", S.running);
  power.disabled = !S.running && S.loading && preset.neural;
  power.firstElementChild.textContent = S.running ? t("Durdur") : power.disabled ? t("Yükleniyor") : t("Başlat");
  document.querySelectorAll(".toggle").forEach((node) => {
    node.classList.toggle("on", S[node.dataset.toggle]);
    node.setAttribute("aria-pressed", S[node.dataset.toggle]);
  });
}

function bindControls() {
  $("#power").onclick = () => act("power");
  document.querySelectorAll(".toggle").forEach((node) => {
    const action = { monitor: "monitor", muted: "mute", bypass: "bypass" }[node.dataset.toggle];
    node.onclick = () => act(action, !S[node.dataset.toggle]);
  });
  $("#list").onkeydown = (event) => {
    const rows = [...document.querySelectorAll("#list .voice")];
    const at = rows.indexOf(document.activeElement);
    if (at < 0) return;
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step) { event.preventDefault(); rows[at + step]?.focus(); }
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); rows[at].click(); }
  };
}

/** Adı imza atar gibi soldan sağa yazar; altındaki çizgi de aynı anda çekilir. */
function sign(name) {
  const node = $("#name");
  const first = shownName === null;
  shownName = name;
  const write = () => {
    if (shownName !== name) return;
    node.classList.remove("write", "gone");
    node.style.transform = "";
    node.textContent = name;
    const { paddingLeft, paddingRight } = getComputedStyle(node.parentElement);
    const room = node.parentElement.clientWidth - parseFloat(paddingLeft) - parseFloat(paddingRight);
    node.style.transform = `scale(${Math.min(1, room / node.offsetWidth)})`;
    void node.offsetWidth;
    node.style.setProperty("--write", `${0.45 + name.length * 0.045}s`);
    node.classList.add("write");
    drawnAt = performance.now();
  };
  node.classList.add("gone");
  setTimeout(write, first ? 0 : 140);
}

function renderStatus() {
  const { latency, load, health } = live;
  let text = t("Kapalı");
  if (S.loading) text = t("Ses modeli yükleniyor");
  else if (S.running && S.muted) text = t("Mikrofon susturuldu");
  else if (S.running && latency) {
    text = fill("Açık, {ms} ms gecikme, yük %{load}", { ms: latency, load });
    if (health === "kötü") text += ". " + t("Bilgisayar yetişemiyor, daha yüksek gecikme seç.");
  } else if (S.running) text = t("Açık");
  if ($("#status").textContent !== text) $("#status").textContent = text;
}

let toastTimer = 0;
function toast(text) {
  const node = $("#toast");
  node.textContent = text;
  node.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.remove("show"), 2200 + text.length * 45);
}

/* ---------------------------------------------------------------- imzanın altındaki canlı çizgi */
const canvas = $("#line");
const ink = canvas.getContext("2d");
let drawnAt = 0;
let wave = new Float32Array(128);

function drawLine(now) {
  requestAnimationFrame(drawLine);
  const ratio = devicePixelRatio || 1;
  const width = canvas.clientWidth, height = canvas.clientHeight;
  if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
  }
  ink.setTransform(ratio, 0, 0, ratio, 0, 0);
  ink.clearRect(0, 0, width, height);
  if (!S || !drawnAt) return;

  const target = live.running && live.wave?.length ? live.wave : null;
  for (let i = 0; i < wave.length; i++) wave[i] += ((target ? target[i] : 0) - wave[i]) * (target ? 0.45 : 0.14);

  const drawn = calm.matches ? 1 : 1 - (1 - Math.min(1, (now - drawnAt) / 1100)) ** 3;
  const middle = height * 0.56, reach = height * 0.42;
  const points = wave.length - 1;
  ink.beginPath();
  for (let i = 0; i <= points; i++) {
    const x = i / points;
    if (x > drawn) break;
    const edge = Math.sin(Math.PI * x) ** 0.6;             // uçlarda çizgiye geri döner
    let y = Math.tanh(wave[i] * 4.5) * edge;
    if (S.loading) y += 0.16 * Math.exp(-(((x - (now / 1500) % 1.3 + 0.15) / 0.045) ** 2));
    ink.lineTo(x * width, middle - y * reach);
  }
  ink.lineWidth = 1.6;
  ink.lineJoin = ink.lineCap = "round";
  ink.strokeStyle = S.muted && S.running ? "#666" : "#fff";
  ink.stroke();
}

/* ---------------------------------------------------------------- döngü ve olaylar */
async function loop() {
  try {
    live = await api().tick();
    live.events.forEach((event) => toast(event.text));
    if (live.revision !== S.revision) render(await api().state());
    else renderStatus();
  } catch { /* pencere kapanıyor */ }
  setTimeout(loop, live.running ? 33 : 150);
}
