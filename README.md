# MOROUR QR — Mobile MVP

Arabic, mobile-first vehicle QR manager built with FastAPI + SQLite.

## Run locally
Python 3.10+ is recommended.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export MOROUR_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
uvicorn app:app --host 0.0.0.0 --port 8000
```
Open http://127.0.0.1:8000.

## Features
- Phone + password account registration/login.
- Multiple vehicles per account; separate random QR token per vehicle.
- QR contains only an opaque token, never personal or plate data.
- Public scan page reveals no owner information.
- SQLite scan audit log; Arabic RTL mobile-first interface; basic PWA shell.
- Official-portal handoff; no credential scraping or OTP/CAPTCHA bypass.

## Not implemented
- Real SMS OTP, OCR, government fines API/live fines, admin console, payment processing.
- Production hosting/domain/HTTPS or production-grade database.

## Important before real use
This repository is an MVP starter, not an official government service. It is NOT ready for production or real personal data. Before deployment, implement persistent managed PostgreSQL (the current app still uses a local SQLite file), CSRF protection, rate limiting, phone verification/OTP, password reset, backups, monitoring, and an independent security/privacy review. Set a strong MOROUR_SECRET and HTTPS. Obtain lawful documented API access for any government data. Complete Egyptian privacy/data-protection review before collecting identity or license documents.

## Docker note
Docker/Caddy sample files are included as a starting point for a separately provisioned server with a domain and HTTPS. They do not provision hosting or publish the service. Do not use the sample compose setup for production until database persistence and security controls are completed.
