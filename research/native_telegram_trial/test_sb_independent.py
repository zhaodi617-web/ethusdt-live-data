import unittest
from rules import evaluate, STEP
from sb_independent import evaluate_sb
from test_rules import fixture

class IndependentTest(unittest.TestCase):
    def test_equivalence(self):
        import random
        rng=random.Random(42)
        for _ in range(1000):
            r=fixture()
            for x in r:
                x.update(p=1600+rng.uniform(-5,5),b=rng.uniform(1,100),s=rng.uniform(1,100))
            a=evaluate(r,50*STEP)
            b=evaluate_sb([{k:x[k] for k in ("t","p","b","s")} for x in r],50*STEP)
            self.assertEqual("SB60-R-RANGE" in a.get("tags",[]),"SB60-R-RANGE" in b.get("tags",[]))
    def test_positive_without_oi(self):
        r=fixture()
        for i,x in enumerate(r):
            x["p"]=1600+(1 if i%2 else -1)
        r[-1]["p"]=1598
        for x in r[-12:-6]: x.update(b=52,s=48)
        r=[{k:x[k] for k in ("t","p","b","s")} for x in r]
        self.assertEqual(evaluate_sb(r,50*STEP)["status"],"UP")
        self.assertEqual(evaluate_sb(r,51*STEP)["status"],"UNCERTAIN")
        r[10]["t"]+=1
        self.assertEqual(evaluate_sb(r,50*STEP)["reason"],"GAP")
