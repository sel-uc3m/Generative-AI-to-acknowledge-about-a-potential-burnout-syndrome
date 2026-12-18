import json
from pathlib import Path
from typing import Any


def load_json_file(file_path: Path) -> Any:
    with file_path.open("r", encoding="utf-8") as file:
        return json.load(file)


def extract_json_object(text: str) -> dict:
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        start = stripped.find("{")
        if start == -1:
            raise ValueError(f"Failed to parse JSON object from text: {stripped}")

        depth = 0
        in_string = False
        escape = False
        end = None

        for index, char in enumerate(stripped[start:], start=start):
            if in_string:
                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == '"':
                    in_string = False
                continue

            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    end = index + 1
                    break

        if end is None:
            raise ValueError(f"Failed to parse JSON object from text: {stripped}")

        candidate = stripped[start:end]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            raise ValueError(f"Failed to parse JSON object from text: {stripped}")


def write_json_file(file_path: Path, payload: Any) -> None:
    file_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = file_path.with_suffix(file_path.suffix + ".tmp")
    with temp_path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)
    temp_path.replace(file_path)


def load_jsonl_file(file_path: Path) -> list[dict]:
    records = []
    with file_path.open("r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                records.append(json.loads(stripped))
            except json.JSONDecodeError as error:
                raise ValueError(
                    f"Invalid JSON at line {line_number} in {file_path}: {error}"
                ) from error
    return records


def sanitize_for_filename(value: str) -> str:
    sanitized_chars = []
    for char in value.strip():
        if char.isalnum() or char in {"-", "_"}:
            sanitized_chars.append(char)
        else:
            sanitized_chars.append("_")
    sanitized = "".join(sanitized_chars).strip("_")
    if not sanitized:
        return "value"
    return sanitized


def compact_model_token(model: str) -> str:
    normalized = model.strip().lower()
    if "gemini-3-flash" in normalized:
        return "gemini3flash"
    if normalized.startswith("gemma3:4b"):
        return "gemma3_4b"
    if normalized.startswith("gemma3"):
        return "gemma3"
    return sanitize_for_filename(model)


def format_temperature_for_filename(temperature: Any) -> str:
    if isinstance(temperature, str):
        cleaned = temperature.strip().lower()
        if cleaned in {"native", "default", "auto"}:
            return "native"
        try:
            temperature = float(cleaned)
        except ValueError:
            return sanitize_for_filename(cleaned)
    value = f"{float(temperature):.6f}".rstrip("0").rstrip(".")
    if not value:
        value = "0"
    return value.replace("-", "neg_").replace(".", "_")


def build_versioned_output_path(
    output_dir: Path,
    output_name: str,
    default_base_name: str,
    version_tag: str,
    model: str,
    temperature: Any = None,
    default_extension: str = ".json",
) -> Path:
    output_candidate = Path(output_name)
    base_name = output_candidate.stem if output_candidate.suffix else output_candidate.name
    if not base_name:
        base_name = default_base_name

    extension = output_candidate.suffix or default_extension
    model_token = compact_model_token(model)
    if temperature is not None:
        temperature_token = format_temperature_for_filename(temperature)
        filename = f"{base_name}__{version_tag}_{model_token}__t_{temperature_token}{extension}"
    else:
        filename = f"{base_name}__{version_tag}_{model_token}{extension}"
    return output_dir / filename