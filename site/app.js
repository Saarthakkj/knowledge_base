const palette = [
  "#aa4934",
  "#27666b",
  "#ca7d4f",
  "#48638b",
  "#92704a",
  "#8a4f6a",
  "#5f8c3f",
  "#4d495e",
  "#c85f47",
  "#687a39",
  "#b04e73",
  "#3d6f88",
];

const state = {
  analysis: null,
  activeCluster: "all",
  query: "",
  searchTimer: null,
};

const els = {
  heroText: document.querySelector("#hero-text"),
  metaPills: document.querySelector("#meta-pills"),
  summaryGrid: document.querySelector("#summary-grid"),
  clusterCards: document.querySelector("#cluster-cards"),
  clusterFilter: document.querySelector("#cluster-filter"),
  searchInput: document.querySelector("#search-input"),
  itemList: document.querySelector("#item-list"),
  itemCountNote: document.querySelector("#item-count-note"),
  timeline: document.querySelector("#timeline"),
  domainList: document.querySelector("#domain-list"),
  canvas: document.querySelector("#topic-canvas"),
  tooltip: document.querySelector("#canvas-tooltip"),
};

function formatNumber(value) {
  return new Intl.NumberFormat().format(value);
}

function formatRatio(value) {
  return `${Math.round(value * 100)}%`;
}

function clusterColor(clusterId) {
  return palette[clusterId % palette.length];
}

function safeText(value) {
  return value ?? "Unknown";
}

function buildMetaPills(analysis) {
  const pills = [
    `${safeText(analysis.metadata.display_name)} / @${safeText(analysis.metadata.user_name)}`,
    `${analysis.metadata.source_label}`,
    `${formatNumber(analysis.stats.item_count)} saved items`,
  ];
  if (analysis.metadata.generation_date) {
    pills.push(`Archive generated ${analysis.metadata.generation_date.slice(0, 10)}`);
  }
  els.metaPills.innerHTML = pills.map((pill) => `<span class="meta-pill">${pill}</span>`).join("");
}

function buildSummary(analysis) {
  const cards = [
    ["Items", formatNumber(analysis.stats.item_count)],
    ["Clusters", formatNumber(analysis.stats.cluster_count)],
    ["Avg words", formatNumber(Math.round(analysis.stats.avg_word_count))],
    ["Questions", formatRatio(analysis.stats.question_ratio)],
  ];
  els.summaryGrid.innerHTML = cards
    .map(
      ([label, value]) => `
        <article class="summary-card">
          <span class="summary-label">${label}</span>
          <span class="summary-value">${value}</span>
        </article>
      `,
    )
    .join("");
}

function buildHeroText(analysis) {
  const fallback = analysis.metadata.fallback_reason;
  const clusterNames = analysis.clusters
    .slice(0, 3)
    .map((cluster) => cluster.label)
    .join(", ");
  const parts = [
    `This map groups your saved Twitter archive into ${analysis.stats.cluster_count} topic clusters.`,
    `Strong recurring themes include ${clusterNames}.`,
  ];
  if (fallback) {
    parts.push(fallback);
  }
  els.heroText.textContent = parts.join(" ");
}

function populateClusterFilter(analysis) {
  const options = [
    '<option value="all">All clusters</option>',
    ...analysis.clusters.map(
      (cluster) =>
        `<option value="${cluster.id}">${cluster.label} (${formatNumber(cluster.size)})</option>`,
    ),
  ];
  els.clusterFilter.innerHTML = options.join("");
}

function buildClusterCards(analysis) {
  els.clusterCards.innerHTML = analysis.clusters
    .map((cluster) => {
      const example = cluster.examples[0];
      return `
        <article class="cluster-card" style="--cluster-color:${clusterColor(cluster.id)}">
          <h3>${cluster.label}</h3>
          <div class="cluster-meta">
            <span>${formatNumber(cluster.size)} items</span>
            <span>Cluster ${cluster.id + 1}</span>
          </div>
          <div class="term-row">
            ${cluster.top_terms.map((term) => `<span class="term-chip">${term}</span>`).join("")}
          </div>
          ${
            example
              ? `<p class="item-text">${example.text}</p>`
              : ""
          }
        </article>
      `;
    })
    .join("");
}

function buildTimeline(analysis) {
  const maxCount = Math.max(...analysis.timeline.map((entry) => entry.count), 1);
  els.timeline.innerHTML = analysis.timeline
    .slice(-18)
    .map(
      (entry) => `
        <div class="timeline-row">
          <span>${entry.bucket}</span>
          <div class="timeline-bar" style="width:${(entry.count / maxCount) * 100}%"></div>
          <strong>${formatNumber(entry.count)}</strong>
        </div>
      `,
    )
    .join("");
}

function buildDomains(analysis) {
  const domains = analysis.stats.top_domains;
  const maxCount = Math.max(...domains.map((entry) => entry.count), 1);
  els.domainList.innerHTML = domains
    .map(
      (entry) => `
        <div class="domain-row">
          <div>
            <strong>${entry.domain}</strong>
            <div class="domain-bar" style="width:${(entry.count / maxCount) * 100}%"></div>
          </div>
          <strong>${formatNumber(entry.count)}</strong>
        </div>
      `,
    )
    .join("");
}

function filteredItems() {
  const items = state.analysis.items;
  const query = state.query.trim().toLowerCase();
  return items.filter((item) => {
    const clusterMatch =
      state.activeCluster === "all" || String(item.cluster_id) === String(state.activeCluster);
    const queryMatch =
      !query ||
      item.text.toLowerCase().includes(query) ||
      String(item.domain || "").toLowerCase().includes(query);
    return clusterMatch && queryMatch;
  });
}

function sampleForScatter(items, limit = 14000) {
  if (items.length <= limit) {
    return items;
  }
  const step = items.length / limit;
  const sampled = [];
  for (let index = 0; index < limit; index += 1) {
    sampled.push(items[Math.floor(index * step)]);
  }
  return sampled;
}

function buildItemList() {
  const items = filteredItems();
  els.itemCountNote.textContent = `Showing ${formatNumber(Math.min(items.length, 120))} of ${formatNumber(items.length)} matching items`;
  els.itemList.innerHTML = items
    .slice(0, 120)
    .map((item) => {
      const cluster = state.analysis.clusters.find((entry) => entry.id === item.cluster_id);
      return `
        <article class="item-card">
          <p class="item-text">${item.text}</p>
          <div class="item-meta">
            <span style="color:${clusterColor(item.cluster_id)}">${cluster?.label ?? `Cluster ${item.cluster_id + 1}`}</span>
            <span>${safeText(item.domain)}</span>
            <span>${safeText(item.created_at)?.slice?.(0, 10) ?? "Unknown date"}</span>
            <span>${item.created_at_mode === "estimated_from_tweet_id" ? "date estimated from tweet id" : "exact date"}</span>
          </div>
          ${item.url ? `<p><a href="${item.url}" target="_blank" rel="noreferrer">Open tweet</a></p>` : ""}
        </article>
      `;
    })
    .join("");
}

function drawCanvas() {
  const canvas = els.canvas;
  const context = canvas.getContext("2d");
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = rect.width * dpr;
  canvas.height = (rect.width * 0.57) * dpr;
  context.scale(dpr, dpr);

  const width = rect.width;
  const height = rect.width * 0.57;
  const padding = 36;
  context.clearRect(0, 0, width, height);

  const items = state.analysis.items;
  const highlighted = new Set(filteredItems().map((item) => item.id));
  const pointsToDraw = sampleForScatter(items);
  state._points = pointsToDraw.map((item) => {
    const x = padding + item.x * (width - padding * 2);
    const y = padding + (1 - item.y) * (height - padding * 2);
    return { ...item, px: x, py: y };
  });

  context.fillStyle = "rgba(255,255,255,0.45)";
  context.fillRect(0, 0, width, height);

  state._points.forEach((point) => {
    const active = highlighted.has(point.id);
    context.beginPath();
    context.fillStyle = active ? clusterColor(point.cluster_id) : "rgba(114, 98, 90, 0.15)";
    context.globalAlpha = active ? 0.82 : 0.5;
    context.arc(point.px, point.py, active ? 4.2 : 2.2, 0, Math.PI * 2);
    context.fill();
  });
  context.globalAlpha = 1;

  state.analysis.clusters.forEach((cluster) => {
    const clusterItems = state._points.filter((point) => point.cluster_id === cluster.id);
    if (!clusterItems.length) {
      return;
    }
    const centerX = clusterItems.reduce((sum, point) => sum + point.px, 0) / clusterItems.length;
    const centerY = clusterItems.reduce((sum, point) => sum + point.py, 0) / clusterItems.length;
    context.fillStyle = clusterColor(cluster.id);
    context.font = '600 13px "Avenir Next", "Gill Sans", sans-serif';
    context.fillText(cluster.label, centerX + 8, centerY - 8);
  });
}

function attachCanvasHover() {
  els.canvas.addEventListener("mousemove", (event) => {
    if (!state._points) {
      return;
    }
    const rect = els.canvas.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    let nearest = null;
    let nearestDistance = 18;

    for (const point of state._points) {
      const distance = Math.hypot(point.px - x, point.py - y);
      if (distance < nearestDistance) {
        nearest = point;
        nearestDistance = distance;
      }
    }

    if (!nearest) {
      els.tooltip.classList.add("hidden");
      return;
    }

    const cluster = state.analysis.clusters.find((entry) => entry.id === nearest.cluster_id);
    els.tooltip.innerHTML = `
      <strong style="color:${clusterColor(nearest.cluster_id)}">${cluster?.label ?? "Cluster"}</strong>
      <p>${nearest.text}</p>
    `;
    els.tooltip.style.left = `${x}px`;
    els.tooltip.style.top = `${y}px`;
    els.tooltip.classList.remove("hidden");
  });

  els.canvas.addEventListener("mouseleave", () => {
    els.tooltip.classList.add("hidden");
  });
}

function render() {
  buildClusterCards(state.analysis);
  buildItemList();
  drawCanvas();
}

async function init() {
  const response = await fetch("./data/analysis.json");
  state.analysis = await response.json();

  buildHeroText(state.analysis);
  buildMetaPills(state.analysis);
  buildSummary(state.analysis);
  populateClusterFilter(state.analysis);
  buildTimeline(state.analysis);
  buildDomains(state.analysis);
  render();
  attachCanvasHover();

  els.clusterFilter.addEventListener("change", (event) => {
    state.activeCluster = event.target.value;
    render();
  });

  els.searchInput.addEventListener("input", (event) => {
    window.clearTimeout(state.searchTimer);
    state.searchTimer = window.setTimeout(() => {
      state.query = event.target.value;
      render();
    }, 120);
  });

  window.addEventListener("resize", () => drawCanvas());
}

init().catch((error) => {
  els.heroText.textContent = `Failed to load analysis.json: ${error.message}`;
});
