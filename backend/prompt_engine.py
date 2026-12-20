"""Intelligent Prompt Engineering Engine for Gemini AI Assistant."""

import re
from typing import Any, Dict, List, Optional

from config import DEFAULT_SYSTEM_INSTRUCTION

PROGRAMMING_LANGUAGES = [
    "python", "javascript", "typescript", "java", "c++", "cpp", "c#", "csharp",
    "rust", "go", "golang", "sql", "html", "css", "bash", "shell", "powershell",
    "php", "ruby", "swift", "kotlin", "react", "flask", "django", "fastapi", "node",
]

CODE_GEN_PATTERN = re.compile(
    r"\b(write|create|build|generate|implement|snippet|program|function|class|endpoint|query|regex)\b",
    re.IGNORECASE,
)
DEBUG_PATTERN = re.compile(
    r"\b(fix|debug|error|bug|exception|traceback|stack trace|not working|fails|broken|issue|raising)\b",
    re.IGNORECASE,
)
EXPLAIN_PATTERN = re.compile(
    r"\b(explain|how does|how do|why does|why is|eli5|understand|difference between|compare|overview)\b",
    re.IGNORECASE,
)
EDUCATIONAL_PATTERN = re.compile(
    r"\b(learn|study|teach|tutorial|lesson|step by step|step-by-step|quiz|practice|concept)\b",
    re.IGNORECASE,
)
TECHNICAL_PATTERN = re.compile(
    r"\b(architecture|database|algorithm|complexity|big o|latency|network|http|rest|websocket|docker|kubernetes|cloud|security|encryption|oauth|cache|sql|nosql|machine learning|neural|llm)\b",
    re.IGNORECASE,
)
SUMMARY_PATTERN = re.compile(
    r"\b(summarize|summary|tl;dr|tldr|bullet points|key takeaways|condense)\b",
    re.IGNORECASE,
)

SIMPLE_QUERY_PATTERN = re.compile(
    r"^(hi|hello|hey|good morning|good evening|thanks|thank you|ok|okay|yes|no|who are you|what time|what is \d+\s*[+\-*/]\s*\d+)\b",
    re.IGNORECASE,
)


def detect_languages(text: str) -> List[str]:
    """Detect programming languages or frameworks mentioned in the query."""
    lower = text.lower()
    found: List[str] = []
    for lang in PROGRAMMING_LANGUAGES:
        if re.search(rf"(?<!\w){re.escape(lang)}(?!\w)", lower):
            found.append(lang)
    return found


def classify_intent(query: str) -> Dict[str, Any]:
    """Classify the user's intent and categories without altering simple queries."""
    cleaned = " ".join((query or "").strip().split())
    lower = cleaned.lower()
    languages = detect_languages(cleaned)

    categories: List[str] = []
    if DEBUG_PATTERN.search(lower):
        categories.append("debugging")
    elif CODE_GEN_PATTERN.search(lower) and (
        languages or re.search(r"\b(code|program|script|algorithm|function|query|snippet)\b", lower)
    ):
        categories.append("code_generation")

    if SUMMARY_PATTERN.search(lower):
        categories.append("summarization")
    if EDUCATIONAL_PATTERN.search(lower):
        categories.append("educational")
    if EXPLAIN_PATTERN.search(lower):
        categories.append("explanation")
    if TECHNICAL_PATTERN.search(lower) or languages:
        categories.append("technical")

    if not categories:
        categories.append("general_knowledge" if "?" in cleaned or len(cleaned.split()) >= 4 else "conversational")

    primary_intent = categories[0]
    word_count = len(cleaned.split())
    is_simple = bool(SIMPLE_QUERY_PATTERN.match(cleaned)) or (word_count <= 5 and "code_generation" not in categories and "debugging" not in categories)
    is_unclear = word_count <= 3 and not is_simple and not SIMPLE_QUERY_PATTERN.match(cleaned)

    return {
        "primaryIntent": primary_intent,
        "categories": categories,
        "detectedLanguages": languages,
        "isSimple": is_simple,
        "isUnclear": is_unclear,
    }


def _build_intent_guidance(intent_info: Dict[str, Any], voice_mode: bool) -> str:
    """Create concise response-formatting guidance tailored to the detected intent."""
    cats = set(intent_info["categories"])
    notes: List[str] = []

    if "code_generation" in cats or "debugging" in cats:
        langs = ", ".join(intent_info["detectedLanguages"]) if intent_info["detectedLanguages"] else "the requested language"
        notes.append(
            f"Provide complete, runnable, well-indented code in {langs} inside fenced markdown code blocks "
            "with a language tag, brief explanation, and edge-case notes."
        )
    if "educational" in cats or "explanation" in cats:
        notes.append(
            "Explain clearly from fundamentals to practical examples, using headings, bullet points, or analogies where helpful."
        )
    if "technical" in cats and "code_generation" not in cats:
        notes.append("Provide accurate technical details, trade-offs, and structured takeaways.")
    if "summarization" in cats:
        notes.append("Be concise and organize key points into scannable bullets.")
    if voice_mode:
        notes.append(
            "This response will be read aloud in a live voice conversation: keep sentences natural, conversational, "
            "and concise unless detailed code or steps were explicitly requested."
        )

    return " ".join(notes)


def build_prompt_package(
    user_query: str,
    history_messages: Optional[List[Dict[str, Any]]] = None,
    custom_system_instruction: Optional[str] = None,
    voice_mode: bool = False,
    document_context: str = "",
    images: Optional[List[Dict[str, Any]]] = None,
    live_context: str = "",
) -> Dict[str, Any]:
    """Build structured system instructions, prompt enhancement, and multimodal Gemini contents."""
    cleaned_query = (user_query or "").strip()
    if not cleaned_query and not images and not document_context:
        raise ValueError("User query cannot be empty.")

    effective_query = cleaned_query or (
        "Please analyze the attached image(s) carefully."
        if images
        else "Please summarize and explain the attached document(s)."
    )

    intent_info = classify_intent(effective_query)
    base_system = (custom_system_instruction or "").strip() or DEFAULT_SYSTEM_INSTRUCTION
    guidance = _build_intent_guidance(intent_info, voice_mode=voice_mode)

    if document_context:
        guidance = (
            f"{guidance} When the user's question relates to the provided document(s), ground your answer in them "
            "with page/slide/sheet/section references; if the document is optional earlier context and the user moved "
            "on to an unrelated request, answer the current request directly without forcing the document."
        ).strip()
    if images:
        guidance = (
            f"{guidance} Inspect all attached images directly and accurately before answering."
        ).strip()
    if live_context:
        guidance = (
            f"{guidance} Use the provided Live Real-Time Data Context for exact current UTC/local time, "
            "weather, and live news/search links."
        ).strip()

    system_instruction = f"{base_system}\n\n{guidance}".strip() if guidance else base_system

    # Preserve simple queries directly without unnecessary rewriting
    was_enhanced = False
    enhanced_prompt = effective_query
    if not intent_info["isSimple"]:
        if intent_info["isUnclear"] and not document_context and not images and not live_context:
            enhanced_prompt = (
                f"{effective_query}\n\n"
                "(Context note: If this short request has multiple interpretations, address the most likely one clearly "
                "and briefly ask what specific detail or example the user wants next.)"
            )
            was_enhanced = True
        elif "code_generation" in intent_info["categories"] and len(effective_query.split()) < 16:
            enhanced_prompt = (
                f"{effective_query}\n\n"
                "(Include clean, complete code with comments and a short usage example.)"
            )
            was_enhanced = True

    context_blocks = [b for b in (live_context, document_context) if b]
    if context_blocks:
        enhanced_prompt = "\n\n".join(context_blocks) + f"\n\nUser Question:\n{enhanced_prompt}"

    # Build multi-turn history in standard Gemini role format ('user' / 'model')
    contents: List[Dict[str, Any]] = []
    for msg in history_messages or []:
        role = msg.get("role", "user")
        text = (msg.get("content") or "").strip()
        if not text:
            continue
        gemini_role = "model" if role == "assistant" else "user"
        contents.append({"role": gemini_role, "parts": [{"text": text}]})

    current_parts: List[Dict[str, Any]] = [{"text": enhanced_prompt}]
    for img in images or []:
        if img.get("dataBase64") and img.get("mimeType"):
            current_parts.append(
                {
                    "inline_data": {
                        "mime_type": img["mimeType"],
                        "data_base64": img["dataBase64"],
                    }
                }
            )

    contents.append({"role": "user", "parts": current_parts})

    return {
        "originalQuery": effective_query,
        "enhancedPrompt": enhanced_prompt,
        "wasEnhanced": was_enhanced,
        "intent": intent_info["primaryIntent"],
        "categories": intent_info["categories"],
        "detectedLanguages": intent_info["detectedLanguages"],
        "systemInstruction": system_instruction,
        "contents": contents,
    }
