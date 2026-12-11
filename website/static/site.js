"use strict";

const byId = (id) => document.getElementById(id);
const normalize = (text) => text.trim().toLowerCase();
const search = byId("package-search");

if (search) {
  const list = byId("package-list");
  const rows = Array.from(list.querySelectorAll("tr"));
  const sort = byId("package-sort");
  const architecture = byId("architecture");
  const parameters = new URLSearchParams(location.search);
  search.value = parameters.get("q") || "";
  if (architecture && parameters.has("arch")) {
    architecture.value = parameters.get("arch");
  }
  function update() {
    const words = normalize(search.value).split(/\s+/).filter(Boolean);
    const arch = architecture ? architecture.value : "";
    let count = 0;
    for (const row of rows) {
      const text = normalize(row.dataset.name + " " + row.dataset.description);
      row.hidden = !words.every((word) => text.includes(word)) ||
        Boolean(arch && row.dataset.arch !== arch);
      if (!row.hidden) count++;
    }
    const direction = sort.value === "desc" ? -1 : 1;
    const ordered = rows.slice().sort((a, b) =>
      direction * a.dataset.name.localeCompare(b.dataset.name) ||
      a.dataset.arch.localeCompare(b.dataset.arch));
    list.append(...ordered);
    byId("package-count").textContent = count + (count === 1 ? " package" : " packages");
    byId("no-packages").hidden = count !== 0;
  }
  search.addEventListener("input", update);
  sort.addEventListener("change", update);
  if (architecture) architecture.addEventListener("change", update);
  update();
}

const fileSearch = byId("file-search");
if (fileSearch) {
  const paths = Array.from(byId("file-list").querySelectorAll("li"));
  fileSearch.addEventListener("input", () => {
    const query = normalize(fileSearch.value);
    let count = 0;
    for (const path of paths) {
      path.hidden = !normalize(path.textContent).includes(query);
      if (!path.hidden) count++;
    }
    byId("file-count").textContent = count + (count === 1 ? " path" : " paths");
    byId("no-files").hidden = count !== 0;
  });
}

for (const element of document.querySelectorAll("[data-js]")) element.hidden = false;
if (navigator.clipboard && navigator.clipboard.writeText) {
  for (const button of document.querySelectorAll("[data-copy]")) {
    button.hidden = false;
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(button.parentElement.querySelector("code").textContent);
        button.textContent = "Copied";
      } catch {
        button.textContent = "Copy failed";
      }
    });
  }
}
