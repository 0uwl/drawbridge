import os

# One gevent worker, always. gevent serves many requests at once inside
# that worker (it switches greenlets whenever one waits on I/O, e.g.
# streaming an image to a device), and a single process means exactly one
# writer to the SQLite file and one owner of the syslog UDP port.
worker_class = 'gevent'
workers = 1

timeout = 120
bind = f"0.0.0.0:{os.environ.get('DRAWBRIDGE_PORT', '8080')}"
accesslog = None
errorlog = '-'
capture_output = False

# Newer Gunicorn versions open a control socket under $HOME by default; the
# container's filesystem is read-only, and Drawbridge doesn't use it.
control_socket_disable = True

# UDP port the built-in syslog receiver listens on inside the container
# (the host publishes 514 to it, see quadlet/drawbridge.container). Set to
# 0 to turn the receiver off.
SYSLOG_LISTEN_PORT = int(os.environ.get('SYSLOG_LISTEN_PORT', '10514'))


def post_worker_init(worker):
    from drawbridge import session_reaper
    session_reaper.start(worker.wsgi)

    if SYSLOG_LISTEN_PORT:
        from drawbridge import syslog_receiver
        syslog_receiver.start(worker.wsgi, port=SYSLOG_LISTEN_PORT)
