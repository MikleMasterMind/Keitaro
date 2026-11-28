import { api, element, errorMessage, options, status } from "./api.js";

/** @typedef {import("./api.js").CampaignFields} CampaignFields */
/** @typedef {import("./api.js").CampaignCreate} CampaignCreate */
/** @typedef {import("./api.js").CampaignCreated} CampaignCreated */
/** @typedef {import("./api.js").CampaignCatalogs} CampaignCatalogs */

const form = element("create-form", "form");
const submit = element("create-submit", "button");
const reload = element("reload-catalogs", "button");
const feedback = element("create-status");
const link = element("campaign-link", "a");
const offerSearch = element("create-offer-search", "input");
const offerSelect = element("create-offer", "select");
const offerEmpty = element("create-offer-empty");
const pendingKey = "keitaro.pendingCampaign";
let loaded = false;
/** @type {CampaignCatalogs["offers"]} */
let offers = [];
/** @type {CampaignCreate | null} */
let pending = JSON.parse(sessionStorage.getItem(pendingKey) || "null");

/** @param {number | string} selected */
function showOffers(selected = offerSelect.value) {
  const prefix = offerSearch.value.trim().toLocaleLowerCase("ru");
  const matches = offers.filter(offer => offer.name.toLocaleLowerCase("ru").startsWith(prefix));
  if (!prefix && pending && !offers.some(offer => offer.id === pending?.offer_id)) {
    matches.push({ id: pending.offer_id, name: "Оффер из предыдущей попытки" });
  }
  offerSelect.replaceChildren();
  for (const offer of matches) {
    offerSelect.add(new Option(`${offer.name} (#${offer.id})`, String(offer.id)));
  }
  offerSelect.value = String(selected);
  offerEmpty.hidden = matches.length > 0;
}

offerSearch.addEventListener("input", () => showOffers());

/**
 * Generate a version 4 UUID for a campaign creation request.
 * @returns {string}
 */
function uuid() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
}

/**
 * Load creation choices and restore any pending campaign request in this tab.
 * @returns {Promise<void>}
 */
export async function loadCatalogs() {
  status(feedback, "Загружаем справочники Keitaro…");
  reload.hidden = true;
  try {
    const catalogs = /** @type {CampaignCatalogs} */ (await api("/api/catalogs"));
    const fields = /** @type {const} */ ([
      ["domain_id", "domains"], ["group_id", "groups"], ["source_id", "sources"],
    ]);
    for (const [field, catalog] of fields) {
      const select = form.elements.namedItem(field);
      if (!(select instanceof HTMLSelectElement)) continue;
      options(select, catalogs[catalog], "Выберите значение", pending?.[field] ?? select.value);
    }
    for (const field of /** @type {const} */ (["name", "country"])) {
      const input = form.elements.namedItem(field);
      if (pending && input instanceof HTMLInputElement && !input.value) input.value = String(pending[field]);
    }
    offers = catalogs.offers;
    showOffers(pending?.offer_id ?? offerSelect.value);
    loaded = fields.every(([, catalog]) => catalogs[catalog].length) && (offers.length > 0 || pending !== null);
    status(feedback, loaded ? "" : "Один или несколько справочников пусты.", !loaded);
  } catch (error) {
    loaded = false;
    status(feedback, errorMessage(error), true);
  }
  reload.hidden = loaded;
  submit.disabled = !loaded;
}

reload.addEventListener("click", loadCatalogs);

/** Submit the campaign form, reusing the operation ID for identical values. */
form.addEventListener("submit", async event => {
  event.preventDefault();
  if (!loaded) return;
  const data = new FormData(form);
  /** @type {CampaignFields} */
  const command = {
    name: String(data.get("name") ?? "").trim(),
    country: String(data.get("country") ?? "").toUpperCase(),
    offer_id: Number(data.get("offer_id")),
    domain_id: Number(data.get("domain_id")),
    group_id: Number(data.get("group_id")),
    source_id: Number(data.get("source_id")),
  };
  const previous = pending;
  const fields = /** @type {(keyof CampaignFields)[]} */ (Object.keys(command));
  const operationId = previous && fields.every(key => previous[key] === command[key])
    ? previous.operation_id : uuid();
  pending = { ...command, operation_id: operationId };
  sessionStorage.setItem(pendingKey, JSON.stringify(pending));
  const inputs = [
    ...form.querySelectorAll("input"),
    ...form.querySelectorAll("select"),
    ...form.querySelectorAll("button"),
  ];
  inputs.forEach(input => { input.disabled = true; });
  link.hidden = true;
  status(feedback, "Создаём кампанию и проверяем потоки…");
  try {
    const result = /** @type {CampaignCreated} */ (await api("/api/campaigns", "POST", pending));
    sessionStorage.removeItem(pendingKey);
    pending = null;
    form.reset();
    showOffers("");
    status(feedback, `Кампания #${result.id} создана.`);
    link.href = result.url;
    link.textContent = result.url;
    link.hidden = false;
    document.dispatchEvent(new Event("campaign-created"));
  } catch (error) {
    status(feedback, errorMessage(error), true);
  } finally {
    inputs.forEach(input => { input.disabled = false; });
  }
});
