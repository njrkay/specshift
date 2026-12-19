#!/usr/bin/env python3
"""Tests for the Specshift analyzer and the bundled YAML reader. Standard library only.

    python3 tests/test_specshift.py
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "compare", "scripts")
sys.path.insert(0, SCRIPTS)
import compare_specs as cs  # noqa: E402
import miniyaml  # noqa: E402

FAILS: list[str] = []
PASSES = 0


def check(name, cond, detail=""):
    global PASSES
    if cond:
        PASSES += 1
    else:
        FAILS.append(f"{name}: {detail}")


def base():
    return {
        "openapi": "3.0.3",
        "info": {"title": "Shop", "version": "1.0.0"},
        "servers": [{"url": "https://api.example.com/v1"}],
        "paths": {
            "/orders": {
                "get": {
                    "operationId": "listOrders",
                    "parameters": [
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "maximum": 100}},
                        {"name": "status", "in": "query", "schema": {"$ref": "#/components/schemas/Status"}},
                    ],
                    "responses": {"200": {"description": "ok", "content": {"application/json": {
                        "schema": {"type": "array", "items": {"$ref": "#/components/schemas/Order"}}}}}},
                },
                "post": {
                    "operationId": "createOrder",
                    "requestBody": {"required": True, "content": {"application/json": {
                        "schema": {"$ref": "#/components/schemas/NewOrder"}}}},
                    "responses": {"201": {"description": "created", "content": {"application/json": {
                        "schema": {"$ref": "#/components/schemas/Order"}}}}},
                    "security": [{"oauth": ["orders:write"]}],
                },
            },
            "/orders/{orderId}": {
                "parameters": [{"name": "orderId", "in": "path", "required": True, "schema": {"type": "string"}}],
                "get": {"operationId": "getOrder", "responses": {"200": {"description": "ok", "content": {
                    "application/json": {"schema": {"$ref": "#/components/schemas/Order"}}}}, "404": {"description": "nf"}}},
                "delete": {"operationId": "deleteOrder", "responses": {"204": {"description": "gone"}}},
            },
        },
        "components": {
            "securitySchemes": {"oauth": {"type": "oauth2", "flows": {}}, "key": {"type": "apiKey", "in": "header", "name": "X-Key"}},
            "schemas": {
                "Status": {"type": "string", "enum": ["open", "paid", "shipped"]},
                "Money": {"type": "object", "required": ["amount", "currency"], "properties": {
                    "amount": {"type": "integer"}, "currency": {"type": "string", "maxLength": 3}}},
                "Order": {"type": "object", "required": ["id", "status", "total"], "properties": {
                    "id": {"type": "string", "readOnly": True},
                    "status": {"$ref": "#/components/schemas/Status"},
                    "total": {"$ref": "#/components/schemas/Money"},
                    "note": {"type": "string"},
                    "lines": {"type": "array", "items": {"$ref": "#/components/schemas/Line"}},
                    "parent": {"$ref": "#/components/schemas/Order"},
                }},
                "Line": {"type": "object", "properties": {"sku": {"type": "string"}, "qty": {"type": "integer", "minimum": 1}}},
                "NewOrder": {"type": "object", "required": ["lines"], "properties": {
                    "lines": {"type": "array", "items": {"$ref": "#/components/schemas/Line"}},
                    "note": {"type": "string", "maxLength": 500},
                    "coupon": {"type": "string"},
                }},
            },
        },
    }


def rules(old, new, severity=None):
    f, _ = cs.compare_specs(old, new)
    return {(i["rule"]) for i in f.items if severity is None or i["severity"] == severity}


def verdict(old, new):
    f, _ = cs.compare_specs(old, new)
    return cs.verdict(f.items)


def case(name, mutate, want_rules=(), want_verdict=None, absent=()):
    old = base()
    new = copy.deepcopy(old)
    mutate(new)
    got = rules(old, new)
    for r in want_rules:
        check(name, r in got, f"expected {r}, got {sorted(got)}")
    for r in absent:
        check(name, r not in got, f"did not expect {r}, got {sorted(got)}")
    if want_verdict:
        v = verdict(old, new)
        check(name, v == want_verdict, f"verdict {v}, expected {want_verdict}; rules {sorted(got)}")


S = lambda n: n["components"]["schemas"]  # noqa: E731
P = lambda n: n["paths"]  # noqa: E731

# ---- identical specs
case("identical", lambda n: None, want_verdict="COMPATIBLE")

# ---- operations and paths
case("path removed", lambda n: P(n).pop("/orders/{orderId}"), ["PATH-REMOVED"], "BREAKING")
case("operation removed", lambda n: P(n)["/orders/{orderId}"].pop("delete"), ["OPERATION-REMOVED"], "BREAKING")
case("operation added", lambda n: P(n)["/orders/{orderId}"].update(
    {"patch": {"responses": {"200": {"description": "ok"}}}}), ["OPERATION-ADDED"], "COMPATIBLE")
case("path param renamed only", lambda n: P(n).update({"/orders/{id}": P(n).pop("/orders/{orderId}")}),
     ["PATH-PARAM-RENAMED"], "COMPATIBLE", absent=["PATH-REMOVED"])
case("operationId changed", lambda n: P(n)["/orders"]["get"].update({"operationId": "getOrders"}),
     ["OPERATION-ID-CHANGED"], "RISKY")

# ---- parameters
case("required query param added", lambda n: P(n)["/orders"]["get"]["parameters"].append(
    {"name": "tenant", "in": "query", "required": True, "schema": {"type": "string"}}), ["PARAM-REQUIRED-ADDED"], "BREAKING")
case("optional query param added", lambda n: P(n)["/orders"]["get"]["parameters"].append(
    {"name": "q", "in": "query", "schema": {"type": "string"}}), ["PARAM-ADDED"], "COMPATIBLE")
case("param became required", lambda n: P(n)["/orders"]["get"]["parameters"][0].update({"required": True}),
     ["PARAM-NOW-REQUIRED"], "BREAKING")
case("param maximum lowered", lambda n: P(n)["/orders"]["get"]["parameters"][0]["schema"].update({"maximum": 50}),
     ["REQ-CONSTRAINT-TIGHTENED"], "BREAKING")
case("param maximum raised", lambda n: P(n)["/orders"]["get"]["parameters"][0]["schema"].update({"maximum": 500}),
     want_verdict="COMPATIBLE")
case("param type integer to number", lambda n: P(n)["/orders"]["get"]["parameters"][0]["schema"].update({"type": "number"}),
     want_verdict="COMPATIBLE")
case("param type integer to string", lambda n: P(n)["/orders"]["get"]["parameters"][0]["schema"].update({"type": "string"}),
     ["REQ-TYPE-CHANGED"], "BREAKING")
case("enum value removed (request, via $ref)", lambda n: S(n)["Status"].update({"enum": ["open", "paid"]}),
     ["REQ-ENUM-VALUE-REMOVED"], "BREAKING")
case("enum value added (response)", lambda n: S(n)["Status"]["enum"].append("refunded"),
     ["RESP-ENUM-VALUE-ADDED"], "RISKY", absent=["REQ-ENUM-VALUE-REMOVED"])
case("query param removed", lambda n: P(n)["/orders"]["get"]["parameters"].pop(1), ["PARAM-REMOVED"], "RISKY")
case("param moved query to header", lambda n: P(n)["/orders"]["get"]["parameters"][0].update({"in": "header"}),
     ["PARAM-LOCATION-CHANGED"], "BREAKING")

# ---- request body
case("new required request property", lambda n: (S(n)["NewOrder"]["required"].append("customerId"),
                                                 S(n)["NewOrder"]["properties"].update({"customerId": {"type": "string"}})),
     ["REQ-PROPERTY-REQUIRED"], "BREAKING")
case("existing request property now required", lambda n: S(n)["NewOrder"]["required"].append("note"),
     ["REQ-PROPERTY-REQUIRED"], "BREAKING")
case("request maxLength lowered", lambda n: S(n)["NewOrder"]["properties"]["note"].update({"maxLength": 100}),
     ["REQ-CONSTRAINT-TIGHTENED"], "BREAKING")
case("request property removed (open object)", lambda n: S(n)["NewOrder"]["properties"].pop("coupon"),
     ["REQ-PROPERTY-REMOVED"], "RISKY")
case("request property removed (closed object)", lambda n: (S(n)["NewOrder"]["properties"].pop("coupon"),
                                                            S(n)["NewOrder"].update({"additionalProperties": False})),
     ["REQ-PROPERTY-REMOVED", "REQ-ADDITIONAL-PROPERTIES-CLOSED"], "BREAKING")
case("request media type removed", lambda n: P(n)["/orders"]["post"]["requestBody"].update(
    {"content": {"application/xml": {"schema": {"type": "object"}}}}), ["BODY-MEDIA-TYPE-REMOVED"], "BREAKING")
case("nested item minimum raised", lambda n: S(n)["Line"]["properties"]["qty"].update({"minimum": 5}),
     ["REQ-CONSTRAINT-TIGHTENED"], "BREAKING")
case("pattern added", lambda n: S(n)["Line"]["properties"]["sku"].update({"pattern": "^[A-Z]{3}-\\d+$"}),
     ["REQ-PATTERN-CHANGED"], "BREAKING")
case("readOnly property required in request is ignored", lambda n: S(n)["Order"].update({"required": ["id", "status", "total"]}),
     want_verdict="COMPATIBLE")

# ---- responses
case("response property removed", lambda n: S(n)["Order"]["properties"].pop("note"), ["RESP-PROPERTY-REMOVED"], "BREAKING")
case("response property no longer required", lambda n: S(n)["Order"]["required"].remove("total"),
     ["RESP-PROPERTY-OPTIONAL"], "BREAKING")
case("response property added", lambda n: S(n)["Order"]["properties"].update({"createdAt": {"type": "string"}}),
     ["RESP-PROPERTY-ADDED"], "COMPATIBLE")
case("response type changed nested", lambda n: S(n)["Money"]["properties"]["amount"].update({"type": "string"}),
     ["RESP-TYPE-CHANGED", "REQ-TYPE-CHANGED"] if False else ["RESP-TYPE-CHANGED"], "BREAKING")
case("response became nullable", lambda n: S(n)["Order"]["properties"]["note"].update({"nullable": True}),
     ["RESP-NULLABLE-ADDED"], "BREAKING")
case("success status removed", lambda n: P(n)["/orders/{orderId}"]["delete"].update(
    {"responses": {"200": {"description": "ok"}}}), ["RESPONSE-STATUS-REMOVED", "RESPONSE-SUCCESS-ADDED"], "BREAKING")
case("error status added", lambda n: P(n)["/orders/{orderId}"]["get"]["responses"].update(
    {"429": {"description": "slow down"}}), ["RESPONSE-STATUS-ADDED"], "COMPATIBLE")
case("response media type removed", lambda n: P(n)["/orders/{orderId}"]["get"]["responses"]["200"].update(
    {"content": {"application/xml": {"schema": {"type": "object"}}}}), ["RESPONSE-MEDIA-TYPE-REMOVED"], "BREAKING")
case("recursive schema change terminates", lambda n: S(n)["Order"]["properties"].update({"parent": {"$ref": "#/components/schemas/Order"}}),
     want_verdict="COMPATIBLE")

# ---- security
case("security added to open operation", lambda n: P(n)["/orders"]["get"].update({"security": [{"key": []}]}),
     ["SECURITY-ADDED"], "BREAKING")
case("extra scope required", lambda n: P(n)["/orders"]["post"].update({"security": [{"oauth": ["orders:write", "orders:admin"]}]}),
     ["SECURITY-TIGHTENED"], "BREAKING")
case("alternative scheme added", lambda n: P(n)["/orders"]["post"].update({"security": [{"oauth": ["orders:write"]}, {"key": []}]}),
     want_verdict="COMPATIBLE")
case("security removed", lambda n: P(n)["/orders"]["post"].pop("security"), ["SECURITY-REMOVED"], "COMPATIBLE")

# ---- servers
case("server removed", lambda n: n.update({"servers": [{"url": "https://api.example.com/v2"}]}), ["SERVER-REMOVED"], "RISKY")

# ---- allOf and oneOf
def allof_required(n):
    S(n)["NewOrder"] = {"allOf": [{"$ref": "#/components/schemas/Line"}, {"type": "object", "required": ["sku"]}]}
case("allOf adds a required property", allof_required, ["REQ-PROPERTY-REQUIRED"], "BREAKING")

def oneof_shrink(n):
    S(n)["NewOrder"]["properties"]["payment"] = {"oneOf": [{"type": "string"}]}
def oneof_base(n):
    S(n)["NewOrder"]["properties"]["payment"] = {"oneOf": [{"type": "string"}, {"type": "integer"}]}
old = base(); oneof_base(old); new = copy.deepcopy(old); oneof_shrink(new)
check("oneOf variant removed", "REQ-VARIANT-REMOVED" in rules(old, new), sorted(rules(old, new)))

# ---- Swagger 2.0
SW = {
    "swagger": "2.0", "info": {"title": "x", "version": "1"}, "host": "api.example.com", "basePath": "/v1",
    "consumes": ["application/json"], "produces": ["application/json"],
    "paths": {"/pets": {"post": {"parameters": [{"name": "body", "in": "body", "required": True,
                                                  "schema": {"$ref": "#/definitions/Pet"}},
                                                 {"name": "dryRun", "in": "query", "type": "boolean"}],
                                  "responses": {"200": {"description": "ok", "schema": {"$ref": "#/definitions/Pet"}}}}}},
    "definitions": {"Pet": {"type": "object", "required": ["name"], "properties": {
        "name": {"type": "string"}, "tag": {"type": "string"}}}},
}
sw2 = copy.deepcopy(SW); sw2["definitions"]["Pet"]["required"].append("tag")
check("swagger body required property", "REQ-PROPERTY-REQUIRED" in rules(SW, sw2), sorted(rules(SW, sw2)))
sw3 = copy.deepcopy(SW); sw3["definitions"]["Pet"]["properties"].pop("tag")
check("swagger response property removed", "RESP-PROPERTY-REMOVED" in rules(SW, sw3), sorted(rules(SW, sw3)))
sw4 = copy.deepcopy(SW); sw4["paths"]["/pets"]["post"]["parameters"][1]["type"] = "string"
check("swagger param type", "REQ-TYPE-CHANGED" in rules(SW, sw4), sorted(rules(SW, sw4)))
sw5 = copy.deepcopy(SW); sw5["basePath"] = "/v2"
check("swagger basePath", "SERVER-REMOVED" in rules(SW, sw5), sorted(rules(SW, sw5)))
check("swagger identical", verdict(SW, copy.deepcopy(SW)) == "COMPATIBLE")

# ---- OpenAPI 3.1 type arrays
o31 = {"openapi": "3.1.0", "info": {"title": "x", "version": "1"}, "paths": {"/a": {"get": {"responses": {"200": {
    "description": "ok", "content": {"application/json": {"schema": {"type": "object", "properties": {
        "v": {"type": "string"}}}}}}}}}}}
n31 = copy.deepcopy(o31)
n31["paths"]["/a"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["properties"]["v"]["type"] = ["string", "null"]
check("3.1 nullable via type array", "RESP-NULLABLE-ADDED" in rules(o31, n31), sorted(rules(o31, n31)))

# ---- external refs are reported, not fetched
ext = copy.deepcopy(o31)
ext["paths"]["/a"]["get"]["responses"]["200"]["content"]["application/json"]["schema"] = {"$ref": "common.yaml#/Thing"}
f, meta = cs.compare_specs(ext, copy.deepcopy(ext))
check("external ref reported", "common.yaml#/Thing" in meta.get("unresolved_refs", []), meta)

# ---- YAML reader
YAML_DOC = """\
# Shop API
openapi: 3.0.3   # version
info:
  title: "Shop: orders"
  version: '1.0'
  description: |
    Multi-line text.
      Indented line.

    Last paragraph.
  summary: >-
    Folded
    text
paths:
  /orders/{id}:
    get:
      tags: [orders, 'read only']
      parameters:
        - name: id
          in: path
          required: true
          schema: {type: string, maxLength: 36}
        -   name: verbose
            in: query
            schema:
              type: boolean
              default: false
      responses:
        '200':
          description: ok
        404:
          description: not found
        default: {description: error}
components: {}
"""
y = miniyaml._Parser(YAML_DOC).parse()
check("yaml title", y["info"]["title"] == "Shop: orders", y["info"]["title"])
check("yaml literal block", y["info"]["description"] == "Multi-line text.\n  Indented line.\n\nLast paragraph.\n",
      repr(y["info"]["description"]))
check("yaml folded strip", y["info"]["summary"] == "Folded text", repr(y["info"]["summary"]))
op = y["paths"]["/orders/{id}"]["get"]
check("yaml flow list", op["tags"] == ["orders", "read only"], op["tags"])
check("yaml flow map", op["parameters"][0]["schema"] == {"type": "string", "maxLength": 36}, op["parameters"][0])
check("yaml seq of maps", op["parameters"][1]["schema"]["default"] is False, op["parameters"][1])
check("yaml int key as string", set(op["responses"]) == {"200", "404", "default"}, op["responses"].keys())
for bad in ("a: &x 1\nb: *x\n", "a: 1\n---\nb: 2\n", "? [a, b]\n: 1\n"):
    try:
        miniyaml._Parser(bad).parse()
        FAILS.append(f"yaml should reject: {bad!r}")
    except miniyaml.YAMLError:
        pass

# ---- command line: YAML vs JSON, exit codes, unreadable input
with tempfile.TemporaryDirectory() as td:
    old_p = os.path.join(td, "old.yaml")
    new_p = os.path.join(td, "new.json")
    with open(old_p, "w", encoding="utf-8") as fh:
        fh.write(YAML_DOC)
    yn = miniyaml._Parser(YAML_DOC).parse()
    yn["paths"]["/orders/{id}"]["get"]["parameters"][0]["schema"]["maxLength"] = 20
    with open(new_p, "w", encoding="utf-8") as fh:
        json.dump(yn, fh)
    script = os.path.join(SCRIPTS, "compare_specs.py")
    r = subprocess.run([sys.executable, script, old_p, new_p, "--exit-code"], capture_output=True, text=True, encoding="utf-8")
    check("cli breaking exit 2", r.returncode == 2, r.stdout + r.stderr)
    check("cli text verdict", r.stdout.startswith("Specshift: BREAKING"), r.stdout[:200])
    r = subprocess.run([sys.executable, script, old_p, old_p, "--exit-code", "--format", "json"], capture_output=True, text=True, encoding="utf-8")
    check("cli compatible exit 0", r.returncode == 0 and json.loads(r.stdout)["verdict"] == "COMPATIBLE", r.stdout[:200])
    bad_p = os.path.join(td, "bad.yaml")
    with open(bad_p, "w", encoding="utf-8") as fh:
        fh.write("not: an api\n")
    r = subprocess.run([sys.executable, script, bad_p, old_p, "--exit-code"], capture_output=True, text=True, encoding="utf-8")
    check("cli unreadable exit 3", r.returncode == 3 and "specshift:" in r.stderr, r.stderr)

for f_ in FAILS:
    print("FAIL ", f_)
print(f"{PASSES} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
