"""Development server entry point."""

import uvicorn


def main() -> None:
    uvicorn.run("autograf.api.app:create_app", factory=True, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
