"""Safe reader for World of Warcraft SavedVariables files.

SavedVariables are Lua source, but WoW only ever writes a tiny subset:

    Name = <value>
    <value> := nil | true | false | number | "string" | { fields }
    field   := [<value>] = <value> | name = <value> | <value>

This module parses exactly that subset with a hand-written tokenizer and recursive descent parser.
No Lua is executed: anything else (function calls, operators, identifiers as values, ...) is a ParseError.
"""
from __future__ import annotations

import math
import re

__all__ = ["ParseError", "loads", "load", "as_list"]

MAX_DEPTH = 64


class ParseError(ValueError):
    pass


_ESC = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v",
        "\\": "\\", '"': '"', "'": "'", "\n": "\n"}
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUM = re.compile(r"0[xX][0-9A-Fa-f]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_WORDS = {"nil": None, "true": True, "false": False}


class _Parser:
    def __init__(self, text: str):
        self.s = text
        self.i = 0
        self.n = len(text)

    # ------------------------------------------------------------ lexing helpers
    def err(self, msg: str) -> ParseError:
        line = self.s.count("\n", 0, self.i) + 1
        return ParseError(f"line {line}: {msg}")

    def skip(self) -> None:
        s, n = self.s, self.n
        while self.i < n:
            c = s[self.i]
            if c in " \t\r\n﻿":
                self.i += 1
            elif s.startswith("--", self.i):
                self.i += 2
                m = re.compile(r"\[(=*)\[").match(s, self.i)
                if m:
                    close = "]" + m.group(1) + "]"
                    end = s.find(close, m.end())
                    if end < 0:
                        raise self.err("unfinished long comment")
                    self.i = end + len(close)
                else:
                    end = s.find("\n", self.i)
                    self.i = n if end < 0 else end + 1
            else:
                break

    def peek(self) -> str:
        self.skip()
        return self.s[self.i] if self.i < self.n else ""

    def expect(self, ch: str) -> None:
        if self.peek() != ch:
            raise self.err(f"expected {ch!r}")
        self.i += 1

    # ------------------------------------------------------------ values
    def string(self) -> str:
        # Lua strings are bytes: collect bytes (escapes like \226\156\147 are UTF-8 pieces), decode once.
        q = self.s[self.i]
        self.i += 1
        out = bytearray()
        s, n = self.s, self.n
        while True:
            if self.i >= n:
                raise self.err("unfinished string")
            c = s[self.i]
            if c == q:
                self.i += 1
                return out.decode("utf-8", errors="replace")
            if c == "\n":
                raise self.err("newline in string")
            if c == "\\":
                self.i += 1
                if self.i >= n:
                    raise self.err("unfinished escape")
                e = s[self.i]
                if e in _ESC:
                    out += _ESC[e].encode()
                    self.i += 1
                elif e.isdigit():
                    m = re.compile(r"\d{1,3}").match(s, self.i)
                    code = int(m.group(0))
                    if code > 255:
                        raise self.err("bad decimal escape")
                    out.append(code)
                    self.i = m.end()
                elif e == "x":
                    m = re.compile(r"[0-9A-Fa-f]{2}").match(s, self.i + 1)
                    if not m:
                        raise self.err("bad hex escape")
                    out.append(int(m.group(0), 16))
                    self.i = m.end()
                else:
                    raise self.err(f"bad escape \\{e}")
            else:
                out += c.encode("utf-8", errors="replace")
                self.i += 1

    def long_string(self) -> str:
        m = re.compile(r"\[(=*)\[").match(self.s, self.i)
        close = "]" + m.group(1) + "]"
        start = m.end()
        if self.s.startswith("\r\n", start):
            start += 2
        elif self.s.startswith("\n", start):
            start += 1
        end = self.s.find(close, start)
        if end < 0:
            raise self.err("unfinished long string")
        self.i = end + len(close)
        return self.s[start:end]

    def number(self, neg: bool):
        m = _NUM.match(self.s, self.i)
        if not m:
            raise self.err("bad number")
        t = m.group(0)
        self.i = m.end()
        if t[:2].lower() == "0x":
            v = int(t, 16)
        elif re.fullmatch(r"\d+", t):
            v = int(t)
        else:
            v = float(t)
        return -v if neg else v

    def value(self, depth: int):
        if depth > MAX_DEPTH:
            raise self.err("tables nested too deep")
        c = self.peek()
        if c == "{":
            return self.table(depth + 1)
        if not c:
            raise self.err("unexpected end of file")
        if c in "\"'":
            return self.string()
        if c == "[" and re.compile(r"\[=*\[").match(self.s, self.i):
            return self.long_string()
        neg = False
        if c == "-":
            neg = True
            self.i += 1
            c = self.peek()
        if c.isdigit() or (c == "." and self.i + 1 < self.n and self.s[self.i + 1].isdigit()):
            return self.number(neg)
        m = _NAME.match(self.s, self.i)
        if m:
            w = m.group(0)
            # WoW can write non-finite numbers this way.
            if w in ("inf", "nan") or (neg and w in ("inf", "nan")):
                self.i = m.end()
                v = math.inf if w == "inf" else math.nan
                return -v if neg else v
            if not neg and w in _WORDS:
                self.i = m.end()
                return _WORDS[w]
            raise self.err(f"unexpected name {w!r} (only plain data is allowed)")
        raise self.err(f"unexpected {c!r}" if c else "unexpected end of file")

    def table(self, depth: int) -> dict:
        self.expect("{")
        out: dict = {}
        idx = 1
        while True:
            c = self.peek()
            if not c:
                raise self.err("unfinished table")
            if c == "}":
                self.i += 1
                return out
            if c == "[" and not re.compile(r"\[=*\[").match(self.s, self.i):
                self.i += 1
                k = self.value(depth)
                self.expect("]")
                self.expect("=")
                v = self.value(depth)
                if k is None:
                    raise self.err("nil table key")
                if isinstance(k, float) and k.is_integer():
                    k = int(k)
                if v is not None:
                    out[k] = v
            else:
                m = _NAME.match(self.s, self.i)
                save = self.i
                if m and m.group(0) not in _WORDS and m.group(0) not in ("inf", "nan"):
                    self.i = m.end()
                    if self.peek() == "=":
                        self.i += 1
                        v = self.value(depth)
                        if v is not None:
                            out[m.group(0)] = v
                    else:
                        self.i = save
                        raise self.err(f"unexpected name {m.group(0)!r}")
                else:
                    v = self.value(depth)
                    if v is not None:
                        out[idx] = v
                    idx += 1
            c = self.peek()
            if c and c in ",;":
                self.i += 1
            elif c != "}":
                raise self.err("expected ',' or '}'")

    # ------------------------------------------------------------ chunk
    def chunk(self) -> dict:
        out: dict = {}
        while True:
            c = self.peek()
            if not c:
                return out
            m = _NAME.match(self.s, self.i)
            if not m or m.group(0) in _WORDS:
                raise self.err("expected a variable name")
            self.i = m.end()
            self.expect("=")
            out[m.group(0)] = self.value(0)
            if self.peek() == ";":
                self.i += 1


def loads(text: str) -> dict:
    """Parse SavedVariables text into {global name: value}. Lua tables become dicts."""
    if text.startswith("﻿"):
        text = text[1:]
    return _Parser(text).chunk()


def load(path: str) -> dict:
    with open(path, "rb") as f:
        raw = f.read()
    # WoW writes UTF-8; never fail on a stray byte.
    return loads(raw.decode("utf-8", errors="replace"))


def as_list(t) -> list:
    """A Lua array (keys 1..n) as a Python list; any other table's values in key order; non-tables -> []."""
    if isinstance(t, list):
        return t
    if not isinstance(t, dict):
        return []
    keys = list(t.keys())
    if keys and all(isinstance(k, int) for k in keys):
        return [t[k] for k in sorted(keys)]
    return list(t.values())
