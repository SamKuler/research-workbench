"""Bibliography adapters: library parsing, canonical DOI identity and loss-aware export."""
import base64
import json
import re
from copy import deepcopy
from urllib.parse import unquote

import bibtexparser
from bibtexparser.bibdatabase import BibDatabase
from bibtexparser.bparser import BibTexParser
import rispy
from fastapi import HTTPException
from pydantic import ValidationError

from .schemas import ReferenceCreate


class ImportRisParser(rispy.RisParser):
    def _add_single_value(self, record, name, value, is_multi=False):
        if name in record and not is_multi:
            raise ValueError(f"RIS 单值字段 {name} 重复出现，请确认后保留一个值")
        return super()._add_single_value(record, name, value, is_multi=is_multi)


class ExportRisWriter(rispy.RisWriter):
    def _format_line(self, tag, value=""):
        # Indent continuation lines so edited text cannot become a new RIS tag.
        value = str(value).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\n  ")
        return super()._format_line(tag, value)


def _bibtex_braces(value: str) -> str:
    # BibTeX field groups require balanced braces, including literal braces in user text.
    stack, unmatched = [], set()
    for index, char in enumerate(value):
        if char == "{":
            stack.append(index)
        elif char == "}":
            if stack:
                stack.pop()
            else:
                unmatched.add(index)
    unmatched.update(stack)
    return "".join((r"\textbraceleft{}" if char == "{" else r"\textbraceright{}")
                   if index in unmatched else char for index, char in enumerate(value))


def normalize_doi(value: str) -> str:
    value = value.strip()
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value, flags=re.I)
    return unquote(value).strip().casefold()


def _valid_metadata(result):
    if not isinstance(result, dict) or result.get("format") not in ("bibtex", "ris") or not isinstance(result.get("entry"), dict):
        return False
    entry = result["entry"]
    if result["format"] == "bibtex":
        entry.pop("_FROM_CROSSREF", None)
        return all(isinstance(value, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_:\-]*", key)
                   and (key != "ENTRYTYPE" or re.fullmatch(r"[A-Za-z][A-Za-z0-9_\-]*", value))
                   for key, value in entry.items())
    mapping = rispy.config.TAG_KEY_MAPPING
    list_keys = {mapping[tag] for tag in rispy.config.LIST_TYPE_TAGS}
    for key, value in entry.items():
        if key == "unknown_tag":
            if not isinstance(value, dict) or any(
                not re.fullmatch(r"[A-Z0-9]{2}", tag) or tag in mapping or
                not isinstance(items, list) or any(not isinstance(item, str) for item in items)
                for tag, items in value.items()
            ):
                return False
        elif key in list_keys:
            if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                return False
        elif key not in mapping.values() or key == "end_of_reference" or not isinstance(value, str):
            return False
    return True


def _unpack(value):
    if not value or not isinstance(value, str) or not value.startswith("workbench:"):
        return None
    try:
        result = json.loads(base64.urlsafe_b64decode(value[10:]).decode())
        if _valid_metadata(result):
            return result
    except (ValueError, UnicodeError, RecursionError):
        pass
    return None


def parse_bibliography(content: str, format: str, project_id: str):
    content = content.lstrip("\ufeff")
    warnings = []
    try:
        if format == "bibtex":
            parsed = BibTexParser(ignore_nonstandard_types=False, add_missing_from_crossref=True).parse(content)
            if any(re.match(r"\s*@\w+\s*[{(]", comment) for comment in parsed.comments):
                raise ValueError("存在未能解析的 BibTeX 条目，请检查括号和字段格式")
            raw_entries = parsed.entries
            if parsed.comments or parsed.preambles:
                warnings.append("文件级注释和前导代码不属于文献条目；导入仅保存各条目的字段。")
        else:
            # rispy accepts EOF before ER; reject incomplete framing before it can discard a record.
            opened = False
            for line in content.splitlines():
                if re.match(r"^TY\s{2}-", line):
                    if opened:
                        raise ValueError("RIS 条目缺少 ER 结束标记")
                    opened = True
                elif re.match(r"^ER\s{2}-", line):
                    if not opened:
                        raise ValueError("RIS 结束标记缺少对应的 TY 起始标记")
                    opened = False
            if opened:
                raise ValueError("RIS 条目缺少 ER 结束标记")
            raw_entries = rispy.loads(content, implementation=ImportRisParser, skip_unknown_tags=False)
    except Exception as exc:
        raise HTTPException(422, f"文献文件解析失败：{exc}") from exc
    if not raw_entries:
        raise HTTPException(422, "文件中没有可导入的文献条目")
    if len(raw_entries) > 1000:
        raise HTTPException(422, "每次最多导入 1000 条文献，请分批导入")
    entries = []
    for index, raw in enumerate(raw_entries):
        if format == "bibtex":
            mapped = dict(title=raw.get("title", ""), authors=raw.get("author", ""),
                          year=raw.get("year", ""), venue=raw.get("journal", raw.get("booktitle", "")),
                          url=raw.get("url", ""), doi=raw.get("doi", ""), notes=raw.get("note", ""))
            packed = raw.get("workbench_metadata")
        else:
            authors = raw.get("authors", raw.get("first_authors", []))
            urls = raw.get("urls", [])
            mapped = dict(title=raw.get("title", raw.get("primary_title", "")), authors=" and ".join(authors),
                          year=raw.get("year", raw.get("publication_year", "")),
                          venue=raw.get("journal_name", raw.get("secondary_title", raw.get("alternate_title3", ""))),
                          url=urls[0] if urls else "", doi=raw.get("doi", ""),
                          notes="\n".join(raw.get("notes", [])))
            packed = raw.get("custom8")
        year = str(mapped["year"]).strip()
        match = re.match(r"^(\d{4})(?:[/\-].*)?$", year)
        mapped["year"] = int(match.group(1)) if match else (int(year) if year.isdigit() else None)
        item_warnings = []
        if year and mapped["year"] is None:
            item_warnings.append(f"年份“{year}”保留在原始字段中，请在导入后补充年份。")
        error = None
        try:
            fields = ReferenceCreate(project_id=project_id, **mapped).values()
            fields.pop("project_id")
        except ValidationError as exc:
            fields = mapped
            error = "；".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        bibliography = _unpack(packed) or {"format": format, "entry": raw}
        entries.append({"index": index, "fields": fields, "bibliography": bibliography,
                        "doi_normalized": normalize_doi(mapped["doi"]), "warnings": item_warnings, "error": error})
    return entries, warnings


def export_bibliography(references: list[dict], format: str) -> str:
    entries = []
    bibtex_keys = {}
    for ref in references:
        source = ref.get("bibliography") or {}
        if source.get("format") == "bibtex" and source.get("entry", {}).get("ID"):
            bibtex_keys.setdefault(source["entry"]["ID"], []).append("ref_" + ref["id"].replace("-", ""))
    for ref in references:
        bibliography = ref.get("bibliography") or {}
        raw = deepcopy(bibliography.get("entry", {})) if bibliography.get("format") == format else {}
        packed = "workbench:" + base64.urlsafe_b64encode(json.dumps(bibliography, ensure_ascii=False).encode()).decode()
        if format == "bibtex":
            raw = {key: value for key, value in raw.items() if key != "_FROM_CROSSREF"}
            if "crossref" in raw:
                targets = bibtex_keys.get(raw["crossref"], [])
                if len(targets) == 1:
                    raw["crossref"] = targets[0]
                else:
                    # Inherited fields were expanded during parsing; a subset has no parent target.
                    raw.pop("crossref")
            raw.update(ENTRYTYPE=raw.get("ENTRYTYPE", "article"), ID="ref_" + ref["id"].replace("-", ""),
                       title=ref["title"], author=ref["authors"], year=str(ref["year"] or ""),
                       doi=ref["doi"], url=ref["url"], note=ref["notes"])
            venue_field = "booktitle" if raw["ENTRYTYPE"] in ("inproceedings", "incollection") else "journal"
            raw[venue_field] = ref["venue"]
            if bibliography:
                raw["workbench_metadata"] = packed
        else:
            original_authors = raw.get("authors", raw.get("first_authors", []))
            authors = original_authors if " and ".join(original_authors) == ref["authors"] else (
                re.split(r"\s+and\s+|;\s*", ref["authors"]) if ref["authors"] else [])
            urls = ([ref["url"]] if ref["url"] else []) + raw.get("urls", [])[1:]
            raw.update(type_of_reference=raw.get("type_of_reference", "JOUR"), id=ref["id"],
                       title=ref["title"], authors=authors,
                       year=str(ref["year"] or ""), journal_name=ref["venue"], doi=ref["doi"],
                       urls=urls, notes=ref["notes"].splitlines() if ref["notes"] else [])
            if bibliography:
                raw["custom8"] = packed
        if format == "bibtex":
            raw = {key: _bibtex_braces(value) for key, value in raw.items()}
        entries.append(raw)
    if format == "ris":
        return rispy.dumps(entries, implementation=ExportRisWriter)
    database = BibDatabase()
    database.entries = entries
    return bibtexparser.dumps(database)
