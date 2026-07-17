# Security header and CSRF contract

Owner: Data Analyst. Ticket SNOV-361. This page is the reference for the
response headers and CSRF rules the API must keep. The machine-readable copy is
[`security-headers.csv`](./security-headers.csv). The rules live in
`backend/app/main.py`; the tests that pin them are listed below.

A regression here usually shows up in a penetration test, not in review, so each
rule has a test that fails on the specific header or method that changed.

## 1. Response headers

Every response carries these headers. The values are exact: a change to any of
them is a contract change and needs this page updated in the same commit.

| Header | Exact value | Applies in |
|---|---|---|
| `X-Content-Type-Options` | `nosniff` | All environments |
| `X-Frame-Options` | `DENY` | All environments |
| `Referrer-Policy` | `strict-origin-when-cross-origin` | All environments |
| `Cross-Origin-Opener-Policy` | `same-origin` | All environments |
| `Permissions-Policy` | `camera=(), microphone=(), geolocation=()` | All environments |
| `Content-Security-Policy` | See the CSV for the full string | All environments |
| `Strict-Transport-Security` | `max-age=31536000; includeSubDomains` | Production only |

Properties the CSP must keep, separately from its exact text:

- `frame-ancestors 'none'`: the API cannot be framed.
- `base-uri 'self'`: a `<base>` tag cannot redirect relative URLs.
- No `*` source anywhere in the policy.

## 2. `setdefault`, not assignment

Headers are applied with `setdefault`. A route that sets its own header keeps it.
This is deliberate: a route that genuinely needs a different `X-Frame-Options`
can opt out. Changing `setdefault` to plain assignment would silently overwrite
those overrides, so it is pinned by `test_existing_header_values_are_not_overwritten`.

## 3. CSRF

Enforcement applies only when `APP_ENV=production`, and only to requests that:

- use an unsafe method: `POST`, `PUT`, `PATCH` or `DELETE`;
- do not carry a bearer token;
- do not target an exempt path.

The check passes when the `csrf_token` cookie equals the `X-CSRF-Token` header.
Otherwise the response is `403` with `{"detail": "CSRF token missing or invalid"}`,
and that response still carries the full header set and `X-Request-ID`.

Exempt paths are exactly two, and any addition needs a deliberate change to the
pinned list:

| Path | Why it is exempt |
|---|---|
| `/api/v1/auth/csrf` | Issues the token, so it cannot require one |
| `/api/v1/auth/login` | Starts the session before a token exists |

Adding a third exemption is the change this page most needs to catch. Exemptions
get added under time pressure, and nobody revisits them.

## 4. Where each rule is pinned

| Rule | Test file | Test |
|---|---|---|
| Header values | `tests/test_security_contract.py` | `test_clickjacking_and_sniffing_are_denied`, `test_referrer_and_isolation_policies_are_set`, `test_permissions_policy_disables_device_access`, `test_csp_forbids_framing_and_pins_base_uri` |
| Exact values, no extra headers | `tests/test_security_headers_exact.py` | `test_every_header_has_its_exact_value`, `test_no_unlisted_headers_outside_production` |
| HSTS production only | `tests/test_security_headers_exact.py` | `test_hsts_is_sent_only_in_production` |
| No wildcard | `tests/test_security_contract.py` | `test_csp_does_not_allow_wildcard_sources` |
| `setdefault` | `tests/test_security_contract.py` | `test_existing_header_values_are_not_overwritten` |
| CSRF methods | `tests/test_security_contract.py` | `test_csrf_protection_covers_every_state_changing_method` |
| CSRF over HTTP | `tests/test_csrf_http_contract.py` | `test_unsafe_methods_without_a_token_are_rejected` and related |
| Exemptions | `tests/test_security_contract.py`, `tests/test_csrf_http_contract.py` | `test_csrf_exemptions_are_limited_to_bootstrap_endpoints`, `test_bootstrap_endpoints_are_exempt` |
| 403 keeps headers | `tests/test_security_contract.py`, `tests/test_csrf_http_contract.py` | `test_csrf_failure_is_403_and_still_carries_security_headers`, `test_csrf_403_carries_security_headers_over_http` |
| CSV and this page match the code | `tests/test_security_contract_inventory.py` | all |

## 5. Open items

1. **`script-src` and `style-src` allow `'unsafe-inline'`.** This weakens the
   XSS protection the CSP is meant to give. Removing it needs the frontend to
   move off inline scripts and styles first.
2. **Production CSP allows `localhost` origins** in `connect-src`. Harmless to
   attackers, but it means the production policy contains development hosts.
3. **Both items are documented, not changed.** This pack pins current behaviour;
   it does not tighten it.
