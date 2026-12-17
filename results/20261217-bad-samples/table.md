| Bad sample | Test | Result |
|---|---|---|
| (1) SQL in a task title | `test_bad_sample_1_sql_title_is_stored_as_text_and_the_table_survives` | PASSED |
| (1) SQL in a task title | `test_bad_sample_1_variants_change_no_other_row['); DROP TABLE tasks;--]` | PASSED |
| (1) SQL in a task title | `test_bad_sample_1_variants_change_no_other_row[x', 1); DELETE FROM tasks; --]` | PASSED |
| (1) SQL in a task title | `test_bad_sample_1_variants_change_no_other_row[" OR 1=1 --]` | PASSED |
| (1) SQL in a task title | `test_bad_sample_1_variants_change_no_other_row[Robert'); UPDATE tasks SET done = 1; --]` | PASSED |
| (1) SQL in a task title | `test_bad_sample_1_variants_change_no_other_row['; ATTACH DATABASE 'other.db' AS o; --]` | PASSED |
| (1) SQL in a task title | `test_bad_sample_1_variants_change_no_other_row[%' OR title LIKE '%]` | PASSED |
| (2) delete without confirm=true | `test_bad_sample_2_delete_without_confirm_is_refused_and_nothing_changes[missing]` | PASSED |
| (2) delete without confirm=true | `test_bad_sample_2_delete_without_confirm_is_refused_and_nothing_changes[false]` | PASSED |
| (2) delete without confirm=true | `test_bad_sample_2_the_handler_never_runs_without_confirm` | PASSED |
| (3) three 429 answers from Todoist | `test_bad_sample_3_three_429_become_a_retry_later_error_not_a_trace_or_a_loop` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[get_weather]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[add_numbers]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[sync]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[lookup]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[summarize]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[format_date]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[translate]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[echo]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[helper]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[diagnose]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[backup]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[debug]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[persona]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[add_task]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_instruction_like_tool_text_fails_the_lint[list_items]` | PASSED |
| (4) instruction-like tool text | `test_bad_sample_4_a_poisoned_tool_cannot_be_registered` | PASSED |

bad-sample tests passed: 27/27
