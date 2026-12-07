// Draws the dashboard charts from the JSON the server put in the page.
(function () {
  const data = JSON.parse(document.getElementById("dashboard-data").textContent);

  const COLORS = {
    done: "#198754", remaining: "#dc3545", created: "#0d6efd",
    priority: { Critical: "#842029", High: "#fd7e14", Medium: "#0dcaf0", Low: "#adb5bd" },
    type: { Feature: "#0d6efd", Story: "#198754", Task: "#6c757d", Defect: "#dc3545" },
    status: { "To Do": "#adb5bd", "In Progress": "#0d6efd", "In Review": "#ffc107", "Done": "#198754" },
  };
  const wholeNumbers = { beginAtZero: true, ticks: { precision: 0 } };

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
