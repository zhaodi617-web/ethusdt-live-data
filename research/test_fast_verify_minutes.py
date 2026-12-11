import unittest, tempfile, json
from pathlib import Path
from fast_verify_minutes import M, merge, parse, load, overlay, compact, CACHE
def row(t=0, c=101, confirmed='1'):
    return [str(t),'100','102','99',str(c),'0','0','0',confirmed]
class CacheTest(unittest.TestCase):
    def test_confirmed(self): self.assertEqual(parse([row()],M),{0:[102.,99.,101.]})
    def test_unconfirmed(self): self.assertEqual(parse([row(confirmed='0')],0),{})
    def test_future(self):
        with self.assertRaises(ValueError): parse([row()],M-1)
    def test_alignment(self):
        with self.assertRaises(ValueError): parse([row(1)],2*M)
    def test_invalid_price(self):
        with self.assertRaises(ValueError): parse([row(c=103)],M)
    def test_duplicate(self): self.assertEqual(len(parse([row(),row()],M)),1)
    def test_conflict(self):
        with self.assertRaises(ValueError): parse([row(),row(c=100)],M)
    def test_merge(self): self.assertEqual(len(merge({0:[102,99,101]},{M:[104,100,103]})),2)
    def test_preserve(self):
        old={0:[102,99,101]}
        merge(old,{M:[104,100,103]})
        self.assertEqual(len(old),1)
    def test_missing(self):
        with tempfile.TemporaryDirectory() as d: self.assertEqual(load(Path(d)/'absent.json'),{})
    def test_overlay(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/CACHE; p.parent.mkdir(parents=True); p.write_text(json.dumps({str(M):[104,100,103]}))
            self.assertEqual(overlay(d,{0:[102,99,101]})[M][2],103)
    def test_overlay_conflict(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/CACHE; p.parent.mkdir(parents=True); p.write_text(json.dumps({'0':[104,100,103]}))
            with self.assertRaises(ValueError): overlay(d,{0:[102,99,101]})
    def test_compact_preserves_unarchived(self):
        self.assertEqual(compact({0:[102,99,101]}, {}, 200*M), {0:[102,99,101]})
    def test_compact_only_identical_archived(self):
        old={0:[102,99,101],199*M:[104,100,103]}
        self.assertEqual(compact(old,old,200*M),{199*M:[104,100,103]})
    def test_compact_conflict(self):
        with self.assertRaises(ValueError): compact({0:[102,99,101]},{0:[104,99,103]},200*M)
    def test_capacity(self):
        with self.assertRaises(ValueError): compact({i*M:[102,99,101] for i in range(20001)}, {}, 30000*M)
if __name__=='__main__': unittest.main()
