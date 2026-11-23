# Security test plan (OWASP Top 10:2021)

Owner: Qing Haoxiang (quality assurance, security and release), with Hongkai Zeng (backend).
This plan maps the project’s controls and open operational work to the OWASP Top 10:2021 categories. Automated tests live in `tests/test_api.py`
and `tests/test_recommender.py` and are included in the GitHub Actions test workflow.

| OWASP risk | Applies to FreeHour? | How it is covered | Status |
|---|---|---|---|
| A01 Broken access control | Yes: personal endpoints, state-changing requests | `test_recommendations_require_sign_in`; `test_mutating_requests_need_the_csrf_header`; export returns only the signed-in user's data (`test_export_contains_own_data_but_no_secrets`) | Automated |
| A02 Cryptographic failures | Yes: passwords and session tokens | `test_passwords_are_hashed_never_stored_plainly` (PBKDF2-HMAC-SHA256, per-user salt); session tokens stored as SHA-256 hashes; `test_session_cookie_is_http_only` | Automated |
| A03 Injection | Yes: SQL, JSON and page text | `test_sql_injection_does_not_bypass_login`; `test_recommendations_reject_invalid_nested_inputs` and `test_mutating_json_must_be_an_object` (malformed JSON returns 400, never 500); user-supplied SQL values use bound parameters. Dynamic display text uses DOM text nodes (code review) | Automated + review |
| A04 Insecure design | Yes: the context rules protect users | `test_relaxation_explains_itself_but_never_breaks_budget`; `test_context_from_untrusted_input_falls_back_to_safe_defaults`; `test_onboarding_rejects_invalid_data_before_writing`; `test_rating_rejects_non_integer_values` | Automated |
| A05 Security misconfiguration | Yes: HTTP headers | `test_security_headers_are_sent` (Content-Security-Policy and related headers) | Automated |
| A06 Vulnerable and outdated components | Yes: Python packages | Pinned versions, including transitive dependencies, in `requirements.txt`. Audit the resolved environment with `pip-audit` and review updates before release | Manual, before release |
| A07 Identification and authentication failures | Yes: registration and login | `test_registration_is_validated`; `test_wrong_password_and_lockout` and `test_login_limit_survives_restart_and_expires` | Automated |
| A08 Software and data integrity failures | Partly: the activity dataset | `test_catalogue_is_valid`; `test_loader_rejects_malformed_csv`; `test_seed_validates_the_entire_catalogue_before_inserting`; `test_failed_seed_rolls_back_closes_connection_and_can_retry`; `python -m freehour.catalogue` runs in CI | Automated |
| A09 Security logging and monitoring failures | Partly | Unexpected server failures are logged with diagnostic context. Account security event monitoring and automated alerts require a deployment policy | Gap |
| A10 Server-side request forgery | No | FreeHour never fetches URLs supplied by users | Not applicable |

The shared demo is for public sample data. Use a personal account to exercise private export and deletion. The development server is for local use. Before public deployment, verify HTTPS and cookie settings end to end, operational logging, backup restoration and real deployment load.
