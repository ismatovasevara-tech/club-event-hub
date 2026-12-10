# Horizon Club — Club Event Management Website

A configurable, single-club event management web application with **Member** and **Admin** roles, built with Python, Flask, Jinja2, Argon2id password hashing, and SQLite.

## Key Features

- **Public Member Self-Registration & Secure Auth**: Anyone can visit the site and click **Create Account** (`/register`) to register as a **Member** and immediately start browsing and signing up for events. Passwords are stored as salted **Argon2id** hashes in a dedicated SQLite database (`data/club.db`, outside `app/static/`). Sessions use `HttpOnly`, `SameSite=Lax` (and `Secure` over HTTPS) cookies backed by server-side session tokens.
- **Member Dashboard & Profile**: Responsive English interface featuring **Upcoming Events**, **Current Events**, **Past Events**, **My Events** (`Upcoming`, `Past`, `Cancelled`), **Notifications** (unread counter + mark-as-read), and **My Profile** (editable First Name, Last Name, Bio, Profile Photo, and Log Out).
- **Atomic Capacity Enforcement**: Event sign-up and withdrawal execute inside `BEGIN IMMEDIATE` SQLite transactions so concurrent requests for the last remaining place cannot oversell an event.
- **Admin Dashboard**: Create, edit, and cancel upcoming events (with event photo uploads, confirmation dialog, and optional cancellation reason), view confirmed participants, and send custom announcements to all members.
- **Configurable Branding & Time Zone**: Customize the club name, category, tagline, palette colors, logo mark, and IANA time zone (defaults to `Asia/Tashkent` and `UZS`) via `club_config.json` or environment variables.

---

## Deploying Publicly (So Anyone Can Register & Use the Site)

Because this app stores its SQLite database (`club.db`) and uploaded event/profile photos on disk, deploy it on any host that supports a **persistent disk/volume** (such as **Render**, **Railway**, or any **Docker / Linux VPS**).

All persistent files automatically live inside the parent folder of `DATABASE_PATH` (for example, mounting a volume at `/var/data` and setting `DATABASE_PATH=/var/data/club.db` persists the database, signing key, and `/var/data/uploads/`).

### Option A — Deploy on Render (Fastest, Using `render.yaml`)

1. Push this project folder to a GitHub or GitLab repository.
2. In [Render](https://render.com), click **New** → **Blueprint** and connect your repository.
3. Render automatically reads [`render.yaml`](render.yaml), configures Docker + HTTPS + a persistent `/var/data` disk + `/healthz` health check, and prompts you for:
   - `INITIAL_ADMIN_USERNAME` (e.g., `admin`)
   - `INITIAL_ADMIN_PASSWORD` (choose a strong password, at least 6 characters)
4. Click **Apply**. Once deployed, Render gives you a permanent HTTPS URL (e.g., `https://horizon-club-events.onrender.com`).
5. Share that URL with your club members—they can click **Create Account** to register themselves as members immediately. (You can remove `INITIAL_ADMIN_PASSWORD` from Render's environment variables after first boot.)

### Option B — Deploy on Railway

1. Push this project to GitHub and create a **New Project** → **Deploy from GitHub Repo** in [Railway](https://railway.app).
2. Add a **Volume** mounted at `/var/data`.
3. Set these **Variables** (see [`.env.example`](.env.example)):
   - `DATABASE_PATH=/var/data/club.db`
   - `SECRET_KEY=<generate a long random hex string>`
   - `SESSION_COOKIE_SECURE=true`
   - `TRUST_PROXY=true`
   - `CLUB_TIMEZONE=Asia/Tashkent`
   - `INITIAL_ADMIN_USERNAME=admin`
   - `INITIAL_ADMIN_PASSWORD=<strong password>`
4. Railway detects [`Dockerfile`](Dockerfile) (or [`Procfile`](Procfile)), initializes the database, creates your first admin, and publishes your HTTPS URL.

### Option C — Deploy with Docker on Any VPS

```bash
docker build -t horizon-club .
docker run -d \
  --name horizon-club \
  --restart unless-stopped \
  -p 5000:5000 \
  -v horizon_club_data:/var/data \
  -e SECRET_KEY="$(openssl rand -hex 32)" \
  -e SESSION_COOKIE_SECURE=true \
  -e TRUST_PROXY=true \
  -e INITIAL_ADMIN_USERNAME=admin \
  -e INITIAL_ADMIN_PASSWORD="choose-a-strong-password" \
  horizon-club
```

Put Nginx or Caddy in front of port `5000` to serve automatic HTTPS (Let's Encrypt).

> **Important SQLite note:** Always keep Gunicorn at `--workers 1` with `--threads 8` (already configured in `docker-entrypoint.sh` and `Procfile`). This gives fast multi-threaded request handling while avoiding multi-process SQLite locking overhead.

---

## Local Setup & Development

### 1. Install Dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. Initialize the Database & Create the First Admin

```powershell
.\.venv\Scripts\python.exe manage.py init-db
.\.venv\Scripts\python.exe manage.py create-admin --username admin
```

*(Optional)* Populate sample Horizon Club events:

```powershell
.\.venv\Scripts\python.exe manage.py seed-demo
```

### 3. Configure Club Name, Branding, and Time Zone

Edit [`club_config.json`](club_config.json) or set environment variables (see [`.env.example`](.env.example)):

| Environment Variable | Default | Description |
| --- | --- | --- |
| `CLUB_NAME` | `Horizon Club` | Display name of the club |
| `CLUB_TAGLINE` | `Creative workshops, meetups, and social gatherings` | Footer & login tagline |
| `CLUB_CATEGORY` | `Community` | Club type (`Sports`, `Arts`, `Academic`, `Community`, etc.) |
| `CLUB_LOGO_MARK` | `HC` | 1–4 character emblem used in placeholders |
| `CLUB_PINK_COLOR` | `#FAC6E6` | Primary background band color |
| `CLUB_ACCENT_COLOR` | `#C2D345` | Accent highlight band color |
| `CLUB_CREAM_COLOR` | `#FCFCEE` | Card and form panel color |
| `CLUB_PRIMARY_COLOR` | `#3D1E16` | Headings, ink, and primary button color |
| `CLUB_TIMEZONE` | `Asia/Tashkent` | IANA time zone for display and Upcoming/Past transitions |
| `CLUB_CURRENCY` | `UZS` | Currency label (`0` displays as `Free`) |
| `DATABASE_PATH` | `data/club.db` | SQLite database path (keep outside `app/static/`) |
| `SECRET_KEY` | Auto-generated in `data/.secret_key` | Flask secret key |
| `SESSION_COOKIE_SECURE` | `false` | Set `true` in production over HTTPS |
| `TRUST_PROXY` | `false` | Set `true` behind Render/Railway/Nginx/Caddy reverse proxies |

### 4. Start Locally

```powershell
.\.venv\Scripts\python.exe run.py
```

Open http://127.0.0.1:5000 in your browser.

To serve on your local Wi-Fi network using Waitress on Windows:

```powershell
$env:HOST="0.0.0.0"
$env:PORT="5000"
$env:USE_WAITRESS="true"
.\.venv\Scripts\python.exe run.py
```

### 5. Run Verification Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
