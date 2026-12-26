"use strict";
// Texte von yt-dlp (Titel, Fehler) kommen von fremden Seiten: nur mit textContent einsetzen.

const $ = (id) => document.getElementById(id);
const FINAL = ["done", "error", "cancelled"];
const STORE = "video-downloader-jobs";

let video = null;        // { url, title, heights, ... } der aktuellen Vorschau
let request = null;      // laufender Metadaten-Abruf
const jobs = new Map();  // Job-ID -> { title, status, row }

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, options.body
      ? { ...options, headers: { "Content-Type": "application/json" }, body: JSON.stringify(options.body) }
      : options);
  } catch (cause) {
    if (cause.name === "AbortError") throw cause;
    throw { code: "offline", message: "Die App antwortet nicht. Läuft der Server in PowerShell noch?" };
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) throw data?.error ?? { code: "internal", message: "Unerwarteter Fehler in der App." };
  return data;
}

function showError(error) {
  $("error").hidden = !error;
  $("url").setAttribute("aria-invalid", String(["invalid_url", "private_host", "host_not_found"].includes(error?.code)));
  if (!error) return;
  $("error-message").textContent = error.message;
  $("error-details").hidden = !error.detail;
  $("error-detail").textContent = error.detail ?? "";
}

function formatTime(seconds) {
  const s = Math.round(seconds);
  const parts = s >= 3600 ? [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60] : [Math.floor(s / 60), s % 60];
  return parts.map((part, i) => (i ? String(part).padStart(2, "0") : part)).join(":");
}

const formatNumber = (value, digits) => value.toLocaleString("de-DE", { maximumFractionDigits: digits });

// Vorschau

$("url-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const url = $("url").value.trim();
  request?.abort();
  const current = request = new AbortController();
  video = null;
  $("preview").hidden = true;
  showError(null);
  if (!url) {
    showError({ code: "invalid_url", message: "Füge zuerst die Adresse eines Videos ein." });
    $("url").focus();
    return;
  }
  $("loading").hidden = false;
  $("announcer").textContent = "Infos zum Video werden geladen";
  try {
    const info = await api("/api/info", { method: "POST", body: { url }, signal: current.signal });
    if (current === request) showPreview({ ...info, url });
  } catch (error) {
    if (current === request && error.name !== "AbortError") {
      showError(error);
      if (error.code === "login_required") suggestLogin(url);
    }
  } finally {
    if (current === request) $("loading").hidden = true;
  }
});

function showPreview(info) {
  video = info;
  $("title").textContent = info.title;
  $("channel").textContent = info.channel ?? "";
  $("duration").textContent = info.duration ? formatTime(info.duration) : "";
  $("thumbnail").hidden = !info.thumbnail;
  if (info.thumbnail) $("thumbnail").src = info.thumbnail;
  else $("thumbnail").removeAttribute("src");

  const heights = info.heights.length ? info.heights : [null];
  $("quality").replaceChildren(...heights.map((height) => new Option(height ? `${height}p` : "Beste verfügbare", height ?? "")));
  const [mp4, mp3] = document.querySelectorAll("input[name=kind]");
  mp4.disabled = !info.has_video;
  mp3.disabled = !info.has_audio;
  (info.has_video ? mp4 : mp3).checked = true;
  updateQuality();
  $("preview").hidden = false;
  $("announcer").textContent = `Gefunden: ${info.title}`;
}

const selectedKind = () => document.querySelector("input[name=kind]:checked").value;

function updateQuality() {
  $("quality-field").hidden = selectedKind() === "mp3";
}

$("thumbnail").addEventListener("error", () => { $("thumbnail").hidden = true; });
document.querySelectorAll("input[name=kind]").forEach((input) => input.addEventListener("change", updateQuality));

$("download-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!video) return;
  const kind = selectedKind();
  const height = kind === "mp4" && $("quality").value ? Number($("quality").value) : null;
  const label = kind === "mp3" ? "MP3" : height ? `MP4 ${height}p` : "MP4";
  const title = `${video.title} (${label})`;
  $("start").disabled = true;
  showError(null);
  try {
    const job = await api("/api/downloads", { method: "POST", body: { url: video.url, kind, height } });
    addJob(job.id, title);
    updateJob(job);
    saveJobs();
  } catch (error) {
    showError(error);
  } finally {
    $("start").disabled = false;
  }
});

// Anmeldungen

let loginSite = null;  // Webseite, deren Anmeldefenster gerade offen ist

function setLoginStatus(text, failed = false) {
  $("login-status").textContent = text;
  $("login-status").classList.toggle("failed", failed);
}

const loginErrorText = (error) => [error.message, error.detail].filter(Boolean).join(" ");

function showLogins(state) {
  $("login-start").disabled = Boolean(state.open);
  $("login-finish").hidden = !state.open;
  if (state.open) {
    setLoginStatus(`Melde dich im neuen Fenster bei ${state.open} an. Danach das Fenster schließen oder hier klicken.`);
  } else if (state.error) {
    setLoginStatus(loginErrorText(state.error), true);
  } else if (loginSite) {
    setLoginStatus(`Gespeichert für ${loginSite}. Füge jetzt oben die Adresse des Videos ein.`);
  }
  loginSite = state.open;
  $("login-list").replaceChildren(...state.sites.map((site) => {
    const row = $("login-template").content.firstElementChild.cloneNode(true);
    row.querySelector("p").textContent = site;
    const button = row.querySelector("button");
    button.setAttribute("aria-label", `Abmelden: ${site}`);
    button.addEventListener("click", () => changeLogin(`/api/logins/${encodeURIComponent(site)}`, { method: "DELETE" }));
    return row;
  }));
  if (state.open) setTimeout(() => changeLogin("/api/logins"), 1000);
}

async function changeLogin(path, options) {
  try {
    const state = await api(path, options);
    // Während ein Fenster offen ist, fragt schon ein Zeitgeber nach dem Stand.
    if (!options || options.body || !state.open) showLogins(state);
  } catch (error) {
    setLoginStatus(loginErrorText(error), true);
    if (!options) setTimeout(() => changeLogin(path), 3000);
  }
}

$("login-form").addEventListener("submit", (event) => {
  event.preventDefault();
  setLoginStatus("");
  changeLogin("/api/logins", { method: "POST", body: { url: $("login-url").value.trim() } });
});
$("login-finish").addEventListener("click", () => {
  $("login-finish").hidden = true;
  changeLogin("/api/logins/finish", { method: "POST" });
});
changeLogin("/api/logins");

// Schlägt die Prüfung wegen fehlender Anmeldung fehl, die Webseite gleich vorschlagen.
function suggestLogin(url) {
  $("login").open = true;
  if (!loginSite) $("login-url").value = new URL(url).origin;
}

// Downloads

function addJob(id, title) {
  const row = $("job-template").content.firstElementChild.cloneNode(true);
  row.querySelector(".job-title").textContent = title;
  row.querySelector(".job-title").title = title;
  row.querySelector(".save").href = `/api/downloads/${encodeURIComponent(id)}/file`;
  row.querySelector(".cancel").setAttribute("aria-label", `Abbrechen: ${title}`);
  row.querySelector(".save").setAttribute("aria-label", `Datei speichern: ${title}`);
  row.querySelector(".cancel").addEventListener("click", async (event) => {
    event.target.disabled = true;
    try {
      updateJob(await api(`/api/downloads/${encodeURIComponent(id)}`, { method: "DELETE" }));
    } catch (error) {
      event.target.disabled = false;
      setStatus(row, error.message, true);
    }
  });
  jobs.set(id, { title, status: null, row });
  $("job-list").prepend(row);
  $("downloads").hidden = false;
}

function setStatus(row, text, failed = false) {
  const status = row.querySelector(".job-status");
  status.textContent = text;
  status.classList.toggle("failed", failed);
}

function statusText(job) {
  switch (job.status) {
    case "queued": return "Wartet, bis ein anderer Download fertig ist";
    case "processing": return "Wird zusammengefügt oder umgewandelt…";
    case "done": return `Fertig: ${job.filename}`;
    case "cancelled": return "Abgebrochen";
    case "error": return [job.error.message, job.error.detail].filter(Boolean).join(" ");
  }
  const parts = [];
  if (job.percent !== null) parts.push(`${formatNumber(job.percent, 0)} %`);
  if (job.speed) parts.push(`${formatNumber(job.speed / 1e6, 1)} MB/s`);
  if (job.eta) parts.push(`noch ${formatTime(job.eta)}`);
  return parts.join(", ") || "Download beginnt…";
}

function updateJob(job) {
  const entry = jobs.get(job.id);
  if (!entry || FINAL.includes(entry.status)) return;
  const { row, title } = entry;
  const final = FINAL.includes(job.status);
  const bar = row.querySelector("progress");
  bar.hidden = final;
  if (job.status === "downloading" && job.percent !== null) bar.value = job.percent;
  else bar.removeAttribute("value");
  row.querySelector(".cancel").hidden = final;
  row.querySelector(".save").hidden = job.status !== "done";
  setStatus(row, statusText(job), job.status === "error");
  if (final && entry.status) {
    $("announcer").textContent = `${title}: ${{ done: "Download fertig", error: "Fehler", cancelled: "abgebrochen" }[job.status]}`;
  }
  entry.status = job.status;
}

async function poll() {
  const active = [...jobs].filter(([, entry]) => !FINAL.includes(entry.status));
  await Promise.all(active.map(async ([id, entry]) => {
    try {
      updateJob(await api(`/api/downloads/${encodeURIComponent(id)}`));
    } catch (error) {
      if (error.code === "job_not_found") {  // Server wurde neu gestartet
        entry.row.remove();
        jobs.delete(id);
        $("downloads").hidden = jobs.size === 0;
        saveJobs();
      } else {
        setStatus(entry.row, error.message, true);
      }
    }
  }));
  setTimeout(poll, 1000);
}

function saveJobs() {
  sessionStorage.setItem(STORE, JSON.stringify([...jobs].map(([id, { title }]) => ({ id, title }))));
}

try {
  for (const { id, title } of JSON.parse(sessionStorage.getItem(STORE)) ?? []) addJob(id, title);
} catch {
  sessionStorage.removeItem(STORE);
}
poll();
