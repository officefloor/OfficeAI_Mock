#!/usr/bin/env bash
#
# Runs the mock AI image directly, as OfficeBootstrap does, without it.
#
#   ./run-image.sh           The image built locally by ./build-image.sh
#   ./run-image.sh 0.1.0     A published version
#
# OfficeAssistant must already be running, as the mock reaches OfficeBuild's
# MCP server and OfficeAssistant's own through it.
#
# The control port is published at http://127.0.0.1:14502.
# Stop it with: docker stop officeassistant-ai

set -euo pipefail

TAG="${1:-local}"
IMAGE="ghcr.io/officefloor/officeai-mock:$TAG"

ENGINE="${CONTAINER_ENGINE:-}"
if [[ -z "$ENGINE" ]]; then
	if command -v docker > /dev/null; then ENGINE=docker; else ENGINE=podman; fi
fi

NETWORK="officeassistant"
"$ENGINE" network create "$NETWORK" > /dev/null 2>&1 || true

DEV="$HOME/.officefloor/dev"
mkdir -p "$DEV"

"$ENGINE" rm --force officeassistant-ai > /dev/null 2>&1 || true

"$ENGINE" run --detach --name officeassistant-ai \
	--restart unless-stopped \
	--network "$NETWORK" \
	--publish 127.0.0.1:14502:8090 \
	--env "OFFICEBUILD_MCP_URL=http://officeassistant:7879/mcp" \
	--env "OFFICEASSISTANT_MCP_URL=http://officeassistant:7880/mcp" \
	--env "OFFICEASSISTANT_WORK=/work" \
	--env "OFFICEASSISTANT_AI_NAME=Mock AI" \
	--volume "$DEV:/work" \
	"$IMAGE" > /dev/null

if ! "$ENGINE" container inspect officeassistant > /dev/null 2>&1; then
	echo "OfficeAssistant is not running. Start it with ~/OfficeAssistant/run-image.sh."
fi

echo "Mock AI is starting. Control it at: http://127.0.0.1:14502"
echo "Stop it with: $ENGINE stop officeassistant-ai"
