#!/usr/bin/env bash
# Package the Lambda ARM64 ZIP, validate and package infra/template.yaml, and
# deploy the CloudFormation stack (backend Lambda, Function URL, private S3, CloudFront).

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
PACKAGED_TEMPLATE="${INFRA_DIR}/.build/packaged-template.yaml"
ZIP_FILE="${INFRA_DIR}/.build/lambda-deployment.zip"

# shellcheck source=common.sh
source "${SCRIPT_DIR}/common.sh"

require_aws_context

echo "==> Building Lambda ARM64 deployment ZIP..."
"${SCRIPT_DIR}/build-lambda.sh"

if [[ "${MODE_FLAG}" == "--code-only" ]]; then
  FUNCTION_NAME="$(get_stack_output "${STACK_NAME}" "BackendFunctionName")"
  if [[ -z "${FUNCTION_NAME}" || "${FUNCTION_NAME}" == "None" ]]; then
    echo "ERROR: Could not resolve BackendFunctionName from stack '${STACK_NAME}'. Deploy stack first." >&2
    exit 1
  fi

  confirm_deployment_action \
    "Update Lambda function code only on '${FUNCTION_NAME}' (stack '${STACK_NAME}')" \
    "Resource: AWS::Lambda::Function (${FUNCTION_NAME})
Operation: update-function-code from lambda-deployment.zip (preserves env vars & secrets)"

  echo "==> Uploading new ZIP code to Lambda '${FUNCTION_NAME}'..."
  aws lambda update-function-code \
    --region "${EXPECTED_REGION}" \
    --function-name "${FUNCTION_NAME}" \
    --zip-file "fileb://${ZIP_FILE}" >/dev/null

  echo "==> Waiting for Lambda function update to complete..."
  aws lambda wait function-updated-v2 \
    --region "${EXPECTED_REGION}" \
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
  "Package and deploy CloudFormation stack '${STACK_NAME}'" \
  "Stack: ${STACK_NAME}
Artifact Bucket: s3://${ARTIFACT_BUCKET}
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

echo "==> Packaging CloudFormation template..."
aws cloudformation package \
  --region "${EXPECTED_REGION}" \
  --template-file "${TEMPLATE_FILE}" \
  --s3-bucket "${ARTIFACT_BUCKET}" \
  --output-template-file "${PACKAGED_TEMPLATE}"

echo "==> Deploying CloudFormation stack '${STACK_NAME}'..."
aws cloudformation deploy \
  --region "${EXPECTED_REGION}" \
  --stack-name "${STACK_NAME}" \
  --template-file "${PACKAGED_TEMPLATE}" \
  --capabilities CAPABILITY_NAMED_IAM \
  --no-fail-on-empty-changeset

echo "==> Deployment complete. Stack outputs:"
aws cloudformation describe-stacks \
  --region "${EXPECTED_REGION}" \
  --stack-name "${STACK_NAME}" \
  --query "Stacks[0].Outputs[].{Key:OutputKey,Value:OutputValue}" \
  --output table
