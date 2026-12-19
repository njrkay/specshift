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
                schema = p.get("schema")
                if schema is None and isinstance(p.get("content"), dict) and p["content"]:
                    schema = next(iter(p["content"].values())).get("schema")
                if schema is None:
                    schema = param_schema_v2(p)
                params[(loc, name)] = {"name": p["name"], "in": loc, "required": bool(p.get("required")) or loc == "path",
                                       "schema": schema or {}, "deprecated": bool(p.get("deprecated"))}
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
                        headers[hn.lower()] = h.get("schema") or param_schema_v2(h)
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
    if s.get("nullable") is True:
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
        self.seen: set = set()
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
        if key in self.seen:
            return
        self.seen.add(key)
        self.keep.append((old, new))   # keep the objects alive so their ids stay unique
        old, new = merge_allof(old, self.ro), merge_allof(new, self.rn)
        for s, label in ((old, "old"), (new, "new")):
            if "x-specshift-unresolved" in s:
                self.f.add("info", "REF-UNRESOLVED", where,
                           f"the {label} spec refers to {s['x-specshift-unresolved']}, which could not be resolved; "
                           "that part was not compared")
                return
        req = direction == "request"
        to, tn = types_of(old), types_of(new)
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

    def enum(self, old, new, where, req):
        eo, en = old.get("enum"), new.get("enum")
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
        if not req:
            return
        def num(s, k):
            v = s.get(k)
            return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        checks = (("maxLength", "lower"), ("maxItems", "lower"), ("maximum", "lower"), ("maxProperties", "lower"),
                  ("minLength", "higher"), ("minItems", "higher"), ("minimum", "higher"), ("minProperties", "higher"))
        for k, bad in checks:
            vo, vn = num(old, k), num(new, k)
            if vn is None:
                continue
            if (vo is None) or (bad == "lower" and vn < vo) or (bad == "higher" and vn > vo):
                was = "unset" if vo is None else vo
                self.f.add("breaking", "REQ-CONSTRAINT-TIGHTENED", where,
                           f"{k} tightened from {was} to {vn}; values that were valid are now rejected")
        for k in ("exclusiveMaximum", "exclusiveMinimum"):
            if old.get(k) is not True and new.get(k) is True:
                self.f.add("breaking", "REQ-CONSTRAINT-TIGHTENED", where, f"{k} turned on; the boundary value is now rejected")
            vo, vn = num(old, k), num(new, k)
            if vn is not None and (vo is None or (k == "exclusiveMaximum" and vn < vo) or (k == "exclusiveMinimum" and vn > vo)):
                self.f.add("breaking", "REQ-CONSTRAINT-TIGHTENED", where, f"{k} tightened to {vn}")
        po, pn = old.get("pattern"), new.get("pattern")
        if pn and pn != po:
            self.f.add("breaking" if not po else "risky", "REQ-PATTERN-CHANGED", where,
                       f"pattern {'added' if not po else 'changed'}: {pn}; values that matched before may be rejected")
        fo, fn = old.get("format"), new.get("format")
        if fn and fn != fo:
            self.f.add("risky", "REQ-FORMAT-CHANGED", where, f"format changed from {fo or 'none'} to {fn}")
        mo, mn = num(old, "multipleOf"), num(new, "multipleOf")
        if mn is not None and mn != mo:
            self.f.add("breaking", "REQ-CONSTRAINT-TIGHTENED", where, f"multipleOf set to {mn}")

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
            for name in sorted(rn - ro):
                if flag(new, name, "readOnly"):
                    continue
                self.f.add("breaking", "REQ-PROPERTY-REQUIRED", f"{where}.{name}",
                           "is now required; requests that leave it out are rejected" if name in po
                           else "is a new required property; existing requests do not send it",
                           "make it optional with a server-side default")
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
        else:
            for name in sorted(set(po) - set(pn)):
                if flag(old, name, "writeOnly"):
                    continue
                self.f.add("breaking", "RESP-PROPERTY-REMOVED", f"{where}.{name}",
                           "was removed from the response; clients reading it get nothing",
                           "keep returning it (mark it deprecated) until clients stop reading it")
            for name in sorted(ro - rn):
                if name in pn and not flag(old, name, "writeOnly"):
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

    # servers
    so = {s.get("url") for s in (old.get("servers") or []) if isinstance(s, dict)}
    sn = {s.get("url") for s in (new.get("servers") or []) if isinstance(s, dict)}
    if old.get("host") or new.get("host"):
        so |= {f"{old.get('host', '')}{old.get('basePath', '')}"}
        sn |= {f"{new.get('host', '')}{new.get('basePath', '')}"}
    if so and sn and so - sn:
        f.add("risky", "SERVER-REMOVED", "servers",
              f"server URL(s) {', '.join(sorted(x for x in so - sn if x))} removed; clients configured with them break")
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
