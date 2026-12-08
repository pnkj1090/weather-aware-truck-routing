#!/usr/bin/env bash
# Build the Lambda ARM64 ZIP, validate infra/template.yaml, upload the artifact via
# direct single-request S3 PutObject, verify via HeadObject, and deploy CloudFormation
# (backend Lambda, Function URL, private S3, CloudFront).

set -euo pipefail

usage() {
  echo "Usage: $0 <artifact-bucket-name> [stack-name] [--code-only] [--artifact-key <s3-key>]" >&2
  exit 1
}

if [[ $# -lt 1 ]]; then
  usage
fi

ARTIFACT_BUCKET="$1"
shift

STACK_NAME="weather-aware-truck-routing-prod"
MODE_FLAG=""
EXPLICIT_ARTIFACT_KEY="${ARTIFACT_OBJECT_KEY:-}"
STACK_NAME_SET=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --code-only)
      MODE_FLAG="--code-only"
      shift
      ;;
    --artifact-key)
      [[ $# -ge 2 ]] || usage
      EXPLICIT_ARTIFACT_KEY="$2"
      shift 2
      ;;
    --artifact-key=*)
      EXPLICIT_ARTIFACT_KEY="${1#*=}"
      shift
      ;;
    -*)
      echo "ERROR: Unknown option '$1'." >&2
      usage
      ;;
    *)
      if [[ "${STACK_NAME_SET}" -eq 0 ]]; then
        STACK_NAME="$1"
        STACK_NAME_SET=1
        shift
      else
        echo "ERROR: Unexpected argument '$1'." >&2
        usage
      fi
      ;;
  esac
done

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
REUSE_EXISTING_ARTIFACT=0
if [[ -n "${EXPLICIT_ARTIFACT_KEY}" ]]; then
  ARTIFACT_KEY="${EXPLICIT_ARTIFACT_KEY}"
  REUSE_EXISTING_ARTIFACT=1
  ARTIFACT_SOURCE_NOTE="Reusing explicit existing S3 artifact (PutObject disabled)"
  echo "==> Using explicit existing S3 artifact key: ${ARTIFACT_KEY}"
else
  ARTIFACT_KEY="deployment-artifacts/lambda/${GIT_SHA}/${ZIP_SHA256}.zip"
  ARTIFACT_SOURCE_NOTE="Upload via S3 PutObject if not already verified in S3"
  echo "==> Prepared immutable S3 artifact key: ${ARTIFACT_KEY}"
fi
echo "==> Local artifact size: ${ZIP_SIZE_BYTES} bytes | SHA-256: ${ZIP_SHA256}"

verify_s3_artifact_metadata() {
  local head_json="$1"
  local require_checksum="${2:-0}"
  HEAD_JSON="${head_json}" EXPECTED_SIZE="${ZIP_SIZE_BYTES}" EXPECTED_B64="${ZIP_SHA256_B64}" REQUIRE_CHECKSUM="${require_checksum}" python3 - <<'PY'
import json
import os

meta = json.loads(os.environ["HEAD_JSON"])
expected_size = int(os.environ["EXPECTED_SIZE"])
expected_b64 = os.environ["EXPECTED_B64"]
require_checksum = os.environ["REQUIRE_CHECKSUM"] == "1"

actual_size = int(meta.get("ContentLength", -1))
actual_sse = meta.get("ServerSideEncryption")
actual_sha = meta.get("ChecksumSHA256")

if actual_size != expected_size:
    raise SystemExit(f"ERROR: Uploaded ContentLength ({actual_size}) != local size ({expected_size}).")
if actual_sse != "AES256":
    raise SystemExit(f"ERROR: Uploaded ServerSideEncryption ({actual_sse}) != AES256.")
if require_checksum and not actual_sha:
    raise SystemExit("ERROR: Existing S3 object is missing ChecksumSHA256 metadata.")
if actual_sha and actual_sha != expected_b64:
    raise SystemExit("ERROR: Uploaded ChecksumSHA256 does not match local ZIP.")

print(f"==> Verified S3 artifact (ContentLength={actual_size}, SSE={actual_sse}, ChecksumSHA256_Match={actual_sha == expected_b64}).")
PY
}

verify_existing_s3_artifact() {
  echo "==> Verifying existing S3 artifact via HeadObject (no upload)..."
  local existing_head_json
  if ! existing_head_json="$(aws s3api head-object \
    --region "${EXPECTED_REGION}" \
    --cli-connect-timeout "${AWS_CONNECT_TIMEOUT_SECONDS}" \
    --cli-read-timeout "${AWS_READ_TIMEOUT_SECONDS}" \
    --bucket "${ARTIFACT_BUCKET}" \
    --key "${ARTIFACT_KEY}" \
    --checksum-mode ENABLED \
    --output json)"; then
    echo "ERROR: Existing artifact s3://${ARTIFACT_BUCKET}/${ARTIFACT_KEY} could not be read via HeadObject." >&2
    exit 1
  fi
  verify_s3_artifact_metadata "${existing_head_json}" "1"
}

upload_and_verify_artifact() {
  if [[ "${REUSE_EXISTING_ARTIFACT}" -eq 1 ]]; then
    verify_existing_s3_artifact
    return 0
  fi

  local existing_head_json
  if existing_head_json="$(aws s3api head-object \
    --region "${EXPECTED_REGION}" \
    --cli-connect-timeout "${AWS_CONNECT_TIMEOUT_SECONDS}" \
    --cli-read-timeout "${AWS_READ_TIMEOUT_SECONDS}" \
    --bucket "${ARTIFACT_BUCKET}" \
    --key "${ARTIFACT_KEY}" \
    --checksum-mode ENABLED \
    --output json 2>/dev/null)"; then
    if verify_s3_artifact_metadata "${existing_head_json}" "1"; then
      echo "==> Artifact already present and verified in s3://${ARTIFACT_BUCKET}/${ARTIFACT_KEY}; skipping redundant PutObject upload."
      return 0
    fi
  fi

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

  verify_s3_artifact_metadata "${head_json}" "0"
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

if EXISTING_STACK_STATUS="$(aws cloudformation describe-stacks \
  --region "${EXPECTED_REGION}" \
  --stack-name "${STACK_NAME}" \
  --query "Stacks[0].StackStatus" \
  --output text 2>/dev/null)"; then
  if [[ "${EXISTING_STACK_STATUS}" == "ROLLBACK_COMPLETE" ]]; then
    echo "ERROR: Stack '${STACK_NAME}' is in ROLLBACK_COMPLETE state and cannot be updated." >&2
    echo "Delete the rolled-back stack first (keep your artifact bucket), then retry:" >&2
    echo "  aws cloudformation delete-stack --region ${EXPECTED_REGION} --stack-name ${STACK_NAME}" >&2
    echo "  aws cloudformation wait stack-delete-complete --region ${EXPECTED_REGION} --stack-name ${STACK_NAME}" >&2
    exit 1
  fi
  echo ""
  echo "WARNING: Stack '${STACK_NAME}' already exists (status=${EXISTING_STACK_STATUS})."
  echo "Running 'aws cloudformation deploy' resets Lambda Environment.Variables to template defaults"
  echo "and clears out-of-band secrets (DJANGO_SECRET_KEY, ORS_API_KEY) and host/CORS settings."
  echo "For backend code-only updates, abort and rerun with --code-only; otherwise rerun"
  echo "./infra/scripts/configure-lambda-env.sh '${STACK_NAME}' immediately after deploy."
fi

if [[ "${REUSE_EXISTING_ARTIFACT}" -eq 1 ]]; then
  verify_existing_s3_artifact
fi

confirm_deployment_action \
  "Deploy CloudFormation stack '${STACK_NAME}'" \
  "Stack: ${STACK_NAME}
Artifact Bucket: s3://${ARTIFACT_BUCKET}
Artifact Key: ${ARTIFACT_KEY}
Artifact Mode: ${ARTIFACT_SOURCE_NOTE}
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
