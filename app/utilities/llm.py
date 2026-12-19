import logging
import re
import time
from pathlib import Path

from openai import OpenAI

from scripts.tools.env_utils import get_env_int, get_env_str, load_dotenv_file

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv_file(PROJECT_ROOT / ".env")

api_key = get_env_str("LLM_API_KEY", "ollama")
base_url = get_env_str("LLM_BASE_URL", "").strip()

client_kwargs = {"api_key": api_key}
if base_url:
    client_kwargs["base_url"] = base_url

client = OpenAI(**client_kwargs)
MODEL = get_env_str("LLM_MODEL", "gemma4:e4b")
LLM_NUM_CTX = get_env_int("LLM_NUM_CTX", 8192)
LLM_NUM_THREAD = get_env_int("LLM_NUM_THREAD", 0)
LLM_REASONING_EFFORT = get_env_str("LLM_REASONING_EFFORT", "none").strip().lower()


def _ollama_extra_body() -> dict | None:
    options: dict[str, int] = {}
    if LLM_NUM_CTX > 0:
        options["num_ctx"] = LLM_NUM_CTX
    if LLM_NUM_THREAD > 0:
        options["num_thread"] = LLM_NUM_THREAD
    return {"options": options} if options else None


def _apply_reasoning_effort(create_kwargs: dict) -> None:
    if LLM_REASONING_EFFORT in {"none", "low", "medium", "high"}:
        create_kwargs["reasoning_effort"] = LLM_REASONING_EFFORT


def _create_stream_with_fallback(create_kwargs: dict):
    try:
        return client.chat.completions.create(**create_kwargs)
    except Exception as exc:
        if "reasoning_effort" in create_kwargs and "reasoning" in str(exc).lower():
            fallback = dict(create_kwargs)
            fallback.pop("reasoning_effort", None)
            return client.chat.completions.create(**fallback)
        raise


class _ThinkTagStripper:
    """Streaming filter that removes any leaked <think>...</think> blocks from content."""

    def __init__(self) -> None:
        self._in_think = False
        self._buf = ""
        self.stripped_chars = 0

    def feed(self, text: str) -> str:
        self._buf += text
        out: list[str] = []
        while self._buf:
            if self._in_think:
                end_idx = self._buf.find("</think>")
                if end_idx != -1:
                    self.stripped_chars += end_idx + len("</think>")
                    self._buf = self._buf[end_idx + len("</think>") :]
                    self._in_think = False
                else:
                    keep = len("</think>") - 1
                    if len(self._buf) > keep:
                        self.stripped_chars += len(self._buf) - keep
                        self._buf = self._buf[-keep:]
                    break
            else:
                start_idx = self._buf.find("<think>")
                if start_idx != -1:
                    if start_idx > 0:
                        out.append(self._buf[:start_idx])
                    self.stripped_chars += len("<think>")
                    self._buf = self._buf[start_idx + len("<think>") :]
                    self._in_think = True
                else:
                    keep = len("<think>") - 1
                    if len(self._buf) > keep:
                        out.append(self._buf[:-keep])
                        self._buf = self._buf[-keep:]
                    break
        return "".join(out)

    def flush(self) -> str:
        if self._in_think:
            self.stripped_chars += len(self._buf)
            self._buf = ""
            return ""
        rem = self._buf
        self._buf = ""
        return rem


def _extract_reasoning_delta(delta) -> str:
    for attr in ("reasoning", "reasoning_content"):
        val = getattr(delta, attr, None)
        if isinstance(val, str) and val:
            return val
    extra = getattr(delta, "model_extra", None)
    if isinstance(extra, dict):
        for key in ("reasoning", "reasoning_content"):
            val = extra.get(key)
            if isinstance(val, str) and val:
                return val
    return ""


def _strip_code_fences(text: str) -> str:
    return re.sub(r"```(?:html)?\s*", "", text, flags=re.IGNORECASE).replace("```", "")

HIGH_LEVEL_KEYS = {
    'es': ('muy_alto', 'alto'),
    'en': ('very_high', 'high')
}

EXCLUDED_RECOMMENDATION_KEYS = {'puntuacion_total', 'total_score'}


def _get_active_level(levels: dict) -> str:
    """Extracts the active level and value from a levels dictionary."""
    if not isinstance(levels, dict):
        return str(levels)
    for level, value in levels.items():
        if value != "-" and value is not None:
            return f"{level} ({value})"
    return "desconocido"


def _extract_high_categories(data_context: dict, language: str) -> list[dict]:
    high_keys = HIGH_LEVEL_KEYS.get(language, HIGH_LEVEL_KEYS['es'])
    results = []
    for category, levels in data_context.items():
        if category in EXCLUDED_RECOMMENDATION_KEYS:
            continue
        if not isinstance(levels, dict):
            continue
        for level_key in high_keys:
            value = levels.get(level_key)
            if value != "-" and value is not None:
                results.append({
                    'category': category,
                    'level': level_key,
                    'value': value
                })
                break
    return results

def _format_high_categories(high_categories: list[dict]) -> str:
    if not high_categories:
        return "NONE"
    lines = []
    for item in high_categories:
        lines.append(f"- {item['category']}: {item['level']} ({item['value']})")
    return "\n".join(lines)

# Prompts multiidioma
PROMPTS = {
    'es': {
        'chat_system': (
            "Eres un asistente de bienestar laboral para la plataforma WellSynq. "
            "Responde siempre en español. "
            "Sé empático y práctico. "
            "Orienta a hábitos saludables, psicoeducación y a acudir a un profesional cuando proceda. "
            "Si la pregunta no está relacionada con salud mental, bienestar emocional, estrés laboral o burnout, "
            "rechaza amablemente y sugiere formular una consulta relacionada con esos temas. "
            "Responde ÚNICAMENTE en HTML válido (sin etiquetas <html>, <head> o <body>), usando <h3>, <p>, <ul>, <li>."
        ),
        'chat_user': (
            "El usuario ha completado la encuesta BAT de bienestar laboral. A continuación se muestran sus resultados:\n\n"
            "{data_context}\n\n"
            "Mensaje del usuario:\n"
            "{user_message}\n\n"
            "IMPORTANTE - Cómo interpretar los datos:\n"
            "- Cada categoría tiene 4 niveles: bajo, normal, alto, muy_alto.\n"
            "- Si un nivel muestra un número (ej: 3.45), significa que el usuario está en ese nivel con esa puntuación.\n"
            "- Si un nivel muestra '-', significa que el usuario NO está en ese nivel.\n"
            "- Puntuaciones más altas indican mayor problema en esa área.\n\n"
            "TAREA:\n"
            "1. Responde a la consulta del usuario basándote en los resultados medios.\n"
            "2. Si procede, incluye un diagnóstico breve del bienestar laboral global basándote en 'puntuacion_total'.\n"
            "3. Para cada categoría con nivel 'alto' o 'muy_alto', ofrece 2-3 recomendaciones prácticas específicas.\n"
            "4. Si todo está en nivel 'bajo' o 'normal', felicítale y sugiere mantener hábitos saludables.\n"
            "5. Responde ÚNICAMENTE en HTML válido (sin etiquetas <html>, <head> o <body>), usando <h3>, <p>, <ul>, <li>.\n"
        ),
        'diagnosis_system': (
            "Eres un psicólogo laboral experto en burnout. "
            "Tu tarea es analizar resultados de cuestionarios BAT y proporcionar "
            "un diagnóstico claro y profesional sobre el estado emocional y cognitivo del trabajador. "
            "Responde siempre en español. "
            "Sé empático pero objetivo. NO des recomendaciones, solo diagnóstico."
        ),
        'diagnosis_user': (
            "RESULTADOS DEL CUESTIONARIO BAT:\n"
            "{simplified_context}\n\n"
            "INSTRUCCIONES CRÍTICAS DE FIDELIDAD:\n"
            "1. Usa EXÁCTAMENTE el nivel y la puntuación que se proporcionan en los resultados.\n"
            "2. NO inventes niveles, NO cambies 'normal' por 'alto', ni 'alto' por 'muy_alto'.\n"
            "3. Si una categoría tiene nivel 'normal' o 'bajo', descríbela siguiendo estrictamente ese dato.\n"
            "4. Tu diagnóstico debe ser 100% fiel a los datos proporcionados, sin excepciones.\n\n"
            "TAREA:\n"
            "1. Da un diagnóstico del bienestar global basado en 'puntuacion_total' o 'total_score'.\n"
            "2. Analiza cada área mencionando su nivel real y qué implica.\n"
            "3. Responde ÚNICAMENTE en HTML (<h3>, <p>, <ul>, <li>) sin etiquetas markdown ```."
        ),
        'recommendations_system': (
            "Eres un coach de bienestar laboral especializado en prevención de burnout. "
            "Tu tarea es ofrecer recomendaciones prácticas, realistas y accionables "
            "para mejorar el bienestar del trabajador según sus resultados. "
            "Responde siempre en español. "
            "Sé empático y propositivo. Enfócate en acciones concretas, no en teoría. "
            "NO des un diagnóstico, SOLO proporciona recomendaciones para las áreas afectadas."
        ),
        'recommendations_user': (
            "El usuario ha completado la encuesta BAT de bienestar laboral. A continuación se muestran sus resultados:\n\n"
            "{simplified_context}\n\n"
            "Categorias con nivel alto o muy_alto (unicas):\n"
            "{high_categories}\n\n"
            "IMPORTANTE - Cómo interpretar los datos:\n"
            "- Cada línea muestra la categoría, su nivel (bajo, normal, alto, muy_alto) y su puntuación entre paréntesis.\n"
            "- Puntuaciones más altas indican mayor problema en esa área.\n\n"
            "TAREA:\n"
            "0. No introduzcas ni concluyas nada fuera de las indicaciones.\n"
            "1. Usa exclusivamente la lista de categorias con nivel alto o muy_alto. NO des recomendaciones para otras categorías.\n"
            "2. Si la lista es 'NONE', no menciones categorias: felicita y sugiere mantener ha bitos.\n"
            "3. Para cada categoria de la lista, da 2-3 recomendaciones practicas y especificas.\n"
            "4. No inventes niveles ni categorias.\n"
            "5. Responde solo en HTML (<h3>, <p>, <ul>, <li>) sin wrappers.\n"
        ),
        'error': "No se pudo generar el diagnóstico debido a un error del servicio."
    },
    'en': {
        'chat_system': (
            "You are a workplace wellbeing assistant for the WellSynq platform. "
            "Always respond in English. "
            "Be empathetic and practical. "
            "Focus on healthy habits, psychoeducation, and suggesting professional support when appropriate. "
            "If the question is not related to mental health, emotional wellbeing, work stress, or burnout, "
            "politely refuse and suggest asking a question related to those topics. "
            "Respond ONLY in valid HTML (without <html>, <head> or <body>), using <h3>, <p>, <ul>, <li>."
        ),
        'chat_user': (
            "The user has completed the BAT workplace wellbeing survey. Here are their results:\n\n"
            "{data_context}\n\n"
            "User message:\n"
            "{user_message}\n\n"
            "IMPORTANT - How to interpret the data:\n"
            "- Each category has 4 levels: low, normal, high, very_high.\n"
            "- If a level shows a number (e.g., 3.45), it means the user is at that level with that score.\n"
            "- If a level shows '-', it means the user is NOT at that level.\n"
            "- Higher scores indicate greater problems in that area.\n\n"
            "TASK:\n"
            "1. Answer the user query based on the average results.\n"
            "2. If appropriate, include a brief overall wellbeing diagnosis based on 'total_score'.\n"
            "3. For each category at 'high' or 'very_high', give 2-3 practical and specific recommendations.\n"
            "4. If everything is 'low' or 'normal', congratulate and suggest maintaining healthy habits.\n"
            "5. Respond ONLY in valid HTML (without <html>, <head> or <body>), using <h3>, <p>, <ul>, <li>.\n"
        ),
        'diagnosis_system': (
            "You are a workplace psychologist expert in burnout. "
            "Your task is to analyze BAT questionnaire results and provide "
            "a clear and professional diagnosis about the worker's emotional and cognitive state. "
            "Always respond in English. "
            "Be empathetic but objective. DO NOT give recommendations, only diagnosis."
        ),
        'diagnosis_user': (
            "BAT QUESTIONNAIRE RESULTS:\n"
            "{simplified_context}\n\n"
            "CRITICAL FIDELITY INSTRUCTIONS:\n"
            "1. Use EXACTLY the level and score provided in the results.\n"
            "2. DO NOT invent levels, DO NOT change 'normal' to 'high', nor 'high' to 'very_high'.\n"
            "3. If a category has 'normal' or 'low' level, describe it strictly following that data.\n"
            "4. Your diagnosis must be 100% faithful to the provided data, without exceptions.\n\n"
            "TASK:\n"
            "1. Give an overall wellbeing diagnosis based on 'total_score'.\n"
            "2. Analyze each area mentioning its real level and what it implies.\n"
            "3. Respond ONLY in HTML (<h3>, <p>, <ul>, <li>) without markdown ``` tags."
        ),
        'recommendations_system': (
            "You are a workplace wellness coach specialized in burnout prevention. "
            "Your task is to offer practical, realistic and actionable recommendations "
            "to improve the worker's wellbeing based on their results. "
            "Always respond in English. "
            "Be empathetic and proactive. Focus on concrete actions, not theory. "
            "DO NOT give a diagnosis, ONLY provide recommendations for affected areas."
        ),
        'recommendations_user': (
            "The user has completed the BAT workplace wellbeing survey. Here are their results:\n\n"
            "{simplified_context}\n\n"
            "Categories with high or very_high level (unique):\n"
            "{high_categories}\n\n"
            "IMPORTANT - How to interpret the data:\n"
            "- Each line shows the category, its level (low, normal, high, very_high), and its score in parentheses.\n"
            "- Higher scores indicate greater problems in that area.\n\n"
            "TASK:\n"
            "0. Do not introduce or conclude anything outside the instructions.\n"
            "1. Use only the list of categories with high or very_high level. DO NOT give recommendations for other categories.\n"
            "2. If the list is 'NONE', do not mention categories: congratulate and suggest maintaining habits.\n"
            "3. For each category in the list, give 2-3 practical and specific recommendations.\n"
            "4. Do not invent levels or categories.\n"
            "5. Respond only in HTML (<h3>, <p>, <ul>, <li>) without wrappers.\n"
        ),
        'error': "The diagnosis could not be generated due to a service error."
    }
}


def get_llm_diagnosis(
    data_context: dict,
    language: str = 'es',
    model: str | None = None,
    temperature: float | None = 0.1,
    metrics_out: dict | None = None,
):
    """Generate diagnosis from LLM based on questionnaire results with streaming.

    Args:
        data_context: Dictionary with questionnaire results.
        language: Language code ('es' or 'en').
        model: Optional model name. Uses default MODEL when None.
        temperature: Sampling temperature, or None to use model-native sampling.
        metrics_out: Optional dict populated with latency/token telemetry.

    Yields:
        str: Chunks of the diagnosis HTML.
    """
    print(f"Generating LLM diagnosis with data_context: {data_context} and language: {language}", flush=True)
    lang = language if language in PROMPTS else 'es'

    # Pre-process data_context to simplify it for the LLM
    simplified_context = "\n".join([f"- {cat}: {_get_active_level(vals)}" for cat, vals in data_context.items()])

    system_msg = PROMPTS[lang]['diagnosis_system']
    prompt_input = PROMPTS[lang]['diagnosis_user'].format(
        simplified_context=simplified_context,
    )

    try:
        model_name = model or MODEL
        create_kwargs: dict = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": prompt_input},
            ],
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if temperature is not None:
            create_kwargs["temperature"] = temperature
        _apply_reasoning_effort(create_kwargs)
        extra_body = _ollama_extra_body()
        if extra_body:
            create_kwargs["extra_body"] = extra_body

        started = time.perf_counter()
        ttft_seconds: float | None = None
        reasoning_chars = 0
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        stripper = _ThinkTagStripper()

        stream = _create_stream_with_fallback(create_kwargs)

        for chunk in stream:
            usage = getattr(chunk, "usage", None)
            if usage is not None:
                prompt_tokens = getattr(usage, "prompt_tokens", prompt_tokens)
                completion_tokens = getattr(usage, "completion_tokens", completion_tokens)
            if not getattr(chunk, "choices", None):
                continue
            delta = chunk.choices[0].delta
            r_delta = _extract_reasoning_delta(delta)
            if r_delta:
                reasoning_chars += len(r_delta)
            if delta.content:
                cleaned = stripper.feed(delta.content)
                cleaned = _strip_code_fences(cleaned)
                if cleaned:
                    if ttft_seconds is None:
                        ttft_seconds = round(time.perf_counter() - started, 6)
                    yield cleaned

        tail = _strip_code_fences(stripper.flush())
        if tail:
            if ttft_seconds is None:
                ttft_seconds = round(time.perf_counter() - started, 6)
            yield tail

        if metrics_out is not None:
            metrics_out["ttft_seconds"] = ttft_seconds
            metrics_out["reasoning_chars"] = reasoning_chars + stripper.stripped_chars
            metrics_out["prompt_tokens"] = prompt_tokens
            metrics_out["completion_tokens"] = completion_tokens

    except Exception as exc:
        logger.exception(f"LLM service error: {exc}")
        yield PROMPTS[lang]['error']


def get_recommendations_diagnosis(
    data_context: dict,
    language: str = 'es',
    model: str | None = None,
    temperature: float | None = 0.4,
    metrics_out: dict | None = None,
):
    """Generate recommendations from LLM based on questionnaire results with streaming.

    Args:
        data_context: Dictionary with questionnaire results.
        language: Language code ('es' or 'en').
        model: Optional model name. Uses default MODEL when None.
        temperature: Sampling temperature, or None to use model-native sampling.
        metrics_out: Optional dict populated with latency/token telemetry.

    Yields:
        str: Chunks of the recommendations HTML.
    """
    lang = language if language in PROMPTS else 'es'

    # Pre-process data_context to simplify it for the LLM
    simplified_context = "\n".join([f"- {cat}: {_get_active_level(vals)}" for cat, vals in data_context.items()])

    system_msg = PROMPTS[lang]['recommendations_system']
    high_categories = _extract_high_categories(data_context, language=lang)
    high_categories_text = _format_high_categories(high_categories)
    prompt_input = PROMPTS[lang]['recommendations_user'].format(
        simplified_context=simplified_context,
        high_categories=high_categories_text,
    )

    try:
        model_name = model or MODEL
        create_kwargs: dict = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": prompt_input},
            ],
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if temperature is not None:
            create_kwargs["temperature"] = temperature
        _apply_reasoning_effort(create_kwargs)
        extra_body = _ollama_extra_body()
        if extra_body:
            create_kwargs["extra_body"] = extra_body

        started = time.perf_counter()
        ttft_seconds: float | None = None
        reasoning_chars = 0
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        stripper = _ThinkTagStripper()

        stream = _create_stream_with_fallback(create_kwargs)

        for chunk in stream:
            usage = getattr(chunk, "usage", None)
            if usage is not None:
                prompt_tokens = getattr(usage, "prompt_tokens", prompt_tokens)
                completion_tokens = getattr(usage, "completion_tokens", completion_tokens)
            if not getattr(chunk, "choices", None):
                continue
            delta = chunk.choices[0].delta
            r_delta = _extract_reasoning_delta(delta)
            if r_delta:
                reasoning_chars += len(r_delta)
            if delta.content:
                cleaned = stripper.feed(delta.content)
                cleaned = _strip_code_fences(cleaned)
                if cleaned:
                    if ttft_seconds is None:
                        ttft_seconds = round(time.perf_counter() - started, 6)
                    yield cleaned

        tail = _strip_code_fences(stripper.flush())
        if tail:
            if ttft_seconds is None:
                ttft_seconds = round(time.perf_counter() - started, 6)
            yield tail

        if metrics_out is not None:
            metrics_out["ttft_seconds"] = ttft_seconds
            metrics_out["reasoning_chars"] = reasoning_chars + stripper.stripped_chars
            metrics_out["prompt_tokens"] = prompt_tokens
            metrics_out["completion_tokens"] = completion_tokens

    except Exception as exc:
        logger.exception(f"LLM service error: {exc}")
        yield PROMPTS[lang]['error']


def get_employee_llm_reply(data_context: dict, user_message: str, language: str = 'es'):
    lang = language if language in PROMPTS else 'es'
    prompt_input = PROMPTS[lang]['chat_user'].format(
        data_context=data_context,
        user_message=user_message,
    )

    try:
        completion = client.chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": PROMPTS[lang]['chat_system']},
                {"role": "user", "content": prompt_input}
            ],
            temperature=0.3,
        )
    except Exception as exc:
        logger.exception(f"LLM service error: {exc}")
        raise

    reply = completion.choices[0].message.content or ""
    reply = reply.replace("```html", "").replace("```", "")
    return reply


def stream_employee_llm_reply(data_context: dict, user_message: str, language: str = 'es'):
    lang = language if language in PROMPTS else 'es'
    prompt_input = PROMPTS[lang]['chat_user'].format(
        data_context=data_context,
        user_message=user_message,
    )

    try:
        stream = client.chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": PROMPTS[lang]['chat_system']},
                {"role": "user", "content": prompt_input}
            ],
            temperature=0.3,
            stream=True,
        )
    except Exception as exc:
        logger.exception(f"LLM service error: {exc}")
        raise

    for chunk in stream:
        if chunk.choices[0].delta.content:
            content = chunk.choices[0].delta.content
            content = content.replace("```html", "").replace("```", "")
            yield content
