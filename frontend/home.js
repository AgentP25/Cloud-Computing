// The front page: search as the user types, and the list of states.
const search = document.getElementById("search");
const results = document.getElementById("results");

let items = []; // every item, loaded from the backend

search.addEventListener("input", () => {
  const typed = search.value.trim().toLowerCase();
  results.replaceChildren();
  if (!typed) return;

  // Items whose name or category contains what was typed (first 8).
  const matches = items.filter((item) => (item.name + " " + item.category).toLowerCase().includes(typed));
  for (const item of matches.slice(0, 8)) {
    const link = make("a", item.name + " (" + item.unit + ")");
    link.href = itemLink(item.code);
    const row = make("li");
    row.appendChild(link);
    results.appendChild(row);
  }
  if (matches.length === 0) results.appendChild(make("li", "No matching items"));
});

ask("/api/items")
  .then((loaded) => {
    items = loaded;
    search.dispatchEvent(new Event("input")); // in case the user typed while loading
  })
  .catch(() => results.replaceChildren(make("li", "Could not load prices. Is the backend running?")));

// "Prices last updated 27 Dec 2026". The line stays hidden if this fails.
ask("/api/info")
  .then((info) => {
    if (!info.last_updated) return;
    const line = document.getElementById("updated");
    line.textContent = "Prices last updated " + day(info.last_updated);
    line.hidden = false;
  })
  .catch(() => {});

ask("/api/states")
  .then((states) => {
    for (const state of states) {
      const link = make("a", state);
      link.href = "browse.html?state=" + encodeURIComponent(state);
      document.getElementById("states").appendChild(link);
    }
  })
  .catch(() => document.getElementById("states").replaceChildren(make("p", "Could not load the states.")));
