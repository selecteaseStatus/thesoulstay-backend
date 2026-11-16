# The Soul Stay backend

The Django backend implements Google OpenID Connect with a server-side authorization-code flow. The Google client secret never goes to the browser.

## Local setup

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py runserver 8000
```

Fill `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in `.env` before testing sign-in. Run the Next.js frontend on `http://localhost:3000`.

## PostgreSQL

For the local passwordless PostgreSQL database, set this in `.env`:

```env
DB_NAME=thesoulstays
DB_USER=harshtripathi
DB_PASSWORD=
DB_HOST=
DB_PORT=
DB_CONN_MAX_AGE=60
DB_SSLMODE=disable
```

An empty `DB_HOST` makes Django use PostgreSQL's local Unix socket. For a remote or managed database, fill `DB_HOST`, `DB_PORT`, and `DB_PASSWORD`, then use the provider's required `DB_SSLMODE`, such as `require`.

Verify the configured database before migrating:

```bash
python manage.py check --database default
python manage.py shell -c "from django.db import connection; print(connection.vendor, connection.settings_dict['NAME'])"
python manage.py migrate
```

The second command should print `postgresql thesoulstays`. If `DB_NAME` is not set, development falls back to SQLite.

## Google Cloud configuration

1. Create or select a Google Cloud project.
2. Open **Google Auth Platform** and configure Branding, Audience, and Data Access.
3. Request only `openid`, `email`, and `profile` for this login flow.
4. If the app is External and still in Testing, add every account that should be able to sign in under **Test users**.
5. Create a client under **Clients** with application type **Web application**.
6. Add this exact authorized redirect URI for local development:

   `http://localhost:8000/api/auth/google/callback/`

7. Add `http://localhost:3000` as an authorized JavaScript origin. The current server-side flow does not expose the client secret or require browser token handling, but registering the frontend origin keeps the web client ready for Google Identity Services later.
8. Copy the generated Client ID and Client Secret into `backend/.env`.

For production, add the real HTTPS frontend origin and the exact HTTPS backend callback URI. Update `FRONTEND_URL`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`, `GOOGLE_REDIRECT_URI`, and cookie security settings in the production environment.

## Routes

- `GET /api/auth/google/start/` — begins Google login
- `GET /api/auth/google/callback/` — verifies the Google response and creates the session
- `GET /api/auth/me/` — returns the signed-in guest
- `POST /api/auth/logout/` — clears the session

## Production deployment

The GitHub Actions workflow is stored at `.github/workflows/deploy.yml` inside
the backend repository. A successful push to `main` creates this server layout:

```text
~/config/.env                          # persistent, never committed
~/backend/release-YYYYMMDD-HHMMSS-sha/ # immutable release
~/current/backend -> latest release    # active symlink
```

The active release and three previous releases are retained. Deployment installs
an isolated virtual environment, runs Django checks, migrations, and
`collectstatic`, removes generated Python bytecode, stops the previous Gunicorn
process, switches the symlink atomically, and starts a clean process. Pip caching
is disabled in GitHub Actions and on the deployment server.

Before the first deployment, copy the production environment to the server:

```bash
mkdir -p ~/backend ~/current ~/config ~/.deploy
nano ~/config/.env
chmod 600 ~/config/.env
```

Configure these GitHub repository secrets under **Settings → Secrets and
variables → Actions**:

- `DEPLOY_HOST`
- `DEPLOY_USER`
- `DEPLOY_SSH_KEY`
- `DEPLOY_KNOWN_HOSTS`

Optional repository variables:

- `DEPLOY_PORT` (default `22`)
- `BACKEND_PORT` (default `8000`)
- `BACKEND_SYSTEMD_SERVICE` (for example `soulstay-backend`; when empty, PM2 is used)

The deploy server requires `python3`, `python3-venv`, `curl`, and either the
configured systemd service or PM2. The production `.env` must contain database,
Google OAuth, Razorpay, Zoho SMTP, S3, allowed-host, CORS, and secure-cookie
settings. It is symlinked into each release and is never included in the archive.

## One-time PostgreSQL 17 server setup

Local development currently uses PostgreSQL 17.4. Install the matching major
version, PostgreSQL 17, once on the Ubuntu server before the first deployment.
Do not install or reconfigure PostgreSQL during every application deployment.

Using the official PostgreSQL Apt repository as `root`:

```bash
apt update
apt install -y postgresql-common ca-certificates curl
/usr/share/postgresql-common/pgdg/apt.postgresql.org.sh
apt update
apt install -y postgresql-17 postgresql-client-17
systemctl enable --now postgresql
sudo -u postgres psql -c "SELECT version();"
```

Create a dedicated login role. `--pwprompt` keeps the password out of shell
history and asks for it twice:

```bash
sudo -u postgres createuser --login --pwprompt thesoulstay_app
sudo -u postgres createdb --owner=thesoulstay_app thesoulstays
```

Verify password authentication over the local TCP socket:

```bash
psql -h 127.0.0.1 -p 5432 -U thesoulstay_app -d thesoulstays -W \
  -c "SELECT current_database(), current_user, version();"
```

Put the same credentials in `~/config/.env`:

```env
DB_NAME=thesoulstays
DB_USER=thesoulstay_app
DB_PASSWORD=replace-with-the-password-entered-above
DB_HOST=127.0.0.1
DB_PORT=5432
DB_CONN_MAX_AGE=60
DB_SSLMODE=disable
```

Keep PostgreSQL bound to localhost and do not open port 5432 in the public
firewall. The deployment runs `python manage.py migrate --noinput` to create and
upgrade the application schema after the database connection succeeds.
