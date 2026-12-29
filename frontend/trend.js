// The "Price over the last months" section of the item page: a small SVG chart and a table.

// "2026-09" -> "Sep 2026"
function monthName(month) {
  return new Date(month + "-01T00:00:00").toLocaleDateString("en-MY", { month: "short", year: "numeric" });
}

// Makes an SVG element with some attributes and, optionally, some text.
function draw(tag, attributes, text) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
  if (text !== undefined) element.textContent = text;
  return element;
}

// The line is the average; the light band runs from the lowest to the highest price.
function drawChart(box, months) {
  const width = Math.max(box.clientWidth, months.length * 80); // scrolls if there are many months
  const height = 240;
  const side = 40, top = 24, bottom = 32;
  const lowest = Math.min(...months.map((m) => m.lowest ?? Infinity));
  const highest = Math.max(...months.map((m) => m.highest ?? -Infinity));
  const x = (i) => side + (i * (width - 2 * side)) / (months.length - 1);
  const y = (price) => height - bottom - ((price - lowest) / (highest - lowest || 1)) * (height - top - bottom);

  const chart = draw("svg", {
    width, height, role: "img",
    "aria-label": "Line chart of the average price each month. The numbers are in the table below.",
  });

  // A month with no prices breaks the line, so each unbroken run is drawn on its own.
  const runs = [[]];
  months.forEach((m, i) => {
    if (m.average === null) runs.push([]);
    else runs[runs.length - 1].push({ ...m, i });
  });

  for (const run of runs.filter((points) => points.length > 1)) {
    const upper = run.map((p) => x(p.i) + "," + y(p.highest));
    const lower = run.map((p) => x(p.i) + "," + y(p.lowest)).reverse();
    chart.append(draw("polygon", { class: "range", points: [...upper, ...lower].join(" ") }));
    chart.append(draw("polyline", { class: "line", points: run.map((p) => x(p.i) + "," + y(p.average)).join(" ") }));
  }

  months.forEach((m, i) => {
    chart.append(draw("text", { class: "month", x: x(i), y: height - 10, "text-anchor": "middle" }, monthName(m.month)));
    if (m.average === null) return;
    chart.append(draw("circle", { cx: x(i), cy: y(m.average), r: 3.5 }));
    chart.append(draw("text", { x: x(i), y: y(m.average) - 8, "text-anchor": "middle" }, "RM " + m.average.toFixed(2)));
  });

  box.replaceChildren(chart);
}

async function showTrend(code, state) {
  const months = await ask("/api/items/" + encodeURIComponent(code) + "/trend" +
    (state ? "?state=" + encodeURIComponent(state) : "")).catch(() => []);
  const priced = months.filter((m) => m.average !== null);
  if (priced.length === 0) return; // nothing to show; the section stays hidden

  const price = (value) => (value === null ? "–" : "RM " + value.toFixed(2));
  for (const m of months) {
    const row = make("tr");
    row.append(make("td", monthName(m.month)), make("td", price(m.average)), make("td", price(m.lowest)),
      make("td", price(m.highest)), make("td", m.shops));
    document.getElementById("trend-rows").appendChild(row);
  }

  document.getElementById("trend").hidden = false; // before drawing, so the chart knows its width
  if (months.length > 1 && priced.length > 1) drawChart(document.getElementById("chart"), months);
}
