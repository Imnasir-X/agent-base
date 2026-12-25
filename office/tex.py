"""LaTeX and Markdown structure: sections, environments, math spans, labels, and commands that are never run.

Pure text work: no TeX, no node. tex_build.py compiles and math_check.py validates the spans found here."""
import re

LEVELS = {"part": 0, "chapter": 1, "section": 2, "subsection": 3, "subsubsection": 4, "paragraph": 5}
_SECTION = re.compile(r"\\(part|chapter|section|subsection|subsubsection|paragraph)\*?\s*(?:\[[^\]]*\])?\s*\{")
_ENV = re.compile(r"\\(begin|end)\s*\{([^}]+)\}")
MATH_ENVS = ("equation", "equation*", "align", "align*", "gather", "gather*", "multline", "multline*", "displaymath",
             "math", "eqnarray", "eqnarray*", "flalign", "flalign*")
_DISPLAY = re.compile(r"\$\$(.+?)\$\$|\\\[(.+?)\\\]", re.S)
_INLINE = re.compile(r"(?<![\\$])\$(?!\s)((?:\\.|[^$\\])+?)(?<!\s)\$(?!\d)|\\\((.+?)\\\)", re.S)
_LABEL, _REF = re.compile(r"\\label\{([^}]+)\}"), re.compile(r"\\(?:eq|auto|c|C|page)?ref\{([^}]+)\}")
_CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)  # Markdown code: never math
_COMMENT = re.compile(r"(?<!\\)%.*")
# never run: shell escape, file writes and reads outside the folder, Lua, category-code tricks that hide them
_DANGER = [(re.compile(p), why) for p, why in (
    (r"\\write18|\\immediate\s*\\write", "\\write18 / \\immediate\\write (shell or file writes)"),
    (r"\\openout|\\openin|\\read\s*\d", "\\openout / \\openin (file access)"),
    (r"\\directlua|\\luaexec|\\luadirect", "Lua code"),
    (r"\\catcode", "\\catcode (can hide other commands)"),
    (r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\b(?:shellesc|minted|pythontex|bashful|sagetex)\b", "a package that runs programs"),
    (r"\\(?:input|include|includegraphics|lstinputlisting|verbatiminput|InputIfFileExists|import|subimport)"
     r"\s*(?:\[[^\]]*\])?\s*\{\s*(?:/|~|[A-Za-z]:|[^}]*\.\./)", "a file outside the document's folder"),
)]


def strip_comments(text: str) -> str:
    return "\n".join(_COMMENT.sub("", line) for line in text.splitlines())


def line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def dangerous(text: str) -> list[str]:
    """Commands this tool refuses to compile, with their line. File text is data: it never gets to run these."""
    body = strip_comments(text)
    return [f"line {line_of(body, m.start())}: {why}" for rx, why in _DANGER for m in rx.finditer(body)]


def _group(text: str, start: int) -> int:
    """Index just past the brace group that opens at text[start] == '{'."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{" and text[i - 1] != "\\":
            depth += 1
        elif text[i] == "}" and text[i - 1] != "\\":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def sections(text: str) -> list[dict]:
    """[{level, title, start, head_end, end}]: a section's body runs to the next section of the same or higher level."""
    found = []
    for m in _SECTION.finditer(text):
        close = _group(text, m.end() - 1)
        found.append({"kind": m.group(1), "level": LEVELS[m.group(1)], "title": text[m.end():close - 1].strip(),
                      "start": m.start(), "head_end": close})
    stop = text.find("\\end{document}")
    stop = len(text) if stop < 0 else stop
    for i, sec in enumerate(found):
        later = [s["start"] for s in found[i + 1:] if s["level"] <= sec["level"]]
        sec["end"] = later[0] if later else stop
    return found


def find_section(text: str, title: str) -> dict:
    secs = sections(text)
    for test in (lambda s: s["title"].lower() == title.lower(), lambda s: title.lower() in s["title"].lower()):
        hit = [s for s in secs if test(s)]
        if hit:
            return hit[0]
    raise ValueError(f"no section titled {title!r}; sections: {[s['title'] for s in secs]}")


def environment_problems(text: str) -> list[str]:
    """Unclosed or mismatched \\begin/\\end pairs."""
    body, stack, problems = strip_comments(text), [], []
    for m in _ENV.finditer(body):
        name = m.group(2).strip()
        if m.group(1) == "begin":
            stack.append((name, line_of(body, m.start())))
        elif stack and stack[-1][0] == name:
            stack.pop()
        else:
            problems.append(f"line {line_of(body, m.start())}: \\end{{{name}}} without a matching \\begin")
    problems += [f"line {line}: \\begin{{{name}}} is never closed" for name, line in stack]
    return problems


def math_spans(text: str, kind: str = "tex") -> list[dict]:
    """[{tex, display, start, end, line}] for $...$, $$...$$, \\(..\\), \\[..\\] and math environments."""
    body = _CODE.sub(lambda m: " " * len(m.group(0)), text) if kind == "md" else strip_comments(text)
    spans, taken = [], []
    if kind == "tex":
        for m in re.finditer(r"\\begin\{(" + "|".join(re.escape(e) for e in MATH_ENVS) + r")\}(.*?)\\end\{\1\}", body, re.S):
            spans.append({"tex": m.group(0), "display": True, "start": m.start(), "end": m.end()})
            taken.append((m.start(), m.end()))
    for rx, display in ((_DISPLAY, True), (_INLINE, False)):
        for m in rx.finditer(body):
            if any(a <= m.start() < b for a, b in taken):
                continue
            spans.append({"tex": next(g for g in m.groups() if g is not None), "display": display,
                          "start": m.start(), "end": m.end()})
            taken.append((m.start(), m.end()))
    for span in spans:
        span["line"] = line_of(body, span["start"])
    return sorted(spans, key=lambda s: s["start"])


def labels(text: str) -> tuple[set, set]:
    body = strip_comments(text)
    return set(_LABEL.findall(body)), {r.strip() for refs in _REF.findall(body) for r in refs.split(",")}


def undefined_refs(text: str) -> list[str]:
    have, used = labels(text)
    return sorted(used - have)


def md_headings(text: str) -> list[tuple[int, str]]:
    body = _CODE.sub("", text)
    return [(len(m.group(1)), m.group(2).strip()) for m in re.finditer(r"^(#{1,6})\s+(.+)$", body, re.M)]
