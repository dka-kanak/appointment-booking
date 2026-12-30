import { Component, t, useProps } from "@odoo/owl";

export class DashboardKpiCard extends Component {
    static template = "knk_appointment_booking.DashboardKpiCard";
    props = useProps({
        label: t.string(),
        value: t.any(),
        icon: t.string().optional("fa-circle-o"),
        tone: t.string().optional("primary"),
        isText: t.boolean().optional(false),
        note: t.string().optional(""),
        onClick: t.function().optional(() => {}),
    });
}