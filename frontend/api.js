// The footer on every page: the server that answered and where the data comes from.
function addFooter() {
  const footer = make("footer");
  const server = make("span"); // stays empty if /health cannot be reached
  const source = make("a", "Data: OpenDOSM PriceCatcher");
  source.href = "https://open.dosm.gov.my/data-catalogue/pricecatcher";
  const admin = make("a", "Admin");
  admin.href = "admin.html";
  footer.append(server, source, " · ", admin);
  document.body.appendChild(footer);

  // Behind a load balancer the name changes between requests.
  fetch("/health")
    .then((response) => response.json())
    .then((health) => {
      if (health.instance) server.textContent = "Server: " + health.instance + " · ";
    })
    .catch(() => {});
}

// Asks the backend a question and returns its answer.
async function ask(path) {
  const response = await fetch(path);
  const answer = await response.json();
  if (!response.ok) throw new Error(answer.error || "Something went wrong.");
  return answer;
}

// The address of one item's page, optionally inside one state.
function itemLink(code, state) {
  return "item.html?code=" + code + (state ? "&state=" + encodeURIComponent(state) : "");
}

// "2026-12-27" -> "27 Dec 2026"
function day(date) {
  return new Date(date + "T00:00:00").toLocaleDateString("en-MY", { day: "numeric", month: "short", year: "numeric" });
}

// Makes an element with some text. Using text (not HTML) keeps shop names harmless.
function make(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

addFooter(); // last, because it uses make()
