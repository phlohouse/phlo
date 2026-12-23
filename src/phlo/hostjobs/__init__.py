"""Work that only the machine running the stack can do, asked for from a page.

The API runs beside the services, or in a container of its own, and must not be
able to run what it likes on the host. It writes down what someone asks for
(:mod:`phlo.hostjobs.store`), from a short list of commands phlo knows
(:mod:`phlo.hostjobs.kinds`), and a small process on the host
(:mod:`phlo.hostjobs.helper`) runs it and writes down how it went. The process
does not depend on any service, so a page can follow a job that restarts them all.
"""

#: Set to 1, a ``--json`` run says on stderr how it goes while it works, instead
#: of in the ``warnings`` of its result. A page follows a job by these lines.
JSON_LINES_ENV = "PHLO_JSON_LINES"
