"""Run a project on a machine away from here that sleeps between its loads.

Two sides share this package. On the person's computer :mod:`phlo.hosting.client` starts the
machine, sends it versions of the project and opens its Observatory. On the machine
:mod:`phlo.hosting.keeper` runs the project's services, and lets the machine sleep when
nothing is left to do. What makes and wakes the machine is a plugin
(:mod:`phlo.capabilities.hosts`).
"""
