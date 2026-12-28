# AMCAP Agent API

This folder contains the local HTTP runtime used by Web Studio's Agent Playground and the capability engine it needs. The Playground supplies the signed-in publisher username with each task; do not configure a user ID in `.env`.

## Run

```powershell
\.venv\Scripts\Activate.ps1
python -m pip install -r amcap_agent/requirements.txt
Copy-Item .env.example amcap_agent/.env
python -m amcap_agent.agent_api
```

Set `GROQ_API_KEY` in `.env`. `CAP_REGISTRY_URL` defaults to `http://127.0.0.1:8765`, and the Agent API listens on `127.0.0.1:8001` by default. `CAP_DATA_DIR` can point the API at the same local data directory used by the CLI.

The API provides task submission/history, permission decisions, and per-user secret endpoints. Secret management is exposed in Web Studio's User secrets tab. Capability code and each capability's declared pip dependencies run through the local capability runtime in per-user environments.
