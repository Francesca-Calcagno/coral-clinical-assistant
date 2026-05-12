"""Scheletro RAG per futuri documenti clinici testuali SISCA."""

from .chunker import chunk_documents
from .context import build_rag_context
from .loader import load_documents
from .retriever import retrieve_relevant_chunks
from .style_retriever import (
    build_section_style_prompt,
    build_style_context,
    build_style_index,
    retrieve_style_examples,
)
from .template_extractor import (
    extract_template_from_example,
    extract_template_from_text,
    load_department_template,
    save_department_template,
)
from .template_renderer import render_department_template

__all__ = [
    "build_rag_context",
    "build_section_style_prompt",
    "build_style_context",
    "build_style_index",
    "chunk_documents",
    "extract_template_from_example",
    "extract_template_from_text",
    "load_documents",
    "load_department_template",
    "render_department_template",
    "retrieve_relevant_chunks",
    "retrieve_style_examples",
    "save_department_template",
]
