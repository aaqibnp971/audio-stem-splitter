"use strict";

// Stem order matches config.STEMS on the backend.
const STEMS = ["vocals", "drums", "bass", "guitar", "piano", "other"];
const POLL_INTERVAL_MS = 1500;

const $ = (id) => document.getElementById(id);

let selectedFile = null;
let pollTimer = null;

// ---- helpers -------------------------------------------------------------

function formatBytes(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const i = Math.floor(Math.log(bytes) / Math.log(1024));
  return (bytes / Math.pow(1024, i)).toFixed(i ? 1 : 0) + " " + units[i];
}

function cap(s) {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function showStage(stage) {
  $("uploadCard").classList.toggle("hidden", stage !== "upload");
  $("progressCard").classList.toggle("hidden", stage !== "progress");
  $("resultsCard").classList.toggle("hidden", stage !== "results");
  $("errorCard").classList.toggle("hidden", stage !== "error");
}

// ---- health badge --------------------------------------------------------

fetch("/health")
  .then((r) => r.json())
  .then((d) => {
    const dev = (d.device || "cpu").toLowerCase();
    const badge = $("deviceBadge");
    if (dev === "cuda" || dev === "mps") {
      badge.textContent = "GPU · " + dev.toUpperCase();
      badge.classList.add("badge-gpu");
    } else {
      badge.textContent = "CPU";
    }
    $("footerModel").textContent = d.model || "";
  })
  .catch(() => {
    const badge = $("deviceBadge");
    badge.textContent = "service offline";
    badge.classList.add("badge-offline");
  });

// ---- file selection ------------------------------------------------------

function setFile(file) {
  if (!file) return;
  selectedFile = file;
  $("fileName").textContent = file.name;
  $("fileSize").textContent = formatBytes(file.size);
  $("fileRow").classList.remove("hidden");
  $("splitBtn").disabled = false;
}

function clearFile() {
  selectedFile = null;
  $("fileInput").value = "";
  $("fileRow").classList.add("hidden");
  $("splitBtn").disabled = true;
}

$("browseBtn").addEventListener("click", (e) => {
  e.stopPropagation();
  $("fileInput").click();
});

$("dropzone").addEventListener("click", (e) => {
  if (e.target.closest(".link-btn")) return;
  $("fileInput").click();
});

$("fileInput").addEventListener("change", (e) => setFile(e.target.files[0]));
$("clearBtn").addEventListener("click", clearFile);

const dz = $("dropzone");
["dragenter", "dragover"].forEach((ev) =>
  dz.addEventListener(ev, (e) => {
    e.preventDefault();
    dz.classList.add("dragging");
  })
);
["dragleave", "drop"].forEach((ev) =>
  dz.addEventListener(ev, (e) => {
    e.preventDefault();
    dz.classList.remove("dragging");
  })
);
dz.addEventListener("drop", (e) => {
  const file = e.dataTransfer.files && e.dataTransfer.files[0];
  if (file) setFile(file);
});

// ---- progress / checklist ------------------------------------------------

function setProgress(fraction, label) {
  const pct = Math.round((fraction || 0) * 100);
  $("progressFill").style.width = pct + "%";
  $("progressPct").textContent = pct + "%";
  if (label) $("progressLabel").textContent = label;
}

function renderChecklist(done) {
  const list = $("stemChecklist");
  list.innerHTML = "";
  STEMS.forEach((name) => {
    const li = document.createElement("li");
    li.className = "stem-check" + (done.includes(name) ? " done" : "");
    const mark = document.createElement("span");
    mark.className = "check-mark";
    const label = document.createElement("span");
    label.textContent = cap(name);
    li.append(mark, label);
    list.appendChild(li);
  });
}

// ---- results -------------------------------------------------------------

function showResults(stems) {
  const grid = $("stemGrid");
  grid.innerHTML = "";
  STEMS.forEach((name) => {
    const url = stems[name];
    if (!url) return;

    const card = document.createElement("div");
    card.className = "stem-card";

    const head = document.createElement("div");
    head.className = "stem-card-head";
    const dot = document.createElement("span");
    dot.className = "stem-dot";
    const title = document.createElement("span");
    title.className = "stem-name";
    title.textContent = cap(name);
    head.append(dot, title);

    const audio = document.createElement("audio");
    audio.controls = true;
    audio.preload = "none";
    audio.src = url;

    const dl = document.createElement("a");
    dl.className = "download-btn";
    dl.href = url;
    dl.setAttribute("download", name + ".wav");
    dl.textContent = "Download WAV";

    card.append(head, audio, dl);
    grid.appendChild(card);
  });
  showStage("results");
}

function showError(message) {
  $("errorMsg").textContent = message || "Something went wrong.";
  showStage("error");
}

// ---- job lifecycle -------------------------------------------------------

async function startSplit() {
  if (!selectedFile) return;
  showStage("progress");
  renderChecklist([]);
  setProgress(0, "Uploading…");

  const form = new FormData();
  form.append("file", selectedFile);

  try {
    const res = await fetch("/split", { method: "POST", body: form });
    if (!res.ok) throw new Error("Upload failed (HTTP " + res.status + ")");
    const data = await res.json();
    pollStatus(data.job_id);
  } catch (err) {
    showError(err.message);
  }
}

function pollStatus(jobId) {
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    try {
      const res = await fetch("/status/" + jobId);
      if (!res.ok) throw new Error("Status check failed (HTTP " + res.status + ")");
      const job = await res.json();

      if (job.status === "queued") {
        setProgress(0, "Queued…");
      } else if (job.status === "processing") {
        setProgress(job.progress, "Separating stems…");
        renderChecklist(job.stems_done || []);
      } else if (job.status === "complete") {
        clearInterval(pollTimer);
        setProgress(1, "Done");
        renderChecklist(STEMS);
        showResults(job.stems || {});
      } else if (job.status === "failed") {
        clearInterval(pollTimer);
        showError(job.error || "Separation failed.");
      }
    } catch (err) {
      clearInterval(pollTimer);
      showError(err.message);
    }
  }, POLL_INTERVAL_MS);
}

function resetAll() {
  clearInterval(pollTimer);
  clearFile();
  showStage("upload");
}

$("splitBtn").addEventListener("click", startSplit);
$("againBtn").addEventListener("click", resetAll);
$("errorRetryBtn").addEventListener("click", resetAll);
