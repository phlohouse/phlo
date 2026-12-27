"""Everything a person can do in Observatory and with the ``phlo`` command, as one list.

An agent, whether it comes in through MCP, the API or the chat, looks things up here,
does what only reads, and asks for the rest. :mod:`~phlo_api.actions.catalogue` makes the
list from the API's own routes and from what the lakehouse's computer does for a page, so
a new one is on it by itself. :mod:`~phlo_api.actions.levels` says what may run without
anyone looking, and :mod:`~phlo_api.actions.requests` keeps and runs what was asked.
"""
