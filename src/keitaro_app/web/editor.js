import { api, element, errorMessage, options, status } from "./api.js";

/** @typedef {import("./api.js").CampaignSummary} CampaignSummary */
/** @typedef {import("./api.js").CampaignStreams} CampaignStreams */
/** @typedef {import("./api.js").OfferView} OfferView */
/** @typedef {import("./api.js").SaveOffers} SaveOffers */
/** @typedef {import("./api.js").StreamView} StreamView */

const campaign = element("campaign-select", "select");
const streamSelect = element("stream-select", "select");
const reload = element("reload-streams", "button");
const card = element("stream-card");
const table = element("offer-table");
const rows = element("offer-rows", "tbody");
const offerSelect = element("offer-select", "select");
const save = element("save-offers", "button");
const cancel = element("cancel-offers", "button");
const add = element("add-offer", "button");
const feedback = element("editor-status");

/** @type {CampaignStreams | null} */
let data = null;
/** @type {StreamView | null} */
let baseline = null;
/** @type {OfferView[]} */
let draft = [];
let draftError = "";
let busy = false;
let campaignsLoaded = false;

/**
 * Compare offer membership, activation and pinned shares independently of display order.
 * @returns {boolean}
 */
function dirty() {
  if (!baseline) return false;
  const original = new Map(baseline.offers.map(offer => [offer.offer_id, offer]));
  return original.size !== draft.length || draft.some(offer => {
    const saved = original.get(offer.offer_id);
    return saved?.state !== offer.state || saved.pinned_share !== offer.pinned_share;
  });
}

/**
 * Recalculate draft shares and place disabled offers below active ones.
 * @param {Omit<OfferView, "share">[]} offers
 * @param {boolean} [keepRows]
 * @returns {void}
 */
function setDraft(offers, keepRows = false) {
  const active = offers.filter(offer => offer.state === "active");
  const disabled = offers.filter(offer => offer.state !== "active");
  const automaticCount = active.filter(offer => offer.pinned_share === null).length;
  const remaining = 100 - active.reduce((sum, offer) => sum + (offer.pinned_share ?? 0), 0);
  const share = automaticCount ? Math.floor(Math.max(0, remaining) / automaticCount) : 0;
  const remainder = automaticCount ? Math.max(0, remaining) % automaticCount : 0;
  let automaticIndex = 0;
  draft = [
    ...active.map(offer => ({
      ...offer,
      share: offer.pinned_share ?? share + Number(automaticIndex++ < remainder),
    })),
    ...disabled.map(offer => ({ ...offer, share: 0 })),
  ];
  draftError = "";
  if (baseline && !dirty()) {
    draft = structuredClone(baseline.offers);
  } else if (!active.length) {
    draftError = "Добавьте или восстановите активный оффер.";
  } else if (active.some(({ pinned_share }) => pinned_share !== null
      && (!Number.isInteger(pinned_share) || pinned_share < 1 || pinned_share > 100))) {
    draftError = "Введите целое число от 1 до 100 для закреплённой доли.";
  } else if (remaining < 0) {
    draftError = "Закреплённые доли в сумме превышают 100%.";
  } else if (!automaticCount && remaining !== 0) {
    draftError = "Если все доли закреплены, их сумма должна быть 100%.";
  }
  status(feedback);
  if (!keepRows) {
    render();
    return;
  }
  renderDraftStatus(dirty());
  for (const offer of draft) {
    const value = rows.querySelector(`[data-automatic-share="${offer.offer_id}"]`);
    if (value) value.textContent = draftError ? "—" : `${offer.share}%`;
  }
}

/**
 * Update one pin in the draft and recalculate automatic shares.
 * @param {number} id
 * @param {number | null} value
 * @param {boolean} [keepRows]
 * @returns {void}
 */
function setPin(id, value, keepRows = false) {
  setDraft(draft.map(offer => offer.offer_id === id ? { ...offer, pinned_share: value } : offer), keepRows);
}

/**
 * Render a share and its pin controls for an active offer.
 * @param {HTMLTableCellElement} cell
 * @param {OfferView} offer
 * @returns {void}
 */
function renderShare(cell, offer) {
  if (offer.state !== "active" || !baseline?.editable) {
    cell.textContent = `${offer.share}%`;
    return;
  }
  const controls = document.createElement("div");
  controls.className = "share-controls";
  const pinned = offer.pinned_share !== null;
  const button = document.createElement("button");
  button.type = "button";
  button.disabled = busy;
  button.dataset.pin = String(offer.offer_id);
  button.textContent = pinned ? "Снять" : "Закрепить";
  button.setAttribute("aria-label", `${pinned ? "Снять закрепление" : "Закрепить долю"} — ${offer.name}`);
  if (pinned) {
    const input = document.createElement("input");
    input.type = "number";
    input.min = "1";
    input.max = "100";
    input.step = "1";
    input.required = true;
    input.disabled = busy;
    input.value = Number.isFinite(offer.pinned_share) ? String(offer.pinned_share) : "";
    input.dataset.share = String(offer.offer_id);
    input.setAttribute("aria-label", `Закреплённая доля в процентах — ${offer.name}`);
    input.addEventListener("input", () => setPin(offer.offer_id, input.valueAsNumber, true));
    input.addEventListener("keydown", event => { if (event.key === "Enter") input.blur(); });
    const value = document.createElement("span");
    value.className = "share-value";
    value.append(input, "%");
    controls.append(value);
  } else {
    const value = document.createElement("span");
    value.dataset.automaticShare = String(offer.offer_id);
    value.textContent = draftError ? "—" : `${offer.share}%`;
    controls.append(value);
  }
  button.addEventListener("click", () => {
    const current = draft.find(item => item.offer_id === offer.offer_id);
    if (!current) return;
    setPin(offer.offer_id, pinned ? null : Math.max(1, current.share));
    const target = pinned ? `button[data-pin="${offer.offer_id}"]` : `input[data-share="${offer.offer_id}"]`;
    const nextControl = rows.querySelector(target);
    if (nextControl instanceof HTMLElement) nextControl.focus();
  });
  controls.append(button);
  cell.append(controls);
}

/**
 * Show the current draft state and enable actions according to validation.
 * @param {boolean} changed
 * @returns {void}
 */
function renderDraftStatus(changed) {
  table.classList.toggle("unsaved", changed);
  campaign.disabled = busy || changed;
  streamSelect.disabled = busy || changed || !data?.streams.length;
  save.disabled = busy || !changed || Boolean(draftError);
  cancel.disabled = busy || !changed;
  element("draft-status").textContent = changed
    ? `Есть несохранённые изменения.${draftError ? ` ${draftError}` : ""}`
    : "";
}

/**
 * Render the selected flow, its offer draft and the available actions.
 * @returns {void}
 */
function render() {
  renderDraftStatus(dirty());
  reload.disabled = busy;
  card.hidden = !baseline;
  rows.replaceChildren();
  if (!baseline || !data) return;

  element("stream-name").textContent = baseline.name;
  element("stream-status").textContent = baseline.state === "disabled" ? "Поток деактивирован" : "Поток активен";
  element("click-label").textContent = `Клики за сегодня · ${data.timezone}`;
  element("click-count").textContent = baseline.clicks_today === null
    ? "Нет данных" : baseline.clicks_today.toLocaleString("ru-RU");
  element("read-only").hidden = baseline.editable;
  element("offer-controls").hidden = !baseline.editable;

  const ids = new Set(draft.map(offer => offer.offer_id));
  const available = data.catalog.filter(offer => !ids.has(offer.id));
  options(offerSelect, available, available.length ? "Выберите оффер" : "Нет доступных офферов", offerSelect.value);
  offerSelect.disabled = busy || !available.length;
  add.disabled = offerSelect.disabled;
  for (const offer of draft) {
    const row = rows.insertRow();
    const active = offer.state === "active";
    if (!active) row.className = "inactive";
    row.insertCell().textContent = offer.name;
    renderShare(row.insertCell(), offer);
    row.insertCell().textContent = active ? "Активен" : "Деактивирован";
    const button = document.createElement("button");
    button.type = "button";
    button.disabled = busy;
    button.dataset.offerId = String(offer.offer_id);
    button.className = active ? "remove" : "";
    button.textContent = active ? "Удалить" : "Восстановить";
    button.setAttribute("aria-label", `${button.textContent} — ${offer.name}`);
    row.insertCell().append(button);
    button.addEventListener("click", () => {
      const others = draft.filter(item => item.offer_id !== offer.offer_id);
      setDraft([...others, { ...offer, state: active ? "disabled" : "active", pinned_share: null }]);
      const updated = rows.querySelector(`button[data-offer-id="${offer.offer_id}"]`);
      if (updated instanceof HTMLButtonElement) updated.focus();
    });
  }
  if (!draft.length) {
    const cell = rows.insertRow().insertCell();
    cell.colSpan = 4;
    cell.textContent = "В потоке пока нет офферов.";
  }
}

/**
 * Set the selected flow snapshot and start a fresh draft from it.
 * @param {number | string} id
 * @returns {void}
 */
function selectStream(id) {
  baseline = data?.streams.find(stream => stream.id === Number(id)) ?? null;
  draft = structuredClone(baseline?.offers ?? []);
  draftError = "";
  render();
}

/**
 * Populate the campaign selector without interrupting pending edits.
 * @param {{refresh?: boolean}} [settings]
 * @returns {Promise<void>}
 */
export async function loadCampaigns({ refresh = false } = {}) {
  if (busy || dirty() || (campaignsLoaded && !refresh)) return;
  busy = true;
  render();
  status(feedback, "Загружаем кампании…");
  try {
    const list = /** @type {CampaignSummary[]} */ (await api("/api/campaigns"));
    const selected = campaign.value;
    options(campaign, list.map(item => ({ ...item, name: `${item.name} · #${item.id}` })), "Выберите кампанию", selected);
    campaignsLoaded = true;
    status(feedback, list.length ? "" : "В Keitaro пока нет кампаний.");
  } catch (error) {
    status(feedback, errorMessage(error), true);
  } finally {
    busy = false;
    render();
  }
}

/**
 * Fetch the selected campaign's flows and select an editable flow when possible.
 * @returns {Promise<void>}
 */
async function loadStreams() {
  const previousId = streamSelect.value;
  data = null;
  selectStream("");
  options(streamSelect, [], "Выберите поток");
  if (!campaign.value) return;
  busy = true;
  render();
  status(feedback, "Загружаем потоки и статистику…");
  try {
    data = /** @type {CampaignStreams} */ (await api(`/api/campaigns/${campaign.value}/streams`));
    const defaultStream = data.streams.find(stream => stream.editable) ?? data.streams[0];
    const selected = data.streams.some(stream => String(stream.id) === previousId) ? previousId : defaultStream?.id;
    options(streamSelect, data.streams, "Выберите поток", selected);
    selectStream(streamSelect.value);
    status(feedback, data.streams.length ? "" : "У кампании пока нет потоков.");
  } catch (error) {
    status(feedback, errorMessage(error), true);
  } finally {
    busy = false;
    render();
  }
}

campaign.addEventListener("change", loadStreams);
streamSelect.addEventListener("change", () => { status(feedback); selectStream(streamSelect.value); });

/** Reload the current selection after confirming any unsaved edits can be discarded. */
reload.addEventListener("click", () => {
  if (dirty() && !window.confirm("Сбросить черновик и загрузить данные из Keitaro?")) return;
  if (campaign.value) loadStreams();
  else loadCampaigns({ refresh: true });
});
cancel.addEventListener("click", () => { status(feedback); if (baseline) selectStream(baseline.id); });

/** Add a catalog offer to the local draft. */
element("add-form", "form").addEventListener("submit", event => {
  event.preventDefault();
  const offer = data?.catalog.find(item => item.id === Number(offerSelect.value));
  if (!offer || draft.some(item => item.offer_id === offer.id)) return;
  setDraft([...draft, { offer_id: offer.id, name: offer.name, state: "active", pinned_share: null }]);
});

/** Save the versioned draft and use the confirmed response as the new baseline. */
save.addEventListener("click", async () => {
  const selected = baseline;
  if (!selected || !data || save.disabled) return;
  busy = true;
  render();
  status(feedback, "Сохраняем изменения в Keitaro…");
  try {
    /** @type {SaveOffers} */
    const changes = {
      version: selected.version,
      offers: draft.map(({ offer_id, state, pinned_share }) => ({ offer_id, state, pinned_share })),
    };
    const path = `/api/campaigns/${campaign.value}/streams/${selected.id}/offers`;
    const result = /** @type {StreamView} */ (await api(path, "PUT", changes));
    result.clicks_today = selected.clicks_today;
    data.streams = data.streams.map(stream => stream.id === result.id ? result : stream);
    selectStream(result.id);
    status(feedback, "Изменения сохранены в Keitaro.");
  } catch (error) {
    status(feedback, errorMessage(error), true);
  } finally {
    busy = false;
    render();
  }
});

document.addEventListener("campaign-created", () => { campaignsLoaded = false; });
