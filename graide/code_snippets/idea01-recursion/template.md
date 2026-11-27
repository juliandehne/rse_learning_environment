# Recursion: Deep Sum

Grading template for the undergraduate recursion exercise *Deep Sum of a Nested
List* (see [assignment.md](assignment.md)). graide loads this file as a
built-in template. Each row of the table below becomes one criterion.

The **Level** column sets the analysis path (see the graide README):

- `single_file` is the uploaded solution file.
- `file_tree` is the file listing of the assignment repository.
- `git_history` is the commit history of the assignment repository.
- `repository` is the whole repository, and needs an agent backend.

Criteria 1–5 and 7 come from the original seven grading features. Feature 6
(edge cases) needs the code to be run, so it is a repository criterion. The
last two rows are additions that use the repository paths.

| Aspect | Level | Weight | LLM prompt | Comment |
|--------|-------|--------|------------|---------|
| Correct and complete base cases | single_file | 2 | Does the function stop clearly both for an empty list (returning 0) and for a single integer (returning the integer)? Score 10 if both base cases are explicit and correct, 5 if one is only implicit (e.g. reached through an exception), 0 if one is missing. | Typical mistake: no empty-list base case (IndexError with head/tail slicing). |
| Progress toward the base case | single_file | 2 | Does every recursive call get a strictly smaller or less nested subproblem (deep_sum(element) on a sub-list, or deep_sum(data[1:]))? Score 0 if a call can recurse on the same input. | Typical mistake: deep_sum(data) instead of deep_sum(item) inside the loop, causing a RecursionError. |
| Return values are propagated | single_file | 2 | Are the results of all recursive calls captured and returned (total += deep_sum(item), or return deep_sum(head) + deep_sum(tail))? Score 0 if a recursive result is dropped. | Typical mistake: a bare deep_sum(item) statement, so nested values are silently lost. |
| No global or shared mutable state | single_file | 1 | Is all state kept in parameters, local variables and return values? Score 0 for a module-level accumulator or a mutable default argument such as total=[0]. | Global accumulators pass the first test and fail later ones. |
| Input is not mutated | single_file | 1 | Does the caller's list stay unchanged? Score 0 if the code uses destructive operations such as pop(), remove() or del on the input. | pop(0) gives the right sum but empties the caller's list (and is O(n²)). |
| Tricky edge cases are handled | repository | 1 | Run the solution against [], [[[]], []], [-5, [0, [5]]] and [[[[42]]]] (expected 0, 0, 0, 42). Score 10 if all pass, otherwise proportionally fewer. | Needs code execution, so it needs an agent backend. |
| Explicit type checks, not exceptions | single_file | 1 | Does the code decide between list and integer with explicit checks (isinstance) instead of try/except for normal control flow? Score 0 for a bare except: used as a base case. | try/except TypeError masks genuine bugs. A bare except also swallows RecursionError. |
| Tests are included | file_tree | 1 | Does the file listing contain a test file for the exercise (e.g. test_*.py or *_test.py, or a tests/ folder)? Answer PASS if so, FAIL otherwise. | Addition: the reference test suite from assignment.md is a good starting point. |
| Developed in small steps | git_history | 1 | Does the commit history show the solution developed in several focused commits with meaningful messages, rather than one bulk upload? Score 10 for several descriptive commits, 5 for a few, 0 for a single "upload" commit. | Addition: rewards a version-control habit. |
