// Shared Chart.js theming helpers for the dashboard pages.
// Reads color tokens from CSS custom properties (see static/css/style.css)
// so charts follow the same light/dark palette as the rest of the page.
(function (window) {
  "use strict";

  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  const palette = {
    series: [1, 2, 3, 4, 5, 6, 7, 8].map((n) => cssVar(`--series-${n}`)),
    status: {
      good: cssVar("--status-good"),
      warning: cssVar("--status-warning"),
      serious: cssVar("--status-serious"),
      critical: cssVar("--status-critical"),
    },
    gridline: cssVar("--gridline"),
    baseline: cssVar("--baseline"),
    textMuted: cssVar("--text-muted"),
    textSecondary: cssVar("--text-secondary"),
    surface: cssVar("--surface-1"),
  };

  // Severity/state -> status color mapping, used consistently across pages
  // so "high" always reads as critical, "compliant" always reads as good.
  const severityColor = {
    high: palette.status.critical,
    medium: palette.status.serious,
    low: palette.status.warning,
    informational: palette.status.good,
  };

  function baseScales(extra) {
    return Object.assign(
      {
        x: {
          grid: { color: palette.gridline, tickLength: 0 },
          ticks: { color: palette.textMuted, font: { size: 11 } },
          border: { color: palette.baseline },
        },
        y: {
          grid: { color: palette.gridline },
          ticks: { color: palette.textMuted, font: { size: 11 } },
          border: { color: palette.baseline },
          beginAtZero: true,
        },
      },
      extra || {}
    );
  }

  // Returns a fresh default options object (no shared references) — callers
  // mutate nested fields directly, e.g. `opts.scales.y.beginAtZero = false`,
  // rather than passing a shallow-merged overrides bag that would clobber
  // sibling keys (Chart.js option objects are deeply nested).
  function baseOptions() {
    return {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: {
          display: false,
          labels: { color: palette.textSecondary, boxWidth: 10, boxHeight: 10 },
        },
        tooltip: {
          backgroundColor: palette.surface,
          titleColor: cssVar("--text-primary"),
          bodyColor: palette.textSecondary,
          borderColor: palette.baseline,
          borderWidth: 1,
          padding: 10,
          cornerRadius: 6,
        },
      },
      scales: baseScales(),
    };
  }

  window.dashboardCharts = { palette, severityColor, baseOptions, cssVar };
})(window);
