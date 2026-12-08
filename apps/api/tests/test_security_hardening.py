"""RF-34 deployment security hardening tests (TC-34.1 to TC-34.7)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sanad_api.config import Settings
from sanad_api.main import create_app
from tests.conftest import REPO_ROOT


def _make_client(tmp_path: Path, **overrides: object) -> TestClient:
    tmp_path.mkdir(parents=True, exist_ok=True)
    defaults: dict[str, object] = {
        "database_url": f"sqlite:///{tmp_path / 'sec.db'}",
        "repo_root": REPO_ROOT,
        "reviewer_password": "a-very-strong-reviewer-secret-1234",
        "mock_facility_password": "a-very-strong-facility-secret-5678",
    }
    defaults.update(overrides)
    app = create_app(settings=Settings(**defaults))  # type: ignore[arg-type]
    return TestClient(app)


def test_tc_34_1_cors_rejects_foreign_origin_and_allows_listed_origin(tmp_path: Path) -> None:
    same_origin_client = _make_client(tmp_path / "a")
    resp = same_origin_client.get("/version", headers={"Origin": "https://evil.example"})
    assert resp.status_code == 200
    assert "access-control-allow-origin" not in resp.headers

    listed_client = _make_client(
        tmp_path / "b", allowed_origins=("https://sanad.example",)
    )
    bad = listed_client.get("/version", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in bad.headers
    good = listed_client.get("/version", headers={"Origin": "https://sanad.example"})
    assert good.headers.get("access-control-allow-origin") == "https://sanad.example"


def test_tc_34_2_security_headers_present_on_api_vercel_and_nginx(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    resp = client.get("/version", headers={"X-Forwarded-Proto": "https"})
    assert resp.status_code == 200
    assert "default-src 'self'" in resp.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in resp.headers["content-security-policy"]
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["referrer-policy"] == "no-referrer"
    assert "camera=()" in resp.headers["permissions-policy"]
    assert "max-age=" in resp.headers["strict-transport-security"]
    assert "Server-Timing" in resp.headers

    vercel_cfg = json.loads((REPO_ROOT / "vercel.json").read_text("utf-8"))
    all_headers = {
        h["key"]: h["value"]
        for entry in vercel_cfg["headers"]
        for h in entry["headers"]
    }
    for key in (
        "Content-Security-Policy",
        "Strict-Transport-Security",
        "X-Content-Type-Options",
        "Referrer-Policy",
        "Permissions-Policy",
    ):
        assert key in all_headers

    nginx_tpl = (REPO_ROOT / "apps/web/nginx/default.conf.template").read_text("utf-8")
    for token in (
        "Content-Security-Policy",
        "X-Content-Type-Options",
        "Referrer-Policy",
        "Permissions-Policy",
    ):
        assert token in nginx_tpl


def test_tc_34_3_non_local_refuses_weak_or_default_staff_passwords(tmp_path: Path) -> None:
    for bad_pw in (None, "", "123456", "12345678", "password", "changeme", "short-15-chars!"):
        with pytest.raises(ValueError):
            _make_client(
                tmp_path / "weak",
                env="production",
                reviewer_password=bad_pw,
            )
    client = _make_client(tmp_path / "strong", env="production")
    assert client.get("/version").status_code == 200

    run_sh = (REPO_ROOT / "run.sh").read_text("utf-8")
    assert 'DEFAULT_PASSWORD:-123456' not in run_sh


def test_tc_34_4_non_local_hides_api_docs_and_openapi(tmp_path: Path) -> None:
    prod_client = _make_client(tmp_path / "prod", env="production")
    assert prod_client.get("/api/docs").status_code == 404
    assert prod_client.get("/api/redoc").status_code == 404
    assert prod_client.get("/api/openapi.json").status_code == 404

    local_client = _make_client(tmp_path / "local", env="local")
    assert local_client.get("/api/openapi.json").status_code == 200


def test_tc_34_5_extra_rate_limit_buckets_registered_and_enforced(tmp_path: Path) -> None:
    client = _make_client(
        tmp_path,
        chat_interpret_per_minute_per_ip=1,
        document_per_minute_per_ip=1,
        review_requests_per_minute_per_ip=1,
        referrals_per_minute_per_ip=1,
    )
    limiters = client.app.state.rate_limiters  # type: ignore[attr-defined]
    buckets = (
        "cases",
        "login",
        "chat_interpret",
        "document",
        "review_requests",
        "mock_referral",
    )
    for bucket in buckets:
        assert bucket in limiters
    assert limiters["chat_interpret"].allow("127.0.0.1") is True
    assert limiters["chat_interpret"].allow("127.0.0.1") is False


def test_tc_34_6_nginx_uses_trusted_proxy_cidr_not_wildcard() -> None:
    nginx_tpl = (REPO_ROOT / "apps/web/nginx/default.conf.template").read_text("utf-8")
    assert "set_real_ip_from ${TRUSTED_PROXY_CIDR};" in nginx_tpl
    assert "set_real_ip_from 0.0.0.0/0;" not in nginx_tpl


def test_tc_34_7_error_bodies_never_leak_stack_trace_paths_or_sql(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    resp = client.post("/api/cases", json={"unexpected_field": "x"})
    assert resp.status_code == 422
    body = resp.text
    for forbidden in ("Traceback", "SELECT ", "INSERT ", "/Users/", "sanad_api/"):
        assert forbidden not in body
