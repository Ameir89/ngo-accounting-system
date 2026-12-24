# README.md
# NGO Accounting System

A comprehensive financial management solution designed specifically for non-governmental organizations, charities, and non-profit entities.

## 🌟 Features

- **Multi-level Chart of Accounts** with hierarchical structure
- **Double-entry bookkeeping** with automated journal entries
- **Multi-currency support** with real-time exchange rates
- **Grant and funding management** with utilization tracking
- **Project-based accounting** with cost center allocation
- **Fixed asset management** with automated depreciation
- **Comprehensive reporting** and analytics
- **Multi-language support** (English/Arabic) with RTL
- **Role-based access control** and audit trails

## 🚀 Quick Start

### Using Docker (Recommended)

```bash
git clone <repository-url>
cd ngo-accounting-system
cp .env.production.example .env   # then replace every CHANGE_ME value
docker-compose up -d
docker-compose exec backend python database_setup.py create
```

### Manual Setup

```bash
# Backend
cd backend
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r ../requirements.txt
python database_setup.py create
python app.py

# Frontend
cd frontend
npm install
npm start
```

## 🌐 Access

- **Frontend**: http://localhost:3000
- **Backend API**: http://localhost:5000
- **Initial Login**: username `admin`. The password is taken from `ADMIN_PASSWORD` when running `database_setup.py`,
  or a random one is generated and printed once. Change it after the first login.

## 🔐 Configuration & upgrades

- Copy `.env.production.example` and replace every `CHANGE_ME`. In production the backend refuses to
  start without strong `SECRET_KEY` / `JWT_SECRET_KEY` values.
- Behind nginx set `TRUSTED_PROXY_COUNT=1`; set `FORCE_HTTPS=true` only once TLS is in place.
- `CORS_ORIGINS`: comma-separated list of allowed browser origins (not needed when nginx serves the
  frontend and proxies `/api` on the same origin).
- Frontend: set `REACT_APP_API_URL` (e.g. in `frontend/.env.local`) to the backend URL including `/api/v1`.
- Existing databases: run `python database_setup.py sync-roles` after upgrading. It adds new tables
  (token revocation) and updates the default role permissions; custom roles are not changed.

## 🧪 Tests

```bash
cd backend
python -m pytest
```

CI (`.github/workflows/ci.yml`) runs the backend tests and a frontend production build on every push and PR.

## 📚 Documentation

- [User Manual](docs/user-manual.md)
- [API Documentation](docs/api-documentation.yaml)
- [Deployment Guide](docs/deployment-guide.md)
- [Developer Guide](docs/developer-guide.md)

## 🤝 Contributing

Please read our [contributing guidelines](CONTRIBUTING.md) before submitting pull requests.

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.