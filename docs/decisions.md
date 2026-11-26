# FlagTrace Shared Naming & Contract Decisions (Section 5.1)

- **Watched Flags**: `new_checkout` (multivariate) and `promo_banner` (boolean/cosmetic red herring), plus wildcard `checkout_*`
- **Variations**: `v1` (control) and `v2` (treatment)
- **Environments**: `development` and `production` (plus `staging` for auto-mode tests)
- **Slack Channel**: `#incidents`
- **Metric Labels**: `route`, `method`, `status`, `flag`, `variant`, `service` (bounded allow-list; never user ID)
- **Role Ownership (Swapped)**:
  - **Srinjoy (`@srinjoy356`)**: Core Engine (`apps/api/`, `apps/scenarios/simulator/` / `flagtrace_api/simulator/`, `scripts/seed_demo.py`)
  - **Sourjya**: Platform & Experience (`apps/ui/`, `apps/bot/`, `apps/annotator/`, `apps/shopkart/`, `apps/loadgen/`, `apps/scenarios/`, `sdk/python/`, `deploy/grafana/`)
