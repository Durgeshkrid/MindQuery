# Coverage of the 20 required test cases

| # | Case | Test |
| --- | --- | --- |
| 1 | Tenant isolation | test_access::test_tenant_admin_and_member_scope, test_tenants |
| 2 | Cross-tenant access prevention | test_domains::test_cross_tenant_references_are_refused, test_security::test_changed_ids_do_not_widen_access |
| 3 | Multiple domains per tenant | test_orchestrate::test_both_domains_run_on_their_own_database |
| 4 | Multiple roles per user | test_enforce::test_filtered_grants_combine_rows |
| 5 | Multiple roles within a domain | test_domains::test_multiple_domains_and_roles_survive_sync |
| 6 | Different role definitions across tenants | test_security::test_same_role_name_means_different_access_per_tenant |
| 7 | Domain-specific permissions | test_orchestrate::test_unassigned_domain_is_left_out |
| 8 | Missing permission denial | test_enforce::test_default_deny |
| 9 | Explicit deny precedence | test_enforce::test_deny_wins_even_when_another_role_is_selected |
| 10 | Unauthorized domain classification | test_orchestrate::test_no_assignment_is_refused |
| 11 | Multi-domain classification | test_orchestrate::test_both_domains_run_on_their_own_database |
| 12 | Ambiguous question | test_security::test_ambiguous_question_asks_for_clarification |
| 13 | Partial multi-domain access | test_orchestrate::test_unassigned_domain_is_left_out, test_security::test_refuse_policy_blocks_a_partly_permitted_question |
| 14 | Database routing authorization | test_orchestrate::test_unassigned_domain_is_left_out |
| 15 | Row-level restrictions | test_enforce::test_row_and_column_rules, test_enforce_api |
| 16 | Column-level restrictions | test_enforce::test_row_and_column_rules, test_enforce_api |
| 17 | Unauthorized RAG retrieval | Not applicable: the project has no document store |
| 18 | Session expiration | test_auth, test_security::test_expired_session_cannot_query |
| 19 | Inactive tenant | test_access::test_inactive_tenant_loses_access, test_security::test_deactivated_tenant_loses_chat_and_session |
| 20 | Direct API bypass | test_access::test_anonymous_is_refused, test_security::test_every_other_route_refuses_anonymous_calls |

Not covered by automated tests: the React screens, live OTP delivery, remote model providers,
and PostgreSQL, MySQL and Oracle connections.
