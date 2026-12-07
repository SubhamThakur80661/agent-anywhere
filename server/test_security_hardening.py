"""Regression tests for the 2026-12-07 security hardening pass.

Static (AST) checks run anywhere; logic checks stub heavy imports so they
run without a database or the full dependency set.
Run: python -m pytest test_security_hardening.py -q
"""
import ast
import os
import sys
import types

SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SERVER_DIR)


def _src(filename):
    return open(os.path.join(SERVER_DIR, filename)).read()


def _func_args(filename, func_name):
    tree = ast.parse(_src(filename))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func_name:
            return ast.unparse(node.args)
    raise AssertionError(f"{func_name} not found in {filename}")


# --- Static checks -----------------------------------------------------------

def test_generate_caption_requires_login():
    assert "get_current_user_dependency" in _func_args("main.py", "generate_caption_endpoint")


def test_upload_custom_image_rejects_guests():
    assert "get_non_guest_user_dependency" in _func_args("main.py", "upload_custom_image")


def test_public_file_serving_contains_traversal_guard():
    src = _src("main.py")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "serve_public_file":
            body = ast.unparse(node)
            assert "commonpath" in body and "realpath" in body
            return
    raise AssertionError("serve_public_file not found")


def test_cors_is_allowlist_not_wildcard():
    src = _src("main.py")
    assert 'allow_origins=["*"]' not in src
    assert "CORS_ORIGINS" in src


def test_no_hardcoded_jwt_fallback():
    src = _src("auth_service.py")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "getenv":
            if node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == "JWT_SECRET":
                assert len(node.args) == 1 or (isinstance(node.args[1], ast.Constant) and node.args[1].value == ""), \
                    "JWT_SECRET must not have a hardcoded fallback"


def test_no_hardcoded_database_url_fallback():
    src = _src("database.py")
    assert "postgresql://user:password@" not in src


def test_select_endpoints_require_non_guest_owner():
    for fn in ["select_facebook_page", "select_reddit_account", "select_instagram_account"]:
        assert "get_non_guest_user_dependency" in _func_args("social_media_routes.py", fn), fn
    src = _src("social_media_routes.py")
    assert "str(current_user.id) != str(user_id)" in src


def test_topic_details_requires_login():
    assert "get_current_user_dependency" in _func_args("social_media_routes.py", "get_topic_details")


def test_callbacks_verify_signed_state():
    src = _src("social_media_routes.py")
    for platform in ["facebook", "reddit", "twitter", "linkedin"]:
        assert f'_verify_oauth_state(state, "{platform}")' in src, platform
    # No live (non-comment) demo-user fallback may remain
    for line in src.splitlines():
        if "demo_user_123" in line and not line.strip().startswith("#"):
            raise AssertionError(f"demo_user_123 fallback still live: {line.strip()}")


def test_twitter_verifier_not_in_state():
    src = _src("social_media_routes.py")
    assert '"code_verifier": code_verifier' not in src
    assert "_pop_code_verifier" in src


def test_google_endpoints_require_non_guest():
    src = _src("google_complete.py")
    assert "_reject_guest" not in src
    # disconnect, save-campaign, create-event, create-batch, status, upcoming, connect-url, connect
    assert src.count("_require_non_guest_user(authorization)") >= 7
    assert "_verify_google_state(state)" in src


def test_idea_upload_hardened():
    assert "get_non_guest_user_dependency" in _func_args("idea_generator_routes.py", "upload_idea_files")
    src = _src("idea_generator_routes.py")
    assert "_ALLOWED_EXTENSIONS" in src and "_ALLOWED_FILE_TYPES" in src


def test_login_throttling_present():
    src = _src("auth_routes.py")
    assert '_throttle_check("login"' in src
    assert "len(request.password) < 8" in src


def test_no_wildcard_cors_options_handlers():
    src = _src("auth_routes.py")
    assert "@router.options" not in src
    assert '"Access-Control-Allow-Origin": "*"' not in src


# --- Logic checks (stubbed imports) ------------------------------------------

def _stub_module(name, **attrs):
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod
    return mod


def _install_stubs():
    class _Svc:
        jwt_secret = "test-secret-key-that-is-at-least-32-chars-long"
        jwt_algorithm = "HS256"

        async def is_guest_user_id(self, user_id):
            return str(user_id) == "guest-1"

        async def get_current_user(self, token):
            return types.SimpleNamespace(id="user-42")

        def require_non_guest(self, user):
            return None

    _stub_module("auth_service", auth_service=_Svc())
    _stub_module("auth_routes",
                 get_current_user_dependency=lambda: None,
                 get_non_guest_user_dependency=lambda: None)
    _stub_module("facebook_manager", facebook_manager=object())
    _stub_module("twitter_adapter", TwitterAdapter=object)
    _stub_module("reddit_service", reddit_service=object())
    _stub_module("reddit_oauth_helper", get_reddit_auth_url=lambda s: s,
                 exchange_code_for_tokens=lambda c: {}, get_reddit_user_info=lambda t: {})
    _stub_module("linkedin_service", linkedin_service=object())
    _stub_module("linkedin_oauth_helper", get_linkedin_auth_url=lambda s: s,
                 exchange_code_for_tokens=lambda c: {}, get_linkedin_user_info=lambda t: {})
    _stub_module("env_manager", env_manager=object())
    _stub_module("trending_topics_service", TrendingTopicsService=object)
    # google_complete deps
    _stub_module("google_auth_oauthlib")
    _stub_module("google_auth_oauthlib.flow", Flow=object)
    _stub_module("google")
    _stub_module("google.oauth2")
    _stub_module("google.oauth2.credentials", Credentials=object)
    _stub_module("google.auth")
    _stub_module("google.auth.transport")
    _stub_module("google.auth.transport.requests", Request=object)
    _stub_module("googleapiclient")
    _stub_module("googleapiclient.discovery", build=lambda *a, **k: None)
    _stub_module("googleapiclient.http", MediaIoBaseUpload=object)
    _stub_module("PIL")
    _stub_module("PIL.Image", Image=object)
    sys.modules["PIL"].Image = sys.modules["PIL.Image"]


def test_oauth_state_roundtrip_and_tamper_rejection():
    _install_stubs()
    import importlib
    smr = importlib.import_module("social_media_routes")
    from fastapi import HTTPException

    state = smr._make_oauth_state("user-42", "reddit")
    user_id, nonce = smr._verify_oauth_state(state, "reddit")
    assert user_id == "user-42" and nonce

    # Wrong platform must fail
    try:
        smr._verify_oauth_state(state, "facebook")
        raise AssertionError("platform mismatch accepted")
    except HTTPException:
        pass

    # Tampered state must fail
    tampered = state[:-3] + "abc"
    try:
        smr._verify_oauth_state(tampered, "reddit")
        raise AssertionError("tampered state accepted")
    except HTTPException:
        pass

    # Legacy unsigned base64 state must fail
    import base64
    import json
    legacy = base64.urlsafe_b64encode(json.dumps({"user_id": "victim"}).encode()).decode()
    try:
        smr._verify_oauth_state(legacy, "reddit")
        raise AssertionError("legacy unsigned state accepted")
    except HTTPException:
        pass

    # Missing state must fail
    try:
        smr._verify_oauth_state(None, "reddit")
        raise AssertionError("missing state accepted")
    except HTTPException:
        pass


def test_twitter_pkce_verifier_single_use():
    _install_stubs()
    import importlib
    smr = importlib.import_module("social_media_routes")
    from fastapi import HTTPException

    state = smr._make_oauth_state("user-42", "twitter", code_verifier="verifier-123")
    assert "verifier-123" not in state  # never travels in the URL
    _uid, nonce = smr._verify_oauth_state(state, "twitter")
    assert smr._pop_code_verifier(nonce) == "verifier-123"
    try:
        smr._pop_code_verifier(nonce)
        raise AssertionError("verifier replay accepted")
    except HTTPException:
        pass


def test_google_state_and_ssrf_guard():
    _install_stubs()
    import importlib
    gc = importlib.import_module("google_complete")
    from fastapi import HTTPException

    state = gc._make_google_state("user-42")
    assert gc._verify_google_state(state) == "user-42"
    try:
        gc._verify_google_state(state[:-3] + "xyz")
        raise AssertionError("tampered google state accepted")
    except HTTPException:
        pass

    for bad in ["http://127.0.0.1/admin", "http://localhost:8000/x", "http://10.0.0.5/x",
                "http://169.254.169.254/latest/meta-data", "file:///etc/passwd", "ftp://example.com/x"]:
        try:
            gc._assert_public_http_url(bad)
            raise AssertionError(f"SSRF guard accepted {bad}")
        except HTTPException:
            pass
    gc._assert_public_http_url("http://8.8.8.8/image.png")  # public literal IP: allowed


def test_traversal_guard_algorithm(tmp_path=None):
    # Same containment algorithm as serve_public_file
    import tempfile
    root = tempfile.mkdtemp()
    public = os.path.join(root, "public")
    os.makedirs(public)
    secret = os.path.join(root, "secret.txt")
    open(secret, "w").write("x")
    open(os.path.join(public, "ok.png"), "w").write("x")

    def resolve(name):
        public_root = os.path.realpath(public)
        candidate = os.path.realpath(os.path.join(public_root, name.lstrip("/")))
        if os.path.commonpath([public_root, candidate]) != public_root:
            return None
        return candidate

    assert resolve("ok.png") is not None
    assert resolve("../secret.txt") is None
    # Absolute paths are neutralized by the leading-slash strip + join:
    # they land inside public/ (and then 404), never at the real /etc/passwd
    contained = resolve("/etc/passwd")
    assert contained is not None and contained.startswith(os.path.realpath(public))
    assert resolve("sub/../../secret.txt") is None
