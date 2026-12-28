import unittest
from rules import evaluate, STEP

def fixture():
    rows=[]
    for i in range(49):
        rows.append(dict(t=i*STEP,p=1600-i*.1,oi=100+i,b=48,s=52,basis=i*.00001,long=.5))
    return rows

class RulesTest(unittest.TestCase):
    def test_bl(self):
        r=fixture()
        self.assertEqual(evaluate(r,50*STEP)["tags"],["TRAP60-BL"])
    def test_stale(self):
        self.assertEqual(evaluate(fixture(),51*STEP)["status"],"UNCERTAIN")
    def test_unclosed(self):
        self.assertEqual(evaluate(fixture(),49*STEP)["status"],"UNCERTAIN")
    def test_gap(self):
        r=fixture();r[20]["t"]+=1
        self.assertEqual(evaluate(r,50*STEP)["reason"],"GAP")
    def test_warmup(self):
        self.assertEqual(evaluate(fixture()[1:],50*STEP)["reason"],"WARMUP")
    def test_invalid(self):
        r=fixture();r[0]["p"]=float("nan")
        self.assertEqual(evaluate(r,50*STEP)["reason"],"INVALID")
    def test_sb(self):
        r=fixture()
        for i,x in enumerate(r):
            x["p"]=1600+(1 if i%2 else -1)
            x["oi"]=100
        r[-1]["p"]=1598
        for x in r[-12:-6]: x.update(b=52,s=48)
        self.assertEqual(evaluate(r,50*STEP)["tags"],["SB60-R-RANGE"])

if __name__=="__main__":
    unittest.main()
