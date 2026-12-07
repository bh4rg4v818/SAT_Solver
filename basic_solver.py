vareg: dict[str, "Variable"] = {}

decisionlevel = 0

trail: list["Variable"] = []
class Variable:

    def __init__(self, index: int, name: str):
        self.index = index
        self.name = name
        self.value = None
        self.isPositive = False
        self.isNegative = False
        self.dclvl = 0
        self.reason = None

    def assign(self, value: bool, dclvl: int, reason = None):
        self.value = value
        self.dclvl = dclvl
        self.reason = reason

    def ifPureAssign(self) -> bool:
        if self.value is not None:
            return False
        if self.isPositive != self.isNegative:
            if self.isPositive:
                self.assign(True, 0, None)
            else:
                self.assign(False, 0, None)
            trail.append(self)
            return True
        return False

    def reset(self):
        self.value = None
        self.dclvl = 0
        self.reason = None

    def __repr__(self):
        return (f"{self.name}={self.value}]@{self.dclvl}")


class Literal:

    def __init__(self, s: str):
        s = s.strip()
        self.is_negated = s.startswith("!")
        if self.is_negated:
            name = s[1:]
        else:
            name = s

        if name not in vareg:
            raise ValueError(
                f"Unknown variable: {name}"
            )

        self.variable = vareg[name]
        if self.is_negated:
            self.variable.isNegative = True
        else:
            self.variable.isPositive = True

    def value(self) -> bool | None:
        value = self.variable.value
        if value is None:
            return None
        if self.is_negated:
            return not value
        return value

    def __repr__(self):
        if self.is_negated:
            return "!" + self.variable.name
        return self.variable.name
class Clause:

    def __init__(self,lst: list[Literal],learned=False):

        self.list = lst
        self.learned = learned

    def evaluate(self) -> bool | None:
        has_unassigned = False

        for literal in self.list:
            value = literal.value()
            if value is True:
                return True
            if value is None:
                has_unassigned = True
        if has_unassigned:
            return None
        
        return False

    def isUnit(self) -> Literal | None:
        unassigned = None
        for literal in self.list:
            value = literal.value()
            if value is True:
                return None
            if value is None:
                if unassigned is not None:
                    return None
                unassigned = literal

        return unassigned

    def __repr__(self):
        if not self.list:
            return "()"
        return "(" + " OR ".join(str(x) for x in self.list) + ")"


def isSolved(clauses: list[Clause]) -> bool:
    for clause in clauses:
        if clause.evaluate() is not True:
            return False
    return True


def makeclause(cl: str) -> Clause:
    literals = []
    for s in cl.split(","):
        s = s.strip()
        if s != "":
            literals.append(Literal(s))
    return Clause(literals)


def pureLiteralElimination():
    for variable in vareg.values():
        variable.ifPureAssign()


# ============================================================
# Unit propagation
# ============================================================

def propagate(clauses: list[Clause]) -> Clause | None:

    changed = True

    while changed:

        changed = False

        for clause in clauses:

            value = clause.evaluate()

            # Clause already satisfied
            if value is True:
                continue

            # Clause is false
            if value is False:
                return clause

            # Clause may be unit
            literal = clause.isUnit()

            if literal is None:
                continue

            variable = literal.variable

            required_value = not literal.is_negated

            # ------------------------------------------------
            # Already assigned
            # ------------------------------------------------

            if variable.value is not None:

                if variable.value != required_value:
                    return clause

                continue

            # ------------------------------------------------
            # Unit implication
            # ------------------------------------------------

            variable.assign(
                required_value,
                decisionlevel,
                clause
            )

            trail.append(variable)

            changed = True

    return None


# ============================================================
# Backtracking
# ============================================================

def backtrack(level: int):

    """
    Undo every assignment whose decision level is greater
    than 'level'.
    """

    while trail:

        variable = trail[-1]

        if variable.dclvl <= level:
            break

        variable.reset()

        trail.pop()


# ============================================================
# Literal helper
# ============================================================

def opposite_literal(variable: Variable) -> Literal:

    """
    Construct the literal which is currently FALSE.

    If:
        A = True

    returns:
        !A

    If:
        A = False

    returns:
        A
    """

    if variable.value is True:

        return Literal(
            "!" + variable.name
        )

    return Literal(variable.name)


# ============================================================
# Conflict analysis
# ============================================================

def analyze(
    conflict: Clause
) -> tuple[Clause, int]:

    """
    Basic 1-UIP conflict analysis.

    Starting from the conflicting clause, repeatedly resolve
    a current-level variable with its reason clause until only
    one variable from the current decision level remains.

    Returns:

        learned clause
        backtrack level
    """

    # --------------------------------------------------------
    # Start with the conflict clause.
    #
    # Store literals by variable so that resolution can
    # eliminate a variable.
    # --------------------------------------------------------

    learned: dict[Variable, Literal] = {}

    for literal in conflict.list:

        learned[literal.variable] = literal

    # --------------------------------------------------------
    # Resolve until only one variable remains at current
    # decision level.
    # --------------------------------------------------------

    while True:

        current_level_variables = [
            variable
            for variable in learned
            if variable.dclvl == decisionlevel
        ]

        if len(current_level_variables) <= 1:
            break

        # ----------------------------------------------------
        # Pick the most recently assigned current-level
        # variable.
        # ----------------------------------------------------

        pivot = None

        for variable in reversed(trail):

            if variable in current_level_variables:

                pivot = variable
                break

        if pivot is None:
            break

        # ----------------------------------------------------
        # Pivot must have a reason.
        #
        # If it doesn't, it is a decision variable.
        # ----------------------------------------------------

        reason = pivot.reason

        if reason is None:
            break

        # ----------------------------------------------------
        # Resolve:
        #
        # learned
        #
        # against:
        #
        # reason
        #
        # on pivot.
        # ----------------------------------------------------

        del learned[pivot]

        for literal in reason.list:

            variable = literal.variable

            if variable is pivot:
                continue

            learned[variable] = literal

    # --------------------------------------------------------
    # Construct learned clause.
    #
    # For each variable, take the literal that is currently
    # FALSE.
    # --------------------------------------------------------

    learned_literals = []

    for variable in learned:

        learned_literals.append(
            opposite_literal(variable)
        )

    learned_clause = Clause(
        learned_literals,
        learned=True
    )

    # --------------------------------------------------------
    # Determine backtrack level.
    #
    # The UIP variable is the only variable at the current
    # decision level.
    #
    # We backtrack to the highest level among the remaining
    # variables.
    # --------------------------------------------------------

    other_levels = [
        variable.dclvl
        for variable in learned
        if variable.dclvl != decisionlevel
    ]

    if other_levels:
        backtrack_level = max(other_levels)
    else:
        backtrack_level = 0

    return learned_clause, backtrack_level


# ============================================================
# Decision heuristic
# ============================================================

def chooseVariable() -> Variable | None:

    """
    Very simple decision heuristic.

    Pick the first unassigned variable.
    """

    for variable in vareg.values():

        if variable.value is None:
            return variable

    return None


# ============================================================
# CDCL Solver
# ============================================================

def solve(
    clauses: list[Clause]
) -> bool:

    global decisionlevel

    decisionlevel = 0

    # --------------------------------------------------------
    # Pure literal elimination at level 0
    # --------------------------------------------------------

    pureLiteralElimination()

    # --------------------------------------------------------
    # Initial propagation
    # --------------------------------------------------------

    conflict = propagate(clauses)

    if conflict is not None:

        print(
            "\nConflict at decision level 0:"
        )

        print(conflict)

        return False

    # --------------------------------------------------------
    # Main CDCL loop
    # --------------------------------------------------------

    while True:

        # ----------------------------------------------------
        # Check SAT
        # ----------------------------------------------------

        if isSolved(clauses):
            return True

        # ----------------------------------------------------
        # Pick a variable
        # ----------------------------------------------------

        variable = chooseVariable()

        if variable is None:
            return True

        # ----------------------------------------------------
        # New decision level
        # ----------------------------------------------------

        decisionlevel += 1

        # ----------------------------------------------------
        # Decision
        #
        # For now, always try True.
        #
        # If this eventually causes a conflict, the learned
        # clause will force the opposite value when appropriate.
        # ----------------------------------------------------

        variable.assign(
            True,
            decisionlevel,
            None
        )

        trail.append(variable)

        print(
            f"Decision: "
            f"{variable.name} = True "
            f"@ level {decisionlevel}"
        )

        # ----------------------------------------------------
        # Propagation / conflict loop
        # ----------------------------------------------------

        while True:

            conflict = propagate(clauses)

            # ------------------------------------------------
            # No conflict
            # ------------------------------------------------

            if conflict is None:
                break

            # ------------------------------------------------
            # Conflict at level 0 -> UNSAT
            # ------------------------------------------------

            if decisionlevel == 0:

                return False

            print(
                f"\nConflict at level "
                f"{decisionlevel}:"
            )

            print(conflict)

            # ------------------------------------------------
            # Analyze conflict
            # ------------------------------------------------

            learned_clause, backtrack_level = analyze(
                conflict
            )

            print(
                "Learned:",
                learned_clause
            )

            print(
                "Backtracking to:",
                backtrack_level
            )

            # ------------------------------------------------
            # Learn clause
            # ------------------------------------------------

            clauses.append(
                learned_clause
            )

            # ------------------------------------------------
            # Backtrack
            # ------------------------------------------------

            backtrack(
                backtrack_level
            )

            decisionlevel = backtrack_level

            # ------------------------------------------------
            # Continue.
            #
            # The learned clause should now become unit and
            # force the UIP assignment.
            # ------------------------------------------------


# ============================================================
# Main
# ============================================================

def main():

    global vareg

    # --------------------------------------------------------
    # Variables
    # --------------------------------------------------------

    variables = input(
        "Enter all variable names separated by space: "
    ).split()

    for i, name in enumerate(
        variables,
        start=1
    ):

        if name in vareg:

            raise ValueError(
                f"Duplicate variable: {name}"
            )

        vareg[name] = Variable(
            i,
            name
        )

    # --------------------------------------------------------
    # Clauses
    # --------------------------------------------------------

    n = int(
        input(
            "Enter number of Clauses(in CNF): "
        )
    )

    clauses = []

    for i in range(n):

        cl = input(
            f"Enter Clause {i + 1}:\n"
            "[Comma separated literals]\n"
        )

        clauses.append(
            makeclause(cl)
        )

    # --------------------------------------------------------
    # Solve
    # --------------------------------------------------------

    print(
        "\n=============================="
    )

    result = solve(clauses)

    print(
        "\n=============================="
    )

    if result:

        print("SAT")

        print("\nAssignment:")

        for variable in vareg.values():

            print(
                f"{variable.name} = "
                f"{variable.value}"
            )

    else:

        print("UNSAT")

    print(
        "=============================="
    )


# ============================================================
# Run
# ============================================================

if __name__ == "__main__":
    main()
