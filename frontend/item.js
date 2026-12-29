// One item: cheapest and most expensive shop overall, then per state (or per district).
const address = new URLSearchParams(location.search);
const code = address.get("code");
const state = address.get("state");

const money = (price) => "RM " + price.toFixed(2);
const more = (others) => (others ? " and " + others + " other shop" + (others > 1 ? "s" : "") : "");

// The big box at the top for the cheapest or most expensive shop.
function fillCard(id, title, shop) {
  document.getElementById(id).replaceChildren(
    make("p", title, "label"),
    make("p", money(shop.price), "big"),
    make("p", shop.shop + more(shop.others)),
    make("p", shop.district + ", " + shop.state + " · " + day(shop.date), "label"),
  );
}

// A table cell with the price, the shop's name and (when browsing all states) its district.
function shopCell(shop) {
  const cell = make("td");
  cell.append(make("strong", money(shop.price)), make("div", shop.shop + more(shop.others)));
  if (!state) cell.append(make("div", shop.district, "label"));
  return cell;
}

async function start() {
  const item = await ask("/api/items/" + encodeURIComponent(code) +
    (state ? "?state=" + encodeURIComponent(state) : ""));
  const area = state ? "District" : "State";

  document.title = item.name + " prices";
  document.getElementById("name").textContent = item.name;
  document.getElementById("subtitle").textContent =
    "Price per " + item.unit + (state ? " in " + state : " across Malaysia") +
    " · each shop's latest price this month, up to " + day(item.latest_date);

  fillCard("cheapest", "Cheapest", item.cheapest);
  fillCard("dearest", "Most expensive", item.dearest);

  document.getElementById("table-title").textContent = "By " + area.toLowerCase();
  const header = make("tr");
  header.append(make("th", area), make("th", "Cheapest shop"), make("th", "Most expensive shop"));
  document.getElementById("head").appendChild(header);

  for (const group of item.areas) {
    const row = make("tr");
    const name = make("td", group.name);
    name.append(make("div", group.shops + (group.shops > 1 ? " shops" : " shop"), "label"));
    row.append(name, shopCell(group.cheapest), shopCell(group.dearest));
    document.getElementById("rows").appendChild(row);
  }
}

// The price history loads on its own, so the rest of the page never waits for it.
showTrend(code, state);

start().catch((error) => {
  document.getElementById("name").textContent = error.message;
});

// "Back" returns to the page you came from, if it was part of this website.
if (document.referrer.startsWith(location.origin)) {
  document.getElementById("back").href = document.referrer;
}
