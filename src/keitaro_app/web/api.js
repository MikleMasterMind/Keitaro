/**
 * @typedef {{id: number, name: string}} CatalogEntry
 * @typedef {{domains: CatalogEntry[], groups: CatalogEntry[], sources: CatalogEntry[], offers: CatalogEntry[]}} CampaignCatalogs
 * @typedef {{name: string, country: string, offer_id: number, domain_id: number, group_id: number, source_id: number}} CampaignFields
 * @typedef {CampaignFields & {operation_id: string}} CampaignCreate
 * @typedef {{id: number, url: string, operation_id: string}} CampaignCreated
 * @typedef {CatalogEntry & {state: string | null}} CampaignSummary
 * @typedef {{offer_id: number, state: string, pinned_share: number | null}} OfferAssignment
 * @typedef {OfferAssignment & {name: string, share: number}} OfferView
 * @typedef {CatalogEntry & {state: string | null, editable: boolean, version: string, offers: OfferView[], clicks_today: number | null}} StreamView
 * @typedef {{streams: StreamView[], catalog: CatalogEntry[], timezone: string}} CampaignStreams
 * @typedef {{version: string, offers: OfferAssignment[]}} SaveOffers
 * @typedef {{detail?: string | {msg: string}[]}} ApiError
 */

/**
 * Send a JSON API request and surface any server error as a readable message.
 * @param {string} path
 * @param {"GET" | "POST" | "PUT"} [method]
 * @param {CampaignCreate | SaveOffers} [payload]
 * @returns {Promise<unknown>}
 */
export async function api(path, method = "GET", payload) {
  /** @type {RequestInit} */
  const options = { method, cache: "no-store" };
  if (payload !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(payload);
  }
  const response = await fetch(path, options);
  /** @type {unknown} */
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = /** @type {ApiError | null} */ (data)?.detail;
    const message = Array.isArray(detail) ? detail.map(item => item.msg).join(" ") : detail;
    throw new Error(message || `Ошибка запроса (HTTP ${response.status}).`);
  }
  return data;
}

/**
 * Display or clear a status message and mark errors for styling.
 * @param {HTMLElement} element
 * @param {string} [message]
 * @param {boolean} [error]
 * @returns {void}
 */
export function status(element, message = "", error = false) {
  element.hidden = !message;
  element.textContent = message;
  element.dataset.error = String(error);
}

/**
 * Rebuild a select control and keep the requested ID selected if it is available.
 * @param {HTMLSelectElement} select
 * @param {readonly CatalogEntry[]} items
 * @param {string} placeholder
 * @param {number | string} [selected]
 * @returns {void}
 */
export function options(select, items, placeholder, selected = "") {
  select.replaceChildren(new Option(placeholder, ""));
  for (const item of items) select.add(new Option(item.name, String(item.id)));
  select.value = String(selected);
  if (select.selectedIndex < 0) select.selectedIndex = 0;
}

/**
 * Find a required element and optionally verify its tag.
 * @overload
 * @param {string} id
 * @returns {HTMLElement}
 */
/**
 * @template {keyof HTMLElementTagNameMap} Tag
 * @overload
 * @param {string} id
 * @param {Tag} tag
 * @returns {HTMLElementTagNameMap[Tag]}
 */
/**
 * @param {string} id
 * @param {keyof HTMLElementTagNameMap} [tag]
 * @returns {HTMLElement}
 */
export function element(id, tag) {
  const node = document.getElementById(id);
  if (!node || (tag && node.localName !== tag)) {
    throw new Error(`Missing or invalid element #${id}`);
  }
  return node;
}

/**
 * Convert a caught value to a status message.
 * @param {unknown} error
 * @returns {string}
 */
export function errorMessage(error) {
  return error instanceof Error ? error.message : String(error);
}
