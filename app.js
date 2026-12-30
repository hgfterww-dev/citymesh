const $ = (s) => document.querySelector(s);
const paths = {
  map: "M3 5l6-3 6 3 6-3v17l-6 3-6-3-6 3zM9 2v17M15 5v17",
  chart: "M4 20V11M11 20V4M18 20V8",
  book: "M5 4q0-2 3-2h12v20H8q-3 0-3-3zM5 18h15M9 7h7M9 11h4",
  bolt: "M14 2 4 14h7l-1 8 10-13h-7z",
  line: "M3 18l6-7 4 4 8-11M14 4h7v7",
  build:
    "M3 21V8h8v13M11 21V3h9v18M2 21h20M7 12v1M7 16v1M15 7h1M15 11h1M15 15h1",
  sliders: "M3 7h4m5 0h9M3 17h9m5 0h4M7 5h5v4H7zM12 15h5v4h-5z",
  target:
    "M12 2v4m0 12v4M2 12h4m12 0h4M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0M13 12a1 1 0 1 1-2 0 1 1 0 0 1 2 0",
  water: "M12 2Q5 11 5 15a7 7 0 0 0 14 0Q19 11 12 2zM9 15q0 2 2 3",
  goods: "M2 7l10-5 10 5v10l-10 5-10-5zM2 7l10 5 10-5M12 12v10M7 5l10 5",
  users:
    "M15 21v-2q0-5-6-5t-6 5v2M13 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M17 4q6 3 0 7M18 14q4 1 4 6",
  coin: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M15 8h-4a2 2 0 0 0 0 4h2a2 2 0 0 1 0 4H9M12 6v2m0 8v2",
  smile: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M8 14q4 6 8 0M9 9v1m6-1v1",
  jobs: "M3 7h18v13H3zM8 7V4h8v3M3 12q9 4 18 0M12 13v2",
  home: "M2 11 12 2l10 9M5 9v12h14V9M10 21v-7h4v7",
};
const icon = (k) =>
  `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round"><path d="${paths[k]}"/></svg>`;
document
  .querySelectorAll("[data-icon]")
  .forEach((b) => b.insertAdjacentHTML("afterbegin", icon(b.dataset.icon)));
const esc = (s) =>
  String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const fmt = (n) => n.toLocaleString("en-US"),
  money = (n) =>
    (n < 0 ? "−" : "") +
    fmt(Math.trunc(Math.abs(n) / 100)) +
    (n % 100 ? "." + String(Math.abs(n) % 100).padStart(2, "0") : "") +
    " cr",
  pct = (n) => +(n / 100).toFixed(2) + "%";
const title = (s) =>
  esc(s)
    .replaceAll("_", " ")
    .replace(/^./, (x) => x.toUpperCase());
const palette = { electricity: "#ee9b07", water: "#308cf1", goods: "#945bde" };
const badge = (k, c) => `<span class="icon" style="--c:${c}">${icon(k)}</span>`;
const input = (key, name, value, min = 0, max = 1000000) =>
  `<label>${name}<input required type="number" name="${key}" min="${min}" max="${max}" value="${value}"></label>`;
const options = (keys) =>
  keys.map((k) => `<option value="${esc(k)}">${title(k)}</option>`).join("");
let s,
  cat,
  timer,
  busy = false,
  toastTimer,
  plan = [],
  scenario;
const base = "/api/v1/worlds",
  url = () => base + "/" + s.worldId,
  modal = $("#modal");
async function api(path, body) {
  const res = await fetch(
    path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const data = await res.json();
  if (!res.ok) {
    if (
      data.error.code === "revision_conflict" ||
      data.error.code === "tick_conflict"
    ) {
      const latest = await api(url());
      render(latest);
      modal.close();
      throw Error("City refreshed. Review the new state before trying again.");
    }
    throw Error(data.error.message);
  }
  return data;
}
function toast(msg) {
  if (modal.open) {
    $("#err").textContent = msg;
    return;
  }
  $("#toast").textContent = msg;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("#toast").textContent = ""), 3600);
}
function pause() {
  clearInterval(timer);
  timer = null;
  $("#play").textContent = "▶";
}
function show(name, html, wide = false) {
  pause();
  modal.classList.toggle("wide", wide);
  modal.classList.remove("lab");
  $("#content").innerHTML =
    `<div class="row"><h1>${name}</h1>${s ? '<button class="close" aria-label="Close">×</button>' : ""}</div><div id="err"></div><div class="stack">${html}</div>`;
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
  const first = $("#content input:not([type=checkbox])");
  if (first && first.type === "text") first.select();
}
modal.oncancel = (e) => {
  if (!s) e.preventDefault();
};
function resumeTarget() {
  const key = "scenarioEnd." + s.worldId;
  const end = Number(localStorage.getItem(key));
  if (Number.isSafeInteger(end) && end > s.tick) return end;
  if (end) localStorage.removeItem(key);
  return null;
}
function render(data) {
  s = data;
  const times = s.extensions.constructionTimes || {};
  for (const b of cat.buildings) {
    b.buildTicks = times[b.normalTicks] ?? b.normalTicks;
    b.upgradeTicks = times[2] ?? 2;
  }
  localStorage.city = s.worldId;
  mapView(s);
  $("#world").innerHTML = "<span>" + esc(s.name) + "</span>";
  $("#day").textContent = "Day " + fmt(s.tick);
  const stat = (k, c, name, value) =>
    `<div class="row stat">${badge(k, c)}<div><small>${name}</small><strong>${value}</strong></div></div>`;
  $("#stats").innerHTML =
    `<div class="row"><h2>City pulse</h2><button class="link" data-open="why">Why?</button></div>` +
    stat("users", "#5564e8", "Population", fmt(s.population)) +
    stat("coin", "#079d76", "Treasury", money(s.treasuryCents)) +
    stat("smile", "#ef9900", "Happiness", pct(s.happinessBasisPoints)) +
    `<button id="jobSummary" class="jobSummary" data-open="jobs" title="View jobs, workers and factory openings">
       <span class="row">${badge("jobs", "#8652d4")}<span>Total jobs</span><strong id="totalJobs">${fmt(s.jobs)}</strong></span>
       <span class="jobPair"><span>Filled<strong id="filledJobs">${fmt(s.employed)}</strong></span>
         <span>Vacant<strong id="vacantJobs">${fmt(s.jobs - s.employed)}</strong></span></span>
       <small class="row">Workforce <b>${fmt(s.labourForce)}</b></small>
     </button>` +
    stat(
      "home",
      "#278bbf",
      s.population > s.housingCapacity
        ? `<span class="bad">${fmt(s.population - s.housingCapacity)} without homes</span>`
        : "Housing used",
      fmt(Math.min(s.population, s.housingCapacity)) +
        " / " +
        fmt(s.housingCapacity),
    );
  const daily = s.extensions.daily;
  if (daily) {
    const balance = daily.closingCents - daily.openingCents;
    $("#stats").insertAdjacentHTML(
      "beforeend",
      `<button class="row briefing" data-open="report"><span>Day report</span><b class="${balance < 0 ? "bad" : "good"}">${balance >= 0 ? "+" : ""}${money(balance)} ›</b></button>`,
    );
  }
  const end = resumeTarget();
  if (end)
    $("#stats").insertAdjacentHTML(
      "beforeend",
      `<button class="soft briefing" id="resume">Resume scenario · ${fmt(end - s.tick)}d left</button>`,
    );
  const shortages = [];
  $("#resources").innerHTML =
    '<div class="row"><h2>Daily supply</h2><button class="link" data-open="flows">Details</button></div>' +
    Object.entries(palette)
      .map(([k, c]) => {
        const r = s.resources[k],
          short = r.served < r.demand;
        if (short) shortages.push(k);
        const rate = r.demand ? (100 * r.served) / r.demand : 0;
        return `<div class="network" style="--c:${c}"><div class="row"><div class="bar">${badge(k === "electricity" ? "bolt" : k, c)}<b>${title(k)}</b></div><span class="tag ${short ? "bad" : ""}">${!s.tick ? "Ready" : short ? "Shortage" : r.demand ? "Supplied" : "Idle"}</span></div>
 <div class="track"><div style="width:${rate}%"></div></div><small>${s.tick ? fmt(r.served) + " / " + fmt(r.demand) + " " + r.unit + " served" : fmt(r.productionCapacity) + " " + r.unit + " capacity"}</small></div>`;
      })
      .join("");
  const building = Object.values(s.buildings.underConstruction).reduce(
    (sum, n) => sum + n,
    0,
  );
  const upgrades = s.extensions.projects.reduce(
    (sum, p) => sum + (p.upgrade ? p.quantity : 0),
    0,
  );
  const construction = [
    building && fmt(building) + " under construction",
    upgrades && fmt(upgrades) + " upgrading",
  ]
    .filter(Boolean)
    .join(" · ");
  let msg = !s.extensions.upkeepPaid
    ? "Unpaid upkeep · output capped"
    : shortages.length
      ? title(shortages.join(" + ")) + " shortage"
      : s.activeEvents.length
        ? s.activeEvents.length + " scheduled or active"
        : construction;
  if (
    s.extensions.relief ||
    s.extensions.conservation ||
    s.extensions.reserveBasisPoints
  ) {
    $("#resources").insertAdjacentHTML(
      "beforeend",
      '<button class="link briefing" data-open="policy">' +
        [
          s.extensions.relief ? "Support" : "",
          s.extensions.conservation ? "Conserving" : "",
          s.extensions.reserveBasisPoints
            ? "Reserve " + pct(s.extensions.reserveBasisPoints)
            : "",
        ]
          .filter(Boolean)
          .join(" · ") +
        " ›</button>",
    );
  }
  $("#alert").innerHTML = msg
    ? `<button data-open="${shortages.length || !s.extensions.upkeepPaid ? "why" : s.activeEvents.length ? "events" : "build"}">${icon("bolt")}${msg} ›</button>`
    : !s.tick
      ? '<button data-open="guide">Select a block to build · City goals ›</button>'
      : "";
}
async function load(data) {
  $("#toast").textContent = "";
  cat = await api(base + "/" + data.worldId + "/catalog");
  render(data);
  modal.close();
}
async function advance(ticks) {
  if (busy) return;
  busy = true;
  $("#toast").textContent = "";
  try {
    const safe = (city) =>
      city.extensions.upkeepPaid &&
      Object.values(city.resources).every((r) => r.served === r.demand);
    const wasSafe = safe(s);
    render(await api(url() + "/advance", { ticks, expectedTick: s.tick }));
    if (timer && wasSafe && !safe(s)) {
      pause();
      toast("Paused on a service disruption. Open Day report to investigate.");
    }
  } catch (e) {
    pause();
    toast(e.message);
    render(await api(url()));
  } finally {
    busy = false;
  }
}
function action(type, params) {
  return { type, params, actionId: crypto.randomUUID() };
}
async function enact(items) {
  render(
    await api(url() + "/plan", {
      items,
      expectedTick: s.tick,
      expectedSeq: s.extensions.seq,
    }),
  );
  modal.close();
  toast("Plan applied · advance to see the effects");
}
const rev = () => ({ expectedTick: s.tick, expectedSeq: s.extensions.seq });
function disruptions(state) {
  const x = state.extensions,
    d = x.daily || {},
    lines = [];
  if (d.absent != null)
    lines.push(fmt(d.absent) + " people out of the workforce");
  if (d.strikers != null)
    lines.push(fmt(d.strikers) + " industrial shifts unpaid");
  if (d.productivity != null)
    lines.push("Output per worker " + pct(d.productivity));
  if (d.workStopped)
    lines.push(
      "Construction stoppage · existing single builds keep their dates",
    );
  for (const [k, lost] of Object.entries(x.destroyed || {})) {
    const unit = state.resources[k].unit;
    lines.push(
      title(k) +
        " · " +
        fmt(lost) +
        " " +
        unit +
        "/day of original capacity lost. Build replacement capacity.",
    );
  }
  return lines.length
    ? '<div class="info">' + lines.join("<br>") + "</div>"
    : "";
}
function eventLabel(e) {
  const p = e.params;
  if (e.type === "population_influx") return fmt(p.people) + " arrivals";
  if (
    !["supply_shock", "demand_shock", "import_price_shock"].includes(e.type)
  ) {
    const spec = cat.events.find((r) => r.eventType === e.type);
    const values = Object.entries(p).map(([k, v]) => {
      const label = spec?.paramsSchema?.properties[k]?.title || k;
      if (typeof v !== "number")
        return (
          esc(label) + " " + esc(typeof v === "string" ? v : JSON.stringify(v))
        );
      return (
        esc(label) +
        " " +
        (k.endsWith("BasisPoints")
          ? pct(v)
          : k.endsWith("Cents")
            ? money(v)
            : esc(v))
      );
    });
    return (
      title(e.type.replace(/^x_/, "")) +
      (values.length ? " · " + values.join(" · ") : "")
    );
  }
  const scale =
    e.type === "supply_shock"
      ? "production " +
        pct(p.productionFactorBasisPoints) +
        " · imports " +
        pct(p.importFactorBasisPoints)
      : e.type === "demand_shock"
        ? "demand " + pct(p.demandFactorBasisPoints)
        : "import price " + pct(p.priceFactorBasisPoints);
  return title(p.resource) + " · " + scale;
}
function entryText(e) {
  if (e.kind === "event")
    return (
      eventLabel({ type: e.eventType, params: e.details }) +
      " · days " +
      e.startTick +
      "–" +
      e.endTick
    );
  if (e.kind === "action")
    return (
      description([{ type: e.actionType, params: e.details }]) +
      (e.details.completeTick
        ? " · complete day " + e.details.completeTick
        : "")
    );
  return esc(e.message || "");
}
const pages = {
  transit,
  people,
  guide,
  jobs() {
    const x = s.extensions,
      seeking = s.labourForce - s.employed;
    const industrial = x.assets.jobs.reduce((sum, n) => sum + n, 0);
    const spec = cat.buildings.find((b) => b.buildingType === "factory");
    const pipeline = x.projects
      .filter((p) => p.buildingType === "factory")
      .map((p) => {
        const n =
          (p.quantity ?? 1) *
          (p.upgrade ? Math.floor(spec.jobs / 2) : spec.jobs);
        return `<p>Day ${fmt(p.completeTick + 1)} · ${blockName(p.location)} · +${fmt(n)} jobs${p.upgrade ? " from upgrades" : ""}</p>`;
      });
    if (x.activateTomorrow) {
      const built = Object.values(x.sites).reduce(
        (sum, { factory }) =>
          factory
            ? sum +
              factory.count * spec.jobs +
              factory.upgraded * Math.floor(spec.jobs / 2)
            : sum,
        0,
      );
      if (built > industrial)
        pipeline.unshift(
          `<p>Day ${fmt(s.tick + 1)} · +${fmt(built - industrial)} jobs from completed work</p>`,
        );
    }
    show(
      "Jobs & workers",
      `
    <div class="grid"><div class="box"><h3>${fmt(s.jobs)} total jobs</h3>
    <p>${fmt(s.employed)} filled · ${fmt(s.jobs - s.employed)} vacant</p></div>
    <div class="box"><h3>${fmt(s.labourForce)} in the workforce</h3>
    <p>${fmt(seeking)} seeking work · ${fmt(s.population - s.labourForce)} outside the workforce</p></div></div>
    <div class="info">${!s.labourForce ? "No residents are currently available for work." : seeking ? "A factory can provide jobs for people looking for work. Firms also open and close as services, taxes and spending change." : "Everyone in the workforce has a job. Adding positions increases vacancies until more workers are available."}</div>
    <div><h3>Where jobs come from</h3><p>${fmt(s.jobs - industrial)} at ${fmt(s.businesses)} businesses · ${fmt(industrial)} at player factories</p>
    <p>New jobs open the day after construction finishes. A strike can lower pay while workers keep their jobs.</p></div>
    ${pipeline.length ? "<div class='box'><h3>Upcoming factory jobs</h3>" + pipeline.join("") + "</div>" : ""}
    <div class="row"><button class="soft" data-open="people">District hiring</button><button class="primary" data-open="build">Build</button></div>`,
      true,
    );
  },
  report() {
    const x = s.extensions,
      d = x.daily;
    const delta = s.businesses - d.openingFirms;
    show(
      "Day " + s.tick + " report",
      `<div class="grid"><div class="box"><small>Operating balance</small><h1 class="${d.closingCents >= d.openingCents ? "good" : "bad"}">${money(d.closingCents - d.openingCents)}</h1><p>${money(d.openingCents)} → ${money(d.closingCents)}</p></div><div class="box"><small>Business activity</small><h1>${fmt(s.businesses)} firms</h1><p>${delta ? fmt(Math.abs(delta)) + (delta > 0 ? " opened" : " closed") : "No net change"} · ${fmt(d.payrollWorkers)} paid workers</p></div></div>
  ${disruptions(s)}
  ${d.events.length ? '<div class="info">' + d.events.map(eventLabel).join("<br>") + "</div>" : ""}
  <div class="networkTable"><table id="outputTable"><tr><th>Network</th><th>Installed</th><th>Available</th><th>Produced</th><th>Served</th><th>Unmet</th></tr>
  ${Object.keys(palette)
    .map((k) => {
      const r = s.resources[k],
        original = d.installed?.[k];
      const available =
        d.available?.[k] ??
        Math.floor((r.productionCapacity * d.uptime[k]) / 10000);
      return `<tr><td>${title(k)} <small>${esc(r.unit)}</small></td><td>${original == null ? "—" : fmt(original)}</td><td>${fmt(available)}</td><td>${fmt(r.produced)}</td><td>${r.demand ? pct(x.coverage[k]) : "Idle"}</td><td class="${r.served < r.demand ? "bad" : ""}">${fmt(r.demand - r.served)}</td></tr>`;
    })
    .join("")}</table></div>
  <p>${d.installed ? "" : "Installed capacity was not recorded for this older day. "}Installed includes original capacity and operating projects before damage. Available accounts for damage, disruptions, staffing and service limits. Imports and stocks can cover gaps in local output.</p>
  <p>${!x.upkeepPaid ? "Unpaid maintenance limits output to 60%. " : ""}Electricity runs pumps. Factories need power and water. The weakest network served ${pct(Math.min(...Object.values(x.coverage)))} of demand.</p>
  ${Object.values(d.reserveBought).some(Boolean) ? `<p>Reserve purchases · ${fmt(d.reserveBought.water || 0)} L water · ${fmt(d.reserveBought.goods || 0)} goods</p>` : ""}
  <div class="row"><span>Payroll tax</span><b class="good">+${money(d.taxCents)}</b></div>
  ${d.grantCents ? `<div class="row"><span>Emergency grant</span><b class="good">+${money(d.grantCents)}</b></div>` : ""}
  ${d.subsidyCents ? `<div class="row"><span>Jobseeker support</span><b>${money(-d.subsidyCents)}</b></div>` : ""}
  <div class="row"><span>Maintenance</span><b>${x.upkeepPaid ? money(-d.upkeepDueCents) : "Unpaid · " + money(d.upkeepDueCents) + " due"}</b></div>
  <div class="row"><span>Imports including reserves</span><b>${money(-d.importCents)}</b></div>
  <div class="row"><button class="soft" data-open="why">Happiness & migration</button><button class="primary" data-open="forecast">Explore a response</button></div>`,
      true,
    );
  },
  fork() {
    show(
      "Branch city",
      `<p>Copy day ${s.tick}, including history, active projects and scheduled shocks. Changes in the copy will stay separate.</p><form class="stack" id="fork"><label>Copy name<input name="name" maxlength="80" required value="${esc(s.name.slice(0, 65))} · branch"></label><button class="primary">Create independent copy</button></form>`,
    );
  },
  async worlds() {
    const { worlds } = await api(base);
    show(
      "My cities",
      `<button class="primary" data-open="create">＋ Create city</button><button class="soft" data-open="fork">Branch current city</button>` +
        worlds
          .reverse()
          .map(
            (w) =>
              `<button class="row box" data-id="${w.worldId}"><span class="wrap">${esc(w.name)}</span><small>Day ${w.tick} · ${fmt(w.population)} residents</small></button>`,
          )
          .join(""),
    );
  },
  async create() {
    const presets = await api("/api/v1/presets");
    const defaults = presets[1];
    show(
      "Create a city",
      `<p>Choose a starting population and a seed. Your city saves automatically after each decision.</p>
 <form id="create" class="stack"><label>Starting scale<select id="preset">${presets.map((p, i) => `<option value="${i}" ${i === 1 ? "selected" : ""}>${esc(p.name)} · ${fmt(p.initialPopulation)}</option>`).join("")}</select></label><label>City name<input name="name" required maxlength="80" value="Bayhaven"></label>
 <div class="grid">${input("initialPopulation", "Residents", defaults.initialPopulation, 1)}${input("seed", "Seed", defaults.seed, 0, 4294967295)}
 ${input("initialTreasuryCents", "Treasury (cents)", defaults.initialTreasuryCents, 0, 1e15)}${input("taxRateBasisPoints", "Tax (100 = 1%)", defaults.taxRateBasisPoints, 0, 5000)}</div>
 <label class="bar"><input name="randomEvents" type="checkbox" checked>Random disruptions</label>
 <button class="primary">Create city</button></form>`,
    );
    $("#preset").onchange = (e) => {
      const i = +e.target.value,
        form = $("#create");
      const config = presets[i];
      for (const key of [
        "seed",
        "initialTreasuryCents",
        "initialPopulation",
        "taxRateBasisPoints",
      ])
        form.elements[key].value = config[key];
      form.elements.randomEvents.checked = config.randomEvents;
    };
  },
  why() {
    const x = s.extensions;
    show(
      "City pulse",
      `<p>Day ${s.tick} · ${fmt(s.businesses)} businesses · ${fmt(s.jobs)} jobs · ${fmt(Math.max(0, s.population - s.housingCapacity))} without homes</p>
 <div class="info">${!x.upkeepPaid ? "Upkeep was unaffordable. Output is capped at 60%. " : ""}Electricity runs the pumps. Factories need both electricity and water. The least reliable service limits payroll and business survival. Low happiness can drive people out every seventh day.</div>
 <h3>Happiness · ${pct(s.happinessBasisPoints)}</h3>
 ${
   s.tick
     ? `<p>Daily target starts at 93%. Each day closes a quarter of the gap to the adjusted target. Today’s deductions in percentage points</p>
 ${Object.entries(x.impacts)
   .filter(([, v]) => v)
   .map(
     ([k, v]) =>
       `<div class="row">${title(k)}<b class="bad">−${v / 100}</b></div>`,
   )
   .join("")}
 <p>${x.migrationIn} arrivals and ${x.migrationOut} departures today.</p>`
     : "<p>Advance one day to see the first breakdown.</p>"
 }
 <button class="primary" data-open="forecast">Compare decisions</button>`,
    );
  },
  flows() {
    show(
      "Resource balance",
      `<p>Day ${s.tick} · Electricity in kWh, water in litres, goods in units.</p>
 <table><tr><th>Flow</th><th>Electricity</th><th>Water</th><th>Goods</th></tr>
 ${[
   "productionCapacity",
   "produced",
   "importLimit",
   "imported",
   "importPricePer1000Cents",
   "stockStart",
   "demand",
   "served",
   "stockEnd",
   "storageCapacity",
 ]
   .map(
     (k) =>
       `<tr><td>${k.startsWith("importPrice") ? "Cents / 1,000" : title(k.replace(/[A-Z]/g, (c) => " " + c.toLowerCase()))}</td>${Object.keys(
         palette,
       )
         .map((r) => "<td>" + fmt(s.resources[r][k]) + "</td>")
         .join("")}</tr>`,
   )
   .join("")}</table>
 <p>Surplus fills stores. Imports cover remaining demand in order of power, water, then goods. Yesterday’s figures stay visible until the next day.</p><button class="soft" data-open="build">Expand capacity</button>`,
      true,
    );
  },
  build() {
    const x = s.extensions;
    const codes = [
      ...new Set([
        ...Object.keys(x.sites),
        ...x.projects.map((p) => codeOf(p.location)),
      ]),
    ];
    show(
      "Build",
      `<div class="row"><b>${money(s.treasuryCents)} available</b><button id="pick" class="soft">Pick on map</button></div>
   <p>Choose a preferred site or click any land block. Prices and output scale with the starting city. Order up to 100 facilities at once.</p>
   ${x.constructionTimes ? '<div class="info">Prices are unchanged. Delivery estimates include scheduled work stoppages, up to 30 days per order.</div>' : ""}
   ${cat.buildings.map((b) => `<div class="box row"><div><h3>${title(b.buildingType)} · ${s.buildings.built[b.buildingType]} built</h3><p>${fmt(b.preferredOutput)} ${b.unit} in ${x.districts[b.district].name}</p><small>${b.buildTicks} days · ${money(b.upkeepCentsPerTick)} upkeep/day</small></div><button class="primary" data-build="${b.buildingType}">${money(b.costCents)} ›</button></div>`).join("")}
   ${codes.length ? "<h3>Inspect and upgrade</h3>" : ""}
   ${codes
     .map(
       (code) =>
         `<button class="box row" data-block="${code}">${blockName(parseBlock(code))} · ${x.districts[areaOf(parseBlock(code))].name}<small>${Object.keys(
           x.sites[code] || {},
         )
           .map(title)
           .join(", ")} ${x.projects
           .filter((p) => codeOf(p.location) === code)
           .map(
             (p) =>
               " · " + title(p.buildingType) + " ready day " + p.completeTick,
           )
           .join("")}</small></button>`,
     )
     .join("")}`,
      true,
    );
    $("#pick").onclick = () => {
      modal.close();
      toast("Select a land block. Drag to pan or scroll to zoom.");
    };
  },
  policy() {
    show(
      "Policies",
      `<form class="stack" id="policy">${input("rate", "Payroll tax in basis points (100 = 1%)", s.taxRateBasisPoints, 0, 5000)}
 <p>Higher taxes increase revenue per worker but reduce business demand and happiness.</p>
 <div class="box"><label class="bar"><input name="save" type="checkbox" ${s.extensions.conservation ? "checked" : ""}>Conservation programme</label><p>Cut water use by 30% and electricity by 15%. Residents lose 4.5 points of target happiness.</p></div>
 <div class="box">${input("reserve", "Reserve target (100 = 1%)", s.extensions.reserveBasisPoints || 0, 0, 10000)}<p>Buy spare water, then goods after serving current demand. Higher targets protect against interruptions but use cash at today’s import price. Zero stops extra buying.</p></div>
 <div class="box"><label class="bar"><input name="relief" type="checkbox" ${s.extensions.relief ? "checked" : ""}>Jobseeker support</label><p>Pay up to 4 credits per unemployed worker after taxes. If cash runs out, households receive only the available balance.</p></div>
 <button class="primary">Apply policies</button></form>`,
    );
  },
  async ledger(after = 0) {
    const data = await api(url() + "/history?limit=40&afterSeq=" + after);
    show(
      "City ledger",
      `<div class="row"><b>${money(s.treasuryCents)}</b><button class="soft" data-after="0">First page</button><button class="soft" id="recent">Latest entries</button></div><table><tr><th>Day</th><th>Entry</th><th>Credits / detail</th></tr>` +
        data.entries
          .map(
            (e) =>
              `<tr><td>${e.tick}</td><td>${title(e.category || e.actionType || e.eventType || e.kind)}<small> ${esc(e.description || "")}</small></td><td>${e.amountCents ? money(e.amountCents) : entryText(e)}</td></tr>`,
          )
          .join("") +
        "</table>" +
        (data.nextAfterSeq
          ? `<button data-after="${data.nextAfterSeq}">Next page</button>`
          : ""),
      true,
    );
  },
  async trends(end = s.tick) {
    const { points } = await api(url() + "/metrics?toTick=" + end);
    const start = points[0].tick;
    const last = points.at(-1);
    const firstLoss = points.find(
      (p) =>
        p.tick &&
        (!p.extensions.upkeepPaid ||
          Object.values(p.resources).some((r) => r.served < r.demand)),
    );
    const coverage = points
      .filter((p) => p.tick)
      .map((p) => p.extensions.coverage);
    const summary = Object.keys(palette)
      .map((k) => {
        const days = coverage.filter((c) => c[k] < 10000).length;
        return `<div class="row"><b>${title(k)}</b><span class="${days ? "bad" : "good"}">${days} shortage days · ${pct(Math.min(10000, ...coverage.map((c) => c[k])))} minimum served</span></div>`;
      })
      .join("");
    show(
      "City trends",
      `<div class="row">
        <button class="soft" id="older" ${start ? "" : "disabled"}>← Earlier</button>
        <b>Days ${start}–${end} of ${s.tick}</b>
        <button class="soft" id="newer" ${end < s.tick ? "" : "disabled"}>Later →</button>
      </div>` +
        (coverage.length ? summary : "") +
        `<div class="box stack">
          <div class="row reviewControls"><b>Inspect a day</b>
          ${firstLoss ? `<button id="firstLoss" class="link">First disruption in view · day ${firstLoss.tick}</button>` : ""}
          <form id="jump" class="bar"><input aria-label="Day number" type="number" min="0" max="${s.tick}" value="${end}" required><button class="soft">Go</button></form></div>
          <input id="past" aria-label="Review timeline" type="range" min="${start}" max="${end}" value="${end}">
          <div id="review" aria-live="polite"></div>
        </div>` +
        ["population", "treasuryCents", "happinessBasisPoints", "employed"]
          .map((key, i) => {
            const f = [fmt, money, pct, fmt][i];
            return `<div class="box"><div class="row"><b>${["Residents", "Treasury", "Happiness", "Employed"][i]}</b>${f(points[0][key])} → ${f(last[key])}</div><div class="historicChart">${chart(points, key)}</div></div>`;
          })
          .join(""),
      true,
    );
    const slider = $("#past"),
      day = $("#jump input");
    const open = (tick) =>
      pages.trends(tick).catch((err) => toast(err.message));
    $("#older").onclick = () => open(start - 1);
    $("#newer").onclick = () => open(Math.min(s.tick, end + 100));
    function inspect(tick) {
      day.value = slider.value = tick;
      $("#review").innerHTML = reviewDay(points[tick - start]);
      $("#content").style.setProperty(
        "--cursor",
        (100 * (tick - start)) / Math.max(1, end - start) + "%",
      );
    }
    slider.oninput = () => inspect(+slider.value);
    if (firstLoss) $("#firstLoss").onclick = () => inspect(firstLoss.tick);
    $("#jump").onsubmit = (e) => {
      e.preventDefault();
      e.stopPropagation();
      const tick = +day.value;
      if (start <= tick && tick <= end) inspect(tick);
      else open(tick);
    };
    inspect(end);
  },
  events() {
    show(
      "Events",
      `<div class="row"><button class="soft" id="dry">Dry season scenario</button><label>Import scenario JSON<input id="file" type="file" accept=".json"></label></div>
 <div class="row"><label>Practice scenario<select id="practice">${options(["compound", "epidemic", "strike", "productivity", "destruction", "construction_delay"])}</select></label><button class="soft" id="tryScenario">Preview practice</button></div>
 ${s.activeEvents.map((e) => `<div class="info">${eventLabel(e)} · days ${e.startTick}–${e.endTick}<small> ${e.source}</small></div>`).join("")}
 <form class="stack" id="event"><label>Disruption<select id="type" name="type">${options(cat.events.map((e) => e.eventType))}</select></label>
 ${input("startTick", "First day", s.tick + 1, s.tick + 1, Number.MAX_SAFE_INTEGER)}
 <div class="stack" id="params"></div><button class="primary">Schedule event</button></form>`,
    );
    $("#type").onchange = eventFields;
    eventFields();
    $("#file").onchange = async (e) => {
      try {
        preview(JSON.parse(await e.target.files[0].text()));
      } catch (err) {
        toast(err.message);
      }
    };
  },
  forecast(initial = []) {
    plan = initial;
    show(
      "Forecast lab",
      `<div class="row controls"><select id="horizon" aria-label="Planning horizon">${[7, 30, 90, 180, 365].map((n) => `<option value="${n}" ${n === 30 ? "selected" : ""}>${n} days</option>`).join("")}</select>
    <select id="choice" aria-label="Proposed action">${options([...cat.buildings.map((b) => b.buildingType), "toggle_conservation", "toggle_relief", "fill_reserves", "stop_reserve_purchases", "tax_5_percent", "tax_15_percent"])}</select>
    <button class="soft" id="add">Add</button><button id="clear">Clear</button><button id="optimize" class="primary">Find plans</button></div>
    <div id="compare"></div>`,
      true,
    );
    modal.classList.add("lab");
    $("#horizon").onchange = () => compare().catch((e) => toast(e.message));
    return compare();
  },
};

function reviewDay(p) {
  const x = p.extensions,
    d = x.daily,
    h = x.households;
  const head = `<div class="row"><b>Day ${p.tick} · ${fmt(p.population)} residents</b>
    <b>Happiness ${pct(p.happinessBasisPoints)} · ${money(p.treasuryCents)}</b></div>`;
  if (!d) return head + "<p>No daily breakdown recorded.</p>";
  const unmet = Object.entries(p.resources)
    .filter(([, r]) => r.demand > r.served)
    .map(
      ([k, r]) =>
        title(k) + " short by " + fmt(r.demand - r.served) + " " + r.unit,
    );
  const projects = d.closingCents - p.treasuryCents;
  const firms = p.businesses - d.openingFirms;
  return (
    head +
    `
    <p>${fmt(p.jobs)} jobs · ${fmt(p.employed)} filled · ${fmt(p.jobs - p.employed)} vacant</p>
    ${disruptions(p)}
    ${d.events.length ? "<p>" + d.events.map(eventLabel).join(" · ") + "</p>" : ""}
    <p class="${unmet.length || !x.upkeepPaid ? "bad" : "good"}">${unmet.join(" · ") || "All demand met"}${x.upkeepPaid ? "" : " · Unpaid upkeep caps production at 60%"}</p>
    <p>${fmt(p.businesses)} firms (${firms > 0 ? "+" : ""}${fmt(firms)}) · ${fmt(d.payrollWorkers)} workers paid · ${money(d.taxCents)} tax · ${money(d.importCents)} imports</p>
    ${h ? `<p>Households · ${money(h.netCents)} net income · ${money(h.essentialsCents)} essentials · ${pct(h.discretionaryBasisPoints)} of optional demand funded for tomorrow</p>` : ""}
    <p>${fmt(x.migrationIn)} arrived · ${fmt(x.migrationOut)} left · Operating balance ${money(d.closingCents - d.openingCents)}${projects ? " · Investments " + money(projects) : ""}</p>`
  );
}

function timePosition(points, tick) {
  return (
    (tick - points[0].tick) / Math.max(1, points.at(-1).tick - points[0].tick)
  );
}
function chart(points, k, other = []) {
  const values = [...points, ...other].map((p) => p[k]),
    min = Math.min(...values),
    max = Math.max(...values);
  const line = (arr, c) =>
    `<polyline stroke="${c}" stroke-width="3" fill="none" points="${arr.map((p) => [600 * timePosition(arr, p.tick), max === min ? 60 : 112 - (104 * (p[k] - min)) / (max - min)].join(",")).join(" ")}"/>`;
  return `<svg class="chart" viewBox="0 0 600 120" preserveAspectRatio="none"><path d="M0 10H600M0 60H600M0 110H600" stroke="#e3e9ef"/>${line(points, "#535be8")}${line(other, "#0ca985")}</svg>`;
}
function description(actions) {
  return (
    actions
      .map(({ type, params: p }) => {
        if (p.buildingType)
          return (
            (type === "upgrade" ? "Upgrade " : "") +
            (p.quantity > 1 ? p.quantity + " × " : "") +
            title(p.buildingType) +
            (p.location ? " · " + blockName(p.location) : "")
          );
        if (type === "open_line")
          return (
            "Bus · " +
            s.extensions.districts[p.fromDistrict].name +
            " ↔ " +
            s.extensions.districts[p.toDistrict].name
          );
        if (type === "relief")
          return "Jobseeker support " + (p.enabled ? "on" : "off");
        if (type === "conservation")
          return "Conservation " + (p.enabled ? "on" : "off");
        if (type === "set_reserve")
          return "Reserve " + pct(p.targetBasisPoints);
        return "Tax " + pct(p.taxRateBasisPoints);
      })
      .join(" + ") || "Keep current policy"
  );
}
const measures = [
  ["Happiness", "happinessBasisPoints", pct],
  ["Treasury", "treasuryCents", money],
  ["Residents", "population", fmt],
  ["Filled jobs", "employed", fmt],
  ["Total jobs", "jobs", fmt],
  ["Weakest supply", "coverage", pct],
];
function comparison(data, isScenario) {
  const { baseline: a, plan: b, summary } = data;
  const one = isScenario ? "Without events" : "Current policy",
    two = isScenario ? "With events" : "Plan";

  const kpis = [
    ["Days with shortages", "shortageDays", fmt],
    ["Mean happiness", "meanHappiness", pct],
    ["Import bill", "importCents", money],
    ["Lowest cash", "minTreasuryCents", money],
    ["Payroll taxes", "taxCents", money],
    ["Unpaid days", "unpaidDays", fmt],
    ["Departures", "departures", fmt],
  ];
  const row = (title, left, right) =>
    `<tr><td>${title}</td><td>${left}</td><td>${right}</td></tr>`;
  const header = `<tr><th>Full period</th><th>${one}</th><th>${two}</th></tr>`;
  return `<div class="grid comparison"><div class="box"><div class="row"><b>Day ${a[0].tick}–${a.at(-1).tick}${a.length < a.at(-1).tick - a[0].tick + 1 ? " · sampled" : ""}</b><select id="measure" aria-label="Chart metric">${measures.map(([label, k]) => `<option value="${k}">${label}</option>`).join("")}</select></div>
 <div id="graph"></div><input type="range" id="cursor" min="0" max="${a.length - 1}" value="${a.length - 1}" aria-label="Inspect day">
 <table id="values"></table></div>
 <div class="box"><table>${header}${kpis.map(([label, k, f]) => row(label, f(summary.baseline[k]), f(summary.plan[k]))).join("")}</table>
 <h3>Shortage days</h3>
 <table>${Object.keys(palette)
   .map((k) =>
     row(
       title(k),
       summary.baseline.networks[k].days,
       summary.plan.networks[k].days,
     ),
   )
   .join("")}</table></div></div>
    <details class="impact"><summary>Household impact</summary><table>${header}${[
      ["Days with a housing gap", "homelessDays", fmt],
      ["Days below essential costs", "householdGapDays", fmt],
      ["Disposable income", "disposableCents", money],
      ["Travel costs", "transitCents", money],
      ["Jobseeker benefits", "subsidyCents", money],
      ["Lowest factory staffing", "lowestStaffing", pct],
    ]
      .map(([label, key, f]) =>
        row(label, f(summary.baseline[key]), f(summary.plan[key])),
      )
      .join("")}</table></details>`;
}
function bindChart(data, isScenario = false) {
  const a = data.baseline,
    b = data.plan;
  const slider = $("#cursor"),
    select = $("#measure");

  function inspect() {
    const i = +slider.value;
    $("#values").innerHTML =
      `<tr><th>Day ${a[i].tick}</th><th style="color:#535be8">${isScenario ? "Without" : "Current"}</th><th class="good">${isScenario ? "With" : "Plan"}</th></tr>${measures.map(([label, k, f]) => `<tr class="${select.value === k ? "focus" : ""}"><td>${label}</td><td>${f(a[i][k])}</td><td>${f(b[i][k])}</td></tr>`).join("")}`;
    $("#graph").style.setProperty(
      "--position",
      100 * timePosition(a, a[i].tick) + "%",
    );
  }
  select.onchange = () => {
    $("#graph").innerHTML = chart(a, select.value, b);
    inspect();
  };
  slider.oninput = inspect;
  select.onchange();
}
let requestId = 0;
async function omissions(full, ticket) {
  const target = $("#compare");
  const original = plan.slice();
  const ticks = +$("#horizon").value;
  const path = url() + "/forecast",
    revision = rev();
  const row = (label, r, i) =>
    `<tr><td>${label}</td><td>${r.shortageDays}</td><td>${r.firstShortage ?? "—"}</td>
    <td>${r.householdGapDays}</td><td>${pct(r.meanHappiness)}</td><td>${money(r.endingCents)}</td>
    <td>${i == null ? "" : `<button class="soft" data-drop="${i}">Review</button>`}</td></tr>`;
  target.innerHTML = `<section class="stack">
    <div class="row"><h2>What if one decision changed?</h2><button id="back">Back to forecast</button></div>
    <p>Each row removes one decision from the full plan for ${ticks} days. All other decisions, the seed and events stay fixed. Effects interact, so differences cannot be added.</p>
    <div class="box" style="overflow:auto"><table id="effects"><thead><tr><th>Omitted decision</th><th>Shortage days</th><th>First shortage</th><th>Days below essentials</th><th>Mean happiness</th><th>Closing cash</th><th></th></tr></thead>
    <tbody>${row("Full plan", full)}</tbody></table></div>
    <p id="progressEffects" role="status">Simulating alternatives…</p></section>`;
  const table = $("#effects tbody");
  const active = () => ticket === requestId && table.isConnected && modal.open;
  for (let i = 0; i < original.length; i++) {
    if (!active()) return;
    const actions = original.filter((_, j) => j !== i);
    const result = await api(path, { ...revision, ticks, actions });
    if (!active()) return;
    table.insertAdjacentHTML(
      "beforeend",
      row(description([original[i]]), result.summary.plan, i),
    );
    table.querySelector(`[data-drop="${i}"]`).onclick = () => {
      plan = actions;
      compare(original).catch((e) => toast(e.message));
    };
  }
  $("#progressEffects").textContent =
    "Review a variant to inspect its daily forecast. Your city has not changed.";
}
async function compare(restore = null) {
  const el = $("#compare"),
    ticket = ++requestId;
  el.textContent = "Calculating…";
  $("#err").textContent = "";
  const data = await api(url() + "/forecast", {
    ticks: +$("#horizon").value,
    actions: plan,
    ...rev(),
  });
  if (ticket !== requestId || !el.isConnected) return;
  el.innerHTML = `<div class="stack"><div class="row"><b>${plan.length ? description(plan) : "Add an action or find plans that fit your budget."}</b>${plan.length ? '<button id="undo" class="link">Undo</button>' : ""}</div>
 ${comparison(data, false)}
 <div class="row">${plan.length ? '<button id="isolate" class="soft">Test each decision</button>' : "<small>Drag the slider to inspect a day.</small>"}${restore ? '<button id="restorePlan">Restore full plan</button>' : ""}<button class="primary" id="apply" ${plan.length ? "" : "disabled"}>Apply plan now</button></div></div>`;
  bindChart(data);
  if ($("#isolate"))
    $("#isolate").onclick = () =>
      omissions(data.summary.plan, ticket).catch((e) => toast(e.message));
  if ($("#restorePlan"))
    $("#restorePlan").onclick = () => {
      plan = restore;
      compare().catch((e) => toast(e.message));
    };
}
function optimize() {
  const el = $("#compare");
  requestId++;
  el.innerHTML = `<div class="stack"><p>Compare up to two new buildings, conservation on or off, and reserve purchases. The cap covers construction only. Each simulation pays its own imports and upkeep.</p>
 <div class="grid">${input("budget", "Construction budget in whole credits", Math.min(20 * (s.extensions.designPopulation || 1000), Math.floor(s.treasuryCents / 100)), 0, Math.floor(s.treasuryCents / 100))}
 <label>Goal<select id="goal"><option value="reliability">Fewest shortage days</option><option value="happiness">Highest mean happiness</option><option value="treasury">Largest closing treasury</option></select></label></div>
 <div class="row"><button id="back">Back to forecast</button><button class="primary" id="find">Compare options</button></div><div id="suggestions" class="stack"></div></div>`;
  function invalidate() {
    requestId++;
    $("#suggestions").textContent =
      "Settings changed. Compare again for updated results.";
    $("#find").disabled = false;
  }
  $("[name=budget]").oninput = invalidate;
  $("#goal").onchange = invalidate;
  $("#find").onclick = async (e) => {
    const budget = $("[name=budget]");
    if (!budget.reportValidity()) return;
    const target = $("#suggestions"),
      ticket = ++requestId;
    e.target.disabled = true;
    target.textContent = "Simulating each affordable plan…";
    try {
      const { evaluated, choices } = await api(url() + "/search", {
        ...rev(),
        ticks: +$("#horizon").value,
        objective: $("#goal").value,
        budgetCents: Math.round(+budget.value * 100),
      });
      if (ticket !== requestId || !target.isConnected) return;
      target.innerHTML =
        `<small>${evaluated} plans simulated · choose a result to review before applying</small>` +
        choices
          .map(
            ({ actions, costCents, summary: r }, i) =>
              `<div class="box row"><div><h3>${description(actions)}</h3><p>${money(costCents)} upfront · ${r.shortageDays} shortage days · ${pct(r.meanHappiness)} mean happiness</p><small>Closing cash ${money(r.endingCents)} · ${r.unpaidDays} unpaid days</small></div><button data-result="${i}" class="soft">Review</button></div>`,
          )
          .join("");
      target.querySelectorAll("[data-result]").forEach(
        (btn) =>
          (btn.onclick = () => {
            plan = choices[+btn.dataset.result].actions.map((a) =>
              action(a.type, a.params),
            );
            compare().catch((err) => toast(err.message));
          }),
      );
    } catch (err) {
      toast(err.message);
    } finally {
      if (ticket === requestId) e.target.disabled = false;
    }
  };
}
function eventExample(field) {
  if (field.default !== undefined) return field.default;
  if (field.enum) return field.enum[0];
  if (field.type === "object")
    return Object.fromEntries(
      Object.entries(field.properties).map(([key, value]) => [
        key,
        key === "resource" ? "electricity" : eventExample(value),
      ]),
    );
  if (field.type === "array") return [eventExample(field.items)];
  if (field.type === "boolean") return false;
  if (field.type === "integer") return field.minimum ?? 0;
  return "";
}
function eventFields() {
  const rule = cat.events.find((e) => e.eventType === $("#type").value);
  const schema = rule.paramsSchema;
  const complex = Object.keys(schema.properties).some((k) => {
    const field = schema.properties[k];
    return (
      !schema.required.includes(k) ||
      field.enum ||
      (k !== "resource" && field.type !== "integer")
    );
  });
  const controls = complex
    ? [
        `<label>Parameters (JSON)<textarea rows="6" required id="eventJSON">${esc(JSON.stringify(eventExample(schema), null, 2))}</textarea></label>`,
      ]
    : schema.required.map((k) => {
        const field = schema.properties[k];
        if (k === "resource")
          return `<label>Resource<select name="resource">${options(Object.keys(palette))}</select></label>`;
        return input(
          k,
          esc(field.title),
          field.default,
          field.minimum,
          field.maximum,
        );
      });
  if (rule.maxDurationTicks > 1)
    controls.push(
      input(
        "durationTicks",
        "Duration in days",
        Math.min(10, rule.maxDurationTicks),
        1,
        rule.maxDurationTicks,
      ),
    );
  $("#params").innerHTML =
    `<p>${esc(rule.description)} ${schema.required.some((k) => k.endsWith("BasisPoints")) ? "Enter percentages in basis points. 10,000 means 100%." : ""}</p><div class="grid">${controls.join("")}</div>`;
}
function scenarioItems(f) {
  return f.events.map(({ event, offsetTicks }) => ({
    ...event,
    startTick: (f.world ? 0 : s.tick) + offsetTicks,
  }));
}
function phases(data) {
  const changed = data.summary.plan.periods;
  const pair = (a, b, format = fmt) => format(a) + " → " + format(b);
  return `<details id="phases" class="impact"><summary>Event timeline · ${changed.length} periods</summary>
    <p>Without → with this schedule. Each window includes every day. Overlapping events share one outcome. Replays already affect both cities.</p>
    ${changed
      .map((p, i) => {
        const base = data.summary.baseline.periods[i];
        const names = data.schedule
          .filter((e) => e.startTick <= p.first && e.endTick >= p.first)
          .map((e) => esc(e.eventId) + (e.replayed ? " (replay)" : ""));
        return `<section class="box"><h3>Days ${p.first}–${p.last} · ${names.join(", ") || "Outside scheduled events"}</h3>
        <p>Shortage days ${pair(base.shortageDays, p.shortageDays)} · Mean happiness ${pair(base.meanHappiness, p.meanHappiness, pct)}</p>
        <p>Minimum served · ${Object.keys(palette)
          .map(
            (k) =>
              title(k) + " " + pair(base.minCoverage[k], p.minCoverage[k], pct),
          )
          .join(" · ")}</p>
        <p>Import bill ${pair(base.importCents, p.importCents, money)} · Grants ${pair(base.grantCents, p.grantCents, money)}</p>
        ${p.absentDays || p.strikeDays || p.stoppedDays || p.payrollCents !== base.payrollCents ? `<p>Gross payroll ${pair(base.payrollCents, p.payrollCents, money)} · Absent worker-days ${fmt(p.absentDays)} · Unpaid shifts ${fmt(p.strikeDays)} · Work stoppage days ${fmt(p.stoppedDays)}</p>` : ""}
        <p>Closing cash ${pair(base.treasuryCents, p.treasuryCents, money)} · Residents ${pair(base.population, p.population)} · Employed ${pair(base.employed, p.employed)}</p></section>`;
      })
      .join("")}</details>`;
}
function preview(file) {
  if (
    file.formatVersion !== 1 ||
    !Array.isArray(file.events) ||
    !Number.isSafeInteger(file.runTicks) ||
    file.runTicks < 0
  )
    throw Error("Invalid scenario format");
  for (const item of file.events) {
    if (!Number.isSafeInteger(item.offsetTicks) || item.offsetTicks < 1)
      throw Error("Invalid offset");
  }
  const missing = [...new Set(file.events.map((i) => i.event.type))].filter(
    (t) => !cat.events.some((e) => e.eventType === t),
  );
  if (missing.length)
    throw Error(
      "Unsupported events: " + missing.join(", ") + ". Nothing was scheduled.",
    );
  scenario = file;
  show(
    esc(file.title),
    `<p>${esc(file.summary)}</p><div class="info">${file.world ? "New city · " + esc(file.world.name) : "Current city"} · ${file.events.length} events · ${file.runTicks} days</div>
 ${(file.observe || []).map((x) => "<p>" + esc(x) + "</p>").join("")}
 <button class="soft" id="impact" ${file.runTicks > 10000 || !file.runTicks ? "disabled" : ""}>Compare with no disruption</button><button id="schedule" class="soft">Schedule only</button><button id="run" class="primary">Schedule and run</button>`,
  );
}
async function runScenario(run) {
  const f = scenario;
  const items = scenarioItems(f);
  if (!Number.isSafeInteger((f.world ? 0 : s.tick) + f.runTicks))
    throw Error("Invalid scenario length");
  busy = true;
  try {
    const state = f.world
      ? await api("/api/v1/scenarios", { world: f.world, items })
      : await api(url() + "/scenario", { items, ...rev() });
    if (run && f.runTicks)
      localStorage.setItem(
        "scenarioEnd." + state.worldId,
        String(state.tick + f.runTicks),
      );
    await load(state);
  } finally {
    busy = false;
  }
  if (run) await continueScenario();
}

async function continueScenario() {
  const end = resumeTarget();
  if (!end) return pages.trends();
  busy = true;
  try {
    show(
      "Running scenario",
      '<p id="progress" role="status"></p><button id="stopRun" class="soft">Pause after batch</button>',
    );
    const progress = $("#progress"),
      stop = $("#stopRun");
    let paused = false;
    stop.onclick = () => {
      paused = true;
      stop.disabled = true;
      stop.textContent = "Pausing…";
    };
    $(".close").onclick = stop.onclick;
    while (s.tick < end) {
      if (!modal.open || paused || !progress.isConnected) {
        modal.close();
        toast("Paused. Resume from City pulse when ready.");
        return;
      }
      progress.textContent =
        "Day " +
        fmt(s.tick) +
        " of " +
        fmt(end) +
        " · " +
        fmt(end - s.tick) +
        " days left";
      render(
        await api(url() + "/advance", {
          ticks: Math.min(100, end - s.tick),
          expectedTick: s.tick,
        }),
      );
    }
    if (modal.open && progress.isConnected) await pages.trends();
  } catch (err) {
    modal.close();
    throw err;
  } finally {
    busy = false;
  }
}
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target,
    b = Object.fromEntries(new FormData(form));
  for (const el of form.querySelectorAll("input[type=number]"))
    b[el.name] = el.valueAsNumber;
  try {
    if (form.id === "create")
      await load(await api(base, { ...b, randomEvents: !!b.randomEvents }));
    if (form.id === "fork")
      await load(await api(url() + "/fork", { name: b.name, ...rev() }));
    if (form.id === "policy")
      await enact([
        action("set_tax_rate", { taxRateBasisPoints: b.rate }),
        action("conservation", { enabled: !!b.save }),
        action("relief", { enabled: !!b.relief }),
        action("set_reserve", { targetBasisPoints: b.reserve }),
      ]);
    if (form.id === "event") {
      const { type, startTick, durationTicks = 1, ...params } = b;
      const res = await api(url() + "/events", {
        eventId: crypto.randomUUID(),
        type,
        startTick,
        durationTicks,
        params: $("#eventJSON") ? JSON.parse($("#eventJSON").value) : params,
      });
      render(res.state);
      modal.close();
      toast("Scheduled for days " + res.startTick + "–" + res.endTick);
    }
  } catch (error) {
    toast(error.message);
  }
});
document.addEventListener("click", async (e) => {
  const btn = e.target.closest("button");
  if (!btn || (btn.type === "submit" && btn.form) || busy) return;
  const d = btn.dataset;
  try {
    if (btn.classList.contains("close")) modal.close();
    if (d.open) {
      pause();
      await pages[d.open]();
    }
    if (d.id) await load(await api(base + "/" + d.id));
    if (d.step) await advance(+d.step);
    if (d.line) {
      const [fromDistrict, toDistrict] = d.line.split(",").map(Number);
      await pages.forecast([action("open_line", { fromDistrict, toDistrict })]);
    }
    if (d.block) openBlock(parseBlock(d.block));
    if (d.build) {
      openBlock(cat.buildings.find((b) => b.buildingType === d.build).location);
      $("#facility").value = d.build;
      $("#facility").onchange();
    }
    if (d.after) await pages.ledger(+d.after);
    switch (btn.id) {
      case "recent":
        await pages.ledger(Math.max(0, s.extensions.seq - 40));
        break;
      case "home":
        $("#reset").click();
        break;
      case "play":
        if (timer) pause();
        else {
          btn.textContent = "Ⅱ";
          timer = setInterval(() => advance(1), 950);
          await advance(1);
        }
        break;
      case "tryScenario":
        preview(await api("/practice/" + $("#practice").value + ".json"));
        break;
      case "dry":
        preview(await api("/dry.json"));
        break;
      case "impact": {
        const f = scenario;
        const items = scenarioItems(f);
        const data = await api(
          f.world ? "/api/v1/scenarios/preview" : url() + "/preview",
          {
            items,
            ticks: f.runTicks,
            ...(f.world ? { world: f.world } : rev()),
          },
        );
        show(
          esc(f.title),
          `<p>Both cities start from the same state. Only new events change the second forecast. No changes have been saved.</p>${comparison(data, true)}${phases(data)}<div class="row"><button id="schedule" class="soft">Schedule only</button><button id="run" class="primary">Schedule and run</button></div>`,
          true,
        );
        modal.classList.add("lab");
        bindChart(data, true);
        break;
      }
      case "resume":
        await continueScenario();
        break;
      case "run":
      case "schedule":
        await runScenario(btn.id === "run");
        break;
      case "optimize":
        optimize();
        break;
      case "undo":
        plan.pop();
        await compare();
        break;
      case "back":
        await compare();
        break;
      case "add": {
        const k = $("#choice").value;
        plan.push(
          k === "toggle_relief"
            ? action("relief", {
                enabled: !(
                  plan.filter((a) => a.type === "relief").at(-1)?.params
                    .enabled ?? s.extensions.relief
                ),
              })
            : k === "fill_reserves" || k === "stop_reserve_purchases"
              ? action("set_reserve", {
                  targetBasisPoints: k === "fill_reserves" ? 10000 : 0,
                })
              : k === "toggle_conservation"
                ? action("conservation", {
                    enabled: !(
                      plan.filter((a) => a.type === "conservation").at(-1)
                        ?.params.enabled ?? s.extensions.conservation
                    ),
                  })
                : k.startsWith("tax_")
                  ? action("set_tax_rate", {
                      taxRateBasisPoints: k === "tax_5_percent" ? 500 : 1500,
                    })
                  : action("build", { buildingType: k }),
        );
        try {
          await compare();
        } catch (err) {
          plan.pop();
          await compare();
          throw err;
        }
        break;
      }
      case "clear":
        plan = [];
        await compare();
        break;
      case "apply":
        await enact(plan);
        break;
    }
  } catch (err) {
    toast(err.message);
  }
});
document.addEventListener("keydown", (e) => {
  if (
    !s ||
    busy ||
    modal.open ||
    e.repeat ||
    e.altKey ||
    e.ctrlKey ||
    e.metaKey
  )
    return;
  if (e.code === "Space" && e.target.tagName !== "BUTTON") {
    e.preventDefault();
    $("#play").click();
  }
  if (e.key === "ArrowRight") {
    e.preventDefault();
    advance(e.shiftKey ? 7 : 1);
  }
});
async function start() {
  const { worlds } = await api(base);
  const last =
    worlds.find((w) => w.worldId === localStorage.city) || worlds.at(-1);
  if (last) await load(await api(base + "/" + last.worldId));
  else await pages.create();
}
start().catch((e) => toast(e.message));
