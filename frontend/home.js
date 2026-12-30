// The front page: the four-step search form. "Compare prices" opens dashboard.html.
const asked = new URLSearchParams(location.search); // filled in when coming back with "Edit search"

const choice = {
  mode: asked.get("store") ? "store" : "area",
  store: null, // { code, name, district, state }
  item: null,  // { code, name, unit, group }
  types: new Set(asked.getAll("type")),
  group: "",   // "" means every item group
  period: asked.get("from") ? "custom" : asked.get("period") || "6",
};
let items = [];
let options = { states: [], premise_types: [], months: [] };

const GROUPS = ["BARANGAN SEGAR", "BARANGAN KERING", "BARANGAN BERBUNGKUS", "MINUMAN", "MAKANAN SIAP MASAK",
  "SUSU DAN BARANGAN BAYI", "PRODUK KEBERSIHAN", "BARANGAN KEDAI SERBANEKA"];

function chip(text, on, clicked) {
  const button = make("button", text, "chip" + (on ? " on" : ""));
  button.type = "button";
  button.setAttribute("aria-pressed", on);
  button.addEventListener("click", clicked);
  return button;
}

// The line at the bottom, and whether the form can be sent.
function update() {
  const area = choice.mode === "area";
  const place = area
    ? [byId("district").value, byId("state").value].filter(Boolean).join(", ")
    : choice.store ? choice.store.name : "–";
  const types = !area || choice.types.size === 0 ? t("allTypes") : [...choice.types].map((key) => t(key)).join(", ");
  const period = choice.period === "custom"
    ? monthRange([byId("from").value, byId("to").value].filter(Boolean))
    : t("last" + choice.period);
  byId("chosen").textContent = [place, types, choice.item ? choice.item.name : t("noItemYet"), period].join(" · ");

  const missing = !area && !choice.store ? "needStore" : !choice.item ? "needItem" : null;
  byId("status").textContent = t(missing || "ready");
  byId("status").classList.toggle("warning", missing !== null);
  byId("go").disabled = missing !== null;
}

function drawMode() {
  const area = choice.mode === "area";
  for (const button of byId("mode").children) button.classList.toggle("on", button.dataset.mode === choice.mode);
  byId("area").hidden = !area;
  byId("store-box").hidden = area;
  byId("types").hidden = !area;
  byId("types-note").hidden = area;
}

function drawTypes() {
  const all = chip(t("allTypes"), choice.types.size === 0, () => {
    choice.types.clear();
    drawTypes();
    update();
  });
  byId("types").replaceChildren(all, ...options.premise_types.map((key) =>
    chip(t(key), choice.types.has(key), () => {
      if (!choice.types.delete(key)) choice.types.add(key);
      drawTypes();
      update();
    })));
}

function drawGroups() {
  byId("groups").replaceChildren(...["", ...GROUPS].map((group) =>
    chip(group ? t(group) : t("all"), choice.group === group, () => {
      choice.group = group;
      drawGroups();
      byId("item").focus(); // opens the suggestions again
    })));
}

function drawPeriod() {
  for (const button of byId("periods").children) button.classList.toggle("on", button.dataset.period === choice.period);
  byId("custom").hidden = choice.period !== "custom";
}

function drawDistricts(chosen) {
  const state = options.states.find((entry) => entry.name === byId("state").value);
  byId("district").replaceChildren(new Option(t("allDistricts"), ""),
    ...(state ? state.districts : []).map((name) => new Option(name)));
  byId("district").value = chosen || "";
}

// A text box with a list of suggestions under it, used for items and for stores.
function combo(input, list, find, label, chosen, noneText) {
  let found = [], active = -1;

  function close() {
    list.hidden = true;
    active = -1;
  }

  function pick(entry) {
    input.value = entry.name;
    close();
    chosen(entry);
  }

  function highlight() {
    [...list.querySelectorAll("li.option")].forEach((row, i) => row.classList.toggle("active", i === active));
  }

  async function show() {
    const typed = input.value.trim().toLowerCase();
    if (typed.length < 2) return close();
    const result = await find(typed);
    if (typed !== input.value.trim().toLowerCase()) return; // the user has typed more meanwhile
    found = result.slice(0, 8);
    active = -1;
    const rows = found.map((entry) => {
      const row = make("li", undefined, "option");
      row.append(...label(entry, typed));
      row.addEventListener("mousedown", (event) => {
        event.preventDefault(); // keeps the text box focused
        pick(entry);
      });
      return row;
    });
    if (noneText.count && found.length) {
      rows.unshift(make("li", t("showing", { shown: found.length, total: result.length }), "muted"));
    }
    if (!found.length) rows.push(make("li", t(noneText.key), "muted"));
    list.replaceChildren(...rows);
    list.hidden = false;
  }

  input.addEventListener("input", () => {
    chosen(null); // what was chosen no longer matches the text
    show().catch(close);
  });
  input.addEventListener("focus", () => show().catch(close));
  input.addEventListener("blur", close);
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      active = Math.max(0, Math.min(found.length - 1, active + (event.key === "ArrowDown" ? 1 : -1)));
      highlight();
    } else if (event.key === "Enter" && !list.hidden && found.length) {
      event.preventDefault();
      pick(found[Math.max(active, 0)]);
    } else if (event.key === "Escape") {
      close();
    }
  });
}

// Names that start with the typed text come first, then names that contain it.
function matchingItems(typed) {
  const inGroup = items.filter((item) => !choice.group || item.group === choice.group);
  const starts = inGroup.filter((item) => item.name.toLowerCase().startsWith(typed));
  const contains = inGroup.filter((item) => !starts.includes(item) && item.name.toLowerCase().includes(typed));
  return [...starts, ...contains];
}

// The name with the typed letters in bold colour.
function marked(name, typed) {
  const at = name.toLowerCase().indexOf(typed);
  const element = make("span", undefined, "name");
  if (at < 0) element.textContent = name;
  else element.append(name.slice(0, at), make("mark", name.slice(at, at + typed.length)), name.slice(at + typed.length));
  return element;
}

combo(byId("item"), byId("item-results"), async (typed) => matchingItems(typed),
  (item, typed) => {
    const name = marked(item.name, typed);
    name.append(make("span", " · " + item.unit, "muted"));
    return [name, make("span", t(item.group), "tag")];
  },
  (item) => { choice.item = item; update(); }, { key: "noItems", count: true });

combo(byId("store"), byId("store-results"), (typed) => ask("/api/stores?q=" + encodeURIComponent(typed)),
  (store, typed) => [marked(store.name, typed), make("span", " · " + store.district + ", " + store.state, "muted")],
  (store) => { choice.store = store; update(); }, { key: "noStores" });

byId("mode").addEventListener("click", (event) => {
  if (!event.target.dataset.mode) return;
  choice.mode = event.target.dataset.mode;
  drawMode();
  update();
});

byId("periods").addEventListener("click", (event) => {
  if (!event.target.dataset.period) return;
  choice.period = event.target.dataset.period;
  drawPeriod();
  update();
});

byId("state").addEventListener("change", () => { drawDistricts(); update(); });
for (const id of ["district", "from", "to"]) byId(id).addEventListener("change", update);

byId("search").addEventListener("submit", (event) => {
  event.preventDefault();
  if (byId("go").disabled) return;
  const wanted = new URLSearchParams({ item: choice.item.code });
  if (choice.mode === "store") {
    wanted.set("store", choice.store.code);
  } else {
    wanted.set("state", byId("state").value);
    if (byId("district").value) wanted.set("district", byId("district").value);
    for (const key of choice.types) wanted.append("type", key);
  }
  if (choice.period === "custom") {
    const range = [byId("from").value, byId("to").value].sort();
    wanted.set("from", range[0]);
    wanted.set("to", range[1]);
  } else {
    wanted.set("period", choice.period);
  }
  location.href = "dashboard.html?" + wanted;
});

async function start() {
  [options, items] = await Promise.all([ask("/api/options"), ask("/api/items")]);

  byId("state").replaceChildren(...options.states.map((state) => new Option(state.name)));
  const state = asked.get("state") || "W.P. Kuala Lumpur";
  if (options.states.some((entry) => entry.name === state)) byId("state").value = state;
  drawDistricts(asked.get("district"));

  for (const id of ["from", "to"]) {
    byId(id).replaceChildren(...options.months.map((month) => new Option(monthName(month, true), month)));
  }
  byId("from").value = asked.get("from") || options.months[0];
  byId("to").value = asked.get("to") || options.months[options.months.length - 1];
  if (options.months.length) {
    byId("stored").textContent = t("stored", { count: options.months.length, range: monthRange(options.months) });
  }

  const item = items.find((entry) => String(entry.code) === asked.get("item"));
  if (item) {
    choice.item = item;
    byId("item").value = item.name;
  }
  if (asked.get("store")) {
    const view = await ask("/api/dashboard?" + asked).catch(() => null);
    if (view && view.place.store) {
      choice.store = view.place.store;
      byId("store").value = view.place.store.name;
    }
  }
  drawTypes();
  update();
}

drawMode();
drawGroups();
drawPeriod();
start().catch(() => {
  byId("status").textContent = t("loadError");
  byId("status").classList.add("warning");
});
