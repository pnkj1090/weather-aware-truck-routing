#!/usr/bin/env bash
# Offline/read-only validation checks for AWS deployment template and scripts.
# Never creates AWS resources, uploads artifacts, or modifies IAM/billing.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
TEMPLATE_FILE="${ROOT_DIR}/infra/template.yaml"

echo "==> Checking shell script syntax..."
for f in "${ROOT_DIR}"/infra/scripts/*.sh; do
  bash -n "${f}"
  echo "BASH_OK: ${f#"${ROOT_DIR}/"}"
done

echo "==> Running structural & security checks on infra/template.yaml..."
TEMPLATE_FILE="${TEMPLATE_FILE}" python3 - <<'PY'
import os
import re

text = open(os.environ["TEMPLATE_FILE"], encoding="utf-8").read()

# 1. FrontendBucket must omit BucketName so CloudFormation never exceeds 63 chars.
frontend_match = re.search(r"  FrontendBucket:\n(.*?)(?=\n  [A-Z]|\nOutputs:|\Z)", text, flags=re.S)
assert frontend_match, "FrontendBucket resource not found in template.yaml"
frontend_block = frontend_match.group(1)
assert "BucketName:" not in frontend_block, (
    "FrontendBucket must not hardcode BucketName (risks exceeding AWS S3's 63-char limit)."
)

# 2. FrontendBucketName output must expose !Ref FrontendBucket.
assert re.search(r"FrontendBucketName:\n(?:.+\n)*?\s+Value:\s+!Ref FrontendBucket", text), (
    "FrontendBucketName output must export !Ref FrontendBucket."
)

# 3. CloudFront OAC bucket policy must still bind FrontendBucket and FrontendDistribution.
assert "Bucket: !Ref FrontendBucket" in text, "FrontendBucketPolicy missing !Ref FrontendBucket"
assert "${FrontendBucket.Arn}/*" in text, "FrontendBucketPolicy missing FrontendBucket ARN"
assert "distribution/${FrontendDistribution}" in text, "FrontendBucketPolicy missing Distribution SourceArn condition"

# 4. No secrets or disallowed paid services.
for forbidden in ("DJANGO_SECRET_KEY", "ORS_API_KEY", "AWS::EC2::", "AWS::RDS::", "AWS::ApiGateway", "AWS::WAF", "NatGateway"):
    assert forbidden not in text, f"Forbidden token found in template.yaml: {forbidden}"

print("TEMPLATE_STRUCTURAL_CHECKS_OK")
PY

if command -v aws >/dev/null 2>&1; then
  echo "==> Running read-only aws cloudformation validate-template (ap-south-1)..."
  aws cloudformation validate-template \
    --region ap-south-1 \
    --template-body "file://${TEMPLATE_FILE}" >/dev/null
  echo "CFN_VALIDATE_OK"
fi
