"""Local parameter-review prototype. Standard library only; no network calls.

Consumes structured candidates, NOT images or confidential training data.
Factory-rule checking and engineering approval are separate stages.
"""
import argparse
import copy
import json
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path


FIELDS = {"board_thickness", "layer_count", "copper_thickness", "impedance"}
NUMBER = re.compile(r"[+]?[0-9]+(?:\.[0-9]+)?\Z")


def decimal_text(value):
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def unit_key(value):
    return unicodedata.normalize("NFKC", value).strip().casefold().replace(" ", "")


def normalize(field, raw_value, unit):
    """Exact unit conversion; ambiguous OCR text is deliberately rejected."""
    if field not in FIELDS:
        raise ValueError("unsupported_field")
    if not isinstance(raw_value, str) or not isinstance(unit, str):
        raise ValueError("value_and_unit_must_be_strings")
    text = unicodedata.normalize("NFKC", raw_value).strip()
    if not NUMBER.fullmatch(text):
        raise ValueError("ambiguous_or_non_numeric_value")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError("invalid_number") from exc
    if value <= 0 or len(text) > 24:
        raise ValueError("invalid_positive_number")
    key = unit_key(unit)
    if field == "layer_count":
        if key not in {"count", "layer", "layers", "层", "層"}:
            raise ValueError("unsupported_unit")
        if value != value.to_integral_value():
            raise ValueError("layer_count_must_be_integer")
        return {"value": decimal_text(value), "unit": "count"}
    if field in {"board_thickness", "copper_thickness"}:
        factors = {
            "mm": Decimal("1"), "毫米": Decimal("1"),
            "mil": Decimal("0.0254"), "mils": Decimal("0.0254"),
            "um": Decimal("0.001"), "μm": Decimal("0.001"),
            "微米": Decimal("0.001"),
        }
        if key in factors:
            mm = value * factors[key]
            if field == "copper_thickness":
                return {"value": decimal_text(mm * 1000), "unit": "um"}
            return {"value": decimal_text(mm), "unit": "mm"}
        if field == "copper_thickness" and key == "oz/ft2":
            return {"value": decimal_text(value), "unit": "oz/ft2"}
        raise ValueError("unsupported_or_ambiguous_unit")
    if key in {"ohm", "ohms", "ω", "欧姆", "欧"}:
        return {"value": decimal_text(value), "unit": "ohm"}
    raise ValueError("unsupported_unit")


def validate_input(data):
    if not isinstance(data, dict) or data.get("schema_version") != "0.1":
        raise ValueError("schema_version must be 0.1")
    if not isinstance(data.get("project_id"), str) or not data["project_id"].strip():
        raise ValueError("project_id is required")
    threshold = data.get("confidence_threshold")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 0 <= threshold <= 1:
        raise ValueError("confidence_threshold must be supplied between 0 and 1")
    for name in ("requirements", "candidates"):
        if not isinstance(data.get(name), list):
            raise ValueError(name + " must be a list")
    seen = set()
    for requirement in data["requirements"]:
        if not isinstance(requirement, dict):
            raise ValueError("each requirement must be an object")
        field, scope = requirement.get("field"), requirement.get("scope")
        if field not in FIELDS or not isinstance(scope, str) or not scope.strip():
            raise ValueError("requirements need supported field and explicit scope")
        if (field, scope) in seen:
            raise ValueError("duplicate requirement")
        seen.add((field, scope))
    ids = set()
    for candidate in data["candidates"]:
        if not isinstance(candidate, dict):
            raise ValueError("each candidate must be an object")
        cid = candidate.get("candidate_id")
        if not isinstance(cid, str) or not cid.strip() or cid in ids:
            raise ValueError("candidate_id must be nonempty and unique")
        ids.add(cid)
        if candidate.get("field") not in FIELDS:
            raise ValueError("unsupported field; extend the contract explicitly")
        if not isinstance(candidate.get("scope"), str) or not candidate["scope"].strip():
            raise ValueError("candidate scope is required; do not guess it")


def review(data):
    validate_input(data)
    groups = {}
    order = []
    required = {(r["field"], r["scope"]) for r in data["requirements"]}
    for r in data["requirements"]:
        key = (r["field"], r["scope"])
        groups[key] = []
        order.append(key)
    for source_candidate in data["candidates"]:
        key = (source_candidate["field"], source_candidate["scope"])
        if key not in groups:
            groups[key] = []
            order.append(key)
        candidate = copy.deepcopy(source_candidate)
        # Never trust normalized values or validation flags supplied by an input.
        candidate.pop("normalized", None)
        candidate["issues"] = []
        try:
            candidate["normalized"] = normalize(
                candidate["field"], candidate.get("raw_value"), candidate.get("unit")
            )
        except ValueError as exc:
            candidate["issues"].append(str(exc))
        confidence = candidate.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            candidate["issues"].append("missing_or_invalid_confidence")
        elif confidence < data["confidence_threshold"]:
            candidate["issues"].append("low_confidence")
        source = candidate.get("source")
        if not isinstance(source, dict) or not all(
            isinstance(source.get(k), str) and source[k].strip()
            for k in ("document_id", "locator")
        ):
            candidate["issues"].append("missing_source_location")
        groups[key].append(candidate)

    fields = []
    for field, scope in order:
        candidates = groups[(field, scope)]
        findings = []
        if not candidates and (field, scope) in required:
            findings.append("missing")
        if any(c["issues"] for c in candidates):
            findings.append("needs_manual_verification")
        normalized = [c["normalized"] for c in candidates if "normalized" in c]
        units = {v["unit"] for v in normalized}
        if len(units) > 1:
            findings.append("unit_alignment_required")
        else:
            values = {v["value"] for v in normalized}
            if len(values) > 1:
                findings.append("conflict")
        if not findings:
            findings.append("consistent")
        item = {
            "field": field, "scope": scope, "required": (field, scope) in required,
            "findings": findings, "candidates": candidates,
            "confirmed_value": None, "confirmation_status": "unconfirmed",
        }
        if findings == ["consistent"] and normalized:
            item["suggested_value"] = normalized[0]
        fields.append(item)
    needs_review = any(f["findings"] != ["consistent"] for f in fields)
    return {
        "schema_version": "0.1", "project_id": data["project_id"],
        "status": "needs_review" if needs_review or not fields else "ready_for_confirmation",
        "factory_rule_status": "not_evaluated",
        "confidence_threshold": data["confidence_threshold"],
        "fields": fields,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="structured candidates JSON")
    parser.add_argument("--output", type=Path, required=True, help="new report JSON; existing files are preserved")
    args = parser.parse_args()
    try:
        data = json.loads(args.input.read_text(encoding="utf-8-sig"))
        report = review(data)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as target:
            json.dump(report, target, ensure_ascii=False, indent=2)
            target.write("\n")
    except (OSError, ValueError, TypeError) as exc:
        parser.exit(2, f"Review failed: {exc}\n")
    print(f"Project: {report['project_id']} | Status: {report['status']}")
    for item in report["fields"]:
        print(f"  {item['field']} [{item['scope']}]: {', '.join(item['findings'])}")
    print(f"Saved: {args.output.resolve()}")
    print("Factory rules: not evaluated. Engineering confirmation: required.")


if __name__ == "__main__":
    main()
