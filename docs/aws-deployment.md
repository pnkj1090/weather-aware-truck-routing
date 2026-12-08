# AWS Serverless Deployment Guide

This guide documents the low-cost AWS serverless deployment configuration prepared for **Weather-Aware Truck Routing** in **`ap-south-1` (Mumbai)** on branch `aws-deployment`.

---

## 1. AWS Architecture

```mermaid
flowchart TB
    Browser["User Browser (HTTPS)"]
    CF["Amazon CloudFront Distribution<br/>(HTTPS, DefaultRootObject index.html)"]
    S3["Private Amazon S3 Bucket<br/>(frontend/dist, OAC Read-Only)"]
    FURL["AWS Lambda Function URL<br/>(Public HTTPS, AuthType NONE)"]
    Lambda["AWS Lambda (Python 3.13, ARM64)<br/>Django ASGI + Mangum (lifespan=off)"]
    CW["CloudWatch Logs<br/>(7-Day Retention)"]
    ORS["OpenRouteService / HeiGIT"]
    OM["Open-Meteo Forecast API"]

    Browser -->|Static SPA| CF
    CF -->|SigV4 OAC| S3
    Browser -->|REST JSON + CORS| FURL
    FURL --> Lambda
    Lambda --> CW
    Lambda -->|HTTPS outbound| ORS
    Lambda -->|HTTPS outbound| OM
```

- **Backend:** Django REST API packaged as a `~9.69 MB` ZIP (`27.92 MB` uncompressed) and executed via `config.asgi.handler` on ARM64 Lambda (`ap-south-1`) behind a public Lambda Function URL.
- **Frontend:** Static Vite/React bundle (`frontend/dist`) hosted in a private S3 bucket and served strictly through CloudFront + Origin Access Control (OAC).
- **IaC:** Standard AWS CloudFormation in `infra/template.yaml` paired with AWS CLI scripts in `infra/scripts/` (requires neither Docker nor SAM CLI).

---

## 2. Why Lambda and Mangum Were Selected

- **Zero idle cost:** AWS Lambda scales to zero and bills per millisecond inside the permanent Always Free monthly allowance (`1,000,000` requests + `400,000 GB-s`), avoiding EC2/ECS/NAT Gateway/RDS hourly charges.
- **Native ASGI bridge:** `backend/config/asgi.py` already exposes Django's standard `application = get_asgi_application()`. Wrapping it with `handler = Mangum(application, lifespan="off")` translates AWS Lambda Function URL Payload Format `2.0` HTTP events into ASGI scopes while keeping `application` intact for local servers and preserving all DRF serializers, middleware, and routing/weather/risk services unchanged.
- **Why `lifespan="off"`:** Django's native `ASGIHandler` does not implement ASGI `lifespan.startup`/`shutdown` events; disabling Mangum lifespan handling prevents cold-start errors.

---

## 3. Why SQLite Uses `/tmp` (and Cache Behavior)

- **No persistent database required:** The application defines zero custom Django models or migrations. Only `GET /api/health/` executes `SELECT 1` via Django's default database connection (`backend/services/health_service.py`).
- **Ephemeral `/tmp` storage:** Lambda mounts the code directory (`/var/task`) read-only while `/tmp` is writable (`512 MB`). Setting `DATABASE_NAME=/tmp/db.sqlite3` allows SQLite connection checks without provisioning Amazon RDS. State in `/tmp` is discarded when Lambda recycles an execution environment and is never shared across concurrent instances.
- **`LocMemCache` scope:** `WEATHER_CACHE_TTL_SECONDS=600` caches Open-Meteo responses inside each Lambda instance's memory. Concurrent or cold-started containers maintain separate caches, reducing cost while still coalescing repeated warm-container requests.

---

## 4. Lambda Configuration

Defined in `infra/template.yaml` (`BackendFunction`, `BackendFunctionUrl`, `BackendLogGroup`, `BackendExecutionRole`):
- **Runtime / Architecture:** `python3.13`, `arm64` (Graviton2).
- **Memory / Ephemeral Storage:** `512 MB` RAM, `512 MB` `/tmp`.
- **Timeout:** `90 seconds` — covers cold start plus up to three sequential `15s` OpenRouteService requests (on trips `> 100 km`) and batched `15s` Open-Meteo requests.
- **Concurrency:** `ReservedConcurrentExecutions` is intentionally **omitted** so deployment respects `ap-south-1`'s `10` concurrent execution account quota. Provisioned concurrency, VPC attachment, NAT Gateway, and API Gateway are **not** used.
- **Function URL permissions:** Both `lambda:InvokeFunctionUrl` (`FunctionUrlAuthType: NONE`) and `lambda:InvokeFunction` (`InvokedViaFunctionUrl: true`) permissions are attached as required by AWS Lambda.
- **CloudWatch Logs:** Explicit `/aws/lambda/<project>-backend-<env>` log group with `RetentionInDays: 7` and least-privilege `logs:CreateLogStream` + `logs:PutLogEvents` permissions scoped strictly to `!GetAtt BackendLogGroup.Arn` (which already carries CloudWatch's `:*` stream suffix).

---

## 5. ARM64 Packaging (macOS Without Docker or SAM CLI)

Local virtual environments on macOS contain Darwin native binaries (such as `charset_normalizer` `*.darwin.so`) that crash on Amazon Linux 2023 Lambda.

`infra/scripts/build-lambda.sh` resolves this without Docker or SAM CLI by:
1. Cross-installing Python `3.13` Linux ARM64 wheels via `pip install --target ... --platform manylinux2014_aarch64 --platform manylinux_2_17_aarch64 --implementation cp --python-version 3.13 --abi cp313 --only-binary=:all:`.
2. Copying `manage.py`, `api/`, `config/`, and `services/`.
3. Stripping `__pycache__`, `*.pyc`, `tests/`, `.env*`, `.git`, `.DS_Store`, and `*.sqlite3*`.
4. Failing loudly if any `*darwin*.so`, `*.dylib`, `.env*`, or `*.sqlite3*` file is detected, or if package sizes exceed AWS Lambda's `250 MB` unzipped / `50 MB` zipped upload limits.

Verified reproducible build output (clamped ZIP timestamps & sorted entries): `27.92 MB` uncompressed / `9.69 MB` compressed (`4,161` files, with Linux `aarch64` `.so` wheels for `charset_normalizer`). Note that `backend/requirements.txt` uses compatible version bounds rather than pinned hashes, so rebuilding months later may fetch newer patch releases from PyPI.

---

## 6. CloudFormation Deployment Workflow

> **Important Security Requirement:** Deployment scripts in `infra/scripts/common.sh` reject AWS `root` credentials by default. Prefer a scoped IAM user/role; only if explicitly authorizing a one-time root deployment for an interview demo, prefix each command with `ALLOW_ROOT_DEPLOYMENT=1` (never save it in shell profiles or project files). Every script requires typing the exact confirmation phrase `DEPLOY WEATHER ROUTING TO AP-SOUTH-1`.

1. **Create the private S3 artifact bucket** (separate from the frontend bucket, with a 30-day artifact expiration lifecycle policy):
   ```bash
   ./infra/scripts/prepare-artifact-bucket.sh <globally-unique-artifact-bucket-name>
   ```
2. **Build, validate, upload (direct `PutObject`), and deploy the CloudFormation stack** (`ap-south-1`):
   ```bash
   ALLOW_ROOT_DEPLOYMENT=1 ./infra/scripts/deploy-backend.sh <globally-unique-artifact-bucket-name> weather-aware-truck-routing-prod
   ```
   - Instead of `aws cloudformation package` (whose internal S3 uploader uses concurrent `UploadPart` calls), `deploy-backend.sh` uploads `infra/.build/lambda-deployment.zip` with a single `aws s3api put-object` request (`--server-side-encryption AES256`, `--checksum-sha256`), using immutable keys `deployment-artifacts/lambda/<git-sha>/<artifact-sha256>.zip` and scoped retry/timeout settings (`retry_mode=standard`, `AWS_MAX_ATTEMPTS=8`, connect timeout `30s`, read timeout `120s`).
   - Immediately verifies the object via `aws s3api head-object --checksum-mode ENABLED` (`ContentLength`, `AES256`, `ChecksumSHA256`), then runs `aws cloudformation deploy` passing `ArtifactBucketName` and `ArtifactObjectKey`. If the exact immutable key (`<git-sha>/<sha256>.zip`) is already present and verified in S3 (or explicitly passed via `--artifact-key <s3-key>` / `ARTIFACT_OBJECT_KEY`), `deploy-backend.sh` verifies it with `HeadObject` and skips `PutObject` cleanly.
   - **Failure recovery:** If upload or CloudFormation deployment fails, no resources are automatically deleted; re-running with the same immutable key reuses the verified artifact. If an initial stack creation lands in `ROLLBACK_COMPLETE`, `deploy-backend.sh` stops before uploading and prints the required delete command (never delete the artifact bucket):
     ```bash
     aws cloudformation delete-stack --region ap-south-1 --stack-name weather-aware-truck-routing-prod
     aws cloudformation wait stack-delete-complete --region ap-south-1 --stack-name weather-aware-truck-routing-prod
     ```
   For subsequent backend code-only updates (preserving secrets already set by `configure-lambda-env.sh`), pass `--code-only`:
   ```bash
   ALLOW_ROOT_DEPLOYMENT=1 ./infra/scripts/deploy-backend.sh <globally-unique-artifact-bucket-name> weather-aware-truck-routing-prod --code-only
   ```
   *(If you run a full CloudFormation stack update later, rerun `configure-lambda-env.sh` afterward because CloudFormation resets out-of-band Lambda environment variables.)*
3. **Configure production secrets, host allowlist, and CORS origin** (Step 8 below).
4. **Build and deploy the React frontend to private S3 + CloudFront**:
   ```bash
   ./infra/scripts/deploy-frontend.sh weather-aware-truck-routing-prod
   ```
   Pass `--invalidate` only if needed (`/index.html` already uses CloudFront's `CachingDisabled` policy).

---

## 7. S3 and CloudFront Setup

- **S3 Frontend Bucket (`FrontendBucket`):** Private bucket with CloudFormation-generated physical name (`BucketName` omitted so generated names stay within S3's 63-character limit and export via `FrontendBucketName`), `BlockPublicAcls`, `BlockPublicPolicy`, `IgnorePublicAcls`, `RestrictPublicBuckets` all `true`, AES256 encryption, `BucketOwnerEnforced`, no website hosting, no versioning, and a bucket policy allowing `s3:GetObject` solely from `cloudfront.amazonaws.com` scoped to `AWS:SourceArn`.
- **CloudFront Distribution (`FrontendDistribution`):**
  - HTTPS forced (`ViewerProtocolPolicy: redirect-to-https`) using the default `*.cloudfront.net` certificate (no Route 53 or custom ACM costs).
  - Origin Access Control (`SigV4`) pointing to `FrontendBucket.RegionalDomainName` with `OriginAccessIdentity: ""`.
  - `DefaultRootObject: index.html` and `CachingDisabled` (`4135ea2d-6df8-44a3-9df3-4b5a84be39ad`) on `index.html`.
  - `CachingOptimized` (`658327ea-f89d-4fab-a63d-7e88639e58f6`) + `Cache-Control: public, max-age=31536000, immutable` on `/assets/*`.
  - `CustomErrorResponses` mapping `403` and `404` -> `/index.html` (`200`) for SPA routes. API calls target the separate Lambda Function URL origin directly so backend `404 no_routes_found` responses are never masked.

---

## 8. Environment Variable Configuration

Non-secret variables deployed in `infra/template.yaml`:
- `DJANGO_DEBUG=false`
- `DATABASE_NAME=/tmp/db.sqlite3`
- `ORS_BASE_URL=https://api.heigit.org`
- `ORS_REQUEST_TIMEOUT_SECONDS=15`
- `OPEN_METEO_BASE_URL=https://api.open-meteo.com/v1`
- `OPEN_METEO_TIMEOUT_SECONDS=15`
- `OPEN_METEO_BATCH_SIZE=20`
- `WEATHER_CACHE_TTL_SECONDS=600`

Secrets (`DJANGO_SECRET_KEY`, `ORS_API_KEY`) are **never** stored in CloudFormation templates, parameters, or scripts. Run the interactive helper after stack creation (it prompts with hidden input, writes a `0600` temporary JSON file deleted on exit, and preserves all other environment variables):

```bash
./infra/scripts/configure-lambda-env.sh weather-aware-truck-routing-prod
```

Or set them directly in the AWS Lambda Console under **Configuration -> Environment variables**.

---

## 9. CORS and Allowed-Host Configuration

With `DJANGO_DEBUG=false`, `backend/config/settings.py` enforces strict production checks (`ImproperlyConfigured` otherwise):
1. **`DJANGO_SECRET_KEY`:** Must be a real non-insecure secret (placeholders and `django-insecure-*` are rejected).
2. **`DJANGO_ALLOWED_HOSTS`:** Must match the exact deployed Lambda Function URL hostname (e.g., `<id>.lambda-url.ap-south-1.on.aws`), with `*` rejected.
3. **`CORS_ALLOWED_ORIGINS`:** Must match the exact CloudFront HTTPS origin (`https://<dist-id>.cloudfront.net`), with no wildcard `*`.
4. **Single-layer CORS:** Lambda Function URL CORS is deliberately omitted in `infra/template.yaml` so `django-cors-headers` remains the single authoritative source of `Access-Control-Allow-*` headers.
5. **Frontend runtime URL:** `deploy-frontend.sh` injects `VITE_API_BASE_URL=<BackendFunctionUrl>` at Vite build time; local `npm run dev` remains pointed at `http://localhost:8000` via `.env`.

---

## 10. Security Considerations

- **Public Function URL exposure (`AuthType: NONE`):** Anyone on the internet can send HTTP requests directly to the Lambda Function URL. **CORS is enforced only by web browsers and is not authentication**—scripts (`curl`, bots) ignore CORS headers.
- **OpenRouteService quota risk:** Non-browser traffic to `/api/routes/` or `/api/locations/autocomplete/` can consume your OpenRouteService daily quota (`ORS_API_KEY`). Monitor OpenRouteService usage and CloudWatch invocation metrics periodically, and delete or pause the Function URL (`AuthType: AWS_IAM` or delete stack) when demo periods finish.
- **Credential & artifact hygiene:** `.env`, `infra/.build/`, and `*.zip` are ignored by `.gitignore`. No AWS credentials, Django secrets, or ORS keys are stored in code, templates, or scripts.

---

## 11. Cost Assumptions and Possible Charges

Assuming the initial **12-month AWS Free Tier has expired**:
- **AWS Lambda + Function URL:** Always Free (`1,000,000` requests + `400,000 GB-s` compute/month; `100 GB/mo` global internet egress). Expected demo cost: **`$0.00/mo`**.
- **Amazon CloudFront:** Always Free (`1 TB/mo` egress + `10M` requests) or `$0/mo` Flat-Rate Free Plan; S3-to-CloudFront transfer is `$0.00`. Expected demo cost: **`$0.00/mo`**.
- **CloudWatch Logs:** Always Free up to `5 GB/mo` ingestion and storage globally; 7-day retention prevents accumulation. Expected demo cost: **`$0.00/mo`**.
- **Amazon S3 (`ap-south-1` — no ongoing Always Free tier):** `$0.025/GB-month` Standard storage + `$0.005/1k PUT` + `$0.0004/1k GET`. Storing `frontend/dist` (`~1.9 MB`) and deployment artifact ZIPs (`~10 MB` with 30-day expiration) totals **`~$0.00 – $0.02/month`**.
- **Watch out for:** High abusive traffic against the public Function URL, uncleaned artifact ZIPs if lifecycle rules are removed, or adding paid services (NAT Gateway, RDS, Route 53, WAF, custom domains). Budget alerts notify only and are not hard spending caps.

---

## 12. Cleanup and Resource Deletion Instructions

To tear down every AWS resource created by this deployment and stop all charges:

```bash
# 1. Empty the private frontend bucket (CloudFormation cannot delete non-empty buckets)
FRONTEND_BUCKET=$(aws cloudformation describe-stacks --region ap-south-1 --stack-name weather-aware-truck-routing-prod --query "Stacks[0].Outputs[?OutputKey=='FrontendBucketName'].OutputValue | [0]" --output text)
aws s3 rm "s3://${FRONTEND_BUCKET}" --recursive --region ap-south-1

# 2. Delete the CloudFormation stack (removes Lambda, Function URL, LogGroup, IAM role, CloudFront, FrontendBucket)
aws cloudformation delete-stack --region ap-south-1 --stack-name weather-aware-truck-routing-prod
aws cloudformation wait stack-delete-complete --region ap-south-1 --stack-name weather-aware-truck-routing-prod

# 3. Empty and delete the separate deployment artifact bucket
aws s3 rm "s3://<globally-unique-artifact-bucket-name>" --recursive --region ap-south-1
aws s3api delete-bucket --bucket "<globally-unique-artifact-bucket-name>" --region ap-south-1
```
