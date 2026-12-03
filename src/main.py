"""Legacy CLI entry point; use the web application instead."""
def main():
    raise SystemExit("The route calculation CLI has been retired. Start the web application with uvicorn api:app or Docker Compose.")


if __name__ == "__main__":
    main()
