"use strict";
// Durum Python tarafında tutulur (controller.py). Burası onu çizer ve eylemleri iletir.

const $ = (selector) => document.querySelector(selector);
const el = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
};
const calm = matchMedia("(prefers-reduced-motion: reduce)");
let S = null;               // son durum
let live = {};              // son tick
let tab = 0;
let dragging = false;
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

/* ---------------------------------------------------------------- çizim */
function render(state) {
  const languageChanged = S?.language !== state.language;
  const old = S;
  S = state;
  if (languageChanged) translatePage();
  const key = (s) => JSON.stringify([s.language, s.presets]);
  if (!old || key(old) !== key(state)) renderList();
  markActive(old?.active !== state.active);
  renderStage();
  if (!dragging) renderTune(!old || old.active !== state.active || languageChanged);
  renderSettings();
}

function translatePage() {
  document.documentElement.lang = S.language;
  document.querySelectorAll("[data-t]").forEach((n) => { n.textContent = t(n.dataset.t); });
  document.querySelectorAll("[data-ph]").forEach((n) => {
    n.placeholder = t(n.dataset.ph);
    n.setAttribute("aria-label", n.placeholder);
  });
  const next = Object.keys(S.languages).find((code) => code !== S.language);
  $("#lang").textContent = S.languages[next];
  $("#lang").onclick = () => act("language", next);
}

function renderList() {
  const query = $("#search").value.trim().toLocaleLowerCase(S.language);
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

function renderStage() {
  const preset = S.presets.find((p) => p.key === S.active);
  if (preset.name !== shownName && !document.body.classList.contains("booting")) sign(preset.name);
  $("#desc").textContent = preset.desc;
  const power = $("#power");
  power.classList.toggle("on", S.running);
  power.disabled = !S.running && S.loading && preset.neural;
  power.firstElementChild.textContent = S.running ? t("Durdur") : power.disabled ? t("Yükleniyor") : t("Başlat");
  document.querySelectorAll(".toggle").forEach((node) => {
    node.classList.toggle("on", S[node.dataset.toggle]);
    node.setAttribute("aria-pressed", S[node.dataset.toggle]);
  });
  $("#test").disabled = !S.running || S.testing;
  $("#noCable").hidden = S.devices.has_cable || !S.devices.api;
  renderStatus();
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
    const room = node.parentElement.clientWidth - 80;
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

/* ---------------------------------------------------------------- ince ayar */
function renderTune(animate) {
  const tabs = $("#tabs");
  tabs.replaceChildren(...S.params.map((section, i) => {
    const button = el("button", { textContent: section.title, className: i === tab ? "on" : "" });
    button.setAttribute("role", "tab");
    button.setAttribute("aria-selected", i === tab);
    button.onclick = () => { tab = i; renderTune(true); };
    return button;
  }));
  const rows = $("#rows");
  const params = S.params[tab].rows;
  const same = !animate && rows.children.length === params.length
    && params.every((p, i) => rows.children[i].dataset.name === p.name);
  if (same) params.forEach((p, i) => paintParam(rows.children[i], p));
  else rows.replaceChildren(...params.map(paramRow));
  showModified(S.modified);
}

function paramRow(param, index) {
  const input = el("input", { type: "range", min: param.min, max: param.max, step: param.step });
  input.setAttribute("aria-label", param.label);
  const row = el("label", { className: "param" }, el("span", { textContent: param.label }), el("output"), input);
  row.dataset.name = param.name;
  row.style.setProperty("--i", index);
  const send = async () => {
    param.value = +input.value;
    paintParam(row, param);
    const result = await api().act("param", param.name, param.value);
    param.text = result.text;
    paintParam(row, param);
    showModified(result.modified);
  };
  input.onpointerdown = () => { dragging = true; };
  input.onpointerup = input.onpointercancel = () => { dragging = false; };
  input.oninput = send;
  row.ondblclick = () => { input.value = param.base; send(); };
  row.title = t("Çift tıkla: başlangıç değerine dön");
  paintParam(row, param);
  return row;
}

/** Dolu çizgi başlangıç değerinden şimdiki değere uzanır: neyin değiştiği bakınca görülür. */
function paintParam(row, param) {
  const input = row.querySelector("input");
  if (!dragging) input.value = param.value;
  const at = (v) => (v - param.min) / (param.max - param.min);
  const [a, b] = [at(param.base), at(param.value)].sort((x, y) => x - y);
  const span = b - a;
  input.style.setProperty("--span", `${span * 100}%`);
  input.style.setProperty("--from", `${span < 1 ? a / (1 - span) * 100 : 0}%`);
  row.querySelector("output").textContent = param.text;
  row.classList.toggle("changed", Math.abs(param.value - param.base) > 1e-6);
}

function showModified(modified) {
  const form = $("#saveForm");
  form.classList.toggle("show", modified);
  form.inert = !modified;
  if (!modified) form.classList.remove("naming");
}

/* ---------------------------------------------------------------- bağlantı */
function options(select, items, value, none) {
  const wanted = [...(none ? [{ key: "", name: none }] : []), ...items];
  const signature = JSON.stringify(wanted);
  if (select.dataset.items !== signature) {
    select.dataset.items = signature;
    select.replaceChildren(...wanted.map((i) => el("option", { value: i.key, textContent: i.name })));
  }
  select.value = value;
}

function renderSettings() {
  const d = S.devices;
  const named = (names) => names.map((name) => ({ key: name, name }));
  options($("[data-device=mic]"), named(d.inputs), d.chosen.mic, d.inputs.length ? "" : t("Bulunamadı"));
  options($("[data-device=cable]"), named(d.outputs), d.chosen.cable, t("Yok"));
  options($("[data-device=monitor]"), named(d.outputs), d.chosen.monitor, t("Yok"));
  options($("[data-device=api]"), named(d.apis), d.api);
  options($("#quality"), S.qualities, S.quality);
  $("#gpu").classList.toggle("on", S.gpu);
  $("#gpu").setAttribute("aria-checked", S.gpu);
  $("#gpu").setAttribute("aria-label", t("Ekran kartını kullan"));
  $("#gpu").disabled = $("#quality").disabled = S.loading;
  $("[data-act=convert]").disabled = S.converting;
  $("#hotkeys").replaceChildren(...S.hotkeys.flatMap((h) =>
    [el("dt", { textContent: h.name }), el("dd", { textContent: h.keys })]));
  $("#version").textContent = `${S.app} ${S.version}`;
}

function openSettings(open) {
  document.body.classList.toggle("settings-open", open);
  $("#settings").inert = !open;
  $("#settings").setAttribute("aria-hidden", !open);
  (open ? $("#closeSettings") : $("#openSettings")).focus({ preventScroll: true });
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

function bind() {
  $("#power").onclick = () => act("power");
  document.querySelectorAll(".toggle").forEach((node) => {
    const action = { monitor: "monitor", muted: "mute", bypass: "bypass" }[node.dataset.toggle];
    node.onclick = () => act(action, !S[node.dataset.toggle]);
  });
  $("#test").onclick = () => act("test");
  $("#reset").onclick = () => act("reset");
  $("#search").oninput = renderList;
  $("#saveForm").onsubmit = async (event) => {
    event.preventDefault();
    const form = $("#saveForm"), name = $("#saveName");
    if (!form.classList.contains("naming")) { form.classList.add("naming"); name.focus(); return; }
    if (!name.value.trim()) { form.classList.remove("naming"); return; }
    await act("save_preset", name.value);
    name.value = "";
    form.classList.remove("naming");
  };
  $("#openSettings").onclick = () => openSettings(true);
  $("#closeSettings").onclick = $("#veil").onclick = () => openSettings(false);
  document.querySelectorAll("[data-device]").forEach((select) => {
    select.onchange = () => act("device", select.dataset.device, select.value);
  });
  $("#quality").onchange = (event) => act("quality", event.target.value);
  $("#gpu").onclick = () => act("gpu", !S.gpu);
  $("[data-act=refresh]").onclick = () => act("refresh_devices");
  $("[data-act=convert]").onclick = () => api().convert();
  $("[data-act=cable]").onclick = () => api().install_cable();
  $("#list").onkeydown = (event) => {
    const rows = [...document.querySelectorAll("#list .voice")];
    const at = rows.indexOf(document.activeElement);
    if (at < 0) return;
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step) { event.preventDefault(); rows[at + step]?.focus(); }
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); rows[at].click(); }
  };
  addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    if (document.body.classList.contains("settings-open")) openSettings(false);
    else $("#saveForm").classList.remove("naming");
  });
  addEventListener("resize", () => { if (S) { const name = shownName; shownName = null; sign(name); markActive(false); } });
}

async function start() {
  const mark = $(".mark");
  await Promise.all([document.fonts.load("20px Signature"), document.fonts.load("20px Hanken"), mark.decode()]);
  bind();
  render(await api().state());
  await intro(mark);
  requestAnimationFrame(drawLine);
  loop();
}

const frame = () => new Promise(requestAnimationFrame);

/** Açılış penceresindeki imza burada aynı yerde durur, sonra sol üstteki yerine süzülür. */
async function intro(mark) {
  const place = () => {
    const box = mark.getBoundingClientRect();
    const width = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--intro"));
    const x = innerWidth / 2 - (box.left + box.width / 2), y = innerHeight / 2 - (box.top + box.height / 2);
    return `translate(${x}px, ${y}px) scale(${width / box.width})`;
  };
  await api().page_ready();                 // imzanın yazılması bitince döner
  const centred = place();
  mark.style.transform = centred;
  document.body.classList.remove("waiting");
  await frame(); await frame();
  await api().painted();                    // açılış penceresi artık kapanabilir
  mark.style.transform = "";
  if (!calm.matches) {
    mark.animate([{ transform: centred }, { transform: "none" }], { duration: 950, easing: "cubic-bezier(.7, 0, .15, 1)" });
    await new Promise((done) => setTimeout(done, 380));
  }
  document.body.classList.remove("booting");
  sign(S.presets.find((p) => p.key === S.active).name);
}
if (window.pywebview?.api?.state) start();
else addEventListener("pywebviewready", start, { once: true });
