Interactive documentation with every schema: `/api/docs` on the running API (`http://localhost:8000/api/docs` in development). The machine-readable description is `/api/openapi.json`, also saved in `frontend/openapi.json`.

**Signing in.** `POST /api/v1/auth/login` returns a 15-minute access token and sets an HttpOnly refresh cookie. Send the token as `Authorization: Bearer …`. `POST /api/v1/auth/refresh` exchanges the cookie for a new pair; each refresh token works once.

**Errors** always look like this, with a matching HTTP status:

```json
{"error": {"code": "validation_error", "message": "Some fields are not valid", "details": {"fields": [{"field": "email", "message": "…"}]}}}
```

A record of another user answers `404`, the same as one that does not exist. A feature without credentials answers `503` with a code such as `ai_not_configured`.

**Lists** take `page` and `page_size` (at most 100) and return `items`, `total`, `page` and `page_size`. **Limits:** 240 requests per user and minute, 10 sign-in attempts per address and minute, and a lower limit for expensive actions. Beyond that the answer is `429`.

