import { Component, onWillStart, t, useProps } from "@odoo/owl";
import { useChart } from "@web/core/utils/chart_hook";
import { loadJS } from "@web/core/assets";

const PALETTE = [
    "#714B67", "#017E84", "#875A7B", "#D9822B", "#28A745",
    "#6C757D", "#B52A2A", "#5B7F95", "#8A6D3B", "#3F7CAC",
];

export class DashboardChart extends Component {
    static template = "knk_appointment_booking.DashboardChart";
    props = useProps({
        title: t.string(),
        rows: t.array(),
        type: t.string(),
        color: t.string(),
        labelKey: t.string(),
        valueKey: t.string(),
    });

    chart = useChart(() => this.getConfig());

    setup() {
        onWillStart(async () => {
            // Ensure Chart.js is loaded before the chart is rendered. useChart
            // only kicks off the load without awaiting it, which races across
            // multiple chart components mounted at once.
            await loadJS("/web/static/lib/Chart/Chart.js");
        });
    }

    get rows() {
        return (this.props.rows || []).filter((row) => Number(row[this.valueKey] || 0) > 0);
    }

    get labelKey() {
        return this.props.labelKey || "name";
    }

    get valueKey() {
        return this.props.valueKey || "count";
    }

    get hasData() {
        return this.rows.length > 0;
    }

    getConfig() {
        const labels = this.rows.map((row) => String(row[this.labelKey] || ""));
        const values = this.rows.map((row) => Number(row[this.valueKey] || 0));
        const isDoughnut = this.props.type === "doughnut";
        return {
            type: this.props.type || "bar",
            data: {
                labels,
                datasets: [{
                    label: this.props.title,
                    data: values,
                    backgroundColor: isDoughnut
                        ? labels.map((_, index) => PALETTE[index % PALETTE.length])
                        : this.props.color || "#714B67",
                    borderColor: isDoughnut ? "#ffffff" : this.props.color || "#714B67",
                    borderWidth: isDoughnut ? 2 : 0,
                    borderRadius: isDoughnut ? 0 : 4,
                    maxBarThickness: 36,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: {
                        display: isDoughnut,
                        position: "bottom",
                        labels: { boxWidth: 12, padding: 12 },
                    },
                    tooltip: { enabled: true },
                },
                scales: isDoughnut ? {} : {
                    x: {
                        grid: { display: false },
                        ticks: { maxRotation: 45, minRotation: 0, autoSkip: true },
                    },
                    y: {
                        beginAtZero: true,
                        ticks: { precision: 0 },
                        grid: { color: "rgba(0, 0, 0, 0.06)" },
                    },
                },
            },
        };
    }
}
