# FlagTrace Day 0 Spike Notes (Flagsmith Verification)

Verified directly against Flagsmith open-source server (`flagsmith/flagsmith` inspected in `.ref/flagsmith/api/` and validated with Flagsmith Docker stack):

## 1. Webhooks
- **Signature Header**: `X-Flagsmith-Signature` (`core/constants.py: FLAGSMITH_SIGNATURE_HEADER`).
- **Signing Algorithm**: `HMAC-SHA256` hex digest (`hmac.new(key=secret.encode(), msg=raw_json_body.encode(), digestmod=hashlib.sha256).hexdigest()`). Flagsmith signs `json.dumps(data, sort_keys=True, cls=DjangoJSONEncoder)`.
- **Event Types**: `FLAG_UPDATED`, `FLAG_DELETED`, `AUDIT_LOG_CREATED`, `NEW_VERSION_PUBLISHED`.
- **Payload Fields (`FLAG_UPDATED`)**:
  - `event_type`: `"FLAG_UPDATED"`
  - `data.changed_by`: user email or master API key name (or `""` if missing — FlagTrace marks missing actor as `"unknown"` in `unknown_fields`).
  - `data.timestamp`: ISO-8601 UTC string.
  - `data.new_state`: `{feature: {id, name, project, type, ...}, environment: {id, name}, enabled, feature_state_value, feature_segment, multivariate_feature_state_values: [...]}`.
  - `data.previous_state`: Included when `history_instance.prev_record` (or change request predecessor) exists; **omitted** on initial feature state creation. FlagTrace explicitly checks `previous_state` first (`provenance="webhook_previous"`), falls back to rolling/prior snapshot with age + hash-chain check (`provenance="rolling_snapshot"`), or marks `unknown` / `PARTIAL` and disables exact restore.
- **Task Processor Requirement**: Self-hosted `docker-compose.yml` uses `TASK_RUN_METHOD: TASK_PROCESSOR`, so the `flagsmith-task-processor` service **must** run alongside `flagsmith` for webhooks to dispatch.
- **SSRF & Django URLField Validation (Critical for Docker Compose)**: Flagsmith validates webhook URLs with both Django's `URLField` (requiring a dotted hostname such as `flagtrace-api.local`, rejecting single-label hostnames like `flagtrace-api` with `"Enter a valid URL."`) and `NoSSRFURLField` (`core/validators.py`), which rejects private/internal addresses unless `SSRF_ALLOWED_HOSTS` includes `flagtrace-api.local,localhost,127.0.0.1`. `docker-compose.yml` configures both the `flagtrace-api.local` network alias and `SSRF_ALLOWED_HOSTS`.

## 2. Admin API Paths (Reads & Writes)
- **Auth**: `Authorization: Api-Key <FLAGSMITH_ADMIN_TOKEN>` (Master API key) or `Token <user_token>`.
- **List Environments**: `GET /api/v1/environments/?project={project_id}` -> returns `id`, `name`, `api_key`.
- **List Features**: `GET /api/v1/projects/{project_id}/features/` -> returns `id`, `name`, `multivariate_options`.
- **Read Full State (Base + Segment Overrides)**: `GET /api/v1/features/featurestates/?environment={env_id}&feature={feature_id}`.
- **Write State (Base + Multivariate Weights)**: `PUT /api/v1/environments/{env_api_key}/featurestates/{featurestate_id}/` using `WritableNestedFeatureStateSerializer` (`enabled`, `feature`, `environment`, `feature_state_value`, `multivariate_feature_state_values`).

## 3. Audit Log & Experimentation on Self-Hosted OSS
- **Audit Log**: Use `GET /api/v1/projects/{project_id}/audit/?page_size=50` (`ProjectAuditLogViewSet`). Note: `/api/v1/audit/` fails with HTTP 500 when called with a Master `Api-Key` (`APIKeyUser` lacks a numeric user ID), whereas `/api/v1/projects/{project_id}/audit/` works cleanly with `Api-Key` on self-hosted OSS. FlagTrace polls this for out-of-band reconciliation when webhooks are missed.
- **Experimentation Results**: `GET /api/v1/environments/{env_api_key}/experiments/results/?feature={feature_name}` is exposed in `app_analytics/experiments.py` using `exp_{feature}_variant` / `exp_{feature}_converted` traits. Because conversion traits may not be present in all setups, FlagTrace's **Experiment Reliability Lens (F17)** runs on per-variation Prometheus SLIs by default and displays Flagsmith conversion rates only if supplied.
