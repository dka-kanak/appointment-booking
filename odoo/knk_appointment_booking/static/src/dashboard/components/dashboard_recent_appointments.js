import { Component, t, useProps } from "@odoo/owl";

export class DashboardRecentAppointments extends Component {
    static template = "knk_appointment_booking.DashboardRecentAppointments";
    props = useProps({
        rows: t.array(),
        onOpen: t.function(),
        onAction: t.function().optional(() => {}),
        formatDate: t.function(),
        formatDateTime: t.function(),
        onViewAll: t.function(),
    });

    get rows() {
        return this.props.rows || [];
    }

    statusLabel(value) {
        const labels = {
            draft: "Draft",
            pending_confirmation: "Pending Confirmation",
            pending_payment: "Pending Payment",
            confirmed: "Confirmed",
            checked_in: "Checked In",
            in_progress: "In Progress",
            completed: "Completed",
            cancelled: "Cancelled",
            no_show: "No Show",
            rejected: "Rejected",
        };
        return labels[value] || value || "—";
    }

    paymentLabel(value) {
        const labels = {
            unpaid: "Unpaid",
            pending: "Pending",
            paid: "Paid",
            failed: "Failed",
            partially_paid: "Partially Paid",
            refunded: "Refunded",
        };
        return labels[value] || value || "—";
    }

    paymentOptionLabel(value) {
        if (!value) {
            return "—";
        }
        return value === "pay_at_business" ? "Pay at Business" : "Online Payment";
    }

    statusClass(value) {
        if (["cancelled", "rejected", "no_show"].includes(value)) {
            return "o_dashboard_badge_danger";
        }
        if (value === "completed") {
            return "o_dashboard_badge_info";
        }
        if (value === "confirmed") {
            return "o_dashboard_badge_success";
        }
        if (["pending_confirmation", "pending_payment"].includes(value)) {
            return "o_dashboard_badge_warning";
        }
        return "o_dashboard_badge_muted";
    }

    paymentClass(value) {
        if (value === "paid") {
            return "o_dashboard_badge_success";
        }
        if (value === "unpaid") {
            return "o_dashboard_badge_warning";
        }
        if (["failed", "refunded"].includes(value)) {
            return "o_dashboard_badge_danger";
        }
        return "o_dashboard_badge_muted";
    }

    openRow(row) {
        if (this.props.onOpen && row.id) {
            this.props.onOpen(row.id);
        }
    }

    rowActions(row) {
        return row?.actions || {};
    }

    triggerAction(actionName, row) {
        if (this.props.onAction && row && row.id) {
            this.props.onAction(actionName, row);
        }
    }
}