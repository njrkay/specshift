# Compatibility rules

A change is **breaking** when a client built against the old version can fail against the new
one. Requests and responses are judged in opposite directions:

- **Request side** (parameters and request bodies: the client sends them): the new version must
  accept everything the old one accepted. Narrowing breaks.
- **Response side** (response bodies and headers: the client reads them): the new version must
  return everything the old one promised, in the same shape. Removing or widening breaks.

`readOnly` properties are ignored on the request side and `writeOnly` ones on the response side.

## Operations

| Change | Severity | What clients see | Fix |
|---|---|---|---|
| Path removed | breaking | 404 | keep it, return 410 Gone with a pointer, or version the API |
| Operation (method) removed | breaking | 404 or 405 | as above; mention if it was already deprecated |
| Path parameter renamed only | compatible | nothing | — |
| `operationId` changed | risky | generated SDK method names change | keep the old id, or announce it |
| New operation | compatible (minor) | — | — |
| Newly `deprecated` | compatible | — | — |

## Security

| Change | Severity |
|---|---|
| An operation that needed no authentication now needs it | breaking |
| An authentication alternative removed, or extra OAuth scopes required in every alternative | breaking |
| A new alternative added (clients can keep using the old one) | compatible |
| Authentication removed | compatible |

## Parameters

| Change | Severity |
|---|---|
| New required parameter | breaking (fix: make it optional with a default) |
| Optional parameter became required | breaking |
| Parameter moved between `query`, `header`, `path` and `cookie` | breaking |
| Path parameter removed | breaking |
| Query, header or cookie parameter removed | risky: clients that send it are ignored or rejected |
| New optional parameter | compatible (minor) |
| Any change to the parameter's schema | apply the request-side schema rules |

Header names compare case-insensitively.

## Request bodies

| Change | Severity |
|---|---|
| A required body added where there was none | breaking |
| An optional body became required | breaking |
| A media type removed (for example `application/xml`) | breaking (415) |
| The body is no longer read | risky |

## Responses

| Change | Severity |
|---|---|
| A success status (2xx) removed | breaking |
| A new success status where another success status existed | risky |
| An error status removed or added | compatible |
| A media type removed | breaking (406, or unparseable replies) |
| A response header removed | breaking |

## Schemas, request side (narrowing breaks)

| Change | Severity |
|---|---|
| New required property, or an optional property became required | breaking |
| Type changed so old values no longer fit (`integer` to `number` is fine; `number` to `integer`, or `integer` to `string`, is not) | breaking |
| `null` no longer accepted (`nullable: true` removed, or `null` removed from a 3.1 type list) | breaking |
| An `enum` added where any value was allowed, or enum values removed | breaking |
| `maxLength`, `maxItems`, `maximum`, `maxProperties` lowered or newly set | breaking |
| `minLength`, `minItems`, `minimum`, `minProperties` raised or newly set | breaking |
| `exclusiveMinimum`/`exclusiveMaximum` turned on or tightened, `multipleOf` added or changed | breaking |
| `pattern` added | breaking; `pattern` changed: risky |
| `format` changed | risky |
| `additionalProperties` changed to `false` | breaking |
| A property removed while `additionalProperties` is `false` | breaking |
| A property removed otherwise | risky: the server now silently ignores it |
| Fewer `oneOf`/`anyOf` alternatives | breaking |
| New optional property, widened limits, more enum values | compatible |

## Schemas, response side (removing or widening breaks)

| Change | Severity |
|---|---|
| Property removed | breaking (fix: keep it, mark it deprecated) |
| Property no longer in `required` | breaking |
| Type changed so the new values do not fit the old type (`integer` to `number` breaks; `number` to `integer` is fine) | breaking |
| The value can now be `null` | breaking |
| New enum values | risky: clients with exhaustive switches fail |
| Enum restriction removed | risky |
| More `oneOf`/`anyOf` alternatives | risky |
| New property | compatible (minor) |

## Merging and matching

- `allOf`: merge the parts' `properties` and `required` lists before comparing.
- `oneOf`/`anyOf`: compare alternatives by position; say so when they were reordered.
- `$ref` with sibling keys (3.1): the siblings override the target's values.
- Swagger 2.0: a `body` parameter is the request body (media types from `consumes`);
  `formData` parameters form an object body; response `schema` uses `produces`.
