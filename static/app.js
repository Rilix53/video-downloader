"use strict";
// Texte von yt-dlp (Titel, Fehler) kommen von fremden Seiten: nur mit textContent einsetzen.

const $ = (id) => document.getElementById(id);
const FINAL = ["done", "error", "cancelled"];

let video = null;        // { url, title, heights, ... } der aktuellen Vorschau, auch Playlist oder Livestream
let request = null;      // laufender Metadaten-Abruf
const jobs = new Map();  // Job-ID -> { title, live, status, row }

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
  $("url").setAttribute("aria-invalid", String(["invalid_url", "host_not_found"].includes(error?.code)));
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

const PLAYLIST_HEIGHTS = [null, 2160, 1440, 1080, 720, 480, 360];

$("url-form").addEventListener("submit", (event) => {
  event.preventDefault();
  loadInfo($("url").value.trim(), false);
});

async function loadInfo(url, playlist) {
  request?.abort();
  const current = request = new AbortController();
  video = null;
  $("preview").hidden = true;
  showError(null);
  if (!url) {
    showError({ code: "invalid_url", message: "Füge zuerst die Adresse eines Videos, einer Playlist oder eines Livestreams ein." });
    $("url").focus();
    return;
  }
  $("loading").hidden = false;
  $("announcer").textContent = "Infos werden geladen";
  try {
    const info = await api("/api/info", { method: "POST", body: { url, playlist }, signal: current.signal });
    if (current === request) showPreview({ ...info, url });
  } catch (error) {
    if (current === request && error.name !== "AbortError") {
      showError(error);
      if (error.code === "login_required") suggestLogin(url);
    }
  } finally {
    if (current === request) $("loading").hidden = true;
  }
}

// Bei Adressen wie watch?v=…&list=… zuerst das einzelne Video zeigen und die Playlist anbieten.
function belongsToPlaylist(url) {
  try {
    return new URL(url).searchParams.has("list");
  } catch {
    return false;
  }
}

function showPreview(info) {
  video = info;
  const isList = info.type === "playlist";
  $("title").textContent = info.title;
  $("channel").textContent = info.channel ?? "";
  $("duration").textContent = info.duration ? formatTime(info.duration) : "";
  $("thumbnail").hidden = !info.thumbnail;
  $("thumbnail").parentElement.hidden = isList;
  if (info.thumbnail) $("thumbnail").src = info.thumbnail;
  else $("thumbnail").removeAttribute("src");
  $("preview").querySelector(".video").classList.toggle("no-thumb", isList);

  const heights = isList ? PLAYLIST_HEIGHTS : info.heights.length ? info.heights : [null];
  const name = (height) => (height ? `${isList ? "bis " : ""}${height}p` : "Beste verfügbare");
  $("quality").replaceChildren(...heights.map((height) => new Option(name(height), height ?? "")));
  const [mp4, mp3] = document.querySelectorAll("input[name=kind]");
  mp4.disabled = !isList && !info.has_video;
  mp3.disabled = !isList && !info.has_audio;
  (mp4.disabled ? mp3 : mp4).checked = true;
  updateQuality();

  $("open-playlist").hidden = isList || !belongsToPlaylist(info.url);
  $("live-hint").hidden = !info.live;
  if (info.live) $("live-hint").textContent = liveHint(info);
  $("playlist").hidden = !isList;
  if (isList) showEntries(info);
  $("start").textContent = info.live === "now" ? "Aufnahme starten" : info.live ? "Aufnahme vormerken" : "Download starten";
  $("start").disabled = false;
  if (isList) updateSelection();
  $("preview").hidden = false;
  $("announcer").textContent = `Gefunden: ${info.title}`;
}

function liveHint(info) {
  const stay = "Die App muss dafür geöffnet und der PC an bleiben.";
  if (info.live === "now") {
    return `Läuft gerade live. Aufgenommen wird ab jetzt, bis du die Aufnahme beendest oder der Stream endet. ${stay}`;
  }
  const start = info.starts_at && new Date(info.starts_at * 1000).toLocaleString("de-DE", { dateStyle: "full", timeStyle: "short" });
  return `${start ? `Beginnt am ${start} Uhr.` : "Hat noch nicht begonnen."} Die Aufnahme startet dann von selbst. ${stay}`;
}

function showEntries(info) {
  $("entry-list").replaceChildren(...info.entries.map((entry, index) => {
    const row = $("entry-template").content.firstElementChild.cloneNode(true);
    row.querySelector("input").value = index;
    row.querySelector(".entry-title").textContent = `${index + 1}. ${entry.title}`;
    row.querySelector(".entry-time").textContent = entry.duration ? formatTime(entry.duration) : "";
    return row;
  }));
  $("entry-list").scrollTop = 0;
}

const entryBoxes = () => [...$("entry-list").querySelectorAll("input")];
const countVideos = (count) => `${count} ${count === 1 ? "Video" : "Videos"}`;

function updateSelection() {
  const boxes = entryBoxes();
  const chosen = boxes.filter((box) => box.checked).length;
  const notes = [`${chosen} von ${countVideos(boxes.length)} ausgewählt.`];
  if (video.truncated) notes.push(`Es werden nur die ersten ${boxes.length} angezeigt.`);
  if (video.skipped) notes.push(`${video.skipped} ausgelassen (nicht verfügbar oder live).`);
  $("playlist-count").textContent = notes.join(" ");
  $("toggle-all").textContent = chosen ? "Alle abwählen" : "Alle auswählen";
  $("start").textContent = `${countVideos(chosen)} laden`;
  $("start").disabled = chosen === 0;
}

$("entry-list").addEventListener("change", updateSelection);
$("toggle-all").addEventListener("click", () => {
  const value = !entryBoxes().some((box) => box.checked);
  entryBoxes().forEach((box) => { box.checked = value; });
  updateSelection();
});
$("open-playlist").addEventListener("click", () => loadInfo(video.url, true));

const selectedKind = () => document.querySelector("input[name=kind]:checked").value;

function updateQuality() {
  $("quality-field").hidden = selectedKind() === "mp3";
}

$("thumbnail").addEventListener("error", () => { $("thumbnail").hidden = true; });
document.querySelectorAll("input[name=kind]").forEach((input) => input.addEventListener("change", updateQuality));

$("download-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!video) return;
  const source = video;
  const kind = selectedKind();
  const height = kind === "mp4" && $("quality").value ? Number($("quality").value) : null;
  const label = kind === "mp3" ? "MP3" : height ? `MP4 ${height}p` : "MP4";
  const start = (body) => api("/api/downloads", { method: "POST", body: { kind, height, ...body } });
  $("start").disabled = true;
  showError(null);
  try {
    if (source.type === "playlist") {
      const numbered = $("numbered").checked;
      for (const index of entryBoxes().filter((box) => box.checked).map((box) => Number(box.value))) {
        const entry = source.entries[index];
        updateJob(await start({
          url: entry.url ?? source.url, item: entry.item, title: `${index + 1}. ${entry.title} (${label})`,
          number: numbered ? index + 1 : null,
        }));
      }
    } else {
      updateJob(await start({ url: source.url, title: `${source.title} (${label})`, live: source.live }));
    }
  } catch (error) {
    showError(error);
  } finally {
    if (video === source) $("start").disabled = false;
    updateSummary();
    poll();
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

// Downloads. Der Server kennt alle Downloads, daher übersteht die Liste auch ein Neuladen.

let lastRow = null;  // zuletzt eingefügte Zeile, damit Playlists in ihrer Reihenfolge stehen
let timer = null;

function addRow(job) {
  const row = $("job-template").content.firstElementChild.cloneNode(true);
  const path = `/api/downloads/${encodeURIComponent(job.id)}`;
  row.querySelector(".job-title").textContent = row.querySelector(".job-title").title = job.title;
  row.querySelector(".save").href = `${path}/file`;
  const cancel = row.querySelector(".cancel");
  const stop = row.querySelector(".stop");
  if (job.live) cancel.textContent = "Verwerfen";
  cancel.setAttribute("aria-label", `${cancel.textContent}: ${job.title}`);
  stop.setAttribute("aria-label", `Aufnahme beenden: ${job.title}`);
  row.querySelector(".save").setAttribute("aria-label", `Datei speichern: ${job.title}`);
  const act = async (button, url, method) => {
    button.disabled = true;
    try {
      updateJob(await api(url, { method }));
      updateSummary();
    } catch (error) {
      setStatus(row, error.message, true);
    } finally {
      button.disabled = false;
    }
  };
  cancel.addEventListener("click", () => {
    const recorded = job.live && ["recording", "processing"].includes(jobs.get(job.id).status);
    if (recorded && !confirm("Aufnahme verwerfen? Das bisher Aufgenommene wird gelöscht.")) return;
    act(cancel, path, "DELETE");
  });
  stop.addEventListener("click", () => act(stop, `${path}/stop`, "POST"));

  if (lastRow?.number && job.number > lastRow.number) lastRow.row.after(row);
  else $("job-list").prepend(row);
  lastRow = { row, number: job.number };
  $("downloads").hidden = false;
  return { title: job.title, live: job.live, status: null, row };
}

function setStatus(row, text, failed = false) {
  const status = row.querySelector(".job-status");
  if (status.textContent !== text) status.textContent = text;
  status.classList.toggle("failed", failed);
}

function formatSize(bytes) {
  return bytes >= 1e9 ? `${formatNumber(bytes / 1e9, 2)} GB` : `${formatNumber(bytes / 1e6, 1)} MB`;
}

function statusText(job) {
  switch (job.status) {
    case "queued": return "Wartet, bis ein anderer Download fertig ist";
    case "searching": return "Sucht das Video im Browser. Startet es dort nicht von selbst, klicke auf Abspielen.";
    case "waiting": return job.live === "upcoming" ? "Wartet auf den Beginn des Streams" : "Verbindung zum Stream wird hergestellt…";
    case "recording": return `Nimmt auf: ${formatTime(job.elapsed ?? 0)}, ${formatSize(job.size ?? 0)}`;
    case "processing": return "Wird zusammengefügt oder umgewandelt…";
    case "done": return `Fertig: ${job.filename}`;
    case "cancelled": return job.live ? "Verworfen" : "Abgebrochen";
    case "error": return [job.error.message, job.error.detail].filter(Boolean).join(" ");
  }
  const parts = [];
  if (job.percent !== null) parts.push(`${formatNumber(job.percent, 0)} %`);
  if (job.speed) parts.push(`${formatNumber(job.speed / 1e6, 1)} MB/s`);
  if (job.eta) parts.push(`noch ${formatTime(job.eta)}`);
  return parts.join(", ") || "Download beginnt…";
}

function updateJob(job) {
  if (!jobs.has(job.id)) jobs.set(job.id, addRow(job));
  const entry = jobs.get(job.id);
  if (FINAL.includes(entry.status)) return;
  const { row, title } = entry;
  const final = FINAL.includes(job.status);
  const bar = row.querySelector("progress");
  bar.hidden = final || job.status === "queued";
  if (job.status === "downloading" && job.percent !== null) bar.value = job.percent;
  else bar.removeAttribute("value");
  row.querySelector(".cancel").hidden = final;
  row.querySelector(".stop").hidden = job.status !== "recording";
  row.querySelector(".save").hidden = job.status !== "done";
  setStatus(row, statusText(job), job.status === "error");
  if (final && entry.status) {
    $("announcer").textContent = `${title}: ${{ done: "fertig", error: "Fehler", cancelled: "abgebrochen" }[job.status]}`;
  }
  entry.status = job.status;
}

const activeJobs = () => [...jobs].filter(([, entry]) => !FINAL.includes(entry.status));

function updateSummary() {
  const states = [...jobs.values()].map((entry) => entry.status);
  const failed = states.filter((status) => status === "error").length;
  const done = states.filter((status) => status === "done").length;
  $("downloads-summary").hidden = states.length < 2;
  $("downloads-summary").textContent = `${done} von ${states.length} fertig${failed ? `, ${failed} fehlgeschlagen` : ""}`;
  $("cancel-all").hidden = activeJobs().filter(([, entry]) => !entry.live).length < 2;
  $("downloads").hidden = jobs.size === 0;
}

// Aufnahmen bleiben unberührt, die beendet man einzeln.
$("cancel-all").addEventListener("click", async () => {
  $("cancel-all").disabled = true;
  try {
    // Von hinten, damit nicht zwischendurch wartende Downloads nachrücken.
    for (const [id, entry] of activeJobs().reverse()) {
      if (!entry.live) updateJob(await api(`/api/downloads/${encodeURIComponent(id)}`, { method: "DELETE" }));
    }
  } catch (error) {
    showError(error);
  } finally {
    $("cancel-all").disabled = false;
    updateSummary();
  }
});

async function poll() {
  clearTimeout(timer);
  try {
    const list = (await api("/api/downloads")).jobs;
    const known = new Set(list.map((job) => job.id));
    for (const [id, entry] of jobs) {
      if (!known.has(id)) {  // Server wurde neu gestartet
        entry.row.remove();
        jobs.delete(id);
      }
    }
    list.forEach(updateJob);
    updateSummary();
  } catch (error) {
    for (const [, entry] of activeJobs()) setStatus(entry.row, error.message, true);
  }
  clearTimeout(timer);
  timer = setTimeout(poll, activeJobs().length ? 1000 : 5000);
}

poll();
