#!/usr/bin/env bash
# Shared preflight checks and confirmation guards for AWS deployment scripts.

set -euo pipefail

EXPECTED_REGION="ap-south-1"

require_aws_context() {
  if ! command -v aws >/dev/null 2>&1; then
    echo "ERROR: AWS CLI v2 is required but not installed." >&2
    exit 1
  fi

  local configured_region
  configured_region="${AWS_REGION:-${AWS_DEFAULT_REGION:-$(aws configure get region || true)}}"
  if [[ -z "${configured_region}" ]]; then
    echo "ERROR: No AWS region configured. Expected ${EXPECTED_REGION}." >&2
    exit 1
  fi
  if [[ "${configured_region}" != "${EXPECTED_REGION}" ]]; then
    echo "ERROR: Active region is '${configured_region}', expected '${EXPECTED_REGION}'." >&2
    exit 1
  fi

  local identity_json principal_kind
  if ! identity_json="$(aws sts get-caller-identity --output json 2>/dev/null)"; then
    echo "ERROR: AWS authentication check failed (aws sts get-caller-identity)." >&2
    exit 1
  fi

  principal_kind="$(python3 -c '
import json, sys
data = json.loads(sys.stdin.read())
arn = data.get("Arn", "")
print(arn.split(":")[-1].split("/")[0] if ":" in arn else "unknown")
' <<< "${identity_json}")"

  if [[ "${principal_kind}" == "root" ]]; then
    echo "ERROR: Refusing to run deployment with AWS root credentials. Switch to a scoped IAM user/role." >&2
    exit 1
  fi

  echo "==> AWS context verified (region=${configured_region}, principal=${principal_kind})."
}

confirm_deployment_action() {
  local prompt_message="$1"
  echo ""
  echo "CONFIRMATION REQUIRED: ${prompt_message}"
  read -r -p "Type 'yes' to continue: " answer
  if [[ "${answer}" != "yes" ]]; then
    echo "Aborted by user."
    exit 1
  fi
}

get_stack_output() {
  local stack_name="$1"
  local output_key="$2"
  aws cloudformation describe-stacks \
    --region "${EXPECTED_REGION}" \
    --stack-name "${stack_name}" \
    --query "Stacks[0].Outputs[?OutputKey=='${output_key}'].OutputValue | [0]" \
    --output text
}
