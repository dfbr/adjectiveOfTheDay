// Finds past adjectives. The forms reload this page with ?q= or ?date=, and this acts on them.
const finders = document.getElementById("finders");
const params = new URLSearchParams(location.search);
finders.hidden = false;

function score(entry, q) {
  const word = entry.word.toLowerCase();
  if (word === q) return 0;
  if (word.startsWith(q)) return 1;
  if (entry.associated.some((other) => other.toLowerCase() === q)) return 2;
  if (word.includes(q) || entry.definition.toLowerCase().includes(q)) return 3;
  return -1;
}

function element(tag, text, properties = {}) {
  return Object.assign(document.createElement(tag), { textContent: text }, properties);
}

async function search(query) {
  const found = document.getElementById("found");
  const heading = found.querySelector("h2");
  document.getElementById("q").value = query;
  document.getElementById("all").hidden = true;
  found.hidden = false;
  try {
    const response = await fetch(finders.dataset.index);
    if (!response.ok) throw new Error(response.status);
    const q = query.toLowerCase();
    const matches = (await response.json())
      .map((entry) => [score(entry, q), entry])
      .filter(([points]) => points >= 0)
      .sort((a, b) => a[0] - b[0]);
    heading.textContent = matches.length
      ? `${matches.length} ${matches.length === 1 ? "match" : "matches"} for “${query}”`
      : `Nothing yet for “${query}”`;
    found.querySelector("ul").replaceChildren(...matches.map(([, entry]) => {
      const item = document.createElement("li");
      item.append(element("a", entry.word, { href: entry.url }), element("span", entry.definition),
                  element("time", entry.date));
      return item;
    }));
    if (!matches.length) {
      heading.after(element("p", "Only adjectives that have already appeared can be found. "
        + "Try a simpler word, such as “cold” or “cheerful”."));
    }
  } catch {
    heading.textContent = "The search couldn't be loaded. Check your connection and reload the page.";
  }
}

const day = params.get("date");
const query = (params.get("q") || "").trim().slice(0, 60);
if (/^\d{4}-\d{2}-\d{2}$/.test(day)) location.replace(`${finders.dataset.day}${day}/`);
else if (query) search(query);
