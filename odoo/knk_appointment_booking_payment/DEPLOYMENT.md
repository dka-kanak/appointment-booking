# M2 deployment gates

## Development-only migration policy

This module is still in active development and has not been released or deployed to production. Custom production upgrade migration scripts are intentionally deferred. Odoo's normal ORM module initialization and update handles ordinary model schema changes. Before the first production release, add custom migration scripts only if actual data transformation or upgrade compatibility requires them; that release will establish the first supported upgrade baseline. Any future scripts must follow the verified Odoo 20 pre/post migration lifecycle. Fresh-install security hooks and validations remain mandatory. Upgrade-time revalidation of stored key versions, catalog invariants and legacy relationships is deferred to that release review. Production upgrade compatibility has not been verified.

POS integration is outside this product's scope. An installed or queued `pos_online_payment` module does not by itself block this module's installation. The appointment provider is created unpublished, and shared Odoo payment provider, method and token discovery filters appointment identities. Odoo 20's POS addon also has a separate direct selection path: `pos.payment.method._get_online_payment_providers()` reads configured `online_payment_provider_ids`, or searches published providers when that relation is empty. The direct path is not covered by shared discovery filtering and is not supported or runtime-verified here. Do not configure the appointment provider on a POS payment method or use appointment payments in POS. Native transaction guards remain fail-closed if a POS path attempts to create an appointment-backed native transaction.

The fresh-install post-init preflight also checks legacy payment relationships, stored credential key versions and catalog invariants. Neither install hook has been executed against a database in this task.

If future work proposes POS use, first inventory the actual installed addon set and add a narrowly scoped provider exclusion at the POS selection boundary, then verify that the transaction guard rejects any remaining appointment-backed native transaction. This is a future POS-specific change and is not part of this module's current scope. Installation of this module must not be treated as evidence of POS compatibility.

Credential submission is sanitized at the application boundary: submitted values and request bodies are not deliberately logged, exception text is suppressed, and responses/redirects contain only allowlisted status codes. Synthetic-canary application tests cover captured application logs and responses. This does not verify infrastructure redaction. Before credentials are used in any deployed environment, operators must verify that reverse proxies and ingress do not log request bodies; APM, profiling and tracing redact or disable capture for the endpoint; request replay/debug tooling does not retain submitted bodies; and traceback-local capture is disabled or redacted. Review both successful and failing submissions using synthetic canary values. A successful form submission alone is not proof. No infrastructure verification has been performed because this module is development-only and has not been deployed.

Route provisioning currently creates routes disabled. M2 has no webhook route consumer, public activation endpoint, or customer payment path. `_set_enabled()` is a private server-side method and current *production* source has no caller that enables routes (test fixtures may enable routes on disposable databases for webhook HTTP tests). Before a future route consumer or activation path is introduced, its trusted activation contract must validate exact business/provider/environment binding, one active and decryptable credential with successful verification evidence, matching credential version/generation snapshots, and authorization while preserving the business-before-provider configuration lock order. Do not infer that route `enabled` alone authorizes or authenticates a payment.

Before installation, provide the configured write key with `KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET` (version 1) or a versioned variable such as `KNK_ABOOK_PAYMENT_CREDENTIAL_SECRET_V2` together with `KNK_ABOOK_PAYMENT_CREDENTIAL_WRITE_VERSION=2`. Wholly absent key configuration does not block a fresh install (no stored credentials yet): the module installs fail-closed and credential creation/readiness remain unavailable until a key is configured. Present-but-invalid key configuration, or any missing key for already-stored credentials, still rejects installation. Retain every key version needed by existing ciphertexts. The module does not select a retirement date, re-encrypt credentials, or revoke old keys; those actions require an approved operational lifecycle.

### Local development master-key storage (accepted simplification)

For **local development only**, the master encryption key (the Fernet infrastructure key described above) is stored in the protected Odoo configuration file (`/Users/kanak/abook20-e2/conf/odoo-e2-appointment.conf`, mode `0600`, owner-only) under the designated options `knk_abook_payment_credential_secret` (v1), `knk_abook_payment_credential_secret_v<n>` (v2+), and optionally `knk_abook_payment_credential_write_version`. The `0600` permission is mandatory: the launcher refuses a group/world-accessible or foreign-owned config file, and the key must never be committed, copied into tracked examples, or placed in command-line arguments, logs, or shell history. Start Odoo locally through `tools/odoo_local_launcher.py`, which reads only those options, validates every key with Fernet, strips any conflicting inherited `KNK_ABOOK_PAYMENT_CREDENTIAL_*` environment variables, injects the validated keyring and explicit write version into the Odoo process environment, and execs the isolated install command. Do not start Odoo with `--save`, which would rewrite the config file.

This master key is not itself encrypted; its sole purpose is to encrypt/decrypt each business's Razorpay credentials (key ID, key secret, webhook secret) at rest in the database. Business credentials are entered separately by an authorized operator through the Odoo backend credential-submission form and are stored only as scoped Fernet ciphertext (`appointment.razorpay.credential`); plaintext merchant secrets are never stored in `ir.config_parameter`, the config file, or the database. Back up the master key securely (with the config file's protection) alongside any retained old versions: **losing an old key makes every credential encrypted with that key undecryptable**, and the system never silently generates a replacement. Rotating the write version does not re-encrypt existing ciphertext, so every retained version needed by stored ciphertext must remain configured. This config-file arrangement is an explicitly accepted local-development simplification, not a production architecture: production deployment requires a separately reviewed secret-provisioning mechanism, without changing the encryption format or business payment API.

### Payment lifecycle (M3, mocked-provider development state)

The lifecycle is implemented behind a provider-adapter boundary
(`services/provider_adapter.py`): `MockRazorpayAdapter` for deterministic
mocked tests, and `HttpRazorpayAdapter` whose transport must be explicitly
injected — with no transport it fails closed and contacts nobody. Real
Razorpay Test Mode traffic (E7-B) is a separate approval gate and has not
been performed. Durable intents (`appointment.razorpay.payment.intent`)
persist before provider dispatch, enforce one active intent per booking,
immutable provider-payment binding, and stable payment references;
signatures are verified constant-time over the exact raw webhook body /
checkout fields before any state change; verified success transitions
payment truth only through the booking module's dedicated transition
(native `payment.transaction.done` alone never marks paid). Late success
(hold expired) and success on cancelled bookings record paid truth with
`reconciliation_required` and never auto-confirm/reopen/reclaim/rebind.
Full automatic capture only; no refund endpoint or workflow exists.
Webhook events are durably accepted/quarantined/conflict-recorded before
HTTP 200 (503 on storage failure, 400 on invalid signature/unknown route).
Installing these models requires a separately approved module upgrade of
`knk_appointment_booking_payment` only.

Manual reconciliation (M5) is internal-only: Business Owner/Manager may
resolve own-business cases, Staff/Portal have no authority, and System
Administrators handle cross-business/exceptional cases. Every resolution
writes an append-only audit record (resolver, role, disposition, mandatory
rationale, provider identifiers, exact amount/currency, environment,
evidence reference; never secrets) in the same transaction as the intent
resolution fields. Reconciliation never rebinds a provider payment,
creates a second provider order, reopens/reclaims a booking, or emits
customer payment-success notifications. Online readiness remains
fail-closed until E7-B is separately authorized and accepted.
