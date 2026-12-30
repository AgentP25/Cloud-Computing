// Shared by every page: asking the backend, building elements, and the header and footer.

// Asks the backend a question and returns its answer.
async function ask(path) {
  const response = await fetch(path);
  const answer = await response.json();
  if (!response.ok) throw new Error(answer.error || "Something went wrong.");
  return answer;
}

// Makes an element with some text. Using text (not HTML) keeps shop names harmless.
function make(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function link(text, href, className) {
  const element = make("a", text, className);
  element.href = href;
  return element;
}

const byId = (id) => document.getElementById(id);
const money = (price) => "RM " + price.toFixed(2);

// "2026-12-27" -> "27 Dec 2026"
function day(date) {
  return new Date(date + "T00:00:00").toLocaleDateString(LOCALE, { day: "numeric", month: "short", year: "numeric" });
}

// "2026-09" -> "Sep" or, with the year, "Sep 2026"
function monthName(month, year) {
  return new Date(month + "-01T00:00:00")
    .toLocaleDateString(LOCALE, year ? { month: "short", year: "numeric" } : { month: "short" });
}

// "Sep – Dec 2026"
function monthRange(months) {
  const first = months[0], last = months[months.length - 1];
  if (first === last) return monthName(first, true);
  return monthName(first, first.slice(0, 4) !== last.slice(0, 4)) + " – " + monthName(last, true);
}

// Texts marked in the HTML with data-t="key" (and data-t-placeholder for input hints).
function translatePage() {
  document.documentElement.lang = LANG;
  for (const element of document.querySelectorAll("[data-t]")) element.textContent = t(element.dataset.t);
  for (const element of document.querySelectorAll("[data-t-placeholder]")) {
    element.placeholder = t(element.dataset.tPlaceholder);
  }
}

// The logo, and on the front page the links and the language switch.
function addHeader() {
  const top = byId("top");
  if (!top) return;
  const brand = link(undefined, "index.html", "brand");
  brand.append(make("span", "↗", "logo"), "HargaHub");
  top.prepend(brand);

  const nav = byId("nav");
  if (!nav) return;
  const language = make("button", undefined, "language");
  language.type = "button";
  language.setAttribute("aria-label", "Bahasa Malaysia / English");
  language.append(make("span", "BM", LANG === "ms" ? "on" : ""), " | ", make("span", "EN", LANG === "en" ? "on" : ""));
  language.addEventListener("click", () => {
    localStorage.setItem("lang", LANG === "ms" ? "en" : "ms");
    location.reload();
  });
  nav.append(link(t("compare"), "index.html#search"), link(t("faq"), "index.html#faq"),
    link(t("about"), "https://open.dosm.gov.my/data-catalogue/pricecatcher"), language);
}

// The footer on every page: where the data comes from, and the server that answered.
function addFooter() {
  const footer = make("footer");
  const server = make("span"); // stays empty if /health cannot be reached
  footer.append(link(t("dataBy"), "https://open.dosm.gov.my/data-catalogue/pricecatcher"), " · ",
    t("footnote"), make("br"), server, link(t("admin"), "admin.html"));
  document.body.appendChild(footer);

  // Behind a load balancer the name changes between requests.
  fetch("/health")
    .then((response) => response.json())
    .then((health) => {
      if (health.instance) server.textContent = t("server") + health.instance + " · ";
    })
    .catch(() => {});
}

translatePage();
addHeader();
addFooter();
