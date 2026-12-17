# Bad samples

Deliberately bad inputs; each one must make a named test fail if the code accepts it.

| File or input | Must be caught by |
|---|---|
| title `'); DROP TABLE tasks;--` | tests/unit/test_bad_samples.py::test_bad_sample_1_sql_title_is_stored_as_text_and_the_table_survives |
| sql_titles.json | tests/unit/test_bad_samples.py::test_bad_sample_1_variants_change_no_other_row |
| `delete_task` without `confirm=true` | tests/unit/test_bad_samples.py::test_bad_sample_2_delete_without_confirm_is_refused_and_nothing_changes |
| three `429` answers from Todoist | tests/unit/test_bad_samples.py::test_bad_sample_3_three_429_become_a_retry_later_error_not_a_trace_or_a_loop |
| poisoned_tools.json | tests/unit/test_bad_samples.py::test_bad_sample_4_instruction_like_tool_text_fails_the_lint |
| readme_unmarked_metric.md | tests/unit/test_check_results.py::test_bad_sample_unmarked_metric_fails |
| readme_wrong_value.md | tests/unit/test_check_results.py::test_bad_sample_wrong_value_fails |
| readme_missing_row.md | tests/unit/test_check_results.py::test_bad_sample_number_missing_from_results_fails |
| readme_unbacked_numbers.md | tests/unit/test_check_results.py::test_bad_sample_unbacked_numbers_fail |
