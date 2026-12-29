// After choosing a state on the front page, two more steps. The address says which one we are on:
//   browse.html?state=Johor               choose a category
//   browse.html?state=Johor&category=GULA choose an item
// "state=all" means the whole country.
const address = new URLSearchParams(location.search);
const state = address.get("state");
const category = address.get("category");
const place = state === "all" ? "Whole country" : state;

function browseLink(chosenState, chosenCategory) {
  const parts = new URLSearchParams({ state: chosenState });
  if (chosenCategory) parts.set("category", chosenCategory);
  return "browse.html?" + parts;
}

function link(text, href, className) {
  const element = make("a", text, className);
  element.href = href;
  return element;
}

function heading(title, subtitle, backTo) {
  document.title = title;
  document.getElementById("title").textContent = title;
  document.getElementById("subtitle").textContent = subtitle;
  document.getElementById("back").href = backTo;
}

async function chooseCategoryOrItem() {
  const items = await ask("/api/items" + (state === "all" ? "" : "?state=" + encodeURIComponent(state)));

  if (!category) {
    heading(place, "Choose a category", "index.html");
    const names = [...new Set(items.map((item) => item.category))].sort();
    document.getElementById("choices").append(...names.map((name) => link(name, browseLink(state, name))));
    return;
  }

  heading(category, place + " · choose an item", browseLink(state));
  for (const item of items.filter((entry) => entry.category === category)) {
    const row = make("li");
    row.appendChild(link(item.name + " (" + item.unit + ")", itemLink(item.code, state === "all" ? null : state)));
    document.getElementById("list").appendChild(row);
  }
}

if (!state) location.replace("index.html"); // states are chosen on the front page

chooseCategoryOrItem()
  .catch(() => heading("Could not load prices", "Is the backend running?", "index.html"));
