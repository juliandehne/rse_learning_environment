"""Reference solution for the Deep Sum exercise (see assignment.md)."""


def deep_sum(data):
    """Return the sum of all integers in an arbitrarily nested list."""
    # Base case 1: an integer (bool is a subclass of int, so exclude it)
    if isinstance(data, int) and not isinstance(data, bool):
        return data

    # Base case 2 (data == [] -> 0) and recursive case: a list
    if isinstance(data, list):
        total = 0
        for item in data:
            total += deep_sum(item)
        return total

    raise TypeError(f"Expected int or list, got {type(data).__name__}")


def deep_sum_pure(data):
    """Same result without loops (head/tail recursion). data[1:] copies, so the input stays unchanged."""
    if not data:
        return 0
    first, rest = data[0], data[1:]
    if isinstance(first, list):
        return deep_sum_pure(first) + deep_sum_pure(rest)
    return first + deep_sum_pure(rest)


def depth_weighted_sum(data, depth=1):
    """Medium twist: each integer is multiplied by its nesting depth (top level = 1)."""
    total = 0
    for item in data:
        if isinstance(item, list):
            total += depth_weighted_sum(item, depth + 1)
        else:
            total += item * depth
    return total


if __name__ == "__main__":
    for f in (deep_sum, deep_sum_pure):
        assert f([]) == 0
        assert f([[], [[]], []]) == 0
        assert f([1, 2, 3]) == 6
        assert f([1, [2, 3], [4, [5]]]) == 15
        assert f([[], [1, []], [[[-2]]]]) == -1
        assert f([-5, [0, [5]]]) == 0
        assert f([[[[42]]]]) == 42
        original = [1, [2, 3], [4, [5]]]
        f(original)
        assert original == [1, [2, 3], [4, [5]]]
    assert depth_weighted_sum([1, [2, [3]]]) == 1 + 4 + 9
    print("all tests passed")
