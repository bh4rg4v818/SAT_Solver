from z3 import *

p,q,r,t = Bools('p q r t')

S = Solver()

S.add(And(p,q))
S.add(r == p)
S.add(Implies(q, t))
S.add(Or(t, Not(p)))

print(S.check())
if(S.check() == sat):
    print(S.model())
