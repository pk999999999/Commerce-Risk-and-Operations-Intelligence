# Deploy the web application on Vercel

Import the repository root in Vercel, select FastAPI, and deploy from `main`.
Vercel serves the storefront at `/` and `/shop`, and the retailer workspace at `/retailer`. The routes in `vercel.json` serve the web files directly and send API requests to `main.py`. The deployment uses `requirements.txt` for Python dependencies.

## Database

For development with the PostgreSQL database stored on your computer, use
Docker Compose and open `http://localhost:8000`. Vercel functions run remotely
and cannot access your local database volume. With no `DATABASE_URL`, the
deployed pages and static assets can load, while database-backed routes return
HTTP 503.

Provision a PostgreSQL database reachable from Vercel. Set `DATABASE_URL` to
its connection string and `TOKEN_SECRET` to a unique random secret of at least
32 characters in the Vercel project environment settings. Set `APP_ENV=production`
and `PUBLIC_BASE_URL` to the HTTPS deployment origin.

Before using the application, initialize the database from a trusted local
checkout with the same environment variables set in your shell:

```powershell
python -m pip install -r requirements.txt
python -m app.init_db
```

This applies the idempotent PostgreSQL schemas. Vercel skips schema changes on
function startup. Run the migration again after schema updates. Keep connection
strings and secrets out of Git.

## Optional services

Set `GOOGLE_CLIENT_ID` and register the HTTPS origin with Google for Google
sign-in. Password registration requires `SMTP_HOST`, `SMTP_PORT`,
`SMTP_FROM`, `SMTP_USER`, and `SMTP_PASSWORD`. Product images uploaded on
Vercel are stored in PostgreSQL.

Analytics and alert search require separately hosted ClickHouse and
Elasticsearch and their connection settings. The Kafka, Spark, and Airflow
processing stack runs separately using the existing Compose or container
deployment. Vercel hosts the web application and API only.

Visit `/health` to check PostgreSQL connectivity and `/shop` to open the store.
For CLI deployment, run `npx vercel` from the repository root, then
`npx vercel --prod` when the production environment is configured.
