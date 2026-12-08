#!/usr/bin/env bash
# Build the Lambda ARM64 ZIP, validate infra/template.yaml, upload the artifact via
# direct single-request S3 PutObject, verify via HeadObject, and deploy CloudFormation
# (backend Lambda, Function URL, private S3, CloudFront).

set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <artifact-bucket-name> [stack-name] [--code-only]" >&2
  exit 1
fi

ARTIFACT_BUCKET="$1"
STACK_NAME="${2:-weather-aware-truck-routing-prod}"
MODE_FLAG="${3:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
INFRA_DIR="${ROOT_DIR}/infra"
TEMPLATE_FILE="${INFRA_DIR}/template.yaml"
ZIP_FILE="${INFRA_DIR}/.build/lambda-deployment.zip"

# shellcheck source=common.sh
source "${SCRIPT_DIR}/common.sh"

AWS_CONNECT_TIMEOUT_SECONDS=30
AWS_READ_TIMEOUT_SECONDS=120
TEMP_AWS_CONFIG=""

cleanup_temp_aws_config() {
  if [[ -n "${TEMP_AWS_CONFIG}" && -f "${TEMP_AWS_CONFIG}" ]]; then
    rm -f "${TEMP_AWS_CONFIG}"
  fi
}
trap cleanup_temp_aws_config EXIT INT TERM

setup_scoped_aws_upload_config() {
  local base_cfg target_section
  base_cfg="${AWS_CONFIG_FILE:-${HOME}/.aws/config}"
  if [[ -n "${AWS_PROFILE:-}" && "${AWS_PROFILE}" != "default" ]]; then
    target_section="profile ${AWS_PROFILE}"
  else
    target_section="default"
  fi

  umask 077
  TEMP_AWS_CONFIG="$(mktemp)"
  chmod 600 "${TEMP_AWS_CONFIG}"

  BASE_CFG="${base_cfg}" TARGET_SECTION="${target_section}" EXPECTED_REGION="${EXPECTED_REGION}" python3 - <<'PY' > "${TEMP_AWS_CONFIG}"
import configparser
import os

base_cfg = os.path.expanduser(os.environ["BASE_CFG"])
target_section = os.environ["TARGET_SECTION"]
expected_region = os.environ["EXPECTED_REGION"]

cp = configparser.ConfigParser(interpolation=None)
if os.path.isfile(base_cfg):
    cp.read(base_cfg, encoding="utf-8")

if not cp.has_section(target_section):
    cp.add_section(target_section)

if not cp.has_option(target_section, "region"):
    cp.set(target_section, "region", expected_region)
cp.set(target_section, "retry_mode", "standard")
cp.set(target_section, "max_attempts", "8")

# Preserve any existing sub-keys inside an s3 block while enforcing multipart_threshold=64MB.
existing_s3 = cp.get(target_section, "s3", fallback="")
s3_lines = []
saw_threshold = False
for raw_line in existing_s3.splitlines():
    stripped = raw_line.strip()
    if not stripped:
        continue
    if stripped.startswith("multipart_threshold"):
        s3_lines.append("    multipart_threshold = 64MB")
        saw_threshold = True
    else:
        s3_lines.append(f"    {stripped}")
if not saw_threshold:
    s3_lines.append("    multipart_threshold = 64MB")
cp.set(target_section, "s3", "\n" + "\n".join(s3_lines))

cp.write(os.sys.stdout)
PY

  export AWS_CONFIG_FILE="${TEMP_AWS_CONFIG}"
  export AWS_RETRY_MODE="standard"
  export AWS_MAX_ATTEMPTS="8"
  echo "==> Scoped AWS CLI upload settings active (multipart_threshold=64MB, retry_mode=standard, max_attempts=8, connect=${AWS_CONNECT_TIMEOUT_SECONDS}s, read=${AWS_READ_TIMEOUT_SECONDS}s)."
}

require_aws_context

echo "==> Building Lambda ARM64 deployment ZIP..."
"${SCRIPT_DIR}/build-lambda.sh"

ZIP_SHA256="$(shasum -a 256 "${ZIP_FILE}" | awk '{print $1}')"
ZIP_SIZE_BYTES="$(wc -c < "${ZIP_FILE}" | tr -d ' ')"
ZIP_SHA256_B64="$(ZIP_SHA256="${ZIP_SHA256}" python3 -c 'import base64, os; print(base64.b64encode(bytes.fromhex(os.environ["ZIP_SHA256"])).decode("ascii"))')"
GIT_SHA="$(git -C "${ROOT_DIR}" rev-parse --short=12 HEAD 2>/dev/null || echo 'nogit')"
ARTIFACT_KEY="deployment-artifacts/lambda/${GIT_SHA}/${ZIP_SHA256}.zip"

echo "==> Prepared immutable S3 artifact key: ${ARTIFACT_KEY}"
echo "==> Artifact size: ${ZIP_SIZE_BYTES} bytes | SHA-256: ${ZIP_SHA256}"

upload_and_verify_artifact() {
  echo "==> Uploading Lambda ZIP via single-request S3 PutObject (AES256, SHA-256 verified)..."
  aws s3api put-object \
    --region "${EXPECTED_REGION}" \
    --cli-connect-timeout "${AWS_CONNECT_TIMEOUT_SECONDS}" \
    --cli-read-timeout "${AWS_READ_TIMEOUT_SECONDS}" \
    --bucket "${ARTIFACT_BUCKET}" \
    --key "${ARTIFACT_KEY}" \
    --body "${ZIP_FILE}" \
    --server-side-encryption AES256 \
    --checksum-sha256 "${ZIP_SHA256_B64}" >/dev/null

  echo "==> Verifying uploaded S3 artifact via HeadObject..."
  local head_json
  head_json="$(aws s3api head-object \
    --region "${EXPECTED_REGION}" \
    --cli-connect-timeout "${AWS_CONNECT_TIMEOUT_SECONDS}" \
    --cli-read-timeout "${AWS_READ_TIMEOUT_SECONDS}" \
    --bucket "${ARTIFACT_BUCKET}" \
    --key "${ARTIFACT_KEY}" \
    --checksum-mode ENABLED \
    --output json)"

  HEAD_JSON="${head_json}" EXPECTED_SIZE="${ZIP_SIZE_BYTES}" EXPECTED_B64="${ZIP_SHA256_B64}" python3 - <<'PY'
import json
import os

meta = json.loads(os.environ["HEAD_JSON"])
expected_size = int(os.environ["EXPECTED_SIZE"])
expected_b64 = os.environ["EXPECTED_B64"]

actual_size = int(meta.get("ContentLength", -1))
actual_sse = meta.get("ServerSideEncryption")
actual_sha = meta.get("ChecksumSHA256")

if actual_size != expected_size:
    raise SystemExit(f"ERROR: Uploaded ContentLength ({actual_size}) != local size ({expected_size}).")
if actual_sse != "AES256":
    raise SystemExit(f"ERROR: Uploaded ServerSideEncryption ({actual_sse}) != AES256.")
if actual_sha and actual_sha != expected_b64:
    raise SystemExit("ERROR: Uploaded ChecksumSHA256 does not match local ZIP.")

print(f"==> Verified S3 artifact (ContentLength={actual_size}, SSE={actual_sse}, ChecksumSHA256_Match={actual_sha == expected_b64}).")
PY
}

if [[ "${MODE_FLAG}" == "--code-only" ]]; then
  FUNCTION_NAME="$(get_stack_output "${STACK_NAME}" "BackendFunctionName")"
  if [[ -z "${FUNCTION_NAME}" || "${FUNCTION_NAME}" == "None" ]]; then
    echo "ERROR: Could not resolve BackendFunctionName from stack '${STACK_NAME}'. Deploy stack first." >&2
    exit 1
  fi

  confirm_deployment_action \
    "Update Lambda function code only on '${FUNCTION_NAME}' (stack '${STACK_NAME}')" \
    "Resource: AWS::Lambda::Function (${FUNCTION_NAME})
Artifact: s3://${ARTIFACT_BUCKET}/${ARTIFACT_KEY} (${ZIP_SIZE_BYTES} bytes, SHA-256: ${ZIP_SHA256})
Operation: S3 PutObject + update-function-code (preserves env vars & secrets)"

  setup_scoped_aws_upload_config
  upload_and_verify_artifact

  echo "==> Updating Lambda '${FUNCTION_NAME}' from s3://${ARTIFACT_BUCKET}/${ARTIFACT_KEY}..."
  aws lambda update-function-code \
    --region "${EXPECTED_REGION}" \
    --cli-connect-timeout "${AWS_CONNECT_TIMEOUT_SECONDS}" \
    --cli-read-timeout "${AWS_READ_TIMEOUT_SECONDS}" \
    --function-name "${FUNCTION_NAME}" \
    --s3-bucket "${ARTIFACT_BUCKET}" \
    --s3-key "${ARTIFACT_KEY}" >/dev/null

  echo "==> Waiting for Lambda function update to complete..."
  aws lambda wait function-updated-v2 \
    --region "${EXPECTED_REGION}" \
    --cli-connect-timeout "${AWS_CONNECT_TIMEOUT_SECONDS}" \
    --cli-read-timeout "${AWS_READ_TIMEOUT_SECONDS}" \
    --function-name "${FUNCTION_NAME}"

  echo "==> Lambda code update complete (environment configuration preserved)."
  exit 0
fi

echo "==> Validating CloudFormation template..."
aws cloudformation validate-template \
  --region "${EXPECTED_REGION}" \
  --template-body "file://${TEMPLATE_FILE}" >/dev/null

if aws cloudformation describe-stacks --region "${EXPECTED_REGION}" --stack-name "${STACK_NAME}" >/dev/null 2>&1; then
  echo ""
  echo "WARNING: Stack '${STACK_NAME}' already exists."
  echo "Running 'aws cloudformation deploy' resets Lambda Environment.Variables to template defaults"
  echo "and clears out-of-band secrets (DJANGO_SECRET_KEY, ORS_API_KEY) and host/CORS settings."
  echo "For backend code-only updates, abort and rerun with --code-only; otherwise rerun"
  echo "./infra/scripts/configure-lambda-env.sh '${STACK_NAME}' immediately after deploy."
fi

confirm_deployment_action \
  "Upload Lambda ZIP and deploy CloudFormation stack '${STACK_NAME}'" \
  "Stack: ${STACK_NAME}
Artifact Bucket: s3://${ARTIFACT_BUCKET}
Artifact Key: ${ARTIFACT_KEY}
Artifact Size / SHA-256: ${ZIP_SIZE_BYTES} bytes / ${ZIP_SHA256}
Resources:
- BackendLogGroup (AWS::Logs::LogGroup, 7-day retention)
- BackendExecutionRole (AWS::IAM::Role, least-privilege CloudWatch Logs)
- BackendFunction (AWS::Lambda::Function, python3.13 arm64 512MB 90s)
- BackendFunctionUrl (AWS::Lambda::Url, AuthType NONE)
- BackendFunctionUrlPermission & BackendFunctionInvokePermission
- FrontendBucket (private AES256 S3 bucket)
- FrontendOriginAccessControl (CloudFront OAC SigV4)
- FrontendDistribution (CloudFront HTTPS SPA distribution)
- FrontendBucketPolicy (OAC read-only s3:GetObject)"

setup_scoped_aws_upload_config
upload_and_verify_artifact

echo "==> Deploying CloudFormation stack '${STACK_NAME}'..."
aws cloudformation deploy \
  --region "${EXPECTED_REGION}" \
  --cli-connect-timeout "${AWS_CONNECT_TIMEOUT_SECONDS}" \
  --cli-read-timeout "${AWS_READ_TIMEOUT_SECONDS}" \
  --stack-name "${STACK_NAME}" \
  --template-file "${TEMPLATE_FILE}" \
  --parameter-overrides \
    "ArtifactBucketName=${ARTIFACT_BUCKET}" \
    "ArtifactObjectKey=${ARTIFACT_KEY}" \
  --capabilities CAPABILITY_NAMED_IAM \
  --no-fail-on-empty-changeset

echo "==> Deployment complete. Stack outputs:"
aws cloudformation describe-stacks \
  --region "${EXPECTED_REGION}" \
  --stack-name "${STACK_NAME}" \
  --query "Stacks[0].Outputs[].{Key:OutputKey,Value:OutputValue}" \
  --output table
