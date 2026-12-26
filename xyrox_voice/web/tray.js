"use strict";
// Pencere kapalıyken sağ alttaki simgeden açılan hızlı panel ve sağ tık menüsü.

function render(state) {
  const old = S;
  S = state;
  if (old?.language !== state.language) translateTexts();
  const key = (s) => JSON.stringify([s.language, s.presets]);
  if (!old || key(old) !== key(state)) renderList();
  markActive(old?.active !== state.active);
  const preset = S.presets.find((p) => p.key === S.active);
  if (document.body.dataset.mode === "panel" && preset.name !== shownName) sign(preset.name);
  renderControls(preset);
  renderStatus();
}

/** ui.py çağırır: simgeye sol tıkta "panel", sağ tıkta "menu". */
async function openAs(mode) {
  document.body.dataset.mode = mode;
  document.body.classList.remove("enter");
  void document.body.offsetWidth;
  document.body.classList.add("enter");
  $("#toast").classList.remove("show");
  document.activeElement?.blur();
  render(await api().state());
  settle();
}

/** Ad ve liste pencerenin boyutuna göre yerleşir; gizliyken gelen boyut geç işlenebilir. */
function settle() {
  if (document.body.dataset.mode !== "panel") return;
  shownName = null;
  sign(S.presets.find((p) => p.key === S.active).name);
  markActive(false);
  $("#list .voice.on")?.scrollIntoView({ block: "center" });
}

async function start() {
  await Promise.all([document.fonts.load("20px Signature"), document.fonts.load("20px Hanken")]);
  bindControls();
  document.querySelectorAll("[data-call]").forEach((node) => {
    node.onclick = () => api()[node.dataset.call]();
  });
  addEventListener("resize", settle);
  addEventListener("contextmenu", (event) => event.preventDefault());
  addEventListener("keydown", (event) => {
    if (event.key === "Escape") api().dismiss();
    const items = document.body.dataset.mode === "menu" ? [...document.querySelectorAll("#menu button")] : [];
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!step || !items.length) return;
    const at = items.indexOf(document.activeElement);
    items[at < 0 ? (step > 0 ? 0 : items.length - 1) : (at + step + items.length) % items.length].focus();
  });
  render(await api().state());
  requestAnimationFrame(drawLine);
  loop();
  api().panel_ready();
}
if (window.pywebview?.api?.state) start();
else addEventListener("pywebviewready", start, { once: true });
