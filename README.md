# DAS - Personal Voice AI Agent
Wake word -> listen (English + Malayalam) -> think -> act -> speak.

Repository: https://github.com/alphindas/delulu

- Design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Why it is built this way: [docs/DECISIONS.md](docs/DECISIONS.md)

## Set up
```
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env                          (then add your keys)
.venv\Scripts\python -m backend.audio.local_models   (offline voice, about 620 MB, once)
.venv\Scripts\python -m backend.main
```

## Data sources
- Weather: [Open-Meteo](https://open-meteo.com)
- Exchange rates: [Rates By Exchange Rate API](https://www.exchangerate-api.com)
