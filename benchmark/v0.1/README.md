# Controlled benchmark v0.1 (Workstream 2)

23 pairs of V1/V2 FastAPI mock services, each with one seeded change, an independently reviewable compatibility
label, and hand-written reference tests. Used to measure whether generated regression tests are valid and whether
they expose real incompatibilities.

> **Labels are proposed by Sriya and still need review by Akanksha (dataset owner)** against
> `docs/ANNOTATION_GUIDELINES.md`. Until then, treat the `gold_label` values as provisional.

## Layout

```
cases/<case_id>/
  app.py      make_app("v1" | "v2") -> FastAPI. The only difference between versions is the seeded change.
  case.yaml   the change record(s) (shared ChangeRecord schema + gold_label), seeded_regression, reference tests
  v1.json     OpenAPI spec exported from make_app("v1")    (do not edit; run export-specs)
  v2.json     OpenAPI spec exported from make_app("v2")
```

Specs are generated from the implementations, so each spec matches its implementation by construction.
`python -m api_sentinel.test_generation check-benchmark` fails if an app changed without re-exporting, or if any
reference test stops producing its expected outcome.

## Two kinds of ground truth

| Field | Meaning | Used for |
|---|---|---|
| `gold_label` | Contract-level compatibility (`BREAKING` / `POTENTIALLY_BREAKING` / `NON_BREAKING`) | Workstream 1 classification |
| `seeded_regression` | The V2 **implementation** makes some V1-conforming request observably violate a V1 contract expectation | Regression-detection recall / false positives |

They differ on purpose. For example, `tickets-status-enum-added` is `POTENTIALLY_BREAKING` (only clients with a
closed enum break), yet its V2 implementation does return an undocumented value, which a V1 schema-conformance
check observes. The reverse also happens: oasdiff rates `api-security-added` as INFO, but every V1 request to
`reports-api-key-required` fails with 401.

## Cases

16 seeded regressions and 7 compatible changes. "Tool" is oasdiff 1.39.0's level for that rule.

| Case | Change | Operation | oasdiff rule | Tool | Gold label | Seeded regression |
|---|---|---|---|---|---|---|
| `accounts-code-pattern-changed` | Request property pattern tightened | `POST /accounts` | `request-property-pattern-changed` | WARN | BREAKING | yes |
| `articles-page-size-default` | Request parameter default value changed | `GET /articles` | `request-parameter-default-value-changed` | INFO | POTENTIALLY_BREAKING | yes |
| `cart-quantity-string` | Request property type changed | `POST /cart/items` | `request-property-type-changed` | ERR | BREAKING | yes |
| `inventory-description-changed` | Documentation-only change | `GET /inventory` | `custom:operation-description-changed` | - | NON_BREAKING | no |
| `items-delete-removed` | Endpoint removed without deprecation | `DELETE /items/{item_id}` | `api-removed-without-deprecation` | ERR | BREAKING | yes |
| `orders-404-documented` | Non-success response status documented | `GET /orders/{order_id}` | `response-non-success-status-added` | INFO | NON_BREAKING | no |
| `orders-id-uuid` | Path parameter type changed | `GET /orders/{order_id}` | `request-parameter-type-changed` | ERR | BREAKING | yes |
| `orders-sort-added` | Optional query parameter added | `GET /orders` | `new-optional-request-parameter` | INFO | NON_BREAKING | no |
| `orders-status-required` | Optional query parameter became required | `GET /orders` | `request-parameter-became-required` | ERR | BREAKING | yes |
| `products-category-param-removed` | Request parameter removed (silently ignored) | `GET /products` | `request-parameter-removed` | WARN | POTENTIALLY_BREAKING | yes |
| `products-price-string` | Response property type changed | `GET /products/{product_id}` | `response-property-type-changed` | ERR | BREAKING | yes |
| `profiles-bio-maxlength` | Request property max length decreased | `PUT /profiles/{profile_id}` | `request-property-max-length-decreased` | ERR | BREAKING | yes |
| `reports-api-key-required` | Security requirement added | `GET /reports` | `api-security-added` | INFO | BREAKING | yes |
| `search-limit-relaxed` | Request parameter maximum increased | `GET /search` | `request-parameter-max-increased` | INFO | NON_BREAKING | no |
| `sessions-created-status-changed` | Success status code removed | `POST /sessions` | `response-success-status-removed` | ERR | BREAKING | yes |
| `tickets-priority-enum-removed` | Request parameter enum value removed | `GET /tickets` | `request-parameter-enum-value-removed` | ERR | BREAKING | yes |
| `tickets-status-enum-added` | Response enum value added | `GET /tickets/{ticket_id}` | `response-property-enum-value-added` | ERR | POTENTIALLY_BREAKING | yes |
| `users-create-bio-added` | Optional request property added | `POST /users` | `new-optional-request-property` | INFO | NON_BREAKING | no |
| `users-create-nickname-removed` | Optional request property removed (ignored) | `POST /users` | `request-property-removed` | WARN | NON_BREAKING | no |
| `users-create-phone-required` | Required request property added | `POST /users` | `new-required-request-property` | ERR | BREAKING | yes |
| `users-email-removed` | Required response property removed | `GET /users/{user_id}` | `response-required-property-removed` | ERR | BREAKING | yes |
| `users-nickname-added` | Optional response property added | `GET /users/{user_id}` | `response-optional-property-added` | INFO | NON_BREAKING | no |
| `users-phone-nullable` | Response property became nullable | `GET /users/{user_id}` | `response-property-became-nullable` | ERR | BREAKING | yes |

## Deliberately hard cases

- **Data-dependent breaks:** `users-phone-nullable` (only user 2 has a null phone) and `tickets-status-enum-added`
  (only ticket 3 is archived). A test that picks the "wrong" id is compatible. This measures whether the LLM varies
  its inputs.
- **Silent breaks with 200 OK:** `products-category-param-removed` and `articles-page-size-default`. The status
  code is unchanged, so only body assertions reveal the break.
- **False-positive traps:** `search-limit-relaxed` (a negative test for limit=75 fails on V2, but V1 clients never
  send it) and `users-create-nickname-removed` (oasdiff WARN, but behavior is unchanged).

## Known limitations

- **Change records are hand-written** using real oasdiff 1.39.0 rule IDs and levels. oasdiff was not run on these
  specs. Running Workstream 1's pipeline on `v1.json`/`v2.json` will also report incidental findings such as
  FastAPI's generated 422 schemas.
- **One labeled change per case.** `sessions-created-status-changed` also adds a 200 response, which oasdiff reports
  as a second finding. Only the removal is labeled.
- **`endpoint_added` changes have no case.** Tests describe V1 client behavior, so a V1 client cannot depend on an
  endpoint that didn't exist.
