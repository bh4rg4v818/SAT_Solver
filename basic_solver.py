# A basic SAT solver using CDCL with pure literal elimination only at decision level 0 and only for CNF

class Variable:

    def __init__(self, index: int):
        self.index = index
        self.value = None
        self.isPositive = False
        self.isNegative = False
        self.dclvl = []

    def assign(self, value: bool, dclvl: list[int]):
        self.value = value
        self.dclvl = dclvl

    def ifPureAssign(self) -> bool:
        if (self.isPositive != self.isNegative):
            if(self.isPositive):
                self.assign(True, [0])
            else:
                self.assign(False, [0])
            return True
        else:
            return False

    def reset(self):
        self.value = None
        self.dclvl = []

vareg: dict[str, Variable] = {}

class Literal:

    def __init__(self, s:str):
        s = s.strip()
        if s is '':
            pass
        if(s != ""):
            if (s.startswith('!')):
                self.is_negated = True
                self.variable = vareg[s[1:]]
                self.variable.isNegative = True
            else :
                self.is_negated = False
                self.variable = vareg[s]
                self.variable.isPositive = True
        else:
            pass

    def value(self) -> bool|None:
        return ( (not self.variable.value) if self.is_negated else (self.variable.value) )
            
    
#~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~#

class Clause:
    def __init__(self, lst:list[Literal]):
        self.list = lst
        self.val = None

    def isValid(self) -> bool|None:
        return self.val

    def evaluate(self):
        for x in self.list:
            if(x.value() != False):
                self.val = x.value()
                return self.val
        self.val = False
        return self.val

    def isUnit(self) -> Literal | None:
        rt = None
        for x in self.list:
            if (x.value() is None):
                if(rt is None):
                    rt = x
                else:
                    return None
        return rt

#~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~#

def isSolved(clauses: list[Clause]) -> bool: 
    for c in clauses:
        if c.evaluate() is not True:
            return False
        else:
            continue
    return True

def makeclause(cl: str) -> Clause:
    lst = []
    spt = cl.split(',')
    for s in spt:
        lst.append(Literal(s))
    return Clause(lst)

def main():
    vars = input(f"Enter all variable names separated by space: ").split()
    for i, x in enumerate(vars, start = 1):
        vareg[x] =  Variable(i)

    clauses = []
    n = int(input("Enter number of Clauses(in CNF): "))
    for i in range(n):
        cl = input(f"Enter Clause {i+1} :\n[Comma separated literals]\n")
        clauses.append(makeclause(cl))

    decisionlevel = 0
    for a in vareg:
        vareg[a].ifPureAssign()     #assign all pure variables at dclvl 0 itself

    

    pass

if __name__ == "__main__":
    main()
    