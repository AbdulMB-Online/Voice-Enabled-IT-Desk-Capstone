"""Command line entry point. VOI-8 adds the command that works the call queue."""

import argparse
import logging
import sys
from collections.abc import Sequence

from deskagent.bootstrap import bootstrap
from deskagent.settings import ConfigError, Settings, load_settings

EXIT_BAD_CONFIG = 2


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="deskagent", description="Voice IT service desk")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check-config", help="load the configuration and stop")
    check.add_argument("--mode", help="offline, live or deployed (or set DESK_MODE)")
    check.add_argument("--service-url", help="the desk service (or set DESK_SERVICE__URL)")
    arguments = parser.parse_args(argv)

    try:
        settings: Settings = load_settings(mode=arguments.mode, service_url=arguments.service_url)
    except ConfigError as error:
        print(f"config error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG

    bootstrap(settings, stream=sys.stderr)
    logging.getLogger("deskagent").info(
        "configuration is valid: mode=%s service=%s", settings.mode, settings.service.url
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
