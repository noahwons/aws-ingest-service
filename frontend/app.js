// The page is plain HTML + JavaScript: no build step, no framework.
// It talks to the API with fetch(). The API's URL comes from config.json,
// which `cdk deploy` writes into the S3 bucket next to this file.

const $ = (id) => document.getElementById(id);
let apiUrl = null;

async function loadConfig() {
  const res = await fetch("config.json", { cache: "no-store" });
  if (!res.ok) throw new Error("config.json not found");
  apiUrl = (await res.json()).apiUrl.replace(/\/$/, "");
}

function showStatus(message, kind) {
  const el = $("status");
  el.textContent = message;
  el.className = kind || "";
}

async function sendEvent(event) {
  event.preventDefault();

  let data;
  const rawData = $("data").value.trim();
  if (rawData) {
    try {
      data = JSON.parse(rawData);
    } catch {
      return showStatus("Data isn't valid JSON.", "error");
    }
  }

  const body = { source: $("source").value.trim(), type: $("type").value.trim() };
  if (data !== undefined) body.data = data;

  $("submit").disabled = true;
  showStatus("Sending...");
  try {
    const res = await fetch(`${apiUrl}/events`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const result = await res.json();
    if (res.ok) {
      showStatus(`Saved. Event id ${result.event_id}`, "ok");
      await loadEvents();
    } else {
      showStatus((result.errors || [result.message || `Error ${res.status}`]).join(" "), "error");
    }
  } catch (err) {
    // A CORS rejection or network failure lands here, with no response to read.
    showStatus(`Couldn't reach the API (${err.message}). Check the browser console.`, "error");
  } finally {
    $("submit").disabled = false;
  }
}

async function loadEvents() {
  const source = $("source").value.trim();
  $("list-source").textContent = source;
  const tbody = $("events");
  tbody.replaceChildren();
  $("empty").hidden = true;
  if (!source) return;

  try {
    const res = await fetch(`${apiUrl}/events/${encodeURIComponent(source)}?limit=20`);
    const result = await res.json();
    if (!res.ok) return showStatus((result.errors || [`Error ${res.status}`]).join(" "), "error");

    for (const e of result.events) {
      const row = tbody.insertRow();
      // textContent (not innerHTML) so stored data can never inject HTML into the page.
      row.insertCell().textContent = e.received_at.replace("T", " ").slice(0, 19);
      row.insertCell().textContent = e.type;
      const dataCell = row.insertCell();
      dataCell.textContent = JSON.stringify(e.data);
      dataCell.className = "mono";
    }
    $("empty").hidden = result.events.length > 0;
  } catch (err) {
    showStatus(`Couldn't load events (${err.message}).`, "error");
  }
}

async function main() {
  try {
    await loadConfig();
  } catch {
    return showStatus("Missing config.json: the page doesn't know the API URL. See the README.", "error");
  }
  $("event-form").addEventListener("submit", sendEvent);
  $("refresh").addEventListener("click", loadEvents);
  $("source").addEventListener("change", loadEvents);
  await loadEvents();
}

main();
