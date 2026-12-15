"""Deterministic engineering checks exposed to the Gemini function-calling API."""

import math
from typing import Any

STATOR_LIMIT_C = 145.0
COOLANT_LIMIT_C = 85.0
MAX_PLAUSIBLE_RPM = 30_000.0
MAX_PLAUSIBLE_TORQUE_NM = 1_000.0
MAX_PLAUSIBLE_POWER_KW = 500.0


def _require_finite(**values: float) -> None:
    """Reject non-finite numeric inputs before they enter engineering checks."""
    for name, value in values.items():
        if not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number.")


def check_thermal_limits(stator_temp: float, coolant_temp: float) -> dict[str, Any]:
    """Check stator and coolant temperatures against their operating limits.

    The safety margin is defined as limit minus measured temperature, in °C.
    A negative margin therefore indicates an exceeded limit.

    Args:
        stator_temp: Measured stator temperature in degrees Celsius.
        coolant_temp: Measured coolant temperature in degrees Celsius.

    Returns:
        A dictionary containing per-component limits, exceedance flags,
        safety margins, and an overall status.
    """
    _require_finite(stator_temp=stator_temp, coolant_temp=coolant_temp)
    stator_exceeded = stator_temp > STATOR_LIMIT_C
    coolant_exceeded = coolant_temp > COOLANT_LIMIT_C

    return {
        "stator_limit_c": STATOR_LIMIT_C,
        "stator_temp_c": stator_temp,
        "stator_exceeded": stator_exceeded,
        "stator_margin_c": round(STATOR_LIMIT_C - stator_temp, 2),
        "coolant_limit_c": COOLANT_LIMIT_C,
        "coolant_temp_c": coolant_temp,
        "coolant_exceeded": coolant_exceeded,
        "coolant_margin_c": round(COOLANT_LIMIT_C - coolant_temp, 2),
        "any_limit_exceeded": stator_exceeded or coolant_exceeded,
        "status": "exceeded" if stator_exceeded or coolant_exceeded else "within_limits",
    }


def calculate_mechanical_power(rpm: float, torque_nm: float) -> dict[str, Any]:
    """Calculate shaft power and screen the operating point for plausibility.

    Power is calculated as P = 2π × rpm × torque / (60 × 1000), in kW.
    Negative torque is allowed to represent regenerative operation.

    Args:
        rpm: Rotational speed in revolutions per minute.
        torque_nm: Shaft torque in newton metres.

    Returns:
        A dictionary containing calculated signed power and plausibility
        screening results. The plausibility limits are broad screening
        thresholds, not a substitute for the motor's rating or test limits.
    """
    _require_finite(rpm=rpm, torque_nm=torque_nm)
    power_kw = 2 * math.pi * rpm * torque_nm / (60 * 1000)
    issues = []
    if rpm < 0:
        issues.append("rpm must not be negative")
    if rpm > MAX_PLAUSIBLE_RPM:
        issues.append(f"rpm exceeds screening limit ({MAX_PLAUSIBLE_RPM:g})")
    if abs(torque_nm) > MAX_PLAUSIBLE_TORQUE_NM:
        issues.append(
            f"absolute torque exceeds screening limit "
            f"({MAX_PLAUSIBLE_TORQUE_NM:g} Nm)"
        )
    if abs(power_kw) > MAX_PLAUSIBLE_POWER_KW:
        issues.append(
            f"absolute power exceeds screening limit "
            f"({MAX_PLAUSIBLE_POWER_KW:g} kW)"
        )

    return {
        "rpm": rpm,
        "torque_nm": torque_nm,
        "mechanical_power_kw": round(power_kw, 2),
        "is_plausible": not issues,
        "plausibility_issues": issues,
    }
