#!/usr/bin/env bash
# Create and harden a private S3 bucket for CloudFormation deployment artifacts
# with a 30-day lifecycle expiration rule so old ZIPs do not accumulate.

set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <globally-unique-artifact-bucket-name>" >&2
  exit 1
fi

ARTIFACT_BUCKET="$1"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "${SCRIPT_DIR}/common.sh"

require_aws_context
confirm_deployment_action \
  "Create/configure private S3 deployment artifact bucket '${ARTIFACT_BUCKET}'" \
  "Bucket: s3://${ARTIFACT_BUCKET} (${EXPECTED_REGION})
Settings: BlockPublicAccess=all, Encryption=AES256, Lifecycle=30-day expiry"

if aws s3api head-bucket --bucket "${ARTIFACT_BUCKET}" --region "${EXPECTED_REGION}" 2>/dev/null; then
  BUCKET_REGION="$(aws s3api get-bucket-location --bucket "${ARTIFACT_BUCKET}" --query "LocationConstraint" --output text)"
  if [[ "${BUCKET_REGION}" != "${EXPECTED_REGION}" ]]; then
    echo "ERROR: Existing bucket '${ARTIFACT_BUCKET}' is in region '${BUCKET_REGION}', expected '${EXPECTED_REGION}'." >&2
    exit 1
  fi
  echo "==> Artifact bucket '${ARTIFACT_BUCKET}' already exists in ${EXPECTED_REGION}; verifying security settings."
else
  echo "==> Creating artifact bucket '${ARTIFACT_BUCKET}' in ${EXPECTED_REGION}..."
  aws s3api create-bucket \
    --bucket "${ARTIFACT_BUCKET}" \
    --region "${EXPECTED_REGION}" \
    --create-bucket-configuration LocationConstraint="${EXPECTED_REGION}"
fi

echo "==> Blocking all public access on '${ARTIFACT_BUCKET}'..."
aws s3api put-public-access-block \
  --bucket "${ARTIFACT_BUCKET}" \
  --public-access-block-configuration \
  "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"

echo "==> Enabling default AES256 encryption..."
aws s3api put-bucket-encryption \
  --bucket "${ARTIFACT_BUCKET}" \
  --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'

echo "==> Applying 30-day object expiration lifecycle policy..."
aws s3api put-bucket-lifecycle-configuration \
  --bucket "${ARTIFACT_BUCKET}" \
  --lifecycle-configuration \
  '{"Rules":[{"ID":"ExpireOldDeploymentArtifacts","Status":"Enabled","Filter":{"Prefix":""},"Expiration":{"Days":30}}]}'

echo "==> Artifact bucket '${ARTIFACT_BUCKET}' is ready."
