/* Country-SDG intelligence charts: dependency-free SVG radar and scatter. */
(function () {
  "use strict";

  const PALETTE = ["#0a97d9", "#dda63a", "#4c9f38", "#c5192d", "#8c5fb8"];

  function el(name, attrs, text) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", name);
    Object.keys(attrs || {}).forEach(function (key) {
      if (attrs[key] !== null && attrs[key] !== undefined) node.setAttribute(key, attrs[key]);
    });
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function empty(container, message) {
    container.innerHTML = '<p class="chart-empty">' + message + "</p>";
  }

  function radar(container, config) {
    if (!container) return;
    const labels = (config && config.labels) || [];
    const series = ((config && config.series) || []).filter(function (item) {
      return item.values && item.values.some(function (value) { return value !== null; });
    });
    if (labels.length < 3 || !series.length) {
      empty(container, "Not enough comparable values for a radar chart.");
      return;
    }
    const size = 620;
    const cx = size / 2;
    const cy = size / 2 + 12;
    const radius = 218;
    const max = Number(config.max || 100);
    const svg = el("svg", {
      class: "radar-svg", viewBox: "0 0 " + size + " " + size,
      role: "img", "aria-label": config.ariaLabel || "Radar comparison chart",
    });
    for (let ring = 1; ring <= 4; ring += 1) {
      const r = (radius * ring) / 4;
      const points = labels.map(function (_, index) {
        const angle = (Math.PI * 2 * index) / labels.length - Math.PI / 2;
        return (cx + Math.cos(angle) * r).toFixed(1) + "," + (cy + Math.sin(angle) * r).toFixed(1);
      });
      svg.appendChild(el("polygon", {
        points: points.join(" "), fill: "none", stroke: "var(--border-strong)",
        "stroke-width": ring === 4 ? 1 : 0.5, opacity: ring === 4 ? 0.9 : 0.45,
      }));
    }
    labels.forEach(function (label, index) {
      const angle = (Math.PI * 2 * index) / labels.length - Math.PI / 2;
      const x = cx + Math.cos(angle) * (radius + 18);
      const y = cy + Math.sin(angle) * (radius + 18);
      svg.appendChild(el("line", {
        x1: cx, y1: cy, x2: cx + Math.cos(angle) * radius, y2: cy + Math.sin(angle) * radius,
        stroke: "var(--border)", "stroke-width": 0.5,
      }));
      const anchor = Math.abs(Math.cos(angle)) < 0.15 ? "middle" : (Math.cos(angle) > 0 ? "start" : "end");
      svg.appendChild(el("text", {
        x: x.toFixed(1), y: (y + 3).toFixed(1), "text-anchor": anchor,
      }, label));
    });
    series.forEach(function (item, seriesIndex) {
      const color = item.color || PALETTE[seriesIndex % PALETTE.length];
      const points = item.values.map(function (value, index) {
        const bounded = value === null || value === undefined ? 0 : Math.max(0, Math.min(max, Number(value)));
        const angle = (Math.PI * 2 * index) / labels.length - Math.PI / 2;
        const r = (bounded / max) * radius;
        return (cx + Math.cos(angle) * r).toFixed(1) + "," + (cy + Math.sin(angle) * r).toFixed(1);
      });
      svg.appendChild(el("polygon", {
        points: points.join(" "), fill: color, "fill-opacity": "0.12",
        stroke: color, "stroke-width": 2, "stroke-linejoin": "round",
      }));
      item.values.forEach(function (value, index) {
        if (value === null || value === undefined) return;
        const angle = (Math.PI * 2 * index) / labels.length - Math.PI / 2;
        const r = (Math.max(0, Math.min(max, Number(value))) / max) * radius;
        const dot = el("circle", {
          cx: cx + Math.cos(angle) * r, cy: cy + Math.sin(angle) * r, r: 3.2,
          fill: color, stroke: "var(--surface)", "stroke-width": 1,
        });
        dot.appendChild(el("title", {}, item.label + " — " + labels[index] + ": " + value));
        svg.appendChild(dot);
      });
    });
    const legend = document.createElement("div");
    legend.className = "legend-row";
    series.forEach(function (item, index) {
      const span = document.createElement("span");
      span.innerHTML = '<i style="background:' + (item.color || PALETTE[index % PALETTE.length]) + '"></i>' + item.label;
      legend.appendChild(span);
    });
    container.innerHTML = "";
    container.appendChild(svg);
    container.appendChild(legend);
  }

  function scatter(container, config) {
    if (!container) return;
    const points = ((config && config.points) || []).filter(function (point) {
      return Number.isFinite(Number(point.x)) && Number.isFinite(Number(point.y));
    });
    if (points.length < 3) {
      empty(container, "Not enough paired observations for a scatter plot.");
      return;
    }
    const width = 760;
    const height = 460;
    const margin = { top: 20, right: 24, bottom: 54, left: 64 };
    const xValues = points.map(function (point) { return Number(point.x); });
    const yValues = points.map(function (point) { return Number(point.y); });
    const xMin = Math.min.apply(null, xValues);
    const xMax = Math.max.apply(null, xValues);
    const yMin = Math.min.apply(null, yValues);
    const yMax = Math.max.apply(null, yValues);
    const padX = (xMax - xMin) * 0.06 || 1;
    const padY = (yMax - yMin) * 0.08 || 1;
    const x0 = xMin - padX;
    const x1 = xMax + padX;
    const y0 = yMin - padY;
    const y1 = yMax + padY;
    const sx = function (value) { return margin.left + ((value - x0) / (x1 - x0)) * (width - margin.left - margin.right); };
    const sy = function (value) { return height - margin.bottom - ((value - y0) / (y1 - y0)) * (height - margin.top - margin.bottom); };
    const svg = el("svg", {
      class: "scatter-svg", viewBox: "0 0 " + width + " " + height,
      role: "img", "aria-label": config.ariaLabel || "Scatter plot",
    });
    for (let tick = 0; tick <= 5; tick += 1) {
      const x = margin.left + ((width - margin.left - margin.right) * tick) / 5;
      const y = margin.top + ((height - margin.top - margin.bottom) * tick) / 5;
      svg.appendChild(el("line", { x1: x, y1: margin.top, x2: x, y2: height - margin.bottom, stroke: "var(--border)", "stroke-width": 0.5 }));
      svg.appendChild(el("line", { x1: margin.left, y1: y, x2: width - margin.right, y2: y, stroke: "var(--border)", "stroke-width": 0.5 }));
    }
    svg.appendChild(el("line", { x1: margin.left, y1: height - margin.bottom, x2: width - margin.right, y2: height - margin.bottom, stroke: "var(--border-strong)" }));
    svg.appendChild(el("line", { x1: margin.left, y1: margin.top, x2: margin.left, y2: height - margin.bottom, stroke: "var(--border-strong)" }));
    const regression = config.regression;
    if (regression && Number.isFinite(Number(regression.slope))) {
      const startX = x0;
      const endX = x1;
      const startY = regression.intercept + regression.slope * startX;
      const endY = regression.intercept + regression.slope * endX;
      svg.appendChild(el("line", {
        x1: sx(startX), y1: sy(startY), x2: sx(endX), y2: sy(endY),
        stroke: "var(--accent-dark)", "stroke-width": 1.8, "stroke-dasharray": "6 4", opacity: 0.8,
      }));
    }
    points.forEach(function (point) {
      const circle = el("circle", {
        class: "point", cx: sx(Number(point.x)), cy: sy(Number(point.y)), r: 4.2,
        fill: "var(--accent)", "fill-opacity": "0.55", stroke: "var(--surface)", "stroke-width": 0.8,
      });
      circle.appendChild(el("title", {}, (point.country || "") + " — x: " + point.x + ", y: " + point.y));
      if (point.url) {
        const link = el("a", { href: point.url }, "");
        link.appendChild(circle);
        svg.appendChild(link);
      } else {
        svg.appendChild(circle);
      }
    });
    svg.appendChild(el("text", { x: width / 2, y: height - 10, "text-anchor": "middle" }, config.xLabel || "x"));
    const yLabel = el("text", {
      x: 26, y: height / 2, "text-anchor": "middle",
      transform: "rotate(-90 26 " + (height / 2) + ")",
    }, config.yLabel || "y");
    svg.appendChild(yLabel);
    container.innerHTML = "";
    container.appendChild(svg);
  }

  window.SDGPortalCharts = { radar: radar, scatter: scatter };
})();