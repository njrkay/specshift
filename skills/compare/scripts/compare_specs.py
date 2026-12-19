#!/usr/bin/env python3
"""Specshift: find breaking changes between two versions of an OpenAPI (3.0, 3.1) or Swagger 2.0
API description.

    python3 compare_specs.py OLD NEW [--format text|json] [--exit-code] [--include-info]

OLD and NEW are JSON or YAML files. Standard library only (PyYAML is used when installed, else
the bundled reader in miniyaml.py); no network access. External $refs are not fetched.

Verdicts: BREAKING (a client written against OLD can fail against NEW), RISKY (changes that
break some clients: new enum values in responses, a changed operationId, a new success status),
COMPATIBLE. With --exit-code: 2 BREAKING, 1 RISKY, 0 COMPATIBLE, 3 unreadable input.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import miniyaml  # noqa: E402

METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
SEV_ORDER = {"breaking": 0, "risky": 1, "info": 2}
MAX_DEPTH = 40


class SpecError(Exception):
    pass


# ---------------------------------------------------------------- loading
def load_spec(path: str) -> dict:
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
    except OSError as exc:
        raise SpecError(f"cannot read {path}: {exc}") from exc
    stripped = text.lstrip()
    try:
        if stripped[:1] in "{[":
            doc = json.loads(text)
        else:
            doc = miniyaml.load(text)
    except (ValueError, miniyaml.YAMLError) as exc:
        raise SpecError(f"{path} is not valid JSON or YAML: {exc}") from exc
    if not isinstance(doc, dict):
        raise SpecError(f"{path} is not an API description (top level is not a mapping)")
    if not (str(doc.get("openapi", "")).startswith("3") or str(doc.get("swagger", "")).startswith("2")):
        raise SpecError(f"{path} has neither `openapi: 3.x` nor `swagger: 2.0` at the top level")
    return doc


# ---------------------------------------------------------------- $ref resolution
class Resolver:
    def __init__(self, root: dict):
        self.root = root
        self.unresolved: set[str] = set()

    def lookup(self, ref: str):
        if not ref.startswith("#"):
            self.unresolved.add(ref)
            return None
        node = self.root
        for part in ref[1:].split("/")[1:]:
            part = part.replace("~1", "/").replace("~0", "~")
            part = re.sub(r"%([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), part)
            if isinstance(node, dict) and part in node:
                node = node[part]
            elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
                node = node[int(part)]
            else:
                self.unresolved.add(ref)
                return None
        return node

    def deref(self, node, depth=0):
        """Follow $ref chains. Sibling keys next to $ref (3.1) override the target's."""
        seen = 0
        while isinstance(node, dict) and isinstance(node.get("$ref"), str) and seen < 20:
            target = self.lookup(node["$ref"])
            if target is None:
                return {"x-specshift-unresolved": node["$ref"]}
            extra = {k: v for k, v in node.items() if k != "$ref"}
            node = {**target, **extra} if extra and isinstance(target, dict) else target
            seen += 1
        return node


# ---------------------------------------------------------------- normalising the two formats
def norm_path(p: str) -> str:
    return re.sub(r"\{[^}]*\}", "{}", p.rstrip("/") or "/")


def param_schema_v2(p: dict) -> dict:
    keys = ("type", "format", "items", "enum", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
            "minLength", "maxLength", "pattern", "minItems", "maxItems", "default", "multipleOf")
    return {k: p[k] for k in keys if k in p}


V2_COLLECTION = {"csv": "form", "multi": "form", "ssv": "spaceDelimited", "pipes": "pipeDelimited", "tsv": "tsv"}


def param_style(p: dict, loc: str, v2: bool, schema) -> tuple | None:
    """How the client serialises the parameter: (style, explode), with explode None where it makes no
    difference (single values). Swagger 2.0 collectionFormat is mapped onto the 3.x styles."""
    if not v2 and "content" in p and "schema" not in p:
        return None
    t = (schema.get("type") if isinstance(schema, dict) else None) or p.get("type")
    multi = t in ("array", "object") or (isinstance(t, list) and bool({"array", "object"} & set(t)))
    if v2:
        cf = p.get("collectionFormat", "csv") if t == "array" else None
        if loc == "query":
            style = V2_COLLECTION.get(cf, cf) if cf else "form"
        else:
            style = "simple" if cf in (None, "csv") else cf
        return (style, (cf == "multi") if multi else None)
    style = p.get("style") or ("form" if loc in ("query", "cookie") else "simple")
    explode = p.get("explode", style == "form")
    return (style, bool(explode) if multi else None)


def operations(spec: dict, r: Resolver) -> dict:
    """{'GET /users/{}': op} with parameters, body, responses and security normalised."""
    out = {}
    v2 = str(spec.get("swagger", "")).startswith("2")
    root_security = spec.get("security")
    consumes_root = spec.get("consumes") or ["application/json"]
    produces_root = spec.get("produces") or ["application/json"]
    paths = spec.get("paths") or {}
    if not isinstance(paths, dict):
        return out
    for path, item in paths.items():
        item = r.deref(item)
        if not isinstance(item, dict):
            continue
        shared = item.get("parameters") or []
        template = re.findall(r"\{([^}]*)\}", path)   # path parameters are matched by position
        for method in METHODS:
            op = r.deref(item.get(method))
            if not isinstance(op, dict):
                continue
            params: dict = {}
            body = None
            form: dict = {}
            form_required: list = []
            for p in list(shared) + list(op.get("parameters") or []):
                p = r.deref(p)
                if not isinstance(p, dict) or "name" not in p or "in" not in p:
                    continue
                loc = p["in"]
                if v2 and loc == "body":
                    body = {"required": bool(p.get("required")),
                            "content": {ct: {"schema": p.get("schema") or {}}
                                        for ct in (op.get("consumes") or consumes_root)}}
                    continue
                if v2 and loc == "formData":
                    form[p["name"]] = param_schema_v2(p)
                    if p.get("required"):
                        form_required.append(p["name"])
                    continue
                name = p["name"].lower() if loc == "header" else p["name"]
                if loc == "path" and p["name"] in template:
                    name = "{%d}" % template.index(p["name"])
                schema = p.get("schema")
                if schema is None and isinstance(p.get("content"), dict) and p["content"]:
                    schema = next(iter(p["content"].values())).get("schema")
                if schema is None:
                    schema = param_schema_v2(p)
                params[(loc, name)] = {"name": p["name"], "in": loc, "required": bool(p.get("required")) or loc == "path",
                                       "schema": schema or {}, "deprecated": bool(p.get("deprecated")),
                                       "style": param_style(p, loc, v2, r.deref(schema or {}))}
            if form:
                cts = [c for c in (op.get("consumes") or consumes_root)
                       if "form" in c] or ["application/x-www-form-urlencoded"]
                body = {"required": bool(form_required),
                        "content": {ct: {"schema": {"type": "object", "properties": form, "required": form_required}}
                                    for ct in cts}}
            if not v2 and op.get("requestBody") is not None:
                rb = r.deref(op["requestBody"])
                if isinstance(rb, dict):
                    body = {"required": bool(rb.get("required")), "content": rb.get("content") or {}}
            responses = {}
            for code, resp in (op.get("responses") or {}).items():
                resp = r.deref(resp)
                if not isinstance(resp, dict):
                    continue
                if v2:
                    content = {}
                    if resp.get("schema") is not None:
                        content = {ct: {"schema": resp["schema"]} for ct in (op.get("produces") or produces_root)}
                else:
                    content = resp.get("content") or {}
                headers = {}
                for hn, h in (resp.get("headers") or {}).items():
                    h = r.deref(h)
                    if isinstance(h, dict):
                        headers[hn.lower()] = {"schema": h.get("schema") or param_schema_v2(h),
                                               "required": h.get("required") is True}
                responses[str(code).upper()] = {"content": content, "headers": headers}
            sec = op.get("security", root_security)
            out[f"{method.upper()} {norm_path(path)}"] = {
                "path": path, "method": method.upper(), "params": params, "body": body, "responses": responses,
                "security": sec if isinstance(sec, list) else None, "operationId": op.get("operationId"),
                "deprecated": bool(op.get("deprecated")),
            }
    return out


# ---------------------------------------------------------------- findings
class Findings:
    def __init__(self):
        self.items: list[dict] = []

    def add(self, severity, rule, where, message, fix=None):
        self.items.append({"severity": severity, "rule": rule, "where": where, "message": message,
                           **({"fix": fix} if fix else {})})


# ---------------------------------------------------------------- schema comparison
def types_of(s: dict) -> set:
    t = s.get("type")
    if isinstance(t, list):
        types = set(t)
    elif isinstance(t, str):
        types = {t}
    else:
        types = set()
        if "properties" in s or "additionalProperties" in s:
            types.add("object")
        if "items" in s:
            types.add("array")
    if s.get("nullable") is True or s.get("x-nullable") is True:   # 3.0, and the common Swagger 2.0 extension
        types.add("null")
    if "enum" in s and isinstance(s["enum"], list) and None in s["enum"]:
        types.add("null")
    return types


def widen(types: set) -> set:
    return types | ({"integer"} if "number" in types else set())


def merge_allof(s: dict, r: Resolver, depth=0) -> dict:
    """Fold allOf parts into one schema: properties and required lists are combined."""
    s = r.deref(s)
    if not isinstance(s, dict):
        return {}
    if "allOf" not in s or depth > 10:
        return s
    merged = {k: v for k, v in s.items() if k != "allOf"}
    props = dict(merged.get("properties") or {})
    req = list(merged.get("required") or [])
    for part in s.get("allOf") or []:
        part = merge_allof(part, r, depth + 1)
        if not isinstance(part, dict):
            continue
        for k, v in part.items():
            if k == "properties":
                props.update(v or {})
            elif k == "required":
                req.extend(x for x in (v or []) if x not in req)
            elif k not in merged:
                merged[k] = v
    if props:
        merged["properties"] = props
    if req:
        merged["required"] = req
    if "type" not in merged and props:
        merged["type"] = "object"
    return merged


class SchemaDiff:
    def __init__(self, ro: Resolver, rn: Resolver, findings: Findings):
        self.ro, self.rn, self.f = ro, rn, findings
        self.active: set = set()
        self.done: dict = {}
        self.keep: list = []

    def compare(self, old, new, where: str, direction: str, depth: int = 0):
        """direction 'request': the client sends it (narrowing breaks); 'response': the server sends it
        (removing or widening breaks)."""
        if depth > MAX_DEPTH:
            return
        old = self.ro.deref(old if old is not None else {})
        new = self.rn.deref(new if new is not None else {})
        if not isinstance(old, dict) or not isinstance(new, dict):
            return
        key = (id(old), id(new), direction)
        if key in self.active:   # a recursive type: already being compared further up
            return
        if key in self.done:     # a shared schema compared before: report it here too
            prefix, items = self.done[key]
            for i in items:
                self.f.items.append({**i, "where": where + i["where"][len(prefix):]})
            return
        self.active.add(key)
        self.keep.append((old, new))   # keep the objects alive so their ids stay unique
        start = len(self.f.items)
        try:
            self._compare(old, new, where, direction, depth)
        finally:
            self.active.discard(key)
        self.done[key] = (where, self.f.items[start:])

    def _compare(self, old, new, where, direction, depth):
        old, new = merge_allof(old, self.ro), merge_allof(new, self.rn)
        for s, label in ((old, "old"), (new, "new")):
            if "x-specshift-unresolved" in s:
                self.f.add("info", "REF-UNRESOLVED", where,
                           f"the {label} spec refers to {s['x-specshift-unresolved']}, which could not be resolved; "
                           "that part was not compared")
                return
        req = direction == "request"
        to, tn = types_of(old), types_of(new)
        if req and not to and tn - {"null"} and not any(k in old for k in ("enum", "const", "oneOf", "anyOf", "not")):
            self.f.add("breaking", "REQ-TYPE-CHANGED", where,
                       f"accepted any type and is now limited to {fmt_types(tn)}; clients sending other types are rejected")
        if to and tn:
            if req and not (to - {"null"}) <= widen(tn):
                self.f.add("breaking", "REQ-TYPE-CHANGED", where,
                           f"accepted type changed from {fmt_types(to)} to {fmt_types(tn)}; clients sending the old type are rejected",
                           "accept both types (oneOf) for a deprecation period, or version the endpoint")
            if not req and not (tn - {"null"}) <= widen(to):
                self.f.add("breaking", "RESP-TYPE-CHANGED", where,
                           f"returned type changed from {fmt_types(to)} to {fmt_types(tn)}; clients parsing the old type fail",
                           "add a new field with the new type and keep the old one until clients move")
            if req and "null" in to and "null" not in tn:
                self.f.add("breaking", "REQ-NULL-REMOVED", where, "null is no longer accepted",
                           "keep accepting null and treat it as absent")
            if not req and "null" in tn and "null" not in to:
                self.f.add("breaking", "RESP-NULLABLE-ADDED", where,
                           "can now be null; clients that do not expect null fail",
                           "return the field only when it has a value, or keep a non-null default")
        self.enum(old, new, where, req)
        self.constraints(old, new, where, req)
        if "object" in (to | tn) or "properties" in old or "properties" in new:
            self.objects(old, new, where, direction, depth)
        self.discriminator(old, new, where, req)
        if "items" in old or "items" in new:
            self.compare(old.get("items"), new.get("items"), where + "[]", direction, depth + 1)
        for comb in ("oneOf", "anyOf"):
            o, n = old.get(comb) or [], new.get(comb) or []
            if not o and not n:
                continue
            if req and len(n) < len(o):
                self.f.add("breaking", "REQ-VARIANT-REMOVED", where,
                           f"{comb} lost {len(o) - len(n)} alternative(s); requests using them are rejected")
            if not req and len(n) > len(o) and o:
                self.f.add("risky", "RESP-VARIANT-ADDED", where,
                           f"{comb} gained {len(n) - len(o)} alternative(s); clients that switch on the known shapes may not handle them")
            for i in range(min(len(o), len(n))):
                self.compare(o[i], n[i], f"{where}<{comb}[{i}]>", direction, depth + 1)

    def discriminator(self, old, new, where, req):
        do, dn = old.get("discriminator"), new.get("discriminator")
        if not isinstance(do, dict):
            return
        dn = dn if isinstance(dn, dict) else {}
        po, pn = do.get("propertyName"), dn.get("propertyName")
        if po and pn and po != pn or (po and not pn and not req):
            self.f.add("breaking", "DISCRIMINATOR-CHANGED", where,
                       f"discriminator property changed from {po} to {pn or 'none'}; clients pick the wrong type or none")
            return
        mo, mn = do.get("mapping") or {}, dn.get("mapping") or {}
        if not (isinstance(mo, dict) and isinstance(mn, dict) and mo and mn):
            return
        if req and set(mo) - set(mn):
            self.f.add("breaking", "DISCRIMINATOR-VALUE-REMOVED", where,
                       f"discriminator no longer accepts {short_list(sorted(set(mo) - set(mn)))}")
        if not req and set(mn) - set(mo):
            self.f.add("risky", "DISCRIMINATOR-VALUE-ADDED", where,
                       f"can now return the subtypes {short_list(sorted(set(mn) - set(mo)))}; clients that only know the old ones fail")

    def enum(self, old, new, where, req):
        eo, en = old.get("enum"), new.get("enum")
        if not isinstance(eo, list) and "const" in old:
            eo = [old["const"]]
        if not isinstance(en, list) and "const" in new:
            en = [new["const"]]
        if not isinstance(eo, list) and not isinstance(en, list):
            return
        so = {json.dumps(x, sort_keys=True) for x in eo} if isinstance(eo, list) else None
        sn = {json.dumps(x, sort_keys=True) for x in en} if isinstance(en, list) else None
        if req:
            if sn is not None and so is None:
                self.f.add("breaking", "REQ-ENUM-ADDED", where, f"now limited to {short_list(en)}; other values are rejected")
            elif so is not None and sn is not None and so - sn:
                self.f.add("breaking", "REQ-ENUM-VALUE-REMOVED", where,
                           f"no longer accepts {short_list(sorted(so - sn))}",
                           "keep accepting the old values and map them to the new ones")
        else:
            if so is not None and sn is None:
                self.f.add("risky", "RESP-ENUM-REMOVED", where, "is no longer limited to a fixed set of values")
            elif so is not None and sn is not None and sn - so:
                self.f.add("risky", "RESP-ENUM-VALUE-ADDED", where,
                           f"can now return {short_list(sorted(sn - so))}; clients with an exhaustive switch or strict enum parsing fail",
                           "announce new values ahead of time, and document that clients must tolerate unknown values")

    def constraints(self, old, new, where, req):
        def num(s, k):
            v = s.get(k)
            return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

        def bound(s, side):
            """The effective (value, exclusive) bound: 3.0 and Swagger 2.0 spell an exclusive bound as
            minimum + exclusiveMinimum: true, 3.1 as exclusiveMinimum: <number>."""
            k, xk = ("minimum", "exclusiveMinimum") if side == "min" else ("maximum", "exclusiveMaximum")
            v, x = num(s, k), s.get(xk)
            best = (v, x is True) if v is not None else None
            if num(s, xk) is not None and (best is None or tighter((x, True), best, side)):
                best = (x, True)
            return best

        def tighter(a, b, side):
            if a[0] != b[0]:
                return a[0] > b[0] if side == "min" else a[0] < b[0]
            return a[1] and not b[1]

        def show(b, side):
            if b is None:
                return "unset"
            return ("> " if side == "min" else "< ") + str(b[0]) if b[1] else str(b[0])

        for side in ("min", "max"):
            bo, bn = bound(old, side), bound(new, side)
            name = "minimum" if side == "min" else "maximum"
            if req and bn is not None and (bo is None or tighter(bn, bo, side)):
                self.f.add("breaking", "REQ-CONSTRAINT-TIGHTENED", where,
                           f"{name} tightened from {show(bo, side)} to {show(bn, side)}; values that were valid are now rejected")
            if not req and bo is not None and (bn is None or tighter(bo, bn, side)):
                self.f.add("risky", "RESP-CONSTRAINT-WIDENED", where,
                           f"{name} widened from {show(bo, side)} to {show(bn, side)}; clients that validate responses may reject new values")
        checks = (("maxLength", "lower"), ("maxItems", "lower"), ("maxProperties", "lower"),
                  ("minLength", "higher"), ("minItems", "higher"), ("minProperties", "higher"))
        for k, bad in checks:
            vo, vn = num(old, k), num(new, k)
            tight = lambda a, b: (a < b) if bad == "lower" else (a > b)  # noqa: E731
            if req and vn is not None and (vo is None or tight(vn, vo)):
                was = "unset" if vo is None else vo
                self.f.add("breaking", "REQ-CONSTRAINT-TIGHTENED", where,
                           f"{k} tightened from {was} to {vn}; values that were valid are now rejected")
            if not req and vo is not None and (vn is None or tight(vo, vn)):
                self.f.add("risky", "RESP-CONSTRAINT-WIDENED", where,
                           f"{k} widened from {vo} to {'unset' if vn is None else vn}; clients that validate responses or "
                           "size buffers by it may fail")
        fo, fn = old.get("format"), new.get("format")
        if req and fn and fn != fo:
            self.f.add("risky", "REQ-FORMAT-CHANGED", where, f"format changed from {fo or 'none'} to {fn}")
        if not req and fo and fn != fo:
            self.f.add("risky", "RESP-FORMAT-CHANGED", where,
                       f"format changed from {fo} to {fn or 'none'}; clients parsing the old format may fail")
        if not req:
            return
        po, pn = old.get("pattern"), new.get("pattern")
        if pn and pn != po:
            self.f.add("breaking" if not po else "risky", "REQ-PATTERN-CHANGED", where,
                       f"pattern {'added' if not po else 'changed'}: {pn}; values that matched before may be rejected")
        mo, mn = num(old, "multipleOf"), num(new, "multipleOf")
        if mn and (mo is None or abs(mo / mn - round(mo / mn)) > 1e-9):
            self.f.add("breaking", "REQ-CONSTRAINT-TIGHTENED", where,
                       f"multipleOf changed from {mo if mo is not None else 'unset'} to {mn}; values that were valid are now rejected")
        if "default" in old and old.get("default") != new.get("default"):
            self.f.add("risky", "REQ-DEFAULT-CHANGED", where,
                       f"default changed from {json.dumps(old['default'])} to "
                       f"{json.dumps(new['default']) if 'default' in new else 'none'}; clients that leave it out get different behaviour")

    def objects(self, old, new, where, direction, depth):
        req = direction == "request"
        po = old.get("properties") or {}
        pn = new.get("properties") or {}
        ro = set(old.get("required") or [])
        rn = set(new.get("required") or [])
        ap_old, ap_new = old.get("additionalProperties", True), new.get("additionalProperties", True)

        def flag(s, name, key):
            p = (s.get("properties") or {}).get(name)
            return isinstance(p, dict) and p.get(key) is True

        if req:
            # a required readOnly property is not sent by clients, so it does not count as required
            ero = {n for n in ro if not flag(old, n, "readOnly")}
            ern = {n for n in rn if not flag(new, n, "readOnly")}
            for name in sorted(ern - ero):
                self.f.add("breaking", "REQ-PROPERTY-REQUIRED", f"{where}.{name}",
                           ("is no longer readOnly and is required; clients never sent it" if name in ro
                            else "is now required; requests that leave it out are rejected") if name in po
                           else "is a new required property; existing requests do not send it",
                           "make it optional with a server-side default")
            for name in sorted(set(po) & set(pn)):
                if flag(new, name, "readOnly") and not flag(old, name, "readOnly"):
                    self.f.add("risky", "REQ-PROPERTY-READONLY", f"{where}.{name}",
                               "is now readOnly; the server ignores or rejects it in requests, so clients that send it lose that input")
            for name in sorted(set(po) - set(pn)):
                if flag(old, name, "readOnly"):
                    continue
                if ap_new is False:
                    self.f.add("breaking", "REQ-PROPERTY-REMOVED", f"{where}.{name}",
                               "was removed and additional properties are not allowed; requests that send it are rejected",
                               "keep accepting and ignoring it until clients stop sending it")
                else:
                    self.f.add("risky", "REQ-PROPERTY-REMOVED", f"{where}.{name}",
                               "was removed; the server ignores it now, so clients that send it silently lose that input")
            if ap_old is not False and ap_new is False:
                self.f.add("breaking", "REQ-ADDITIONAL-PROPERTIES-CLOSED", where,
                           "no longer allows properties beyond the listed ones; requests with extra fields are rejected")
            elif (ap_old is True or ap_old == {}) and isinstance(ap_new, dict) and ap_new:
                self.f.add("risky", "REQ-ADDITIONAL-PROPERTIES-NARROWED", where,
                           "extra properties must now match a schema; requests with other extra values may be rejected")
        else:
            for name in sorted(set(po) - set(pn)):
                if flag(old, name, "writeOnly"):
                    continue
                self.f.add("breaking", "RESP-PROPERTY-REMOVED", f"{where}.{name}",
                           "was removed from the response; clients reading it get nothing",
                           "keep returning it (mark it deprecated) until clients stop reading it")
            for name in sorted(set(po) & set(pn)):
                if flag(new, name, "writeOnly") and not flag(old, name, "writeOnly"):
                    self.f.add("breaking", "RESP-PROPERTY-REMOVED", f"{where}.{name}",
                               "is now writeOnly, so it is no longer returned; clients reading it get nothing",
                               "keep returning it until clients stop reading it")
            for name in sorted(ro - rn):
                if name in pn and not flag(old, name, "writeOnly") and not flag(new, name, "writeOnly"):
                    self.f.add("breaking", "RESP-PROPERTY-OPTIONAL", f"{where}.{name}",
                               "is no longer guaranteed in the response; clients that rely on it may fail",
                               "keep it required, or return a default value")
            for name in sorted(set(pn) - set(po)):
                if not flag(new, name, "writeOnly"):
                    self.f.add("info", "RESP-PROPERTY-ADDED", f"{where}.{name}", "new property in the response")
        if req:
            for name in sorted(set(pn) - set(po)):
                if name not in rn and not flag(new, name, "readOnly"):
                    self.f.add("info", "REQ-PROPERTY-ADDED", f"{where}.{name}", "new optional property")
        for name in sorted(set(po) & set(pn)):
            if req and (flag(old, name, "readOnly") or flag(new, name, "readOnly")):
                continue
            if not req and (flag(old, name, "writeOnly") or flag(new, name, "writeOnly")):
                continue
            self.compare(po[name], pn[name], f"{where}.{name}", direction, depth + 1)
        if isinstance(ap_old, dict) and isinstance(ap_new, dict):
            self.compare(ap_old, ap_new, f"{where}.*", direction, depth + 1)


def fmt_types(t: set) -> str:
    return "/".join(sorted(t)) or "any"


def short_list(values) -> str:
    values = [v if isinstance(v, str) else json.dumps(v) for v in values]
    values = [v.strip('"') if isinstance(v, str) else v for v in values]
    if len(values) > 6:
        return ", ".join(values[:6]) + f" (+{len(values) - 6} more)"
    return ", ".join(values)


# ---------------------------------------------------------------- operation-level comparison
def is_success(code: str) -> bool:
    return code.startswith("2") or code == "2XX"


def security_alternatives(sec) -> list:
    """Each alternative is a dict scheme -> set of scopes; None means 'no security declared'."""
    if sec is None:
        return [None]
    out = []
    for req in sec:
        if isinstance(req, dict):
            out.append({k: set(v or []) for k, v in req.items()})
    return out or [{}]


def compare_security(old, new, where, f: Findings):
    ao, an = security_alternatives(old), security_alternatives(new)
    open_old = any(a is None or a == {} for a in ao)
    open_new = any(a is None or a == {} for a in an)
    if open_old and not open_new:
        f.add("breaking", "SECURITY-ADDED", where,
              "now requires authentication; clients calling it anonymously are rejected")
        return
    if open_new:
        if not open_old:
            f.add("info", "SECURITY-REMOVED", where, "no longer requires authentication")
        return
    for a in ao:
        # an old way of authenticating still works if some new alternative needs no more than it
        ok = any(b is not None and set(b) <= set(a) and all(b[s] <= a.get(s, set()) for s in b) for b in an)
        if not ok:
            schemes = ", ".join(f"{s}{(' ' + '/'.join(sorted(sc))) if sc else ''}" for s, sc in sorted(a.items()))
            f.add("breaking", "SECURITY-TIGHTENED", where,
                  f"clients authenticating with {schemes} no longer meet the requirement (new scheme or extra scopes)",
                  "keep the old requirement as an alternative until clients have the new credentials or scopes")


def server_urls(spec: dict) -> set:
    urls = {s["url"].rstrip("/") for s in (spec.get("servers") or [])
            if isinstance(s, dict) and isinstance(s.get("url"), str)}
    if str(spec.get("swagger", "")).startswith("2") and (spec.get("host") or spec.get("basePath")):
        rest = f"{spec.get('host', '')}{spec.get('basePath', '')}".rstrip("/")
        schemes = spec.get("schemes") or [None]
        urls |= {f"{sc}://{rest}" if sc and spec.get("host") else rest for sc in schemes}
    return urls


def same_server(a: str, b: str) -> bool:
    """Equal, or equal apart from a scheme that one side does not state (Swagger 2.0 without `schemes`)."""
    if a == b:
        return True
    strip = lambda u: re.sub(r"^[A-Za-z][A-Za-z0-9+.-]*://", "", u)  # noqa: E731
    return ("://" not in a or "://" not in b) and strip(a) == strip(b)


def security_schemes(spec: dict) -> dict:
    comps = spec.get("components") if isinstance(spec.get("components"), dict) else {}
    found = spec.get("securityDefinitions") or comps.get("securitySchemes") or {}
    return found if isinstance(found, dict) else {}


def compare_security_schemes(old: dict, new: dict, f: Findings):
    """A scheme kept under the same name but defined differently: clients send the old credentials."""
    ro, rn = Resolver(old), Resolver(new)
    so, sn = security_schemes(old), security_schemes(new)
    for name in sorted(set(so) & set(sn)):
        a, b = ro.deref(so[name]), rn.deref(sn[name])
        if not isinstance(a, dict) or not isinstance(b, dict):
            continue
        ta, tb = a.get("type"), b.get("type")
        ta, tb = ("http" if ta == "basic" else ta), ("http" if tb == "basic" else tb)
        changed = [k for k in ("in", "name") if a.get(k) != b.get(k)]
        if ta != tb:
            changed.insert(0, "type")
        elif ta == "http" and str(a.get("scheme", "basic")).lower() != str(b.get("scheme", "basic")).lower():
            changed.append("scheme")
        if changed:
            f.add("breaking", "SECURITY-SCHEME-CHANGED", f"security scheme {name}",
                  f"{', '.join(changed)} changed; clients send credentials the old way and are rejected",
                  "add the new definition under a new name as an alternative")
            continue
        fa = a.get("flows") if isinstance(a.get("flows"), dict) else ({a["flow"]: a} if a.get("flow") else {})
        fb = b.get("flows") if isinstance(b.get("flows"), dict) else ({b["flow"]: b} if b.get("flow") else {})
        for flow in sorted(set(fa) & set(fb)):
            for k in ("authorizationUrl", "tokenUrl"):
                if isinstance(fa[flow], dict) and isinstance(fb[flow], dict) and fa[flow].get(k) != fb[flow].get(k):
                    f.add("risky", "SECURITY-FLOW-CHANGED", f"security scheme {name}",
                          f"{flow} {k} changed; clients configured with the old URL cannot get tokens")
        if set(fa) - set(fb) and fb:
            f.add("breaking", "SECURITY-FLOW-CHANGED", f"security scheme {name}",
                  f"OAuth flow(s) {', '.join(sorted(set(fa) - set(fb)))} removed; clients using them cannot get tokens")


def compare_specs(old: dict, new: dict) -> tuple[Findings, dict]:
    f = Findings()
    ro, rn = Resolver(old), Resolver(new)
    sd = SchemaDiff(ro, rn, f)
    oo, on = operations(old, ro), operations(new, rn)
    meta = {"operations_old": len(oo), "operations_new": len(on)}

    old_paths = {norm_path(p) for p in (old.get("paths") or {})}
    new_paths = {norm_path(p) for p in (new.get("paths") or {})}
    for key in sorted(set(oo) - set(on)):
        op = oo[key]
        whole = norm_path(op["path"]) not in new_paths
        f.add("breaking", "PATH-REMOVED" if whole else "OPERATION-REMOVED", key,
              ("the whole path was removed" if whole else "this operation was removed")
              + (" (it was already marked deprecated)" if op["deprecated"] else "")
              + "; clients calling it get 404 or 405",
              "keep it, return 410 Gone with a pointer to the replacement, or version the API")
    for key in sorted(set(on) - set(oo)):
        f.add("info", "OPERATION-ADDED", key, "new operation")
    _ = old_paths

    for key in sorted(set(oo) & set(on)):
        o, n = oo[key], on[key]
        if o["path"] != n["path"]:
            f.add("info", "PATH-PARAM-RENAMED", key, f"path template renamed from {o['path']} to {n['path']}")
        if o["operationId"] and n["operationId"] and o["operationId"] != n["operationId"]:
            f.add("risky", "OPERATION-ID-CHANGED", key,
                  f"operationId changed from {o['operationId']} to {n['operationId']}; generated SDK method names change")
        if n["deprecated"] and not o["deprecated"]:
            f.add("info", "OPERATION-DEPRECATED", key, "marked deprecated")
        compare_security(o["security"], n["security"], key, f)

        # parameters
        by_name_old = {p["name"].lower(): p for p in o["params"].values()}
        for pk, p in sorted(n["params"].items()):
            where = f"{key} {p['in']} parameter {p['name']}"
            if pk not in o["params"]:
                moved = by_name_old.get(p["name"].lower())
                if moved and moved["in"] != p["in"] and (moved["in"], moved["name"]) not in n["params"]:
                    f.add("breaking", "PARAM-LOCATION-CHANGED", where,
                          f"moved from {moved['in']} to {p['in']}; clients still send it in the old place")
                    continue
                if p["required"]:
                    f.add("breaking", "PARAM-REQUIRED-ADDED", where,
                          "is a new required parameter; existing calls do not send it",
                          "make it optional with a default")
                else:
                    f.add("info", "PARAM-ADDED", where, "new optional parameter")
                continue
            op_ = o["params"][pk]
            if p["required"] and not op_["required"]:
                f.add("breaking", "PARAM-NOW-REQUIRED", where, "was optional and is now required",
                      "keep it optional with a default")
            so_, sn_ = op_["style"], p["style"]
            if so_ and sn_ and (so_[0] != sn_[0] or (None not in (so_[1], sn_[1]) and so_[1] != sn_[1])):
                f.add("breaking", "PARAM-STYLE-CHANGED", where,
                      f"serialisation changed from style={so_[0]}, explode={so_[1]} to style={sn_[0]}, explode={sn_[1]}; "
                      "clients still send values the old way", "keep the old style and explode values")
            sd.compare(op_["schema"], p["schema"], where, "request")
        for pk, p in sorted(o["params"].items()):
            if pk in n["params"]:
                continue
            moved = any(q["name"].lower() == p["name"].lower() for q in n["params"].values())
            if moved:
                continue
            where = f"{key} {p['in']} parameter {p['name']}"
            if p["in"] == "path":
                f.add("breaking", "PARAM-REMOVED", where, "path parameter removed")
            else:
                f.add("risky", "PARAM-REMOVED", where,
                      "was removed; clients that send it are ignored or rejected, and lose that behaviour")

        # request body
        bo, bn = o["body"], n["body"]
        where = f"{key} request body"
        if bn and not bo:
            if bn["required"]:
                f.add("breaking", "BODY-REQUIRED-ADDED", where, "a request body is now required")
            else:
                f.add("info", "BODY-ADDED", where, "optional request body added")
        elif bo and not bn:
            f.add("risky", "BODY-REMOVED", where, "the request body is no longer read")
        elif bo and bn:
            if bn["required"] and not bo["required"]:
                f.add("breaking", "BODY-NOW-REQUIRED", where, "the request body is now required")
            for ct in sorted(set(bo["content"]) - set(bn["content"])):
                f.add("breaking", "BODY-MEDIA-TYPE-REMOVED", f"{where} ({ct})",
                      f"{ct} is no longer accepted; clients sending it get 415")
            for ct in sorted(set(bo["content"]) & set(bn["content"])):
                so = (bo["content"][ct] or {}).get("schema") if isinstance(bo["content"][ct], dict) else None
                sn = (bn["content"][ct] or {}).get("schema") if isinstance(bn["content"][ct], dict) else None
                sd.compare(so, sn, f"{key} body", "request")

        # responses
        for code in sorted(set(o["responses"]) - set(n["responses"])):
            if is_success(code):
                f.add("breaking", "RESPONSE-STATUS-REMOVED", f"{key} response {code}",
                      f"status {code} is no longer returned; clients waiting for it see a different status")
            else:
                f.add("info", "RESPONSE-STATUS-REMOVED", f"{key} response {code}", "no longer documented")
        for code in sorted(set(n["responses"]) - set(o["responses"])):
            if is_success(code) and any(is_success(c) for c in o["responses"]):
                f.add("risky", "RESPONSE-SUCCESS-ADDED", f"{key} response {code}",
                      f"new success status {code}; clients that only accept the old one treat it as an error")
            else:
                f.add("info", "RESPONSE-STATUS-ADDED", f"{key} response {code}", "new documented status")
        for code in sorted(set(o["responses"]) & set(n["responses"])):
            co, cn = o["responses"][code]["content"], n["responses"][code]["content"]
            for ct in sorted(set(co) - set(cn)):
                f.add("breaking", "RESPONSE-MEDIA-TYPE-REMOVED", f"{key} response {code} ({ct})",
                      f"{ct} is no longer returned; clients that request it get 406 or cannot parse the reply")
            for ct in sorted(set(co) & set(cn)):
                so = co[ct].get("schema") if isinstance(co[ct], dict) else None
                sn = cn[ct].get("schema") if isinstance(cn[ct], dict) else None
                sd.compare(so, sn, f"{key} {code} response", "response")
            ho, hn = o["responses"][code]["headers"], n["responses"][code]["headers"]
            for h in sorted(set(ho) - set(hn)):
                f.add("breaking", "RESPONSE-HEADER-REMOVED", f"{key} response {code} header {h}",
                      "is no longer returned")
            for h in sorted(set(ho) & set(hn)):
                if ho[h]["required"] and not hn[h]["required"]:
                    f.add("breaking", "RESPONSE-HEADER-OPTIONAL", f"{key} response {code} header {h}",
                          "is no longer guaranteed; clients that rely on it may fail")
                sd.compare(ho[h]["schema"], hn[h]["schema"], f"{key} response {code} header {h}", "response")

    compare_security_schemes(old, new, f)

    # servers
    so, sn = server_urls(old), server_urls(new)
    gone = [u for u in sorted(so) if not any(same_server(u, v) for v in sn)]
    if so and sn and gone:
        f.add("risky", "SERVER-REMOVED", "servers",
              f"server URL(s) {', '.join(gone)} removed; clients configured with them break")
    unresolved = sorted(ro.unresolved | rn.unresolved)
    if unresolved:
        meta["unresolved_refs"] = unresolved
    return f, meta


# ---------------------------------------------------------------- output
def verdict(items) -> str:
    if any(i["severity"] == "breaking" for i in items):
        return "BREAKING"
    if any(i["severity"] == "risky" for i in items):
        return "RISKY"
    return "COMPATIBLE"


def bump(items) -> str:
    if any(i["severity"] == "breaking" for i in items):
        return "major"
    if any(i["rule"] in ("OPERATION-ADDED", "PARAM-ADDED", "BODY-ADDED", "RESP-PROPERTY-ADDED",
                         "REQ-PROPERTY-ADDED", "RESPONSE-STATUS-ADDED") for i in items) or \
            any(i["severity"] == "risky" for i in items):
        return "minor"
    return "patch"


def dedupe(items):
    seen, out = set(), []
    for i in items:
        k = (i["rule"], i["where"], i["message"])
        if k not in seen:
            seen.add(k)
            out.append(i)
    return out


def render_text(items, meta, include_info: bool, old_name: str, new_name: str) -> str:
    v = verdict(items)
    counts = {s: sum(1 for i in items if i["severity"] == s) for s in SEV_ORDER}
    lines = [f"Specshift: {v}  (suggested version bump: {bump(items)})",
             f"{old_name} -> {new_name}: {meta['operations_old']} -> {meta['operations_new']} operations; "
             f"{counts['breaking']} breaking, {counts['risky']} risky, {counts['info']} other changes", ""]
    for sev in ("breaking", "risky", "info"):
        group = [i for i in items if i["severity"] == sev]
        if not group or (sev == "info" and not include_info):
            continue
        lines.append(sev.upper())
        for i in group:
            lines.append(f"  [{i['rule']}] {i['where']}: {i['message']}")
            if i.get("fix"):
                lines.append(f"      fix: {i['fix']}")
        lines.append("")
    if counts["info"] and not include_info:
        lines.append(f"({counts['info']} non-breaking changes not shown; pass --include-info to list them)")
    if meta.get("unresolved_refs"):
        lines.append("Not compared (unresolved $ref): " + ", ".join(meta["unresolved_refs"][:10]))
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Find breaking changes between two OpenAPI/Swagger files.")
    ap.add_argument("old")
    ap.add_argument("new")
    ap.add_argument("--format", choices=("text", "json"), default="text")
    ap.add_argument("--exit-code", action="store_true", help="exit 2 on BREAKING, 1 on RISKY")
    ap.add_argument("--include-info", action="store_true", help="also list non-breaking changes")
    a = ap.parse_args(argv)
    try:
        old, new = load_spec(a.old), load_spec(a.new)
    except SpecError as exc:
        print(f"specshift: {exc}", file=sys.stderr)
        return 3
    f, meta = compare_specs(old, new)
    items = sorted(dedupe(f.items), key=lambda i: (SEV_ORDER[i["severity"]], i["where"], i["rule"]))
    if a.format == "json":
        print(json.dumps({"verdict": verdict(items), "bump": bump(items), **meta, "findings": items}, indent=2))
    else:
        print(render_text(items, meta, a.include_info, os.path.basename(a.old), os.path.basename(a.new)), end="")
    if a.exit_code:
        return {"BREAKING": 2, "RISKY": 1}.get(verdict(items), 0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
