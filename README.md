# drive-test-analyzer-agent

Modular Python prototype for analyzing electric-drive test-bench data. Thermal
and mechanical power checks run deterministically as Gemini tools; Gemini
produces a Pydantic-validated report.

## Project structure

- `data/test_run_01.json`: simulated telemetry and test-bench warnings
- `tools.py`: thermal limit checks and mechanical power calculation
- `agent.py`: Gemini function calling, structured reporting, and interactive Q&A
- `output/report_01.md` and `output/report_01.json`: sample reports, replaced
  after a successful analysis

## Installation and usage

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Set `GEMINI_API_KEY` or `GOOGLE_API_KEY` in the environment or in a local
`.env` file in the project directory. The `.env` file is excluded from version
control.

```powershell
.\.venv\Scripts\python.exe agent.py
```

By default, the agent reads `data/test_run_01.json`, writes the Markdown report
to `output/report_01.md` and the structured JSON report to
`output/report_01.json`, then starts an interactive engineering Q&A session.
Enter `exit` to end the session. Questions are answered in English using the
loaded test run, verified tool results, and generated report as context.

The `analyze(input_path, output_path)` function in `agent.py` can also be called
with custom `Path` values. The JSON report uses the same base path with a
`.json` suffix.

Run the deterministic checks without making an API call:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

The power plausibility limits are intentionally broad screening thresholds;
they do not replace motor-specific or test-bench limits. The generated report
is an engineering aid, not authorization to continue test-bench operation.
