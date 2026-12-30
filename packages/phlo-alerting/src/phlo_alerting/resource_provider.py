"""Resource provider plugin for phlo-alerting capabilities.

This module implements the ResourceProviderPlugin interface to expose
phlo-alerting as a neutral alert sink capability within the phlo plugin
system. It enables other plugins to discover and use alerting functionality
through standardized capability contracts.

Examples:
    The plugin is automatically discovered by phlo's plugin system:
        >>> from phlo.plugins import discover_plugins
        >>> plugins = discover_plugins()
        >>> # AlertingResourceProvider is registered automatically

Loaded through the phlo plugin entry-point mechanism at startup rather than
imported directly; registers its alert sink through phlo.capabilities.
"""

from __future__ import annotations

from phlo.capabilities import AlertDestinationSpec, AlertSinkSpec, AlertSourceSpec
from phlo.plugins import PluginMetadata, ResourceProviderPlugin

from phlo_alerting.alert_sink import AlertManagerSink
from phlo_alerting.settings import get_settings


class AlertingResourceProvider(ResourceProviderPlugin):
    """Expose phlo-alerting as a neutral alert sink capability.

    Registers phlo-alerting with the phlo capability system so other
    components can send alerts through the AlertSinkSpec contract.

    Examples:
        >>> provider = AlertingResourceProvider()
        >>> provider.metadata.name
        'alerting'
        >>> sinks = provider.get_alert_sinks()
        >>> len(sinks)
        1

    """

    @property
    def metadata(self) -> PluginMetadata:
        """Return the plugin identity used for capability discovery.

        Examples:
            >>> provider = AlertingResourceProvider()
            >>> meta = provider.metadata
            >>> meta.name
            'alerting'
            >>> meta.version
            '0.1.0'

        """
        return PluginMetadata(
            name="alerting",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Alert sink capability provider",
            tags=["alerting"],
        )

    def get_resources(self) -> list:
        """Return no raw resources; alerting is exposed via get_alert_sinks().

        Examples:
            >>> provider = AlertingResourceProvider()
            >>> provider.get_resources()
            []

        """
        return []

    def get_alert_destinations(self) -> list[AlertDestinationSpec]:
        """Destinations for the ``alerts:`` URLs in phlo.yaml, chosen by URL."""
        from phlo_alerting.url_destinations import (
            EmailDestination,
            ObservatoryDestination,
            PagerDutyDestination,
            SlackDestination,
            WebhookDestination,
        )

        return [
            # In the order that Observatory offers them.
            AlertDestinationSpec(name="observatory", provider=ObservatoryDestination()),
            AlertDestinationSpec(name="slack", provider=SlackDestination()),
            AlertDestinationSpec(name="email", provider=EmailDestination()),
            AlertDestinationSpec(name="pagerduty", provider=PagerDutyDestination()),
            AlertDestinationSpec(name="webhook", provider=WebhookDestination()),
        ]

    def get_alert_sources(self) -> list[AlertSourceSpec]:
        """Container health of this stack, read through the alerts Docker proxy."""
        from phlo_alerting.service_health import ContainerHealthSource

        return [AlertSourceSpec(name="service_health", provider=ContainerHealthSource())]

    def get_alert_sinks(self) -> list[AlertSinkSpec]:
        """Expose phlo-alerting as a single AlertSinkSpec other components can send alerts through.

        Examples:
            >>> provider = AlertingResourceProvider()
            >>> sinks = provider.get_alert_sinks()
            >>> len(sinks)
            1
            >>> sinks[0].name
            'alerting'

        """
        specs = [
            AlertSinkSpec(
                name="alerting",
                provider=AlertManagerSink(),
            )
        ]
        config = get_settings()
        if config.phlo_alert_email_smtp_host:
            specs.append(AlertSinkSpec(name="digest", provider=AlertManagerSink(["email"])))
            if config.phlo_alert_qa_email_recipients:
                specs.append(AlertSinkSpec(name="qa", provider=AlertManagerSink(["qa_email"])))
            for category, routes in (
                ("owner", config.phlo_alert_owner_recipients),
                ("consumer", config.phlo_alert_consumer_recipients),
            ):
                specs.extend(
                    AlertSinkSpec(
                        name=f"{category}:{name}", provider=AlertManagerSink([f"{category}:{name}"])
                    )
                    for name, recipients in routes.items()
                    if recipients
                )
        return specs
