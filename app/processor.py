import io, os, base64, json
from typing import Dict, Any
import pdfplumber
from docx import Document
from jinja2 import Environment, FileSystemLoader
from weasyprint import HTML
import openai
from datetime import datetime


# -----------------------------
# Prompts
# -----------------------------
SYSTEM_PROMPT = """
You are an expert resume parser. Given raw resume text, output ONLY JSON with fields:
- Full_Name (must extract the person's name from the resume header or text, required field)
- Professional_Summary
- Work_Experience (list of descriptions)
- Training_Experience (list of training-specific activities)
- Skill_Set (dictionary: categories -> list of skills)
- Certifications (list)
- Clients (list)

Rules:
- Respond with JSON only. No markdown, no prose.
- Full_Name is REQUIRED. If unclear, infer from the first line or email in the resume.
- Group skills into categories meaningfully.
"""

USER_PROMPT_TEMPLATE = """
Here is the text:

{text}
"""


# -----------------------------
# Extraction (PDF / DOCX)
# -----------------------------
def extract_text_safely(file_bytes: bytes) -> str:
    text = ""

    # Try PDF
    try:
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            pages = [p.extract_text() or "" for p in pdf.pages]
            text = "\n".join(pages)
    except Exception as e:
        print(f"PDF extraction error: {e}")

    # Try DOCX
    if not text.strip():
        try:
            buf = io.BytesIO(file_bytes)
            doc = Document(buf)
            paras = [p.text for p in doc.paragraphs]
            text = "\n".join(paras)
        except Exception as e:
            print(f"DOCX extraction error: {e}")

    # Fallback: decode as text
    if not text.strip():
        try:
            text = file_bytes.decode("utf-8", errors="ignore")
        except Exception:
            text = ""

    # Save debug text
    try:
        with open("debug_text.txt", "w", encoding="utf-8") as f:
            f.write(text)
        print("✅ Saved extracted resume text to debug_text.txt")
    except Exception as e:
        print(f"⚠️ Could not save debug_text.txt: {e}")

    return text


# -----------------------------
# OpenAI call
# -----------------------------
def call_openai_structured(text: str, openai_key: str) -> Dict[str, Any]:
    openai.api_key = openai_key
    prompt_user = USER_PROMPT_TEMPLATE.format(text=text)

    resp = openai.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt_user},
        ],
        temperature=0.2,
    )

    content = resp.choices[0].message.content if resp and resp.choices else "{}"

    # Save raw OpenAI response
    try:
        fname = f"debug_openai_{datetime.now().strftime('%H%M%S')}.txt"
        with open(fname, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"✅ Saved raw OpenAI response to {fname}")
    except Exception as e:
        print(f"⚠️ Could not save OpenAI debug file: {e}")

    # Parse JSON
    try:
        return json.loads(_extract_json(content))
    except Exception as e:
        print(f"JSON parse error: {e}")
        return {}


def _extract_json(s: str) -> str:
    s = s.strip()
    if s.startswith("```"):
        s = s.strip("`")
        if s.startswith("json"):
            s = s[4:]
    start, end = s.find("{"), s.rfind("}")
    if start != -1 and end != -1 and end > start:
        return s[start:end+1]
    return "{}"


# -----------------------------
# HTML + PDF
# -----------------------------
def render_html(data: Dict[str, Any]) -> str:
    env = Environment(loader=FileSystemLoader("app/templates"))
    template = env.get_template("template.html")
    logo_b64 = load_logo_base64("app/static/3ek-logo.png")
    return template.render(**data, logo_b64=logo_b64)


def html_to_pdf(html: str) -> bytes:
    pdf_io = io.BytesIO()
    try:
        document = HTML(string=html, base_url=os.getcwd()).render()
        document.write_pdf(pdf_io)
    except Exception as e:
        print(f"WeasyPrint PDF generation error: {e}")
        raise
    return pdf_io.getvalue()


def load_logo_base64(path: str) -> str:
    try:
        with open(path, "rb") as f:
            return "data:image/png;base64," + base64.b64encode(f.read()).decode()
    except Exception:
        return ""


# -----------------------------
# Main process function
# -----------------------------
def process_resume(file_bytes: bytes, openai_key: str):
    raw_text = extract_text_safely(file_bytes)
    if not raw_text.strip():
        raw_text = " "

    # Call OpenAI
    data = {}
    try:
        data = call_openai_structured(raw_text, openai_key)
    except Exception as e:
        print(f"OpenAI error: {e}")

    # Fallback if name missing
    if not data.get("Full_Name"):
        first_line = raw_text.splitlines()[0].strip() if raw_text else ""
        if 2 <= len(first_line.split()) <= 4:
            data["Full_Name"] = first_line
        else:
            data["Full_Name"] = "Trainer"

    # Fallback if OpenAI gave nothing
    if not data or len(data.keys()) <= 1:
        data = {
            "Full_Name": "TRAINER PLACEHOLDER",
            "Professional_Summary": "No data extracted. This is a fallback summary.",
            "Work_Experience": ["Example: Worked at Company A", "Example: Worked at Company B"],
            "Training_Experience": ["Example: Conducted Python training", "Example: Delivered AI workshops"],
            "Skill_Set": {"Programming": ["Python", "Java"], "Cloud": ["AWS", "Azure"]},
            "Certifications": ["AWS Certified", "Azure Certified"],
            "Clients": ["Client A", "Client B"]
        }

    # Save HTML for debugging
    html = render_html(data)
    try:
        with open("debug_output.html", "w", encoding="utf-8") as f:
            f.write(html)
        print("✅ Saved rendered HTML to debug_output.html")
    except Exception as e:
        print(f"⚠️ Could not save debug_output.html: {e}")

    pdf_bytes = html_to_pdf(html)
    return pdf_bytes, data.get("Full_Name", "Trainer")