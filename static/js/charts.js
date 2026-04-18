(function () {
  function parseJson(value, fallback) {
    try {
      return JSON.parse(value);
    } catch (error) {
      return fallback;
    }
  }

  function createSvg(width, height) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.setAttribute("class", "chart");
    return svg;
  }

  function appendLine(svg, x1, y1, x2, y2, className) {
    const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
    line.setAttribute("x1", x1);
    line.setAttribute("y1", y1);
    line.setAttribute("x2", x2);
    line.setAttribute("y2", y2);
    line.setAttribute("class", className);
    svg.appendChild(line);
  }

  function appendText(svg, text, x, y, anchor) {
    const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
    label.textContent = text;
    label.setAttribute("x", x);
    label.setAttribute("y", y);
    label.setAttribute("class", "chart-label");
    label.setAttribute("text-anchor", anchor || "start");
    svg.appendChild(label);
  }

  function renderLineChart(container) {
    const labels = parseJson(container.dataset.labels || "[]", []);
    const rawValues = parseJson(container.dataset.values || "[]", []);
    const values = rawValues
      .map((value) => (value === null ? null : Number(value)))
      .filter((value) => Number.isFinite(value));
    if (!labels.length || !values.length) {
      container.textContent = "暂无图表数据";
      return;
    }

    const width = 680;
    const height = container.classList.contains("compact") ? 180 : 240;
    const padding = { top: 20, right: 18, bottom: 32, left: 28 };
    const plotWidth = width - padding.left - padding.right;
    const plotHeight = height - padding.top - padding.bottom;
    const color = container.dataset.color || "#d7a74a";
    const invert = container.dataset.invert === "1";
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || 1;

    container.innerHTML = "";
    const svg = createSvg(width, height);
    container.appendChild(svg);

    appendLine(svg, padding.left, height - padding.bottom, width - padding.right, height - padding.bottom, "chart-axis");
    appendLine(svg, padding.left, padding.top, padding.left, height - padding.bottom, "chart-axis");

    const points = rawValues.map((value, index) => {
      const safeValue = value === null ? min : Number(value);
      const x = padding.left + (plotWidth * index) / Math.max(rawValues.length - 1, 1);
      const normalized = (safeValue - min) / span;
      const yBase = padding.top + plotHeight - normalized * plotHeight;
      const y = invert ? padding.top + normalized * plotHeight : yBase;
      return { x, y, value: safeValue, label: labels[index] };
    });

    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute(
      "d",
      points.map((point, index) => `${index === 0 ? "M" : "L"} ${point.x} ${point.y}`).join(" ")
    );
    path.setAttribute("class", "chart-line");
    path.setAttribute("stroke", color);
    svg.appendChild(path);

    points.forEach((point) => {
      const dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      dot.setAttribute("cx", point.x);
      dot.setAttribute("cy", point.y);
      dot.setAttribute("r", 4);
      dot.setAttribute("class", "chart-dot");
      dot.setAttribute("fill", color);
      svg.appendChild(dot);
    });

    appendText(svg, String(rawValues[0]), padding.left, 14, "start");
    appendText(svg, String(rawValues[rawValues.length - 1]), width - padding.right, 14, "end");
    appendText(svg, labels[0], padding.left, height - 8, "start");
    appendText(svg, labels[labels.length - 1], width - padding.right, height - 8, "end");
  }

  function renderBarChart(container) {
    const labels = parseJson(container.dataset.labels || "[]", []);
    const values = parseJson(container.dataset.values || "[]", []).map(Number);
    if (!labels.length || !values.length) {
      container.textContent = "暂无图表数据";
      return;
    }

    const width = 680;
    const height = 280;
    const padding = { top: 20, right: 18, bottom: 50, left: 26 };
    const plotWidth = width - padding.left - padding.right;
    const plotHeight = height - padding.top - padding.bottom;
    const color = container.dataset.color || "#3f88c5";
    const max = Math.max(...values) || 1;

    container.innerHTML = "";
    const svg = createSvg(width, height);
    container.appendChild(svg);
    appendLine(svg, padding.left, height - padding.bottom, width - padding.right, height - padding.bottom, "chart-axis");

    const barWidth = plotWidth / Math.max(values.length, 1) - 8;
    values.forEach((value, index) => {
      const barHeight = (value / max) * plotHeight;
      const x = padding.left + index * (barWidth + 8);
      const y = height - padding.bottom - barHeight;

      const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      rect.setAttribute("x", x);
      rect.setAttribute("y", y);
      rect.setAttribute("width", Math.max(barWidth, 10));
      rect.setAttribute("height", Math.max(barHeight, 6));
      rect.setAttribute("fill", color);
      rect.setAttribute("class", "chart-bar");
      svg.appendChild(rect);

      appendText(svg, String(value), x + barWidth / 2, y - 6, "middle");
      appendText(svg, labels[index], x + barWidth / 2, height - 18, "middle");
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll(".line-chart").forEach(renderLineChart);
    document.querySelectorAll(".bar-chart").forEach(renderBarChart);
  });
})();
