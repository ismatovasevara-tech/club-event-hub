# Visual Design Audit — Horizon Club

**Audit date:** December 12, 2026  
**Project root:** `club-event-hub`  
**Audit method:** Combined live browser inspection of the running local Flask application (`http://127.0.0.1:5000`, read-only without mutating database records) at Desktop (`1280×900`), Tablet (`768×1024`), and Mobile (`390×844`) viewports, cross-checked against all Jinja2 templates (`app/templates/`), stylesheet (`app/static/css/style.css`), client script (`app/static/js/main.js`), and theme configuration (`club_config.json`, `app/config.py`, `app/__init__.py`).

### Evidence Labels Used Throughout
- **[Live-verified]** — Directly observed in the running application in a browser (layout geometry, rendered states, interactive checks, HTTP responses).
- **[Source inspection]** — Identified by reading templates, CSS, JS, or Python route/service source files (including states that could not be safely triggered without mutating local database data).

---

## 1. Screen Inventory

| Screen | Route(s) | Template | Purpose | Layout Structure | Main Components Used | Verification Coverage |
| --- | --- | --- | --- | --- | --- | --- |
| **Log In** | `GET/POST /login` | `app/templates/auth/login.html` | Authenticate visitors before accessing club content; entry point to member registration. | Guest pink header + full-height `.band-pink.band-fill` containing 2-column `.editorial-split` (`1fr 1.15fr`, stacks `<1024px`): left title + `.brown-panel` club card, right `.cream-panel` form card + footer. | Guest header nav, `.display-heading`, `.brown-panel`, `.cream-panel`, `.form-grid`, `.form-input`, `.btn-primary.btn-block`, `.btn-lime.btn-block`, `.alert-error`. | **[Live-verified]** at `1280×900` & `390×844`, including `401` invalid-login error alert. |
| **Create Account** | `GET/POST /register` | `app/templates/auth/register.html` | Public self-registration for new `Member` accounts. | Guest pink header + `.band-pink.band-fill` with `.editorial-split`: left title + `.lime-panel` benefits list, right `.cream-panel` registration form + footer. | Guest header nav, `.display-heading`, `.lime-panel`, `.cream-panel`, `.form-grid`, `.form-input`, `.form-hint`, `.btn-primary.btn-block`, `.alert-error`. | **[Live-verified]** at `1280×900` & `390×844`, including `400` validation alert (`password < 6`). |
| **Upcoming Events** | `GET /events/upcoming` (also `/` redirect) | `app/templates/member/events_list.html` | Default post-login landing screen showing future scheduled events (soonest first). | Signed-in pink header (title + account nav + 3 horizontal event tabs) + `.band-pink.band-fill` with `.section-header` and 3/2/1-column `.events-grid` (or `.empty-state`). | Header + event tabs (`Upcoming Events` active), Admin-only `Create Event` `.btn-primary`, `.event-card` (photo + `HC` placeholder), `.event-meta`, `.btn-primary.btn-block` (`View Event`). | **[Live-verified]** as Admin (`1280×900`, `768×1024`, `390×844`) and Member (`1280×900`). Empty state via **[Source inspection]**. |
| **Current Events** | `GET /events/current` | `app/templates/member/events_list.html` | Shows non-cancelled events taking place today in the club time zone (`Asia/Tashkent`). | Same structure as **Upcoming Events** with `Current Events` tab active. | Header + event tabs (`Current Events` active), Admin-only `Create Event` `.btn-primary`, `.empty-state` (when 0 events today) or `.events-grid`. | **[Live-verified]** empty state at `1280×900`. Populated card grid via **[Source inspection]**. |
| **Past Events** | `GET /events/past` | `app/templates/member/events_list.html` | Archive of non-cancelled events whose start time has passed (most recent first). | Same structure as **Upcoming Events** with `Past Events` tab active; omits Admin `Create Event` button. | Header + event tabs (`Past Events` active), `.event-card` (photo + `HC` placeholder), `.badge-past`, `.event-meta` (`attended` count), `View Event` button. | **[Live-verified]** populated state (2 cards) at `1280×900`. Empty state via **[Source inspection]**. |
| **My Events** | `GET /my-events` | `app/templates/member/my_events.html` | Shows all events the signed-in user registered for, including Upcoming, Past, and Cancelled. | Signed-in pink header (no event tab active; `My Events` account link active) + `.band-pink.band-fill` with `.section-header`, `Browse Upcoming Events` `.btn-secondary`, and `.events-grid` or `.empty-state`. | Account nav, `.empty-state` or `.event-card` with status badges (`Upcoming`/`Past`/`Cancelled`), optional cancellation reason `.alert-error`, `View Event` button, inline `Withdraw` `.btn-outline-danger.btn-sm`. | **[Live-verified]** empty state at `1280×900`. Populated cards (`Upcoming`/`Past`/`Cancelled`) via **[Source inspection]**. |
| **Event Details** | `GET /events/<id>` | `app/templates/member/event_detail.html` | Full details, remaining places, sign-up/withdrawal, and (for admins) management links + participant list. | Signed-in header + `.band-pink` (`band-fill` for Members only) with `.back-link` and 2-column `.detail-split` (`1.1fr 1fr`, stacks `<1024px`): left `.detail-photo-frame`, right `.detail-info-panel` cream card containing `.lime-registration-box`. Admins get a second `.band-lime.band-tight` band with `.editorial-split` (`Admin Controls` + `Confirmed Participants` cream card). | `.back-link`, `.detail-photo-frame` (photo or large `HC` placeholder), status `.badge`s, `.detail-facts`, `.lime-registration-box`, `Sign Up` / `Withdraw` / disabled `Event Full` buttons, `.alert` notices, Admin `.btn-primary`/`btn-outline-danger` controls. | **[Live-verified]** for upcoming photo (`/events/3`), upcoming placeholder (`/events/1`), and past photo (`/events/2`) at `1280×900`, plus `/events/3` at `768×1024` & `390×844`. `Signed Up`, `Full`, and `Cancelled` detail states via **[Source inspection]**. |
| **Notifications** | `GET /notifications` | `app/templates/member/notifications.html` | Chronological in-app messages (new events, updates, cancellations, announcements) with unread count and mark-as-read controls. | Signed-in header (`Notifications` active) + `.band-lime.band-tight` header band (with `Mark All as Read` when unread > 0) + `.band-pink.band-fill` list of `.notification-item` cream cards (or `.empty-state`). | `.badge` kind & read/unread labels, `.notification-item` (`.unread` left border), `View Event Details` `.btn-secondary.btn-sm`, `Mark as Read` `.btn-primary.btn-sm`, `.empty-state`. | **[Live-verified]** populated read state (Admin) and empty state (Member) at `1280×900`. Unread state & mark-as-read buttons via **[Source inspection]**. |
| **My Profile** | `GET/POST /profile` | `app/templates/member/profile.html` | View username, role, join date, activity stats; log out; edit First Name, Last Name, Bio, and Profile Photo. | Signed-in header (`My Profile` active) + `.band-pink` with `Log Out` button and `.editorial-split`: left `.profile-photo-column` (square photo/placeholder + account `.cream-panel`), right `Edit Profile` `.cream-panel` form + `.band-lime.band-tight` `Your Club Activity` 3-column `.stats-grid`. | `.profile-photo-frame`/`.profile-placeholder`, `.event-meta`, `.badge-role`, `Log Out` `.btn-primary`, `.form-grid`, `.form-row-2`, `.upload-preview-row` (`.is-square`), `Save Changes` `.btn-primary`, `.stats-grid`, `.stat-card`. | **[Live-verified]** at `1280×900`, `768×1024`, `390×844` (monogram placeholder state). Uploaded avatar + `Remove current photo` + error state via **[Source inspection]**. |
| **Admin Dashboard** | `GET /admin/` | `app/templates/admin/dashboard.html` | Overview stats, full events management table, event cancellation modal, and all-member announcement composer. | Signed-in header (`Admin Dashboard` active) + 4 stacked full-width bands: `.band-brown.band-tight` hero + `.band-lime.band-tight` 4-card `.stats-grid` + `.band-cream` `Manage Events` `.table-wrap` table + `.band-pink` `.editorial-split` `Send Announcement` form & recent announcements + `<dialog>` cancel modal. | `.btn-lime`, `.stats-grid`, `.table-wrap`, `.data-table`, `.table-thumb`/`.table-thumb-placeholder`, status `.badge`s, `.table-actions` (`View`/`Edit`/`Cancel`), `dialog.confirm-dialog`, `.form-grid`, `.alert-error`. | **[Live-verified]** at `1280×900`, `768×1024`, `390×844`, including Cancel `<dialog>` open/close and empty announcement `400` validation state. Recent announcements & empty events state via **[Source inspection]**. |
| **Create / Edit Event** | `GET/POST /admin/events/new`, `GET/POST /admin/events/<id>/edit` | `app/templates/admin/event_form.html` | Publish new upcoming events or edit existing upcoming events with optional photo upload. | Signed-in header + `.band-pink.band-fill` with `.back-link`, `.section-header`, and single `.cream-panel` (`max-width: 780px`) containing the event form. | `.back-link`, `.cream-panel`, `.alert-error`, `.form-grid`, `.form-row-2`, text/date/time/number/textarea inputs, `.upload-preview-row`, `.checkbox-row` (edit mode), `.form-actions` (`Publish Event`/`Save Changes` + `Cancel`). | **[Live-verified]** Create (including empty-submit `400` validation errors) and Edit (`/admin/events/3/edit` with photo preview & remove checkbox) at `1280×900`. |
| **Cancel Event (Fallback Page)** | `GET/POST /admin/events/<id>/cancel` | `app/templates/admin/cancel_event.html` | Direct/no-JS confirmation page to cancel an upcoming event with an optional reason. | Signed-in header + `.band-pink.band-fill` with `.back-link` and `.cream-panel` (`max-width: 640px`). | `.back-link`, `.cream-panel`, `.alert-warning`, `.form-textarea`, `.form-actions` (`Confirm Cancellation` `.btn-danger` + `Keep Event` `.btn-secondary`). | **[Live-verified]** GET confirmation view (`/admin/events/3/cancel`) at `1280×900`. |
| **Error: 403 / 401 / 400 / 413** | Triggered by auth/role/CSRF/size guards | `app/templates/errors/403.html` | Display access denied, bad request, or file-too-large error messages. | Header + `.band-pink.band-fill` + centered `.empty-state` cream box with action link. | `.empty-state`, `.btn-primary` (`Return to Upcoming Events` or `Go to Log In`). | **[Live-verified]** `403` (Member visiting `/admin/`) at `1280×900`. `400`, `401`, `413` via **[Source inspection]**. |
| **Error: 404** | Any unmatched route or missing event ID | `app/templates/errors/404.html` | Display Page Not Found screen. | Header + `.band-pink.band-fill` + centered `.empty-state` cream box with action link. | `.empty-state`, `.btn-primary` (`Back to Upcoming Events` or `Go to Log In`). | **[Live-verified]** (`/nonexistent-test-404`) at `1280×900`. |

---

## 2. Component Inventory

### Navigation & Chrome

| Component | Locations | Variants | Verified Interaction States |
| --- | --- | --- | --- |
| **Site Header (`.site-header`)** | All pages (`base.html:24-124`) | Guest variant (title + `.guest-nav`) vs. Signed-in variant (title + `.account-nav-desktop` / `.menu-toggle-btn` + `.mobile-account-drawer` + `.event-tabs-bar`). | **[Live-verified]** Default, active links, mobile menu open/close (`aria-expanded` toggles `false` ↔ `true` at `768px` & `390px`). |
| **Event Tabs (`.event-tabs`, `.event-tab`)** | Every signed-in page (`base.html:97-121`) | Inactive (transparent, dark-brown text), Active (`.is-active`, dark-brown fill, cream text, `aria-current="page"`). | **[Live-verified]** Hover tint, active pill state, single-row layout at `1280px`, `768px`, `390px`, keyboard `:focus-visible` on pink header. |
| **Account Navigation Links (`.account-link`)** | Desktop header & mobile drawer (`base.html:32-50, 65-72, 77-95`) | Standard link, Active (`.is-active` cream fill + brown border), Admin pill (`.account-link-admin` lime fill + brown border), Active Admin pill (`.account-link-admin.is-active` brown fill + cream text), Unread count badge (`.unread-pill`). | **[Live-verified]** Default, active, active-admin hover (no visual change on hover). **[Source inspection]** Unread pill count state, keyboard `:focus-visible` on `.account-link-admin.is-active`. |
| **Skip Link (`.skip-link`)** | Top of `<body>` on all pages (`base.html:22`) | Visually hidden off-screen (`left: -9999px`); revealed at `top/left: 1rem` on `:focus`. | **[Source inspection]** Only (not tabbed live). |
| **Site Footer (`.site-footer`)** | All pages (`base.html:144-153`) | Single dark-brown bar with `.footer-brand`, tagline, time zone, and currency. | **[Live-verified]** Anchored cleanly at bottom on short and tall pages across all viewports. |

### Buttons

| Variant Class | Appearance | Where Used | Verified States |
| --- | --- | --- | --- |
| `.btn-primary` | Solid dark brown (`#3D1E16`), cream text (`#FCFCEE`), full pill (`999px`). | Login/Register submit, `View Event`, `Sign Up`, `Withdraw` (detail page), `Create Event` (events list), `New Event` (admin), `Save Changes`, `Publish Event`, `Log Out`, `Mark All as Read`, `Mark as Read`, `Edit` (admin table), empty-state CTAs. | **[Live-verified]** Default, hover (`#26120D`), `:focus-visible` on pink/cream (visible lime ring) vs. inside `.lime-registration-box` (invisible `1:1` lime ring). **[Source inspection]** `:active` (`translateY(1px)`), `:disabled` (`opacity: 0.55`, `Event Full`). |
| `.btn-secondary` | Warm cream (`#FCFCEE`), dark-brown text & `2px` border, full pill. | `Browse Upcoming Events`, `View` (admin table), `View Event Details` (notifications), `Cancel` (event form), `Keep Event` (cancel modal & fallback page), `View Notifications` (profile). | **[Live-verified]** Default, layout in tables/forms/dialogs. **[Source inspection]** Hover (`--hc-lime`), `:focus-visible` (`--hc-brown`). |
| `.btn-lime` | Lime green (`#C2D345`), dark-brown text & `2px` border, full pill. | `Create Account` CTA inside `/login` card, `Create Event` in Admin Dashboard hero, `Open Admin Dashboard` on `/profile`. | **[Live-verified]** Default across `/login`, `/profile`, `/admin/`. **[Source inspection]** Hover (`#b4c637`). |
| `.btn-danger` | Crimson (`#9B1C1C`), cream text, full pill. | `Confirm Cancellation` in cancel modal and `/admin/events/<id>/cancel`. | **[Live-verified]** Default in modal (`1280px` & `390px`) and fallback page. **[Source inspection]** Hover (`#7f1515`), `:focus-visible` (`--hc-lime`). |
| `.btn-outline-danger` | Warm cream, crimson text & `2px` crimson border, full pill. | `Cancel` (admin table), `Cancel Event` (event detail Admin Controls), `Withdraw` (My Events card). | **[Live-verified]** Default in admin table and event detail page. **[Source inspection]** Hover (`--hc-danger-bg`). |
| **Size / Width Modifiers** | `.btn-sm` (`0.45rem 1rem`, `0.84rem` text), `.btn-block` (`width: 100%`). | Table actions, guest header `Create Account`, profile activity links, notification actions, card CTAs, full-width form submits. | **[Live-verified]** Across cards, forms, header, and tables. |

### Forms & Upload Controls

| Component | Locations | Variants / Structure | Verified States |
| --- | --- | --- | --- |
| **Text / Password / Date / Time / Number Inputs (`.form-input`) & Textarea (`.form-textarea`)** | `login.html`, `register.html`, `profile.html`, `event_form.html`, `dashboard.html` (announcements & modal), `cancel_event.html` | Sharp rectangular (`border-radius: 0`), `1.5px solid #3D1E16`, cream background, visible `.form-label` above, optional `.required-mark` (`*`) and `.form-hint` below. | **[Live-verified]** Empty, filled, server-side error submission (`novalidate` forms). **[Source inspection]** `:focus` (`3px solid var(--hc-lime)`). |
| **Image Upload + Preview (`.upload-preview-row`)** | `profile.html:125-152`, `event_form.html:141-169` | Dashed border container (`1fr 150px` grid, stacks `<640px`), native `.file-input`, `.form-hint`, optional `.checkbox-row` (`Remove current ...`), adjacent `.upload-preview-box` (`150×105px` landscape for events, `.is-square` `112×112px` for profile). | **[Live-verified]** Empty preview (`NO PHOTO SELECTED`) on `/profile` & `/admin/events/new`; existing image preview + remove checkbox on `/admin/events/3/edit`; mobile stacking at `390px`. **[Source inspection]** Live client-side `URL.createObjectURL` preview on file selection (`main.js:17-51`). |

### Cards, Panels, Tables, Badges, Alerts & Dialogs

| Component | Locations | Variants | Verified States |
| --- | --- | --- | --- |
| **Color Bands (`.band`)** | All pages | `.band-pink`, `.band-lime`, `.band-cream`, `.band-brown`, plus `.band-tight` and `.band-fill`. | **[Live-verified]** Seamless full-width edge-to-edge transitions with 0px gaps across all inspected pages. |
| **Content Panels** | Auth, Profile, Event Detail, Admin | `.cream-panel` (`padding: 2rem`), `.lime-panel` (`1.5rem`), `.brown-panel` (`1.5rem`), `.lime-registration-box`, `.empty-state`. | **[Live-verified]** Across all screens. |
| **Photo-Led Event Card (`.event-card`)** | `events_list.html`, `my_events.html` | Photo variant (`<img>` in `16:10` `.event-card-media`) vs. Branded placeholder (`.event-placeholder` with `club.logo_mark` + `club.name`); optional `.badge-group`; `.event-meta` key/value list; `View Event` CTA (+ `Withdraw` in My Events). | **[Live-verified]** Photo & placeholder cards at 3-col (`1280px`), 2-col (`768px`), and 1-col (`390px`). |
| **Stat Card (`.stat-card` in `.stats-grid`)** | `admin/dashboard.html` (4-up), `member/profile.html` (3-up inline override) | Cream rectangular tile with uppercase `.stat-label` + oversized `2.75rem` condensed `.stat-value`. | **[Live-verified]** 4-up (`1280px`) and 2×2 (`768px`/`390px`) on `/admin/`; 3-up overflow bug on `/profile` at `390px`. |
| **Status Badges (`.badge`)** | Event cards, Event Detail, My Events, Notifications, Profile, Admin table | `.badge-upcoming` (lime), `.badge-past` (cream/soft brown), `.badge-cancelled` (crimson), `.badge-registered` (dark brown), `.badge-full` (pink), `.badge-role` (lime). | **[Live-verified]** `Upcoming`, `Past`, `Read`, `New Event`, `Admin` role. **[Source inspection]** `Cancelled`, `Signed Up`, `Full`, `Unread`. |
| **Alerts & Flashes (`.alert`, `.flash-band`)** | `base.html:126-138` and inline in forms/details | `.alert-success` (lime), `.alert-error` (pale red + crimson text/border), `.alert-warning` (cream + `6px` left brown border), `.alert-info` (cream). | **[Live-verified]** `.alert-error` on `/login`, `/register`, `/admin/`, `/admin/events/new`; `.alert-warning` on `/admin/events/3/cancel`; `.alert-info` on past `/events/2`. **[Source inspection]** `.flash-band` & `.alert-success`. |
| **Admin Data Table (`.table-wrap`, `.data-table`)** | `admin/dashboard.html:52-125` | 7-column bordered cream table with dark-brown condensed header, `56×38px` image/placeholder thumbnails, status pills, and inline action buttons. | **[Live-verified]** Rendered at `1280px` (overflows by `25.19px`), `768px`, and `390px` (horizontal scroll inside `.table-wrap`). |
| **Cancel Confirmation Modal (`dialog.confirm-dialog`)** | `admin/dashboard.html:215-243`, wired by `main.js:53-92` | Native HTML `<dialog>` (`3px` brown border, dark-brown translucent backdrop) populated dynamically via `data-*` attributes with event title, participant count, optional reason textarea, `Keep Event`, and `Confirm Cancellation`. | **[Live-verified]** Open via `Cancel` click, populated text, and close via `Keep Event` at `1280×900` and `390×844`. **[Source inspection]** Native `Escape` close; no backdrop-click dismiss. |

---

## 3. Design Patterns

### Typography
- **Font families (`base.html:9`, `style.css:16-17`):**
  - **Display (`--font-display`):** `"Barlow Condensed"` (weights `700`, `800` via Google Fonts; fallbacks `"Impact", "Arial Narrow", sans-serif`). Used uppercase with tight leading (`0.9`–`1.05`) for `.club-title` (`clamp(2.5rem, 5.2vw, 4.25rem)`), `.display-heading` (`clamp(2.2rem, 4.4vw, 3.6rem)`), `.display-subheading` (`clamp(1.7rem, 3vw, 2.4rem)`), `.event-card-title` (`1.65rem`), `.stat-value` (`2.75rem`), `.notification-title` (`1.45rem`), `.dialog-title` (`2rem`), `.data-table th` (`1rem`), and `.footer-brand` (`1.2rem`).
  - **Body (`--font-body`):** `"DM Sans"` (weights `400`, `500`, `600`, `700`; fallbacks `-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`) at `16px` base and `1.5` line-height for prose, metadata, labels (`0.88rem`), buttons (`0.92rem` / `0.84rem`), and badges (`0.76rem`).
- **[Live-verified]:** Both Google Fonts visually rendered across screenshots (no visible fallback to Impact/Arial). Note: `getComputedStyle()` could not be invoked because browser JS `evaluate` is disabled in the audit tool.

### Colors & Contrast
- **Core palette (`club_config.json`, `base.html:12-18`, `style.css:2-14`):**
  - Bubblegum Pink (`--hc-pink`): `#FAC6E6` — primary background band and site header.
  - Lime Green (`--hc-lime`): `#C2D345` — highlight bands (notifications header, admin stats, profile activity), `.lime-registration-box`, `Upcoming`/`Role` badges, `Admin Dashboard` nav pill.
  - Warm Cream (`--hc-cream`): `#FCFCEE` — rectangular cards, form panels, data tables, modal, and text on dark brown.
  - Dark Chocolate Brown (`--hc-brown`): `#3D1E16` (hover `#26120D`) — primary ink, display headings, dark banners, active event tab, primary pill buttons, table headers, footer.
  - Soft Brown (`--hc-brown-soft`): `#633D32` — subtitles, field hints, secondary metadata labels.
  - Semantic Danger: `#9B1C1C` text/fill with `#FDECEC` tint.
- **Verified WCAG text contrast ratios (computed from hex tokens):**
  - `#3D1E16` on `#FCFCEE` (`14.54:1`), on `#FAC6E6` (`10.23:1`), on `#C2D345` (`9.10:1`) — all exceed WCAG AAA (`7:1`).
  - `#633D32` on `#FCFCEE` (`9.05:1`), on `#FAC6E6` (`6.37:1`), on `#C2D345` (`5.66:1`) — all exceed WCAG AA (`4.5:1`).
  - `#9B1C1C` on `#FDECEC` (`7.14:1`), on `#FCFCEE` (`7.88:1`), `#FCFCEE` on `#9B1C1C` (`7.88:1`) — all exceed WCAG AAA.
- **Focus indicator contrast failures (computed & live-verified):**
  - `#C2D345` focus ring on `#C2D345` lime box: **`1.00:1`** (fails WCAG 2.1 SC 1.4.11 `3:1`).
  - `#C2D345` focus ring on `#FAC6E6` pink surface: **`1.13:1`** (fails `3:1`).
  - `#C2D345` focus ring on `#FCFCEE` cream panel (`.form-input:focus`): **`1.60:1`** (fails `3:1`).
  - `#3D1E16` focus ring on `#3D1E16` active admin pill: **`1.00:1`** (fails `3:1`).

### Spacing, Geometry & Rhythm
- **Container:** Centered `max-width: 1180px` with `1.5rem` horizontal padding (`1rem` below `640px`).
- **Band spacing:** `.band` uses `2.75rem 0 3.5rem` (`1.85rem 0 2.5rem` below `640px`); `.band-tight` uses `2rem 0 2.5rem`.
- **Shape language:** Strictly **sharp rectangular containers** (`border-radius: 0` on cards, panels, inputs, alerts, tables, dialog) contrasted against **full-pill interactive controls** (`border-radius: 999px` on buttons, tabs, account links, badges). Flat graphic aesthetic with zero drop shadows.

### Imagery
- **Event cards:** Consistent `aspect-ratio: 16 / 10` (`object-fit: cover`, `loading="lazy"`), confirmed live at `358.66×224.16px` across all desktop cards (`0` broken images).
- **Event detail:** Full-height `.detail-photo-frame` (`min-height: 360px`, `object-fit: cover`) beside `.detail-info-panel`.
- **Profile hero:** Square `aspect-ratio: 4 / 4` (`max-height: 440px`) photo or monogram `.profile-placeholder`.
- **Fallback placeholders:** CSS radial/linear gradient (`.event-placeholder` lime + pink circle + club monogram; `.profile-placeholder` lime + cream circle + user initials) so cards without uploads remain structurally uniform.
- **Admin table thumbnails:** `56×38px` bordered `.table-thumb` or `.table-thumb-placeholder`.

### Responsive Behavior (`style.css:1278-1366`)
- **`> 1024px` (Desktop):** 3-column `.events-grid`, 4-column `.stats-grid`, 2-column `.detail-split` & `.editorial-split`, inline `.account-nav-desktop`.
- **`<= 1024px` (Tablet):** 2-column `.events-grid`, 2-column `.stats-grid` (except where overridden inline on `/profile`), 1-column `.detail-split` & `.editorial-split`.
- **`<= 860px` (Compact Header):** `.account-nav-desktop` hides; `.menu-toggle-btn` (`Menu`) appears to toggle `.mobile-account-drawer`; `.event-tabs` tightens gap (`0.35rem`) and padding (`0.45rem 0.75rem`).
- **`<= 640px` (Mobile):** 1-column `.events-grid`, `.form-row-2`, `.detail-facts`, `.upload-preview-row`; `.club-title` scales to `2.2rem`; `.event-tab` uses `flex: 1 1 0` and `0.78rem` text so all 3 tabs remain side by side in one row.

---

## 4. Findings

### High Severity

1. **Mobile & tablet horizontal overflow on My Profile activity stats grid** — **[Live-verified]** + **[Source inspection]**
   - **Affected:** `/profile` (`app/templates/member/profile.html:174`, `app/static/css/style.css:1284-1286, 1362-1365`)
   - **Details & Impact:** The `Your Club Activity` grid sets inline `style="grid-template-columns: repeat(3, minmax(0, 1fr));"`, which overrides the `2-column` rules in `@media (max-width: 1024px)` and `@media (max-width: 640px)`. At `768px`, cards shrink to `221.6px` and wrap labels; at `390px`, cards shrink to `105.33px`, causing `UPCOMING REGISTRATIONS` and `UNREAD NOTIFICATIONS` to overflow outside the cream cards and create a horizontal scrollbar on the entire page.

2. **Invisible or low-contrast keyboard focus rings on multiple interactive surfaces** — **[Live-verified]** (`Sign Up` inside lime box) + **[Source inspection]** (form inputs, active admin pill, pink-band buttons)
   - **Affected:** `/events/<id>` `.lime-registration-box`, all forms (`.form-input:focus`, `.form-textarea:focus`), active `Admin Dashboard` nav link, and dark buttons on pink bands (`app/static/css/style.css:56-67, 176-179, 936-941`; `app/templates/member/event_detail.html:69-109`)
   - **Details & Impact:**
     - `.btn-primary:focus-visible` uses `outline: 3px solid var(--hc-lime)` (`#C2D345`). Inside `.lime-registration-box` (`#C2D345`), the focus ring has **`1.00:1` contrast** and is completely invisible (confirmed live on `/events/3` and `/events/1`).
     - `.form-input:focus` and `.form-textarea:focus` use `3px solid var(--hc-lime)` against `#FCFCEE` cream (**`1.60:1`**), failing WCAG 2.1 SC 1.4.11 (`3:1` minimum).
     - `.event-tab.is-active:focus-visible` and `.btn-primary:focus-visible` on `#FAC6E6` pink render `#C2D345` against `#FAC6E6` (**`1.13:1`** outer contrast).
     - `.account-link-admin.is-active` is omitted from the light-ring override list (`style.css:61-64`), so it receives a dark-brown outline against a dark-brown pill (**`1.00:1`**).

### Medium Severity

3. **Admin Manage Events table overflows its container even at `1280px` desktop width** — **[Live-verified]**
   - **Affected:** `/admin/` (`app/templates/admin/dashboard.html:52-125`, `app/static/css/style.css:1050-1123`)
   - **Details & Impact:** With 7 columns, `padding: 0.95rem 1rem`, and `white-space: nowrap` on dates, prices, counts, and `.table-actions`, `<table class="data-table">` renders at `1157.19px` inside a `1132px` `.table-wrap` (`+25.19px` overflow at `1280×900`). This forces a horizontal scrollbar on desktop and clips the right edge of the `Cancel` button until scrolled. On tablet (`768px`) and mobile (`390px`), horizontal scrolling works without breaking the page, but offers no visual scroll cue or stacked mobile card layout.

4. **Reversed destructive/safe button order between Cancel Modal and Cancel Fallback Page** — **[Live-verified]** + **[Source inspection]**
   - **Affected:** `/admin/` cancel `<dialog>` (`app/templates/admin/dashboard.html:237-240`) vs. `/admin/events/<id>/cancel` (`app/templates/admin/cancel_event.html:43-46`)
   - **Details & Impact:** The modal places `[Keep Event (secondary)]` on the left and `[Confirm Cancellation (danger)]` on the right (`justify-content: flex-end`), whereas the dedicated `/cancel` page places `[Confirm Cancellation (danger)]` on the left and `[Keep Event (secondary)]` on the right. Inconsistent placement increases the risk of accidental event cancellations.

5. **Guest header crowds and wraps on mobile (`390px`) with no mobile menu or compact layout** — **[Live-verified]** + **[Source inspection]**
   - **Affected:** `/login`, `/register` (`app/templates/base.html:64-73`, `app/static/css/style.css:102-108, 1295-1335`)
   - **Details & Impact:** `.guest-nav` uses inline styles (`style="display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap;"`) and has no mobile rules. At `390px`, `HORIZON CLUB` breaks onto two lines (`145.71×63.35px`) while `Log In` and `Create Account` stack vertically on the right (`112.64px` total header height). Additionally, `Create Account` renders identically (`.btn-primary.btn-sm`) on both `/login` and `/register` with no active-page visual cue on `/register`.

6. **Missing `<h1>` landmark heading on error pages (`403`, `404`, `400`, `401`, `413`)** — **[Live-verified]** (`403`, `404`) + **[Source inspection]**
   - **Affected:** `app/templates/errors/403.html:9`, `app/templates/errors/404.html:9`
   - **Details & Impact:** Both templates render the page's primary error title as an `<h2>` inside `.empty-state` with no `<h1>` anywhere in the document (the header brand uses `<span class="club-title">`), breaking heading hierarchy for screen-reader navigation.

7. **Inconsistent action button variants and copy across equivalent workflows** — **[Source inspection]** + **[Live-verified]**
   - **Affected:**
     - **Withdraw action:** Solid dark brown `.btn-primary.btn-block` on `/events/<id>` (`app/templates/member/event_detail.html:97`) vs. red outlined `.btn-outline-danger.btn-block.btn-sm` on `/my-events` (`app/templates/member/my_events.html:77`).
     - **Create event CTA:** `Create Event` (`.btn-lime`) in Admin hero (`dashboard.html:13`), `New Event` (`.btn-primary`) immediately below (`dashboard.html:48`), `Create Event` (`.btn-primary`) on `/events/upcoming` (`events_list.html:14`), and `Publish First Event` in empty state (`events_list.html:92`).
     - **View event CTA:** `View Event` on event cards (`events_list.html:78`, `my_events.html:71`), `View Event Details` on notifications (`notifications.html:56`), and `View` in admin table (`dashboard.html:105`).
     - **Back link on cancelled events:** `event_detail.html:8` routes `← Back to Events` to `member.past_events` whenever `not event.is_upcoming`, even though cancelled events are excluded from `Past Events` (users coming from `My Events` or `Admin Dashboard` land on a list that does not contain the event).

8. **Form accessibility gaps on server-validated (`novalidate`) forms** — **[Source inspection]**
   - **Affected:** `app/templates/auth/login.html`, `auth/register.html`, `member/profile.html`, `admin/event_form.html`, `admin/dashboard.html`
   - **Details & Impact:**
     - Forms disable native browser validation via `novalidate` and render a top `.alert-error` summary, but invalid inputs do not receive `aria-invalid="true"` or `aria-describedby` linking them to field-level errors or `.form-hint` text.
     - Visual asterisks `<span class="required-mark">*</span>` lack `aria-hidden="true"`, causing screen readers to announce "star" alongside the native `required` attribute.
     - On `/register` (**[Live-verified]**), submitting a short password together with an already-taken username (`admin` + `123`) only displays the password-length error because `register_user` (`app/services.py:67-76`) short-circuits format validation before querying username uniqueness, requiring two round trips to discover both problems.

### Low Severity

9. **Navigation ARIA & hover-state inconsistencies** — **[Live-verified]** + **[Source inspection]**
   - **Affected:** `app/templates/base.html:33-49, 66, 78-94`, `app/static/css/style.css:166-179`
   - **Details & Impact:** Active `.event-tab` links include `aria-current="page"`, while active `.account-link` items omit `aria-current="page"`. In addition, because `.account-link-admin.is-active` (line 176) follows `.account-link-admin:hover` (line 172) with equal specificity, hovering the active dark-brown `Admin Dashboard` pill produces no visual hover change (confirmed live).

10. **Redundant keyboard Tab stops & link announcements on event cards** — **[Source inspection]**
    - **Affected:** `app/templates/member/events_list.html:22-80`, `app/templates/member/my_events.html:22-72`
    - **Details & Impact:** Every event card renders three separate `<a>` elements pointing to the exact same `/events/<id>` URL (the image wrapper, the heading, and the `View Event` button), tripling Tab keystrokes for keyboard users. The image link also sets `aria-label="View {{ event.title }}"` around `<img alt="{{ event.title }}">`, duplicating the event name.

11. **Duplicated template markup & scattered inline styles** — **[Source inspection]**
    - **Affected:**
      - `base.html:32-50` & `77-95`: Account navigation links duplicated verbatim between desktop nav and mobile drawer.
      - `member/events_list.html:21-82` & `member/my_events.html:21-82`: Event card markup duplicated (and subtly diverges: `events_list.html` includes a `Places` row whereas `my_events.html` omits it).
      - `auth/register.html`, `member/profile.html`, `admin/dashboard.html`, `admin/event_form.html`: Error alert markup duplicated 4 times with inconsistent headings (`"Please fix the following:"` vs. `"Please correct the following errors:"`).
      - `member/profile.html:125-152` & `admin/event_form.html:141-169`: Upload preview widget duplicated; `.upload-preview-row` hardcodes `grid-template-columns: 1fr 150px` (`style.css:964`), leaving a `38px` gap beside the `112×112px` `.is-square` preview box on `/profile`.
      - `25+` inline `style="..."` attributes across templates introduce unshared spacing/width overrides (e.g., `max-width: 780px` on `event_form.html:27` vs. `640px` on `cancel_event.html:10`).

12. **Theme configurability gaps & unused CSS custom properties** — **[Source inspection]**
    - **Affected:** `app/static/css/style.css:9-14, 173, 465, 475, 619, 878, 969, 1082`, `app/templates/base.html:12-18`, `club_config.json`
    - **Details & Impact:**
      - Three CSS variables declared in `:root` (`--hc-border`, `--hc-border-strong`, `--hc-success-bg`) are unused anywhere in `style.css`.
      - Hover fills (`#b5c639`, `#b4c637`, `#7f1515`), placeholder gradients (`#d2e064`, `#d1e05f`), and borders/tints (`rgba(61, 30, 22, ...)`, `rgba(250, 198, 230, 0.18)`, `rgba(194, 211, 69, 0.16)`) are hardcoded rather than derived from the configured tokens. `--hc-brown-soft` (`#633D32`) is not overridden in `base.html:12-18`. If a club rebrands to a non-pink/non-brown palette via `club_config.json`, these hardcoded values will clash.

13. **Missing reduced-motion support & progressive-enhancement JS rough edges** — **[Source inspection]**
    - **Affected:** `app/static/css/style.css:153, 254, 425, 433, 591-596`, `app/static/js/main.js:5-92`
    - **Details & Impact:**
      - No `@media (prefers-reduced-motion: reduce)` rule disables `.event-card:hover` translation or transitions.
      - `main.js` calls `URL.createObjectURL(file)` (`line 33`) without revoking prior object URLs, fails silently if a user picks a non-image file (`lines 29-31`), and does not update the preview box when `Remove current photo` / `Remove current event photo` is toggled.
      - The mobile account drawer does not close on `Escape` or outside click (`lines 8-14`), and the cancel `<dialog>` does not close on backdrop click (`lines 61-92`).

---

## 5. Uninspected Screens & States

The following screens and UI states were **not** inspected live in the running application because triggering them would have required mutating local database records (`data/club.db`), creating/cancelling events, or crafting failing uploads/CSRF requests; they were reviewed via **[Source inspection]** only:

| Screen / State | Why Not Inspected Live | Source File(s) Reviewed |
| --- | --- | --- |
| **Populated `My Events` cards (`Upcoming`, `Past`, `Cancelled` badges + inline `Withdraw` button + cancellation reason box)** | Local DB has `0` rows in `Registrations`; signing up would mutate DB state. | `app/templates/member/my_events.html:18-84` |
| **Event Details: `Signed Up` (`Withdraw`), `Full` (disabled `Event Full`), and `Cancelled` (banner + reason) states** | Local DB has `0` registrations, `0` full events, and `0` cancelled events. | `app/templates/member/event_detail.html:25-48, 83-104` |
| **Unread Notifications (`.unread-pill` in desktop header & mobile `Menu` button, `Mark All as Read`, per-item `Mark as Read`, `.notification-item.unread` left border)** | Local DB's single notification for `admin` is already marked read (`is_read = 1`), and `member` has `0` notifications. | `app/templates/base.html:41-43, 60-62, 86-88`; `app/templates/member/notifications.html:22-27, 37-64` |
| **Populated `Current Events` card grid** | No events in local DB are scheduled for today (`2026-12-12`). | `app/templates/member/events_list.html:18-84` |
| **Empty `Upcoming Events`, empty `Past Events`, and empty Admin `Manage Events` states** | Local DB contains 3 upcoming and 2 past events. | `app/templates/member/events_list.html:85-95`; `app/templates/admin/dashboard.html:126-132` |
| **Admin Dashboard: `Recent Announcements` list & `Cancelled` table rows** | Local DB has `0` announcements and `0` cancelled events. | `app/templates/admin/dashboard.html:79-83, 95-96, 145-162` |
| **My Profile: uploaded avatar state (`current_user.avatar_url`), `Remove current photo` checkbox, and profile validation error alert** | Neither `admin` nor `member` has an uploaded avatar in local DB; uploading/saving would mutate DB and `data/uploads/`. | `app/templates/member/profile.html:22-23, 69-78, 137-151` |
| **Live client-side file upload preview (`URL.createObjectURL`)** | Requires selecting a local file in the file chooser; audited via JS source only. | `app/static/js/main.js:17-51` |
| **Flash notification banner (`.flash-band` / `.alert-success`)** | Only rendered after a mutating POST redirect (e.g., registration, sign-up, event publish, profile save, logout). | `app/templates/base.html:126-138`; `app/static/css/style.css:364-406` |
| **Error screens `400 Bad Request` (CSRF failure), `401 Unauthorized` (unauthenticated POST), and `413 File Too Large`** | Require malformed/unauthenticated POST requests or >5 MB upload payloads. | `app/__init__.py:72-104`; `app/routes/__init__.py:57-88`; `app/templates/errors/403.html` |
| **Exact computed font-family & image `naturalWidth` via DOM JS APIs** | Browser audit tool disables arbitrary JS `evaluate`; typography and images were verified visually via screenshots and HTTP `200` responses instead. | `app/templates/base.html:9`; `app/static/css/style.css:16-17` |
