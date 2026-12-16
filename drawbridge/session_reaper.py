"""Ends provisioning sessions whose device has gone silent. Every minute it
runs queries.expire_stale_sessions(), which ends any session that hasn't
heard from its device for longer than the session_timeout_minutes setting
and logs it as provision_timed_out. The registered device is kept, so it
provisions again on its next boot.

Runs as a greenlet inside the single Gunicorn worker, started from the
post_worker_init hook in gunicorn.conf.py, like the syslog receiver.
"""
import logging

import gevent

from drawbridge.queries import expire_stale_sessions

logger = logging.getLogger('gunicorn.error')

INTERVAL_SECONDS = 60


def run_once(session_factory) -> list[str]:
    session = session_factory()
    try:
        expired = expire_stale_sessions(session)
        session.commit()
    except Exception:
        session.rollback()
        logger.exception('session reaper: failed to expire stale sessions')
        return []
    finally:
        session.close()
    for serial in expired:
        logger.info('session reaper: %s timed out', serial)
    return expired


def _loop(session_factory, interval: float) -> None:
    while True:
        gevent.sleep(interval)
        run_once(session_factory)


def start(app, interval: float = INTERVAL_SECONDS) -> gevent.Greenlet:
    return gevent.spawn(_loop, app.extensions['db_session_factory'], interval)
