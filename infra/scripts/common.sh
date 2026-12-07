#!/usr/bin/env bash
# Shared preflight checks and confirmation guards for AWS deployment scripts.

set -euo pipefail

EXPECTED_REGION="ap-south-1"
REQUIRED_CONFIRMATION_PHRASE="DEPLOY WEATHER ROUTING TO AP-SOUTH-1"
AWS_ACCOUNT_ID=""
AWS_PRINCIPAL_TYPE=""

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

  local identity_json
  if ! identity_json="$(aws sts get-caller-identity --output json 2>/dev/null)"; then
    echo "ERROR: AWS authentication check failed (aws sts get-caller-identity)." >&2
    exit 1
  fi

  read -r AWS_ACCOUNT_ID AWS_PRINCIPAL_TYPE < <(python3 -c '
import json, sys
data = json.loads(sys.stdin.read())
acct = data.get("Account", "")
arn = data.get("Arn", "")
principal = arn.split(":")[-1].split("/")[0] if ":" in arn else "unknown"
print(acct, principal)
' <<< "${identity_json}")

  if [[ -z "${AWS_ACCOUNT_ID}" ]]; then
    echo "ERROR: Could not determine AWS Account ID from caller identity." >&2
    exit 1
  fi

  if [[ "${AWS_PRINCIPAL_TYPE}" == "root" ]]; then
    if [[ "${ALLOW_ROOT_DEPLOYMENT:-}" != "1" ]]; then
      echo "ERROR: Refusing to run deployment with AWS root credentials by default." >&2
      echo "Switch to a scoped IAM user/role, or authorize one-time root usage with ALLOW_ROOT_DEPLOYMENT=1." >&2
      exit 1
    fi
    echo "WARNING: Proceeding with explicitly authorized AWS root credentials (ALLOW_ROOT_DEPLOYMENT=1)."
  fi

  echo "==> AWS context verified (region=${configured_region}, account=${AWS_ACCOUNT_ID}, principal=${AWS_PRINCIPAL_TYPE})."
}

confirm_deployment_action() {
  local prompt_message="$1"
  local resource_summary="${2:-}"
  echo ""
  echo "======================================================================"
  echo "DEPLOYMENT CONFIRMATION REQUIRED"
  echo "  Action:    ${prompt_message}"
  echo "  Region:    ${EXPECTED_REGION}"
  echo "  Account:   ${AWS_ACCOUNT_ID}"
  echo "  Principal: ${AWS_PRINCIPAL_TYPE}"
  if [[ -n "${resource_summary}" ]]; then
    echo "  Scope:"
    while IFS= read -r line; do
      echo "    ${line}"
    done <<< "${resource_summary}"
  fi
  echo "  Guardrail: Free/low-cost serverless resources only (no VPC/NAT/RDS/API GW)"
  echo "======================================================================"
  read -r -p "Type '${REQUIRED_CONFIRMATION_PHRASE}' to continue: " answer
  if [[ "${answer}" != "${REQUIRED_CONFIRMATION_PHRASE}" ]]; then
    echo "Aborted: confirmation phrase did not match exactly." >&2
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
