// Draws the dashboard charts from the JSON the server put in the page.
(function () {
  const data = JSON.parse(document.getElementById("dashboard-data").textContent);

  // Glass look (step 6): same colours as the soft badges, checked for colour-blind readers.
  // Status is a blue scale (To Do light -> In Review dark) ending in green for Done.
  const COLORS = {
    done: "#2f9e6e", remaining: "#cbd5e1", created: "#2f6db3",
    priority: { Critical: "#c2413b", High: "#c08a1e", Medium: "#2f6db3", Low: "#2a9d8f" },
    type: { Feature: "#6a5acd", Story: "#2f9e6e", Task: "#2f6db3", Defect: "#c2413b" },
    status: { "To Do": "#86b0e0", "In Progress": "#4f8fd0", "In Review": "#2a62a8", "Done": "#2f9e6e" },
  };
  const wholeNumbers = { beginAtZero: true, ticks: { precision: 0 } };

  // Text, grid lines and the thin light gaps between bar segments and donut slices.
  Chart.defaults.color = "#4c5270";
  Chart.defaults.borderColor = "rgba(100, 116, 139, 0.18)";
  Object.assign(Chart.defaults.elements.bar, {
    borderRadius: 4, borderSkipped: false, borderWidth: 2, borderColor: "rgba(255, 255, 255, 0.9)",
  });
  Object.assign(Chart.defaults.elements.arc, { borderWidth: 2, borderColor: "rgba(255, 255, 255, 0.9)" });
  Chart.defaults.datasets.bar.maxBarThickness = 48;

  function draw(id, config) {
    const canvas = document.getElementById(id);
    if (!canvas) return; // section not shown (e.g. no open tickets)
    config.options = Object.assign({ responsive: true, maintainAspectRatio: false }, config.options);
    new Chart(canvas, config);
  }

  function donut(id, counts, colors) {
    const labels = Object.keys(counts);
    draw(id, {
      type: "doughnut",
      data: { labels, datasets: [{ data: labels.map((k) => counts[k]), backgroundColor: labels.map((k) => colors[k]) }] },
      options: { plugins: { legend: { position: "bottom" } } },
    });
  }

  draw("chart-progress", {
    type: "bar",
    data: {
      labels: data.progress.map((r) => r.name),
      datasets: [
        { label: "Done", data: data.progress.map((r) => r.done), backgroundColor: COLORS.done },
        { label: "Remaining", data: data.progress.map((r) => r.remaining), backgroundColor: COLORS.remaining },
      ],
    },
    options: { scales: { x: { stacked: true }, y: Object.assign({ stacked: true }, wholeNumbers) } },
  });

  draw("chart-trend", {
    type: "bar",
    data: {
      labels: data.trend.map((r) => "Week of " + r.week),
      datasets: [
        { label: "Created", data: data.trend.map((r) => r.created), backgroundColor: COLORS.created },
        { label: "Moved to Done", data: data.trend.map((r) => r.done), backgroundColor: COLORS.done },
      ],
    },
    options: { scales: { y: wholeNumbers } },
  });

  donut("chart-priority", data.priority, COLORS.priority);
  donut("chart-type", data.type, COLORS.type);

  draw("chart-employees", {
    type: "bar",
    data: {
      labels: data.employees.map((r) => r.name),
      datasets: data.statuses.map((s) => ({
        label: s, data: data.employees.map((r) => r[s]), backgroundColor: COLORS.status[s],
      })),
    },
    options: { indexAxis: "y", scales: { x: Object.assign({ stacked: true }, wholeNumbers), y: { stacked: true } } },
  });
})();
