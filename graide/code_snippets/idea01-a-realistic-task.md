I am designing a coding exercise for undergraduate students about recursion. give me a easy to medium exercise and 7 features that I should look out for grading

Finding a Suitable Exercise

I'm currently exploring recursion problems suitable for undergraduates. My focus is on identifying an exercise that balances foundational understanding with a moderate challenge, ensuring it can effectively assess the seven grading criteria I've identified.

Focusing on Recursion Problems

I'm refining my search for a recursive exercise, steering away from overly simplistic, commonly found examples like factorial. My current focus is on problems that naturally lend themselves to recursive solutions and better illustrate the paradigm's advantages over iterative approaches. Nested list summation appears to be a strong contender.

Defining Problem Scope

I'm now focusing on a "Weighted Deep Sum" problem for nested lists. This will allow me to test passing state (depth) down recursive calls. I'm framing it language-agnostically with Python-like pseudocode for clarity, considering its adaptability across various languages.

Designing Nested List Sum

I'm focusing on "Nested List Sum" as the prime candidate, recognizing its inherent recursive nature and multiple base cases. This problem effectively highlights common student errors and offers a clean path for assessing recursive thinking.

Specifying Grading Criteria

I'm now solidifying the grading criteria for the "Deep Sum of a Nested List" problem. My focus is on clearly defining what constitutes a correct base case, the recursive step's progress towards that base case, and the proper handling and return of recursive call results.

Considering Pure Recursion

I'm now prioritizing exercises that emphasize pure recursion, specifically by avoiding mutable state and external accumulators. My focus is also on robust edge case handling for nested lists, including empty ones and those with negative numbers, while ensuring clean, non-mutating code structure.

Here is a classic easy-to-medium recursion exercise that works well for undergraduates. Unlike factorial or Fibonacci, this problem cannot be trivially solved with a simple for loop, which helps students understand why recursion is actually useful.
The Exercise: Deep Sum of a Nested List

Prompt for Students:
Write a recursive function deep_sum(data) that takes a list containing integers and/or other nested lists (which may themselves contain integers or more nested lists, to any arbitrary depth) and returns the sum of all the integers. 

You may not use built-in flattening functions or eval()/str() string-parsing tricks.

(Note: If you are teaching in a statically typed language like Java or C++, you can provide a simple NestedItem wrapper class/interface with isInteger(), getInteger(), and getList() methods.)

Examples:

    deep_sum([1, 2, 3]) → 6
    deep_sum([1, [2, 3], [4, [5]]]) → 15
    deep_sum([[], [1, []], [[[-2]]]]) → -1
    deep_sum([]) → 0

Optional "Medium" Twist: 
If you want to push this closer to medium difficulty, ask for a depth-weighted sum, where each integer is multiplied by its nesting depth (e.g., top-level is depth 1, inside one list is depth 2, etc.). This forces students to pass state (the depth parameter) down through recursive calls.
7 Features to Look Out for When Grading
1. Correct and Complete Base Case(s)

    What to look for: Does the function clearly stop when it hits an empty list ([] → 0) or an individual integer (returning the integer itself)?
    Common student mistake: Forgetting the empty-list base case, which causes an IndexError (if using head/tail slicing) or missing the distinction between a list containing 0 and an empty list.

2. Guaranteed Progress Toward the Base Case

    What to look for: Every recursive call must pass a strictly smaller or less-nested subproblem (e.g., calling deep_sum(element) on a sub-list, or deep_sum(data[1:]) on the rest of the list).
    Common student mistake: Calling deep_sum(data) instead of deep_sum(element) inside a loop, resulting in an immediate RecursionError / StackOverflowError.

3. Proper Propagation of Return Values

    What to look for: Students must capture and return the results of their recursive calls (e.g., total += deep_sum(item) or return deep_sum(head) + deep_sum(tail)).
    Common student mistake: Calling deep_sum(item) as a standalone statement without adding its return value to the running total or returning it—leading to None returns or partial sums where nested values are silently dropped.

4. Avoidance of Global or Shared Mutable State

    What to look for: The function should be self-contained. All state should live in parameters, local variables, and return values.
    Common student mistake: Declaring a total = 0 variable outside the function (or using a mutable default argument in Python like def deep_sum(data, total=[0]):). This often passes the first test case and fails all subsequent test cases because total never resets.

5. Input Immutability (No Unintended Side Effects)

    What to look for: The original input list passed by the caller should remain unchanged after deep_sum finishes.
    Common student mistake: Using destructive operations like data.pop() or data.remove() to shrink the list for the next recursive step. While it produces the right sum, it destroys the caller's data structure.

6. Handling of Tricky Edge Cases

    What to look for: Test their code against:
        Completely empty lists: []
        Deeply nested empty lists: [[[]], []]
        Negative numbers and zeros: [-5, [0, [5]]]
        Single-element nested lists: [[[[42]]]]
    Common student mistake: Initializing a max/accumulator incorrectly, or assuming every list has at least one integer inside it.

7. Type Checking vs. Catching Exceptions (Clean Logic)

    What to look for: Students should explicitly check types (e.g., isinstance(item, list) or isinstance(item, int)) rather than relying on try/except blocks to control normal recursive flow.
    Common student mistake: Wrapping iteration in try: ... except TypeError: to detect when an element is an integer instead of a list. While clever, it masks genuine bugs inside the try block and is poor design.

create a good solution

Generating Solutions

I'm currently focusing on crafting a robust and efficient Python solution for the nested list summation exercise, including its depth-weighted variant. My aim is to provide clear, idiomatic code that addresses both the basic and more complex requirements of the problem.

Refining the Implementation

I'm meticulously ensuring my Python code adheres to all seven grading features for the nested list summation, paying close attention to base cases, recursive calls, and input immutability. I've also considered the nuances of type checking with isinstance for a thorough solution.

Organizing Code

I'm structuring the Python solution to offer both a standard loop/recursion approach and a purely recursive option, catering to different pedagogical goals. I'm also preparing a clear explanation for the depth-weighted sum variant and how the solution meets all grading criteria.

Implementing Functions

I'm exploring ways to implement the deep_sum function, considering both implicit and explicit base cases. I'm leaning towards presenting a version with a clear, explicit base case at the function's start for improved pedagogical clarity, alongside other structural options.

Structuring Recursion

I'm refining the deep_sum implementation. The elegance of delegating every recursive call, letting base cases handle integers and empty lists, is striking. I'm leaning towards this clean, functional approach for clarity.

Here are two strong reference solutions in Python, depending on whether you allow for loops alongside recursion (standard in most intro courses) or require pure recursion without loops.
Option 1: Standard Pythonic Solution (Loop + Recursion)

This is the cleanest and most readable approach for most undergraduate courses.

def deep_sum(data):
    """Returns the sum of all integers in an arbitrarily nested list."""
    # Base Case 1: The item is an integer
    if isinstance(data, int) and not isinstance(data, bool):
        return data

    # Base Case 2 (if data is []) & Recursive Case: The item is a list
    if isinstance(data, list):
        total = 0
        for item in data:
            total += deep_sum(item)
        return total

    raise TypeError(f"Expected int or list, got {type(data).__name__}")

Why this is a great model solution:

    Uniform recursive step: Instead of checking the type inside the loop, it delegates every element to deep_sum(item) and lets the base cases handle whether it's an integer or a list.
    Explicit empty-list handling: If data is [], the loop simply doesn't execute and 0 is returned.
    Safe type checking: Checking not isinstance(data, bool) prevents Python's quirk where True and False are treated as 1 and 0 (since bool is a subclass of int).

Option 2: Pure Recursion (No Loops)

If your course restricts students from using for/while loops during the recursion unit, this head/tail approach is the standard pattern:

def deep_sum_pure(data):
    """Returns the sum of all integers without using any loops."""
    # Base Case: Empty list
    if not data:
        return 0

    first = data[0]
    rest = data[1:]

    # Recursive Cases: Process the first element + the rest of the list
    if isinstance(first, list):
        return deep_sum_pure(first) + deep_sum_pure(rest)
    
    return first + deep_sum_pure(rest)

(Note: Slicing data[1:] creates a shallow copy at each step, which keeps the original input immutable—satisfying grading feature #5—though it carries  O(n)  space/time overhead per slice.)
Bonus: Solution for the "Medium" Twist (Depth-Weighted Sum)

If you assign the depth-weighted version, look for students using a default parameter (depth=1) so the caller doesn't have to pass it manually:

def depth_weighted_sum(data, depth=1):
    """Returns the sum of all integers, each multiplied by its nesting depth."""
    total = 0
    for item in data:
        if isinstance(item, list):
            total += depth_weighted_sum(item, depth + 1)
        else:
            total += item * depth
    return total

Quick Test Suite for Grading

You can drop these assert statements directly into your grading script to test the edge cases mentioned earlier:

assert deep_sum([]) == 0
assert deep_sum([[], [[]], []]) == 0
assert deep_sum([1, 2, 3]) == 6
assert deep_sum([1, [2, 3], [4, [5]]]) == 15
assert deep_sum([[], [1, []], [[[-2]]]]) == -1
assert deep_sum([-5, [0, [5]]]) == 0
assert deep_sum([[[[42]]]]) == 42

# Test immutability (Feature #5)
original = [1, [2, 3], [4, [5]]]
_ = deep_sum(original)
assert original == [1, [2, 3], [4, [5]]]

generate a bad result. working, but lacking

Formulating a Flawed Solution

I'm now focusing on constructing a working, yet deliberately subpar, implementation for the deep_sum exercise. The aim is to meet functional requirements while intentionally failing to adhere to key efficiency and design principles.

Generating Suboptimal Code

I'm prioritizing creating a functional, yet flawed, solution for deep_sum. My focus is on incorporating specific weaknesses like mutable default arguments and inefficient list manipulation, aiming to fulfill basic requirements while deliberately ignoring best practices.

Creating Imperfect Logic

I'm focusing on building a solution that passes functional tests but uses problematic patterns. I'm leaning towards mutating the input directly and employing type checking via exceptions, rather than proper type checks.

Crafting a Faulty Approach

I'm now focusing on implementing a deliberately flawed solution for the deep_sum task. My attention is on incorporating common student pitfalls such as mutating input lists directly or using exception-based type checking, ensuring it passes basic tests but demonstrates poor design.

Refining Flawed Logic

I've successfully created a solution that passes all functional assertions, including the initial ones. Crucially, it only fails the immutability test, perfectly aligning with my goal of a working but flawed implementation.

Introducing Destructive Operations

I'm focused on implementing a solution that works functionally but severely compromises input integrity. The current iteration uses data.pop(0) within a range(len(data)) loop, a clear anti-pattern that destroys the original data structure, while still producing correct sums for tested cases.

Introducing Destructive Operations

Here is a classic "working, but lacking" student submission. It will pass every standard functional test case (deep_sum([1, [2, 3]]) == 6, empty lists, negative numbers, etc.), yet it violates several core principles of good recursive design.

def deep_sum(data):
    total = 0
    try:
        for i in range(len(data)):
            item = data.pop(0)
            total = total + deep_sum(item)
    except:
        return data
    return total

Why It "Works"

When data is a list, it pops each element off the front and recursively calls deep_sum(item). When item is an integer, len(data) raises a TypeError, which triggers the except block and returns the integer itself as an accidental base case.
Why It Should Lose Points (Mapping to the Grading Features)

    Destroys the Input (Violates Feature #5 – Immutability)
    Using data.pop(0) empties the caller's list as a side effect. If a student runs my_list = [1, [2, 3]] and calls deep_sum(my_list), my_list is now []. (It also degrades performance to  O(n2)  for long lists because pop(0) shifts every remaining element.)

    Bare except: for Control Flow (Violates Feature #7 – Clean Logic)
    Instead of checking isinstance(data, list), the code relies on crashing (len(int)) to detect the base case. Worse, it uses a bare except: rather than except TypeError:, which silently swallows any error—including RecursionError or genuine typos inside the try block.

    Hidden/Implicit Base Case (Violates Feature #1 – Clear Base Cases)
    Reading the function top-to-bottom, there is no obvious stopping condition. A grader (or teammate) has to trace an exception path to figure out how the recursion terminates.

    Mutating a List While Iterating Over Its Length (Bad Practice)
    Using for i in range(len(data)): while simultaneously calling data.pop(0) is a fragile anti-pattern. It only works here because range(len(data)) freezes the loop count upfront and pop(0) happens to execute exactly once per iteration.

    Fails Gracefully on Nothing / Weird Edge Case Behavior (Violates Feature #6)
    If a string accidentally ends up in the list (e.g., [1, "a"]), len("a") succeeds, "a".pop(0) throws an AttributeError, the bare except: catches it and returns "a", and the caller crashes with a confusing TypeError: unsupported operand type(s) for +: 'int' and 'str' instead of failing cleanly at the source.
