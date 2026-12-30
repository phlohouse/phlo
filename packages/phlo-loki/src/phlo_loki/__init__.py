"""phlo Loki logging package.

This package provides a Loki logging service integration for the phlo data platform:
a Docker Compose service definition and the log search behind the Logs page.

Modules:
    plugin: Service plugin for Loki container orchestration.

Example:
    Service plugin is auto-discovered by phlo plugin system::

        from phlo.plugins import load_plugin
        plugin = load_plugin("phlo_loki")

"""
