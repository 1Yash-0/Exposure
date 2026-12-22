const tokenField = document.querySelector("[data-testid='dashboard-token']");
const errorBox = document.querySelector("[data-testid='dashboard-error']");
const fleet = document.querySelector("#fleet");
let rows;
let filter;
let empty;

async function get(path) {
  const response = await fetch(path, { headers: { Authorization: `Bearer ${tokenField.value}` } });
  if (!response.ok) throw new Error("The operations token was not accepted. Check it and try again.");
  return response.json();
}

function numberTestId(name, value) {
  const element = document.querySelector(`[data-testid='${name}']`);
  element.textContent = String(value);
}

function makeCell(label, value, testId, extraClass) {
  const cell = document.createElement("td");
  cell.dataset.label = label;
  const span = document.createElement("span");
  span.dataset.testid = testId;
  if (extraClass) span.className = extraClass;
  span.textContent = String(value);
  cell.append(span);
  return cell;
}

async function loadFleet() {
  errorBox.hidden = true;
  fleet.hidden = true;
  if (rows) rows.replaceChildren();
  try {
    const [summary, exposureData] = await Promise.all([
      get("/summary"),
      get(`/exposures?limit=50${filter && filter.value
        ? `&ecosystem=${encodeURIComponent(filter.value)}` : ""}`)
    ]);
    if (!rows) {
      fleet.replaceChildren(document.querySelector("#fleet-content").content.cloneNode(true));
      rows = document.querySelector("[data-testid='exposures']");
      filter = document.querySelector("[data-testid='exposures-ecosystem']");
      empty = document.querySelector("#empty");
      filter.addEventListener("change", loadFleet);
    }
    numberTestId("summary-day", summary.day);
    numberTestId("summary-open-exposures", summary.open_exposures);
    numberTestId("summary-overdue", summary.overdue);
    numberTestId("summary-exploited-open", summary.exploited_open);
    numberTestId("summary-risk", summary.risk);
    document.querySelector("#risk-fill").style.width = `${Math.min(100, summary.risk / 10000)}%`;
    rows.replaceChildren();
    for (const item of exposureData.exposures) {
      const row = document.createElement("tr");
      row.dataset.testid = `exposure-${item.deployment_id}/${item.advisory_id}`;
      const state = item.exploited ? "exploited" : item.overdue ? "overdue" : "open";
      row.append(
        makeCell("Deployment / advisory", `${item.deployment_id} / ${item.advisory_id}`,
          `exposure-${item.deployment_id}/${item.advisory_id}-id`, "id"),
        makeCell("Package", `${item.ecosystem} ${item.package}`,
          `exposure-${item.deployment_id}/${item.advisory_id}-package`, "package"),
        makeCell("Version", item.version,
          `exposure-${item.deployment_id}/${item.advisory_id}-version`, "version"),
        makeCell("Fix by", item.fix_by, `exposure-${item.deployment_id}/${item.advisory_id}-due`, "due"),
        makeCell("State", state, `exposure-${item.deployment_id}/${item.advisory_id}-state`,
          `state ${state}`)
      );
      rows.append(row);
    }
    empty.hidden = exposureData.exposures.length !== 0;
    fleet.hidden = false;
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.hidden = false;
  }
}

document.querySelector("#access-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  document.querySelector("[data-testid='dashboard-refresh']").hidden = false;
  await loadFleet();
});
document.querySelector("[data-testid='dashboard-refresh']").addEventListener("click", loadFleet);
