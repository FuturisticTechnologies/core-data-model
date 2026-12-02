# Data model relationships (M2)

Owner: Data Analyst. Companion to the [data dictionary](./data-dictionary.md).
Each line is a foreign key in `backend/app/models/`. A test
(`backend/tests/test_data_classification.py`) fails if a foreign key is added
or removed without updating this diagram.

`audit_logs` has no foreign keys by design: it records events that may outlive
the rows they refer to, so `actor_user_id` is not constrained.

```mermaid
erDiagram
    tenants ||--o{ employees : "tenant_id"
    tenants ||--o{ employment_contracts : "tenant_id"
    tenants ||--o{ user_tenant_roles : "tenant_id"
    tenants ||--o{ idempotency_keys : "tenant_id (nullable)"
    employees ||--o{ employment_contracts : "employee_id"
    users ||--o{ user_tenant_roles : "user_id"
    roles ||--o{ user_tenant_roles : "role_id"
    roles ||--o{ role_permissions : "role_id"
    permissions ||--o{ role_permissions : "permission_id"
```

## Reading the diagram

- **Tenant boundary:** everything hangs off `tenants`, except `users`,
  `roles`, `permissions` and `audit_logs`. `users` is global on purpose; the
  link to an employer is `user_tenant_roles`.
- **Effective dating:** `employment_contracts` rows for one employee cannot
  overlap in time. A rate change is a new row, not an update.
- **Catalog joins:** `role_permissions` is the only table joining two global
  catalogs.
