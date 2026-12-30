import { ListController } from "@web/views/list/list_controller";
import { listView } from "@web/views/list/list_view";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { KeepLast } from "@web/core/utils/concurrency";
import { onWillStart, proxy } from "@odoo/owl";

const REPORTS = {
    "appointment.cancellation_rate_report.line": {
        wizardModel: "appointment.cancellation_rate_report",
        provider: "get_cancellation_rate_data",
        grouping: true,
        kpiFields: ["cancelled_count", "total_count", "rate_display"],
        kpiLabels: ["Cancelled Bookings", "Eligible Bookings", "Cancellation Rate"],
        headlineLabel: "Cancelled Bookings",
    },
    "appointment.staff_utilization_report.line": {
        wizardModel: "appointment.staff_utilization_report",
        provider: "get_staff_utilization_data",
        grouping: false,
        kpiFields: ["booked_minutes_total", "available_minutes_total", "rate_display"],
        kpiLabels: ["Booked Minutes", "Available Minutes", "Utilization"],
        headlineLabel: "Booked Appointments",
    },
};

export class KnkReportListController extends ListController {
    static template = "knk.KnkReportListView";

    setup() {
        super.setup();
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.notification = useService("notification");
        this.keepLast = new KeepLast();
        this.reportConfig = REPORTS[this.props.resModel] || null;
        this.state = proxy({
            filters: {
                date_from: "",
                date_to: "",
                business_id: "",
                staff_id: "",
                service_id: "",
                grouping: "day",
            },
            kpis: null,
            wizardId: null,
            businesses: [],
            staffs: [],
            services: [],
            loading: false,
            error: null,
        });
        onWillStart(async () => {
            // View-switch return (Graph/Pivot -> List): the active run
            // lives in the restored model state domain first; only if
            // absent fall back to the action props domain. A new run
            // is created only when neither contains a wizard_id.
            const existingRunId =
                this._wizardIdFromDomain(
                    this.props.state?.modelState?.config?.domain) ||
                this._wizardIdFromDomain(this.props.domain);
            if (existingRunId) {
                await this._loadExistingRun(existingRunId);
            } else if (this.reportConfig) {
                await this._applyFilters({}, { initial: true });
            }
        });
    }

    _wizardIdFromDomain(domain) {
        const flat = [];
        const walk = (node) => {
            if (Array.isArray(node)) {
                if (node.length === 3 && typeof node[0] === "string" &&
                        !["&", "|", "!"].includes(node[0])) {
                    flat.push(node);
                } else {
                    node.forEach(walk);
                }
            }
        };
        walk(domain || []);
        const leaf = flat.find((l) => l[0] === "wizard_id" && l[1] === "=");
        if (!leaf) {
            return null;
        }
        const runId = Number(leaf[2]);
        return Number.isFinite(runId) && runId > 0 ? runId : null;
    }

    async _loadExistingRun(wizardId) {
        const cfg = this.reportConfig;
        try {
            const [wizard] = await this.orm.read(
                cfg.wizardModel,
                [wizardId],
                [
                    "date_from", "date_to", "business_id", "staff_id",
                    "service_id", ...(cfg.grouping ? ["grouping"] : []),
                    ...cfg.kpiFields,
                ]
            );
            if (!wizard) {
                throw new Error("run_missing");
            }
            this.state.wizardId = wizardId;
            this.state.filters = {
                date_from: wizard.date_from || "",
                date_to: wizard.date_to || "",
                business_id: wizard.business_id ? wizard.business_id[0] : "",
                staff_id: wizard.staff_id ? wizard.staff_id[0] : "",
                service_id: wizard.service_id ? wizard.service_id[0] : "",
                grouping: wizard.grouping || "day",
            };
            this.state.kpis = this._kpisFromWizard(cfg, wizard);
            await this._loadOptions();
        } catch (e) {
            this.state.error =
                "This report run no longer exists. Please apply filters to generate a new report.";
        }
    }

    _kpisFromWizard(cfg, wizard) {
        const values = cfg.kpiFields.map((f) => wizard[f]);
        return {
            labels: cfg.kpiLabels,
            values,
            rateDisplay: wizard.rate_display || "—",
        };
    }

    async _loadOptions() {
        const [businesses, staffs, services] = await Promise.all([
            this.orm.searchRead("appointment.business", [], ["display_name"], { order: "id" }),
            this.orm.searchRead("appointment.staff", [], ["display_name", "business_id"], { order: "id" }),
            this.orm.searchRead("appointment.service", [], ["display_name", "business_id"], { order: "id" }),
        ]);
        this.state.businesses = businesses;
        this.state.staffs = staffs;
        this.state.services = services;
    }

    async _applyFilters(overrides = {}, { initial = false } = {}) {
        const cfg = this.reportConfig;
        if (!cfg) {
            return;
        }
        this.state.loading = true;
        this.state.error = null;
        const filters = { ...this.state.filters, ...overrides };
        const payload = {};
        if (filters.date_from) {
            payload.date_from = filters.date_from;
        }
        if (filters.date_to) {
            payload.date_to = filters.date_to;
        }
        for (const key of ["business_id", "staff_id", "service_id"]) {
            if (filters[key]) {
                payload[key] = Number(filters[key]);
            }
        }
        if (cfg.grouping) {
            payload.grouping = filters.grouping || "day";
        }
        try {
            const data = await this.keepLast.add(
                this.orm.call(cfg.wizardModel, cfg.provider, [], {
                    filters: payload,
                })
            );
            this.state.wizardId = data.wizard_id;
            this.state.kpis = {
                labels: cfg.kpiLabels,
                values: cfg.kpiFields.map((f) => {
                    if (f === "cancelled_count") return data.kpis.cancelled;
                    if (f === "total_count") return data.kpis.total;
                    if (f === "booked_minutes_total") return data.kpis.booked;
                    if (f === "available_minutes_total") return data.kpis.available;
                    if (f === "rate_display") return data.kpis.rate_display;
                    return null;
                }),
                rateDisplay: data.kpis.rate_display,
            };
            this.state.businesses = data.businesses || [];
            this.state.staffs = data.staffs || [];
            this.state.services = data.services || [];
            this.state.filters = {
                ...filters,
                date_from: data.filters.date_from || "",
                date_to: data.filters.date_to || "",
                business_id: data.filters.business_id || "",
                staff_id: data.filters.staff_id || "",
                service_id: data.filters.service_id || "",
                grouping: data.filters.grouping || filters.grouping || "day",
            };
            if (initial) {
                // Direct-open fallback (menu path uses the server
                // action, which already returns the wizard domain):
                // load the new run into the current model only.
                await this.model.load({
                    domain: [["wizard_id", "=", data.wizard_id]],
                });
            } else {
                // Synchronize the *action* domain (not just model
                // state): view switching rebuilds props from
                // action.domain, so Graph/Pivot/List must all open
                // through the returned lines action for this run.
                const linesAction = await this.orm.call(
                    cfg.wizardModel,
                    "action_open_lines",
                    [[data.wizard_id]]
                );
                await this.actionService.doAction(linesAction);
            }
        } catch (error) {
            this.state.error =
                error.data?.message || error.message ||
                "Report generation failed.";
            if (!initial) {
                this.notification.add(this.state.error, { type: "danger" });
            }
        } finally {
            this.state.loading = false;
        }
    }

    onFilterChange(ev) {
        const key = ev.currentTarget.dataset.filter;
        this.state.filters[key] = ev.currentTarget.value || "";
    }

    async onApplyFilters() {
        await this._applyFilters({}, {});
    }

    async onHeadlineDrillDown() {
        if (!this.state.wizardId) {
            return;
        }
        try {
            const action = await this.orm.call(
                this.reportConfig.wizardModel,
                "action_open_bookings",
                [[this.state.wizardId]]
            );
            await this.actionService.doAction(action);
        } catch (error) {
            this.notification.add(
                error.data?.message || error.message ||
                    "Drill-down failed.",
                { type: "danger" }
            );
        }
    }

    async onOpenLines(kind) {
        if (!this.state.wizardId) {
            return;
        }
        try {
            const action = await this.orm.call(
                this.reportConfig.wizardModel,
                "action_open_lines",
                [[this.state.wizardId]]
            );
            if (kind === "pivot") {
                action.view_mode = "pivot";
                action.view_id = action.views[1][0];
            } else if (kind === "graph") {
                action.view_mode = "graph";
                action.view_id = action.views[0][0];
            } else {
                action.view_mode = "list";
                action.view_id = action.views[2][0];
            }
            await this.actionService.doAction(action);
        } catch (error) {
            this.notification.add(
                error.data?.message || error.message ||
                    "Could not open report lines.",
                { type: "danger" }
            );
        }
    }

    get canHeadlineDrill() {
        return Boolean(
            this.state.wizardId && this.state.kpis &&
            this.state.kpis.values[0] > 0
        );
    }
}

export const knkReportListView = {
    ...listView,
    Controller: KnkReportListController,
};

registry.category("views").add("knk_report_list", knkReportListView);
