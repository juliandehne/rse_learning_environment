# Assignment: Deep Sum of a Nested List

Example assignment for the graide showcase. It is graded with the built-in
template **Recursion: Deep Sum** ([template.md](template.md)). The assignment
repository is <https://github.com/juliandehne/rse_learning_environment>.

## Task (for students)

Write a recursive function `deep_sum(data)`. It takes a list of integers and/or
nested lists, nested to any depth, and returns the sum of all the integers.

You may not use built-in flattening functions or `eval()`/`str()` string-parsing
tricks.

```python
deep_sum([1, 2, 3])                  # → 6
deep_sum([1, [2, 3], [4, [5]]])      # → 15
deep_sum([[], [1, []], [[[-2]]]])    # → -1
deep_sum([])                         # → 0
```

**Medium twist (optional):** write `depth_weighted_sum(data, depth=1)`. It
multiplies each integer by its nesting depth (the top level is depth 1).

In a statically typed language (Java, C++), give the students a `NestedItem`
wrapper with `isInteger()`, `getInteger()` and `getList()`.

## Example submissions

| File | What it shows |
|------|---------------|
| [reference_solution.py](reference_solution.py) | Good: explicit base cases, a uniform recursive step, no side effects. It also has a pure-recursive variant and the depth-weighted twist. |
| [flawed_solution.py](flawed_solution.py) | Works but lacks quality: it passes the functional tests, but mutates the input with `pop(0)` and uses a bare `except:` as an implicit base case. |

The flawed solution should lose points on *Input is not mutated*, *Explicit
type checks, not exceptions* and *Correct and complete base cases*.

`manage.py load_showcase --user <email>` creates a showcase course with this
assignment and uploads both files as submissions.

## Reference tests

```python
assert deep_sum([]) == 0
assert deep_sum([[], [[]], []]) == 0
assert deep_sum([1, 2, 3]) == 6
assert deep_sum([1, [2, 3], [4, [5]]]) == 15
assert deep_sum([[], [1, []], [[[-2]]]]) == -1
assert deep_sum([-5, [0, [5]]]) == 0
assert deep_sum([[[[42]]]]) == 42

original = [1, [2, 3], [4, [5]]]   # the input must not be mutated
deep_sum(original)
assert original == [1, [2, 3], [4, [5]]]
```
