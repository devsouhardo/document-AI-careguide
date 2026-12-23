from fastapi import FastAPI

app = FastAPI(title="Careguide API")


@app.get("/health")
def health() -> dict[str, str]:
    """Says the process is up. It leaves the database alone, so checks never keep it awake."""
    return {"status": "ok"}
