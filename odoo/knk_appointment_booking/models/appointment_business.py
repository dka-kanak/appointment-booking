# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import SUPERUSER_ID, api, fields, models, _
from odoo.addons.base.models.res_partner import _tz_get
from odoo.exceptions import ValidationError

from ..services.appointment_geo import is_valid_lat_lng, is_valid_latitude, is_valid_longitude


class AppointmentBusiness(models.Model):
    """Business profile and its booking configuration (PRD §4.2, §11.1).

    Multi-business design (PRD §12): businesses live in one shared
    database and are isolated by Odoo 20 ``ir.access`` permissions
    based on an explicit ``manager_user_ids`` assignment
    (see ``security/ir.access.csv``).
    Internal users without an assignment get no access to a business.

    Deferred fields (documented, not faked):
    - ``category_id``: no business-category model exists yet in this
      module; reintroduce it with the service/category step.

    Deletion policy (Step 8B, extended in Step 9B): Appointment Managers
    cannot unlink Businesses, Services, Service Categories, Staff or
    Questions (archive via ``active`` instead; enforced by ``ir.access``
    operation ``cru``); System Administrators retain unrestricted
    unlink. Booking references use restrictive deletion so a historical
    booking always protects the records it depends on.
    """
    _name = 'appointment.business'
    _description = 'Appointment Business'
    _order = 'name, id'
    # Step 4C/R1: opt in to automatic company-consistency checks so
    # _check_company() runs on create/write for every field marked
    # check_company=True (partner_id, company_id, working_schedule_id).
    # Without this flag those field attributes only drive view domains.
    _check_company_auto = True

    # --- Basic profile (PRD §11.1) -------------------------------------
    name = fields.Char(required=True)
    logo = fields.Image("Logo")
    cover_image = fields.Image("Cover Image")
    description = fields.Text()
    # category_id deferred: see class docstring.
    partner_id = fields.Many2one(
        'res.partner', string='Business Partner', ondelete='set null',
        check_company=True,
        help="Optional partner record representing this business.")
    # No check_company=True here: this field *is* the company reference;
    # check_company on it generates an invalid res.company domain.
    company_id = fields.Many2one(
        'res.company', required=True, default=lambda self: self.env.company)
    # F4: these are users holding actual Appointment Booking Manager
    # permissions (group_appointment_manager), not general viewers.
    # Server-side enforcement lives in _check_manager_user_ids / write()
    # below; the domain is only a form convenience.
    manager_user_ids = fields.Many2many(
        'res.users', string='Business Managers',
        domain="[('share', '=', False)]",
        help="Internal users with Appointment Booking Manager permissions "
             "assigned to manage this business (PRD §13.2). Every assigned "
             "user must hold the Appointment Booking Manager group; access "
             "is granted only through this explicit assignment.")
    # Step 6B/H1: read-only assignment, separate from managers. Holders
    # get read access to this business and its catalogue (ir.access
    # 'r' rows) but never count as managers and gain no write rights.
    # Managers need not be listed here (Manager implies User).
    user_user_ids = fields.Many2many(
        'res.users', string='Read-Only Users',
        relation='knk_appointment_business_reader_rel',
        domain="[('share', '=', False)]",
        help="Internal users with Appointment Booking User permissions "
             "who may read this business and its catalogue. Readers are "
             "not managers: they cannot create, write or unlink, and do "
             "not count towards the minimum-manager requirement.")

    # --- Contact details (PRD §4.2) ------------------------------------
    phone = fields.Char()
    email = fields.Char()
    whatsapp_number = fields.Char()

    # --- Address (PRD §4.2) --------------------------------------------
    address = fields.Text()
    city = fields.Char()
    state_id = fields.Many2one('res.country.state', string='State')
    country_id = fields.Many2one(
        'res.country', string='Country',
        default=lambda self: self.env.company.country_id)
    google_maps_url = fields.Char(string='Google Maps Location URL')

    # --- Verified coordinates (Stage Category-UI-B, Batch 4) -----------
    # Maintained manually by an authorized business administrator.
    # Coordinates are never inferred from city names or Google Maps URLs.
    # Both latitude and longitude must be set together for a usable point;
    # `coordinates_verified` marks a point as entered/confirmed by the
    # administrator. Only verified points are used for GPS nearby results;
    # businesses without a verified point never appear in distance results.
    latitude = fields.Float(
        string='Latitude', digits=(10, 7),
        help='Geographic latitude in decimal degrees (-90 to 90). ')
    longitude = fields.Float(
        string='Longitude', digits=(10, 7),
        help='Geographic longitude in decimal degrees (-180 to 180). ')
    coordinates_verified = fields.Boolean(
        string='Coordinates Verified', default=False,
        help='Set by an administrator when latitude/longitude have been '
             'checked against the real business location.')

    def _has_verified_coordinates(self):
        """True when this business has a valid, verified lat/lng point."""
        self.ensure_one()
        return bool(
            self.coordinates_verified
            and is_valid_lat_lng(self.latitude, self.longitude))

    # --- Business configuration (PRD §4.2, §11.1) ----------------------
    timezone = fields.Selection(
        _tz_get, default=lambda self: self.env.company.tz or 'UTC')
    # Currency consistency (Step 4B/F3 review): res.currency records are
    # global (company_id exists only on rates), so no check_company here;
    # consistency is via the selected currency's rates per company.
    currency_id = fields.Many2one(
        'res.currency', required=True,
        default=lambda self: self.env.company.currency_id)
    working_schedule_id = fields.Many2one(
        'resource.calendar', string='Working Schedule',
        ondelete='set null', check_company=True,
        help="Existing resource calendar defining regular working hours.")
    booking_enabled = fields.Boolean(default=True)
    # Unit note: the PRD names these fields without units. The units
    # below (days / minutes) are implementation proposals recorded in
    # the Step 4 report; adjust centrally here if approval differs.
    advance_booking_limit = fields.Integer(
        default=30,
        help="Maximum number of days in advance a booking can be made (proposal).")
    minimum_booking_notice = fields.Integer(
        default=0,
        help="Minimum notice required before an appointment, in minutes (proposal).")
    default_buffer = fields.Integer(
        default=0,
        help="Default buffer time around appointments, in minutes (proposal).")
    confirmation_mode = fields.Selection(
        [('auto', 'Automatic'), ('manual', 'Manual')],
        default='manual',
        help="Whether bookings are auto-confirmed or need manual confirmation. "
             "Selection values are an implementation proposal (PRD does not enumerate them).")
    cancellation_policy = fields.Text()
    reschedule_policy = fields.Text()
    booking_instructions = fields.Text()
    terms_and_conditions = fields.Text()
    privacy_policy = fields.Text()
    active = fields.Boolean(default=True)

    # --- Payment configuration (PRD §9, Group B) -----------------------
    # Pay at Business is enabled by default; Online Payment is disabled by
    # default until Razorpay configuration and Test Mode verification.
    # Configuration is per-business and isolated; no shared platform
    # merchant account. No Razorpay credentials or secrets are stored
    # here in Group B (provider integration belongs to Group D/E).
    payment_pay_at_business_enabled = fields.Boolean(
        string='Pay at Business Enabled', default=True,
        help='Customers may book with pay-at-business (no online payment).')
    payment_online_enabled = fields.Boolean(
        string='Online Payment (Razorpay) Enabled', default=False,
        help='Customers may pay 100% online through Razorpay. Disabled by '
             'default until Razorpay configuration and Test Mode '
             'verification are complete.')

    _PAYMENT_OPTION_ORDER = (
        ('online', 'Pay online'),
        ('pay_at_business', 'Pay at business'),
    )

    def _is_razorpay_configured(self):
        """Whether this business has a valid Razorpay configuration.

        The approved per-business Razorpay configuration/credential
        mechanism belongs to the separate payment integration and does not
        exist in this core module. Fail closed: never assume a business is
        configured. The approved payment integration must override this
        predicate with its authoritative business-specific check.
        """
        self.ensure_one()
        return False

    def _is_razorpay_test_mode_verified(self):
        """Whether this business completed the required Test Mode check.

        No approved Test Mode verification mechanism exists in this core
        module yet. Fail closed; the approved payment integration must
        override this predicate with evidence-backed verification state.
        """
        self.ensure_one()
        return False

    def _is_online_payment_ready(self):
        """Whether Online Payment prerequisites are fully satisfied.

        Online Payment is available only when the business has enabled it
        AND both approved prerequisites hold (valid business Razorpay
        configuration and required Test Mode verification). Both
        prerequisites fail closed until an approved mechanism exists.
        """
        self.ensure_one()
        return bool(
            self._is_razorpay_configured()
            and self._is_razorpay_test_mode_verified())

    def _get_effective_payment_options(self, service=None):
        """Return the ordered customer-facing effective payment options.

        The frozen contract exposes exactly two options in order: Online
        Payment then Pay at Business, each as
        ``{code, label, available}``. Availability is derived server-side
        from business configuration (and, when supplied, any approved
        service-level restriction; none exists in the active contract).
        Legacy ``advance_payment_type`` is not a payability or option gate.
        No credentials, merchant identifiers or verification internals are
        exposed.
        """
        self.ensure_one()
        service_allowed = None
        if service is not None:
            if (getattr(service, '_name', None) == 'appointment.service'
                    and len(service) == 1
                    and service.exists()
                    and service.business_id == self):
                service_allowed = service._get_allowed_payment_option_codes()
            else:
                service_allowed = set()
        online_available = bool(
            self.payment_online_enabled
            and self._is_online_payment_ready()
            and (service_allowed is None or 'online' in service_allowed))
        pay_at_business_available = bool(
            self.payment_pay_at_business_enabled
            and (service_allowed is None
                 or 'pay_at_business' in service_allowed))
        availability = {
            'online': online_available,
            'pay_at_business': pay_at_business_available,
        }
        return [
            {
                'code': code,
                'label': label,
                'available': availability[code],
            }
            for code, label in self._PAYMENT_OPTION_ORDER
        ]

    def _get_available_payment_option_codes(self, service=None):
        """Return the set of currently available payment option codes."""
        self.ensure_one()
        return {
            item['code']
            for item in self._get_effective_payment_options(service=service)
            if item['available']
        }

    @api.constrains('latitude', 'longitude', 'coordinates_verified')
    def _check_coordinates(self):
        """Coordinates must be finite values inside geographic bounds.

        Storage semantics (Odoo Float fields have no NULL; unset = 0.0):

        * Unverified, lat=0 and lng=0 -> the default "unset" state. Allowed;
          never GPS-eligible.
        * Verified, lat=0 and lng=0 -> a real point (Gulf of Guinea). Allowed
          and GPS-eligible.
        * Verified, lat=18.5, lng=0.0 -> 0.0 is a valid longitude (the
          Greenwich meridian). Allowed and GPS-eligible. It is NOT rejected
          as an omitted pair.
        * Unverified partial values (e.g. lat=18.5, lng=0.0) -> stored, but
          never GPS-eligible because _has_verified_coordinates() requires
          coordinates_verified=True.

        The storage layer cannot tell an omitted longitude from an explicit
        0.0, so no pair-completeness rule is enforced beyond the verified
        flag. Changing that would need a nullable-field redesign (out of
        scope)."""
        for business in self:
            lat = business.latitude
            lng = business.longitude
            # Odoo stores unset float fields as 0.0; treat the pair as
            # 'unset' only when both are zero AND not verified (0/0 is a
            # real point in the Gulf of Guinea, so a verified point may use it).
            has_lat = lat not in (0.0, None, False)
            has_lng = lng not in (0.0, None, False)
            if has_lat or has_lng or business.coordinates_verified:
                if not is_valid_latitude(lat):
                    raise ValidationError(_(
                        "Latitude must be a finite number between -90 and 90."))
                if not is_valid_longitude(lng):
                    raise ValidationError(_(
                        "Longitude must be a finite number between -180 and 180."))
                if business.coordinates_verified and not is_valid_lat_lng(lat, lng):
                    raise ValidationError(_(
                        "Verified coordinates require a valid latitude and longitude."))

    @api.constrains('state_id', 'country_id')
    def _check_state_country(self):
        for business in self:
            if business.state_id and business.country_id \
                    and business.state_id.country_id != business.country_id:
                raise ValidationError(_(
                    "The state must belong to the selected country."))

    # --- Assignment / company hardening (Step 4B: F2, F3) --------------
    def _is_system_admin(self):
        """Whether the current user is a System Administrator.

        System Administrators (base.group_system, incl. the superuser)
        may manage assignments of any business, recover orphaned
        businesses (no managers), and change ``company_id``.
        """
        if self.env.uid == SUPERUSER_ID:
            return True
        return self.env.user.has_group('base.group_system')

    @api.constrains('manager_user_ids')
    def _check_manager_user_ids(self):
        """Every assigned user must be an internal Appointment Booking
        Manager. Enforced server-side for *all* writers (form, ORM and
        RPC alike); the field domain alone is not security.

        Note (Step 4C/R6): validity is checked when the assignment
        changes. Later changes to a user's own groups are not
        automatically propagated to existing business assignments.
        """
        manager_group = self.env.ref(
            'knk_appointment_booking.group_appointment_manager',
            raise_if_not_found=False)
        if not manager_group:
            # Step 4C/R5: never silently skip membership validation.
            raise ValidationError(_(
                "The Appointment Booking Manager security group is "
                "unavailable; manager assignments cannot be validated."))
        for business in self:
            for user in business.manager_user_ids:
                if user.share:
                    raise ValidationError(_(
                        "Only internal users can be assigned as business managers. "
                        "%s is a portal/share user.", user.name))
                if manager_group not in user.all_group_ids:
                    raise ValidationError(_(
                        "Assigned managers must belong to the Appointment "
                        "Booking Manager group. %s does not.", user.name))

    @api.constrains('user_user_ids')
    def _check_user_user_ids(self):
        """Every reader must be an internal Appointment Booking User
        (Step 6B/H1). Managers satisfy this via implication but need
        not be listed separately as readers."""
        user_group = self.env.ref(
            'knk_appointment_booking.group_appointment_user',
            raise_if_not_found=False)
        if not user_group:
            raise ValidationError(_(
                "The Appointment Booking User security group is "
                "unavailable; reader assignments cannot be validated."))
        for business in self:
            for user in business.user_user_ids:
                if user.share:
                    raise ValidationError(_(
                        "Only internal users can be assigned as read-only "
                        "users. %s is a portal/share user.", user.name))
                if user_group not in user.all_group_ids:
                    raise ValidationError(_(
                        "Assigned readers must belong to the Appointment "
                        "Booking User group. %s does not.", user.name))

    @staticmethod
    def _apply_m2m_commands(current_ids, commands):
        """Compute the resulting id set of an m2m assignment value.

        Supports the value forms Odoo 20 accepts for Many2many writes:
        command tuples/lists (applied sequentially, mirroring core
        semantics), plain ID lists (replace-all), dict-form create
        commands, and res.users recordsets. Malformed or unsupported
        input raises ValidationError intentionally (fail closed)
        instead of leaking a TypeError/KeyError.
        """
        if commands is False or commands is None:
            return set(current_ids)
        # Recordset form: the value *is* the resulting assignment.
        if hasattr(commands, 'ids'):
            return set(commands.ids)
        try:
            commands = list(commands)
        except TypeError:
            raise ValidationError(_(
                "Unsupported manager assignment value: %r", commands)) from None
        # Plain ID list form ([1, 2, 3]) means replace-all in core.
        if commands and all(
                isinstance(command, int) and not isinstance(command, bool)
                for command in commands):
            return set(commands)
        result = set(current_ids)
        for command in commands:
            if isinstance(command, dict):
                # Dict form creates a *new* linked record (like op 0):
                # Step 4C/R4 — intentionally fail-closed: a not-yet-created
                # user cannot be counted as a remaining manager, and its
                # validity is judged by _check_manager_user_ids if linked.
                continue
            if not isinstance(command, (list, tuple)) or not command:
                raise ValidationError(_(
                    "Unsupported manager assignment value: %r", command))
            op = command[0]
            if op == 6:                      # set (replace all)
                if len(command) < 3:
                    raise ValidationError(_(
                        "Malformed manager assignment command: %r", command))
                result = set(command[2] or [])
            elif op == 5:                    # clear all
                result = set()
            elif op == 4:                    # link
                if len(command) < 2:
                    raise ValidationError(_(
                        "Malformed manager assignment command: %r", command))
                result.add(command[1])
            elif op in (3, 2):               # unlink / delete link
                if len(command) < 2:
                    raise ValidationError(_(
                        "Malformed manager assignment command: %r", command))
                result.discard(command[1])
            elif op == 1:                    # update linked record
                if len(command) < 2:
                    raise ValidationError(_(
                        "Malformed manager assignment command: %r", command))
                result.add(command[1])
            elif op == 0:                    # create new linked record
                # Step 4C/R4: intentionally fail-closed — the resulting
                # assignment cannot be determined safely, so a new record
                # never counts as a remaining manager here.
                pass
            else:
                raise ValidationError(_(
                    "Unsupported manager assignment command: %r", command))
        return result

    @staticmethod
    def _company_id_from_value(value):
        """Normalize a company_id input to an int id (or False).

        Supports the int/False forms and a singleton recordset;
        anything else is rejected with a clear ValidationError.
        """
        if value is False or value is None:
            return False
        if hasattr(value, 'ids'):            # res.company recordset
            ids = value.ids
            if len(ids) > 1:
                raise ValidationError(_(
                    "A business belongs to exactly one company."))
            return ids[0] if ids else False
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        raise ValidationError(_(
            "Unsupported company value: %r", value))

    @api.model_create_multi
    def create(self, vals_list):
        # F3 (creation): non-admins may only create businesses in one of
        # their allowed companies; the default stays the current company.
        if not self._is_system_admin():
            allowed_company_ids = self.env.user.company_ids.ids
            for vals in vals_list:
                company_id = self._company_id_from_value(
                    vals.get('company_id')) or self.env.company.id
                if company_id not in allowed_company_ids:
                    raise ValidationError(_(
                        "You cannot create a business in a company that is "
                        "not among your allowed companies."))
        return super().create(vals_list)

    def write(self, vals):
        if not self._is_system_admin():
            # F3 (reassignment): only System Administrators may change
            # company_id after creation.
            if 'company_id' in vals:
                new_company_id = self._company_id_from_value(vals['company_id'])
                for business in self:
                    if business.company_id.id != new_company_id:
                        raise ValidationError(_(
                            "Only a System Administrator can change the "
                            "company of a business."))
            # F2 (last-manager protection): a non-admin must not leave a
            # business without any assigned manager. Simulating the m2m
            # commands lets a manager replace themselves only when at
            # least one valid manager remains. (Validity of whoever
            # remains is enforced by _check_manager_user_ids.)
            if 'manager_user_ids' in vals:
                for business in self:
                    resulting = self._apply_m2m_commands(
                        business.manager_user_ids.ids, vals['manager_user_ids'])
                    if business.manager_user_ids and not resulting:
                        raise ValidationError(_(
                            "A business must keep at least one assigned "
                            "manager. Only a System Administrator can remove "
                            "the last manager."))
        return super().write(vals)
