"""Compatibility entry point for the original uvicorn skoda_service:app command."""

from loxskoda.app import create_app

app = create_app()

if __name__ == "__main__":
    from loxskoda.__main__ import main

    main()
