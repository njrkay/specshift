# Compatibility rules

A change is **breaking** when a client built against the old version can fail against the new
one. Requests and responses are judged in opposite directions:

- **Request side** (parameters and request bodies: the client sends them): the new version must
  accept everything the old one accepted. Narrowing breaks.
- **Response side** (response bodies and headers: the client reads them): the new version must
  return everything the old one promised, in the same shape. Removing or widening breaks.

**Risky** means some clients fail: typically generated or strictly validating clients, or
clients that rely on behaviour the spec only implies. New response properties are compatible:
the rules assume clients ignore properties they do not know.

`readOnly` properties are ignored on the request side and `writeOnly` ones on the response side.
A property that is `required` and `readOnly` is not required in requests.

## Operations

| Change | Severity | What clients see | Fix |
|---|---|---|---|
| Path removed | breaking | 404 | keep it, return 410 Gone with a pointer, or version the API |
| Operation (method) removed | breaking | 404 or 405 | as above; mention if it was already deprecated |
| Path parameter renamed only (`/users/{id}` to `/users/{userId}`; path parameters match by position) | compatible | nothing | — |
| `operationId` changed | risky | generated SDK method names change | keep the old id, or announce it |
| New operation | compatible (minor) | — | — |
| Newly `deprecated` | compatible | — | — |

## Security

Each entry in a `security` list is an alternative (OR); the schemes inside one entry are all
needed (AND). An operation's own `security` replaces the root one, and `security: []` makes the
operation open.

| Change | Severity |
|---|---|
| An operation that needed no authentication now needs it | breaking |
| Some way of authenticating that worked before satisfies no new alternative: a scheme removed, a scheme added to an entry, or extra OAuth scopes | breaking |
| A security scheme kept under the same name but redefined: `type`, apiKey `name` or `in`, or http `scheme` (`basic` to `bearer`) changed | breaking |
| An OAuth flow removed | breaking |
| An OAuth `tokenUrl` or `authorizationUrl` changed | risky |
| A new alternative added (clients can keep using the old one) | compatible |
| Authentication removed | compatible |

## Parameters

Parameters are identified by location and name. Header names compare case-insensitively;
query, path and cookie names are case-sensitive.

| Change | Severity |
|---|---|
| New required parameter | breaking (fix: make it optional with a default) |
| Optional parameter became required | breaking |
| Parameter moved between `query`, `header`, `path` and `cookie` | breaking |
| Path parameter removed | breaking |
| `style` or `explode` changed for an array or object (`?ids=1&ids=2` versus `?ids=1,2`), or `style` changed for a path parameter (`simple`, `label`, `matrix`); Swagger 2.0 `collectionFormat` changed | breaking: clients still serialise the old way |
| Query, header or cookie parameter removed | risky: clients that send it are ignored or rejected |
| `default` changed or removed on an optional parameter | risky: clients that leave it out get different behaviour |
| New optional parameter | compatible (minor) |
| Any change to the parameter's schema | apply the request-side schema rules |

Defaults when `style` and `explode` are not written: `query` and `cookie` use `form` with
`explode: true`; `path` and `header` use `simple` with `explode: false`. Swagger 2.0
`collectionFormat` defaults to `csv`, so a 2.0 `csv` array query parameter converted to 3.x
without `explode: false` changes from `?ids=1,2` to `?ids=1&ids=2`: breaking.

## Request bodies

| Change | Severity |
|---|---|
| A required body added where there was none | breaking |
| An optional body became required | breaking |
| A media type removed (for example `application/xml`) | breaking (415) |
| The body is no longer read | risky |
| A new media type, or an optional body added | compatible |
| The schema of a media type both versions have | apply the request-side schema rules |

## Responses

| Change | Severity |
|---|---|
| A success status (2xx or `2XX`) removed | breaking |
| A new success status where another success status existed | risky |
| An error status (or `default`) removed or added | compatible |
| A media type removed | breaking (406, or unparseable replies) |
| A response header removed | breaking |
| A response header no longer `required` | breaking |
| A response header's schema | apply the response-side schema rules |
| The schema of a media type both versions have | apply the response-side schema rules |

Response header names compare case-insensitively.

## Schemas, request side (narrowing breaks)

| Change | Severity |
|---|---|
| New required property, or an optional property became required | breaking |
| `readOnly` removed from a property that is `required` (clients never sent it) | breaking |
| A property became `readOnly` | risky: the server now ignores or rejects it |
| Type changed so old values no longer fit (`integer` to `number` is fine; `number` to `integer`, or `integer` to `string`, is not) | breaking |
| `null` no longer accepted (`nullable: true` removed in 3.0, `null` removed from a 3.1 type list, `x-nullable` removed in Swagger 2.0) | breaking |
| An `enum` or `const` added where any value was allowed, or enum values removed | breaking |
| `maxLength`, `maxItems`, `maximum`, `maxProperties` lowered or newly set | breaking |
| `minLength`, `minItems`, `minimum`, `minProperties` raised or newly set | breaking |
| An exclusive bound turned on or tightened (see below) | breaking |
| `multipleOf` added, or changed to a value the old one is not a multiple of (10 to 5 is fine, 10 to 4 is not) | breaking |
| `pattern` added | breaking; `pattern` changed: risky |
| `format` added or changed | risky |
| `default` changed or removed | risky |
| `additionalProperties` changed to `false` | breaking |
| `additionalProperties` changed from any value to a schema | risky |
| A property removed while `additionalProperties` is `false` | breaking |
| A property removed otherwise | risky: the server now silently ignores it |
| Fewer `oneOf`/`anyOf` alternatives | breaking |
| `discriminator.propertyName` changed | breaking |
| A `discriminator.mapping` value removed | breaking |
| New optional property, widened limits, more enum values, `null` newly accepted | compatible |

**Exclusive bounds.** OpenAPI 3.0 and Swagger 2.0 write an exclusive bound as `minimum: 0` plus
`exclusiveMinimum: true`; OpenAPI 3.1 writes `exclusiveMinimum: 0` (a number) and may also keep
`minimum`. Compare the effective bound, not the keywords: `minimum: 0, exclusiveMinimum: true`
(3.0) and `exclusiveMinimum: 0` (3.1) are the same bound, so converting a spec from 3.0 to 3.1
changes nothing. `minimum: 5` to `exclusiveMinimum: 5` is tighter (5 is now rejected).

## Schemas, response side (removing or widening breaks)

| Change | Severity |
|---|---|
| Property removed | breaking (fix: keep it, mark it deprecated) |
| A property became `writeOnly` (so it is no longer returned) | breaking |
| Property no longer in `required` | breaking |
| Type changed so the new values do not fit the old type (`integer` to `number` breaks; `number` to `integer` is fine) | breaking |
| The value can now be `null` (`nullable: true` added, `null` added to a 3.1 type list) | breaking |
| `discriminator.propertyName` changed or removed | breaking |
| New enum values | risky: clients with exhaustive switches fail |
| A new `discriminator.mapping` value (a new subtype) | risky |
| Enum restriction removed | risky |
| More `oneOf`/`anyOf` alternatives | risky |
| `format` changed or removed (`int32` to `int64`, `date` to `date-time`) | risky: clients parsing the old format fail |
| Limits widened or removed (`maxLength`, `maximum`, `maxItems` raised; `minimum`, `minLength` lowered) | risky: validating clients and fixed-size fields fail |
| New property | compatible (minor) |

## Servers

| Change | Severity |
|---|---|
| A server URL removed or changed (`servers`, or `schemes` + `host` + `basePath` in Swagger 2.0), including a changed base path | risky: clients configured with that URL break; when every client uses it (a single production URL), treat it as breaking |
| A server added | compatible |

## Webhooks and callbacks

Here the API sends the request and the client answers it, so the directions swap: the request
the API sends is judged by the response-side rules (removing or widening breaks the receiver),
and the receiver's documented response by the request-side rules.

## Merging and matching

- `$ref`: follow references inside the file (`#/components/...`, `#/definitions/...`). In 3.1,
  keys next to a `$ref` override the target's values. Stop at a schema already being compared
  (recursive types), and report a change in a shared schema under every operation that uses it.
- `allOf`: merge the parts' `properties` and `required` lists before comparing.
- `oneOf`/`anyOf`: compare alternatives by position; say so when they were reordered.
- A schema with no `type` accepts any type; adding a `type` is narrowing.
- Swagger 2.0: a `body` parameter is the request body (media types from `consumes`);
  `formData` parameters form an object body (`application/x-www-form-urlencoded` or
  `multipart/form-data`); a response `schema` uses `produces`; `securityDefinitions` are the
  security schemes; `type: basic` is http `basic`. When one version is Swagger 2.0 and the
  other OpenAPI 3.x, map 2.0 onto 3.x this way first and compare the result, not the keywords.
