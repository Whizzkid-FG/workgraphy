"""Small, dependency-free source parser for the first prototype."""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

SUPPORTED_SUFFIXES = {
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".sql",
    ".sh",
    ".bash",
    ".md",
    ".markdown",
    ".yml",
    ".yaml",
    ".toml",
    ".json",
    ".env",
    ".tf",
    ".tfvars",
    ".hcl",
}
IGNORED_DIRS = {".git", ".venv", "node_modules", "__pycache__", "dist", "build"}

@dataclass
class CallRef:
    name: str
    line: int

@dataclass
class Symbol:
    name: str
    kind: str
    line: int
    end_line: int
    calls: list[CallRef]


@dataclass
class RefItem:
    target: str
    kind: str
    line: int


@dataclass
class ConfigItem:
    name: str
    kind: str
    line: int
    end_line: int
    refs: list[RefItem]

@dataclass
class ParsedFile:
    path: str
    language: str
    extractor: str
    fingerprint: str
    preview: str
    line_count: int
    imports: list[str]
    symbols: list[Symbol]
    config_items: list[ConfigItem]

def _python_calls(node: ast.AST) -> list[CallRef]:
    found: list[CallRef] = []
    for item in ast.walk(node):
        if isinstance(item, ast.Call):
            target = item.func
            if isinstance(target, ast.Name):
                found.append(CallRef(target.id, getattr(item, "lineno", getattr(node, "lineno", 1))))
            elif isinstance(target, ast.Attribute):
                found.append(CallRef(target.attr, getattr(item, "lineno", getattr(node, "lineno", 1))))
    return found

def _parse_python(source: str) -> tuple[str, list[str], list[Symbol]]:
    tree = ast.parse(source)
    imports: list[str] = []
    symbols: list[Symbol] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.append(node.module or "")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            symbols.append(Symbol(
                node.name,
                "class" if isinstance(node, ast.ClassDef) else "function",
                node.lineno,
                getattr(node, "end_lineno", node.lineno),
                _python_calls(node),
            ))
    return "python-ast", imports, symbols

_IMPORT_RE = re.compile(r"^\s*(?:import\s+.+?from\s+|import\s*\(?\s*|require\s*\()[\"']([^\"']+)", re.M)
_SYMBOL_RE = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?(?:function|class|interface|type)\s+([A-Za-z_$][\w$]*)|^\s*(?:export\s+)?const\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^\n]*\)\s*=>|function)", re.M)
_CALL_RE = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\(")

def _parse_js(source: str) -> tuple[str, list[str], list[Symbol]]:
    imports = _IMPORT_RE.findall(source)
    symbols: list[Symbol] = []
    for match in _SYMBOL_RE.finditer(source):
        name = next(value for value in match.groups() if value)
        line = source.count("\n", 0, match.start()) + 1
        # A bounded window gives useful call hints without claiming full JS parsing.
        calls: list[CallRef] = []
        window = source[match.end():match.end() + 2500]
        for call_match in _CALL_RE.finditer(window):
            call_line = line + window.count("\n", 0, call_match.start())
            calls.append(CallRef(call_match.group(1), call_line))
        kind = "class" if re.search(r"\bclass\s+" + re.escape(name), match.group(0)) else "function"
        end_line = line + window.count("\n")
        symbols.append(Symbol(name, kind, line, end_line, calls))
    return "regex-js", imports, symbols


_SQL_SYMBOL_RE = re.compile(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?(TABLE|VIEW|FUNCTION|PROCEDURE)\s+([A-Za-z_][\w$.]*)", re.I)


def _parse_sql(source: str) -> tuple[str, list[str], list[Symbol]]:
    symbols: list[Symbol] = []
    for match in _SQL_SYMBOL_RE.finditer(source):
        kind = match.group(1).lower()
        name = match.group(2)
        line = source.count("\n", 0, match.start()) + 1
        symbols.append(Symbol(name, kind, line, line, []))
    return "regex-sql", [], symbols


_SHELL_SYMBOL_RE = re.compile(r"^\s*([A-Za-z_][\w]*)\s*\(\)\s*\{", re.M)
_SHELL_SOURCE_RE = re.compile(r"^\s*(?:source|\.)\s+([^\s#]+)", re.M)


def _parse_shell(source: str) -> tuple[str, list[str], list[Symbol]]:
    imports = [entry.strip('"\'') for entry in _SHELL_SOURCE_RE.findall(source)]
    symbols: list[Symbol] = []
    for match in _SHELL_SYMBOL_RE.finditer(source):
        name = match.group(1)
        line = source.count("\n", 0, match.start()) + 1
        symbols.append(Symbol(name, "shell_function", line, line, []))
    return "regex-shell", imports, symbols


_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.M)
_MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


def _parse_markdown(source: str) -> tuple[str, list[str], list[Symbol]]:
    imports = []
    for link in _MD_LINK_RE.findall(source):
        link = link.strip()
        if link and not link.startswith(("http://", "https://", "#")):
            imports.append(link)
    symbols: list[Symbol] = []
    for match in _MD_HEADING_RE.finditer(source):
        heading_text = match.group(2).strip()
        if not heading_text:
            continue
        line = source.count("\n", 0, match.start()) + 1
        symbols.append(Symbol(heading_text, f"heading_h{len(match.group(1))}", line, line, []))
    return "regex-markdown", imports, symbols


_CFG_LOCAL_REF_RE = re.compile(r"(?P<path>(?:\.{1,2}/|/)?[A-Za-z0-9_./\-]+\.[A-Za-z0-9_./\-]+)")
_K8S_KIND_RE = re.compile(r"^\s*kind\s*:\s*([A-Za-z][\w.-]*)\s*$", re.I | re.M)
_K8S_NAME_RE = re.compile(r"^\s*name\s*:\s*([A-Za-z0-9][\w.-]*)\s*$", re.I | re.M)
_K8S_CONFIGMAP_PATTERNS = [
    re.compile(r"configMapKeyRef:\s*(?:\n[^\n]*)*?\n\s*name\s*:\s*([A-Za-z0-9][\w.-]*)", re.I),
    re.compile(r"configMapRef:\s*(?:\n[^\n]*)*?\n\s*name\s*:\s*([A-Za-z0-9][\w.-]*)", re.I),
    re.compile(r"configMap:\s*(?:\n[^\n]*)*?\n\s*name\s*:\s*([A-Za-z0-9][\w.-]*)", re.I),
    re.compile(r"configMapName\s*:\s*([A-Za-z0-9][\w.-]*)", re.I),
]
_K8S_SECRET_PATTERNS = [
    re.compile(r"secretKeyRef:\s*(?:\n[^\n]*)*?\n\s*name\s*:\s*([A-Za-z0-9][\w.-]*)", re.I),
    re.compile(r"secretRef:\s*(?:\n[^\n]*)*?\n\s*name\s*:\s*([A-Za-z0-9][\w.-]*)", re.I),
    re.compile(r"secret:\s*(?:\n[^\n]*)*?\n\s*name\s*:\s*([A-Za-z0-9][\w.-]*)", re.I),
    re.compile(r"secretName\s*:\s*([A-Za-z0-9][\w.-]*)", re.I),
]
_K8S_PVC_PATTERNS = [
    re.compile(r"claimName\s*:\s*([A-Za-z0-9][\w.-]*)", re.I),
]
_TF_BLOCK_RE = re.compile(
    r'^\s*(resource|module|data|provider|variable|output)\s+"([^"]+)"(?:\s+"([^"]+)")?\s*\{',
    re.M,
)
_TF_SOURCE_RE = re.compile(r'^\s*source\s*=\s*"([^"]+)"\s*$', re.M)
_TF_FILE_CALL_RE = re.compile(r'\b(?:file|templatefile)\(\s*"([^"]+)"')
_TF_PROVIDER_LINE_RE = re.compile(r'^\s*provider\s*=\s*"?([A-Za-z_][A-Za-z0-9_]*)(?:\.[A-Za-z0-9_\-]+)?"?\s*$', re.M)
_TF_ENTITY_REF_RE = re.compile(r'\b(module\.[A-Za-z0-9_\-]+|data\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+|[A-Za-z_][A-Za-z0-9_\-]*\.[A-Za-z0-9_\-]+)\b')
_TF_DEPENDS_ON_RE = re.compile(r'depends_on\s*=\s*\[(.*?)\]', re.S)
_TF_DEPENDS_ITEM_RE = re.compile(r'"([^"]+)"|([A-Za-z_][A-Za-z0-9_\-.]*\.[A-Za-z0-9_\-.]+(?:\.[A-Za-z0-9_\-.]+)?)')
_TF_REF_EXCLUDED_PREFIXES = {"var", "local", "path", "count", "each", "terraform", "self"}


def _looks_like_local_ref(value: str) -> bool:
    return bool(value) and not value.startswith(("http://", "https://", "git@")) and (
        value.startswith(("./", "../", "/"))
        or "/" in value
        or value.endswith((".py", ".js", ".ts", ".tsx", ".jsx", ".sh", ".bash", ".yml", ".yaml", ".json", ".toml", ".sql", ".md"))
    )


def _config_refs_from_text(source: str, line_offset: int = 1) -> list[RefItem]:
    refs: list[RefItem] = []
    for idx, line in enumerate(source.splitlines(), line_offset):
        stripped = line.strip()
        if not stripped:
            continue
        if re.match(r"^(?:build|context|dockerfile|working_dir|workdir)\s*:\s*(.+)$", stripped, re.I):
            value = re.sub(r"^(?:build|context|dockerfile|working_dir|workdir)\s*:\s*", "", stripped, flags=re.I).strip().strip('"\'')
            if _looks_like_local_ref(value):
                refs.append(RefItem(value, "artifact", idx))
            continue
        match = re.match(r"^uses\s*:\s*(.+)$", stripped, re.I)
        if match:
            refs.append(RefItem(match.group(1).strip().strip('"\''), "tool", idx))
        match = re.match(r"^image\s*:\s*(.+)$", stripped, re.I)
        if match:
            value = match.group(1).strip().strip('"\'')
            refs.append(RefItem(value, "tool", idx))
        match = re.match(r"^(?:path|file|source|include)\s*:\s*(.+)$", stripped, re.I)
        if match:
            value = match.group(1).strip().strip('"\'')
            if _looks_like_local_ref(value):
                refs.append(RefItem(value, "artifact", idx))
        match = re.match(r"^depends_on\s*:\s*(.+)$", stripped, re.I)
        if match:
            value = match.group(1).strip().strip('"\'')
            if _looks_like_local_ref(value):
                refs.append(RefItem(value, "artifact", idx))
        match = re.match(r"^(?:run|command|script)\s*:\s*(.+)$", stripped, re.I)
        if match:
            command = match.group(1).strip().strip('"\'')
            for path_match in _CFG_LOCAL_REF_RE.finditer(command):
                candidate = path_match.group("path")
                if _looks_like_local_ref(candidate):
                    refs.append(RefItem(candidate, "artifact", idx))
        if re.match(r"^dockerfile\s*:\s*(.+)$", stripped, re.I):
            value = re.sub(r"^dockerfile\s*:\s*", "", stripped, flags=re.I).strip().strip('"\'')
            if _looks_like_local_ref(value):
                refs.append(RefItem(value, "artifact", idx))
    return refs


def _config_item_name(file_path: str, kind: str) -> str:
    if kind == "workflow":
        return Path(file_path).name
    if kind == "container":
        return "Dockerfile"
    if kind == "infrastructure":
        return Path(file_path).name
    return Path(file_path).name


def _k8s_items_from_yaml(source: str, file_path: str) -> list[ConfigItem]:
    items: list[ConfigItem] = []
    if "apiversion:" not in source.lower() or "kind:" not in source.lower():
        return items

    docs = re.split(r"^---\s*$", source, flags=re.M)
    cursor = 1
    for index, doc in enumerate(docs, start=1):
        line_count = doc.count("\n") + 1
        start_line = cursor
        end_line = cursor + line_count - 1
        cursor = end_line + 1
        if not doc.strip():
            continue

        kind_match = _K8S_KIND_RE.search(doc)
        if not kind_match:
            continue
        name_match = _K8S_NAME_RE.search(doc)
        kind_name = kind_match.group(1)
        resource_name = name_match.group(1) if name_match else f"doc{index}"
        refs = _config_refs_from_text(doc, line_offset=start_line)
        refs.extend(_k8s_relation_refs(doc, line_offset=start_line))
        items.append(ConfigItem(f"{kind_name}/{resource_name}", "infrastructure", start_line, end_line, refs))
    return items


def _k8s_relation_refs(source: str, line_offset: int = 1) -> list[RefItem]:
    refs: list[RefItem] = []

    def append_matches(patterns: list[re.Pattern[str]], kind: str) -> None:
        for pattern in patterns:
            for match in pattern.finditer(source):
                target = match.group(1).strip()
                line = line_offset + source.count("\n", 0, match.start())
                refs.append(RefItem(target, kind, line))

    append_matches(_K8S_CONFIGMAP_PATTERNS, "k8s_configmap")
    append_matches(_K8S_SECRET_PATTERNS, "k8s_secret")
    append_matches(_K8S_PVC_PATTERNS, "k8s_pvc")

    unique: dict[tuple[str, str], RefItem] = {}
    for ref in refs:
        key = (ref.kind, ref.target)
        if key not in unique:
            unique[key] = ref
    return list(unique.values())


def _extract_braced_block(source: str, start_index: int) -> tuple[str, int]:
    opening = source.find("{", start_index)
    if opening == -1:
        return "", start_index
    depth = 0
    for idx in range(opening, len(source)):
        char = source[idx]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening + 1 : idx], idx + 1
    return source[opening + 1 :], len(source)


def _terraform_refs_from_text(source: str, line_offset: int = 1) -> list[RefItem]:
    refs: list[RefItem] = []
    for match in _TF_SOURCE_RE.finditer(source):
        value = match.group(1).strip()
        line = line_offset + source.count("\n", 0, match.start())
        if _looks_like_local_ref(value):
            refs.append(RefItem(value, "artifact", line))
        else:
            refs.append(RefItem(value, "tool", line))
    for match in _TF_FILE_CALL_RE.finditer(source):
        value = match.group(1).strip()
        line = line_offset + source.count("\n", 0, match.start())
        if _looks_like_local_ref(value):
            refs.append(RefItem(value, "artifact", line))

    for match in _TF_PROVIDER_LINE_RE.finditer(source):
        provider = match.group(1).strip()
        line = line_offset + source.count("\n", 0, match.start())
        refs.append(RefItem(f"provider.{provider}", "tf_provider", line))

    for match in _TF_DEPENDS_ON_RE.finditer(source):
        segment = match.group(1)
        line = line_offset + source.count("\n", 0, match.start())
        for dep_match in _TF_DEPENDS_ITEM_RE.finditer(segment):
            raw = (dep_match.group(1) or dep_match.group(2) or "").strip()
            if not raw:
                continue
            if raw.startswith("module."):
                refs.append(RefItem(raw, "tf_depends_on_module", line))
            elif raw.startswith("data."):
                refs.append(RefItem(raw, "tf_depends_on_data", line))
            elif raw.startswith("provider."):
                refs.append(RefItem(raw, "tf_depends_on_provider", line))
            else:
                prefix = raw.split(".", 1)[0]
                if prefix in _TF_REF_EXCLUDED_PREFIXES:
                    continue
                refs.append(RefItem(f"resource.{raw}", "tf_depends_on_resource", line))

    for match in _TF_ENTITY_REF_RE.finditer(source):
        raw = match.group(1).strip()
        line = line_offset + source.count("\n", 0, match.start())
        if raw.startswith("module."):
            refs.append(RefItem(raw, "tf_module", line))
            continue
        if raw.startswith("data."):
            refs.append(RefItem(raw, "tf_data", line))
            continue

        prefix = raw.split(".", 1)[0]
        if prefix in _TF_REF_EXCLUDED_PREFIXES:
            continue
        refs.append(RefItem(f"resource.{raw}", "tf_resource", line))

    unique: dict[tuple[str, str], RefItem] = {}
    for ref in refs:
        key = (ref.kind, ref.target)
        if key not in unique:
            unique[key] = ref
    return list(unique.values())


def _terraform_items(source: str, file_path: str) -> list[ConfigItem]:
    items: list[ConfigItem] = []
    for match in _TF_BLOCK_RE.finditer(source):
        block_type = match.group(1)
        first = match.group(2)
        second = match.group(3)
        if block_type in {"resource", "data"} and second:
            name = f"{block_type}.{first}.{second}"
        elif second:
            name = f"{block_type}.{second}"
        else:
            name = f"{block_type}.{first}"
        line = source.count("\n", 0, match.start()) + 1
        block_body, block_end_index = _extract_braced_block(source, match.start())
        end_line = source.count("\n", 0, block_end_index) + 1
        refs = _terraform_refs_from_text(block_body, line_offset=line)
        items.append(ConfigItem(name, "infrastructure", line, end_line, refs))
    if not items:
        refs = _terraform_refs_from_text(source, line_offset=1)
        items.append(ConfigItem(_config_item_name(file_path, "infrastructure"), "infrastructure", 1, source.count("\n") + 1, refs))
    return items


def _parse_config(source: str, file_path: str, suffix: str) -> tuple[str, list[str], list[Symbol], list[ConfigItem]]:
    lower_path = file_path.lower()
    kind = "workflow" if ".github/workflows/" in lower_path else "container" if Path(file_path).name.lower() in {"dockerfile", "docker-compose.yml", "compose.yml"} else "config"
    refs: list[RefItem] = []
    items: list[ConfigItem] = []
    if suffix in {".tf", ".tfvars", ".hcl"}:
        items = _terraform_items(source, file_path)
        return "terraform-parser", [], [], items

    if suffix in {".yml", ".yaml"}:
        refs = _config_refs_from_text(source)
        k8s_items = _k8s_items_from_yaml(source, file_path)
        if k8s_items:
            return "kubernetes-yaml-parser", [], [], k8s_items
    elif suffix == ".json":
        try:
            payload = json.loads(source)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, (dict, list)):
            refs = _config_refs_from_object(payload)
    elif suffix == ".toml":
        try:
            payload = tomllib.loads(source)
        except tomllib.TOMLDecodeError:
            payload = None
        if isinstance(payload, dict):
            refs = _config_refs_from_object(payload)
    elif Path(file_path).name.lower() == "dockerfile":
        refs = []
        for idx, line in enumerate(source.splitlines(), 1):
            stripped = line.strip()
            if stripped.upper().startswith("COPY ") or stripped.upper().startswith("ADD "):
                parts = stripped.split()
                for part in parts[1:-1]:
                    if _looks_like_local_ref(part):
                        refs.append(RefItem(part, "artifact", idx))
            elif stripped.upper().startswith("FROM "):
                image = stripped.split(maxsplit=1)[1] if len(stripped.split(maxsplit=1)) > 1 else ""
                if image:
                    refs.append(RefItem(image, "tool", idx))
            elif stripped.upper().startswith("RUN "):
                command = stripped[4:]
                for path_match in _CFG_LOCAL_REF_RE.finditer(command):
                    candidate = path_match.group("path")
                    if _looks_like_local_ref(candidate):
                        refs.append(RefItem(candidate, "artifact", idx))
    item = ConfigItem(_config_item_name(file_path, kind), kind, 1, source.count("\n") + 1, refs)
    return "config-parser", [], [], [item]


def _config_refs_from_object(value: object, line: int = 1) -> list[RefItem]:
    refs: list[RefItem] = []
    if isinstance(value, dict):
        for key, item in value.items():
            key_lower = str(key).lower()
            if isinstance(item, str):
                if key_lower == "uses":
                    refs.append(RefItem(item, "tool", line))
                elif key_lower in {"image", "service", "action"}:
                    refs.append(RefItem(item, "tool", line))
                elif key_lower in {"path", "file", "source", "include"} and _looks_like_local_ref(item):
                    refs.append(RefItem(item, "artifact", line))
                elif key_lower in {"build", "context", "dockerfile", "depends_on", "working_dir", "workdir"}:
                    if _looks_like_local_ref(item):
                        refs.append(RefItem(item, "artifact", line))
                elif key_lower in {"run", "command", "script"}:
                    appended_paths = False
                    for path_match in _CFG_LOCAL_REF_RE.finditer(item):
                        candidate = path_match.group("path")
                        if _looks_like_local_ref(candidate):
                            refs.append(RefItem(candidate, "artifact", line))
                            appended_paths = True
                    if not appended_paths:
                        refs.append(RefItem(item, "tool", line))
            elif key_lower == "with":
                refs.extend(_config_refs_from_object(item, line=line))
            else:
                refs.extend(_config_refs_from_object(item, line=line))
    elif isinstance(value, list):
        for item in value:
            refs.extend(_config_refs_from_object(item, line=line))
    return refs

def parse_files(root: str) -> Iterator[ParsedFile]:
    root_path = Path(root).resolve()
    for dirpath, dirs, files in os.walk(root_path):
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS]
        for filename in files:
            file_path = Path(dirpath, filename)
            suffix = file_path.suffix.lower()
            name = file_path.name.lower()
            if suffix not in SUPPORTED_SUFFIXES and name not in {"dockerfile", "docker-compose.yml", "compose.yml"}:
                continue
            try:
                source = file_path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            relative = file_path.relative_to(root_path).as_posix()
            try:
                if suffix == ".py":
                    extractor, imports, symbols = _parse_python(source)
                    config_items = []
                elif suffix in {".js", ".ts", ".tsx", ".jsx"}:
                    extractor, imports, symbols = _parse_js(source)
                    config_items = []
                elif suffix == ".sql":
                    extractor, imports, symbols = _parse_sql(source)
                    config_items = []
                elif suffix in {".sh", ".bash"}:
                    extractor, imports, symbols = _parse_shell(source)
                    config_items = []
                elif suffix in {".md", ".markdown"}:
                    extractor, imports, symbols = _parse_markdown(source)
                    config_items = []
                elif suffix in {".yml", ".yaml", ".json", ".toml", ".tf", ".tfvars", ".hcl"} or name in {"dockerfile", "docker-compose.yml", "compose.yml"}:
                    extractor, imports, symbols, config_items = _parse_config(source, relative, suffix)
                else:
                    extractor, imports, symbols, config_items = "unsupported", [], [], []
            except SyntaxError:
                extractor, imports, symbols, config_items = "syntax-error", [], [], []
            fingerprint = hashlib.sha256(source.encode("utf-8", errors="ignore")).hexdigest()
            yield ParsedFile(relative, file_path.suffix[1:] if file_path.suffix else file_path.name.lower(), extractor, fingerprint, source[:300], source.count("\n") + 1, imports, symbols, config_items)
