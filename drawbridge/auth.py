from functools import wraps

from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager, current_user, login_required
from werkzeug.security import check_password_hash

from drawbridge.db import get_session
from drawbridge.queries import get_user_by_id
from drawbridge.models import User
from drawbridge.utils import error_response

login_manager = LoginManager()

# Per-IP, in-memory rate limiting on the password-entry routes (see
# api/auth.py). In-memory is enough: Drawbridge runs a single worker.
limiter = Limiter(key_func=get_remote_address, storage_uri='memory://')


def verify_password(user: User, password: str) -> bool:
    """Checks a submitted password against User.password_hash. Shared by
    /auth/login, /auth/reset-password and /auth/change-password; each route
    adds its own extra check on top."""
    return bool(user.password_hash) and check_password_hash(user.password_hash, password)


def verify_claim(user: User, token: str) -> bool:
    """True for an account that has never set a password and whose
    single-use claim token matches."""
    return user.password_hash is None and user.claim_token is not None and user.claim_token == token


def admin_required(f):
    """Restricts access to admin-role operators. Stacks on top of
    @login_required — an unauthenticated caller still gets the standard 401,
    not a 403, since role isn't known until identity is."""
    @wraps(f)
    @login_required
    def decorated(*args, **kwargs):
        if current_user.role != 'admin':
            return error_response('Admin role required', 'forbidden', code=403, silent=True)
        return f(*args, **kwargs)
    return decorated


def init_login_manager(app):
    """Registers Flask-Login against this app. Called once per worker from
    create_app(), same lifecycle as init_db(app) in drawbridge/db.py."""
    login_manager.init_app(app)


@login_manager.user_loader
def load_user(user_id: str):
    return get_user_by_id(get_session(), int(user_id))


@login_manager.unauthorized_handler
def unauthorized():
    """Drawbridge is a JSON API behind a Vue SPA, not server-rendered pages
    — override Flask-Login's default redirect-to-login-view behavior with
    the standard error envelope. The SPA's axios interceptor
    (frontend/src/api/client.ts) handles redirecting to /login on a 401."""
    return error_response('Authentication required', 'unauthorized', code=401, silent=True)
