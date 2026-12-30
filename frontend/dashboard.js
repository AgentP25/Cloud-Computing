// The dashboard for one item, place and period, all named in the address.
const asked = new URLSearchParams(location.search);
let data;
let view = "monthly";
let everyStore = false;

const signed = (pct) => (pct > 0 ? "+" : pct < 0 ? "−" : "") + Math.abs(pct).toFixed(1) + "%";
const direction = (pct) => (pct > 0 ? "up" : pct < 0 ? "down" : "");

// One of the four boxes at the top.
function figure(label, big, note, kind) {
  const box = make("div", undefined, "card figure");
  box.append(make("p", label, "muted"), make("p", big, "big " + (kind || "")), make("p", note, "muted"));
  return box;
}

function placeName() {
  const { state, district, store } = data.place;
  return store ? store.name : district || state;
}

function drawHeading() {
  const { item, place, months } = data;
  document.title = item.name + " · HargaHub";
  byId("title").textContent = t(place.store ? "titleAt" : "titleIn",
    { item: item.name + " (" + item.unit + ")", place: placeName() });
  byId("subtitle").textContent = t("subtitle", {
    shops: data.summary.shops, records: data.summary.records.toLocaleString(LOCALE),
    month: monthName(data.latest_month, true), date: day(data.latest_date),
  });

  const where = place.store ? place.store.name : [place.district, place.state].filter(Boolean).join(", ");
  const types = data.types.length ? data.types.map((key) => t(key)).join(", ") : t("allTypes");
  byId("tags").replaceChildren(...[where, types, item.name + " · " + item.unit, monthRange(months)]
    .map((text) => make("span", text, "tag")));

  const back = "index.html?" + asked;
  byId("edit").href = back;
  byId("retry").href = back;
  byId("csv").href = "/api/dashboard.csv?" + asked;
}

function drawFigures() {
  const s = data.summary;
  const month = monthName(data.latest_month);
  const compare = s.compare;
  const wider = compare.with || t("malaysia");

  const change = s.change_pct === null
    ? figure(t("changeOver", { count: 1 }), "–", t("changeNone"))
    : figure(t("changeOver", { count: data.trend.filter((m) => m.average !== null).length }),
      (s.change_pct > 0 ? "▲ " : s.change_pct < 0 ? "▼ " : "") + Math.abs(s.change_pct).toFixed(1) + "%",
      monthName(s.first_month) + " " + money(s.first_average) + " → " + month + " " + money(s.average),
      direction(s.change_pct));

  let note = t("placeAverage", { place: wider, price: money(compare.average) });
  if (compare.rank) {
    const key = compare.rank === 1 ? "rankTop" : compare.rank === compare.of ? "rankBottom" : "rankMid";
    note += " · " + t(key, { place: data.place.district, rank: compare.rank, of: compare.of });
  }

  byId("figures").replaceChildren(
    figure(t("avgPrice", { month }), money(s.average), t("perUnit", { unit: data.item.unit })),
    change,
    figure(t("range", { month }), money(s.lowest) + " – " + s.highest.toFixed(2), t("rangeHint")),
    figure(t("versus", { place: wider }), signed(compare.change_pct), note, direction(compare.change_pct)),
  );
}

// Makes an SVG element with some attributes and, optionally, some text.
function draw(tag, attributes, text) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
  if (text !== undefined) element.textContent = text;
  return element;
}

// points: [{ label, value, detail, change }]; a value of null leaves a gap.
function drawChart(points) {
  const box = byId("chart");
  const width = Math.max(box.clientWidth, points.length * (view === "daily" ? 18 : 60));
  const height = 260, left = 44, right = 24, top = 36, bottom = 28;
  const values = points.filter((p) => p.value !== null).map((p) => p.value);
  const margin = (Math.max(...values) - Math.min(...values)) * 0.25 || values[0] * 0.05 || 1;
  const low = Math.max(0, Math.min(...values) - margin), high = Math.max(...values) + margin;
  const x = (i) => points.length === 1 ? (left + width - right) / 2
    : left + 10 + (i * (width - left - right - 20)) / (points.length - 1);
  const y = (value) => height - bottom - ((value - low) / (high - low)) * (height - top - bottom);

  const svg = draw("svg", { width, height, role: "img", "aria-label": t("trend") });
  for (let step = 0; step <= 4; step++) {
    const value = low + ((high - low) * step) / 4;
    svg.append(draw("line", { class: "grid-line", x1: left, x2: width - right, y1: y(value), y2: y(value) }),
      draw("text", { class: "axis", x: left - 6, y: y(value) + 4, "text-anchor": "end" }, value.toFixed(2)));
  }

  const runs = [[]];
  points.forEach((p, i) => {
    if (p.value === null) runs.push([]);
    else runs[runs.length - 1].push(x(i) + "," + y(p.value));
  });
  for (const run of runs.filter((r) => r.length > 1)) {
    const first = run[0].split(",")[0], last = run[run.length - 1].split(",")[0];
    svg.append(draw("polygon", { class: "area", points: [first + "," + (height - bottom), ...run, last + "," + (height - bottom)].join(" ") }),
      draw("polyline", { class: "line", points: run.join(" ") }));
  }

  const tip = make("div", undefined, "tip");
  tip.hidden = true;
  const every = Math.ceil(points.length / Math.max(1, Math.floor((width - left) / 48)));
  points.forEach((p, i) => {
    if (i % every === 0) {
      svg.append(draw("text", { class: "axis", x: x(i), y: height - 8, "text-anchor": "middle" }, p.label));
    }
    if (p.value === null) return;
    const dot = draw("circle", { class: "dot", cx: x(i), cy: y(p.value), r: view === "daily" ? 3 : 4.5, tabindex: 0 });
    dot.append(draw("title", {}, p.detail));
    const show = () => {
      tip.textContent = p.detail;
      tip.hidden = false;
      tip.style.left = Math.min(Math.max(x(i) - box.scrollLeft, 80), box.clientWidth - 80) + "px";
      tip.style.top = y(p.value) - 44 + "px";
    };
    const hide = () => { tip.hidden = true; };
    for (const [event, action] of [["mouseenter", show], ["focus", show], ["mouseleave", hide], ["blur", hide]]) {
      dot.addEventListener(event, action);
    }
    svg.append(dot);
    if (p.change !== null && p.change !== undefined) {
      svg.append(draw("text", { class: "change " + direction(p.change), x: x(i), y: y(p.value) - 12, "text-anchor": "middle" },
        signed(p.change)));
    }
  });

  const scroller = make("div", undefined, "scroll");
  scroller.append(svg);
  box.replaceChildren(scroller, tip);

  // The same numbers as a table, for screen readers.
  byId("chart-table").replaceChildren(...points.map((p) => {
    const row = make("tr");
    row.append(make("th", p.label), make("td", p.value === null ? "–" : money(p.value)));
    return row;
  }));
}

function drawTrend() {
  for (const button of byId("view").children) button.classList.toggle("on", button.dataset.view === view);
  const month = monthName(data.latest_month);
  byId("daily-button").textContent = t("daily", { month });
  byId("trend-hint").textContent = t(view === "daily" ? "dailyHint" : "trendHint",
    { unit: data.item.unit, month: monthName(data.latest_month, true) });
  byId("legend").hidden = view === "daily";

  const stores = (count) => t("stores", { count });
  drawChart(view === "daily"
    ? data.daily.map((d) => ({
      label: String(Number(d.date.slice(8))), value: d.average,
      detail: day(d.date) + " · " + money(d.average) + " · " + stores(d.shops),
    }))
    : data.trend.map((m) => ({
      label: monthName(m.month), value: m.average, change: m.change_pct,
      detail: monthName(m.month, true) + (m.average === null ? "" : " · " + money(m.average) + " · " + stores(m.shops)),
    })));
}

// A name, a bar as long as the price, and the price.
function bar(name, value, largest, highlighted) {
  const row = make("div", undefined, "bar-row" + (highlighted ? " on" : ""));
  const track = make("span", undefined, "track");
  const filled = make("span", undefined, "fill");
  filled.style.width = (value / largest) * 100 + "%";
  track.append(filled);
  row.append(make("span", name, "name"), track, make("span", value.toFixed(2), "value"));
  return row;
}

function drawBars() {
  const month = monthName(data.latest_month);
  const types = data.by_type;
  byId("type-hint").textContent = data.place.store
    ? t("byTypeStore") : t("byTypeHint", { month, place: placeName() });
  byId("by-type").replaceChildren(...types.map((type, i) => {
    const row = bar(t(type.type), type.average, types[0].average);
    if (types.length > 1 && i === 0) row.classList.add("dearest");
    if (types.length > 1 && i === types.length - 1) row.classList.add("cheapest");
    return row;
  }));
  const gap = types.length > 1 ? types[0].average - types[types.length - 1].average : 0;
  byId("type-note").hidden = gap <= 0;
  if (gap > 0) {
    byId("type-note").textContent = t("cheaper", {
      low: t(types[types.length - 1].type), high: t(types[0].type), gap: gap.toFixed(2), unit: data.item.unit,
    });
  }

  byId("nearby-hint").textContent = t("nearbyHint", { month, state: data.place.state });
  const districts = data.districts;
  byId("districts").replaceChildren(...districts.map((d) =>
    bar(d.name, d.average, districts[0].average, d.name === data.place.district)));
}

function drawStores() {
  const { stores, place } = data;
  // For one store, its district's average is what it is compared with.
  const district = data.districts.find((d) => d.name === place.district);
  const areaAverage = place.store ? district?.average : data.summary.average;
  byId("cheapest-title").textContent = t("cheapest", { place: place.district || place.state });
  byId("cheapest-hint").textContent = t("cheapestHint",
    { month: monthName(data.latest_month), price: areaAverage ? money(areaAverage) : "–" });

  const rows = stores.map((store, i) => ({ ...store, position: i + 1 }))
    .filter((store) => everyStore || store.position <= 5 || store.code === place.store?.code);
  byId("stores").replaceChildren(...rows.map((store) => {
    const row = make("tr", undefined, store.code === place.store?.code ? "chosen" : "");
    const pct = areaAverage ? ((store.average - areaAverage) / areaAverage) * 100 : 0;
    row.append(make("td", store.position), make("td", store.name), make("td", store.type ? t(store.type) : "–"),
      make("td", money(store.average), "strong"), make("td", signed(pct), direction(pct)));
    return row;
  }));
  byId("all-stores").hidden = stores.length <= 5;
  byId("all-stores").textContent = everyStore ? t("seeFewer") : t("seeAll", { count: stores.length });
}

byId("view").addEventListener("click", (event) => {
  if (!event.target.dataset.view) return;
  view = event.target.dataset.view;
  drawTrend();
});

byId("all-stores").addEventListener("click", () => {
  everyStore = !everyStore;
  drawStores();
});

// The link names the months themselves, so it shows the same view later, when more months exist.
byId("share").addEventListener("click", async () => {
  const same = new URLSearchParams(asked);
  same.delete("period");
  same.set("from", data.months[0]);
  same.set("to", data.months[data.months.length - 1]);
  const address = location.origin + location.pathname + "?" + same;
  try {
    await navigator.clipboard.writeText(address); // only on localhost or HTTPS
    byId("share").textContent = t("copied");
    setTimeout(() => { byId("share").textContent = t("share"); }, 2000);
  } catch {
    window.prompt(t("share"), address);
  }
});

let resizing;
window.addEventListener("resize", () => {
  clearTimeout(resizing);
  resizing = setTimeout(() => data && drawTrend(), 150);
});

if (!asked.get("item")) location.replace("index.html");

ask("/api/dashboard?" + asked)
  .then((answer) => {
    data = answer;
    byId("message").hidden = true;
    byId("dashboard").hidden = false; // before drawing, so the chart knows its width
    byId("actions").hidden = false;
    drawHeading();
    drawFigures();
    drawTrend();
    drawBars();
    drawStores();
  })
  .catch((error) => {
    byId("message").textContent = error.message;
    byId("retry").hidden = false;
  });
