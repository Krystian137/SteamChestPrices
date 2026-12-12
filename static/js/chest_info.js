document.addEventListener("DOMContentLoaded", function () {
    const titleEl = document.querySelector("h1.h2");
    if (!titleEl) return;

    const caseCode = encodeURIComponent(titleEl.dataset.caseCode);
    let chart = null;

    function loadAnalysis(period) {
        fetch(`/api/cases/${caseCode}/analysis?period=${encodeURIComponent(period)}`)
            .then(response => response.json())
            .then(payload => {
                if (!payload || !payload.series) return;
                renderKpis(payload.summary);
                renderChart(payload.series);
                renderAnomalies(payload.anomalies || []);
                renderSummaryTable(payload.series);
            })
            .catch(error => console.error("Błąd ładowania analizy skrzynki:", error));
    }

    function renderKpis(summary) {
        if (!summary) return;
        document.getElementById("kpiLatest").textContent = `${summary.latest_price.toFixed(2)} zł`;

        const returnEl = document.getElementById("kpiReturn");
        const sign = summary.period_return_pct >= 0 ? "+" : "";
        returnEl.textContent = `${sign}${summary.period_return_pct.toFixed(2)}%`;
        returnEl.style.color = summary.period_return_pct >= 0 ? "#4ade80" : "#f87171";

        document.getElementById("kpiDrawdown").textContent = `${summary.max_drawdown_pct.toFixed(2)}%`;
        document.getElementById("kpiVolatility").textContent = `${summary.volatility_pct.toFixed(1)}%`;
        document.getElementById("kpiAthAtl").textContent = `${summary.ath.toFixed(2)} / ${summary.atl.toFixed(2)} zł`;
        document.getElementById("kpiAnomalies").textContent = summary.anomaly_count;
    }

    function renderChart(series) {
        const labels = series.map(entry => entry.date);
        const prices = series.map(entry => entry.price);
        const ma7 = series.map(entry => entry.ma7);
        const ma30 = series.map(entry => entry.ma30);
        const anomalyPoints = series.map(entry => (entry.is_anomaly ? entry.price : null));

        if (chart) {
            chart.destroy();
        }

        const ctx = document.getElementById("myChart").getContext("2d");
        chart = new Chart(ctx, {
            type: "line",
            data: {
                labels: labels,
                datasets: [
                    {
                        label: "Cena (PLN)",
                        data: prices,
                        borderColor: "#c9a227",
                        backgroundColor: "rgba(201, 162, 39, 0.12)",
                        borderWidth: 2,
                        fill: true,
                        tension: 0.15,
                        pointRadius: series.length <= 40 ? 3 : 0
                    },
                    {
                        label: "MA7 (7-dniowa)",
                        data: ma7,
                        borderColor: "#FE5F00",
                        borderWidth: 1.5,
                        borderDash: [4, 4],
                        fill: false,
                        tension: 0.2,
                        pointRadius: 0
                    },
                    {
                        label: "MA30 (30-dniowa)",
                        data: ma30,
                        borderColor: "#4ade80",
                        borderWidth: 1.8,
                        fill: false,
                        tension: 0.2,
                        pointRadius: 0
                    },
                    {
                        label: "Anomalia (|Z| ≥ 2.5)",
                        data: anomalyPoints,
                        borderColor: "#f87171",
                        backgroundColor: "#f87171",
                        showLine: false,
                        pointRadius: 5,
                        pointHoverRadius: 7
                    }
                ]
            },
            options: {
                responsive: true,
                interaction: { mode: "index", intersect: false },
                scales: {
                    x: {
                        title: { display: true, text: "Data", color: "#f0ead6" },
                        ticks: { color: "#a09878", maxTicksLimit: 12 },
                        grid: { color: "rgba(152,143,42,0.1)" }
                    },
                    y: {
                        title: { display: true, text: "Cena (PLN)", color: "#f0ead6" },
                        ticks: { color: "#a09878" },
                        grid: { color: "rgba(152,143,42,0.1)" }
                    }
                },
                plugins: {
                    legend: { labels: { color: "#f0ead6" } }
                }
            }
        });
    }

    function renderAnomalies(anomalies) {
        const tbody = document.getElementById("anomaliesTableBody");
        tbody.innerHTML = "";

        if (!anomalies.length) {
            tbody.innerHTML = '<tr><td colspan="4" class="text-muted">Brak wykrytych anomalii w wybranym okresie.</td></tr>';
            return;
        }

        anomalies.forEach(item => {
            const row = document.createElement("tr");
            const color = item.change_pct >= 0 ? "#4ade80" : "#f87171";
            const sign = item.change_pct >= 0 ? "+" : "";
            row.innerHTML = `
                <td>${item.date}</td>
                <td>${item.price.toFixed(2)} zł</td>
                <td style="color:${color}; font-weight:600;">${sign}${item.change_pct.toFixed(2)}%</td>
                <td>${item.z_score.toFixed(2)}σ</td>
            `;
            tbody.appendChild(row);
        });
    }

    function renderSummaryTable(series) {
        const tableBody = document.getElementById("priceTableBody");
        tableBody.innerHTML = "";

        // Show up to the 60 most recent entries in the selected range
        const recent = series.slice(-60).reverse();
        recent.forEach(entry => {
            const row = document.createElement("tr");
            const change = entry.change_pct;
            let changeHtml = "—";
            let changeColor = "#a09878";
            if (change !== null && change !== undefined) {
                const sign = change >= 0 ? "+" : "";
                changeHtml = `${sign}${change.toFixed(2)}%`;
                changeColor = change >= 0 ? "#4ade80" : "#f87171";
            }

            row.innerHTML = `
                <td>${entry.date}</td>
                <td>${entry.price.toFixed(2)} zł</td>
                <td>${entry.ma7.toFixed(2)} zł</td>
                <td>${entry.ma30.toFixed(2)} zł</td>
                <td style="color:${changeColor};">${changeHtml}</td>
            `;
            tableBody.appendChild(row);
        });
    }

    document.querySelectorAll(".dropdown-item").forEach(item => {
        item.addEventListener("click", function (event) {
            event.preventDefault();
            const selectedRange = this.dataset.period || this.textContent.trim();
            const timeButton = document.getElementById("time");
            const iconHTML = timeButton.querySelector("svg").outerHTML;
            timeButton.innerHTML = `${iconHTML} ${selectedRange}`;
            loadAnalysis(selectedRange);
        });
    });

    loadAnalysis("Yearly");
});
