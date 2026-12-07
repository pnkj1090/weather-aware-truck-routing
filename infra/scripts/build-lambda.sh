#!/usr/bin/env bash
# Build an AWS Lambda ARM64 (Python 3.13) deployment ZIP for the Django ASGI backend.
# This script only builds local artifacts under infra/.build/ and never deploys to AWS.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
BACKEND_DIR="${ROOT_DIR}/backend"
BUILD_DIR="${ROOT_DIR}/infra/.build"
STAGE_DIR="${BUILD_DIR}/package"
ZIP_PATH="${BUILD_DIR}/lambda-deployment.zip"

PYTHON_VERSION="3.13"
PYTHON_ABI="cp313"
MAX_UNZIPPED_BYTES=262144000  # 250 MB AWS Lambda unzipped limit
MAX_ZIPPED_BYTES=52428800     # 50 MB AWS Lambda direct ZIP upload limit

if [[ -x "${BACKEND_DIR}/.venv/bin/pip" ]]; then
  PIP_BIN="${BACKEND_DIR}/.venv/bin/pip"
elif command -v pip3 >/dev/null 2>&1; then
  PIP_BIN="$(command -v pip3)"
else
  echo "ERROR: pip is required to build the Lambda package." >&2
  exit 1
fi

echo "==> Cleaning build directory: ${BUILD_DIR}"
rm -rf "${STAGE_DIR}" "${ZIP_PATH}"
mkdir -p "${STAGE_DIR}"

echo "==> Installing Linux ARM64 (Python ${PYTHON_VERSION}) wheels into staging directory..."
"${PIP_BIN}" install \
  --no-cache-dir \
  --disable-pip-version-check \
  --target "${STAGE_DIR}" \
  --platform manylinux2014_aarch64 \
  --platform manylinux_2_17_aarch64 \
  --implementation cp \
  --python-version "${PYTHON_VERSION}" \
  --abi "${PYTHON_ABI}" \
  --only-binary=:all: \
  -r "${BACKEND_DIR}/requirements.txt"

echo "==> Copying Django application modules..."
cp "${BACKEND_DIR}/manage.py" "${STAGE_DIR}/manage.py"
for app_dir in api config services; do
  cp -R "${BACKEND_DIR}/${app_dir}" "${STAGE_DIR}/${app_dir}"
done

echo "==> Pruning caches, tests, and non-deployment files..."
find "${STAGE_DIR}" \( \
  -name "__pycache__" -o \
  -name "*.pyc" -o \
  -name "*.pyo" -o \
  -name "*.pyd" -o \
  -name ".DS_Store" -o \
  -name ".env" -o \
  -name ".env.*" -o \
  -name "*.sqlite3*" -o \
  -name "tests" -o \
  -name ".git" \
\) -prune -exec rm -rf {} +

echo "==> Verifying Lambda handler and Linux ARM64 binary compatibility..."
if [[ ! -f "${STAGE_DIR}/config/asgi.py" ]]; then
  echo "ERROR: config/asgi.py not found at package root." >&2
  exit 1
fi

if grep -qE "handler[[:space:]]*=" "${STAGE_DIR}/config/asgi.py"; then
  :
else
  echo "ERROR: Mangum handler export not found in config/asgi.py." >&2
  exit 1
fi

MACOS_BINARIES="$(find "${STAGE_DIR}" -type f \( -name "*darwin*.so" -o -name "*.dylib" \) || true)"
if [[ -n "${MACOS_BINARIES}" ]]; then
  echo "ERROR: Incompatible macOS native binaries detected in Lambda package:" >&2
  echo "${MACOS_BINARIES}" >&2
  exit 1
fi

SUSPICIOUS_FILES="$(find "${STAGE_DIR}" \( -name ".env*" -o -name "*.sqlite3*" -o -name ".git" \) || true)"
if [[ -n "${SUSPICIOUS_FILES}" ]]; then
  echo "ERROR: Forbidden environment, database, or VCS files detected:" >&2
  echo "${SUSPICIOUS_FILES}" >&2
  exit 1
fi

echo "==> Creating ZIP archive: ${ZIP_PATH}"
python3 - <<PY
import os
import zipfile

stage_dir = "${STAGE_DIR}"
zip_path = "${ZIP_PATH}"

file_count = 0
uncompressed_bytes = 0
with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
    for root, dirs, files in os.walk(stage_dir):
        dirs.sort()
        for filename in sorted(files):
            abs_path = os.path.join(root, filename)
            rel_path = os.path.relpath(abs_path, stage_dir)
            with open(abs_path, "rb") as src:
                data = src.read()
            uncompressed_bytes += len(data)
            info = zipfile.ZipInfo(filename=rel_path, date_time=(2026, 1, 1, 0, 0, 0))
            mode = os.stat(abs_path).st_mode & 0o777
            info.external_attr = (mode or 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
            file_count += 1

compressed_bytes = os.path.getsize(zip_path)
print(f"PACKAGE_FILES: {file_count}")
print(f"UNCOMPRESSED_BYTES: {uncompressed_bytes} ({uncompressed_bytes / (1024 * 1024):.2f} MB)")
print(f"COMPRESSED_BYTES: {compressed_bytes} ({compressed_bytes / (1024 * 1024):.2f} MB)")

if uncompressed_bytes > ${MAX_UNZIPPED_BYTES}:
    raise SystemExit(
        f"ERROR: Uncompressed package ({uncompressed_bytes} bytes) exceeds AWS Lambda limit (${MAX_UNZIPPED_BYTES} bytes)."
    )
if compressed_bytes > ${MAX_ZIPPED_BYTES}:
    raise SystemExit(
        f"ERROR: Compressed package ({compressed_bytes} bytes) exceeds 50 MB direct ZIP limit (${MAX_ZIPPED_BYTES} bytes)."
    )
PY

echo "==> Lambda ARM64 package built successfully: ${ZIP_PATH}"
