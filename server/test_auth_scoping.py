"""Regression tests for the 2026-12-06 auth fix.

These tests inspect the route table statically (AST) so they run without a
database or app import. They fail if a protected endpoint loses its auth
dependency or if the removed endpoints come back.
"""
import ast
import os

SERVER_DIR = os.path.dirname(os.path.abspath(__file__))


def _routes(filename):
    tree = ast.parse(open(os.path.join(SERVER_DIR, filename)).read())
    routes = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call) or not dec.args:
                continue
            func = dec.func
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "main_app":
                path = dec.args[0].value
                arg_src = ast.unparse(node.args)
                routes[(func.attr.upper(), path)] = (node.name, arg_src)
    return routes


ROUTES = _routes("main.py")

# Endpoints that must require a signed-in user.
LOGIN_REQUIRED = [
    ("GET", "/api/posts/{post_id}"),
    ("DELETE", "/api/posts/{post_id}"),
    ("GET", "/api/batch/{batch_id}/status"),
    ("GET", "/api/batch/{batch_id}/posts"),
    ("GET", "/api/stats"),
    ("GET", "/api/twitter/scheduled"),
    ("GET", "/api/calendar/events/{event_id}"),
    ("PUT", "/api/calendar/events/{event_id}"),
    ("DELETE", "/api/calendar/events/{event_id}"),
    ("GET", "/api/calendar/events/post/{post_id}"),
    ("POST", "/api/calendar/events/from-post/{post_id}"),
    ("GET", "/api/calendar/events/upcoming"),
    ("POST", "/api/calendar/sync-all-posts"),
    ("POST", "/api/calendar/auto-sync"),
    ("POST", "/api/batch/create"),
    ("POST", "/api/scheduler/start"),
    ("POST", "/api/scheduler/stop"),
]

# Endpoints removed by the fix; they must stay gone.
REMOVED = [
    ("DELETE", "/api/posts/clear-all"),
    ("GET", "/api/database/info"),
]


def test_login_required_endpoints_have_auth_dependency():
    for method, path in LOGIN_REQUIRED:
        assert (method, path) in ROUTES, f"route missing: {method} {path}"
        name, arg_src = ROUTES[(method, path)]
        assert "get_current_user_dependency" in arg_src or "get_non_guest_user_dependency" in arg_src, (
            f"{method} {path} ({name}) lost its auth dependency"
        )


def test_removed_endpoints_stay_removed():
    for method, path in REMOVED:
        assert (method, path) not in ROUTES, f"removed route is back: {method} {path}"


def test_destructive_endpoints_reject_guests():
    for method, path in [
        ("DELETE", "/api/posts/{post_id}"),
        ("PUT", "/api/calendar/events/{event_id}"),
        ("DELETE", "/api/calendar/events/{event_id}"),
        ("POST", "/api/scheduler/start"),
        ("POST", "/api/scheduler/stop"),
    ]:
        _, arg_src = ROUTES[(method, path)]
        assert "get_non_guest_user_dependency" in arg_src, f"{method} {path} must reject guests"


def test_database_service_scopes_by_user():
    src = open(os.path.join(SERVER_DIR, "database_service.py")).read()
    tree = ast.parse(src)
    funcs = {
        node.name: [a.arg for a in node.args.args]
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    for fn in ["get_post_by_id", "delete_post", "get_batch_operation_status",
               "get_posts_by_batch_id", "get_database_stats", "create_batch_operation"]:
        assert "user_id" in funcs[fn], f"{fn} must accept user_id for ownership scoping"
