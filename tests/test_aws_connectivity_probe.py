import datetime
import json
import unittest
import urllib.parse
from typing import Dict, List, Tuple

from fastapi import HTTPException
from starlette.requests import Request

from backend.aws_probe import HttpResponse, sign_aws_v4_request
from backend.core import OmniSpaceStore
from backend.main import (
    StorageConnectionCreateReq,
    add_org_storage_connection,
    storage_engine,
    test_org_storage_connection as route_test_org_storage_connection,
)
from backend.storage_connectors import METADATA_BLOCKED_HOSTS, StorageAndOrgProvisioningEngine
from backend.tenant_vault import TenantVaultEngine


STS_OK_XML = (
    b"<GetCallerIdentityResponse>"
    b"<GetCallerIdentityResult>"
    b"<Arn>arn:aws:sts::123456789012:assumed-role/OmniSpaceQARole/qa-session</Arn>"
    b"<UserId>AROAEXAMPLE:qa-session</UserId>"
    b"<Account>123456789012</Account>"
    b"</GetCallerIdentityResult>"
    b"</GetCallerIdentityResponse>"
)

STS_EXPIRED_XML = (
    b"<ErrorResponse>"
    b"<Error><Code>ExpiredToken</Code><Message>The security token included in the request is expired</Message></Error>"
    b"</ErrorResponse>"
)


class TestAWSConnectivityProbe(unittest.TestCase):
    def setUp(self):
        self.store = OmniSpaceStore()
        self.vault = TenantVaultEngine(self.store)

    def _make_engine(self, responses: Dict[str, HttpResponse]):
        recorded: List[Tuple[str, str, Dict[str, str], bytes]] = []

        def fake_transport(method: str, url: str, headers: Dict[str, str], body: bytes, timeout: float) -> HttpResponse:
            recorded.append((method, url, headers, body))
            parsed = urllib.parse.urlparse(url)
            host = parsed.hostname or ""
            for key, resp in responses.items():
                if key == "sts" and host.startswith("sts."):
                    if isinstance(resp, Exception):
                        raise resp
                    return resp
                if key == "s3" and (".s3." in host or host.startswith("s3.")):
                    if isinstance(resp, Exception):
                        raise resp
                    return resp
            return HttpResponse(status=500, headers={}, body=b"unexpected url")

        engine = StorageAndOrgProvisioningEngine(self.store, self.vault, http_transport=fake_transport)
        return engine, recorded

    def test_ssrf_metadata_endpoint_blocked_on_save_and_ipv6(self):
        engine, _ = self._make_engine({})
        for blocked_host in sorted(METADATA_BLOCKED_HOSTS):
            host_part = f"[{blocked_host}]" if ":" in blocked_host else blocked_host
            bad_url = urllib.parse.urlunparse(("http", host_part, "/probe", "", "", ""))
            with self.assertRaises(ValueError) as ctx:
                engine.add_storage_connection(
                    actor_role="CENTRAL_ADMIN",
                    actor_tenant_id="horizon-univ",
                    target_tenant_id="horizon-univ",
                    name="SSRF Probe",
                    provider="S3_COMPATIBLE",
                    bucket_or_container="qa-bucket",
                    endpoint_url=bad_url,
                )
            self.assertIn("SSRF protection", str(ctx.exception))

    def test_aws_without_credentials_never_marks_healthy(self):
        engine, recorded = self._make_engine({})
        conn = engine.add_storage_connection(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            name="AWS Metadata Only",
            provider="AWS",
            bucket_or_container="omnispace-qa-bucket",
            region="ap-south-1",
        )
        self.assertEqual(conn["status"], "UNVERIFIED")
        self.assertFalse(conn["credentials_encrypted_with_cmek"])

        res = engine.test_storage_connection(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", conn["connection_id"]
        )
        self.assertEqual(res["status"], "UNVERIFIED")
        self.assertFalse(res["provider_connectivity_verified"])
        self.assertEqual(res["credential_type"], "NONE")
        self.assertEqual(recorded, [])

    def test_aws_live_sts_and_s3_head_bucket_with_short_lived_sts_credentials(self):
        engine, recorded = self._make_engine(
            {
                "sts": HttpResponse(status=200, headers={}, body=STS_OK_XML),
                "s3": HttpResponse(status=200, headers={"x-amz-bucket-region": "ap-south-1"}, body=b""),
            }
        )
        secret_key = "SUPER_SECRET_QA_VALUE_DO_NOT_LEAK"
        session_tok = "FwoGZXIvYXdzE_SHORT_LIVED_QA_TOKEN"
        conn = engine.add_storage_connection(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            name="AWS QA Bucket",
            provider="AWS",
            bucket_or_container="omnispace-qa-bucket",
            region="ap-south-1",
            auth_mode="IAM_ROLE_STS",
            credentials={
                "access_key_id": "ASIAQATEMPKEY1234567",
                "secret_access_key": secret_key,
                "session_token": session_tok,
            },
        )
        self.assertTrue(conn["credentials_encrypted_with_cmek"])
        self.assertEqual(conn["credential_type"], "TEMPORARY_STS")
        self.assertNotIn(secret_key, json.dumps(conn))
        self.assertNotIn(session_tok, json.dumps(conn))

        res = engine.test_storage_connection(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", conn["connection_id"]
        )
        self.assertEqual(res["status"], "HEALTHY")
        self.assertTrue(res["provider_connectivity_verified"])
        self.assertEqual(res["credential_type"], "TEMPORARY_STS")
        self.assertNotIn("security_recommendation", res)
        self.assertTrue(res["checks"]["sts_get_caller_identity"]["ok"])
        self.assertEqual(res["checks"]["sts_get_caller_identity"]["account_id"], "123456789012")
        self.assertTrue(res["checks"]["s3_head_bucket"]["ok"])
        self.assertEqual(res["checks"]["s3_head_bucket"]["region"], "ap-south-1")

        # Verify secrets are never leaked in response or event feed
        self.assertNotIn(secret_key, json.dumps(res))
        self.assertNotIn(session_tok, json.dumps(res))
        self.assertNotIn(secret_key, json.dumps(self.store.event_feed))

        # Verify actual STS + S3 calls were signed with SigV4 and included session token
        self.assertEqual(len(recorded), 2)
        sts_method, sts_url, sts_headers, sts_body = recorded[0]
        self.assertEqual(sts_method, "POST")
        self.assertEqual(urllib.parse.urlparse(sts_url).scheme, "https")
        self.assertTrue((urllib.parse.urlparse(sts_url).hostname or "").startswith("sts.ap-south-1."))
        self.assertEqual(sts_headers["x-amz-security-token"], session_tok)
        self.assertIn("AWS4-HMAC-SHA256 Credential=ASIAQATEMPKEY1234567/", sts_headers["authorization"])
        self.assertIn("/ap-south-1/sts/aws4_request", sts_headers["authorization"])
        self.assertIn(b"Action=GetCallerIdentity", sts_body)

        s3_method, s3_url, s3_headers, _ = recorded[1]
        self.assertEqual(s3_method, "HEAD")
        self.assertTrue((urllib.parse.urlparse(s3_url).hostname or "").startswith("omnispace-qa-bucket.s3.ap-south-1."))
        self.assertEqual(s3_headers["x-amz-security-token"], session_tok)
        self.assertIn("x-amz-content-sha256", s3_headers)
        self.assertIn("/ap-south-1/s3/aws4_request", s3_headers["authorization"])

    def test_aws_expired_token_and_s3_failure_modes(self):
        # 1. Expired STS token + S3 403
        engine, _ = self._make_engine(
            {
                "sts": HttpResponse(status=403, headers={}, body=STS_EXPIRED_XML),
                "s3": HttpResponse(status=403, headers={}, body=b""),
            }
        )
        conn = engine.add_storage_connection(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            name="AWS Expired STS",
            provider="AWS",
            bucket_or_container="omnispace-qa-bucket",
            region="ap-south-1",
            credentials={
                "access_key_id": "ASIAEXPIREDKEY123456",
                "secret_access_key": "expired-secret",
                "session_token": "expired-token",
            },
        )
        res = engine.test_storage_connection(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", conn["connection_id"]
        )
        self.assertEqual(res["status"], "FAILED")
        self.assertFalse(res["provider_connectivity_verified"])
        self.assertEqual(res["checks"]["sts_get_caller_identity"]["error_code"], "ExpiredToken")
        self.assertEqual(res["checks"]["s3_head_bucket"]["error_code"], "AccessDenied")

        # 2. STS OK, S3 301 wrong region
        engine_301, _ = self._make_engine(
            {
                "sts": HttpResponse(status=200, headers={}, body=STS_OK_XML),
                "s3": HttpResponse(status=301, headers={"x-amz-bucket-region": "us-west-2"}, body=b""),
            }
        )
        conn2 = engine_301.add_storage_connection(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            name="AWS Wrong Region",
            provider="AWS",
            bucket_or_container="omnispace-qa-bucket",
            region="ap-south-1",
            credentials={"access_key_id": "AKIASTATICKEY1234567", "secret_access_key": "static-secret"},
        )
        res2 = engine_301.test_storage_connection(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", conn2["connection_id"]
        )
        self.assertEqual(res2["status"], "FAILED")
        self.assertFalse(res2["provider_connectivity_verified"])
        self.assertTrue(res2["checks"]["sts_get_caller_identity"]["ok"])
        self.assertEqual(res2["checks"]["s3_head_bucket"]["error_code"], "PermanentRedirect")
        self.assertEqual(res2["checks"]["s3_head_bucket"]["actual_bucket_region"], "us-west-2")
        self.assertIn("security_recommendation", res2)

    def test_aws_network_unreachable_returns_unreachable(self):
        engine, _ = self._make_engine(
            {
                "sts": ConnectionError("DNS lookup failed"),
                "s3": ConnectionError("DNS lookup failed"),
            }
        )
        conn = engine.add_storage_connection(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            name="AWS Offline",
            provider="AWS",
            bucket_or_container="omnispace-qa-bucket",
            region="ap-south-1",
            credentials={"access_key_id": "ASIAOFFLINE123456789", "secret_access_key": "secret", "session_token": "tok"},
        )
        res = engine.test_storage_connection(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", conn["connection_id"]
        )
        self.assertEqual(res["status"], "UNREACHABLE")
        self.assertFalse(res["provider_connectivity_verified"])

    def test_dotted_bucket_uses_path_style_and_input_validation_blocks_injection(self):
        engine, recorded = self._make_engine(
            {
                "sts": HttpResponse(status=200, headers={}, body=STS_OK_XML),
                "s3": HttpResponse(status=200, headers={}, body=b""),
            }
        )
        conn = engine.add_storage_connection(
            actor_role="CENTRAL_ADMIN",
            actor_tenant_id="horizon-univ",
            target_tenant_id="horizon-univ",
            name="Dotted QA Bucket",
            provider="AWS",
            bucket_or_container="qa.omnispace.bucket",
            region="us-east-1",
            credentials={"access_key_id": "ASIADOT1234567890123", "secret_access_key": "secret", "session_token": "tok"},
        )
        res = engine.test_storage_connection(
            "CENTRAL_ADMIN", "horizon-univ", "horizon-univ", conn["connection_id"]
        )
        self.assertEqual(res["status"], "HEALTHY")
        parsed_s3 = urllib.parse.urlparse(recorded[1][1])
        self.assertTrue((parsed_s3.hostname or "").startswith("s3.us-east-1."))
        self.assertEqual(parsed_s3.path, "/qa.omnispace.bucket")

        # Host-injection bucket and partial credentials rejected
        with self.assertRaises(ValueError):
            engine.add_storage_connection(
                actor_role="CENTRAL_ADMIN",
                actor_tenant_id="horizon-univ",
                target_tenant_id="horizon-univ",
                name="Bad Bucket",
                provider="AWS",
                bucket_or_container="bucket@invalid-host",
                region="ap-south-1",
            )
        with self.assertRaises(ValueError):
            engine.add_storage_connection(
                actor_role="CENTRAL_ADMIN",
                actor_tenant_id="horizon-univ",
                target_tenant_id="horizon-univ",
                name="Partial Creds",
                provider="AWS",
                bucket_or_container="omnispace-qa-bucket",
                region="ap-south-1",
                credentials={"access_key_id": "ASIAONLYKEY"},
            )

    def test_sigv4_deterministic_signature(self):
        fixed_now = datetime.datetime(2026, 12, 14, 12, 0, 0, tzinfo=datetime.timezone.utc)
        target_url = urllib.parse.urlunparse(("https", "sts.ap-south-1.example.test", "/", "", "", ""))
        h = sign_aws_v4_request(
            method="POST",
            url=target_url,
            region="ap-south-1",
            service="sts",
            access_key_id="AKIAIOSFODNN7EXAMPLE",
            secret_access_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
            headers={"content-type": "application/x-www-form-urlencoded; charset=utf-8"},
            body=b"Action=GetCallerIdentity&Version=2011-06-15",
            now=fixed_now,
        )
        self.assertEqual(h["x-amz-date"], "20261214T120000Z")
        self.assertIn("SignedHeaders=content-type;host;x-amz-date", h["authorization"])
        self.assertIn("Signature=", h["authorization"])

    def test_fastapi_test_endpoint_end_to_end(self):
        dummy_req = Request({"type": "http", "headers": [], "method": "POST", "path": "/api/v1/storage/horizon-univ/connections"})
        original_transport = storage_engine.http_transport
        created_cid = None
        try:
            def mock_transport(method, url, headers, body, timeout):
                host = urllib.parse.urlparse(url).hostname or ""
                if host.startswith("sts."):
                    return HttpResponse(status=200, headers={}, body=STS_OK_XML)
                if "qa-route-bucket" in host:
                    return HttpResponse(status=200, headers={"x-amz-bucket-region": "ap-south-1"}, body=b"")
                return HttpResponse(status=404, headers={}, body=b"")

            storage_engine.http_transport = mock_transport

            # 1. Confirm SSRF still returns HTTP 400
            first_blocked = sorted(METADATA_BLOCKED_HOSTS)[0]
            bad_url = urllib.parse.urlunparse(("http", first_blocked, "/probe", "", "", ""))
            with self.assertRaises(HTTPException) as bad_ctx:
                add_org_storage_connection(
                    "horizon-univ",
                    StorageConnectionCreateReq(
                        tenant_id="horizon-univ",
                        role="CENTRAL_ADMIN",
                        name="SSRF Check",
                        provider="S3_COMPATIBLE",
                        bucket_or_container="qa-route-bucket",
                        endpoint_url=bad_url,
                    ),
                    dummy_req,
                )
            self.assertEqual(bad_ctx.exception.status_code, 400)
            self.assertIn("Blocked cloud metadata endpoint (SSRF protection).", bad_ctx.exception.detail)

            # 2. Save AWS connection with short-lived STS creds and test live via route
            created = add_org_storage_connection(
                "horizon-univ",
                StorageConnectionCreateReq(
                    tenant_id="horizon-univ",
                    role="CENTRAL_ADMIN",
                    name="AWS QA Live",
                    provider="AWS",
                    bucket_or_container="qa-route-bucket",
                    region="ap-south-1",
                    credentials={
                        "access_key_id": "ASIAQAROUTE123456789",
                        "secret_access_key": "qa-route-secret",
                        "session_token": "qa-route-session-token",
                    },
                ),
                dummy_req,
            )
            created_cid = created["connection_id"]
            self.assertEqual(created["status"], "UNVERIFIED")

            body = route_test_org_storage_connection(
                target_tenant_id="horizon-univ",
                connection_id=created_cid,
                request=dummy_req,
                tenant_id="horizon-univ",
                role="CENTRAL_ADMIN",
                verify_mode="live",
            )
            self.assertEqual(body["status"], "HEALTHY")
            self.assertTrue(body["provider_connectivity_verified"])
            self.assertTrue(body["checks"]["sts_get_caller_identity"]["ok"])
            self.assertTrue(body["checks"]["s3_head_bucket"]["ok"])
        finally:
            storage_engine.http_transport = original_transport
            if created_cid:
                storage_engine.delete_storage_connection("CENTRAL_ADMIN", "horizon-univ", "horizon-univ", created_cid)


if __name__ == "__main__":
    unittest.main()
