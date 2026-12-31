import { Component, computed, onWillStart, proxy, useProps } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { KeepLast } from "@web/core/utils/concurrency";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";
import { formatDate, formatDateTime } from "@web/views/fields/formatters";
import { DashboardKpiCard } from "./components/dashboard_kpi_card";
import { DashboardChart } from "./components/dashboard_chart";
import { DashboardRecentAppointments } from "./components/dashboard_recent_appointments";

const EMPTY_DATA = {
    filters: {
        range: "today",
        date_from: false,
        date_to: false,
        business_id: null,
        selected_range_label: "Today",
    },
    available_ranges: [
        { key: "today", label: "Today" },
        { key: "yesterday", label: "Yesterday" },
        { key: "last_7_days", label: "Last 7 Days" },
        { key: "last_30_days", label: "Last 30 Days" },
        { key: "this_month", label: "This Month" },
        { key: "custom", label: "Custom Date Range" },
    ],
    businesses: [],
    selected_business_id: null,
    kpis: {
        total: 0,
        confirmed: 0,
        pending: 0,
        completed: 0,
        cancelled: 0,
        upcoming: 0,
        customers: 0,
    },
    booking_value: [],
    recorded_paid_value: [],
    financial_note: "",
    charts: { by_day: [], by_service: [], by_staff: [], status: [] },
    recent_appointments: [],
    recent_limit: 50,
    scope: { business_count: 0, timezone: "Business-local", today_utc: false },
    navigation: [],
};

export class AppointmentDashboard extends Component {
    static template = "knk_appointment_booking.Dashboard";
    static components = {
        DashboardKpiCard,
        DashboardChart,
        DashboardRecentAppointments,
    };

    props = useProps(standardActionServiceProps);

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.keepLast = new KeepLast();
        this.state = proxy({
            data: EMPTY_DATA,
            initialLoading: true,
            refreshing: false,
            error: null,
            refreshFailed: false,
            selectedRange: "today",
            selectedBusinessId: null,
            customStart: "",
            customEnd: "",
        });
        this.errorMessage = () => {
            const error = this.state.error;
            if (!error) {
                return "";
            }
            return error.message || error.data?.message || "Dashboard data could not be loaded.";
        };
        this.isUnauthorized = () =>
            Boolean(this.state.error && (
                this.state.error.name === "AccessError" ||
                this.state.error.data?.name === "AccessError" ||
                String(this.state.error.message || "").includes("AccessError")
            ));
        this.showEmpty = () => {
            const kpis = this.state.data.kpis || {};
            return !this.state.initialLoading && !this.state.error &&
                !this.state.refreshing && Number(kpis.total || 0) === 0;
        };

        onWillStart(() => this.loadDashboard({ silent: false }));
    }

    get stateData() {
        return this.state;
    }

    get data() {
        return this.state.data || EMPTY_DATA;
    }

    get kpis() {
        return this.data.kpis || EMPTY_DATA.kpis;
    }

    get bookingValueText() {
        const values = this.data.booking_value || [];
        return values.length ? values.map((value) => value.formatted).join(" · ") : "—";
    }

    get paidValueText() {
        const values = this.data.recorded_paid_value || [];
        return values.length ? values.map((value) => value.formatted).join(" · ") : "—";
    }

    get selectedRangeLabel() {
        return this.data.filters?.selected_range_label || "Today";
    }

    get businessCountLabel() {
        const count = this.data.scope?.business_count || 0;
        return count === 1 ? "1 business in scope" : `${count} businesses in scope`;
    }

    get hasCustomRange() {
        return this.state.selectedRange === "custom";
    }

    get canApplyDashboard() {
        if (this.state.refreshing) {
            return false;
        }
        if (this.hasCustomRange) {
            return Boolean(this.state.customStart && this.state.customEnd);
        }
        return true;
    }

    async loadDashboard({ silent = false } = {}) {
        if (!silent) {
            this.state.refreshing = !this.state.initialLoading;
        }
        this.state.error = null;
        this.state.refreshFailed = false;
        const filters = {
            range: this.state.selectedRange || "today",
            business_id: this.state.selectedBusinessId || null,
        };
        if (filters.range === "custom") {
            filters.date_from = this.state.customStart;
            filters.date_to = this.state.customEnd;
        }
        try {
            const data = await this.keepLast.add(
                this.orm.call(
                    "appointment.dashboard",
                    "get_dashboard_data",
                    [],
                    { filters }
                )
            );
            this.state.data = data;
            this.state.selectedRange = data.filters?.range || this.state.selectedRange;
            this.state.customStart = data.filters?.date_from || this.state.customStart;
            this.state.customEnd = data.filters?.date_to || this.state.customEnd;
            if (!data.filters?.business_id) {
                this.state.selectedBusinessId = null;
            }
            this.state.initialLoading = false;
            this.state.refreshing = false;
            this.state.refreshFailed = false;
        } catch (error) {
            this.state.initialLoading = false;
            this.state.refreshing = false;
            this.state.error = error;
            if (this.state.data && (this.state.data.kpis?.total || this.state.data.kpis?.customers)) {
                this.state.refreshFailed = true;
                this.notification.add(
                    error.message || error.data?.message ||
                        "Dashboard refresh failed. Showing the last loaded data.",
                    { type: "warning" }
                );
            } else {
                this.notification.add(
                    error.message || error.data?.message || "Dashboard could not be loaded.",
                    { type: "danger" }
                );
            }
        }
    }

    onRangeChange(ev) {
        const value = ev.currentTarget.value;
        this.state.selectedRange = value;
        this.state.error = null;
        this.state.refreshFailed = false;
        if (value !== "custom") {
            this.state.customStart = "";
            this.state.customEnd = "";
        }
        this.loadDashboard();
    }

    onBusinessChange(ev) {
        const raw = ev.currentTarget.value;
        this.state.selectedBusinessId = raw ? Number(raw) : null;
        this.loadDashboard();
    }

    onCustomStart(ev) {
        this.state.customStart = ev.currentTarget.value;
    }

    onCustomEnd(ev) {
        this.state.customEnd = ev.currentTarget.value;
    }

    onApplyCustomRange() {
        if (this.canApplyDashboard) {
            this.loadDashboard();
        }
    }

    onRefresh() {
        if (!this.state.refreshing && !this.state.initialLoading) {
            this.loadDashboard();
        }
    }

    retry() {
        this.loadDashboard();
    }

    async navigateTo(xmlid) {
        try {
            await this.action.doAction(xmlid);
        } catch (error) {
            this.notification.add(
                error.message || "Navigation action is unavailable.",
                { type: "warning" }
            );
        }
    }

    openAppointments() {
        return this.navigateTo("knk_appointment_booking.appointment_booking_action");
    }

    openCalendar() {
        return this.navigateTo("knk_appointment_booking.appointment_booking_calendar_action");
    }

    openServices() {
        return this.navigateTo("knk_appointment_booking.appointment_service_action");
    }

    openStaff() {
        return this.navigateTo("knk_appointment_booking.appointment_staff_action");
    }

    openReports() {
        return this.navigateTo("knk_appointment_booking.appointment_reports_action");
    }

    openBooking(bookingId) {
        return this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "appointment.booking",
            res_id: bookingId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    async _executeRowObjectAction(bookingId, methodName, successMessage) {
        try {
            await this.orm.call("appointment.booking", methodName, [[bookingId]]);
            this.notification.add(successMessage, { type: "success" });
            await this.loadDashboard();
        } catch (error) {
            this.notification.add(
                error.data?.message || error.message || _t("Action could not be completed."),
                { type: "danger" }
            );
            await this.loadDashboard();
        }
    }

    async _openRowWizardAction(bookingId, methodName) {
        try {
            const action = await this.orm.call("appointment.booking", methodName, [[bookingId]]);
            if (action) {
                await this.action.doAction(action, {
                    onClose: () => this.loadDashboard(),
                });
            }
        } catch (error) {
            this.notification.add(
                error.data?.message || error.message || _t("Action could not be opened."),
                { type: "danger" }
            );
            await this.loadDashboard();
        }
    }

    runRowAction(actionName, row) {
        if (!row || !row.id || !actionName) {
            return;
        }
        const actions = row.actions || {};
        if (actionName === "view") {
            return this.openBooking(row.id);
        }
        if (actionName === "confirm" && actions.can_confirm) {
            return this._executeRowObjectAction(
                row.id,
                "action_confirm_booking",
                _t("Appointment confirmed.")
            );
        }
        if (actionName === "reject" && actions.can_reject) {
            return this._openRowWizardAction(row.id, "action_open_reject_wizard");
        }
        if (actionName === "check_in" && actions.can_check_in) {
            return this._executeRowObjectAction(
                row.id,
                "action_check_in_booking",
                _t("Appointment checked in.")
            );
        }
        if (actionName === "start" && actions.can_start) {
            return this._executeRowObjectAction(
                row.id,
                "action_start_booking",
                _t("Appointment started.")
            );
        }
        if (actionName === "complete" && actions.can_complete) {
            return this._executeRowObjectAction(
                row.id,
                "action_complete_booking",
                _t("Appointment marked as completed.")
            );
        }
        if (actionName === "reschedule" && actions.can_reschedule) {
            return this._openRowWizardAction(row.id, "action_open_reschedule_wizard");
        }
        if (actionName === "cancel" && actions.can_cancel) {
            return this._openRowWizardAction(row.id, "action_open_cancel_wizard");
        }
        if (actionName === "mark_paid" && actions.can_mark_paid) {
            this.dialog.add(ConfirmationDialog, {
                title: _t("Mark as Paid"),
                body: _t("Have you received the payment?"),
                confirmLabel: _t("Mark as Paid"),
                confirm: () =>
                    this._executeRowObjectAction(
                        row.id,
                        "action_mark_as_paid",
                        _t("Payment confirmed as received.")
                    ),
                cancel: () => {},
            });
        }
    }

    formatBookingDateTime(value) {
        if (!value) {
            return "—";
        }
        try {
            return formatDateTime(value, { numeric: true });
        } catch {
            return value;
        }
    }

    formatBookingDate(value) {
        if (!value) {
            return "—";
        }
        try {
            return formatDate(value, { numeric: true });
        } catch {
            return value;
        }
    }
}

registry.category("actions").add(
    "knk_appointment_booking.dashboard",
    AppointmentDashboard
);
registry.category("actions").add(
    "knk_appointment_booking.dashboard_action",
    AppointmentDashboard
);
