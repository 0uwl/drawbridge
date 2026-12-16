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
