# TraderBot (Hobby Project, WIP)

This is a hobby algorithmic trading project and a work in progress.

- It currently targets Alpaca **paper trading**.
- It is experimental and **not financial advice**.
- Do not use this code with real money without substantial additional validation.

## What It Does

- Pulls latest market price points from Alpaca.
- Builds and maintains local time series in `data/research/<SYMBOL>.json`.
- Uses local series + Python-generated summaries to provide compact context to an LLM "pilot" agent.
- Applies risk checks and (optionally) places paper trades.

## Current Stack

- Python 3.10+
- Alpaca API (`alpaca-py`)
- Pandas/Numpy
- Optional local LLM via Ollama

## Quick Start

1. Create and activate a virtual environment.
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Create `.env` with Alpaca paper keys:

```env
ALPACA_PAPER_KEY=your_key
ALPACA_PAPER_SECRET=your_secret

# Optional: remote research API (kept out of config.json)
RESEARCH_REMOTE_ENDPOINT=http://your-private-host:8787
RESEARCH_REMOTE_TIMEOUT_SECONDS=5
```

4. Configure `config.json` (symbol, risk, research universe, model settings).

## Run Commands

Run research capture (single latest point per symbol, stored locally):

```bash
python3 -m trader.research_run
```

Run one trader cycle:

```bash
python3 -m trader.run_once
```

Optional Alpaca smoke test:

```bash
python3 alpaca_paper_smoketest.py
```

## Data Flow

1. `trader.research_run` records timestamped latest prices for configured symbols.
2. Data is written to `data/research/<SYMBOL>.json`.
3. `trader.run_once` reads local series for the active trading symbol.
4. Python computes signal features and a bounded LLM context window.
5. LLM proposes a plan, then policy/risk checks gate execution.

## Notes on Context Sizing

LLM input can be either:

- `fixed` number of points (`research.context_points`), or
- `dynamic` based on timeframe + MA settings, clamped by:
  - `research.context_min_points`
  - `research.context_max_points`

## Repo Hygiene

- Runtime artifacts (for example `data/`, `logs/`, local state files) should remain out of Git.
- Keep secrets in `.env` only.

## Status

This project is under active iteration. Interfaces, config, and behavior may change frequently.
