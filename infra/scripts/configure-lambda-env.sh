#!/usr/bin/env bash
# Interactively configure Lambda secrets (DJANGO_SECRET_KEY, ORS_API_KEY) and
# post-deployment host/CORS settings without putting secrets in CLI arguments,
# templates, shell history, or console output.

set -euo pipefail

STACK_NAME="${1:-weather-aware-truck-routing-prod}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "${SCRIPT_DIR}/common.sh"

require_aws_context

FUNCTION_NAME="$(get_stack_output "${STACK_NAME}" "BackendFunctionName")"
BACKEND_URL="$(get_stack_output "${STACK_NAME}" "BackendFunctionUrl")"
CLOUDFRONT_URL="$(get_stack_output "${STACK_NAME}" "CloudFrontUrl")"

if [[ -z "${FUNCTION_NAME}" || "${FUNCTION_NAME}" == "None" || -z "${BACKEND_URL}" || "${BACKEND_URL}" == "None" || -z "${CLOUDFRONT_URL}" || "${CLOUDFRONT_URL}" == "None" ]]; then
  echo "ERROR: Could not resolve required stack outputs from '${STACK_NAME}'." >&2
  exit 1
fi

LAMBDA_HOST="$(python3 -c 'import urllib.parse, sys; print(urllib.parse.urlparse(sys.argv[1]).netloc)' "${BACKEND_URL}")"
CLOUDFRONT_ORIGIN="${CLOUDFRONT_URL%/}"

if [[ -z "${LAMBDA_HOST}" ]]; then
  echo "ERROR: Could not parse hostname from BackendFunctionUrl." >&2
  exit 1
fi

echo "==> Target Lambda function: ${FUNCTION_NAME}"
echo "==> Detected Lambda Host: ${LAMBDA_HOST}"
echo "==> Detected CloudFront Origin: ${CLOUDFRONT_ORIGIN}"

read -r -s -p "Enter production DJANGO_SECRET_KEY (input hidden): " INPUT_DJANGO_SECRET
echo ""
read -r -s -p "Enter ORS_API_KEY (input hidden): " INPUT_ORS_KEY
echo ""

if [[ -z "${INPUT_DJANGO_SECRET}" || -z "${INPUT_ORS_KEY}" ]]; then
  echo "ERROR: Both DJANGO_SECRET_KEY and ORS_API_KEY are required." >&2
  exit 1
fi

confirm_deployment_action \
  "Update Lambda environment configuration on '${FUNCTION_NAME}' (stack '${STACK_NAME}')" \
  "Resource: AWS::Lambda::Function (${FUNCTION_NAME})
Env Updates: DJANGO_DEBUG=false, DJANGO_SECRET_KEY=[hidden], ORS_API_KEY=[hidden], DJANGO_ALLOWED_HOSTS=${LAMBDA_HOST}, CORS_ALLOWED_ORIGINS=${CLOUDFRONT_ORIGIN}"

TEMP_JSON=""
cleanup_temp() {
  unset INPUT_DJANGO_SECRET INPUT_ORS_KEY || true
  if [[ -n "${TEMP_JSON}" && -f "${TEMP_JSON}" ]]; then
    rm -f "${TEMP_JSON}"
  fi
}
trap cleanup_temp EXIT INT TERM

umask 077
TEMP_JSON="$(mktemp)"
chmod 600 "${TEMP_JSON}"

CURRENT_ENV_JSON="$(aws lambda get-function-configuration \
  --region "${EXPECTED_REGION}" \
  --function-name "${FUNCTION_NAME}" \
  --query "Environment.Variables" \
  --output json)"

CURRENT_ENV_JSON="${CURRENT_ENV_JSON}" \
DJANGO_SECRET="${INPUT_DJANGO_SECRET}" \
ORS_SECRET="${INPUT_ORS_KEY}" \
LAMBDA_HOST="${LAMBDA_HOST}" \
CF_ORIGIN="${CLOUDFRONT_ORIGIN}" \
python3 - <<'PY' > "${TEMP_JSON}"
import json, os

raw = os.environ.get("CURRENT_ENV_JSON", "").strip()
env_vars = json.loads(raw) if raw and raw != "null" else {}
if not isinstance(env_vars, dict):
    env_vars = {}
env_vars["DJANGO_DEBUG"] = "false"
env_vars["DJANGO_SECRET_KEY"] = os.environ["DJANGO_SECRET"]
env_vars["ORS_API_KEY"] = os.environ["ORS_SECRET"]
env_vars["DJANGO_ALLOWED_HOSTS"] = os.environ["LAMBDA_HOST"]
env_vars["CORS_ALLOWED_ORIGINS"] = os.environ["CF_ORIGIN"]

print(json.dumps({"Variables": env_vars}))
PY

unset INPUT_DJANGO_SECRET INPUT_ORS_KEY

aws lambda update-function-configuration \
  --region "${EXPECTED_REGION}" \
  --function-name "${FUNCTION_NAME}" \
  --environment "file://${TEMP_JSON}" >/dev/null

aws lambda wait function-updated-v2 \
  --region "${EXPECTED_REGION}" \
  --function-name "${FUNCTION_NAME}"

echo "==> Lambda environment configuration updated safely (secrets omitted from output)."
