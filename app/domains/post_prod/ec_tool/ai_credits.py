"""Optional AI credit check (Google Gemini), from D:\\my-project\\extractor_ai.py.

Off unless the user ticks it on the EC Tool page. The chapter text is sent to Gemini, which
lists figure / table / box captions with their credit lines. Every AI credit is checked
against the Word text: a credit that is not printed in the file is never logged on its own —
it is added switched off, with a review flag.

Key:   EC_TOOL_GEMINI_API_KEY, else GEMINI_API_KEY / GOOGLE_API_KEY, else REFERENCE_CONVERTER_GEMINI_API_KEY
Model: EC_TOOL_GEMINI_MODEL, else REFERENCE_CONVERTER_GEMINI_MODEL, else gemini-2.5-flash
SSL:   DISABLE_SSL_VERIFY=1, or REQUESTS_CA_BUNDLE / SSL_CERT_FILE (as gemini_ref_converter)
"""

from __future__ import annotations

import json
import logging
import os
import re

logger = logging.getLogger("app.post_prod.ec_tool.ai")

KEY_VARS = ("EC_TOOL_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "REFERENCE_CONVERTER_GEMINI_API_KEY")
MAX_CHARS = 400_000  # keep one request well inside the model's context

PROMPT = """
You are an expert editorial assistant. Your task is to extract figure, table, and box captions along with their credit lines from the provided manuscript text.

STRICTLY FOLLOW THESE RULES:
1. Identify all FIGURES, TABLES, BOXES, including UNNUMBERED FIGURES and UNNUMBERED BOXES.
2. Extract the 'Item Type' (e.g., Figure, Table, Box), 'Item Number' (e.g., 1.1, 1-2), 'Caption' (Title/Legend), and 'Credit Line'.
3. If an item (Figure, Table, or Box) does not have a number, set 'item_no' to "Unnumbered".
4. The 'Credit Line' is usually at the end of the caption for figures, or at the bottom of tables/boxes.
5. Look for credit keywords: Source, Reprint, Adapted from, Modified from, Copyright, Courtesy of, matches for '©', etc.
6. Copy each credit line exactly as printed in the text. Do not invent or complete credits.
7. Return the output STRICTLY as a JSON list of objects.

The JSON objects must have these keys:
- "item_type": "Figure", "Table", "Box", etc.
- "item_no": The number (e.g. "1.2") or "Unnumbered".
- "caption": The text of the caption/title.
- "credit": The extracted credit line. If none, leave empty string "".

ONLY include items that have a detected credit line.

MANUSCRIPT TEXT:
"""


def api_key() -> str | None:
    return next((os.environ[v] for v in KEY_VARS if os.environ.get(v)), None)


def available() -> bool:
    if not api_key():
        return False
    try:
        import google.genai  # noqa: F401
    except ImportError:
        return False
    return True


def model_name() -> str:
    return os.environ.get("EC_TOOL_GEMINI_MODEL") or os.environ.get("REFERENCE_CONVERTER_GEMINI_MODEL") or "gemini-2.5-flash"


def _http_options():
    from google.genai import types

    if os.environ.get("DISABLE_SSL_VERIFY", "").lower() in ("1", "true", "yes"):
        verify = False
    else:
        verify = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("SSL_CERT_FILE") or True
    return types.HttpOptions(client_args={"verify": verify}, async_client_args={"verify": verify})


def _parse(text: str) -> list[dict]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        if "```json" in text:
            text = text.split("```json")[1].split("```")[0]
        elif "```" in text:
            text = text.split("```")[1]
        data = json.loads(text)
    return data if isinstance(data, list) else []


def ask(full_text: str) -> list[dict]:
    """Gemini → [{type, num, cap, credit}] (credits cleaned as extractor_ai does)."""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key(), http_options=_http_options())
    response = client.models.generate_content(
        model=model_name(),
        contents=PROMPT + full_text[:MAX_CHARS],
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0),
    )
    out = []
    for item in _parse(response.text or "[]"):
        credit = str(item.get("credit") or "").strip()
        if credit.startswith("("):
            credit = credit[1:].strip()
        if credit.lower().startswith("used "):
            credit = credit[5:].strip()
        credit = credit.rstrip(")").strip() if credit.count(")") > credit.count("(") else credit
        if not credit:
            continue
        kind = str(item.get("item_type") or "Figure").strip().capitalize()
        out.append({"type": kind if kind in ("Figure", "Table", "Box", "Photo") else "Figure",
                    "num": str(item.get("item_no") or "").strip(), "cap": str(item.get("caption") or "").strip(),
                    "credit": credit})
    return out


def squash(s: str) -> str:
    s = re.sub(r"https?://|www\.", "", (s or "").lower())
    return re.sub(r"[^a-z0-9]", "", s)


def same(a: str, b: str) -> bool:
    """Same credit line, allowing for link text vs URL, truncation and small OCR-like differences."""
    import difflib

    x, y = squash(a), squash(b)
    if not x or not y:
        return False
    if x in y or y in x:
        return True
    n = min(len(x), len(y), 120)
    return difflib.SequenceMatcher(None, x[:n], y[:n]).ratio() >= 0.9


def in_text(credit: str, squashed_doc: str) -> bool:
    """The credit (or its first 60 letters/digits) is printed in the document."""
    c = squash(credit)
    return bool(c) and (c in squashed_doc or (len(c) > 60 and c[:60] in squashed_doc))
