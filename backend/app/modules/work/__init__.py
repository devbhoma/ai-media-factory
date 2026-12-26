"""Background work: one queue in Postgres, run by a separate worker (`make worker`) or, without it, by the web server.

context.py   what running code may call: checkpoint() and progress()
queue.py     submit, claim, recover, and every button of the Control room
handlers.py  how each kind of work is prepared, run, checked and put back
runner.py    runs tasks, one per lane
"""
