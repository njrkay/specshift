"""A small YAML reader for API description files. Standard library only.

It covers the block style that OpenAPI and Swagger files are written in: nested mappings and
sequences, plain, single-quoted and double-quoted scalars, literal (|) and folded (>) block
scalars, one-line flow collections ([a, b], {a: 1}), comments, and a leading `---`. It does not
support anchors and aliases (&a, *a), tags, multiple documents or complex keys; for those it
raises YAMLError, and the caller asks for the file as JSON instead.

When PyYAML is installed, load() uses it instead.
"""

from __future__ import annotations

import json
import re

__all__ = ["load", "YAMLError"]


class YAMLError(ValueError):
    pass


_INT = re.compile(r"^[-+]?(0|[1-9][0-9_]*)$")
_FLOAT = re.compile(r"^[-+]?(\d[\d_]*)?\.\d+([eE][-+]?\d+)?$|^[-+]?\d[\d_]*([eE][-+]?\d+)$")


def load(text: str):
    try:
        import yaml  # type: ignore
    except ImportError:
        yaml = None
    if yaml is not None:
        try:
            return yaml.safe_load(text)
        except Exception as exc:  # noqa: BLE001
            raise YAMLError(str(exc)) from exc
    return _Parser(text).parse()


def _strip_comment(s: str) -> str:
    """Remove a trailing ` # comment` that is outside quotes."""
    out, q, i = [], None, 0
    while i < len(s):
        c = s[i]
        if q:
            out.append(c)
            if c == q:
                if q == "'" and i + 1 < len(s) and s[i + 1] == "'":
                    out.append("'")
                    i += 1
                else:
                    q = None
            elif c == "\\" and q == '"' and i + 1 < len(s):
                out.append(s[i + 1])
                i += 1
        else:
            if c == "#" and (i == 0 or s[i - 1] in " \t"):
                break
            if c in "'\"" and (not out or "".join(out).strip() == "" or out[-1] in " [{,:"):
                q = c
            out.append(c)
        i += 1
    return "".join(out).rstrip()


def _find_colon(s: str) -> int:
    """Index of the `:` that separates a mapping key from its value, or -1."""
    q, i, depth = None, 0, 0
    while i < len(s):
        c = s[i]
        if q:
            if c == q:
                if q == "'" and i + 1 < len(s) and s[i + 1] == "'":
                    i += 1
                else:
                    q = None
            elif c == "\\" and q == '"':
                i += 1
        elif c in "'\"" and i == 0:
            q = c
        elif c in "[{":
            depth += 1
        elif c in "]}":
            depth -= 1
        elif c == ":" and depth == 0 and (i + 1 == len(s) or s[i + 1] in " \t"):
            return i
        elif c == "#" and i > 0 and s[i - 1] in " \t":
            return -1
        i += 1
    return -1


_ESC = {"0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n", "v": "\v", "f": "\f",
        "r": "\r", "e": "\x1b", " ": " ", '"': '"', "/": "/", "\\": "\\", "N": "\x85", "_": "\xa0",
        "L": "\u2028", "P": "\u2029"}


def _dq_unescape(body: str) -> str:
    out, i = [], 0
    while i < len(body):
        c = body[i]
        if c != "\\" or i + 1 >= len(body):
            out.append(c)
            i += 1
            continue
        e = body[i + 1]
        width = {"x": 2, "u": 4, "U": 8}.get(e)
        if width:
            hexs = body[i + 2:i + 2 + width]
            try:
                out.append(chr(int(hexs, 16)))
            except ValueError as exc:
                raise YAMLError(f"bad escape \\{e}{hexs}") from exc
            i += 2 + width
            continue
        if e in _ESC:
            out.append(_ESC[e])
        else:
            raise YAMLError(f"bad escape \\{e}")
        i += 2
    return "".join(out)


def _scalar(s: str):
    s = s.strip()
    if s == "":
        return None
    if s[0] == '"':
        if len(s) < 2 or s[-1] != '"':
            raise YAMLError(f"unterminated string: {s[:40]}")
        return _dq_unescape(s[1:-1])
    if s[0] == "'":
        if len(s) < 2 or s[-1] != "'":
            raise YAMLError(f"unterminated string: {s[:40]}")
        return s[1:-1].replace("''", "'")
    if s[0] in "&*!":
        if s.startswith("!!str "):
            return s[6:]
        raise YAMLError("anchors, aliases and tags are not supported by the built-in reader; convert the file to JSON")
    if s[0] in "[{":
        return _Flow(s).parse()
    low = s.lower()
    if low in ("null", "~"):
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    if _INT.match(s):
        return int(s.replace("_", ""))
    if _FLOAT.match(s):
        try:
            return float(s.replace("_", ""))
        except ValueError:
            return s
    return s


class _Flow:
    def __init__(self, s: str):
        self.s, self.i = s, 0

    def parse(self):
        v = self.value()
        self.ws()
        if self.i != len(self.s):
            raise YAMLError(f"unexpected text after flow collection: {self.s[self.i:self.i + 20]}")
        return v

    def ws(self):
        while self.i < len(self.s) and self.s[self.i] in " \t\n":
            self.i += 1

    def value(self):
        self.ws()
        if self.i >= len(self.s):
            raise YAMLError("unterminated flow collection")
        c = self.s[self.i]
        if c == "[":
            self.i += 1
            out = []
            while True:
                self.ws()
                if self.s[self.i:self.i + 1] == "]":
                    self.i += 1
                    return out
                out.append(self.value())
                self.ws()
                if self.s[self.i:self.i + 1] == ",":
                    self.i += 1
        if c == "{":
            self.i += 1
            out = {}
            while True:
                self.ws()
                if self.s[self.i:self.i + 1] == "}":
                    self.i += 1
                    return out
                k = self.atom(stop=":,}")
                self.ws()
                v = None
                if self.s[self.i:self.i + 1] == ":":
                    self.i += 1
                    v = self.value()
                out[str(k)] = v
                self.ws()
                if self.s[self.i:self.i + 1] == ",":
                    self.i += 1
        return self.atom(stop=",]}")

    def atom(self, stop: str):
        self.ws()
        if self.i < len(self.s) and self.s[self.i] in "'\"":
            q = self.s[self.i]
            j = self.i + 1
            while j < len(self.s):
                if self.s[j] == "\\" and q == '"':
                    j += 2
                    continue
                if self.s[j] == q:
                    if q == "'" and self.s[j + 1:j + 2] == "'":
                        j += 2
                        continue
                    break
                j += 1
            tok = self.s[self.i:j + 1]
            self.i = j + 1
            return _scalar(tok)
        if self.i < len(self.s) and self.s[self.i] in "[{":
            return self.value()
        j = self.i
        while j < len(self.s) and self.s[j] not in stop:
            if self.s[j] == ":" and ":" in stop and (j + 1 == len(self.s) or self.s[j + 1] in " \t"):
                break
            j += 1
        tok = self.s[self.i:j]
        self.i = j
        return _scalar(tok)


class _Parser:
    def __init__(self, text: str):
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if text.startswith("\ufeff"):
            text = text[1:]
        self.lines = text.split("\n")
        self.pos = 0

    # -- helpers
    @staticmethod
    def indent(line: str) -> int:
        n = len(line) - len(line.lstrip(" "))
        if line[n:n + 1] == "\t":
            raise YAMLError("tabs are not allowed for indentation in YAML")
        return n

    def skip(self):
        while self.pos < len(self.lines):
            raw = self.lines[self.pos]
            s = raw.strip()
            if s == "" or s.startswith("#"):
                self.pos += 1
                continue
            if self.indent(raw) == 0 and (s == "---" or s.startswith("--- ") or s == "..."):
                if s.startswith("--- ") and s[4:].strip() and not s[4:].strip().startswith("#"):
                    self.lines[self.pos] = s[4:]
                    continue
                if s == "..." or (s.startswith("---") and self.pos > 0 and self._seen_content):
                    raise YAMLError("multiple YAML documents are not supported")
                self.pos += 1
                continue
            return
        return

    _seen_content = False

    def peek(self):
        self.skip()
        if self.pos >= len(self.lines):
            return None
        self._seen_content = True
        return self.lines[self.pos]

    # -- grammar
    def parse(self):
        line = self.peek()
        if line is None:
            return None
        v = self.node(self.indent(line))
        if self.peek() is not None:
            raise YAMLError(f"unexpected content at line {self.pos + 1}: {self.lines[self.pos].strip()[:40]}")
        return v

    def node(self, ind: int):
        line = self.peek()
        if line is None:
            return None
        body = line[ind:]
        if body == "-" or body.startswith("- "):
            return self.sequence(ind)
        if _find_colon(_strip_comment(body)) >= 0:
            return self.mapping(ind)
        # a lone scalar (possibly a multi-line flow collection or plain scalar)
        self.pos += 1
        text = _strip_comment(body)
        if text[:1] in "[{":
            text = self.complete_flow(text)
        return _scalar(text)

    def complete_flow(self, text: str) -> str:
        def balanced(t):
            depth, q = 0, None
            for ch in t:
                if q:
                    if ch == q:
                        q = None
                elif ch in "'\"":
                    q = ch
                elif ch in "[{":
                    depth += 1
                elif ch in "]}":
                    depth -= 1
            return depth <= 0
        while not balanced(text):
            if self.pos >= len(self.lines):
                raise YAMLError("unterminated flow collection")
            ln = self.lines[self.pos].strip()
            tail = len(text) - len(text.rstrip("\\"))
            text = text[:-1] + ln if tail % 2 == 1 else text + " " + ln
            self.pos += 1
        return text

    def value_after(self, rest: str, ind: int, inline_ind: int):
        """The value written after `key:` or `- `; `ind` is the indentation of the owning line."""
        rest = _strip_comment(rest)
        if rest == "":
            nxt = self.peek()
            if nxt is None:
                return None
            ni = self.indent(nxt)
            if ni > ind:
                return self.node(ni)
            if ni == ind and (nxt[ni:] == "-" or nxt[ni:].startswith("- ")) and inline_ind >= 0:
                return self.sequence(ni)
            return None
        if rest[0] in "|>":
            return self.block_scalar(rest, ind)
        if rest[0] in "[{":
            return _scalar(self.complete_flow(rest))
        if rest[0] in "'\"" and not self.closed_quote(rest):
            return _scalar(self.continue_quoted(rest, ind))
        return _scalar(self.continue_plain(rest, ind))

    @staticmethod
    def closed_quote(s: str) -> bool:
        q, i = s[0], 1
        while i < len(s):
            if s[i] == "\\" and q == '"':
                i += 2
                continue
            if s[i] == q:
                if q == "'" and s[i + 1:i + 2] == "'":
                    i += 2
                    continue
                return True
            i += 1
        return False

    def gather(self, ind: int) -> list:
        """Raw continuation lines indented deeper than `ind` (blank lines kept as '')."""
        out = []
        while self.pos < len(self.lines):
            raw = self.lines[self.pos]
            if raw.strip() == "":
                out.append("")
                self.pos += 1
                continue
            if len(raw) - len(raw.lstrip(" ")) <= ind:
                break
            out.append(raw.strip())
            self.pos += 1
        while out and out[-1] == "":
            out.pop()
            self.pos -= 1
        return out

    @staticmethod
    def fold(first: str, more: list) -> str:
        text, pending_nl = first, 0
        for ln in more:
            if ln == "":
                pending_nl += 1
                continue
            text += ("\n" * pending_nl) if pending_nl else " "
            pending_nl = 0
            text += ln
        return text

    def continue_plain(self, rest: str, ind: int) -> str:
        if rest[0] in "|>":
            return rest
        save = self.pos
        more = []
        while self.pos < len(self.lines):
            raw = self.lines[self.pos]
            st = raw.strip()
            if st == "":
                more.append("")
                self.pos += 1
                continue
            if len(raw) - len(raw.lstrip(" ")) <= ind or st.startswith("#") or _find_colon(st) >= 0 \
                    or st.startswith("- "):
                break
            more.append(_strip_comment(st))
            self.pos += 1
        while more and more[-1] == "":
            more.pop()
            self.pos -= 1
        if not more:
            self.pos = save
            return rest
        return self.fold(rest, more)

    def continue_quoted(self, rest: str, ind: int) -> str:
        """A quoted scalar that runs over several lines: line breaks fold to spaces, blank lines to
        newlines, and in double quotes a backslash at the end of a line joins without a space."""
        text, pending_nl = rest, 0
        while not self.closed_quote(text):
            if self.pos >= len(self.lines):
                raise YAMLError("unterminated quoted string")
            ln = self.lines[self.pos].strip()
            self.pos += 1
            if ln == "":
                pending_nl += 1
                continue
            tail = len(text) - len(text.rstrip("\\"))
            if rest[0] == '"' and tail % 2 == 1 and not pending_nl:
                text = text[:-1] + ln
            else:
                text += ("\n" * pending_nl) if pending_nl else " "
                text += ln
            pending_nl = 0
        return text

    def block_scalar(self, header: str, ind: int) -> str:
        style = header[0]
        chomp = "clip"
        if "-" in header:
            chomp = "strip"
        elif "+" in header:
            chomp = "keep"
        explicit = re.search(r"[1-9]", header)
        lines, block_ind = [], None
        if explicit:
            block_ind = ind + int(explicit.group(0))
        while self.pos < len(self.lines):
            raw = self.lines[self.pos]
            if raw.strip() == "":
                lines.append("")
                self.pos += 1
                continue
            li = len(raw) - len(raw.lstrip(" "))
            if block_ind is None:
                if li <= ind:
                    break
                block_ind = li
            if li < block_ind:
                break
            lines.append(raw[block_ind:])
            self.pos += 1
        trail = 0
        while lines and lines[-1] == "":
            lines.pop()
            trail += 1
        if style == "|":
            text = "\n".join(lines)
        else:
            text, prev_blank, prev_more = "", True, False
            for ln in lines:
                more = ln.startswith(" ")
                if ln == "":
                    text += "\n"
                    prev_blank = True
                    continue
                if not text or prev_blank:
                    text += ln
                elif more or prev_more:
                    text += "\n" + ln
                else:
                    text += " " + ln
                prev_blank, prev_more = False, more
        if chomp == "strip":
            return text
        if chomp == "keep":
            return text + "\n" * (trail + 1) if lines else "\n" * trail
        return text + "\n" if lines else ""

    def mapping(self, ind: int) -> dict:
        out: dict = {}
        while True:
            line = self.peek()
            if line is None or self.indent(line) != ind:
                break
            body = _strip_comment(line[ind:])
            if body == "-" or body.startswith("- "):
                break
            ci = _find_colon(body)
            if ci < 0:
                raise YAMLError(f"expected `key: value` at line {self.pos + 1}: {body[:40]}")
            key = body[:ci].strip()
            if key.startswith("? "):
                raise YAMLError("complex mapping keys are not supported")
            if key[:1] in "&*!":
                raise YAMLError("anchors, aliases and tags are not supported by the built-in reader; convert the file to JSON")
            k = _scalar(key)
            k = "" if k is None else (str(k).lower() if isinstance(k, bool) else str(k))
            self.pos += 1
            out[k] = self.value_after(body[ci + 1:].strip(), ind, ind)
        return out

    def sequence(self, ind: int) -> list:
        out = []
        while True:
            line = self.peek()
            if line is None or self.indent(line) != ind:
                break
            body = line[ind:]
            if not (body == "-" or body.startswith("- ")):
                break
            rest = body[1:]
            pad = len(rest) - len(rest.lstrip(" "))
            rest_s = rest.strip()
            item_ind = ind + 1 + pad
            if rest_s == "" or rest_s.startswith("#"):
                self.pos += 1
                out.append(self.value_after("", ind, -1))
                continue
            stripped = _strip_comment(rest_s)
            if stripped.startswith("- ") or stripped == "-" or (
                    _find_colon(stripped) >= 0 and stripped[0] not in "[{\"'|>"
            ) or (stripped[0] in "\"'" and _find_colon(stripped) >= 0):
                # the item is a nested block that starts on this line: re-indent it in place
                self.lines[self.pos] = " " * item_ind + rest_s
                out.append(self.node(item_ind))
                continue
            self.pos += 1
            out.append(self.value_after(rest_s, ind, -1))
        return out
