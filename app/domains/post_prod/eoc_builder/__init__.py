"""EOC Builder (Backlist Hub): previous-edition RTF/DOCX + answer keys → EOC Word files."""

from .answer_key import AnswerKey, read_answer_key
from .builder import BuildLog, build_docx, match_answers, output_name
from .extract import extract
from .rtf_reader import read_docx, read_rtf, read_source
from .router import router

__all__ = [
    "AnswerKey", "read_answer_key", "BuildLog", "build_docx", "match_answers", "output_name",
    "extract", "read_docx", "read_rtf", "read_source", "router",
]
