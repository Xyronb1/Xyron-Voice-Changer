"use strict";
// Ana pencere. Durum Python tarafında tutulur (controller.py), ortak parçalar common.js içinde.

let tab = 0;
let dragging = false;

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
  translateTexts();
  document.querySelectorAll("[data-ph]").forEach((n) => {
    n.placeholder = t(n.dataset.ph);
    n.setAttribute("aria-label", n.placeholder);
  });
  const next = Object.keys(S.languages).find((code) => code !== S.language);
  $("#lang").textContent = S.languages[next];
  $("#lang").onclick = () => act("language", next);
}

function renderStage() {
  const preset = S.presets.find((p) => p.key === S.active);
  if (preset.name !== shownName && !document.body.classList.contains("booting")) sign(preset.name);
  $("#desc").textContent = preset.desc;
  renderControls(preset);
  $("#test").disabled = !S.running || S.testing;
  $("#noCable").hidden = S.devices.has_cable || !S.devices.api;
  renderStatus();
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

/* ---------------------------------------------------------------- olaylar */
function bind() {
  bindControls();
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
