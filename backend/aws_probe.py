"""
Live AWS & S3-Compatible Connectivity Verification (Pure Python Stdlib SigV4).

Performs real, read-only AWS API checks without requiring boto3:
- AWS STS GetCallerIdentity (verifies credentials, expiration, and caller ARN/Account)
- Amazon S3 HeadBucket (verifies bucket existence, region match, and read/list permission)

Security guarantees:
- Never logs or returns secret_access_key or session_token.
- Disables automatic HTTP redirect following to prevent redirect-based SSRF and
  to accurately surface S3 301 wrong-region responses.
- Enforces strict bucket/region input validation and short network timeouts.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple


AWS_REGION_RE = re.compile(r"^[a-z]{2}(-[a-z0-9]+)+-\d+$")
S3_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
IPV4_LIKE_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()


@dataclass
class HttpResponse:
    status: int
    headers: Dict[str, str]
    body: bytes


HttpTransport = Callable[[str, str, Dict[str, str], bytes, float], HttpResponse]


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _default_http_transport(
    method: str,
    url: str,
    headers: Dict[str, str],
    body: bytes,
    timeout: float,
) -> HttpResponse:
    req = urllib.request.Request(
        url=url,
        data=body if method.upper() not in ("GET", "HEAD") else None,
        headers=headers,
        method=method.upper(),
    )
    opener = urllib.request.build_opener(
        _NoRedirectHandler(),
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return HttpResponse(status=resp.status, headers=resp_headers, body=resp.read())
    except urllib.error.HTTPError as exc:
        resp_headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        try:
            err_body = exc.read()
        except Exception:
            err_body = b""
        return HttpResponse(status=exc.code, headers=resp_headers, body=err_body)


def validate_aws_region(region: str) -> str:
    clean = (region or "").strip().lower()
    if not clean or not AWS_REGION_RE.match(clean):
        raise ValueError(
            f"Invalid AWS region '{region}'. Expected a valid region code such as 'ap-south-1' or 'us-east-1'."
        )
    return clean


def validate_s3_bucket_name(bucket: str) -> str:
    clean = (bucket or "").strip()
    if (
        not clean
        or not S3_BUCKET_RE.match(clean)
        or ".." in clean
        or IPV4_LIKE_RE.match(clean)
    ):
        raise ValueError(
            f"Invalid S3 bucket name '{bucket}'. Bucket names must be 3-63 lowercase letters, digits, dots, or hyphens."
        )
    return clean


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def sign_aws_v4_request(
    *,
    method: str,
    url: str,
    region: str,
    service: str,
    access_key_id: str,
    secret_access_key: str,
    session_token: Optional[str] = None,
    headers: Optional[Dict[str, str]] = None,
    body: bytes = b"",
    now: Optional[datetime.datetime] = None,
) -> Dict[str, str]:
    """Return request headers signed with AWS Signature Version 4."""
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc
    canonical_uri = urllib.parse.quote(parsed.path or "/", safe="/-_.~")

    # Canonicalize query string if present
    query_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    query_pairs.sort(key=lambda kv: (kv[0], kv[1]))
    canonical_querystring = "&".join(
        f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(v, safe='-_.~')}"
        for k, v in query_pairs
    )

    ts = now or datetime.datetime.now(datetime.timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=datetime.timezone.utc)
    amz_date = ts.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = ts.strftime("%Y%m%d")

    payload_hash = hashlib.sha256(body).hexdigest() if body else EMPTY_SHA256

    normalized_headers: Dict[str, str] = {}
    for k, v in (headers or {}).items():
        normalized_headers[k.strip().lower()] = re.sub(r"\s+", " ", str(v).strip())

    normalized_headers["host"] = host
    normalized_headers["x-amz-date"] = amz_date
    if service == "s3":
        normalized_headers["x-amz-content-sha256"] = payload_hash
    if session_token:
        normalized_headers["x-amz-security-token"] = session_token.strip()

    sorted_keys = sorted(normalized_headers.keys())
    canonical_headers = "".join(f"{k}:{normalized_headers[k]}\n" for k in sorted_keys)
    signed_headers = ";".join(sorted_keys)

    canonical_request = "\n".join(
        [
            method.upper(),
            canonical_uri,
            canonical_querystring,
            canonical_headers,
            signed_headers,
            payload_hash,
        ]
    )

    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )

    k_date = _hmac_sha256(("AWS4" + secret_access_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    k_signing = _hmac_sha256(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    out_headers = dict(normalized_headers)
    out_headers["authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={access_key_id}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return out_headers


def _parse_xml_fields(body: bytes) -> Dict[str, str]:
    result: Dict[str, str] = {}
    if not body:
        return result
    upper = body.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        return result
    try:
        root = ET.fromstring(body)  # nosec B314
    except ET.ParseError:
        return result
    for elem in root.iter():
        tag = elem.tag.split("}", 1)[-1]
        if elem.text and elem.text.strip():
            result[tag] = elem.text.strip()
    return result


def extract_aws_credentials(credentials: Optional[Dict[str, Any]]) -> Tuple[str, str, Optional[str]]:
    """Extract (access_key_id, secret_access_key, session_token) from stored credentials dict."""
    if not isinstance(credentials, dict):
        return "", "", None
    access_key = str(
        credentials.get("access_key_id")
        or credentials.get("aws_access_key_id")
        or ""
    ).strip()
    secret_key = str(
        credentials.get("secret_access_key")
        or credentials.get("aws_secret_access_key")
        or ""
    ).strip()
    session_token = str(
        credentials.get("session_token")
        or credentials.get("aws_session_token")
        or ""
    ).strip() or None
    return access_key, secret_key, session_token


def check_sts_caller_identity(
    *,
    region: str,
    access_key_id: str,
    secret_access_key: str,
    session_token: Optional[str] = None,
    timeout: float = 8.0,
    transport: HttpTransport = _default_http_transport,
) -> Dict[str, Any]:
    """Call AWS STS GetCallerIdentity to verify live AWS credential validity."""
    clean_region = validate_aws_region(region)
    url = f"https://sts.{clean_region}.amazonaws.com/"
    body = b"Action=GetCallerIdentity&Version=2011-06-15"
    headers = sign_aws_v4_request(
        method="POST",
        url=url,
        region=clean_region,
        service="sts",
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        session_token=session_token,
        headers={"content-type": "application/x-www-form-urlencoded; charset=utf-8"},
        body=body,
    )
    try:
        resp = transport("POST", url, headers, body, timeout)
    except Exception as exc:
        return {
            "ok": False,
            "unreachable": True,
            "http_status": None,
            "error_code": "NetworkError",
            "message": f"Failed to reach AWS STS endpoint ({clean_region}): {exc}",
        }

    fields = _parse_xml_fields(resp.body)
    if resp.status == 200 and fields.get("Account"):
        return {
            "ok": True,
            "unreachable": False,
            "http_status": 200,
            "account_id": fields.get("Account", ""),
            "caller_arn": fields.get("Arn", ""),
            "user_id": fields.get("UserId", ""),
            "region": clean_region,
        }

    err_code = fields.get("Code") or f"HTTP_{resp.status}"
    err_msg = fields.get("Message") or f"AWS STS GetCallerIdentity returned HTTP {resp.status}."
    return {
        "ok": False,
        "unreachable": False,
        "http_status": resp.status,
        "error_code": err_code,
        "message": err_msg,
    }


def check_s3_head_bucket(
    *,
    bucket: str,
    region: str,
    access_key_id: str,
    secret_access_key: str,
    session_token: Optional[str] = None,
    endpoint_url: str = "",
    timeout: float = 8.0,
    transport: HttpTransport = _default_http_transport,
) -> Dict[str, Any]:
    """Call S3 HeadBucket to verify bucket existence, region, and caller access."""
    clean_bucket = validate_s3_bucket_name(bucket)
    clean_region = (region or "").strip().lower()
    if endpoint_url.strip():
        base = endpoint_url.strip().rstrip("/")
        url = f"{base}/{clean_bucket}"
        sign_region = clean_region or "us-east-1"
    else:
        sign_region = validate_aws_region(clean_region)
        if "." in clean_bucket:
            # Path-style avoids TLS wildcard mismatch for dotted bucket names
            url = f"https://s3.{sign_region}.amazonaws.com/{clean_bucket}"
        else:
            url = f"https://{clean_bucket}.s3.{sign_region}.amazonaws.com/"

    headers = sign_aws_v4_request(
        method="HEAD",
        url=url,
        region=sign_region,
        service="s3",
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        session_token=session_token,
        body=b"",
    )
    try:
        resp = transport("HEAD", url, headers, b"", timeout)
    except Exception as exc:
        return {
            "ok": False,
            "unreachable": True,
            "http_status": None,
            "bucket": clean_bucket,
            "region": sign_region,
            "error_code": "NetworkError",
            "message": f"Failed to reach S3 endpoint for bucket '{clean_bucket}': {exc}",
        }

    bucket_region = resp.headers.get("x-amz-bucket-region", "")
    if resp.status == 200:
        return {
            "ok": True,
            "unreachable": False,
            "http_status": 200,
            "bucket": clean_bucket,
            "region": bucket_region or sign_region,
        }

    if resp.status == 301:
        hint = f" Bucket resides in region '{bucket_region}'." if bucket_region else ""
        return {
            "ok": False,
            "unreachable": False,
            "http_status": 301,
            "bucket": clean_bucket,
            "region": sign_region,
            "actual_bucket_region": bucket_region,
            "error_code": "PermanentRedirect",
            "message": f"S3 bucket '{clean_bucket}' region mismatch (configured '{sign_region}').{hint}",
        }

    if resp.status == 403:
        return {
            "ok": False,
            "unreachable": False,
            "http_status": 403,
            "bucket": clean_bucket,
            "region": sign_region,
            "error_code": "AccessDenied",
            "message": f"Access denied to S3 bucket '{clean_bucket}' (check IAM s3:ListBucket permission and credentials).",
        }

    if resp.status == 404:
        return {
            "ok": False,
            "unreachable": False,
            "http_status": 404,
            "bucket": clean_bucket,
            "region": sign_region,
            "error_code": "NoSuchBucket",
            "message": f"S3 bucket '{clean_bucket}' does not exist in region '{sign_region}'.",
        }

    return {
        "ok": False,
        "unreachable": False,
        "http_status": resp.status,
        "bucket": clean_bucket,
        "region": sign_region,
        "error_code": f"HTTP_{resp.status}",
        "message": f"S3 HeadBucket for '{clean_bucket}' returned HTTP {resp.status}.",
    }


def verify_aws_connection(
    *,
    provider: str,
    bucket: str,
    region: str,
    endpoint_url: str,
    credentials: Optional[Dict[str, Any]],
    verify_mode: str = "live",
    timeout: float = 8.0,
    transport: HttpTransport = _default_http_transport,
) -> Dict[str, Any]:
    """
    Execute live AWS / S3-Compatible provider verification.

    - For AWS (without custom endpoint_url): runs STS GetCallerIdentity AND S3 HeadBucket
      (unless verify_mode is 'sts_only' or 's3_only').
    - For S3_COMPATIBLE (or AWS with custom endpoint_url): runs S3 HeadBucket against endpoint_url.
    """
    prov = provider.strip().upper()
    mode = (verify_mode or "live").strip().lower()
    if mode not in ("live", "sts_only", "s3_only"):
        raise ValueError("verify_mode must be one of: 'live', 'sts_only', 's3_only'.")

    access_key, secret_key, session_token = extract_aws_credentials(credentials)
    if not access_key or not secret_key:
        return {
            "status": "UNVERIFIED",
            "provider_connectivity_verified": False,
            "verification_mode": mode,
            "credential_type": "NONE",
            "checks": {},
            "detail": (
                f"No {prov} credentials stored. Add narrowly scoped, short-lived credentials "
                "(access_key_id, secret_access_key, and session_token) to perform a live provider check."
            ),
        }

    cred_type = "TEMPORARY_STS" if session_token else "STATIC_ACCESS_KEY"
    checks: Dict[str, Any] = {}
    run_sts = prov == "AWS" and not endpoint_url.strip() and mode in ("live", "sts_only")
    run_s3 = mode in ("live", "s3_only") or prov == "S3_COMPATIBLE" or bool(endpoint_url.strip())

    if run_sts:
        checks["sts_get_caller_identity"] = check_sts_caller_identity(
            region=region,
            access_key_id=access_key,
            secret_access_key=secret_key,
            session_token=session_token,
            timeout=timeout,
            transport=transport,
        )

    if run_s3:
        checks["s3_head_bucket"] = check_s3_head_bucket(
            bucket=bucket,
            region=region,
            access_key_id=access_key,
            secret_access_key=secret_key,
            session_token=session_token,
            endpoint_url=endpoint_url,
            timeout=timeout,
            transport=transport,
        )

    all_ok = bool(checks) and all(c.get("ok") for c in checks.values())
    any_unreachable = any(c.get("unreachable") for c in checks.values())

    if all_ok:
        status = "HEALTHY"
        detail = f"Live {prov} verification succeeded."
    elif any_unreachable:
        status = "UNREACHABLE"
        failed_msgs = [c["message"] for c in checks.values() if not c.get("ok") and c.get("message")]
        detail = " ".join(failed_msgs) or f"Could not reach {prov} endpoint."
    else:
        status = "FAILED"
        failed_msgs = [c["message"] for c in checks.values() if not c.get("ok") and c.get("message")]
        detail = " ".join(failed_msgs) or f"Live {prov} verification failed."

    result: Dict[str, Any] = {
        "status": status,
        "provider_connectivity_verified": all_ok,
        "verification_mode": mode,
        "credential_type": cred_type,
        "checks": checks,
        "detail": detail,
    }
    if cred_type == "STATIC_ACCESS_KEY":
        result["security_recommendation"] = (
            "Static access keys detected. For QA and production, prefer short-lived STS credentials "
            "with a session_token scoped to a dedicated bucket."
        )
    return result
