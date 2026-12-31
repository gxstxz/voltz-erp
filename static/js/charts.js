"use strict";

// Período personalizado: mostra as datas; os demais aplicam na hora.
document.querySelectorAll("[data-period-form]").forEach((form) => {
  const period = form.elements.periodo;
  const refresh = () => {
    const custom = period.value === "personalizado";
    form.querySelectorAll("[data-custom]").forEach((element) => { element.hidden = !custom; });
    form.querySelectorAll("input[data-custom], [data-custom] input").forEach((input) => { input.disabled = !custom; });
    form.querySelector(".period-range").hidden = custom;
  };
  form.addEventListener("change", (event) => {
    refresh();
    const choosingDates = event.target === period && period.value === "personalizado";
    if (event.target.matches("select") && !choosingDates) form.submit();
  });
  refresh();
});

// No celular as abas rolam para o lado: mostra a que está aberta.
document.querySelector(".tabs [aria-current]")?.scrollIntoView({ inline: "center", block: "nearest" });

const money = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
const integer = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 0 });
const axisNumber = new Intl.NumberFormat("pt-BR", { notation: "compact", maximumFractionDigits: 1 });

const shorten = (text, size) => (text.length > size ? `${text.slice(0, size - 1).trimEnd()}…` : text);

// Escreve o valor na ponta de cada barra horizontal.
const barValues = {
  id: "barValues",
  afterDatasetsDraw(chart, args, options) {
    if (!options.format) return;
    const { ctx } = chart;
    ctx.save();
    ctx.fillStyle = options.color;
    ctx.font = `13px ${Chart.defaults.font.family}`;
    ctx.textBaseline = "middle";
    chart.getDatasetMeta(0).data.forEach((bar, index) => {
      ctx.fillText(options.format(chart.data.datasets[0].data[index]), bar.x + 8, bar.y);
    });
    ctx.restore();
  },
};

function drawChart(box) {
  const data = JSON.parse(document.getElementById(box.dataset.chart).textContent);
  const css = getComputedStyle(document.documentElement);
  const color = (name) => css.getPropertyValue(name).trim();
  const horizontal = data.kind === "bar";
  const format = (value) => (data.unit === "money" ? money : integer).format(value);
  const narrow = box.clientWidth < 460;

  if (horizontal) box.style.height = `${data.labels.length * 36 + 8}px`;
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;

  // Largura exata para os nomes: o padrão do Chart.js os corta em telas estreitas.
  const labelSize = narrow ? 17 : 30;
  const pen = box.querySelector("canvas").getContext("2d");
  pen.font = `13px ${Chart.defaults.font.family}`;
  const labelWidth = Math.max(...data.labels.map((text) => pen.measureText(shorten(text, labelSize)).width));

  const category = {
    afterFit(scale) { if (horizontal) scale.width = Math.ceil(labelWidth) + 16; },
    grid: { display: false },
    border: { display: !horizontal, color: color("--line") },
    ticks: {
      color: color(horizontal ? "--ink" : "--muted"),
      font: { size: 13 },
      maxRotation: 0,
      autoSkipPadding: 14,
      autoSkip: !horizontal,
      callback(value) { return shorten(this.getLabelForValue(value), labelSize); },
    },
  };
  const amount = {
    beginAtZero: true,
    display: !horizontal,
    grid: { color: color("--line"), drawTicks: false },
    border: { display: false },
    ticks: { color: color("--muted"), padding: 8, maxTicksLimit: 6, precision: 0, callback: (value) => axisNumber.format(value) },
  };

  return new Chart(box.querySelector("canvas"), {
    type: "bar",
    data: {
      labels: data.labels,
      datasets: [{
        data: data.values,
        backgroundColor: color("--chart"),
        hoverBackgroundColor: color("--chart-hover"),
        maxBarThickness: horizontal ? 18 : 24,
        categoryPercentage: 0.9,
        barPercentage: 0.85,
        borderRadius: 4,
        borderSkipped: "start",
      }],
    },
    options: {
      indexAxis: horizontal ? "y" : "x",
      maintainAspectRatio: false,
      animation: false,
      layout: { padding: { right: horizontal ? (data.unit === "money" ? 104 : 48) : 0 } },
      // Basta apontar para a faixa do item, não exatamente para a barra.
      interaction: { mode: "index", axis: horizontal ? "y" : "x", intersect: false },
      scales: horizontal ? { x: amount, y: category } : { x: category, y: amount },
      plugins: {
        legend: { display: false },
        barValues: { format: horizontal ? format : null, color: color("--ink") },
        tooltip: {
          backgroundColor: color("--surface"),
          borderColor: color("--line"),
          borderWidth: 1,
          titleColor: color("--muted"),
          titleFont: { weight: "normal", size: 13 },
          bodyColor: color("--ink"),
          bodyFont: { weight: "bold", size: 15 },
          footerColor: color("--muted"),
          footerFont: { weight: "normal", size: 13 },
          padding: 12,
          displayColors: false,
          callbacks: {
            title: (items) => data.labels[items[0].dataIndex],
            label: (item) => format(item.raw),
            footer: (items) => data.details[items[0].dataIndex],
          },
        },
      },
    },
    plugins: [barValues],
  });
}

let charts = [];
function drawAll() {
  charts.forEach((chart) => chart.destroy());
  charts = [...document.querySelectorAll("[data-chart]")].map(drawChart);
}

if (document.querySelector("[data-chart]")) {
  drawAll();
  // As cores vêm do tema, então trocar o tema exige redesenhar.
  new MutationObserver(drawAll).observe(document.documentElement, { attributeFilter: ["data-theme"] });
}
