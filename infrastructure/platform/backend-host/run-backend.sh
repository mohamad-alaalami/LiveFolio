#!/bin/bash
# Start the LiveFolio backend container. Run by livefolio-backend.service as root.
#
# 1. read the image tag and the configuration from SSM Parameter Store
# 2. log in to ECR and pull the image
# 3. build the environment file in /run (memory-backed) with DATABASE_URL from the
#    RDS-managed secret
# 4. run database migrations (alembic upgrade head) with that environment
# 5. start the container, delete the environment file, then wait for the container
#
# Any failure exits non-zero and systemd retries after 30 seconds, so the host heals
# itself when the image or the configuration appears later.
set -euo pipefail
umask 077

# shellcheck source=/dev/null
source /etc/livefolio/host.conf
export AWS_DEFAULT_REGION="$REGION"

NAME=livefolio-backend
WORK=/run/livefolio-backend
mkdir -p "$WORK"
trap 'rm -rf "$WORK"' EXIT

log() { echo "livefolio-backend: $*" >&2; }

TAG=$(aws ssm get-parameter --name "$CONFIG_PATH/image-tag" --query Parameter.Value --output text)
if [ -z "$TAG" ] || [ "$TAG" = "unset" ]; then
  log "no image has been deployed yet (image-tag is unset)"
  exit 1
fi
IMAGE="$ECR_REPOSITORY:$TAG"

aws ecr get-login-password | docker login --username AWS --password-stdin "$ECR_REGISTRY" >/dev/null
docker pull --quiet "$IMAGE" >/dev/null

aws ssm get-parameters-by-path --path "$CONFIG_PATH/env" --query Parameters --output json >"$WORK/parameters.json"
aws ssm get-parameter --name "$CONFIG_PATH/database" --query Parameter.Value --output text >"$WORK/database.json"
SECRET_ARN=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["secret_arn"])' "$WORK/database.json")
aws secretsmanager get-secret-value --secret-id "$SECRET_ARN" --query SecretString --output text >"$WORK/secret.json"
python3 /usr/local/lib/livefolio/render_backend_env.py \
  "$WORK/parameters.json" "$WORK/database.json" "$WORK/secret.json" "$WORK/backend.env"
rm -f "$WORK/parameters.json" "$WORK/database.json" "$WORK/secret.json"

LOG_OPTIONS=(--log-driver awslogs --log-opt "awslogs-region=$REGION" --log-opt "awslogs-group=$LOG_GROUP")

docker rm -f "$NAME" >/dev/null 2>&1 || true

log "running migrations for $TAG"
docker run --rm --env-file "$WORK/backend.env" "${LOG_OPTIONS[@]}" --log-opt "tag=migrate-{{.ID}}" \
  "$IMAGE" python -m alembic upgrade head

log "starting $TAG"
docker run -d --name "$NAME" --env-file "$WORK/backend.env" \
  --publish "$CONTAINER_PORT:$CONTAINER_PORT" \
  --read-only --tmpfs /tmp \
  --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 256 --memory 1400m \
  "${LOG_OPTIONS[@]}" --log-opt "tag=backend-{{.ID}}" \
  "$IMAGE" >/dev/null
rm -f "$WORK/backend.env"

trap 'docker stop --time 20 "$NAME" >/dev/null 2>&1 || true; rm -rf "$WORK"; exit 0' TERM INT
docker wait "$NAME" >/dev/null &
wait $!
log "container stopped"
exit 1
