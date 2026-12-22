# Run Exposure

Build and start the offline service:

```powershell
docker build -t exposure-stage-1 .\stage-1
docker run --rm -p 8000:8000 -e PORT=8000 exposure-stage-1
```

The service stores durable state in `stage-1/state.json` for local runs. In a container,
mount `/app/state.json` as a persistent file to preserve state across container replacement.

Run the black-box suite:

```powershell
python -m unittest discover -s stage-1/tests -v
```

The API uses only the Python 3.12 standard library.
