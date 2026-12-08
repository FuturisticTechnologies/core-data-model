# Backend follow-ups raised by the frontend

## Total count for list endpoints (SNOV-507)

`GET /api/v1/employees` accepts `limit` (max 500) and `offset` but returns a bare array,
so the UI cannot show "page X of Y" or know it is on the last page without fetching one more.

Current workaround in the employees page: a page shorter than `limit` is the last page, and an
empty page after a full one steps back and disables "Next".

Requested: return the total as an `X-Total-Count` response header (and expose it via CORS
`Access-Control-Expose-Headers`) on list endpoints, starting with employees. Once available the
paginator can show a total and drop the extra empty-page request.
