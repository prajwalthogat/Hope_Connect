window.loadHopeAnalyticsCharts = async function () {
  if (typeof Chart === "undefined") return;
  try {
    const resp = await fetch("/api/analytics/summary");
    if (!resp.ok) return;
    const data = await resp.json();

    const palette = ["#087E8B", "#00BFA6", "#72E6C5", "#101C2C", "#38BDF8", "#F59E0B", "#6366F1"];

    const mkChart = (id, type, labels, values, labelTitle) => {
      const canvas = document.getElementById(id);
      if (!canvas) return;
      const safeLabels = labels.length ? labels : ["No records yet"];
      const safeValues = values.length ? values : [0];
      new Chart(canvas, {
        type,
        data: {
          labels: safeLabels,
          datasets: [
            {
              label: labelTitle,
              data: safeValues,
              backgroundColor: type === "line" ? "rgba(0, 191, 166, 0.18)" : palette,
              borderColor: type === "line" ? "#087E8B" : "#ffffff",
              borderWidth: type === "line" ? 3 : 2,
              fill: type === "line",
              tension: 0.38,
              borderRadius: type === "bar" ? 8 : 0,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { display: type === "doughnut" || type === "pie" },
          },
          scales:
            type === "bar" || type === "line"
              ? { y: { beginAtZero: true, ticks: { precision: 0 } } }
              : {},
        },
      });
    };

    mkChart("chartMonthlyDonations", "line", data.monthly_donations.labels, data.monthly_donations.values, "Donations");
    mkChart("chartCategories", "doughnut", data.categories.labels, data.categories.values, "Categories");
    mkChart("chartLocalities", "bar", data.localities.labels, data.localities.values, "Mysuru Localities");
    mkChart("chartRegistrations", "bar", data.monthly_registrations.labels, data.monthly_registrations.values, "Registrations");
    mkChart("chartStatuses", "doughnut", data.statuses.labels, data.statuses.values, "Lifecycle Statuses");
  } catch (err) {
    console.warn("Analytics chart load skipped:", err);
  }
};
