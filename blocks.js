const areaOf = (p) => Number(p.x >= 8) + 2 * Number(p.y >= 8);
const codeOf = (p) => p.x + "," + p.y;
const blockName = (p) => String.fromCharCode(65 + p.x) + (p.y + 1);
const parseBlock = (code) => {
  const [x, y] = code.split(",").map(Number);
  return { x, y };
};
const areaColors = ["#595ad6", "#cd5725", "#118261", "#177ab2"];

function openBlock(pos) {
  const area = areaOf(pos),
    d = s.extensions.districts[area],
    code = codeOf(pos);
  const site = s.extensions.sites[code] || {};
  const projects = s.extensions.projects.filter(
    (p) => codeOf(p.location) === code,
  );
  const eligible = (kind) => {
    const unit = site[kind];
    return unit
      ? unit.count -
          unit.upgraded -
          projects
            .filter((p) => p.upgrade && p.buildingType === kind)
            .reduce((a, p) => a + p.quantity, 0)
      : 0;
  };
  const specs = cat.buildings;
  const preferred = specs.filter((b) => b.district === area);
  const pending = projects
    .map(
      (p) =>
        `<p>${p.upgrade ? "Upgrade" : "Build"} · ${p.quantity || 1} × ${title(p.buildingType)} · ready day ${p.completeTick}</p>`,
    )
    .join("");
  const inventory = Object.entries(site)
    .map(([k, u]) => {
      const b = specs.find((b) => b.buildingType === k);
      const output = b.district === area ? b.preferredOutput : b.output;
      return `<div class="row"><div><b>${title(k)} × ${u.count}</b><small>${fmt(output * u.count + Math.floor(output / 2) * u.upgraded)} ${b.unit} · ${u.upgraded} upgraded</small></div>
 <button class="soft" data-upgrade="${k}" ${eligible(k) ? "" : "disabled"}>Upgrade</button></div>`;
    })
    .join("");
  mapView.focus(pos);
  show(
    d.name + " · " + blockName(pos),
    `<div class="grid parcel"><section class="stack">
 <div class="box district" style="--area:${areaColors[area]}"><h3>${d.name} district</h3>
 <p>${fmt(d.residents)} residents · ${fmt(d.homes)} homes</p>
 <p>${fmt(d.jobs)} jobs · ${fmt(d.jobs - d.local - d.inbound)} vacant</p>
 <p>${fmt(d.workforce - d.local - d.outbound)} seeking work · ${fmt(d.outbound)} commute out</p>
 <p class="good">+20% capacity for ${preferred.map((b) => title(b.buildingType)).join(" and ")}</p></div>
 <div class="box stack"><h3>Block ${blockName(pos)}</h3>${inventory || "<p>No city projects completed here yet.</p>"}${pending}</div>
 <button class="soft" id="chooseSite">Choose another block</button>
 </section><section class="stack box"><h2 id="projectTitle">New construction</h2>
 <label>Facility<select id="facility">${options(specs.map((b) => b.buildingType))}</select></label>
 <label>Quantity<input id="quantity" type="number" value="1" min="1" max="100" required></label>
 <div id="estimate"></div><button id="place" class="primary">Build</button><button class="soft" id="testProject">Preview in forecast</button>
 </section></div>`,
    true,
  );
  let upgrading = false;
  const select = $("#facility"),
    qty = $("#quantity"),
    place = $("#place");
  select.value = preferred[0].buildingType;
  function update() {
    const b = specs.find((item) => item.buildingType === select.value);
    const max = upgrading ? Math.min(100, eligible(select.value)) : 100;
    qty.max = max;
    const n = qty.valueAsNumber,
      valid = qty.checkValidity();
    const cost = (upgrading ? b.upgradeCents : b.costCents) * n;
    const up = (upgrading ? b.upgradeUpkeep : b.upkeepCentsPerTick) * n;
    const output = b.district === area ? b.preferredOutput : b.output;
    const factor = upgrading ? 2 : 1;
    const days = upgrading ? b.upgradeTicks : b.buildTicks;
    $("#projectTitle").textContent = upgrading
      ? "Upgrade · " + max + " available"
      : "New construction";
    $("#estimate").innerHTML = valid
      ? `<div class="info"><b>+${fmt(n * Math.floor(output / factor))} ${b.unit}</b>${b.jobs ? " · +" + fmt(n * Math.floor(b.jobs / factor)) + " jobs" : ""}
 <p>${money(up)} upkeep per day</p><p>Operating from day ${s.tick + days + 1}</p>
 <p class="${cost > s.treasuryCents ? "bad" : "good"}">${cost > s.treasuryCents ? money(cost - s.treasuryCents) + " short" : money(s.treasuryCents - cost) + " left"}</p></div>`
      : "Enter a whole number from 1 to " + max;
    place.disabled = $("#testProject").disabled =
      !valid || cost > s.treasuryCents;
    place.textContent =
      (upgrading ? "Upgrade" : "Build") + (valid ? " · " + money(cost) : "");
  }
  function order() {
    const n = qty.valueAsNumber,
      p = { buildingType: select.value, location: pos };
    if (upgrading || n !== 1) p.quantity = n;
    return action(upgrading ? "upgrade" : n === 1 ? "build" : "build_batch", p);
  }
  select.onchange = () => {
    upgrading = false;
    qty.value = 1;
    update();
  };
  qty.oninput = update;
  for (const btn of document.querySelectorAll("[data-upgrade]"))
    btn.onclick = () => {
      upgrading = true;
      select.value = btn.dataset.upgrade;
      qty.value = 1;
      update();
    };
  $("#chooseSite").onclick = () => {
    modal.close();
    toast("Select any land block to inspect or build.");
  };
  $("#testProject").onclick = () =>
    pages.forecast([order()]).catch((e) => toast(e.message));
  place.onclick = async () => {
    place.disabled = true;
    try {
      await enact([order()]);
      toast("Order accepted · " + d.name + " " + blockName(pos));
    } catch (err) {
      toast(err.message);
      place.disabled = false;
    }
  };
  update();
}

function hasLine(x, a, b) {
  return x.lines.some(([i, j]) => i === Math.min(a, b) && j === Math.max(a, b));
}
function transit() {
  const x = s.extensions,
    t = x.transit;
  const routes = [];
  for (let i = 0; i < 4; i++)
    for (let j = i + 1; j < 4; j++) {
      const flow = x.routes.find(
        (r) =>
          [r.origin, r.destination].includes(i) &&
          [r.origin, r.destination].includes(j),
      );
      routes.push({
        a: flow?.origin ?? i,
        b: flow?.destination ?? j,
        workers: flow?.workers ?? 0,
      });
    }
  routes.sort((a, b) => b.workers - a.workers);
  show(
    "Commuter routes",
    `<p>${fmt(x.commuters)} residents work outside their district. Dashed arrows show journeys, green lines show bus connections. Hiring and migration can change daily ridership.</p>
 <div class="info">A permanent line costs ${money(t.costCents)} and ${money(t.upkeepCents)} per day. From tomorrow, up to ${fmt(t.seats)} workers pay ${money(t.fareCents)} instead of ${money(t.privateCents)}. Unpaid upkeep suspends buses.</div>
 ${routes
   .map(
     ({
       a,
       b,
       workers,
     }) => `<div class="row box"><div><b>${x.districts[a].name} ${workers ? "→" : "↔"} ${x.districts[b].name}</b><p>${fmt(workers)} commuters · ${money(Math.min(workers, t.seats) * (t.privateCents - t.fareCents))} potential daily savings</p></div>
 ${hasLine(x, a, b) ? '<span class="tag">Line built</span>' : `<button class="soft" data-line="${a},${b}" ${s.treasuryCents < t.costCents ? "disabled" : ""}>Preview line</button>`}</div>`,
   )
   .join("")}
 <button class="soft" data-open="people">Residents</button>`,
    true,
  );
}
function people() {
  const x = s.extensions,
    h = x.households;
  const table = `<table><tr><th>District</th><th>Residents</th><th>Homes</th><th>Jobs</th><th>Local hires</th><th>In / out</th></tr>
 ${x.districts.map((d, i) => `<tr><td><button style="color:${areaColors[i]}" class="link" data-block="${codeOf(cat.buildings.find((b) => b.district === i).location)}">${d.name} ›</button></td><td>${fmt(d.residents)}</td><td>${fmt(d.homes)}</td><td>${fmt(d.jobs)}</td><td>${fmt(d.local)}</td><td>${fmt(d.inbound)} / ${fmt(d.outbound)}</td></tr>`).join("")}</table>`;
  const ledger = h
    ? `<div class="grid">
 <div class="box stack"><h3>Day ${h.day} · payroll</h3>
 ${[
   ["Industrial workers", h.industrial],
   ["Service workers", h.services],
   ["Jobseekers", h.jobseekers],
   ["Outside labour force", h.dependants],
   ["Cross-district journeys", h.crossDistrict],
   ["Bus passengers", h.riders || 0],
 ]
   .map(([k, v]) => `<div class="row">${k}<b>${fmt(v)}</b></div>`)
   .join("")}
 <small>Factories opened with ${pct(x.daily.staffingBasisPoints)} of required staff. Evening migration updates district counts after payroll.</small></div>
 <div class="box stack"><h3>Household budget</h3>
 ${[
   ["Gross pay", h.grossCents],
   ["Payroll tax", -x.daily.taxCents],
   ["Benefits", x.daily.subsidyCents],
   ["Rent, travel & essentials", -h.essentialsCents],
   [
     h.uncoveredCents ? "Uncovered costs" : "Available to spend",
     h.disposableCents - h.uncoveredCents,
   ],
 ]
   .map(([k, v]) => `<div class="row">${k}<b>${money(v)}</b></div>`)
   .join("")}
 <small>Available income funds ${pct(h.discretionaryBasisPoints)} of tomorrow’s optional demand for goods.</small></div></div>`
    : "<p>Advance a day to see wages and spending.</p>";
  show(
    "Residents",
    `${table}${ledger}<div class="row"><button class="soft" data-open="transit">Bus routes</button><button class="soft" data-open="why">Happiness & migration</button><button class="primary" data-open="policy">Adjust policies</button></div>`,
    true,
  );
}
function guide() {
  const x = s.extensions;
  show(
    "City goals",
    `<p>Advance with +1d or +7d. Play pauses when a new shortage begins. Open Day report to trace what happened.</p>
 <div class="box stack"><h3>Your first week</h3><p>Advance a day and open Day report. Compare available output with demand. Click Total jobs to see vacancies. Try a factory in Forecast before spending and check when hiring begins.</p></div>
 <div class="box stack"><h3>Keep services running</h3><p>Supply all three networks and pay maintenance for 30 consecutive days.</p>
 <div class="track"><div style="--c:#13a584;width:${Math.min(100, ((x.streak || 0) * 100) / 30)}%"></div></div>
 <b>${x.streak || 0} days · best ${x.bestStreak || 0}</b>${x.resilienceDay ? '<p class="good">Achieved on day ' + x.resilienceDay + "</p>" : ""}</div>
 <div class="box stack"><h3>Give every resident a home</h3><p>${fmt(Math.max(0, s.population - s.housingCapacity))} people need housing. Open Districts and choose a block in Greenfield for more homes per project.</p></div>
 <p>Try the dry season under Events. Compare short and long forecasts before committing. Branch the city from its name menu to try both approaches.</p>
 <button class="primary" data-open="build">Explore construction</button>`,
  );
}
