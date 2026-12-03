# API Sentinel demo: users-email-removed

Model: `openai/gpt-4.1-2025-04-14`; memory: off; feedback: off.

## users-email-removed#c-b8b41e70e9c4: property_removed

| test | category | outcome | evidence |
|---|---|---|---|
| GET /users/{user_id} returns required email property in 200 response | compatibility | CONFIRMED_REGRESSION | assertion 1 (field_present) holds on V1, fails on V2: /email missing |
| GET /users/{user_id} returns all required fields for a different user | positive | CONFIRMED_REGRESSION | assertion 1 (field_present) holds on V1, fails on V2: /email missing |
| GET /users/{user_id} with minimum valid user_id returns email property | boundary | CONFIRMED_REGRESSION | assertion 1 (field_present) holds on V1, fails on V2: /email missing |
| GET /users/{user_id} with invalid user_id returns 422 | negative | COMPATIBLE |  |

**Verdict:** BREAKING: a V1 client expectation fails on V2 (confirmed by execution)

