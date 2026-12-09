/*
 * Gráficas de línea de TraCoach. Render propio sobre <canvas> (sin dependencias
 * externas) para que la app sea 100% self-hosted y funcione sin CDN.
 *
 * API:
 *   TraCoachCharts.renderBody(canvasId, dataId, metric)  // una medida: 'weight' (por defecto), 'body_fat' o 'muscle'
 *   TraCoachCharts.renderMulti(canvasId, dataId, only)   // varias series (fuerza/perímetros) o solo la `only`
 * Se vuelve a dibujar al cambiar de tamaño, también cuando una pestaña oculta
 * se enseña (antes se dibujaba a 0 px y salía estirada).
 * Los datos se leen de un <script type="application/json" id="dataId">.
 *
 * Incluye relleno degradado bajo la serie principal, el último punto
 * destacado y un tooltip al pasar el ratón (vertical guide + caja de valores).
 */
(function () {
  // La primera serie lleva el color del centro y las demás, los de esta lista que se
  // distinguen de él y del anterior, también con daltonismo (protan y deutan).
  const SERIES = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300', '#6250d6', '#e34948'];
  const VISION = [
    [1, 0, 0, 0, 1, 0, 0, 0, 1],
    [0.152286, 1.052583, -0.204868, 0.114503, 0.786281, 0.099216, -0.003882, -0.048116, 1.051998],
    [0.367322, 0.860646, -0.227968, 0.280085, 0.672501, 0.047413, -0.01182, 0.04294, 0.968881],
  ];

  function oklab(hex, m) {
    const c = [1, 3, 5].map(i => {
      const v = parseInt(hex.slice(i, i + 2), 16) / 255;
      return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    const [r, g, b] = [0, 3, 6].map(i => Math.min(1, Math.max(0, m[i] * c[0] + m[i + 1] * c[1] + m[i + 2] * c[2])));
    const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
    const k = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
    const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
    return [
      0.2104542553 * l + 0.793617785 * k - 0.0040720468 * s,
      1.9779984951 * l - 2.428592205 * k + 0.4505937099 * s,
      0.0259040371 * l + 0.7827717662 * k - 0.808675766 * s,
    ];
  }

  function distinct(a, b) {
    return VISION.every((m, i) => {
      const x = oklab(a, m), y = oklab(b, m);
      return 100 * Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]) >= (i ? 9 : 16);
    });
  }

  function seriesColors(brand) {
    const colors = [brand];
    let left = SERIES.filter(c => distinct(brand, c));
    while (left.length) {
      const next = left.find(c => distinct(c, colors[colors.length - 1]));
      if (!next) break;
      colors.push(next);
      left = left.filter(c => c !== next);
    }
    return colors;
  }

  function brandColor() {
    const value = getComputedStyle(document.documentElement).getPropertyValue('--brand-600').trim();
    return '#' + (value || '10 127 89').split(/\s+/).map(n => Number(n).toString(16).padStart(2, '0')).join('');
  }

  const PALETTE = seriesColors(brandColor());
  const GRID = 'rgba(17,24,39,0.07)';
  const AXIS = 'rgba(17,24,39,0.18)';
  const TICK = '#6b7280';
  const LEGEND = '#374151';
  const FONT = '12px Inter, system-ui, sans-serif';

  function readData(id) {
    const el = document.getElementById(id);
    if (!el) return null;
    try { return JSON.parse(el.textContent); } catch (e) { return null; }
  }

  function hide(canvas) {
    if (!canvas) return;
    const wrap = canvas.closest('[data-chart-wrap]');
    if (wrap) { wrap.classList.add('hidden'); }
  }

  function formatNum(v) {
    if (Math.abs(v) >= 1000) return Math.round(v).toString();
    return (Math.round(v * 10) / 10).toString();
  }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  // Calcula escalas/posiciones a partir de las series. No dibuja nada.
  function computeState(canvas, labels, series) {
    const ratio = window.devicePixelRatio || 1;
    // Forzar que el canvas rellene su contenedor (si no, usa su ancho
    // intrínseco de 300px y las etiquetas se amontonan).
    canvas.style.width = '100%';
    canvas.style.height = '100%';
    const cssW = canvas.clientWidth || canvas.parentElement.clientWidth || 600;
    const cssH = canvas.clientHeight || canvas.parentElement.clientHeight || 240;
    canvas.width = Math.round(cssW * ratio);
    canvas.height = Math.round(cssH * ratio);
    const ctx = canvas.getContext('2d');
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);

    let min = Infinity, max = -Infinity;
    series.forEach(s => s.values.forEach(v => {
      if (v === null || v === undefined) return;
      if (v < min) min = v; if (v > max) max = v;
    }));
    if (!isFinite(min)) { min = 0; max = 1; }
    if (min === max) { min -= 1; max += 1; }
    const pad = (max - min) * 0.12; min -= pad; max += pad;

    const padL = 44, padR = 12;
    // Leyenda solo con varias series, en las filas que hagan falta.
    ctx.font = FONT;
    const legend = [];
    let legendX = padL, legendY = 12;
    (series.length > 1 ? series : []).forEach(s => {
      const w = 12 + ctx.measureText(s.name).width;
      if (legendX > padL && legendX + w > cssW) { legendX = padL; legendY += 20; }
      legend.push({ name: s.name, color: s.color, x: legendX, y: legendY });
      legendX += w + 18;
    });
    const legendH = legend.length ? legendY + 10 : 0;
    const padT = 10 + legendH, padB = 26;
    const W = cssW - padL - padR;
    const H = cssH - padT - padB;
    const n = labels.length;

    const xFor = i => padL + (n <= 1 ? W / 2 : (W * i) / (n - 1));
    const yFor = v => padT + H - ((v - min) / (max - min)) * H;

    return { legend, ctx, cssW, cssH, padL, padR, padT, padB, W, H, min, max, n, xFor, yFor, labels, series };
  }

  function paintBase(state) {
    const { legend, ctx, cssW, cssH, padL, padT, W, H, n, xFor, yFor, labels, series, min, max } = state;
    ctx.clearRect(0, 0, cssW, cssH);

    // Gridlines + etiquetas Y
    ctx.font = FONT; ctx.fillStyle = TICK; ctx.strokeStyle = GRID; ctx.lineWidth = 1;
    const ticks = 4;
    for (let t = 0; t <= ticks; t++) {
      const val = min + ((max - min) * t) / ticks;
      const y = yFor(val);
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(padL + W, y); ctx.stroke();
      ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
      ctx.fillText(formatNum(val), padL - 6, y);
    }
    // Eje X base
    ctx.strokeStyle = AXIS; ctx.beginPath();
    ctx.moveTo(padL, padT + H); ctx.lineTo(padL + W, padT + H); ctx.stroke();

    // Etiquetas X (submuestreo)
    ctx.fillStyle = TICK; ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    // Las de los extremos se alinean hacia dentro para no cortarse, y entre ellas
    // solo las que caben sin pisarse.
    const lastLeft = padL + W - (n ? ctx.measureText(labels[n - 1]).width : 0);
    let free = -Infinity;
    for (let i = 0; i < n; i++) {
      const w = ctx.measureText(labels[i]).width;
      const x = n === 1 ? xFor(0) - w / 2 : Math.min(Math.max(xFor(i) - w / 2, padL), padL + W - w);
      if (i < n - 1 && (x < free || x + w + 10 > lastLeft)) continue;
      ctx.textAlign = 'left';
      ctx.fillText(labels[i], x, padT + H + 6);
      free = x + w + 14;
    }

    // Relleno degradado bajo la primera serie (la principal).
    const main = series[0];
    if (main && main.values.some(v => v !== null && v !== undefined)) {
      const grad = ctx.createLinearGradient(0, padT, 0, padT + H);
      grad.addColorStop(0, main.color + '33');
      grad.addColorStop(1, main.color + '00');
      ctx.fillStyle = grad;
      ctx.beginPath();
      let started = false, lastX = padL;
      main.values.forEach((v, i) => {
        if (v === null || v === undefined) return;
        const x = xFor(i), y = yFor(v);
        if (!started) { ctx.moveTo(x, padT + H); ctx.lineTo(x, y); started = true; } else { ctx.lineTo(x, y); }
        lastX = x;
      });
      if (started) { ctx.lineTo(lastX, padT + H); ctx.closePath(); ctx.fill(); }
    }

    // Series (líneas + puntos, con el último punto destacado)
    series.forEach(s => {
      ctx.strokeStyle = s.color; ctx.lineWidth = 2; ctx.setLineDash(s.dashed ? [5, 4] : []); ctx.beginPath();
      let started = false;
      s.values.forEach((v, i) => {
        if (v === null || v === undefined) { started = false; return; }
        const x = xFor(i), y = yFor(v);
        if (!started) { ctx.moveTo(x, y); started = true; } else { ctx.lineTo(x, y); }
      });
      ctx.stroke();
      ctx.setLineDash([]);

      let lastIdx = -1;
      s.values.forEach((v, i) => { if (v !== null && v !== undefined) lastIdx = i; });
      ctx.fillStyle = s.color;
      s.values.forEach((v, i) => {
        if (v === null || v === undefined) return;
        const r = i === lastIdx ? 4.2 : 2.6;
        ctx.beginPath(); ctx.arc(xFor(i), yFor(v), r, 0, Math.PI * 2); ctx.fill();
        if (i === lastIdx) {
          ctx.lineWidth = 2; ctx.strokeStyle = '#fff';
          ctx.beginPath(); ctx.arc(xFor(i), yFor(v), r, 0, Math.PI * 2); ctx.stroke();
        }
      });
    });

    // Leyenda
    ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
    legend.forEach(s => {
      ctx.fillStyle = s.color;
      ctx.beginPath(); ctx.arc(s.x + 4, s.y, 4, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = LEGEND;
      ctx.fillText(s.name, s.x + 12, s.y);
    });
  }

  function paintTooltip(state, idx) {
    if (idx === null || idx === undefined) return;
    const { ctx, cssW, padT, H, xFor, yFor, labels, series } = state;
    const x = xFor(idx);

    ctx.save();
    ctx.strokeStyle = AXIS; ctx.setLineDash([3, 3]); ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(x, padT); ctx.lineTo(x, padT + H); ctx.stroke();
    ctx.restore();

    const lines = [labels[idx]];
    series.forEach(s => {
      const v = s.values[idx];
      if (v === null || v === undefined) return;
      const y = yFor(v);
      ctx.beginPath(); ctx.fillStyle = '#fff'; ctx.arc(x, y, 5, 0, Math.PI * 2); ctx.fill();
      ctx.lineWidth = 2; ctx.strokeStyle = s.color;
      ctx.beginPath(); ctx.arc(x, y, 5, 0, Math.PI * 2); ctx.stroke();
      lines.push(s.name + ': ' + formatNum(v));
    });
    if (lines.length < 2) return;

    ctx.font = FONT;
    const boxW = Math.max(...lines.map(l => ctx.measureText(l).width)) + 16;
    const boxH = lines.length * 16 + 10;
    let bx = x + 10;
    if (bx + boxW > cssW - 4) bx = x - boxW - 10;
    const by = padT;
    ctx.fillStyle = 'rgba(17,24,39,0.92)';
    roundRect(ctx, bx, by, boxW, boxH, 6); ctx.fill();
    ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    lines.forEach((l, i) => {
      ctx.fillStyle = i === 0 ? '#d1d5db' : '#fff';
      ctx.fillText(l, bx + 8, by + 6 + i * 16);
    });
  }

  function nearestIndex(state, mouseX) {
    let idx = 0, best = Infinity;
    for (let i = 0; i < state.n; i++) {
      const d = Math.abs(state.xFor(i) - mouseX);
      if (d < best) { best = d; idx = i; }
    }
    return state.n ? idx : null;
  }

  function bindTooltip(canvas) {
    if (canvas._ttBound) return;
    canvas._ttBound = true;
    canvas.addEventListener('mousemove', e => {
      const state = canvas._chartState;
      if (!state || !state.n) return;
      const rect = canvas.getBoundingClientRect();
      const idx = nearestIndex(state, e.clientX - rect.left);
      paintBase(state);
      paintTooltip(state, idx);
    });
    canvas.addEventListener('mouseleave', () => {
      const state = canvas._chartState;
      if (state) paintBase(state);
    });
  }

  function render(canvas, labels, series) {
    // Oculta (en una pestaña que no se ve): se dibujará al aparecer.
    if (!canvas.clientWidth && !canvas.parentElement.clientWidth) return;
    const state = computeState(canvas, labels, series);
    canvas._chartState = state;
    paintBase(state);
    bindTooltip(canvas);
  }

  const BODY = {
    weight: { name: 'Peso (kg)', color: 0 },
    body_fat: { name: '% grasa', color: 1 },
    muscle: { name: '% músculo', color: 2 },
  };

  function renderBody(canvasId, dataId, metric) {
    const canvas = document.getElementById(canvasId);
    const data = readData(dataId);
    if (!canvas || !data || !data.count) { hide(canvas); return; }
    const key = BODY[metric] ? metric : 'weight';  // `true` (versión anterior): solo el peso
    const series = [{ name: BODY[key].name, labels: data.labels, values: data[key], color: PALETTE[BODY[key].color] || PALETTE[0] }];
    draw(canvas, () => render(canvas, data.labels, series));
  }

  function renderMulti(canvasId, dataId, only) {
    const canvas = document.getElementById(canvasId);
    const seriesData = readData(dataId);
    if (!canvas || !seriesData || !seriesData.length) { hide(canvas); return; }
    let labels = [];
    seriesData.forEach(s => { if (s.labels.length > labels.length) labels = s.labels; });
    let series = seriesData.map((s, i) => ({
      name: s.name, labels: s.labels, values: s.values, color: PALETTE[i % PALETTE.length],
      dashed: i >= PALETTE.length,  // sin colores libres, se repiten a trazos
    }));
    if (only !== undefined && series[only]) {
      // Una sola serie (p. ej. un test, cada uno con su unidad): con sus propias fechas.
      labels = seriesData[only].labels;
      series = [series[only]];
    }
    draw(canvas, () => render(canvas, labels, series));
  }

  // Dibuja y vuelve a dibujar cuando cambia el tamaño del contenedor (también
  // al pasar de oculto a visible). Cada canvas guarda solo su último dibujo.
  function draw(canvas, doRender) {
    canvas._render = doRender;
    doRender();
    if (canvas._observed) return;
    canvas._observed = true;
    if (window.ResizeObserver) {
      let last = 0;
      new ResizeObserver(entries => {
        const w = Math.round(entries[0].contentRect.width);
        if (w && w !== last) { last = w; canvas._render(); }
      }).observe(canvas.parentElement);
    } else {
      window.addEventListener('resize', () => canvas._render());
    }
  }

  window.TraCoachCharts = { renderBody: renderBody, renderMulti: renderMulti };
})();

