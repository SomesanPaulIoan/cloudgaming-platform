# CloudGaming.ro 2027 commercial experience

Release date: 2026-12-07 UTC.

## Delivered

- Public homepage, navigation, game catalogue, three-step flow, benefits,
  RTX presentation, devices, pricing, FAQ, CTA and footer.
- Persistent beta registration settings with audit history.
- Account state machine: `EMAIL_UNVERIFIED`, `PENDING_APPROVAL`, `APPROVED`,
  `REJECTED`, `SUSPENDED`.
- Sign-up with email, international phone, password and confirmation only.
- Confirmation-email, waiting-for-approval and invalid/expired-token pages.
- Admin filters and actions for approve, reject, suspend, restore, phone
  contact/copy and approval-email resend.
- Responsive HTML and plain-text confirmation and approval emails.
- Standard 100-hour package at 250 lei.
- Founder Pack with 100 transactional slots, one purchase per user, payment
  confirmation, idempotent credit/status, expiry and refund handling.
- Founder Pack public counter and admin offer controls.
- Dashboard visual alignment, Founding Member badge and hours/minutes balance.
- SEO metadata, structured data, Open Graph, social image, sitemap, robots and
  `noindex` private pages.

## Verification

- Source tests: 5 account-lifecycle, 6 API and 9 commerce tests passed.
- Founder concurrency: 101 simultaneous requests produced 100 accepted and
  one rejected reservation.
- Chromium, Firefox and WebKit checked at 375, 390, 768, 1024, 1440 and 1920 px
  with no document-level horizontal overflow.
- Production smoke endpoints returned HTTP 200.
- Lighthouse production homepage:
  - mobile: performance 98, accessibility 100, best practices 100, SEO 100;
  - desktop: performance 99, accessibility 100, best practices 100, SEO 100.

Evidence is stored outside Git in `runtime/design-2027/`, including production
screenshots, email previews and Lighthouse JSON.

## Deployment and rollback

Database and source backup:

`runtime/cloudgaming-2027-release.9SaGaUF7`

The backup contains a custom PostgreSQL dump, a Git bundle and SHA-256 sums.
Provider files were backed up on the VPS in
`/opt/cloudgaming-payments-backup-20261207T135425Z`.

The web process was reloaded with HUP, preserving the stream gateway. The
access mailer and commerce worker were restarted independently.

To roll back source, restore the Git bundle or use the pre-release commit.
Preserve the additive database columns and audit tables unless a separately
tested database rollback is required; dropping them would discard audit and
Founder Pack records.
