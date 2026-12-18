"""Legacy CLI entry point; use the web application instead."""
def main():
    raise SystemExit("The route calculation CLI has been retired. Use Docker Compose, or provision local web assets with npm run provision-assets and start Uvicorn as described in WEB.md.")


if __name__ == "__main__":
    main()
