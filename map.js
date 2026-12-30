/* Orthographic illustration. City blocks are representative, not individual residents. */
const mapView = (() => {
  const canvas = document.querySelector("#city"),
    ctx = canvas.getContext("2d");
  let state,
    scale = 1,
    dx = 0,
    dy = 0,
    drag,
    seed,
    queued = false;
  const rand = () =>
    (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296;
  const pick = (a) => a[Math.floor(rand() * a.length)];
  const X = (x, y) => x - y,
    Y = (x, y, z) => 0.52 * (x + y) - z;
  function poly(color, ...pts) {
    ctx.fillStyle = color;
    ctx.beginPath();
    for (const [x, y, z = 0] of pts) ctx.lineTo(X(x, y), Y(x, y, z));
    ctx.closePath();
    ctx.fill();
  }
  function tile(c, x, y, w, d, z = 0) {
    poly(c, [x, y, z], [x + w, y, z], [x + w, y + d, z], [x, y + d, z]);
  }
  function box(x, y, w, d, z, h, top, left, right) {
    let a = x + w,
      b = y + d,
      t = z + h;
    poly(left, [x, b, z], [a, b, z], [a, b, t], [x, b, t]);
    poly(right, [a, y, z], [a, b, z], [a, b, t], [a, y, t]);
    tile(top, x, y, w, d, t);
  }
  function ball(c, x, y, z, w, h) {
    ctx.fillStyle = c;
    ctx.beginPath();
    ctx.ellipse(X(x, y), Y(x, y, z), w, h, 0, 0, 7);
    ctx.fill();
  }
  function tree(x, y) {
    const h = 8 + rand() * 10;
    ball("#42876a66", x + 5, y, 0, h * 0.82, 4);
    box(x - 1, y - 1, 2, 2, 0, 9, "#846443", "#937851", "#805539");
    const colors = pick([
      ["#19785b", "#3da868", "#72c762"],
      ["#278567", "#65b955", "#9ad44f"],
      ["#187563", "#2da475", "#60c882"],
      ["#71a13b", "#acd345", "#d2e96d"],
    ]);
    ball(colors[0], x, y, h, h * 0.62, h * 0.83);
    ball(colors[1], x - 1, y, h + 2, h * 0.55, h * 0.74);
    ball(colors[2], x - 3, y, h * 1.32, h * 0.4, h * 0.46);
  }
  function house(x, y, h, w, d) {
    const glass = h > 58 && rand() > 0.42;
    const [l, r, top] = glass
      ? ["#86cbd9", "#538bac", "#dcf5f5"]
      : pick([
          ["#fff9e8", "#b0bccd", "#faf7ed"],
          ["#f9cdab", "#d18c76", "#fff1d8"],
          ["#fdfbf7", "#a9b6ce", "#fff"],
          ["#f9dfb0", "#d7a37a", "#fff1db"],
          ["#d9edf0", "#8ca8bf", "#efffff"],
        ]);
    const a = x + w,
      b = y + d;
    box(x, y, w, d, 0, h, top, l, r);
    const dark = state?.extensions.coverage.electricity === 0;
    for (let z = 5; z < h - 5; z += 10) {
      const win = dark ? "#425269" : glass ? "#449ab9" : "#59809e";
      for (let i = 4; i < w - 5; i += 9)
        box(x + i, b, glass ? 8 : 5, 0.6, z, 5, "#b5e4ed", win, "#405e79");
      for (let i = 3; i < d - 5; i += 9)
        box(
          a,
          y + i,
          0.6,
          glass ? 8 : 5,
          z,
          5,
          "#a0d2da",
          win,
          dark ? "#344058" : "#3f607d",
        );
    }
    box(x - 1, y - 1, w + 2, d + 2, h, 2, top, "#f5f5ec", "#bcc9d7");
    if (h < 30 && rand() < 0.75) {
      const roof = pick([
        ["#ff9061", "#c55646"],
        ["#638bb1", "#465d82"],
        ["#ef7654", "#b64536"],
      ]);
      poly(
        roof[0],
        [x - 2, y - 2, h + 2],
        [a + 2, y - 2, h + 2],
        [a + 2, (y + b) / 2, h + 14],
        [x - 2, (y + b) / 2, h + 14],
      );
      poly(
        roof[1],
        [x - 2, b + 2, h + 2],
        [a + 2, b + 2, h + 2],
        [a + 2, (y + b) / 2, h + 14],
        [x - 2, (y + b) / 2, h + 14],
      );
      poly(
        l,
        [a + 2, y - 2, h + 2],
        [a + 2, b + 2, h + 2],
        [a + 2, (y + b) / 2, h + 14],
      );
    } else {
      tile("#c5d5dc", x + 3, y + 3, w - 6, d - 6, h + 2);
      box(x + 6, y + 6, 12, 9, h + 2, 6, "#f4f7f7", "#adbdc6", "#8395a9");
      for (let j = 0; j < 3; j++)
        tile("#5682a1", x + 6 + j * 7, b - 14, 6, 8, h + 2);
      if (h > 100)
        box(x + 10, y + 10, 1, 1, h + 8, 19, "white", "#677998", "#4e6685");
    }
  }
  function street(x, y, bridge) {
    tile("#747f90", x - 21, y - 21, 21, 140);
    if (!bridge) tile("#747f90", x, y - 21, 119, 21);
    for (let j = 4; j < 117; j += 15) {
      tile("#fffae2", x - 11, y + j, 1, 8);
      if (!bridge) tile("#fffae2", x + j, y - 11, 8, 1);
    }
    if (!bridge)
      for (let i = 0; i < 5; i++) {
        tile("#e3ebeb", x - 20 + i * 4, y + 2, 2, 6);
        tile("#e3ebeb", x + 2, y - 20 + i * 4, 6, 2);
      }
    if (rand() > 0.18) {
      let u = x - 19 + pick([0, 10]),
        v = y + 12 + ((rand() * 90 + (state?.tick || 0) * 13) % 90);
      let c = pick(["#ffbf3e", "#fefefe", "#fd6b51", "#3e64bd", "#e2f9fa"]);
      box(u, v, 6, 12, 0, 4, c, c, "#445369");
      box(u + 0.5, v + 2, 5, 7, 4, 2, c, "#3c5676", "#344867");
    }
  }
  function campus(x, y, site, projects) {
    tile("#e8e4d6", x, y, 119, 119);
    tile("#aec7b6", x + 6, y + 6, 107, 107);
    const types = Object.keys(site).sort();
    const slots = [
      [13, 13],
      [65, 13],
      [13, 65],
      [65, 65],
    ];
    for (let n = 0; n < 4; n++) {
      const a = x + slots[n][0],
        b = y + slots[n][1];
      if ((projects && n === 3) || !types.length) {
        tile("#dac69d", a, b, 40, 40);
        box(a + 8, b + 8, 6, 6, 0, 60, "#ffd967", "#efac26", "#cd7620");
        box(a - 7, b + 6, 53, 5, 60, 5, "#ffd967", "#efac26", "#cd7620");
        box(a + 40, b + 7, 1, 1, 42, 18, "#37445d", "#37445d", "#37445d");
        box(a + 36, b + 5, 9, 6, 37, 5, "#e99d35", "#d47425", "#bf5826");
        continue;
      }
      const k = types[n % types.length],
        boost = site[k].upgraded ? 14 : 0;
      if (k === "water_works" || k === "reservoir") {
        const h = (k === "water_works" ? 22 : 6) + boost;
        box(a, b, 42, 42, 0, h, "#f6f7ff", "#a0b9ca", "#70879f");
        tile("#34a6cd", a + 3, b + 3, 36, 36, h);
        for (let m = 0; m < 3; m++)
          tile("#70dcee", a + 8, b + 7 + m * 10, 20, 2, h);
      } else if (k === "power_plant") {
        for (let m = 0; m < 4; m++) {
          box(
            a,
            b + m * 11,
            43,
            9,
            0,
            6 + boost,
            "#3b6598",
            "#22385a",
            "#29486a",
          );
          for (let p = 1; p < 6; p++)
            tile("#9ed5f7", a + p * 7, b + m * 11, 1, 9, 6 + boost);
        }
      } else {
        house(a, b, (k === "housing" ? 54 : 27) + boost, 39, 36);
        if (k === "factory")
          for (let t = 0; t < 5; t++)
            box(
              a + 20,
              b + 8,
              8,
              8,
              29 + boost + t * 7,
              7,
              "#854941",
              t % 2 ? "#fff" : "#ff7754",
              t % 2 ? "#bbb" : "#bb5533",
            );
      }
    }
    for (let i = 10; i < 110; i += 20) tree(x + i, y + 110);
  }
  function block(i, j) {
    let x = i * 140 - 60,
      y = j * 140 - 60;
    seed = (state?.seed ?? 2002) + i * 72383 + j * 178459;
    rand();
    rand();
    if (j === 2) {
      if (i % 3 === 0) {
        tile("#475c7599", x - 16, y - 16, 30, 148);
        tile("#eef0dc", x - 24, y - 21, 28, 141);
        street(x, y, true);
      } else {
        for (let k = 0; k < 26; k++)
          tile(
            "#d4ffff88",
            x + rand() * 140,
            y - 12 + rand() * 114,
            4 + rand() * 16,
            1.5,
          );
        if (rand() > 0.62) {
          box(x + 30, y + 32, 29, 10, 0, 5, "#fff", "#fafafa", "#e67551");
          box(x + 38, y + 33, 12, 8, 5, 5, "#fff", "#5093ae", "#436582");
        }
      }
      return;
    }
    street(x, y, false);
    const code = `${i + 8},${j + 8}`;
    const site = state?.extensions.sites?.[code],
      project = pending.has(code);
    if (site || project) {
      campus(x, y, site || {}, project);
      return;
    }
    const density = Math.hypot(i, j);
    const park = (i === -1 && j === 0) || (density > 1.1 && rand() < 0.18);
    tile("#e2dfd0", x, y, 119, 119);
    tile(park ? "#9ed775" : "#acda85", x + 4, y + 4, 111, 111);
    if (j === 1) tile("#f8edd5", x, y + 113, 120, 6);
    if (park) {
      tile("#f3e4ba", x + 50, y, 9, 119);
      tile("#f3e4ba", x, y + 54, 119, 8);
      ball("#e7ebda", x + 55, y + 58, 0, 31, 16);
      ball("#52c9da", x + 55, y + 58, 1, 25, 12);
      ball("#c9ffff", x + 55, y + 58, 6, 4, 9);
      for (let a of [14, 36, 78, 99])
        for (let b of [16, 37, 81, 99]) tree(x + a, y + b);
      return;
    }
    const works = (i === 1 && j === 0) || (i === -2 && j === 1);
    const level = Math.min(1, (state?.population ?? 1000) / 1000 + 0.24);
    for (let [u, v] of [
      [10, 10],
      [65, 10],
      [10, 65],
      [65, 65],
    ]) {
      const a = x + u,
        b = y + v;
      const tall = density < 1.6 && !works;
      const h = works
        ? 22
        : tall
          ? 34 + Math.floor(rand() * level * 10) * 10
          : 14 + Math.floor(rand() * 3) * 10;
      const w = tall ? 39 : 33;
      tile("#d3d7cd", a - 3, b - 3, 46, 45);
      poly(
        "#36556c3d",
        [a, b + 36],
        [a + w, b],
        [a + w + h * 0.34, b],
        [a + w + h * 0.34, b + 36],
      );
      house(a, b, h, w, 36);
      if (works && v === 10) {
        for (let t = 0; t < 5; t++)
          box(
            a + 18,
            b + 9,
            7,
            7,
            24 + t * 7,
            7,
            "#814c46",
            t % 2 ? "#fff" : "#f37954",
            t % 2 ? "#dedede" : "#c5573c",
          );
      }
      tree(a + w + 5, b + 33);
    }
    for (let a = 8; a < 116; a += 24) if (rand() > 0.2) tree(x + a, y + 110);
  }
  const pending = new Map(),
    pins = document.querySelector("#pins"),
    hover = document.querySelector("#hoverBlock");
  const zoneColors = ["#4d52cc", "#c65322", "#0d9065", "#127ab8"];
  let zoning = false,
    pressed;
  function screen(x, y) {
    return [
      canvas.clientWidth / 2 + dx + (x - y) * 140 * scale,
      canvas.clientHeight * 0.48 + dy + (x + y - 16) * 72.8 * scale,
    ];
  }
  function locate(e) {
    const r = canvas.getBoundingClientRect(),
      a = (e.clientX - r.left - r.width / 2 - dx) / (140 * scale),
      b = (e.clientY - r.top - r.height * 0.48 - dy) / (72.8 * scale);
    const x = Math.round((a + b) / 2) + 8,
      y = Math.round((b - a) / 2) + 8;
    if (x < 0 || x >= 16 || y < 0 || y >= 16 || y === 10) return null;
    return { x, y };
  }
  function over(e) {
    const p = locate(e);
    if (!p || !state) {
      hover.hidden = true;
      return;
    }
    const area = areaOf(p),
      [a, b] = screen(p.x, p.y);
    hover.hidden = false;
    Object.assign(hover.style, {
      left: a + "px",
      top: b + "px",
      width: 240 * scale + "px",
      height: 125 * scale + "px",
      color: zoneColors[area],
    });
    hover.firstElementChild.textContent =
      state.extensions.districts[area].name + " · " + blockName(p);
  }
  const centres = [
    { x: 7, y: 6 },
    { x: 9, y: 7 },
    { x: 7, y: 9 },
    { x: 9, y: 9 },
  ];
  function commuteLayer() {
    const x = state.extensions;
    ctx.save();
    ctx.setTransform(
      canvas.width / canvas.clientWidth,
      0,
      0,
      canvas.height / canvas.clientHeight,
      0,
      0,
    );
    const point = (i) => screen(centres[i].x, centres[i].y);
    for (const { origin, destination, workers } of x.routes) {
      const served = hasLine(x, origin, destination);
      const [ax, ay] = point(origin),
        [bx, by] = point(destination);
      const distance = Math.hypot(bx - ax, by - ay);
      const w = 3 + (6 * workers) / Math.max(1, x.commuters);
      ctx.save();
      ctx.translate(ax, ay - 12);
      ctx.rotate(Math.atan2(by - ay, bx - ax));
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.lineTo(distance, 0);
      ctx.lineWidth = w + 4;
      ctx.strokeStyle = "#fff";
      ctx.stroke();
      ctx.lineWidth = w;
      ctx.strokeStyle = served ? "#00785d" : "#273956";
      if (!served) ctx.setLineDash([8, 5]);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.translate(distance * 0.67, 0);
      ctx.beginPath();
      ctx.moveTo(12, 0);
      ctx.lineTo(-7, -11);
      ctx.lineTo(-7, 11);
      ctx.closePath();
      ctx.fillStyle = ctx.strokeStyle;
      ctx.strokeStyle = "white";
      ctx.lineWidth = 3;
      ctx.stroke();
      ctx.fill();
      ctx.restore();
    }
    ctx.restore();
  }
  const layer = document.querySelector("#layer");
  const legend = document.querySelector("#legend");
  layer.onchange = repaint;
  function districtView(d, i) {
    const x = state.extensions;
    let count, total, label;
    if (layer.value === "routes")
      return { color: zoneColors[i], label: fmt(d.residents) };
    if (layer.value === "vacancies") {
      count = d.jobs - d.local - d.inbound;
      total = d.jobs;
      label = fmt(count) + " open";
    } else if (layer.value === "seekers") {
      count = d.workforce - d.local - d.outbound;
      total = d.workforce;
      label = fmt(count) + " seeking";
    } else if (layer.value === "housing") {
      count = Math.max(0, d.residents - d.homes);
      total = d.residents;
      label = count
        ? fmt(count) + " unhoused"
        : fmt(d.homes - d.residents) + " spare";
    } else {
      total = d.outbound;
      const seats = x.routes
        .filter(
          (r) => r.origin === i && hasLine(x, i, r.destination) && x.upkeepPaid,
        )
        .reduce((n, r) => n + Math.min(r.workers, x.transit.seats), 0);
      count = total - seats;
      label = fmt(count) + " unserved";
    }
    const share = total ? count / total : 0;
    const color = !count ? "#117b65" : share < 0.2 ? "#a05b0e" : "#b73740";
    return { label, color };
  }
  function markers() {
    pins.replaceChildren();
    if (!state) return;
    function pin(p, label, color, offset) {
      const [a, b] = screen(p.x, p.y);
      if (
        a < 0 ||
        a > canvas.clientWidth ||
        b < -10 ||
        b > canvas.clientHeight + 90
      )
        return;
      const btn = document.createElement("button");
      btn.className = "pin";
      btn.textContent = label;
      Object.assign(btn.style, {
        left: a + "px",
        top: b - offset + "px",
        background: color,
      });
      btn.dataset.block = p.x + "," + p.y;
      pins.append(btn);
    }
    if (zoning) {
      const display = state.extensions.districts.map(districtView);
      legend.textContent =
        layer.value === "routes"
          ? "Green lines have bus routes."
          : "Green 0% · Amber under 20% · Red 20%+";
      for (let i = 0; i < 16; i++)
        for (let k = 0; k < 16; k++) {
          if (k === 10) continue;
          const area = areaOf({ x: i, y: k });
          tile(
            display[area].color + "66",
            (i - 8) * 140 - 67,
            (k - 8) * 140 - 67,
            134,
            134,
          );
        }
      if (layer.value === "routes" || layer.value === "transit") commuteLayer();
      state.extensions.districts.forEach((d, i) =>
        pin(centres[i], d.name + " · " + display[i].label, display[i].color, 0),
      );
    }
    const sites = state.extensions.sites;
    for (const code of new Set([...Object.keys(sites), ...pending.keys()])) {
      const [x, y] = code.split(",").map(Number),
        site = sites[code] || {},
        active = pending.get(code);
      const names = {
        power_plant: "Solar",
        water_works: "Pumps",
        factory: "Factory",
        housing: "Homes",
        reservoir: "Storage",
      };
      const labels = Object.entries(site).map(
        ([k, v]) => names[k] + " ×" + v.count + (v.upgraded ? " ↑" : ""),
      );
      if (active) {
        for (const [label, quantity] of active)
          labels.push(label + " ×" + quantity);
      }
      const built = Object.values(site).reduce((sum, v) => sum + v.count, 0);
      const queued = active
        ? [...active.values()].reduce((sum, n) => sum + n, 0)
        : 0;
      pin(
        { x, y },
        labels.length > 2
          ? blockName({ x, y }) +
              " · " +
              built +
              " built" +
              (queued ? " · " + queued + " pending" : "")
          : labels.join(" · "),
        active ? "#a64812" : "#203754",
        46 * scale,
      );
    }
  }
  document.querySelector("#zones").onclick = (e) => {
    zoning = !zoning;
    document.querySelector("#layerPanel").hidden = !zoning;
    e.currentTarget.classList.toggle("selected", zoning);
    e.currentTarget.setAttribute("aria-pressed", String(zoning));
    repaint();
  };
  function draw() {
    queued = false;
    const w = canvas.clientWidth,
      h = canvas.clientHeight,
      px = Math.min(devicePixelRatio, 2);
    canvas.width = w * px;
    canvas.height = h * px;
    ctx.setTransform(
      px * scale,
      0,
      0,
      px * scale,
      px * (w / 2 + dx),
      px * (h * 0.48 + dy),
    );
    ctx.fillStyle = "#60cddd";
    ctx.fillRect(-4000, -3000, 8000, 6000);
    for (let n = -34; n <= 34; n++)
      for (let i = -28; i <= 28; i++) {
        let j = n - i;
        if (
          Math.abs((i - j) * 140 * scale + dx) > w / 2 + 300 * scale ||
          Math.abs(n * 73 * scale + dy) > h / 2 + 300 * scale
        )
          continue;
        block(i, j);
      }
    markers();
  }
  function repaint() {
    if (!queued) {
      queued = true;
      requestAnimationFrame(draw);
    }
  }
  function zoom(f) {
    const old = scale;
    scale = Math.min(2, Math.max(0.7, scale * f));
    dx *= scale / old;
    dy *= scale / old;
    hover.hidden = true;
    repaint();
  }
  canvas.onpointerdown = (e) => {
    if (e.button !== 0) return;
    pressed = [e.clientX, e.clientY];
    hover.hidden = true;
    canvas.setPointerCapture(e.pointerId);
    drag = [e.clientX - dx, e.clientY - dy];
  };
  canvas.onpointermove = (e) => {
    if (!drag) {
      over(e);
      return;
    }
    if (
      pressed &&
      Math.hypot(e.clientX - pressed[0], e.clientY - pressed[1]) <= 5
    )
      return;
    pressed = null;
    dx = Math.max(-2150 * scale, Math.min(2150 * scale, e.clientX - drag[0]));
    dy = Math.max(-1250 * scale, Math.min(1250 * scale, e.clientY - drag[1]));
    repaint();
  };
  canvas.onpointerleave = () => (hover.hidden = true);
  canvas.onpointercancel = () => {
    drag = pressed = null;
  };
  canvas.onpointerup = (e) => {
    const wasClick = !!pressed;
    const p = pressed && locate(e);
    drag = pressed = null;
    if (p && state && !busy) openBlock(p);
    else if (wasClick && !p && state)
      toast("Choose a land block within the city limits.");
  };
  canvas.onwheel = (e) => zoom(e.deltaY < 0 ? 1.1 : 0.9);
  document.querySelector("#minus").onclick = () => zoom(0.8);
  document.querySelector("#plus").onclick = () => zoom(1.25);
  document.querySelector("#reset").onclick = () => {
    scale = 1;
    dx = dy = 0;
    repaint();
  };
  window.addEventListener("resize", repaint);
  repaint();
  const view = (s) => {
    if (state?.worldId !== s.worldId) document.querySelector("#reset").click();
    state = s;
    pending.clear();
    for (const p of s.extensions.projects) {
      const code = p.location.x + "," + p.location.y;
      if (!pending.has(code)) pending.set(code, new Map());
      const groups = pending.get(code);
      const label =
        (p.upgrade ? "Upgrade " : "Building ") +
        p.buildingType.replaceAll("_", " ");
      groups.set(label, (groups.get(label) || 0) + (p.quantity ?? 1));
    }
    repaint();
  };
  view.focus = ({ x, y }) => {
    scale = 1.15;
    dx = -(x - y) * 140 * scale;
    dy = -(x + y - 16) * 72.8 * scale;
    hover.hidden = true;
    repaint();
  };
  return view;
})();
