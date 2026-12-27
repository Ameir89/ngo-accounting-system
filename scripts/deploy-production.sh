#!/bin/bash
# scripts/deploy-production.sh

set -euo pipefail

# Configuration
REPO_URL="https://github.com/your-org/ngo-accounting-system.git"
DEPLOY_DIR="/opt/ngo-accounting"
BACKUP_DIR="/opt/backups"
BRANCH="main"
DOMAIN="your-domain.com"
RELEASES_DIR="$BACKUP_DIR/releases"
RECORDED_THIS_RUN=false

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

log() {
    echo -e "${GREEN}[$(date +'%Y-%m-%d %H:%M:%S')] $1${NC}"
}

warn() {
    echo -e "${YELLOW}[$(date +'%Y-%m-%d %H:%M:%S')] WARNING: $1${NC}"
}

error() {
    echo -e "${RED}[$(date +'%Y-%m-%d %H:%M:%S')] ERROR: $1${NC}"
    exit 1
}

info() {
    echo -e "${BLUE}[$(date +'%Y-%m-%d %H:%M:%S')] INFO: $1${NC}"
}

# Pre-deployment checks
check_prerequisites() {
    log "Checking prerequisites..."
    
    # Check if running as non-root
    if [[ $EUID -eq 0 ]]; then
        error "This script should not be run as root"
    fi
    
    # Check Docker
    if ! command -v docker &> /dev/null; then
        error "Docker is not installed"
    fi
    
    # Compose v2 ("docker compose" or docker-compose 2.x): ps --status is used below
    if ! docker compose version &> /dev/null && ! docker-compose version 2>/dev/null | grep -q 'v\?2\.'; then
        error "Docker Compose v2 is not installed"
    fi
    
    # Check if user is in docker group
    if ! groups $USER | grep -q docker; then
        error "User $USER is not in docker group"
    fi
    
    # Check disk space (need at least 5GB)
    available_space=$(df / | awk 'NR==2 {print $4}')
    if [ $available_space -lt 5242880 ]; then  # 5GB in KB
        error "Insufficient disk space. Need at least 5GB available."
    fi
    
    log "Prerequisites check passed"
}

# docker compose v2 plugin, or the older docker-compose binary
# A value from .env (without sourcing the file, whose values may contain spaces)
# Backups are encrypted with BACKUP_ENCRYPTION_KEY (Phase 8). Refuse to deploy
# with the example placeholder, or with encryption required but no key.
check_backup_key() {
    local key required
    key="$(env_value BACKUP_ENCRYPTION_KEY)"
    required="$(env_value BACKUP_REQUIRE_ENCRYPTION)"
    if [ "$key" = "CHANGE_ME" ]; then
        error "BACKUP_ENCRYPTION_KEY is still CHANGE_ME in .env: generate a key (see .env.production.example) and keep a copy off the server"
    fi
    if [ -z "$key" ] && [ "$required" = "true" ]; then
        error "BACKUP_REQUIRE_ENCRYPTION=true but BACKUP_ENCRYPTION_KEY is empty"
    fi
    [ -n "$key" ] || warn "BACKUP_ENCRYPTION_KEY is not set: backups are NOT encrypted"
}

env_value() {
    grep -E "^$1=" .env 2>/dev/null | tail -n 1 | cut -d= -f2- || true
}

compose() {
    if docker compose version &> /dev/null; then
        docker compose -f docker-compose.prod.yml "$@"
    else
        docker-compose -f docker-compose.prod.yml "$@"
    fi
}

backend_running() {
    [ -d "$DEPLOY_DIR/.git" ] && (cd "$DEPLOY_DIR" && compose ps --status running backend 2>/dev/null | grep -q backend)
}

db_revision() {
    # Current Alembic revision of the production database ("" if unknown)
    compose exec -T backend python database_setup.py status 2>/dev/null \
        | python3 -c 'import json,sys; t=sys.stdin.read(); print(json.loads(t[t.index("{"):]).get("current") or "")' \
        2>/dev/null || true
}

# Record what is running now, and back it up, before anything changes.
# A release record ($RELEASES_DIR/<stamp>.env, "last" points to the newest)
# holds the commit, the database revision and the backup manifest: it is what
# "rollback" goes back to.
record_current_release() {
    mkdir -p "$RELEASES_DIR"
    if ! backend_running; then
        info "No running release to record (first installation)"
        return
    fi
    cd "$DEPLOY_DIR"
    log "Recording the current release and taking a backup..."
    local stamp commit revision manifest
    stamp="$(date +%Y%m%d_%H%M%S)"
    commit="$(git rev-parse HEAD)"
    revision="$(db_revision)"

    # Online, consistent backup: database snapshot + attachments + manifest
    # (no downtime; see backend/services/backup_service.py)
    manifest="$(compose exec -T backend python database_setup.py backup \
        | python3 -c 'import json,sys; t=sys.stdin.read(); print(json.loads(t[t.index("{"):])["manifest"])')" \
        || error "Pre-deployment backup failed: deployment stopped, nothing was changed"

    cat > "$RELEASES_DIR/$stamp.env" << EOF
RELEASE_STAMP=$stamp
PREVIOUS_COMMIT=$commit
PREVIOUS_DB_REVISION=$revision
BACKUP_MANIFEST=$DEPLOY_DIR/backups/$manifest
EOF
    ln -sfn "$RELEASES_DIR/$stamp.env" "$RELEASES_DIR/last"
    RECORDED_THIS_RUN=true
    log "Release recorded: commit ${commit:0:12}, database revision ${revision:-?}, backup $manifest"

    # Release records are small; keep the last 20
    ls -1t "$RELEASES_DIR"/*.env 2>/dev/null | tail -n +21 | xargs -r rm -f
}

# The production nginx serves ./frontend/build (docker-compose.prod.yml):
# build it from the checked-out commit with the build stage of
# docker/Dockerfile.frontend and swap it in.
build_frontend() {
    log "Building the frontend..."
    local image="ngo-frontend-build:$(git rev-parse --short HEAD)" container
    docker build -f docker/Dockerfile.frontend --target build -t "$image" .
    container="$(docker create "$image")"
    rm -rf frontend/build.new
    docker cp "$container:/app/build" frontend/build.new
    docker rm "$container" > /dev/null
    rm -rf frontend/build.old
    [ -d frontend/build ] && mv frontend/build frontend/build.old
    mv frontend/build.new frontend/build
    rm -rf frontend/build.old
}

# Deploy application
deploy_application() {
    local ref="${1:-origin/$BRANCH}"
    log "Deploying $ref..."

    sudo mkdir -p "$DEPLOY_DIR"
    sudo chown "$(whoami):$(whoami)" "$DEPLOY_DIR"

    local first_install=false
    if [ -d "$DEPLOY_DIR/.git" ]; then
        cd "$DEPLOY_DIR"
        git fetch --tags origin
        git checkout --detach "$ref"
    else
        first_install=true
        git clone -b "$BRANCH" "$REPO_URL" "$DEPLOY_DIR"
        cd "$DEPLOY_DIR"
    fi

    if [ ! -f ".env" ]; then
        if [ -f ".env.production" ]; then
            cp .env.production .env
            log "Copied production environment file"
        else
            error "Production environment file (.env.production) not found"
        fi
    fi

    check_backup_key

    build_frontend

    log "Building Docker images..."
    compose build

    log "Starting services..."
    compose up -d

    log "Waiting for the database..."
    for _ in $(seq 1 30); do
        compose exec -T postgres pg_isready -U ngo_user -d ngo_accounting > /dev/null 2>&1 && break
        sleep 2
    done

    if [ "$first_install" = true ]; then
        # Schema, roles, the first administrator (password printed once), chart of accounts
        log "First installation: creating the database..."
        # ADMIN_PASSWORD (optional) goes to this one command only
        admin_password="$(env_value ADMIN_PASSWORD)"
        compose exec -T -e ADMIN_PASSWORD="$admin_password" backend python database_setup.py create
    else
        # Existing data: only apply new migrations (never "create" or "reset")
        log "Applying database migrations..."
        compose exec -T backend python database_setup.py upgrade
    fi

    # Least-privilege application role (backend/scripts/db/least_privilege.sql):
    # tables added by the migrations get the same grants
    app_db_user="$(env_value APP_DB_USER)"
    if [ -n "$app_db_user" ]; then
        log "Granting data access to the application role $app_db_user..."
        compose exec -T backend python database_setup.py grant-app-role "$app_db_user"             || error "Granting privileges to $app_db_user failed"
    fi

    log "Application deployed"
}

# Health checks (error() exits; deploy runs them in a subshell so a failure
# can be followed by an automatic rollback)
run_health_checks() {
    log "Running health checks..."
    
    # Check if all services are running
    services=("nginx" "backend" "postgres" "redis" "celery" "celery-beat")
    for service in "${services[@]}"; do
        if compose ps --status running "$service" | grep -q "$service"; then
            log "$service is running"
        else
            error "$service failed to start"
        fi
    done
    
    # Test database connection
    if compose exec -T postgres psql -U ngo_user -d ngo_accounting -c "SELECT 1;" > /dev/null; then
        log "Database connection test passed"
    else
        error "Database connection test failed"
    fi
    
    # Test Redis connection
    # Redis runs with --requirepass: redis-cli reads the password from REDISCLI_AUTH
    # (a plain "ping" answers NOAUTH and the check always failed)
    if compose exec -T -e REDISCLI_AUTH="$(env_value REDIS_PASSWORD)" redis redis-cli ping | grep -q "PONG"; then
        log "Redis connection test passed"
    else
        error "Redis connection test failed"
    fi
    
    # Test web application. Over HTTPS: port 80 only redirects (301), which
    # curl -f counts as success. -k because the certificate is for DOMAIN,
    # not localhost. /health is answered by the backend (database included).
    max_attempts=30
    attempt=1
    
    while [ $attempt -le $max_attempts ]; do
        if curl -fsk https://localhost/health > /dev/null && curl -fsk https://localhost/ | grep -q 'id="root"'; then
            log "Web application health check passed"
            break
        else
            if [ $attempt -eq $max_attempts ]; then
                error "Web application health check failed after $max_attempts attempts"
            fi
            info "Attempt $attempt/$max_attempts: Web application not ready yet, waiting..."
            sleep 10
            ((attempt++))
        fi
    done
    
    # Test API endpoint
    if curl -fsk https://localhost/api/v1/health | grep -q '"database": *"connected"'; then
        log "API health check passed"
    else
        error "API health check failed"
    fi
    
    log "All health checks passed"
}

# Setup SSL certificate (using Let's Encrypt)
setup_ssl() {
    if [ "$DOMAIN" != "your-domain.com" ]; then
        log "Setting up SSL certificate for $DOMAIN..."
        
        # Install certbot if not present
        if ! command -v certbot &> /dev/null; then
            sudo apt-get update
            sudo apt-get install -y certbot python3-certbot-nginx
        fi
        
        # Stop nginx temporarily
        compose stop nginx
        
        # Get certificate
        sudo certbot certonly --standalone \
            --email admin@$DOMAIN \
            --agree-tos \
            --no-eff-email \
            -d $DOMAIN \
            -d www.$DOMAIN
        
        # Copy certificates to nginx directory
        sudo mkdir -p nginx/ssl
        sudo cp /etc/letsencrypt/live/$DOMAIN/fullchain.pem nginx/ssl/cert.pem
        sudo cp /etc/letsencrypt/live/$DOMAIN/privkey.pem nginx/ssl/key.pem
        sudo chown $(whoami):$(whoami) nginx/ssl/*
        
        # Start nginx again
        compose start nginx
        
        # Setup auto-renewal
        (crontab -l 2>/dev/null; echo "0 12 * * * /usr/bin/certbot renew --quiet --deploy-hook 'cd $DEPLOY_DIR && docker compose -f docker-compose.prod.yml restart nginx'") | crontab -
        
        log "SSL certificate setup completed"
    else
        warn "Skipping SSL setup - update DOMAIN variable in script"
    fi
}

# Setup monitoring
setup_monitoring() {
    log "Setting up monitoring..."
    
    # Create prometheus config
    local metrics_token
    metrics_token="$(grep -E '^METRICS_TOKEN=' .env | cut -d= -f2- || true)"
    [ -n "$metrics_token" ] || warn "METRICS_TOKEN is not set in .env: /metrics is off and Prometheus will not scrape the backend"
    mkdir -p monitoring
    cat > monitoring/prometheus.yml << EOF
global:
  scrape_interval: 15s

scrape_configs:
  - job_name: 'nginx'
    static_configs:
      - targets: ['nginx:80']
  
  - job_name: 'backend'
    static_configs:
      - targets: ['backend:5000']
    metrics_path: '/metrics'
    # /metrics answers only with "Authorization: Bearer <METRICS_TOKEN>"
    authorization:
      type: Bearer
      credentials: '${metrics_token}'
EOF
    # The file holds the token: readable only by the Prometheus container user
    sudo chown 65534:65534 monitoring/prometheus.yml
    sudo chmod 600 monitoring/prometheus.yml
    
    # Setup log rotation
    sudo tee /etc/logrotate.d/ngo-accounting > /dev/null << EOF
$DEPLOY_DIR/logs/*.log {
    daily
    missingok
    rotate 30
    compress
    delaycompress
    notifempty
    create 644 $(whoami) $(whoami)
    postrotate
        docker compose -f $DEPLOY_DIR/docker-compose.prod.yml restart backend
    endscript
}
EOF
    
    log "Monitoring setup completed"
}

# Setup system service
setup_system_service() {
    log "Setting up system service..."
    
    sudo tee /etc/systemd/system/ngo-accounting.service > /dev/null << EOF
[Unit]
Description=NGO Accounting System
Requires=docker.service
After=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=$DEPLOY_DIR
ExecStart=/usr/bin/docker compose -f docker-compose.prod.yml up -d
ExecStop=/usr/bin/docker compose -f docker-compose.prod.yml down
TimeoutStartSec=0

[Install]
WantedBy=multi-user.target
EOF
    
    sudo systemctl daemon-reload
    sudo systemctl enable ngo-accounting.service
    
    log "System service setup completed"
}

# Roll back to the release recorded before the last deploy.
#   rollback               code only; refused if the deploy changed the schema
#   rollback --with-schema also downgrades the database to the recorded revision
#                          (a backup is taken first; data in columns/tables added by
#                          the newer release is dropped)
# For a restore from backup instead (data damaged), see
# docs/operations-runbook.md, "Restore".
rollback() {
    local with_schema=false
    [ "${1:-}" = "--with-schema" ] && with_schema=true
    [ -f "$RELEASES_DIR/last" ] || error "No release record in $RELEASES_DIR: nothing to roll back to"
    # shellcheck disable=SC1091
    source "$RELEASES_DIR/last"
    cd "$DEPLOY_DIR"
    local current_revision
    current_revision="$(db_revision)"
    log "Rolling back to commit ${PREVIOUS_COMMIT:0:12} (database ${PREVIOUS_DB_REVISION:-?}, now ${current_revision:-?})"

    if [ -n "$PREVIOUS_DB_REVISION" ] && [ "$current_revision" != "$PREVIOUS_DB_REVISION" ]; then
        if [ "$with_schema" != true ]; then
            error "The deploy changed the database schema ($PREVIOUS_DB_REVISION -> $current_revision). Run 'rollback --with-schema' (downgrade) or restore $BACKUP_MANIFEST (see the runbook)."
        fi
        log "Backing up before the schema downgrade..."
        compose exec -T backend python database_setup.py backup || error "Backup failed: rollback stopped, nothing was changed"
        # The downgrade scripts are in the NEWER code, so this runs before the checkout
        log "Downgrading the database to $PREVIOUS_DB_REVISION..."
        compose exec -T backend python database_setup.py downgrade "$PREVIOUS_DB_REVISION" --confirm \
            || error "Schema downgrade failed: the code was not changed. Restore $BACKUP_MANIFEST (see the runbook)."
    fi

    git checkout --detach "$PREVIOUS_COMMIT"
    build_frontend
    compose build
    compose up -d
    ( run_health_checks ) || error "Health checks failed after the rollback: follow the restore procedure in the runbook"
    log "Rollback completed: running ${PREVIOUS_COMMIT:0:12}"
}

status() {
    cd "$DEPLOY_DIR"
    info "Commit: $(git rev-parse --short HEAD) ($(git describe --tags --always 2>/dev/null))"
    compose exec -T backend python database_setup.py status || warn "Database is not at the code's head revision"
    compose exec -T backend python scripts/restore_backup.py --list | tail -n 12
    [ -f "$RELEASES_DIR/last" ] && info "Rollback target: $(grep PREVIOUS_COMMIT "$RELEASES_DIR/last")"
}

deploy() {
    log "Starting production deployment..."
    check_prerequisites
    record_current_release
    local before_revision=""
    [ "$RECORDED_THIS_RUN" = true ] && before_revision="$(grep '^PREVIOUS_DB_REVISION=' "$RELEASES_DIR/last" | cut -d= -f2)"
    deploy_application "${1:-}"

    if ! ( run_health_checks ); then
        warn "Health checks failed after the deploy"
        # Only roll back automatically to the release recorded by this run
        if [ "$RECORDED_THIS_RUN" = true ] && [ "$(db_revision)" = "$before_revision" ]; then
            warn "The schema did not change: rolling back the code automatically"
            rollback
            error "Deployment failed and was rolled back"
        fi
        error "Deployment failed and the schema changed: decide between 'rollback --with-schema' and a fix-forward (runbook, Rollback)"
    fi
    log "Production deployment completed successfully!"
}

# Main
main() {
    case "${1:-deploy}" in
        deploy)
            deploy "${2:-}"
            ;;
        install)
            # First installation on a new server: everything deploy does, plus
            # TLS, Prometheus config, log rotation and the systemd unit
            deploy "${2:-}"
            setup_ssl
            setup_monitoring
            setup_system_service
            info "Application is available at: https://$DOMAIN"
            echo ""
            echo "Next steps (docs/deployment-guide.md):"
            echo "1. Point DNS to this server and set FORCE_HTTPS=true"
            echo "2. Configure mail (MAIL_*) and ORG_EMAIL for alerts"
            echo "3. Sign in with the administrator printed above and change the password"
            echo "4. Set up the off-site copy of ./backups and RESTORE_DRILL_DATABASE_URL"
            ;;
        rollback)
            rollback "${2:-}"
            ;;
        status)
            status
            ;;
        *)
            echo "Usage: $0 [deploy [git-ref] | install [git-ref] | rollback [--with-schema] | status]"
            exit 2
            ;;
    esac
}

main "$@"
