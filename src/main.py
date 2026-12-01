import argparse
import json
import os

from application import Application
from route_service import calculate_route, render_route


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=os.getenv("TOURGUIDE_CONFIG", "config.yaml"))
    parser.add_argument("--waypoints", default=os.getenv("TOURGUIDE_PLAN", "data/waypoints.yaml"))
    parser.add_argument("--destinations", default=os.getenv("TOURGUIDE_DESTINATIONS", "data/destinations.yaml"))
    parser.add_argument("--database", default=os.getenv("TOURGUIDE_DATABASE"))
    return parser.parse_args()


def main():
    args = parse_args()
    application = Application.from_files(args.config, args.destinations, args.waypoints, args.database)
    config = application.config
    result = calculate_route(application.default_plan(), application.repository, config)
    print("Route result:")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Route data returned from backend:")
    rendered = render_route(result, config)
    print(rendered if isinstance(rendered, str) else json.dumps(rendered, ensure_ascii=False))


if __name__ == "__main__":
    main()
