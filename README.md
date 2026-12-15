# drive-test-analyzer-agent

Modular Python prototype for agentic analysis of electric-drive test-bench telemetry. Deterministic thermal and mechanical power calculations are exposed as LLM tools (Function Calling) to prevent calculation hallucinations, while Pydantic enforces structured engineering reports.

## Architecture & Agentic Workflow

```text
[Telemetry JSON] ──▶ [Gemini Agent (Function Calling)] ──▶ [Deterministic Tools (tools.py)]
                            │                                  ├─ check_thermal_limits()
                            ▼                                  └─ calculate_mechanical_power()
                 [Pydantic Schema Validation]
                            │
            ┌───────────────┴───────────────┐
            ▼                               ▼
[Structured Reports (.md / .json)]   [Interactive Engineering Q&A (CLI)]
```

## Tech Stack & Workflow

- **Language & Validation:** Python 3, Pydantic (Structured Outputs), `unittest`
- **AI / LLM Integration:** Google GenAI SDK (Tool Calling / Function Calling)
- **Development Environment:** Visual Studio Code with **GitHub Copilot** (Agent Mode & inline assistance)

## Project Structure

- `data/test_run_01.json`: Simulated e-motor telemetry and test-bench warning events
- `tools.py`: Deterministic thermal limit checks and mechanical power calculations
- `agent.py`: Gemini function calling, Pydantic-validated report generation, and interactive CLI Q&A
- `tests/`: Unit tests for deterministic engineering checks
- `output/report_01.md` & `output/report_01.json`: Generated engineering reports

## Installation & Usage

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Set `GEMINI_API_KEY` or `GOOGLE_API_KEY` in your environment or in a local `.env` file in the project root (excluded via `.gitignore`).

```powershell
.\.venv\Scripts\python.exe agent.py
```

By default, the agent analyzes `data/test_run_01.json`, generates `output/report_01.md` and `output/report_01.json`, and launches an interactive engineering Q&A session in the terminal (type `exit` to quit).

Run the deterministic unit tests without making an API call:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

## Disclaimer

The power plausibility limits are broad screening thresholds and do not replace motor-specific or test-bench limits. The generated report serves as an engineering aid, not as authorization for test-bench operation.