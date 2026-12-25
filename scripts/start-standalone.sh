#!/bin/sh
# Start the published standalone image using Docker Compose.
set -eu

start_standalone() {
    docker compose version >/dev/null
    architecture=$(docker info --format '{{.Architecture}}')
    case "$architecture" in
        amd64|x86_64) arch=amd64 ;;
        aarch64|arm64) arch=aarch64 ;;
        *) echo "Unsupported Docker architecture: $architecture" >&2; return 1 ;;
    esac

    umask 077
    install_dir=${METER_INSTALL_DIR:-"$HOME/ai-on-the-ha"}
    mkdir -p "$install_dir"
    cd "$install_dir"
    staging=$(mktemp -d .setup.XXXXXX)
    trap 'rm -f "$staging/compose.yaml" "$staging/meter.key"; rmdir "$staging"' EXIT
    if [ ! -e compose.yaml ]; then
        curl -fsSL https://raw.githubusercontent.com/akuehlewind/ai-on-the-ha/main/compose.yaml -o "$staging/compose.yaml"
        docker compose -f "$staging/compose.yaml" -p ai-on-the-ha config -q
        mv "$staging/compose.yaml" compose.yaml
    fi
    if ! grep -qs '^METER_ARCH=' .env; then
        printf '\nMETER_ARCH=%s\n' "$arch" >> .env
    fi
    docker compose up -d --wait
    docker compose exec -T meter cat /data/workbench/api-token > "$staging/meter.key"
    test -s "$staging/meter.key"
    mv "$staging/meter.key" meter.key
    printf 'Open http://127.0.0.1:8099 and choose the key file %s/meter.key\n' "$PWD"
}

start_standalone
