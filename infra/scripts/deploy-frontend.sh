#!/usr/bin/env bash
# Build the React/Vite production bundle against the deployed Lambda Function URL,
# upload frontend/dist to the private S3 bucket with cache headers, and optionally
# invalidate CloudFront /index.html.

set -euo pipefail

STACK_NAME="${1:-weather-aware-truck-routing-prod}"
INVALIDATE_FLAG="${2:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
FRONTEND_DIR="${ROOT_DIR}/frontend"

# shellcheck source=common.sh
source "${SCRIPT_DIR}/common.sh"

require_aws_context

BACKEND_URL="$(get_stack_output "${STACK_NAME}" "BackendFunctionUrl")"
FRONTEND_BUCKET="$(get_stack_output "${STACK_NAME}" "FrontendBucketName")"
DISTRIBUTION_ID="$(get_stack_output "${STACK_NAME}" "CloudFrontDistributionId")"
CLOUDFRONT_URL="$(get_stack_output "${STACK_NAME}" "CloudFrontUrl")"

if [[ -z "${BACKEND_URL}" || "${BACKEND_URL}" == "None" || -z "${FRONTEND_BUCKET}" || "${FRONTEND_BUCKET}" == "None" ]]; then
  echo "ERROR: Required stack outputs missing from '${STACK_NAME}'. Deploy backend stack first." >&2
  exit 1
fi

BACKEND_URL="${BACKEND_URL%/}"
echo "==> Resolved Backend URL: ${BACKEND_URL}"
echo "==> Resolved Frontend Bucket: ${FRONTEND_BUCKET}"
echo "==> Resolved CloudFront URL: ${CLOUDFRONT_URL}"

confirm_deployment_action "Build frontend with VITE_API_BASE_URL=${BACKEND_URL} and sync to s3://${FRONTEND_BUCKET}?"

echo "==> Running frontend typecheck and production build..."
(
  cd "${FRONTEND_DIR}"
  VITE_API_BASE_URL="${BACKEND_URL}" npm run typecheck
  VITE_API_BASE_URL="${BACKEND_URL}" npm run build
)

echo "==> Uploading hashed assets with long-lived immutable caching..."
if [[ -d "${FRONTEND_DIR}/dist/assets" ]]; then
  aws s3 sync "${FRONTEND_DIR}/dist/assets" "s3://${FRONTEND_BUCKET}/assets" \
    --region "${EXPECTED_REGION}" \
    --delete \
    --cache-control "public, max-age=31536000, immutable"
fi

echo "==> Uploading root files (index.html) with no-cache headers..."
aws s3 sync "${FRONTEND_DIR}/dist" "s3://${FRONTEND_BUCKET}" \
  --region "${EXPECTED_REGION}" \
  --exclude "assets/*" \
  --delete \
  --cache-control "no-cache, no-store, must-revalidate"

if [[ "${INVALIDATE_FLAG}" == "--invalidate" ]]; then
  echo "==> Creating CloudFront invalidation for /index.html..."
  aws cloudfront create-invalidation \
    --distribution-id "${DISTRIBUTION_ID}" \
    --paths "/index.html"
else
  echo "==> Skipping CloudFront invalidation (index.html uses CachingDisabled; pass --invalidate only if needed)."
fi

echo "==> Frontend deployment complete: ${CLOUDFRONT_URL}"
