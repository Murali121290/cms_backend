import os
import json
from pathlib import Path
from bs4 import BeautifulSoup
import re

from .upload_service import UPLOAD_DIR, EXTRACT_DIR

def extract_epub_summary(folder_name: str, refresh: bool = False) -> dict:
    """
    Scans the extracted EPUB directory for tables, figures, and chapters,
    and returns a summary report. Caches the result to avoid re-parsing.
    """
    base_path = Path(UPLOAD_DIR) / folder_name / EXTRACT_DIR
    cache_path = Path(UPLOAD_DIR) / folder_name / "summary_cache.json"
    
    if cache_path.exists() and not refresh:
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    
    total_chapters = 0
    total_parts = 0
    total_sections = 0
    total_figures = 0
    total_tables = 0
    figure_labels = []
    chapter_labels = []
    part_labels = []
    section_labels = []
    table_labels = []
    
    if not base_path.exists():
        return {
            "total_chapters": 0,
            "total_parts": 0,
            "total_sections": 0,
            "total_figures": 0,
            "total_tables": 0,
            "figure_labels": [],
            "chapter_labels": [],
            "part_labels": [],
            "section_labels": [],
            "table_labels": [],
            "error": "EPUB folder not found."
        }
        
    chapter_keywords: list[str] = []
    part_keywords: list[str] = []
    section_keywords: list[str] = []
    try:
        import json
        cls_path = Path(__file__).resolve().parent.parent / "rules" / "general" / "classification.json"
        if cls_path.exists():
            with open(cls_path, "r", encoding="utf-8") as cf:
                sk = (json.load(cf).get("summary_keywords") or {})
            chapter_keywords = [str(k).strip().lower() for k in (sk.get("chapters") or []) if k]
            part_keywords = [str(k).strip().lower() for k in (sk.get("parts") or []) if k]
            section_keywords = [str(k).strip().lower() for k in (sk.get("sections") or []) if k]
    except Exception:
        pass

    # Load project file_mappings from DB so files mapped as "Chapters" are also included
    mapped_chapters: set[str] = set()
    try:
        from app.core.database import SessionLocal
        from app.domains.post_prod.epub_validator.models import EvProject
        db = SessionLocal()
        try:
            proj = db.query(EvProject).filter(EvProject.folder_name == folder_name).first()
            if proj and isinstance(proj.file_mappings, dict):
                for fname, cat in proj.file_mappings.items():
                    if (cat or "").strip().lower() == "chapters":
                        mapped_chapters.add(os.path.basename(fname).lower())
        finally:
            db.close()
    except Exception:
        pass

    for root, _, files in os.walk(base_path):
        for file in sorted(files):
            # We treat .xhtml files as chapters/sections
            if file.endswith((".xhtml", ".html")):
                filepath = Path(root) / file
                
                # Rule: count .xhtml files as chapters, parts, or sections based on classification.json or file_mappings
                fname_lower = file.lower()
                is_keyword_chapter = any(k in fname_lower for k in chapter_keywords)
                is_part = any(k in fname_lower for k in part_keywords)
                is_section = any(k in fname_lower for k in section_keywords)
                is_mapped_only = not is_keyword_chapter and not is_part and not is_section and (fname_lower in mapped_chapters)
                is_chapter = is_keyword_chapter or is_mapped_only
                
                # Rule: figure and table only check on these content files
                if not (is_chapter or is_part or is_section):
                    continue
                    
                if is_chapter:
                    total_chapters += 1
                    chapter_labels.append(f"{file} (via file mapping)" if is_mapped_only else file)
                elif is_part:
                    total_parts += 1
                    part_labels.append(file)
                elif is_section:
                    total_sections += 1
                    section_labels.append(file)
                
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        soup = BeautifulSoup(f, "html.parser")

                        # Find all tables and figures
                        tables = soup.find_all("table")
                        figures = soup.find_all("figure")
                        
                        # Process tables
                        for table in tables:
                            caption = table.find("caption")
                            if caption and caption.get_text(strip=True):
                                text = re.sub(r'\s+', ' ', caption.get_text(separator=" ", strip=True))
                                total_tables += 1
                                table_labels.append(f"[{file}] {text}")
                            else:
                                # Fallback to previous p tag starting with Tab or Fig
                                prev_element = table.find_previous_sibling(["p", "table"])
                                if prev_element and prev_element.name == "table":
                                    continue # Ignore consecutive split tables
                                
                                if prev_element and prev_element.name == "p":
                                    prev_text = prev_element.get_text(strip=True)
                                    if prev_text.startswith("Tab") or prev_text.startswith("Fig"):
                                        text = re.sub(r'\s+', ' ', prev_text)
                                        total_tables += 1
                                        table_labels.append(f"[{file}] {text}")
                                    else:
                                        total_tables += 1
                                        table_labels.append(f"[{file}] Table (No caption found)")
                                else:
                                    total_tables += 1
                                    table_labels.append(f"[{file}] Table (No caption found)")
                        
                        # Process figures
                        for fig in figures:
                            caption = fig.find("figcaption")
                            if caption and caption.get_text(strip=True):
                                text = re.sub(r'\s+', ' ', caption.get_text(separator=" ", strip=True))
                                total_figures += 1
                                figure_labels.append(f"[{file}] {text}")
                            else:
                                prev_element = fig.find_previous_sibling(["p", "figure"])
                                if prev_element and prev_element.name == "figure":
                                    continue # Ignore consecutive split figures
                                
                                if prev_element and prev_element.name == "p":
                                    prev_text = prev_element.get_text(strip=True)
                                    if prev_text.startswith("Tab") or prev_text.startswith("Fig"):
                                        text = re.sub(r'\s+', ' ', prev_text)
                                        total_figures += 1
                                        figure_labels.append(f"[{file}] {text}")
                                    else:
                                        total_figures += 1
                                        figure_labels.append(f"[{file}] Figure (No figcaption found)")
                                else:
                                    total_figures += 1
                                    figure_labels.append(f"[{file}] Figure (No figcaption found)")
                                    
                except Exception as e:
                    print(f"Error parsing {file} for summary: {e}")
                    
    result = {
        "total_chapters": total_chapters,
        "total_parts": total_parts,
        "total_sections": total_sections,
        "total_figures": total_figures,
        "total_tables": total_tables,
        "figure_labels": figure_labels,
        "chapter_labels": chapter_labels,
        "part_labels": part_labels,
        "section_labels": section_labels,
        "table_labels": table_labels
    }
    
    try:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(result, f)
    except Exception as e:
        print(f"Error writing summary cache: {e}")
        
    return result
