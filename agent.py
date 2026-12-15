"""Analyze an e-drive test run with Gemini and write a validated report."""

import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from google import genai
from google.genai.errors import APIError, ServerError
from google.genai import types
from pydantic import BaseModel, Field, ValidationError

from tools import calculate_mechanical_power, check_thermal_limits

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_INPUT = BASE_DIR / "data" / "test_run_01.json"
DEFAULT_OUTPUT = BASE_DIR / "output" / "report_01.md"
MODEL_NAME = "gemini-3.5-flash-lite"
FALLBACK_MODEL_NAME = "gemini-2.5-flash-lite"
LOGGER = logging.getLogger(__name__)


class TelemetryPoint(BaseModel):
    """One timestamped measurement from the test bench."""

    timestamp: datetime
    rpm: float = Field(ge=0)
    torque_nm: float
    stator_temp_c: float
    coolant_temp_c: float
    battery_voltage_v: float = Field(gt=0)


class TestRun(BaseModel):
    """Validated input format for a motor test run."""

    run_id: str
    motor: dict[str, Any]
    telemetry: list[TelemetryPoint] = Field(min_length=1)
    warnings: list[dict[str, Any]] = Field(default_factory=list)


class Finding(BaseModel):
    """An engineering observation and its operational significance."""

    title: str
    evidence: str
    severity: Literal["critical", "high", "medium", "low"]


class AnalysisReport(BaseModel):
    """Structured Gemini response used to render the Markdown report."""

    risk_rating: Literal["critical", "high", "medium", "low"] = Field(
        description="Overall engineering risk rating."
    )
    executive_summary: str = Field(
        description="Concise executive summary written in professional technical English."
    )
    findings: list[Finding] = Field(
        description="Evidence-based engineering findings written in English."
    )
    recommendations: list[str] = Field(
        description="Actionable recommendations for test-bench engineers, in English."
    )
    limitations: list[str] = Field(
        description="Relevant data and analysis limitations, written in English."
    )


def _generate_content_with_fallback(
    client: genai.Client,
    **request: Any,
) -> Any:
    """Retry a Gemini request on the fallback model after a primary-model 503."""
    try:
        return client.models.generate_content(**request)
    except ServerError as error:
        if error.code != 503 or request.get("model") != MODEL_NAME:
            raise

        fallback_request = {**request, "model": FALLBACK_MODEL_NAME}
        LOGGER.warning(
            "Gemini model %s returned HTTP 503; retrying with %s.",
            MODEL_NAME,
            FALLBACK_MODEL_NAME,
        )
        return client.models.generate_content(**fallback_request)


def _tool_declarations() -> list[types.Tool]:
    """Describe the Python tools using Gemini's function-calling schema."""
    thermal = types.FunctionDeclaration(
        name="check_thermal_limits",
        description=(
            "Check measured stator and coolant temperatures against the "
            "145 °C and 85 °C limits and return safety margins."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "stator_temp": types.Schema(
                    type=types.Type.NUMBER,
                    description="Measured stator temperature in degrees Celsius.",
                ),
                "coolant_temp": types.Schema(
                    type=types.Type.NUMBER,
                    description="Measured coolant temperature in degrees Celsius.",
                ),
            },
            required=["stator_temp", "coolant_temp"],
        ),
    )
    mechanical = types.FunctionDeclaration(
        name="calculate_mechanical_power",
        description=(
            "Calculate mechanical shaft power from rpm and Nm torque, and "
            "screen the operating point for plausibility."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "rpm": types.Schema(
                    type=types.Type.NUMBER,
                    description="Rotational speed in revolutions per minute.",
                ),
                "torque_nm": types.Schema(
                    type=types.Type.NUMBER,
                    description="Shaft torque in newton metres.",
                ),
            },
            required=["rpm", "torque_nm"],
        ),
    )
    return [types.Tool(function_declarations=[thermal, mechanical])]


def _call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Dispatch only declared function calls to local deterministic tools."""
    functions = {
        "check_thermal_limits": check_thermal_limits,
        "calculate_mechanical_power": calculate_mechanical_power,
    }
    if name not in functions:
        raise ValueError(f"Gemini requested unsupported tool: {name}")
    try:
        return functions[name](**arguments)
    except TypeError as error:
        raise ValueError(f"Invalid arguments for tool {name}: {error}") from error


def _run_required_tool_calls(
    client: genai.Client,
    run: TestRun,
    targets: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Have Gemini call both tools and return their checked results."""
    prompt = {
        "instruction": (
            "Call both available tools exactly for the supplied analysis targets. "
            "Use the tool results in your reasoning; do not estimate their values."
        ),
        "run_id": run.run_id,
        "targets": targets,
        "warnings": run.warnings,
    }
    contents: list[types.Content] = [
        types.Content(
            role="user",
            parts=[types.Part.from_text(text=json.dumps(prompt, ensure_ascii=False))],
        )
    ]
    results: dict[str, dict[str, Any]] = {}
    tool_names = {"check_thermal_limits", "calculate_mechanical_power"}

    for _ in range(len(tool_names) + 1):
        missing = sorted(tool_names - results.keys())
        if not missing:
            break
        response = _generate_content_with_fallback(
            client,
            model=MODEL_NAME,
            contents=contents,
            config=types.GenerateContentConfig(
                tools=_tool_declarations(),
                tool_config=types.ToolConfig(
                    function_calling_config=types.FunctionCallingConfig(
                        mode="ANY",
                        allowed_function_names=missing,
                    )
                ),
            ),
        )
        if not response.candidates or not response.candidates[0].content:
            raise RuntimeError("Gemini returned no candidate while calling analysis tools.")
        model_content = response.candidates[0].content
        contents.append(model_content)
        function_calls = [
            part.function_call
            for part in model_content.parts or []
            if part.function_call is not None
        ]
        if not function_calls:
            raise RuntimeError("Gemini did not return a required analysis tool call.")

        response_parts = []
        for function_call in function_calls:
            name = function_call.name
            if name not in missing:
                continue
            arguments = dict(function_call.args or {})
            result = _call_tool(name, arguments)
            results[name] = result
            response_parts.append(
                types.Part.from_function_response(
                    name=name,
                    response={"result": result},
                )
            )
        if not response_parts:
            raise RuntimeError("Gemini returned no usable required tool call.")
        contents.append(types.Content(role="user", parts=response_parts))

    if tool_names - results.keys():
        raise RuntimeError("Gemini did not call all required analysis tools.")
    return results


def _render_markdown(
    run: TestRun,
    report: AnalysisReport,
    tool_results: dict[str, dict[str, Any]],
) -> str:
    """Render validated analysis and deterministic tool outputs as Markdown."""
    thermal = tool_results["check_thermal_limits"]
    power = tool_results["calculate_mechanical_power"]
    lines = [
        f"# Test Bench Analysis: {run.run_id}",
        "",
        f"**Risk rating: {report.risk_rating.upper()}**",
        "",
        report.executive_summary,
        "",
        "## Measurements and checks",
        "",
        f"- Stator: {thermal['stator_temp_c']:.1f} °C "
        f"(limit {thermal['stator_limit_c']:.0f} °C, "
        f"margin {thermal['stator_margin_c']:+.1f} °C)",
        f"- Coolant: {thermal['coolant_temp_c']:.1f} °C "
        f"(limit {thermal['coolant_limit_c']:.0f} °C, "
        f"margin {thermal['coolant_margin_c']:+.1f} °C)",
        (
            f"- Mechanical power at the selected operating point: "
            f"{power['mechanical_power_kw']:.2f} kW "
            f"(plausibility: {'plausible' if power['is_plausible'] else 'flagged'})"
        ),
        "",
        "## Findings",
        "",
    ]
    for finding in report.findings:
        lines.extend(
            [
                f"### {finding.title} ({finding.severity})",
                "",
                finding.evidence,
                "",
            ]
        )
    lines.extend(["## Recommendations", ""])
    lines.extend(f"- {item}" for item in report.recommendations)
    lines.extend(["", "## Limitations", ""])
    lines.extend(f"- {item}" for item in report.limitations)
    lines.extend(
        [
            "",
            "---",
            f"*Generated with {MODEL_NAME}; engineering tool checks are deterministic.*",
            "",
        ]
    )
    return "\n".join(lines)


def analyze(
    input_path: Path = DEFAULT_INPUT,
    output_path: Path = DEFAULT_OUTPUT,
) -> Path:
    """Analyze the selected test run and save a validated Markdown report.

    Raises:
        FileNotFoundError: If the input JSON file does not exist.
        ValueError: If the input data or API configuration is invalid.
        RuntimeError: If Gemini fails to complete tool calling or reporting.
    """
    load_dotenv(BASE_DIR / ".env")
    if not os.getenv("GEMINI_API_KEY") and not os.getenv("GOOGLE_API_KEY"):
        raise ValueError(
            "Gemini API key is missing. Set GEMINI_API_KEY or GOOGLE_API_KEY "
            "in the environment or project .env file."
        )
    try:
        raw_data = json.loads(input_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FileNotFoundError(f"Test-run file not found: {input_path}") from None
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON in {input_path}: {error}") from error

    try:
        run = TestRun.model_validate(raw_data)
    except ValidationError as error:
        raise ValueError(f"Invalid test-run structure in {input_path}: {error}") from error
    peak_stator = max(run.telemetry, key=lambda point: point.stator_temp_c)
    peak_coolant = max(run.telemetry, key=lambda point: point.coolant_temp_c)
    peak_power_point = max(
        run.telemetry,
        key=lambda point: abs(point.rpm * point.torque_nm),
    )
    targets = {
        "thermal": {
            "stator_temp": peak_stator.stator_temp_c,
            "coolant_temp": peak_coolant.coolant_temp_c,
            "stator_timestamp": peak_stator.timestamp.isoformat(),
            "coolant_timestamp": peak_coolant.timestamp.isoformat(),
        },
        "mechanical_power": {
            "rpm": peak_power_point.rpm,
            "torque_nm": peak_power_point.torque_nm,
            "timestamp": peak_power_point.timestamp.isoformat(),
        },
    }

    client = genai.Client()
    tool_results = _run_required_tool_calls(client, run, targets)
    analysis_payload = {
        "run": raw_data,
        "analysis_targets": targets,
        "verified_tool_results": tool_results,
        "task": (
            "Write the complete report in professional technical English. Base "
            "risk_rating, findings, and actionable recommendations on the "
            "telemetry, warnings, and verified tool results. Do not invent "
            "measurements, test limits, or causes that are not in the data."
        ),
    }
    response = _generate_content_with_fallback(
        client,
        model=MODEL_NAME,
        contents=json.dumps(analysis_payload, ensure_ascii=False),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=AnalysisReport,
            system_instruction=(
                "You are an engineering assistant analyzing electric-drive "
                "test-bench data. Return the requested schema with all "
                "human-readable content in professional technical English. "
                "Use only the supplied evidence; distinguish measured facts "
                "from hypotheses and never present the report as a safety "
                "certification or authorization to continue testing."
            ),
        ),
    )
    if response.parsed is None:
        raise RuntimeError("Gemini did not return a report matching the required schema.")
    report = AnalysisReport.model_validate(response.parsed)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    json_output_path = output_path.with_suffix(".json")
    json_output_path.write_text(
        json.dumps(
            {
                "run_id": run.run_id,
                "analysis": report.model_dump(mode="json"),
                "tool_results": tool_results,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    output_path.write_text(
        _render_markdown(run, report, tool_results),
        encoding="utf-8",
    )
    return output_path


def run_interactive_qa(input_path: Path, report_path: Path) -> None:
    """Answer English engineering questions using the analyzed run and reports.

    Type ``exit`` to leave the question-and-answer loop.
    """
    try:
        run_data = json.loads(input_path.read_text(encoding="utf-8"))
        report_data = json.loads(report_path.with_suffix(".json").read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise FileNotFoundError(f"Q&A context file not found: {error.filename}") from error
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON in Q&A context: {error}") from error

    load_dotenv(BASE_DIR / ".env")
    client = genai.Client()
    context = {"test_run": run_data, "analysis_report": report_data}
    print("\nInteractive engineering Q&A is ready. Ask a question in English.")
    print("Enter 'exit' to end the session.")
    while True:
        try:
            question = input("\nEngineer> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nQ&A session ended.")
            return
        if question.casefold() == "exit":
            print("Q&A session ended.")
            return
        if not question:
            continue

        try:
            response = _generate_content_with_fallback(
                client,
                model=MODEL_NAME,
                contents=json.dumps(
                    {"context": context, "question": question},
                    ensure_ascii=False,
                ),
                config=types.GenerateContentConfig(
                    system_instruction=(
                        "You are an engineering assistant answering follow-up "
                        "questions about one electric-drive test run. Answer "
                        "only in professional technical English. Ground every "
                        "claim in the supplied test-run data, tool results, or "
                        "report. Identify missing information explicitly; do "
                        "not invent measurements, causes, or safety limits. "
                        "Do not treat this analysis as test authorization."
                    )
                ),
            )
        except APIError as error:
            print(f"Gemini API request failed: {error}", file=sys.stderr)
            continue
        if not response.text:
            print("Gemini returned an empty answer. Please rephrase the question.")
            continue
        print(f"\n{response.text.strip()}")


if __name__ == "__main__":
    try:
        report_path = analyze()
        print(f"Reports written to {report_path} and {report_path.with_suffix('.json')}")
        run_interactive_qa(DEFAULT_INPUT, report_path)
    except (FileNotFoundError, ValueError, RuntimeError) as error:
        raise SystemExit(f"Analysis failed: {error}") from error
