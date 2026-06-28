"""tests/test_security.py — seguridad de endpoints, headers y autenticación."""

import io

import pytest


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def client(test_env, monkeypatch):
    """Flask test client con env de seguridad explícito."""
    monkeypatch.setenv("DASHBOARD_PASSWORD", "test-pass-2026")
    monkeypatch.setenv("ZAPIER_WEBHOOK_SECRET", "zapier-test-secret")
    # El .env real puede haber quedado cacheado por init_db() en test_env;
    # limpiamos para que create_app() lea los valores monkeypatched.
    from app.config import get_settings
    get_settings.cache_clear()
    from app import create_app
    app = create_app()
    with app.test_client() as c:
        yield c


@pytest.fixture
def authed_client(client):
    """Cliente ya autenticado en el dashboard."""
    client.post("/login", data={"password": "test-pass-2026"}, follow_redirects=False)
    return client


# ---------------------------------------------------------------------------
# A. Security headers — presentes en cada respuesta
# ---------------------------------------------------------------------------

class TestSecurityHeaders:
    def test_x_frame_options(self, client):
        r = client.get("/api/v1/health")
        assert r.headers["X-Frame-Options"] == "DENY"

    def test_x_content_type_options(self, client):
        r = client.get("/api/v1/health")
        assert r.headers["X-Content-Type-Options"] == "nosniff"

    def test_referrer_policy(self, client):
        r = client.get("/api/v1/health")
        assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"

    def test_no_hsts_in_testing(self, client):
        """HSTS solo se activa con is_production=True."""
        r = client.get("/api/v1/health")
        assert "Strict-Transport-Security" not in r.headers


# ---------------------------------------------------------------------------
# B. require_session_auth — retorna JSON 401, no redirect HTML
# ---------------------------------------------------------------------------

class TestRequireSessionAuth:
    @pytest.mark.parametrize("path", [
        "/api/v1/jobs",
        "/api/v1/customers",
        "/api/v1/stats",
        "/api/v1/blacklist",
        "/api/v1/activity",
    ])
    def test_get_unauthenticated_returns_json_401(self, client, path):
        r = client.get(path)
        assert r.status_code == 401
        body = r.get_json()
        assert body["success"] is False
        assert body["error"] == "Unauthorized"
        assert r.content_type.startswith("application/json")

    def test_post_jobs_unauthenticated_returns_json_401(self, client):
        r = client.post("/api/v1/jobs", json={})
        assert r.status_code == 401
        assert r.get_json()["success"] is False

    def test_post_blacklist_unauthenticated_returns_json_401(self, client):
        r = client.post("/api/v1/blacklist", json={"phone": "+12145559999"})
        assert r.status_code == 401

    def test_health_is_public_no_auth_needed(self, client):
        r = client.get("/api/v1/health")
        assert r.status_code == 200
        assert r.get_json()["success"] is True

    def test_authenticated_accesses_stats(self, authed_client):
        r = authed_client.get("/api/v1/stats")
        assert r.status_code == 200
        assert r.get_json()["success"] is True

    def test_authenticated_accesses_jobs(self, authed_client):
        r = authed_client.get("/api/v1/jobs")
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# C. require_zapier_secret — hmac.compare_digest en cada intento
# ---------------------------------------------------------------------------

class TestZapierSecret:
    def test_missing_header_returns_401(self, client):
        r = client.post("/api/v1/webhook/facebook-lead", json={})
        assert r.status_code == 401
        assert r.get_json()["error"] == "Unauthorized"

    def test_wrong_secret_returns_401(self, client):
        r = client.post(
            "/api/v1/webhook/facebook-lead",
            json={},
            headers={"X-Zapier-Secret": "wrong-secret"},
        )
        assert r.status_code == 401

    def test_correct_secret_passes_decorator(self, client):
        """Decorador pasa con secret correcto; payload vacío devuelve 422, no 401."""
        r = client.post(
            "/api/v1/webhook/facebook-lead",
            json={},
            headers={"X-Zapier-Secret": "zapier-test-secret"},
        )
        assert r.status_code != 401


# ---------------------------------------------------------------------------
# D. require_twilio_signature — rechaza requests sin firma válida
# ---------------------------------------------------------------------------

class TestTwilioSignature:
    @pytest.mark.parametrize("path", [
        "/api/v1/webhook/sms",
        "/api/v1/webhook/whatsapp",
        "/api/v1/webhook/status",
    ])
    def test_missing_signature_returns_401(self, client, path):
        r = client.post(path, data={"From": "+12145559999", "Body": "test"})
        assert r.status_code == 401

    @pytest.mark.parametrize("path", [
        "/api/v1/webhook/sms",
        "/api/v1/webhook/whatsapp",
    ])
    def test_invalid_signature_returns_401(self, client, path):
        r = client.post(
            path,
            data={"From": "+12145559999", "Body": "test"},
            headers={"X-Twilio-Signature": "invalidsignature"},
        )
        assert r.status_code == 401


# ---------------------------------------------------------------------------
# E. Dashboard — login, logout, rutas protegidas
# ---------------------------------------------------------------------------

class TestDashboardAuth:
    def test_dashboard_redirects_unauthenticated(self, client):
        r = client.get("/dashboard")
        assert r.status_code == 302
        assert "/login" in r.headers["Location"]

    def test_root_redirects_to_login_unauthenticated(self, client):
        r = client.get("/")
        assert r.status_code == 302
        assert "/login" in r.headers["Location"]

    def test_wrong_password_renders_login_page(self, client):
        r = client.post("/login", data={"password": "wrong"})
        assert r.status_code == 200
        assert b"Contrase" in r.data

    def test_correct_password_redirects_to_dashboard(self, client):
        r = client.post(
            "/login",
            data={"password": "test-pass-2026"},
            follow_redirects=False,
        )
        assert r.status_code == 302
        assert "/dashboard" in r.headers["Location"]

    def test_login_sets_authenticated_session(self, client):
        with client.session_transaction() as sess:
            assert not sess.get("authenticated")
        client.post("/login", data={"password": "test-pass-2026"})
        with client.session_transaction() as sess:
            assert sess.get("authenticated") is True

    def test_logout_clears_session(self, authed_client):
        authed_client.post("/logout")
        with authed_client.session_transaction() as sess:
            assert not sess.get("authenticated")

    def test_after_logout_dashboard_redirects_to_login(self, authed_client):
        authed_client.post("/logout")
        r = authed_client.get("/dashboard")
        assert r.status_code == 302
        assert "/login" in r.headers["Location"]

    def test_authenticated_accesses_dashboard(self, authed_client):
        r = authed_client.get("/dashboard")
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# F. Cookie security
# ---------------------------------------------------------------------------

class TestCookieSecurity:
    def _login_cookie(self, client) -> str:
        r = client.post(
            "/login",
            data={"password": "test-pass-2026"},
            follow_redirects=False,
        )
        return r.headers.get("Set-Cookie", "")

    def test_session_cookie_httponly(self, client):
        assert "HttpOnly" in self._login_cookie(client)

    def test_session_cookie_samesite_lax(self, client):
        assert "SameSite=Lax" in self._login_cookie(client)

    def test_session_cookie_not_secure_in_testing(self, client):
        """SESSION_COOKIE_SECURE=False en testing — HTTP local funciona sin flag Secure."""
        assert "Secure" not in self._login_cookie(client)


# ---------------------------------------------------------------------------
# G. CSV import — límites y validación de archivo
# ---------------------------------------------------------------------------

class TestCsvImportLimits:
    def test_csv_over_1000_rows_rejected(self, authed_client):
        lines = ["phone,name"] + [
            f"+1214555{i:04d},User{i}" for i in range(1001)
        ]
        csv_bytes = "\n".join(lines).encode()
        r = authed_client.post(
            "/api/v1/leads/import",
            data={"csv_file": (io.BytesIO(csv_bytes), "contacts.csv")},
            content_type="multipart/form-data",
        )
        assert r.status_code == 400
        assert "1,000" in r.get_json()["error"]

    def test_missing_csv_file_rejected(self, authed_client):
        r = authed_client.post("/api/v1/leads/import", data={})
        assert r.status_code == 400

    def test_non_csv_extension_rejected(self, authed_client):
        r = authed_client.post(
            "/api/v1/leads/import",
            data={"csv_file": (io.BytesIO(b"data"), "contacts.xls")},
            content_type="multipart/form-data",
        )
        assert r.status_code == 400
        assert ".csv" in r.get_json()["error"]
