# One worker shares one in-memory snapshot and owns one polling thread.
import os
bind = "0.0.0.0:" + os.getenv("PORT", "8080")
workers = 1
threads = 4
timeout = 45
def post_worker_init(worker):
    from render_monitor import start
    start()
