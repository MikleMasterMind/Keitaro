import { element } from "./api.js";
import { loadCatalogs } from "./create.js";
import { loadCampaigns } from "./editor.js";

/**
 * Show the screen selected by the URL hash and initialize the editor on entry.
 * @returns {void}
 */
function navigate() {
  const screen = location.hash === "#editor" ? "editor" : "create";
  for (const item of document.querySelectorAll("a[data-screen]")) {
    if (!(item instanceof HTMLElement) || !item.dataset.screen) continue;
    const current = item.dataset.screen === screen;
    element(item.dataset.screen).hidden = !current;
    if (current) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  if (screen === "editor") loadCampaigns();
}

window.addEventListener("hashchange", navigate);
loadCatalogs();
navigate();
